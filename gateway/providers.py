"""LLM routing across FREE providers (Gemini + Groq, both OpenAI-compatible) with retry + fallback.
Supports native tool calling (OpenAI `tools` format).
OFFLINE_MODE=1 uses a deterministic mock so everything runs with no network or keys."""
import asyncio
import json
import os
import re
from dataclasses import dataclass, field

import httpx

from .config import offline

PROVIDERS = {
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "key_env": "GROQ_API_KEY",
        "model_env": "GROQ_MODEL",
        "default_model": "openai/gpt-oss-120b",
    },
    "gemini": {
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "key_env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL",
        "default_model": "gemini-3.5-flash",
    },
}


class ProviderError(Exception):
    pass


class NoProviderConfigured(Exception):
    pass


@dataclass
class Completion:
    text: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    tool_calls: list = field(default_factory=list)  # raw OpenAI-style tool_calls, passed through untouched

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def cost_usd(self) -> float:
        """Free tiers cost 0. Set PRICE_<PROVIDER>_IN / _OUT (USD per 1M tokens) to see notional cost in traces."""
        p = self.provider.upper()
        price_in = float(os.getenv(f"PRICE_{p}_IN", "0"))
        price_out = float(os.getenv(f"PRICE_{p}_OUT", "0"))
        return round((self.prompt_tokens * price_in + self.completion_tokens * price_out) / 1_000_000, 6)


def _estimate(text) -> int:
    return max(1, len(str(text or "")) // 4)


# ---------- offline mock (behaves like a model that can call tools) ----------
def _mock(messages: list[dict], tools: list[dict] | None) -> Completion:
    user = next((m["content"] for m in messages if m["role"] == "user"), "")
    if any("ROLE:REVIEWER" in str(m.get("content")) for m in messages if m["role"] == "system"):
        return Completion("APPROVED", "mock", "mock-1", _estimate(user), 2)
    tool_msgs = [m for m in messages if m["role"] == "tool"]
    prompt = sum(_estimate(m.get("content")) for m in messages)
    if tools and not tool_msgs:
        # NOTE: the mock ignores which tools were offered, like a misbehaving model would.
        # That lets us test that the gateway still denies out-of-scope tool calls.
        calls = [
            {"id": f"call_{i}", "type": "function", "function": {"name": c["tool"], "arguments": json.dumps(c["args"])}}
            for i, c in enumerate(_mock_plan(user))
        ]
        if calls:
            return Completion("", "mock", "mock-1", prompt, 10, tool_calls=calls)
    if tool_msgs:
        text = "(offline mock answer) Based on the tool results:\n" + "\n".join(m["content"] for m in tool_msgs)
    else:
        text = "(offline mock answer) No tools were needed."
    return Completion(text, "mock", "mock-1", prompt, _estimate(text))


def _mock_plan(question: str) -> list[dict]:
    calls = []
    m = re.search(r"weather (?:in|at|for) ([^?.,]+)", question, re.I)
    if m:
        city = re.split(r"\s+and\s+", m.group(1).strip(), flags=re.I)[0]
        calls.append({"tool": "get_weather", "args": {"city": city.strip().title()}})
    m = re.search(r"(?:who is|what is|tell me about) ([^?.,]+)", question, re.I)
    if m and not calls and not re.match(r"\s*[\d(]", m.group(1)):
        topic = re.split(r"\s+and\s+", m.group(1).strip(), flags=re.I)[0]
        calls.append({"tool": "wiki_summary", "args": {"topic": topic.strip()}})
    m = re.search(r"(\d+(?:\s*[-+*/^%]\s*\d+)+)", question)
    if m:
        calls.append({"tool": "calculator", "args": {"expression": m.group(1)}})
    return calls


# ---------- real providers ----------
async def _openai_compat(name, messages, temperature, max_tokens, tools) -> Completion:
    cfg = PROVIDERS[name]
    model = os.getenv(cfg["model_env"], cfg["default_model"])
    body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if tools:
        body["tools"] = tools
    async with httpx.AsyncClient(timeout=45) as client:
        r = await client.post(cfg["url"], headers={"Authorization": f"Bearer {os.environ[cfg['key_env']]}"}, json=body)
    r.raise_for_status()
    data = r.json()
    msg = data["choices"][0]["message"]
    text = msg.get("content") or ""
    usage = data.get("usage") or {}
    return Completion(
        text,
        name,
        model,
        usage.get("prompt_tokens") or sum(_estimate(m.get("content")) for m in messages),
        usage.get("completion_tokens") or _estimate(text),
        tool_calls=msg.get("tool_calls") or [],
    )


async def _with_retry(name, messages, temperature, max_tokens, tools, attempts=2) -> Completion:
    for i in range(attempts):
        try:
            return await _openai_compat(name, messages, temperature, max_tokens, tools)
        except httpx.HTTPStatusError as e:
            retryable = e.response.status_code in (429, 500, 502, 503, 504)
            if not retryable or i == attempts - 1:
                raise
        except httpx.TransportError:
            if i == attempts - 1:
                raise
        await asyncio.sleep(1.5 * (i + 1))  # simple backoff


async def complete(model, messages, allowed, temperature=0.2, max_tokens=800, tools=None) -> Completion:
    if offline():
        return _mock(messages, tools)
    order = [model] if model in PROVIDERS else list(PROVIDERS)
    order = [p for p in order if p in allowed and os.getenv(PROVIDERS[p]["key_env"])]
    if not order:
        raise NoProviderConfigured("No allowed provider has an API key. Set GEMINI_API_KEY/GROQ_API_KEY or OFFLINE_MODE=1.")
    errors = []
    for name in order:  # fallback chain
        try:
            return await _with_retry(name, messages, temperature, max_tokens, tools)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
    raise ProviderError("; ".join(errors))

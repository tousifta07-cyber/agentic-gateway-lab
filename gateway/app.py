"""Mini AI gateway (a small, learning-sized take on what agentgateway.dev does):
virtual keys -> token budgets -> guardrails -> LLM routing -> MCP tool scoping -> tracing."""
import asyncio
import json
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from opentelemetry.propagate import extract
from pydantic import BaseModel

from . import budget, guardrails, mcp_bridge, providers
from .config import MAX_INPUT_CHARS, VirtualKey, load_keys
from .telemetry import setup_tracing

app = FastAPI(title="Agentic Gateway Lab", version="2.0")
tracer = setup_tracing("agentic-gateway")


def auth(authorization: str | None = Header(default=None)) -> VirtualKey:
    token = (authorization or "").removeprefix("Bearer ").strip()
    keys = load_keys()
    if token not in keys:
        raise HTTPException(401, "invalid virtual key")
    return keys[token]


class ChatRequest(BaseModel):
    model: str = "auto"  # "auto" | "gemini" | "groq"
    messages: list[dict]
    tools: list[dict] | None = None  # OpenAI-style tool definitions (filtered to the key's scope)
    temperature: float = 0.2
    max_tokens: int = 800


class ToolCall(BaseModel):
    tool: str
    arguments: dict = {}


def _clip(text: str, n: int = 2000) -> str:
    return text if len(text) <= n else text[:n] + "...[truncated]"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/v1/usage")
def usage(vk: VirtualKey = Depends(auth)):
    return {"key": vk.name, "budget": vk.token_budget, "used": budget.used(vk), "remaining": budget.remaining(vk)}


@app.post("/v1/chat/completions")
async def chat(req: ChatRequest, request: Request, vk: VirtualKey = Depends(auth)):
    ctx = extract(dict(request.headers))  # continue the agent's trace
    with tracer.start_as_current_span("gateway.chat", context=ctx) as span:
        span.set_attribute("vk.name", vk.name)
        span.set_attribute("langfuse.observation.type", "generation")

        if not budget.has_room(vk):
            span.add_event("budget.exhausted")
            raise HTTPException(429, {"error": "token_budget_exhausted", "used": budget.used(vk)})

        if req.model != "auto" and req.model not in vk.allowed_models:
            span.add_event("policy.model_denied")
            raise HTTPException(403, {"error": "model_not_allowed", "model": req.model})

        # Tool scoping: the model only ever sees the tools this key may use.
        tools = [t for t in (req.tools or []) if t.get("function", {}).get("name") in vk.allowed_tools] or None

        clean, findings = [], []
        for m in req.messages:
            content = str(m.get("content") or "")
            if len(content) > MAX_INPUT_CHARS:
                raise HTTPException(400, {"error": "input_too_long"})
            if m.get("role") in ("user", "tool"):
                hit = guardrails.detect_injection(content)
                if hit:
                    span.add_event("guardrail.prompt_injection_blocked")
                    span.set_attribute("guardrail.blocked", True)
                    raise HTTPException(400, {"error": "guardrail_blocked", "reason": "prompt_injection"})
            red, f = guardrails.redact(content)
            findings += f
            clean.append({**m, "role": m.get("role", "user"), "content": red})  # keep tool_calls / tool_call_id

        span.set_attribute("langfuse.observation.input", _clip(json.dumps(clean, default=str)))

        try:
            result = await providers.complete(req.model, clean, vk.allowed_models, req.temperature, req.max_tokens, tools)
        except providers.NoProviderConfigured as e:
            raise HTTPException(503, str(e))
        except providers.ProviderError as e:
            raise HTTPException(502, f"all providers failed: {e}")

        text, out_findings = guardrails.redact(result.text)
        findings += out_findings
        budget.add(vk, result.total_tokens)

        message = {"role": "assistant", "content": text}
        if result.tool_calls:
            message["tool_calls"] = result.tool_calls

        span.set_attribute("llm.provider", result.provider)
        span.set_attribute("llm.model", result.model)
        span.set_attribute("gen_ai.request.model", result.model)
        span.set_attribute("gen_ai.usage.input_tokens", result.prompt_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", result.completion_tokens)
        span.set_attribute("llm.cost_usd", result.cost_usd)
        span.set_attribute("guardrail.redactions", len(findings))
        span.set_attribute("langfuse.observation.output", _clip(json.dumps(message, default=str)))

        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "model": result.model,
            "choices": [
                {"index": 0, "message": message, "finish_reason": "tool_calls" if result.tool_calls else "stop"}
            ],
            "usage": {
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "total_tokens": result.total_tokens,
            },
            "gateway": {
                "provider": result.provider,
                "budget_remaining": budget.remaining(vk),
                "redactions": sorted(set(findings)),
                "cost_usd": result.cost_usd,
            },
        }


@app.get("/v1/mcp/tools")
async def mcp_tools(vk: VirtualKey = Depends(auth)):
    """Only the tools this virtual key is scoped to are visible."""
    tools = await mcp_bridge.list_tools()
    return {"tools": [t for t in tools if t["name"] in vk.allowed_tools]}


def _validate_args(tool: dict, args: dict) -> str | None:
    """Tiny schema check: required args present, no unknown args."""
    schema = tool.get("input_schema") or {}
    props = set(schema.get("properties", {}))
    missing = [r for r in schema.get("required", []) if r not in args]
    unknown = [a for a in args if a not in props]
    if missing or unknown:
        return f"missing={missing} unknown={unknown}"
    return None


@app.post("/v1/mcp/call")
async def mcp_call(call: ToolCall, request: Request, vk: VirtualKey = Depends(auth)):
    ctx = extract(dict(request.headers))
    with tracer.start_as_current_span("gateway.mcp_call", context=ctx) as span:
        span.set_attribute("vk.name", vk.name)
        span.set_attribute("mcp.tool", call.tool)
        span.set_attribute("mcp.args", _clip(guardrails.redact(json.dumps(call.arguments, default=str))[0], 500))
        if call.tool not in vk.allowed_tools:
            span.add_event("policy.tool_denied")
            raise HTTPException(403, {"error": "tool_not_allowed", "tool": call.tool})

        tool = next((t for t in await mcp_bridge.list_tools() if t["name"] == call.tool), None)
        if tool is None:
            raise HTTPException(404, {"error": "unknown_tool", "tool": call.tool})
        problem = _validate_args(tool, call.arguments)
        if problem:
            span.add_event("policy.bad_arguments")
            raise HTTPException(400, {"error": "bad_arguments", "detail": problem})

        try:
            raw = await asyncio.wait_for(mcp_bridge.call_tool(call.tool, call.arguments), timeout=30)
        except asyncio.TimeoutError:
            raise HTTPException(504, {"error": "tool_timeout"})
        # Output guardrails: tool results are untrusted (indirect prompt injection).
        if guardrails.detect_injection(raw):
            span.add_event("guardrail.tool_output_blocked")
            return {"tool": call.tool, "result": "[blocked: suspected prompt injection in tool output]", "redactions": []}
        result, findings = guardrails.redact(raw)
        span.set_attribute("langfuse.observation.output", _clip(result))
        return {"tool": call.tool, "result": result, "redactions": sorted(set(findings))}

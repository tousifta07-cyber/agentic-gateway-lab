"""Tiny client for the gateway. Propagates the OpenTelemetry trace context via headers."""
import os

import httpx
from opentelemetry.propagate import inject


class GatewayError(Exception):
    def __init__(self, status: int, detail):
        super().__init__(f"gateway returned {status}: {detail}")
        self.status = status
        self.detail = detail


class GatewayClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None, client=None):
        self.api_key = api_key or os.getenv("AGENT_API_KEY", "vk-demo-researcher")
        self.client = client or httpx.Client(base_url=base_url or os.getenv("GATEWAY_URL", "http://localhost:8000"), timeout=90)

    def _headers(self) -> dict:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        inject(headers)  # W3C trace context so gateway spans join the agent's trace
        return headers

    def _check(self, r) -> dict:
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except Exception:  # noqa: BLE001
                detail = r.text
            raise GatewayError(r.status_code, detail)
        return r.json()

    def chat(self, messages: list[dict], tools: list[dict] | None = None, model: str = "auto") -> dict:
        payload = {"model": model, "messages": messages}
        if tools:
            payload["tools"] = tools
        return self._check(self.client.post("/v1/chat/completions", json=payload, headers=self._headers()))

    def list_tools(self) -> list[dict]:
        return self._check(self.client.get("/v1/mcp/tools", headers=self._headers()))["tools"]

    def call_tool(self, tool: str, arguments: dict) -> dict:
        return self._check(self.client.post("/v1/mcp/call", json={"tool": tool, "arguments": arguments}, headers=self._headers()))

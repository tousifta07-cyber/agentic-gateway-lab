"""Gateway-side MCP client. Agents never talk to the MCP server directly; the gateway does,
so tool scoping and output guardrails are enforced in one place.

The MCP server is a child process that gets ONLY the env vars it needs (not your API keys)."""
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = str(Path(__file__).resolve().parent.parent / "mcp_server" / "server.py")
_tools_cache: list[dict] | None = None


def _params() -> StdioServerParameters:
    env = {k: os.environ[k] for k in ("OFFLINE_MODE", "CONTACT_EMAIL") if k in os.environ}
    return StdioServerParameters(command=sys.executable, args=[SERVER], env=env)


async def list_tools() -> list[dict]:
    """Tool list is cached: the server is started once, not on every request."""
    global _tools_cache
    if _tools_cache is None:
        async with stdio_client(_params()) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.list_tools()
                _tools_cache = [
                    {"name": t.name, "description": t.description, "input_schema": t.inputSchema} for t in res.tools
                ]
    return _tools_cache


async def call_tool(name: str, arguments: dict) -> str:
    async with stdio_client(_params()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.call_tool(name, arguments)
            return "\n".join(c.text for c in res.content if getattr(c, "text", None))

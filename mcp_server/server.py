"""MCP server exposing 3 free tools. Run standalone: python mcp_server/server.py (stdio)."""
import ast
import operator
import os
import urllib.parse

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("free-tools")
# Wikipedia/Open-Meteo like a contact in the User-Agent; set CONTACT_EMAIL in .env (kept out of the repo).
UA = {"User-Agent": f"AgenticGatewayLab/2.0 ({os.getenv('CONTACT_EMAIL', 'no-contact-set')})"}
OFFLINE = os.getenv("OFFLINE_MODE", "0") == "1"

_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("exponent too large")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError("unsupported expression")


@mcp.tool()
def calculator(expression: str) -> str:
    """Safely evaluate a math expression like '12*7 + 3'. Supports + - * / % ^ and parentheses."""
    try:
        result = _eval(ast.parse(expression.replace("^", "**"), mode="eval").body)
        return f"{expression} = {result}"
    except Exception as e:  # noqa: BLE001
        return f"calculator error: {e}"


@mcp.tool()
def get_weather(city: str) -> str:
    """Get current weather for a city (free Open-Meteo API, no key needed)."""
    if OFFLINE:
        return f"[mock] Weather in {city}: 24.5 C, wind 8 km/h, partly cloudy."
    try:
        geo = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                        params={"name": city, "count": 1}, headers=UA, timeout=15).json()
        if not geo.get("results"):
            return f"City not found: {city}"
        place = geo["results"][0]
        wx = httpx.get("https://api.open-meteo.com/v1/forecast", headers=UA, timeout=15, params={
            "latitude": place["latitude"], "longitude": place["longitude"],
            "current": "temperature_2m,wind_speed_10m",
        }).json()["current"]
        return (f"Weather in {place['name']}, {place.get('country', '')}: "
                f"{wx['temperature_2m']} C, wind {wx['wind_speed_10m']} km/h (source: open-meteo.com)")
    except Exception as e:  # noqa: BLE001
        return f"get_weather error: {e}"


@mcp.tool()
def wiki_summary(topic: str) -> str:
    """Get a short summary of a topic from Wikipedia (free API, no key needed)."""
    if OFFLINE:
        return f"[mock] Wikipedia summary for '{topic}': a short placeholder paragraph about {topic}."
    try:
        slug = urllib.parse.quote(topic.strip().replace(" ", "_"))
        r = httpx.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
                      headers=UA, timeout=15, follow_redirects=True)
        if r.status_code != 200:
            return f"No Wikipedia page found for: {topic}"
        d = r.json()
        return f"{d.get('title')}: {d.get('extract', '')[:700]} (source: {d.get('content_urls', {}).get('desktop', {}).get('page', 'wikipedia.org')})"
    except Exception as e:  # noqa: BLE001
        return f"wiki_summary error: {e}"


if __name__ == "__main__":
    mcp.run()  # stdio transport

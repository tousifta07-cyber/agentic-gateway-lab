"""Summarise traces/spans.jsonl: latency, tokens, cost and tools per trace.  python -m evals.trace_report"""
import json
import os
from collections import defaultdict
from pathlib import Path

path = Path(os.getenv("TRACE_FILE", "traces/spans.jsonl"))
if not path.exists():
    raise SystemExit(f"{path} not found - run the agent first")

traces = defaultdict(list)
for line in path.read_text().splitlines():
    s = json.loads(line)
    traces[s["trace_id"]].append(s)

for tid, spans in traces.items():
    root = next((s for s in spans if s["name"] == "agent.run"), None)
    attrs = [s["attributes"] for s in spans]
    tokens = sum(a.get("gen_ai.usage.input_tokens", 0) + a.get("gen_ai.usage.output_tokens", 0) for a in attrs)
    cost = sum(a.get("llm.cost_usd", 0) for a in attrs)
    tools = [a.get("mcp.tool") for s, a in zip(spans, attrs) if s["name"] == "gateway.mcp_call"]
    print(f"trace {tid[:8]}  spans={len(spans)}  tokens={tokens}  cost=${cost:.4f}  tools={tools}  "
          f"total_ms={root['duration_ms'] if root else 'n/a'}")

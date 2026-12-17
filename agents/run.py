"""CLI:  python -m agents.run "What's the weather in Bengaluru and what is 12*7?"
Set A2A_REVIEWER_URL (e.g. http://localhost:8001) to also get the second agent's review."""
import argparse

from dotenv import load_dotenv

load_dotenv()

from .a2a import default_reviewer_client  # noqa: E402
from .client import GatewayClient  # noqa: E402
from .graph import run_agent  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("question")
    p.add_argument("--key", default=None, help="virtual key (default: $AGENT_API_KEY)")
    args = p.parse_args()
    state = run_agent(args.question, GatewayClient(api_key=args.key), reviewer=default_reviewer_client())
    for o in state.get("observations", []):
        print(f"TOOL RESULT : [{o['tool']}] {o['result']}")
    print("\nANSWER:\n" + state["answer"])
    if state.get("review"):
        print("\nREVIEWER    :", state["review"])
    print("\nsteps       :", state.get("steps"))
    print("trace_id    :", state["trace_id"], "(see traces/spans.jsonl)")


if __name__ == "__main__":
    main()

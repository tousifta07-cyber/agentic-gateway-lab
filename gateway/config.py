"""Virtual keys: each agent gets its own key with a token budget and scopes."""
import json
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

MAX_INPUT_CHARS = 8000


@dataclass
class VirtualKey:
    id: str
    name: str
    token_budget: int
    allowed_tools: list[str]
    allowed_models: list[str]


def load_keys() -> dict[str, VirtualKey]:
    """Keys come from VIRTUAL_KEYS_JSON (use this when deployed, from a secret),
    else from VIRTUAL_KEYS_FILE, else from the demo file next to this module."""
    if os.getenv("VIRTUAL_KEYS_JSON"):
        raw = json.loads(os.environ["VIRTUAL_KEYS_JSON"])
    else:
        default = Path(__file__).with_name("virtual_keys.json")
        raw = json.loads(Path(os.getenv("VIRTUAL_KEYS_FILE", str(default))).read_text())
    return {key_id: VirtualKey(id=key_id, **cfg) for key_id, cfg in raw.items()}


def offline() -> bool:
    return os.getenv("OFFLINE_MODE", "0") == "1"

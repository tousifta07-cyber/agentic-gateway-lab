import os
import sys
from pathlib import Path

os.environ["OFFLINE_MODE"] = "1"
os.environ["BUDGET_DB"] = ":memory:"
os.environ["TRACE_FILE"] = str(Path(__file__).parent / "_spans.jsonl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from gateway import budget  # noqa: E402
from gateway.app import app  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_budget():
    budget.reset()


@pytest.fixture(scope="session")
def client():
    with TestClient(app, base_url="http://testserver") as c:
        yield c

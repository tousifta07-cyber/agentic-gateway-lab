"""Token budgets per virtual key, stored in SQLite so they survive restarts.
BUDGET_DB=:memory: gives a throw-away DB (used by tests/evals)."""
import os
import sqlite3
import threading
from pathlib import Path

from .config import VirtualKey

_lock = threading.Lock()
_db: sqlite3.Connection | None = None


def _conn() -> sqlite3.Connection:
    global _db
    if _db is None:
        path = os.getenv("BUDGET_DB", "traces/budget.db")
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        _db = sqlite3.connect(path, check_same_thread=False)
        _db.execute("CREATE TABLE IF NOT EXISTS usage (key_id TEXT PRIMARY KEY, tokens INTEGER NOT NULL)")
    return _db


def used(vk: VirtualKey) -> int:
    with _lock:
        row = _conn().execute("SELECT tokens FROM usage WHERE key_id=?", (vk.id,)).fetchone()
    return row[0] if row else 0


def remaining(vk: VirtualKey) -> int:
    return vk.token_budget - used(vk)


def has_room(vk: VirtualKey) -> bool:
    return remaining(vk) > 0


def add(vk: VirtualKey, tokens: int) -> None:
    with _lock:
        c = _conn()
        c.execute(
            "INSERT INTO usage(key_id, tokens) VALUES(?, ?) "
            "ON CONFLICT(key_id) DO UPDATE SET tokens = tokens + excluded.tokens",
            (vk.id, tokens),
        )
        c.commit()


def reset() -> None:
    with _lock:
        c = _conn()
        c.execute("DELETE FROM usage")
        c.commit()

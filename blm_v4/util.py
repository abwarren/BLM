"""Small parsing/coercion helpers shared across modules.

These four functions had been copy-pasted into two or four modules each,
with identical bodies and different private names (``_f``, ``_fin``,
``_finite``, ``_lines``, ``_parse_ts``, ``_env``, ``_db_identity``).  The
copies are consolidated here; each module imports the helper under its old
private alias, so call sites and tests keep working unchanged.

Deliberately narrow: no business rules, no I/O beyond reading ``os.environ``
and a connection's ``PRAGMA database_list``.
"""
from __future__ import annotations

import math
import os
import sqlite3
from datetime import datetime
from typing import Any, Optional


def parse_ts(iso: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp; ``None`` on empty or unparseable input."""
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except Exception:
        return None


def finite_float(value: Any) -> Optional[float]:
    """``float(value)`` when it is finite; ``None`` for bools/None/garbage."""
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def nonempty_lines(text: str) -> list[str]:
    """Split on newlines, strip each line, and drop the blanks."""
    return [l.strip() for l in (text or "").split("\n") if l.strip()]


def env_str(name: str, default: str = "") -> str:
    """An env var's stripped value, or ``default`` when unset/blank."""
    value = os.environ.get(name)
    return value.strip() if value is not None and value.strip() != "" else default


def db_identity(conn: sqlite3.Connection) -> str:
    """A stable key for the database behind this connection."""
    try:
        for _seq, name, path in conn.execute("PRAGMA database_list"):
            if name == "main":
                return path or ":memory:"
    except sqlite3.Error:
        pass
    return "unknown"

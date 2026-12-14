"""Recent-checks storage.

- Default: SQLite file (DB_PATH, default ./checks.db). Free and zero-setup, but
  on Render's free tier the disk is wiped on every deploy/restart.
- Set DATABASE_URL to a PostgreSQL URL (e.g. a free Neon database) to keep
  history across deploys.

Storage problems are logged and never break a health check.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

log = logging.getLogger(__name__)

COLUMNS = ("url", "final_url", "status", "status_code", "score", "response_time_ms", "checked_at")
MAX_STORED = 500  # keep the table small: older rows are pruned

_CREATE = """
CREATE TABLE IF NOT EXISTS checks (
    id {id_type},
    url TEXT NOT NULL,
    final_url TEXT,
    status TEXT NOT NULL,
    status_code INTEGER,
    score INTEGER NOT NULL,
    response_time_ms INTEGER,
    checked_at TEXT NOT NULL
)
"""


def _database_url() -> str | None:
    return os.getenv("DATABASE_URL") or None


def backend_name() -> str:
    return "postgres" if _database_url() else "sqlite"


# --------------------------------------------------------------------------- #
# Connections: one tiny adapter per backend (placeholder style differs)
# --------------------------------------------------------------------------- #
def _connect():
    url = _database_url()
    if url:
        import psycopg  # only needed when DATABASE_URL is set

        return psycopg.connect(url, connect_timeout=5), "%s", "SERIAL PRIMARY KEY"
    path = os.getenv("DB_PATH", "checks.db")
    return sqlite3.connect(path, timeout=5), "?", "INTEGER PRIMARY KEY AUTOINCREMENT"


def _init_sync() -> None:
    conn, _, id_type = _connect()
    with closing(conn):
        conn.execute(_CREATE.format(id_type=id_type))
        conn.commit()


def _save_sync(row: dict) -> None:
    conn, ph, _ = _connect()
    with closing(conn):
        placeholders = ", ".join([ph] * len(COLUMNS))
        conn.execute(
            f"INSERT INTO checks ({', '.join(COLUMNS)}) VALUES ({placeholders})",
            tuple(row[c] for c in COLUMNS),
        )
        conn.execute(
            f"DELETE FROM checks WHERE id NOT IN "
            f"(SELECT id FROM checks ORDER BY id DESC LIMIT {MAX_STORED})"
        )
        conn.commit()


def _recent_sync(limit: int) -> list[dict]:
    conn, ph, _ = _connect()
    with closing(conn):
        cur = conn.execute(
            f"SELECT {', '.join(COLUMNS)} FROM checks ORDER BY id DESC LIMIT {ph}", (limit,)
        )
        return [dict(zip(COLUMNS, r)) for r in cur.fetchall()]


# --------------------------------------------------------------------------- #
# Public async API
# --------------------------------------------------------------------------- #
async def init() -> bool:
    try:
        await asyncio.to_thread(_init_sync)
        return True
    except Exception:
        log.exception("Could not initialise the %s database; history is disabled", backend_name())
        return False


async def save_check(response: dict) -> None:
    """Store the summary of one /api/check response."""
    row = {
        "url": response["url"],
        "final_url": response.get("final_url"),
        "status": response["status"],
        "status_code": response.get("status_code"),
        "score": response["score"],
        "response_time_ms": response.get("response_time_ms"),
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    try:
        await asyncio.to_thread(_save_sync, row)
    except Exception:
        log.exception("Could not save check for %s", row["url"])


async def recent_checks(limit: int = 10) -> list[dict]:
    try:
        return await asyncio.to_thread(_recent_sync, limit)
    except Exception:
        log.exception("Could not read recent checks")
        return []

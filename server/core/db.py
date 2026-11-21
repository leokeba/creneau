"""SQLite access shared by every app module.

Connections run in autocommit mode; every multi-statement write goes through
`transaction()`, so it is always visible where a unit of work begins and ends.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path


def connect(database_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        database_path,
        timeout=10,
        # FastAPI may run a sync dependency and its endpoint on different threads.
        check_same_thread=False,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block in a write transaction; roll back if it raises."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    connection.execute("COMMIT")


def placeholders(values: list[str] | tuple[str, ...]) -> str:
    return ",".join("?" for _ in values)


def new_id() -> str:
    return str(uuid.uuid4())


def utc_now() -> str:
    """Current time in the storage format used for audit timestamps."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def to_db_time(value: datetime) -> str:
    """Storage format for booking times: UTC, minute precision."""
    if value.tzinfo is None:
        raise ValueError("Naive datetimes cannot be stored.")
    return value.astimezone(UTC).isoformat(timespec="minutes")


def from_db_time(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)

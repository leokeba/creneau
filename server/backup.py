"""Online, verified SQLite backups that never overwrite an existing file."""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from server.core.config import Settings


def backup_database(source: Path, destination: Path) -> Path:
    source_path = source.expanduser().resolve()
    destination_path = destination.expanduser().resolve()
    if source_path == destination_path:
        raise ValueError("The backup destination must differ from the live database.")
    if not source_path.is_file():
        raise FileNotFoundError(f"Source database not found: {source_path}")

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(
        destination_path,
        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
        0o600,
    )
    os.close(descriptor)
    try:
        with (
            closing(
                sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True, timeout=10)
            ) as source_connection,
            closing(sqlite3.connect(destination_path, timeout=10)) as backup_connection,
        ):
            source_connection.backup(backup_connection)
            result = backup_connection.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise sqlite3.DatabaseError(f"Backup integrity check failed: {result}")
    except (OSError, sqlite3.Error):
        destination_path.unlink(missing_ok=True)
        raise
    return destination_path


def main() -> int:
    """Usage: `uv run python -m server.backup [--source DB] [--output FILE]`."""
    parser = argparse.ArgumentParser(description="Create a consistent SQLite backup of Créneau.")
    parser.add_argument("--source", type=Path, default=Settings.from_env().database_path)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination = arguments.output or Path("backups") / f"creneau-{timestamp}.sqlite3"
    try:
        path = backup_database(arguments.source, destination)
    except (FileExistsError, FileNotFoundError, OSError, sqlite3.Error, ValueError) as error:
        print(f"Backup failed: {error}", file=sys.stderr)
        return 1
    print(f"Backup created and verified: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Versioned schema migrations, tracked per module.

Each module (core, creneau, and any future app) owns an ordered list of
migrations. Applied versions are recorded in `schema_migrations`, so a module
can evolve its tables without touching anyone else's.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .db import connect, transaction, utc_now


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    apply: Callable[[sqlite3.Connection], None]


def statements(*sql: str) -> Callable[[sqlite3.Connection], None]:
    """Build a migration step from plain SQL statements.

    Statements run one by one: `executescript` would commit the surrounding
    transaction early.
    """

    def apply(connection: sqlite3.Connection) -> None:
        for statement in sql:
            connection.execute(statement)

    return apply


def table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def migrate(database_path: Path, modules: Sequence[tuple[str, Sequence[Migration]]]) -> None:
    """Apply pending migrations, module by module in the given order."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(database_path)) as connection:
        # WAL lets readers proceed while a booking is being written.
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                module TEXT NOT NULL,
                version INTEGER NOT NULL,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL,
                PRIMARY KEY (module, version)
            )
            """
        )
        for module, migrations in modules:
            versions = [migration.version for migration in migrations]
            if len(set(versions)) != len(versions):
                raise RuntimeError(f"Duplicate migration versions in module {module!r}.")
            applied = {
                row["version"]
                for row in connection.execute(
                    "SELECT version FROM schema_migrations WHERE module = ?", (module,)
                )
            }
            for migration in sorted(migrations, key=lambda item: item.version):
                if migration.version in applied:
                    continue
                with transaction(connection):
                    migration.apply(connection)
                    connection.execute(
                        "INSERT INTO schema_migrations (module, version, name, applied_at) "
                        "VALUES (?, ?, ?, ?)",
                        (module, migration.version, migration.name, utc_now()),
                    )

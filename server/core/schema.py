"""Tables owned by the shared core: accounts, sessions, invitations."""

from __future__ import annotations

import sqlite3

from .migrations import Migration, statements, table_columns

_create_identity_tables = statements(
    # IF NOT EXISTS: databases created before versioned migrations already have these.
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL CHECK (role IN ('admin', 'member')),
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS invitations (
        id TEXT PRIMARY KEY,
        token_hash TEXT NOT NULL UNIQUE,
        created_by TEXT NOT NULL REFERENCES users(id),
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        redeemed_at TEXT,
        redeemed_by TEXT REFERENCES users(id),
        revoked_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS auth_failures (
        id INTEGER PRIMARY KEY,
        key_hash TEXT NOT NULL,
        attempted_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS auth_failures_key_time_idx
        ON auth_failures(key_hash, attempted_at)
    """,
)


def _identity(connection: sqlite3.Connection) -> None:
    _create_identity_tables(connection)
    # The earliest MVP databases predate member deactivation.
    if "active" not in table_columns(connection, "users"):
        connection.execute("ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1")


MIGRATIONS = [
    Migration(1, "identity", _identity),
    Migration(
        2,
        "sessions_user_index",
        statements("CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id)"),
    ),
    Migration(
        3,
        "password_resets",
        statements(
            # One-use links to choose a new password; only the token's hash is stored.
            """
            CREATE TABLE password_resets (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_by TEXT REFERENCES users(id),
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT
            )
            """,
            "CREATE INDEX password_resets_user_idx ON password_resets(user_id)",
        ),
    ),
]

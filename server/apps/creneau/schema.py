"""Tables owned by Créneau: spaces, recurring series, reservations, decisions."""

from __future__ import annotations

import sqlite3

from server.core.db import new_id, utc_now
from server.core.migrations import Migration, statements, table_columns

_create_booking_tables = statements(
    # IF NOT EXISTS: databases created before versioned migrations already have these.
    """
    CREATE TABLE IF NOT EXISTS spaces (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        description TEXT NOT NULL DEFAULT '',
        color TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS series (
        id TEXT PRIMARY KEY,
        recurrence_rule TEXT NOT NULL,
        weekdays TEXT NOT NULL DEFAULT '',
        until_date TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    # A recurring booking is stored as one row per occurrence, linked by series_id.
    # original_start is the slot the recurrence rule generated; is_exception marks
    # an occurrence moved or cancelled on its own, which later series edits keep.
    """
    CREATE TABLE IF NOT EXISTS reservations (
        id TEXT PRIMARY KEY,
        series_id TEXT REFERENCES series(id),
        occurrence_index INTEGER NOT NULL DEFAULT 0,
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        space_id TEXT NOT NULL REFERENCES spaces(id),
        starts_at TEXT NOT NULL,
        ends_at TEXT NOT NULL,
        original_start TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled')),
        user_id TEXT NOT NULL REFERENCES users(id),
        rejection_reason TEXT NOT NULL DEFAULT '',
        is_exception INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS reservations_time_idx ON reservations(starts_at, ends_at, space_id)",
    "CREATE INDEX IF NOT EXISTS reservations_series_idx ON reservations(series_id, occurrence_index)",
    """
    CREATE TABLE IF NOT EXISTS decisions (
        id TEXT PRIMARY KEY,
        reservation_id TEXT NOT NULL REFERENCES reservations(id),
        admin_id TEXT NOT NULL REFERENCES users(id),
        action TEXT NOT NULL,
        comment TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
)

DEFAULT_SPACES = [
    ("Grande salle", "Pour les réunions et événements.", "#d68155"),
    ("Atelier", "Un espace pour créer et apprendre.", "#759581"),
    ("Salle de réunion", "Un espace calme pour se retrouver.", "#7385b8"),
]


def _booking(connection: sqlite3.Connection) -> None:
    _create_booking_tables(connection)
    if "original_start" not in table_columns(connection, "reservations"):
        connection.execute("ALTER TABLE reservations ADD COLUMN original_start TEXT")
    connection.execute("UPDATE reservations SET original_start = starts_at WHERE original_start IS NULL")
    # Seeded once, as a migration: an admin who deletes every space keeps it that way.
    if connection.execute("SELECT COUNT(*) FROM spaces").fetchone()[0] == 0:
        now = utc_now()
        connection.executemany(
            "INSERT INTO spaces (id, name, description, color, created_at) VALUES (?, ?, ?, ?, ?)",
            [(new_id(), name, description, color, now) for name, description, color in DEFAULT_SPACES],
        )


MIGRATIONS = [
    Migration(1, "booking", _booking),
    Migration(
        2,
        "reservations_user_index",
        statements("CREATE INDEX IF NOT EXISTS reservations_user_idx ON reservations(user_id, starts_at)"),
    ),
]

"""SQL for Créneau. Services call these instead of writing queries inline."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence

from server.core.db import placeholders
from server.core.errors import NotFound

from .models import Reservation, Space

ACTIVE_STATUSES = ("pending", "approved")
_ACTIVE_STATUS_SQL = "r.status IN ('pending', 'approved')"

_RESERVATION_SELECT = """
    SELECT r.*, s.name AS space_name, s.color AS space_color, u.name AS organizer,
           sr.recurrence_rule, sr.weekdays AS recurrence_weekdays,
           sr.until_date AS recurrence_until
    FROM reservations r
    JOIN spaces s ON s.id = r.space_id
    JOIN users u ON u.id = r.user_id
    LEFT JOIN series sr ON sr.id = r.series_id
"""


def _to_reservation(row: sqlite3.Row) -> Reservation:
    return Reservation(
        id=row["id"],
        series_id=row["series_id"],
        occurrence_index=row["occurrence_index"],
        title=row["title"],
        description=row["description"],
        space_id=row["space_id"],
        space_name=row["space_name"],
        space_color=row["space_color"],
        starts_at=row["starts_at"],
        ends_at=row["ends_at"],
        original_start=row["original_start"],
        status=row["status"],
        user_id=row["user_id"],
        organizer=row["organizer"],
        rejection_reason=row["rejection_reason"],
        is_exception=bool(row["is_exception"]),
        recurrence_frequency=row["recurrence_rule"],
        recurrence_weekdays=[int(day) for day in (row["recurrence_weekdays"] or "").split(",") if day],
        recurrence_until=row["recurrence_until"],
    )


def select_reservations(
    db: sqlite3.Connection,
    conditions: Sequence[str] = (),
    parameters: Sequence[object] = (),
    order_by: str = "r.starts_at, r.title",
) -> list[Reservation]:
    query = _RESERVATION_SELECT
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += f" ORDER BY {order_by}"
    return [_to_reservation(row) for row in db.execute(query, tuple(parameters))]


def reservations_by_id(db: sqlite3.Connection, ids: Sequence[str]) -> list[Reservation]:
    if not ids:
        return []
    return select_reservations(db, [f"r.id IN ({placeholders(ids)})"], ids)


def find_conflicts(
    db: sqlite3.Connection,
    space_id: str,
    starts_at: str,
    ends_at: str,
    exclude_ids: Iterable[str] = (),
) -> list[Reservation]:
    """Active reservations in the same space overlapping [starts_at, ends_at)."""
    excluded = tuple(exclude_ids)
    conditions = [
        "r.space_id = ?",
        _ACTIVE_STATUS_SQL,
        "r.starts_at < ?",
        "r.ends_at > ?",
    ]
    parameters: list[object] = [space_id, ends_at, starts_at]
    if excluded:
        conditions.append(f"r.id NOT IN ({placeholders(excluded)})")
        parameters.extend(excluded)
    return select_reservations(db, conditions, parameters, order_by="r.starts_at")


def conflicts_for(
    db: sqlite3.Connection, reservations: Iterable[Reservation], exclude_ids: Iterable[str]
) -> list[Reservation]:
    """Deduplicated conflicts for several reservations, ignoring `exclude_ids`."""
    excluded = set(exclude_ids)
    found: dict[str, Reservation] = {}
    for reservation in reservations:
        if reservation.status not in ACTIVE_STATUSES:
            continue
        for conflict in find_conflicts(
            db, reservation.space_id, reservation.starts_at, reservation.ends_at, excluded
        ):
            found[conflict.id] = conflict
    return list(found.values())


def get_reservation_row(db: sqlite3.Connection, reservation_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM reservations WHERE id = ?", (reservation_id,)).fetchone()
    if row is None:
        raise NotFound("Réservation introuvable.")
    return row


def series_rows(db: sqlite3.Connection, series_id: str) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT * FROM reservations WHERE series_id = ? ORDER BY occurrence_index", (series_id,)
    ).fetchall()


def require_space(db: sqlite3.Connection, space_id: str) -> None:
    if not db.execute("SELECT EXISTS(SELECT 1 FROM spaces WHERE id = ?)", (space_id,)).fetchone()[0]:
        raise NotFound("Salle introuvable.")


def list_spaces(db: sqlite3.Connection) -> list[Space]:
    return [
        Space(**dict(row))
        for row in db.execute("SELECT id, name, description, color FROM spaces ORDER BY name")
    ]

"""Booking rules: who may do what to which occurrences, and what changes.

Every public function runs in one transaction and returns an `Outcome`.
Overlaps never block a *request*: they block an approval or a change unless
the caller explicitly allows them.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from server.core.auth import Account
from server.core.db import from_db_time, new_id, to_db_time, transaction, utc_now
from server.core.errors import Conflict, Forbidden, Invalid

from . import repository as repo
from .models import (
    Approval,
    Cancellation,
    Recurrence,
    RecurrenceChange,
    Rejection,
    Reservation,
    ReservationCreate,
    ReservationEdit,
    Scope,
)
from .recurrence import (
    at_local_time,
    local_date,
    occurrence_starts,
    shift_wall_clock,
    wall_clock_delta,
    weekdays_text,
)


@dataclass
class Outcome:
    reservations: list[Reservation]
    conflicts: list[Reservation] = field(default_factory=list)
    # Cancellations only: which occurrences were approved before, so admins
    # learn when a confirmed slot frees up.
    previously_approved: set[str] = field(default_factory=set)


# --- Guards ------------------------------------------------------------------


def _ensure_not_cancelled(row: sqlite3.Row) -> None:
    if row["status"] == "cancelled":
        raise Conflict("Cette réservation a déjà été annulée.")


def _ensure_member_may_change(user: Account, row: sqlite3.Row) -> None:
    """Members may only change their own requests, and only while pending."""
    if not user.is_admin and (row["user_id"] != user.id or row["status"] != "pending"):
        raise Forbidden("Vous pouvez modifier uniquement vos demandes en attente.")


def _block_on_conflicts(conflicts: list[Reservation], allowed: bool, message: str) -> None:
    if conflicts and not allowed:
        raise Conflict(message, data={"conflicts": [item.model_dump() for item in conflicts]})


def _occurrences_in_scope(db: sqlite3.Connection, row: sqlite3.Row, scope: Scope) -> list[sqlite3.Row]:
    """Active occurrences an action applies to.

    `following` and `series` skip exceptions (occurrences changed on their
    own), except the selected occurrence itself.
    """
    if row["series_id"] is None or scope == "one":
        return [row]
    first_index = row["occurrence_index"] if scope == "following" else 0
    rows = db.execute(
        """
        SELECT * FROM reservations
        WHERE series_id = ? AND occurrence_index >= ? AND status != 'cancelled'
          AND (is_exception = 0 OR id = ?)
        ORDER BY occurrence_index
        """,
        (row["series_id"], first_index, row["id"] if scope == "following" else ""),
    ).fetchall()
    return list(rows) or [row]


# --- Create ------------------------------------------------------------------


def _insert_series(db: sqlite3.Connection, series_id: str, recurrence: Recurrence) -> None:
    db.execute(
        "INSERT INTO series (id, recurrence_rule, weekdays, until_date, created_at) VALUES (?, ?, ?, ?, ?)",
        (
            series_id,
            recurrence.frequency,
            weekdays_text(recurrence),
            recurrence.until_date.isoformat(),
            utc_now(),
        ),
    )


def create_reservation(
    db: sqlite3.Connection, tz: ZoneInfo, user: Account, payload: ReservationCreate
) -> Outcome:
    if payload.ends_at <= payload.starts_at:
        raise Invalid("La fin doit être après le début.")
    starts = occurrence_starts(payload.starts_at, payload.recurrence, tz)
    duration = payload.ends_at - payload.starts_at
    with transaction(db):
        repo.require_space(db, payload.space_id)
        series_id = new_id() if payload.recurrence else None
        if payload.recurrence and series_id:
            _insert_series(db, series_id, payload.recurrence)
        ids = [new_id() for _ in starts]
        now = utc_now()
        db.executemany(
            """
            INSERT INTO reservations (
                id, series_id, occurrence_index, title, description, space_id,
                starts_at, ends_at, original_start, status, user_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            [
                (
                    reservation_id,
                    series_id,
                    index,
                    payload.title.strip(),
                    payload.description.strip(),
                    payload.space_id,
                    to_db_time(start),
                    to_db_time(start + duration),
                    to_db_time(start),
                    user.id,
                    now,
                )
                for index, (reservation_id, start) in enumerate(zip(ids, starts, strict=True))
            ],
        )
        created = repo.reservations_by_id(db, ids)
        # Reported, not blocking: an admin decides when approving.
        conflicts = repo.conflicts_for(db, created, ids)
    return Outcome(created, conflicts)


# --- Decisions -----------------------------------------------------------------


def _pending_targets(db: sqlite3.Connection, reservation_id: str, scope: Scope) -> list[sqlite3.Row]:
    row = repo.get_reservation_row(db, reservation_id)
    _ensure_not_cancelled(row)
    targets = [item for item in _occurrences_in_scope(db, row, scope) if item["status"] == "pending"]
    if not targets:
        raise Conflict("Aucune demande en attente dans cette sélection.")
    return targets


def _record_decisions(
    db: sqlite3.Connection, admin: Account, ids: list[str], action: str, comment: str = ""
) -> None:
    now = utc_now()
    db.executemany(
        "INSERT INTO decisions (id, reservation_id, admin_id, action, comment, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [(new_id(), reservation_id, admin.id, action, comment, now) for reservation_id in ids],
    )


def approve(db: sqlite3.Connection, admin: Account, reservation_id: str, payload: Approval) -> Outcome:
    with transaction(db):
        ids = [row["id"] for row in _pending_targets(db, reservation_id, payload.scope)]
        conflicts = repo.conflicts_for(db, repo.reservations_by_id(db, ids), ids)
        _block_on_conflicts(conflicts, payload.allow_conflicts, "Des réservations se chevauchent.")
        db.executemany(
            "UPDATE reservations SET status = 'approved', rejection_reason = '' WHERE id = ?",
            [(item,) for item in ids],
        )
        _record_decisions(db, admin, ids, "approved")
        return Outcome(repo.reservations_by_id(db, ids), conflicts)


def reject(db: sqlite3.Connection, admin: Account, reservation_id: str, payload: Rejection) -> Outcome:
    reason = payload.reason.strip()
    with transaction(db):
        ids = [row["id"] for row in _pending_targets(db, reservation_id, payload.scope)]
        db.executemany(
            "UPDATE reservations SET status = 'rejected', rejection_reason = ? WHERE id = ?",
            [(reason, item) for item in ids],
        )
        _record_decisions(db, admin, ids, "rejected", reason)
        return Outcome(repo.reservations_by_id(db, ids))


def _member_may_cancel(row: sqlite3.Row, now: str) -> bool:
    """Members withdraw their requests at any time, and cancel their approved
    bookings until they start."""
    return row["status"] == "pending" or (row["status"] == "approved" and row["starts_at"] > now)


def cancel(db: sqlite3.Connection, user: Account, reservation_id: str, payload: Cancellation) -> Outcome:
    now = to_db_time(datetime.now(UTC))
    with transaction(db):
        row = repo.get_reservation_row(db, reservation_id)
        _ensure_not_cancelled(row)
        if not user.is_admin:
            if row["user_id"] != user.id:
                raise Forbidden("Vous pouvez annuler uniquement vos propres réservations.")
            if not _member_may_cancel(row, now):
                raise Conflict("Cette réservation a déjà commencé ou n’est plus active.")
        targets = _occurrences_in_scope(db, row, payload.scope)
        if not user.is_admin:
            targets = [item for item in targets if _member_may_cancel(item, now)]
        ids = [item["id"] for item in targets]
        # Cancelled occurrences become exceptions so series edits leave them alone.
        db.executemany(
            "UPDATE reservations SET status = 'cancelled', is_exception = 1 WHERE id = ?",
            [(item,) for item in ids],
        )
        return Outcome(
            repo.reservations_by_id(db, ids),
            previously_approved={item["id"] for item in targets if item["status"] == "approved"},
        )


# --- Edit ----------------------------------------------------------------------


def edit_reservation(
    db: sqlite3.Connection, tz: ZoneInfo, user: Account, reservation_id: str, payload: ReservationEdit
) -> Outcome:
    changes = (payload.title, payload.description, payload.space_id, payload.starts_at, payload.ends_at)
    if all(value is None for value in changes):
        raise Invalid("Aucune modification à enregistrer.")
    with transaction(db):
        row = repo.get_reservation_row(db, reservation_id)
        _ensure_not_cancelled(row)
        _ensure_member_may_change(user, row)
        if not user.is_admin and payload.scope != "one":
            raise Forbidden("Les membres peuvent modifier une demande à la fois.")
        if payload.space_id is not None:
            repo.require_space(db, payload.space_id)

        old_start, old_end = from_db_time(row["starts_at"]), from_db_time(row["ends_at"])
        new_start, new_end = payload.starts_at or old_start, payload.ends_at or old_end
        if new_end <= new_start:
            raise Invalid("La fin doit être après le début.")
        # Other occurrences move by the same wall-clock amount, so a weekly
        # 10:00 → 11:00 change stays at 11:00 across daylight-saving changes.
        start_delta = wall_clock_delta(old_start, new_start, tz)
        end_delta = wall_clock_delta(old_end, new_end, tz)
        in_series = row["series_id"] is not None

        targets = _occurrences_in_scope(db, row, payload.scope)
        for target in targets:
            if target["id"] == row["id"]:
                target_start, target_end = new_start, new_end
            else:
                target_start = shift_wall_clock(from_db_time(target["starts_at"]), start_delta, tz)
                target_end = shift_wall_clock(from_db_time(target["ends_at"]), end_delta, tz)
                if target_end <= target_start:
                    raise Invalid("Cette modification rendrait une occurrence vide.")
            if payload.scope == "one":
                # A lone change turns a series occurrence into an exception.
                original_start = target["original_start"]
                is_exception = 1 if in_series else target["is_exception"]
            else:
                # The rule itself moved: regular occurrences get a new slot.
                original_start = (
                    target["original_start"] if target["is_exception"] else to_db_time(target_start)
                )
                is_exception = target["is_exception"]
            db.execute(
                """
                UPDATE reservations
                SET title = COALESCE(?, title), description = COALESCE(?, description),
                    space_id = COALESCE(?, space_id), starts_at = ?, ends_at = ?,
                    original_start = ?, is_exception = ?
                WHERE id = ?
                """,
                (
                    payload.title.strip() if payload.title is not None else None,
                    payload.description.strip() if payload.description is not None else None,
                    payload.space_id,
                    to_db_time(target_start),
                    to_db_time(target_end),
                    original_start,
                    is_exception,
                    target["id"],
                ),
            )
        ids = [target["id"] for target in targets]
        changed = repo.reservations_by_id(db, ids)
        conflicts = repo.conflicts_for(db, changed, ids)
        _block_on_conflicts(conflicts, payload.allow_conflicts, "Cette modification crée un chevauchement.")
        return Outcome(changed, conflicts)


# --- Recurrence ----------------------------------------------------------------


def change_recurrence(
    db: sqlite3.Connection, tz: ZoneInfo, reservation_id: str, payload: RecurrenceChange
) -> Outcome:
    """Regenerate a series (or its remainder) from a new rule.

    Exceptions are preserved: an occurrence moved or cancelled on its own keeps
    its state if the new rule still produces its original day. Regular
    occurrences are reused for the new slots; extra ones are cancelled, and
    missing ones are created from the series' details.
    """
    if payload.ends_at <= payload.starts_at:
        raise Invalid("La fin doit être après le début.")
    with transaction(db):
        row = repo.get_reservation_row(db, reservation_id)
        _ensure_not_cancelled(row)
        series_id = row["series_id"]
        if series_id is None:
            raise Invalid("Cette réservation ne fait pas partie d’une série.")
        space_id = payload.space_id or row["space_id"]
        repo.require_space(db, space_id)

        rows = repo.series_rows(db, series_id)
        scope = "series" if payload.scope == "following" and row["occurrence_index"] == 0 else payload.scope
        if scope == "series":
            earlier: list[sqlite3.Row] = []
            targets = rows
            anchor_day = local_date(from_db_time(rows[0]["original_start"]), tz)
        else:
            earlier = [item for item in rows if item["occurrence_index"] < row["occurrence_index"]]
            targets = [item for item in rows if item["occurrence_index"] >= row["occurrence_index"]]
            anchor_day = local_date(payload.starts_at, tz)
        # Changing "this and following" splits off a new series.
        target_series_id = new_id() if earlier else series_id

        planned = occurrence_starts(at_local_time(anchor_day, payload.starts_at, tz), payload.recurrence, tz)
        if not planned:
            raise Invalid("La répétition ne génère aucune occurrence.")
        duration = payload.ends_at - payload.starts_at

        if target_series_id == series_id:
            db.execute(
                "UPDATE series SET recurrence_rule = ?, weekdays = ?, until_date = ? WHERE id = ?",
                (
                    payload.recurrence.frequency,
                    weekdays_text(payload.recurrence),
                    payload.recurrence.until_date.isoformat(),
                    series_id,
                ),
            )
        else:
            last_kept_day = local_date(from_db_time(earlier[-1]["original_start"]), tz)
            db.execute(
                "UPDATE series SET until_date = ? WHERE id = ?", (last_kept_day.isoformat(), series_id)
            )
            _insert_series(db, target_series_id, payload.recurrence)

        preserved_by_day: dict[date, list[sqlite3.Row]] = defaultdict(list)
        regular: list[sqlite3.Row] = []
        for item in targets:
            # When splitting, the selected occurrence starts the new series even
            # if it was an exception.
            is_split_point = scope == "following" and item["id"] == row["id"]
            if (item["is_exception"] or item["status"] == "cancelled") and not is_split_point:
                preserved_by_day[local_date(from_db_time(item["original_start"]), tz)].append(item)
            else:
                regular.append(item)
        template = next((item for item in regular if item["status"] in repo.ACTIVE_STATUSES), row)

        touched = [item["id"] for item in targets]
        placed: list[tuple[datetime, str]] = []
        used: set[str] = set()
        reusable = iter(regular)
        for start in planned:
            exception = next(
                (item for item in preserved_by_day[local_date(start, tz)] if item["id"] not in used), None
            )
            if exception is not None:
                used.add(exception["id"])
                placed.append((start, exception["id"]))
                continue
            reused = next(reusable, None)
            if reused is not None:
                item_id = reused["id"]
                db.execute(
                    """
                    UPDATE reservations
                    SET starts_at = ?, ends_at = ?, original_start = ?, space_id = ?, is_exception = 0
                    WHERE id = ?
                    """,
                    (to_db_time(start), to_db_time(start + duration), to_db_time(start), space_id, item_id),
                )
            else:
                item_id = new_id()
                touched.append(item_id)
                db.execute(
                    """
                    INSERT INTO reservations (
                        id, series_id, occurrence_index, title, description, space_id,
                        starts_at, ends_at, original_start, status, user_id, created_at
                    ) VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        target_series_id,
                        template["title"],
                        template["description"],
                        space_id,
                        to_db_time(start),
                        to_db_time(start + duration),
                        to_db_time(start),
                        template["status"] if template["status"] in repo.ACTIVE_STATUSES else "pending",
                        template["user_id"],
                        utc_now(),
                    ),
                )
            used.add(item_id)
            placed.append((start, item_id))

        for items in preserved_by_day.values():
            for item in items:
                if item["id"] not in used:
                    placed.append((from_db_time(item["original_start"]), item["id"]))
        for item in reusable:  # regular occurrences the new rule no longer needs
            db.execute(
                "UPDATE reservations SET status = 'cancelled', is_exception = 1 WHERE id = ?", (item["id"],)
            )
            placed.append((from_db_time(item["original_start"]), item["id"]))

        placed.sort()
        db.executemany(
            "UPDATE reservations SET series_id = ?, occurrence_index = ? WHERE id = ?",
            [(target_series_id, index, item_id) for index, (_, item_id) in enumerate(placed)],
        )

        changed = repo.reservations_by_id(db, touched)
        conflicts = repo.conflicts_for(db, changed, touched)
        _block_on_conflicts(conflicts, payload.allow_conflicts, "Cette répétition crée un chevauchement.")
        return Outcome(changed, conflicts)

"""HTTP routes of Créneau, under `/api/creneau`."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Response
from pydantic import AwareDatetime

from server.core.auth import AdminUser, AppMailer, AppSettings, CurrentUser, Db
from server.core.db import new_id, to_db_time, utc_now
from server.core.errors import Conflict, NotFound

from . import notifications, service
from . import repository as repo
from .models import (
    Approval,
    Cancellation,
    RecurrenceChange,
    Rejection,
    Reservation,
    ReservationCreate,
    ReservationEdit,
    ReservationResult,
    Space,
    SpaceInput,
)

router = APIRouter(prefix="/api/creneau")


def _result(outcome: service.Outcome, warnings: list[str] | None = None) -> ReservationResult:
    return ReservationResult(
        reservations=outcome.reservations, conflicts=outcome.conflicts, email_warnings=warnings or []
    )


# --- Spaces ------------------------------------------------------------------


@router.get("/spaces")
def list_spaces(_user: CurrentUser, db: Db) -> list[Space]:
    return repo.list_spaces(db)


def _save_space(db: sqlite3.Connection, statement: str, parameters: tuple[object, ...]) -> int:
    try:
        return db.execute(statement, parameters).rowcount
    except sqlite3.IntegrityError as error:
        raise Conflict("Une salle porte déjà ce nom.") from error


@router.post("/spaces", status_code=201)
def create_space(payload: SpaceInput, _admin: AdminUser, db: Db) -> Space:
    space = Space(
        id=new_id(), name=payload.name.strip(), description=payload.description.strip(), color=payload.color
    )
    _save_space(
        db,
        "INSERT INTO spaces (id, name, description, color, created_at) VALUES (?, ?, ?, ?, ?)",
        (space.id, space.name, space.description, space.color, utc_now()),
    )
    return space


@router.patch("/spaces/{space_id}")
def update_space(space_id: str, payload: SpaceInput, _admin: AdminUser, db: Db) -> Space:
    space = Space(
        id=space_id, name=payload.name.strip(), description=payload.description.strip(), color=payload.color
    )
    updated = _save_space(
        db,
        "UPDATE spaces SET name = ?, description = ?, color = ? WHERE id = ?",
        (space.name, space.description, space.color, space_id),
    )
    if updated == 0:
        raise NotFound("Salle introuvable.")
    return space


@router.delete("/spaces/{space_id}", status_code=204)
def delete_space(space_id: str, _admin: AdminUser, db: Db) -> Response:
    if db.execute("SELECT EXISTS(SELECT 1 FROM reservations WHERE space_id = ?)", (space_id,)).fetchone()[0]:
        raise Conflict("Cette salle est utilisée par des réservations.")
    if db.execute("DELETE FROM spaces WHERE id = ?", (space_id,)).rowcount == 0:
        raise NotFound("Salle introuvable.")
    return Response(status_code=204)


# --- Reading reservations ----------------------------------------------------


@router.get("/reservations")
def list_reservations(
    _user: CurrentUser,
    db: Db,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    space_id: str | None = None,
) -> list[Reservation]:
    """Active (pending and approved) reservations overlapping [start, end)."""
    conditions = ["r.status IN ('pending', 'approved')"]
    parameters: list[object] = []
    if start is not None:
        conditions.append("r.ends_at > ?")
        parameters.append(to_db_time(start))
    if end is not None:
        conditions.append("r.starts_at < ?")
        parameters.append(to_db_time(end))
    if space_id:
        conditions.append("r.space_id = ?")
        parameters.append(space_id)
    return repo.select_reservations(db, conditions, parameters)


@router.get("/reservations/pending")
def list_pending(_admin: AdminUser, db: Db) -> list[Reservation]:
    return repo.select_reservations(db, ["r.status = 'pending'"], order_by="r.created_at, r.starts_at")


@router.get("/reservations/mine")
def list_mine(user: CurrentUser, db: Db) -> list[Reservation]:
    return repo.select_reservations(
        db,
        ["r.user_id = ?", "r.status IN ('pending', 'approved', 'rejected')"],
        [user.id],
        order_by="r.starts_at DESC",
    )


# --- Changing reservations ---------------------------------------------------


@router.post("/reservations", status_code=201)
def create_reservation(
    payload: ReservationCreate, user: CurrentUser, db: Db, settings: AppSettings, mailer: AppMailer
) -> ReservationResult:
    outcome = service.create_reservation(db, settings.timezone, user, payload)
    warnings = notifications.notify_new_request(db, mailer, settings.timezone, user, outcome.reservations)
    return _result(outcome, warnings)


@router.patch("/reservations/{reservation_id}")
def edit_reservation(
    reservation_id: str, payload: ReservationEdit, user: CurrentUser, db: Db, settings: AppSettings
) -> ReservationResult:
    return _result(service.edit_reservation(db, settings.timezone, user, reservation_id, payload))


@router.put("/reservations/{reservation_id}/recurrence")
def change_recurrence(
    reservation_id: str, payload: RecurrenceChange, _admin: AdminUser, db: Db, settings: AppSettings
) -> ReservationResult:
    return _result(service.change_recurrence(db, settings.timezone, reservation_id, payload))


@router.post("/reservations/{reservation_id}/approve")
def approve(
    reservation_id: str, payload: Approval, admin: AdminUser, db: Db, settings: AppSettings, mailer: AppMailer
) -> ReservationResult:
    outcome = service.approve(db, admin, reservation_id, payload)
    warnings = notifications.notify_decision(
        db, mailer, settings.timezone, admin, "approve", outcome.reservations
    )
    return _result(outcome, warnings)


@router.post("/reservations/{reservation_id}/reject")
def reject(
    reservation_id: str,
    payload: Rejection,
    admin: AdminUser,
    db: Db,
    settings: AppSettings,
    mailer: AppMailer,
) -> ReservationResult:
    outcome = service.reject(db, admin, reservation_id, payload)
    warnings = notifications.notify_decision(
        db, mailer, settings.timezone, admin, "reject", outcome.reservations
    )
    return _result(outcome, warnings)


@router.post("/reservations/{reservation_id}/cancel")
def cancel(
    reservation_id: str,
    payload: Cancellation,
    user: CurrentUser,
    db: Db,
    settings: AppSettings,
    mailer: AppMailer,
) -> ReservationResult:
    outcome = service.cancel(db, user, reservation_id, payload)
    warnings = notifications.notify_decision(
        db, mailer, settings.timezone, user, "cancel", outcome.reservations
    )
    freed = [item for item in outcome.reservations if item.id in outcome.previously_approved]
    warnings += [
        warning
        for warning in notifications.notify_own_cancellation(db, mailer, settings.timezone, user, freed)
        if warning not in warnings
    ]
    return _result(outcome, warnings)

"""Booking emails. Sent after the transaction commits, on a best-effort basis."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Literal
from zoneinfo import ZoneInfo

from server.core.auth import Account
from server.core.db import from_db_time, placeholders
from server.core.mail import Mailer, send_notifications

from .models import Reservation

Decision = Literal["approve", "reject", "cancel"]

_DECISION_TEXT: dict[Decision, tuple[str, str]] = {
    "approve": ("Votre réservation est confirmée", "a été confirmée"),
    "reject": ("Votre demande n’a pas été retenue", "a été refusée"),
    "cancel": ("Votre réservation a été annulée", "a été annulée"),
}


def _booking_lines(reservations: list[Reservation], tz: ZoneInfo) -> str:
    lines = []
    for reservation in reservations:
        start = from_db_time(reservation.starts_at).astimezone(tz)
        end = from_db_time(reservation.ends_at).astimezone(tz)
        end_text = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%d/%m/%Y %H:%M}"
        lines.append(f"- {reservation.title} — {start:%d/%m/%Y %H:%M}–{end_text}")
    return "\n".join(lines)


def _occurrences_text(count: int) -> str:
    return "une occurrence" if count == 1 else f"{count} occurrences"


def notify_new_request(
    db: sqlite3.Connection,
    mailer: Mailer,
    tz: ZoneInfo,
    actor: Account,
    reservations: list[Reservation],
) -> list[str]:
    if not reservations:
        return []
    recipients = [
        row["email"]
        for row in db.execute(
            "SELECT email FROM users WHERE role = 'admin' AND active = 1 AND id != ?", (actor.id,)
        )
    ]
    first = reservations[0]
    body = (
        f"Bonjour,\n\n{first.organizer} a envoyé une demande pour {first.title} "
        f"({_occurrences_text(len(reservations))}) :\n\n{_booking_lines(reservations, tz)}\n\n"
        "Connectez-vous à Créneau pour la consulter."
    )
    return send_notifications(mailer, recipients, "Nouvelle demande de réservation", body, event=first.id)


def notify_own_cancellation(
    db: sqlite3.Connection,
    mailer: Mailer,
    tz: ZoneInfo,
    actor: Account,
    reservations: list[Reservation],
) -> list[str]:
    """Tell the other admins when an organizer cancels a confirmed booking of theirs."""
    own = [reservation for reservation in reservations if reservation.user_id == actor.id]
    if not own:
        return []
    recipients = [
        row["email"]
        for row in db.execute(
            "SELECT email FROM users WHERE role = 'admin' AND active = 1 AND id != ?", (actor.id,)
        )
    ]
    first = own[0]
    body = (
        f"Bonjour,\n\n{first.organizer} a annulé sa réservation « {first.title} » "
        f"({_occurrences_text(len(own))}). Ces créneaux sont de nouveau libres :\n\n"
        f"{_booking_lines(own, tz)}\n\n— Créneau"
    )
    return send_notifications(
        mailer, recipients, "Réservation annulée par son organisateur", body, event=first.id
    )


def notify_decision(
    db: sqlite3.Connection,
    mailer: Mailer,
    tz: ZoneInfo,
    actor: Account,
    decision: Decision,
    reservations: list[Reservation],
) -> list[str]:
    """Tell each organizer what happened to their bookings (not the actor themself)."""
    by_owner: dict[str, list[Reservation]] = defaultdict(list)
    for reservation in reservations:
        if reservation.user_id != actor.id:
            by_owner[reservation.user_id].append(reservation)
    if not by_owner:
        return []
    owner_ids = list(by_owner)
    emails = {
        row["id"]: row["email"]
        for row in db.execute(
            f"SELECT id, email FROM users WHERE active = 1 AND id IN ({placeholders(owner_ids)})",
            owner_ids,
        )
    }
    subject, verb = _DECISION_TEXT[decision]
    warnings: list[str] = []
    for owner_id, items in by_owner.items():
        if owner_id not in emails:
            continue
        first = items[0]
        body = (
            f"Bonjour {first.organizer},\n\nVotre demande « {first.title} » {verb} "
            f"({_occurrences_text(len(items))}) :\n\n{_booking_lines(items, tz)}"
        )
        if decision == "reject" and first.rejection_reason:
            body += f"\n\nMotif : {first.rejection_reason}"
        warnings.extend(
            warning
            for warning in send_notifications(
                mailer, [emails[owner_id]], subject, body + "\n\n— Créneau", event=first.id
            )
            if warning not in warnings
        )
    return warnings

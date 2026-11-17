from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import smtplib
import ssl
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Generator, Literal
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field

SESSION_COOKIE = "creneau_session"
SESSION_DAYS = 14
AUTH_FAILURE_LIMIT = 5
AUTH_FAILURE_WINDOW_SECONDS = 900
SMTP_TIMEOUT_SECONDS = 10
MAX_OCCURRENCES = 52
MAX_RECURRENCE_DAYS = 366
DEFAULT_DB_PATH = Path(os.environ.get("CRENEAU_DB_PATH", "data/creneau.sqlite3"))
logger = logging.getLogger(__name__)


def connect(database_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path, timeout=10, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


def initialize_database(database_path: Path) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(database_path)) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'member')),
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS invitations (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                created_by TEXT NOT NULL REFERENCES users(id),
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                redeemed_at TEXT,
                redeemed_by TEXT REFERENCES users(id),
                revoked_at TEXT
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS auth_failures (
                id INTEGER PRIMARY KEY,
                key_hash TEXT NOT NULL,
                attempted_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS auth_failures_key_time_idx
                ON auth_failures(key_hash, attempted_at);
            CREATE TABLE IF NOT EXISTS spaces (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL DEFAULT '',
                color TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS series (
                id TEXT PRIMARY KEY,
                recurrence_rule TEXT NOT NULL,
                weekdays TEXT NOT NULL DEFAULT '',
                until_date TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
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
                status TEXT NOT NULL CHECK (
                    status IN ('pending', 'approved', 'rejected', 'cancelled')
                ),
                user_id TEXT NOT NULL REFERENCES users(id),
                rejection_reason TEXT NOT NULL DEFAULT '',
                is_exception INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reservations_time_idx
                ON reservations(starts_at, ends_at, space_id);
            CREATE INDEX IF NOT EXISTS reservations_series_idx
                ON reservations(series_id, occurrence_index);
            CREATE TABLE IF NOT EXISTS decisions (
                id TEXT PRIMARY KEY,
                reservation_id TEXT NOT NULL REFERENCES reservations(id),
                admin_id TEXT NOT NULL REFERENCES users(id),
                action TEXT NOT NULL,
                comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )
        user_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(users)")
        }
        if "active" not in user_columns:
            connection.execute(
                "ALTER TABLE users ADD COLUMN active INTEGER NOT NULL DEFAULT 1"
            )
        reservation_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(reservations)")
        }
        if "original_start" not in reservation_columns:
            connection.execute("ALTER TABLE reservations ADD COLUMN original_start TEXT")
        connection.execute(
            "UPDATE reservations SET original_start = starts_at WHERE original_start IS NULL"
        )
        if connection.execute("SELECT COUNT(*) FROM spaces").fetchone()[0] == 0:
            now = utc_now()
            connection.executemany(
                "INSERT INTO spaces (id, name, description, color, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (new_id(), "Grande salle", "Pour les réunions et événements.", "#d68155", now),
                    (new_id(), "Atelier", "Un espace pour créer et apprendre.", "#759581", now),
                    (new_id(), "Salle de réunion", "Un espace calme pour se retrouver.", "#7385b8", now),
                ],
            )
        connection.commit()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return str(uuid.uuid4())


def make_password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, digest_hex = stored_hash.split("$")
        if algorithm != "scrypt":
            return False
        actual = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
        )
        return hmac.compare_digest(actual.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def session_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def auth_rate_limit_key(request: Request, identity: str | None = None) -> str:
    client_ip = request.client.host if request.client else "unknown"
    value = f"{client_ip}|{identity or ''}".encode()
    return hashlib.sha256(value).hexdigest()


def enforce_auth_rate_limit(
    connection: sqlite3.Connection,
    key_hash: str,
) -> None:
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(seconds=AUTH_FAILURE_WINDOW_SECONDS)
    connection.execute(
        "DELETE FROM auth_failures WHERE attempted_at <= ?",
        (window_start.isoformat(timespec="seconds"),),
    )
    connection.commit()
    attempts = connection.execute(
        "SELECT COUNT(*) FROM auth_failures WHERE key_hash = ? AND attempted_at > ?",
        (key_hash, window_start.isoformat(timespec="seconds")),
    ).fetchone()[0]
    if attempts >= AUTH_FAILURE_LIMIT:
        raise HTTPException(
            429,
            "Trop de tentatives. Réessayez dans quelques minutes.",
            headers={"Retry-After": str(AUTH_FAILURE_WINDOW_SECONDS)},
        )


def record_auth_failure(connection: sqlite3.Connection, key_hash: str) -> None:
    connection.execute(
        "INSERT INTO auth_failures (key_hash, attempted_at) VALUES (?, ?)",
        (key_hash, utc_now()),
    )
    connection.commit()


def clear_auth_failures(connection: sqlite3.Connection, key_hash: str) -> None:
    connection.execute("DELETE FROM auth_failures WHERE key_hash = ?", (key_hash,))


class EmailConfigurationError(Exception):
    pass


class EmailDeliveryError(Exception):
    pass


def valid_email_address(value: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value))


def send_email(recipient: str, subject: str, body: str) -> None:
    sender = os.environ.get("CRENEAU_EMAIL_FROM", "").strip()
    host = os.environ.get("CRENEAU_SMTP_HOST", "smtp-relay.gmail.com").strip()
    try:
        port = int(os.environ.get("CRENEAU_SMTP_PORT", "587"))
    except ValueError as error:
        raise EmailConfigurationError("CRENEAU_SMTP_PORT must be a valid port number.") from error
    username = os.environ.get("CRENEAU_SMTP_USERNAME", "").strip()
    password = os.environ.get("CRENEAU_SMTP_PASSWORD", "")
    if not valid_email_address(sender):
        raise EmailConfigurationError("Set CRENEAU_EMAIL_FROM to a valid Workspace sender address.")
    if not host or not 1 <= port <= 65535:
        raise EmailConfigurationError("Set a valid CRENEAU_SMTP_HOST and CRENEAU_SMTP_PORT.")
    if bool(username) != bool(password):
        raise EmailConfigurationError(
            "Set both CRENEAU_SMTP_USERNAME and CRENEAU_SMTP_PASSWORD, or neither."
        )
    if not valid_email_address(recipient):
        raise EmailConfigurationError("The recipient email address is invalid.")

    message = EmailMessage()
    message["From"] = formataddr(("Créneau", sender))
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_SECONDS) as client:
            client.ehlo()
            client.starttls(context=ssl.create_default_context())
            client.ehlo()
            if username:
                client.login(username, password)
            client.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        raise EmailDeliveryError("Google Workspace could not deliver the message.") from error


def send_notification_emails(
    recipients: list[str],
    subject: str,
    body: str,
    event: str,
) -> list[str]:
    warnings: list[str] = []
    for recipient in dict.fromkeys(recipients):
        try:
            send_email(recipient, subject, body)
        except EmailConfigurationError as error:
            logger.warning("Email configuration prevents %s notification: %s", event, error)
            warnings.append("L’action a réussi, mais la configuration e-mail est incomplète.")
            break
        except EmailDeliveryError:
            logger.exception("Email delivery failed for %s notification.", event)
            warnings.append("L’action a réussi, mais un e-mail n’a pas pu être envoyé.")
    return warnings


def invite_url(token: str) -> str:
    base_url = os.environ.get("CRENEAU_PUBLIC_URL", "").strip().rstrip("/")
    if not base_url:
        raise EmailConfigurationError("Set CRENEAU_PUBLIC_URL to the public Créneau URL.")
    parsed = urlsplit(base_url)
    if not parsed.netloc or parsed.scheme not in {"https", "http"}:
        raise EmailConfigurationError("CRENEAU_PUBLIC_URL must be an absolute HTTP or HTTPS URL.")
    if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise EmailConfigurationError("CRENEAU_PUBLIC_URL must use HTTPS outside localhost.")
    return f"{base_url}/?invite={quote(token, safe='')}"


def booking_lines(reservations: list[dict[str, object]]) -> str:
    lines = []
    for reservation in reservations:
        start = datetime.fromisoformat(str(reservation["starts_at"])).astimezone(timezone.utc)
        end = datetime.fromisoformat(str(reservation["ends_at"])).astimezone(timezone.utc)
        lines.append(
            f"- {reservation['title']} — {start:%d/%m/%Y %H:%M}–{end:%H:%M} UTC"
        )
    return "\n".join(lines)


def notify_new_booking_request(
    connection: sqlite3.Connection,
    reservations: list[dict[str, object]],
) -> list[str]:
    if not reservations:
        return []
    recipients = [
        row["email"]
        for row in connection.execute(
            "SELECT email FROM users WHERE role = 'admin' AND active = 1"
        ).fetchall()
    ]
    first = reservations[0]
    count_text = f"{len(reservations)} occurrence(s)" if len(reservations) > 1 else "une occurrence"
    body = (
        f"Bonjour,\n\n{first['organizer']} a envoyé une demande pour "
        f"{first['title']} ({count_text}) :\n\n{booking_lines(reservations)}\n\n"
        "Connectez-vous à Créneau pour la consulter."
    )
    return send_notification_emails(
        recipients,
        "Nouvelle demande de réservation",
        body,
        str(first["id"]),
    )


def notify_reservation_change(
    connection: sqlite3.Connection,
    action: str,
    reservations: list[dict[str, object]],
) -> list[str]:
    if action not in {"approve", "reject", "cancel"}:
        return []
    grouped: dict[str, list[dict[str, object]]] = {}
    for reservation in reservations:
        grouped.setdefault(str(reservation["user_id"]), []).append(reservation)
    if not grouped:
        return []
    placeholders = ",".join("?" for _ in grouped)
    users = connection.execute(
        f"SELECT id, email FROM users WHERE active = 1 AND id IN ({placeholders})",
        tuple(grouped),
    ).fetchall()
    if action == "approve":
        subject, verb = "Votre réservation est confirmée", "a été confirmée"
    elif action == "reject":
        subject, verb = "Votre demande n’a pas été retenue", "a été refusée"
    else:
        subject, verb = "Votre réservation a été annulée", "a été annulée"
    warnings: list[str] = []
    for user in users:
        items = grouped[user["id"]]
        first = items[0]
        body = (
            f"Bonjour {first['organizer']},\n\nVotre demande « {first['title']} » "
            f"{verb} ({len(items)} occurrence(s)) :\n\n{booking_lines(items)}"
        )
        if action == "reject" and first["rejection_reason"]:
            body += f"\n\nMotif : {first['rejection_reason']}"
        warnings.extend(
            send_notification_emails(
                [user["email"]],
                subject,
                body + "\n\n— Créneau",
                str(first["id"]),
            )
        )
    return warnings


def parse_datetime(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise HTTPException(422, "Date et heure invalides.") from error
    if parsed.tzinfo is None:
        raise HTTPException(422, "Le fuseau horaire est requis.")
    return parsed.astimezone(timezone.utc)


def as_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="minutes")


def safe_user(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "active": bool(row["active"]),
    }


def serialize_reservation(row: sqlite3.Row) -> dict[str, object]:
    columns = set(row.keys())
    raw_weekdays = (row["recurrence_weekdays"] or "") if "recurrence_weekdays" in columns else ""
    return {
        "id": row["id"],
        "series_id": row["series_id"],
        "occurrence_index": row["occurrence_index"],
        "title": row["title"],
        "description": row["description"],
        "space_id": row["space_id"],
        "space_name": row["space_name"],
        "space_color": row["space_color"],
        "starts_at": row["starts_at"],
        "ends_at": row["ends_at"],
        "original_start": row["original_start"],
        "status": row["status"],
        "user_id": row["user_id"],
        "organizer": row["organizer"],
        "rejection_reason": row["rejection_reason"],
        "is_exception": bool(row["is_exception"]),
        "recurrence_frequency": row["recurrence_rule"] if "recurrence_rule" in columns else None,
        "recurrence_weekdays": [
            int(day) for day in raw_weekdays.split(",") if day
        ],
        "recurrence_until": row["recurrence_until"] if "recurrence_until" in columns else None,
    }


def reservations_for(
    connection: sqlite3.Connection,
    reservation_ids: list[str] | None = None,
) -> list[dict[str, object]]:
    query = """
        SELECT r.*, s.name AS space_name, s.color AS space_color, u.name AS organizer,
               sr.recurrence_rule, sr.weekdays AS recurrence_weekdays,
               sr.until_date AS recurrence_until
        FROM reservations r
        JOIN spaces s ON s.id = r.space_id
        JOIN users u ON u.id = r.user_id
        LEFT JOIN series sr ON sr.id = r.series_id
    """
    parameters: tuple[object, ...] = ()
    if reservation_ids is not None:
        if not reservation_ids:
            return []
        placeholders = ",".join("?" for _ in reservation_ids)
        query += f" WHERE r.id IN ({placeholders})"
        parameters = tuple(reservation_ids)
    query += " ORDER BY r.starts_at, r.title"
    return [
        serialize_reservation(row)
        for row in connection.execute(query, parameters).fetchall()
    ]


def find_conflicts(
    connection: sqlite3.Connection,
    space_id: str,
    starts_at: str,
    ends_at: str,
    exclude_id: str | None = None,
) -> list[dict[str, object]]:
    query = """
        SELECT r.*, s.name AS space_name, s.color AS space_color, u.name AS organizer,
               sr.recurrence_rule, sr.weekdays AS recurrence_weekdays,
               sr.until_date AS recurrence_until
        FROM reservations r
        JOIN spaces s ON s.id = r.space_id
        JOIN users u ON u.id = r.user_id
        LEFT JOIN series sr ON sr.id = r.series_id
        WHERE r.space_id = ?
          AND r.status IN ('pending', 'approved')
          AND r.starts_at < ?
          AND r.ends_at > ?
    """
    parameters: list[object] = [space_id, ends_at, starts_at]
    if exclude_id is not None:
        query += " AND r.id != ?"
        parameters.append(exclude_id)
    query += " ORDER BY r.starts_at"
    return [
        serialize_reservation(row)
        for row in connection.execute(query, parameters).fetchall()
    ]


def get_connection(request: Request) -> Generator[sqlite3.Connection, None, None]:
    with closing(connect(request.app.state.database_path)) as connection:
        yield connection


def current_user(
    request: Request,
    connection: sqlite3.Connection = Depends(get_connection),
) -> sqlite3.Row:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(401, "Connectez-vous pour continuer.")
    row = connection.execute(
        """
        SELECT u.* FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1
        """,
        (session_hash(token), utc_now()),
    ).fetchone()
    if row is None:
        raise HTTPException(401, "Votre session a expiré. Reconnectez-vous.")
    return row


def admin_user(user: sqlite3.Row = Depends(current_user)) -> sqlite3.Row:
    if user["role"] != "admin":
        raise HTTPException(403, "Cette action est réservée à l'administration.")
    return user


def create_session(
    connection: sqlite3.Connection,
    user_id: str,
    response: Response,
) -> None:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    connection.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (session_hash(token), user_id, expires_at.isoformat(timespec="seconds")),
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=os.environ.get("CRENEAU_COOKIE_SECURE", "").lower() == "true",
        samesite="lax",
        max_age=SESSION_DAYS * 24 * 60 * 60,
        path="/",
    )


class RegisterInput(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    invite_token: str | None = Field(default=None, min_length=16, max_length=256)


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class MemberStatusInput(BaseModel):
    active: bool


class InvitationEmailInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    token: str = Field(min_length=16, max_length=256)


class SpaceInput(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=300)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class RecurrenceInput(BaseModel):
    frequency: Literal["weekly", "biweekly", "custom"]
    weekdays: list[int] = Field(default_factory=list)
    until_date: date


class ReservationInput(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    space_id: str
    starts_at: str
    ends_at: str
    recurrence: RecurrenceInput | None = None


class ReservationUpdate(BaseModel):
    action: Literal["approve", "reject", "cancel", "move", "edit", "recurrence"]
    scope: Literal["one", "following", "series"] = "one"
    starts_at: str | None = None
    ends_at: str | None = None
    space_id: str | None = None
    title: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    rejection_reason: str = Field(default="", max_length=500)
    allow_conflicts: bool = False
    recurrence: RecurrenceInput | None = None


class CreateSpaceInput(SpaceInput):
    pass


def recurrence_starts(
    start: datetime,
    recurrence: RecurrenceInput | None,
) -> list[datetime]:
    if recurrence is None:
        return [start]
    if recurrence.until_date < start.date():
        raise HTTPException(422, "La fin de la récurrence doit suivre son début.")
    if (recurrence.until_date - start.date()).days > MAX_RECURRENCE_DAYS:
        raise HTTPException(422, "La récurrence ne peut pas dépasser un an.")
    if recurrence.frequency == "custom":
        if not recurrence.weekdays or any(day < 0 or day > 6 for day in recurrence.weekdays):
            raise HTTPException(422, "Choisissez au moins un jour de la semaine.")
        selected_weekdays = set(recurrence.weekdays)
    else:
        selected_weekdays = {start.weekday()}

    occurrence_dates: list[datetime] = []
    current_date = start.date()
    while current_date <= recurrence.until_date:
        day_delta = (current_date - start.date()).days
        if recurrence.frequency == "weekly":
            matches = day_delta % 7 == 0
        elif recurrence.frequency == "biweekly":
            matches = day_delta % 14 == 0
        else:
            matches = current_date.weekday() in selected_weekdays
        if matches:
            occurrence_dates.append(
                datetime.combine(current_date, start.timetz()).astimezone(timezone.utc)
            )
            if len(occurrence_dates) > MAX_OCCURRENCES:
                raise HTTPException(422, "La série est limitée à 52 occurrences.")
        current_date += timedelta(days=1)
    return occurrence_dates


def replace_series_recurrence(
    connection: sqlite3.Connection,
    reservation: sqlite3.Row,
    payload: ReservationUpdate,
) -> list[str]:
    if reservation["series_id"] is None or payload.recurrence is None:
        raise HTTPException(422, "Choisissez une série et une nouvelle répétition.")
    if payload.scope == "one":
        raise HTTPException(422, "Choisissez les occurrences suivantes ou toute la série.")
    if payload.starts_at is None or payload.ends_at is None:
        raise HTTPException(422, "Le début et la fin sont requis.")

    requested_start = parse_datetime(payload.starts_at)
    requested_end = parse_datetime(payload.ends_at)
    if requested_end <= requested_start:
        raise HTTPException(422, "La fin doit être après le début.")
    space_id = payload.space_id or reservation["space_id"]
    if not connection.execute(
        "SELECT EXISTS(SELECT 1 FROM spaces WHERE id = ?)",
        (space_id,),
    ).fetchone()[0]:
        raise HTTPException(404, "Salle introuvable.")

    series_id = reservation["series_id"]
    all_rows = connection.execute(
        "SELECT * FROM reservations WHERE series_id = ? ORDER BY occurrence_index",
        (series_id,),
    ).fetchall()
    if not all_rows:
        raise HTTPException(404, "Série introuvable.")

    actual_scope = "series" if payload.scope == "following" and reservation["occurrence_index"] == 0 else payload.scope
    if actual_scope == "series":
        prefix: list[sqlite3.Row] = []
        targets = list(all_rows)
        first_start = parse_datetime(all_rows[0]["original_start"] or all_rows[0]["starts_at"])
        anchor_date = first_start.date()
        target_series_id = series_id
    else:
        prefix = [
            row for row in all_rows
            if row["occurrence_index"] < reservation["occurrence_index"]
        ]
        targets = [
            row for row in all_rows
            if row["occurrence_index"] >= reservation["occurrence_index"]
        ]
        anchor_date = requested_start.date()
        target_series_id = new_id() if prefix else series_id

    series_start = datetime.combine(anchor_date, requested_start.timetz())
    planned_starts = recurrence_starts(series_start, payload.recurrence)
    if not planned_starts:
        raise HTTPException(422, "La répétition ne génère aucune occurrence.")
    duration = requested_end - requested_start
    recurrence = payload.recurrence
    weekdays = ",".join(
        str(day) for day in sorted(set(recurrence.weekdays))
    ) if recurrence.frequency == "custom" else ""

    if target_series_id == series_id:
        connection.execute(
            "UPDATE series SET recurrence_rule = ?, weekdays = ?, until_date = ? WHERE id = ?",
            (recurrence.frequency, weekdays, recurrence.until_date.isoformat(), series_id),
        )
    else:
        previous_start = parse_datetime(prefix[-1]["original_start"] or prefix[-1]["starts_at"])
        connection.execute(
            "UPDATE series SET until_date = ? WHERE id = ?",
            (previous_start.date().isoformat(), series_id),
        )
        connection.execute(
            """
            INSERT INTO series (id, recurrence_rule, weekdays, until_date, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                target_series_id,
                recurrence.frequency,
                weekdays,
                recurrence.until_date.isoformat(),
                utc_now(),
            ),
        )

    selected_id = reservation["id"]
    exceptions: list[sqlite3.Row] = []
    normal_rows: list[sqlite3.Row] = []
    for row in targets:
        is_selected_following = actual_scope == "following" and row["id"] == selected_id
        if (row["is_exception"] or row["status"] == "cancelled") and not is_selected_following:
            exceptions.append(row)
        else:
            normal_rows.append(row)

    template = next(
        (row for row in normal_rows if row["status"] in {"pending", "approved"}),
        next((row for row in targets if row["id"] == selected_id), targets[0]),
    )
    exceptions_by_date: dict[date, list[sqlite3.Row]] = {}
    for row in exceptions:
        original_start = parse_datetime(row["original_start"] or row["starts_at"])
        exceptions_by_date.setdefault(original_start.date(), []).append(row)

    used_ids: set[str] = set()
    planned_items: list[tuple[str, datetime, int]] = []
    normal_index = 0
    all_ids = [str(row["id"]) for row in targets]
    for index, planned_start in enumerate(planned_starts):
        matching = exceptions_by_date.get(planned_start.date(), [])
        exception = next((row for row in matching if row["id"] not in used_ids), None)
        if exception is not None:
            item_id = str(exception["id"])
            used_ids.add(item_id)
            connection.execute(
                "UPDATE reservations SET series_id = ? WHERE id = ?",
                (target_series_id, item_id),
            )
        else:
            while normal_index < len(normal_rows) and normal_rows[normal_index]["id"] in used_ids:
                normal_index += 1
            occurrence_end = planned_start + duration
            if normal_index < len(normal_rows):
                row = normal_rows[normal_index]
                normal_index += 1
                item_id = str(row["id"])
                used_ids.add(item_id)
                connection.execute(
                    """
                    UPDATE reservations
                    SET series_id = ?, starts_at = ?, ends_at = ?, original_start = ?,
                        space_id = ?, is_exception = 0, occurrence_index = ?
                    WHERE id = ?
                    """,
                    (
                        target_series_id,
                        as_utc(planned_start),
                        as_utc(occurrence_end),
                        as_utc(planned_start),
                        space_id,
                        index,
                        item_id,
                    ),
                )
            else:
                item_id = new_id()
                connection.execute(
                    """
                    INSERT INTO reservations (
                        id, series_id, occurrence_index, title, description, space_id,
                        starts_at, ends_at, original_start, status, user_id,
                        rejection_reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        target_series_id,
                        index,
                        template["title"],
                        template["description"],
                        space_id,
                        as_utc(planned_start),
                        as_utc(occurrence_end),
                        as_utc(planned_start),
                        template["status"] if template["status"] in {"pending", "approved"} else "pending",
                        template["user_id"],
                        "",
                        utc_now(),
                    ),
                )
                all_ids.append(item_id)
        planned_items.append((item_id, planned_start, index))

    extra_items: list[tuple[str, datetime, int]] = []
    for row in exceptions:
        item_id = str(row["id"])
        if item_id in used_ids:
            continue
        original_start = parse_datetime(row["original_start"] or row["starts_at"])
        connection.execute(
            "UPDATE reservations SET series_id = ? WHERE id = ?",
            (target_series_id, item_id),
        )
        extra_items.append((item_id, original_start, int(row["occurrence_index"])))
        used_ids.add(item_id)

    for row in normal_rows:
        item_id = str(row["id"])
        if item_id in used_ids:
            continue
        original_start = parse_datetime(row["original_start"] or row["starts_at"])
        connection.execute(
            """
            UPDATE reservations
            SET series_id = ?, status = 'cancelled', is_exception = 1
            WHERE id = ?
            """,
            (target_series_id, item_id),
        )
        extra_items.append((item_id, original_start, int(row["occurrence_index"])))
        used_ids.add(item_id)

    ordered_items = sorted(
        planned_items + extra_items,
        key=lambda item: (item[1], item[2], item[0]),
    )
    for occurrence_index, (item_id, _, _) in enumerate(ordered_items):
        connection.execute(
            "UPDATE reservations SET series_id = ?, occurrence_index = ? WHERE id = ?",
            (target_series_id, occurrence_index, item_id),
        )
    return all_ids


def active_occurrences(
    connection: sqlite3.Connection,
    reservation: sqlite3.Row,
    scope: str,
) -> list[sqlite3.Row]:
    if reservation["series_id"] is None or scope == "one":
        return [reservation]
    if scope == "following":
        rows = connection.execute(
            """
            SELECT * FROM reservations
            WHERE series_id = ? AND occurrence_index >= ?
              AND status != 'cancelled'
              AND (is_exception = 0 OR id = ?)
            ORDER BY occurrence_index
            """,
            (
                reservation["series_id"],
                reservation["occurrence_index"],
                reservation["id"],
            ),
        ).fetchall()
        return list(rows) or [reservation]
    rows = connection.execute(
        """
        SELECT * FROM reservations
        WHERE series_id = ? AND status != 'cancelled' AND is_exception = 0
        ORDER BY occurrence_index
        """,
        (reservation["series_id"],),
    ).fetchall()
    return list(rows) or [reservation]


def create_app(database_path: Path = DEFAULT_DB_PATH) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        initialize_database(app.state.database_path)
        yield

    app = FastAPI(title="Créneau", version="0.1.0", lifespan=lifespan)
    app.state.database_path = database_path

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/ready")
    def readiness(request: Request) -> dict[str, str]:
        database_path = request.app.state.database_path
        if not database_path.is_file():
            raise HTTPException(503, "La base de données n’est pas disponible.")
        try:
            with closing(connect(database_path)) as connection:
                connection.execute("SELECT COUNT(*) FROM users").fetchone()
        except (OSError, sqlite3.Error) as error:
            logger.exception("Créneau database readiness check failed.")
            raise HTTPException(503, "La base de données n’est pas disponible.") from error
        return {"status": "ready"}

    @app.get("/api/session")
    def get_session(
        request: Request,
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, object]:
        token = request.cookies.get(SESSION_COOKIE)
        user = None
        if token:
            row = connection.execute(
                """
                SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1
                """,
                (session_hash(token), utc_now()),
            ).fetchone()
            if row:
                user = safe_user(row)
        has_users = connection.execute("SELECT EXISTS(SELECT 1 FROM users)").fetchone()[0]
        return {"user": user, "has_users": bool(has_users)}

    @app.post("/api/auth/register")
    def register(
        payload: RegisterInput,
        request: Request,
        response: Response,
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, object]:
        email = payload.email.strip().lower()
        if not valid_email_address(email):
            raise HTTPException(422, "Adresse e-mail invalide.")
        rate_key = auth_rate_limit_key(request)
        enforce_auth_rate_limit(connection, rate_key)
        try:
            connection.execute("BEGIN IMMEDIATE")
            has_users = connection.execute("SELECT EXISTS(SELECT 1 FROM users)").fetchone()[0]
            invitation = None
            if has_users:
                if payload.invite_token is None:
                    connection.rollback()
                    record_auth_failure(connection, rate_key)
                    raise HTTPException(403, "L’inscription se fait uniquement sur invitation.")
                invitation = connection.execute(
                    """
                    SELECT id FROM invitations
                    WHERE token_hash = ? AND redeemed_at IS NULL
                      AND revoked_at IS NULL AND expires_at > ?
                    """,
                    (session_hash(payload.invite_token), utc_now()),
                ).fetchone()
                if invitation is None:
                    connection.rollback()
                    record_auth_failure(connection, rate_key)
                    raise HTTPException(400, "Cette invitation est invalide, expirée ou déjà utilisée.")
            role = "member" if has_users else "admin"
            user_id = new_id()
            name = payload.name.strip()
            connection.execute(
                """
                INSERT INTO users (id, name, email, password_hash, role, active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    user_id,
                    name,
                    email,
                    make_password_hash(payload.password),
                    role,
                    utc_now(),
                ),
            )
            if invitation is not None:
                redemption = connection.execute(
                    """
                    UPDATE invitations SET redeemed_at = ?, redeemed_by = ?
                    WHERE id = ? AND redeemed_at IS NULL AND revoked_at IS NULL
                      AND expires_at > ?
                    """,
                    (utc_now(), user_id, invitation["id"], utc_now()),
                )
                if redemption.rowcount != 1:
                    connection.rollback()
                    record_auth_failure(connection, rate_key)
                    raise HTTPException(
                        400,
                        "Cette invitation est invalide, expirée ou déjà utilisée.",
                    )
            clear_auth_failures(connection, rate_key)
            create_session(connection, user_id, response)
            connection.commit()
        except sqlite3.IntegrityError as error:
            connection.rollback()
            record_auth_failure(connection, rate_key)
            raise HTTPException(409, "Cette adresse e-mail est déjà utilisée.") from error
        return {
            "user": {
                "id": user_id,
                "name": name,
                "email": email,
                "role": role,
                "active": True,
            }
        }

    @app.post("/api/auth/login")
    def login(
        payload: LoginInput,
        request: Request,
        response: Response,
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, object]:
        email = payload.email.strip().lower()
        rate_key = auth_rate_limit_key(request, email)
        enforce_auth_rate_limit(connection, rate_key)
        row = connection.execute(
            "SELECT * FROM users WHERE email = ?",
            (email,),
        ).fetchone()
        if row is None or not verify_password(payload.password, row["password_hash"]):
            record_auth_failure(connection, rate_key)
            raise HTTPException(401, "Adresse e-mail ou mot de passe incorrect.")
        if not row["active"]:
            record_auth_failure(connection, rate_key)
            raise HTTPException(403, "Ce compte a été désactivé. Contactez l’administration du lieu.")
        clear_auth_failures(connection, rate_key)
        create_session(connection, row["id"], response)
        connection.commit()
        return {"user": safe_user(row)}

    @app.post("/api/auth/logout", status_code=204)
    def logout(
        request: Request,
        response: Response,
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> Response:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (session_hash(token),))
            connection.commit()
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax")
        response.status_code = 204
        return response

    @app.post("/api/invitations", status_code=201)
    def create_invitation(
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, str]:
        token = secrets.token_urlsafe(32)
        invitation = {
            "id": new_id(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(
                timespec="seconds"
            ),
        }
        connection.execute(
            """
            INSERT INTO invitations (id, token_hash, created_by, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                invitation["id"],
                session_hash(token),
                user["id"],
                utc_now(),
                invitation["expires_at"],
            ),
        )
        connection.commit()
        return {**invitation, "token": token}

    @app.get("/api/invitations")
    def list_invitations(
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> list[dict[str, str | None]]:
        del user
        rows = connection.execute(
            """
            SELECT id, created_at, expires_at, redeemed_at, revoked_at
            FROM invitations
            ORDER BY created_at DESC
            LIMIT 50
            """
        ).fetchall()
        return [dict(row) for row in rows]

    @app.delete("/api/invitations/{invitation_id}", status_code=204)
    def revoke_invitation(
        invitation_id: str,
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> Response:
        del user
        invitation = connection.execute(
            "SELECT redeemed_at, revoked_at FROM invitations WHERE id = ?",
            (invitation_id,),
        ).fetchone()
        if invitation is None:
            raise HTTPException(404, "Invitation introuvable.")
        if invitation["redeemed_at"] is not None:
            raise HTTPException(409, "Cette invitation a déjà été utilisée.")
        if invitation["revoked_at"] is None:
            connection.execute(
                "UPDATE invitations SET revoked_at = ? WHERE id = ?",
                (utc_now(), invitation_id),
            )
            connection.commit()
        return Response(status_code=204)

    @app.post("/api/invitations/{invitation_id}/email")
    def email_invitation(
        invitation_id: str,
        payload: InvitationEmailInput,
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, bool]:
        del user
        email = payload.email.strip().lower()
        if not valid_email_address(email):
            raise HTTPException(422, "Adresse e-mail invalide.")
        invitation = connection.execute(
            """
            SELECT token_hash, expires_at, redeemed_at, revoked_at
            FROM invitations WHERE id = ?
            """,
            (invitation_id,),
        ).fetchone()
        if invitation is None:
            raise HTTPException(404, "Invitation introuvable.")
        if not hmac.compare_digest(invitation["token_hash"], session_hash(payload.token)):
            raise HTTPException(403, "Le lien d’invitation ne correspond pas.")
        if (
            invitation["redeemed_at"] is not None
            or invitation["revoked_at"] is not None
            or invitation["expires_at"] <= utc_now()
        ):
            raise HTTPException(409, "Cette invitation n’est plus utilisable.")
        try:
            url = invite_url(payload.token)
            send_email(
                email,
                "Votre invitation à rejoindre Créneau",
                (
                    "Bonjour,\n\nVous êtes invité à rejoindre l’agenda partagé Créneau.\n\n"
                    f"Créez votre compte avec ce lien à usage unique :\n{url}\n\n"
                    "Ce lien expire dans 7 jours.\n\n— Créneau"
                ),
            )
        except EmailConfigurationError as error:
            logger.warning("Invitation email configuration is incomplete: %s", error)
            raise HTTPException(
                503,
                "La messagerie n’est pas configurée. Le lien reste utilisable.",
            ) from error
        except EmailDeliveryError as error:
            logger.exception("Invitation email delivery failed for invitation %s.", invitation_id)
            raise HTTPException(
                502,
                "L’e-mail n’a pas pu être envoyé. Le lien reste utilisable.",
            ) from error
        return {"sent": True}

    @app.get("/api/members")
    def list_members(
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> list[dict[str, object]]:
        del user
        rows = connection.execute(
            """
            SELECT id, name, email, role, active, created_at
            FROM users
            ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END, name COLLATE NOCASE
            """
        ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "email": row["email"],
                "role": row["role"],
                "active": bool(row["active"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    @app.patch("/api/members/{member_id}")
    def update_member_status(
        member_id: str,
        payload: MemberStatusInput,
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, object]:
        member = connection.execute(
            "SELECT * FROM users WHERE id = ?",
            (member_id,),
        ).fetchone()
        if member is None:
            raise HTTPException(404, "Membre introuvable.")
        if member["role"] != "member":
            raise HTTPException(409, "Un compte administrateur ne peut pas être désactivé ici.")
        if member_id == user["id"]:
            raise HTTPException(409, "Vous ne pouvez pas désactiver votre propre compte.")
        connection.execute(
            "UPDATE users SET active = ? WHERE id = ?",
            (int(payload.active), member_id),
        )
        if not payload.active:
            connection.execute("DELETE FROM sessions WHERE user_id = ?", (member_id,))
        connection.commit()
        return {
            "id": member["id"],
            "name": member["name"],
            "email": member["email"],
            "role": member["role"],
            "active": payload.active,
            "created_at": member["created_at"],
        }

    @app.get("/api/spaces")
    def list_spaces(connection: sqlite3.Connection = Depends(get_connection)) -> list[dict[str, str]]:
        return [
            dict(row)
            for row in connection.execute(
                "SELECT id, name, description, color FROM spaces ORDER BY name"
            ).fetchall()
        ]

    @app.post("/api/spaces", status_code=201)
    def add_space(
        payload: CreateSpaceInput,
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, str]:
        del user
        space = {
            "id": new_id(),
            "name": payload.name.strip(),
            "description": payload.description.strip(),
            "color": payload.color,
        }
        try:
            connection.execute(
                "INSERT INTO spaces (id, name, description, color, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (*space.values(), utc_now()),
            )
            connection.commit()
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, "Une salle porte déjà ce nom.") from error
        return space

    @app.patch("/api/spaces/{space_id}")
    def update_space(
        space_id: str,
        payload: SpaceInput,
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, str]:
        del user
        try:
            cursor = connection.execute(
                "UPDATE spaces SET name = ?, description = ?, color = ? WHERE id = ?",
                (payload.name.strip(), payload.description.strip(), payload.color, space_id),
            )
            if cursor.rowcount == 0:
                raise HTTPException(404, "Salle introuvable.")
            connection.commit()
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, "Une salle porte déjà ce nom.") from error
        return {"id": space_id, "name": payload.name.strip(), "description": payload.description.strip(), "color": payload.color}

    @app.delete("/api/spaces/{space_id}", status_code=204)
    def delete_space(
        space_id: str,
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> Response:
        del user
        if connection.execute(
            "SELECT EXISTS(SELECT 1 FROM reservations WHERE space_id = ?)",
            (space_id,),
        ).fetchone()[0]:
            raise HTTPException(409, "Cette salle est utilisée par des réservations.")
        cursor = connection.execute("DELETE FROM spaces WHERE id = ?", (space_id,))
        if cursor.rowcount == 0:
            raise HTTPException(404, "Salle introuvable.")
        connection.commit()
        return Response(status_code=204)

    @app.get("/api/reservations")
    def list_reservations(
        from_date: str | None = None,
        to_date: str | None = None,
        space_id: str | None = None,
        status: str | None = None,
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> list[dict[str, object]]:
        conditions = ["r.status IN ('pending', 'approved')"]
        parameters: list[object] = []
        if from_date:
            conditions.append("r.ends_at > ?")
            parameters.append(as_utc(parse_datetime(from_date)))
        if to_date:
            conditions.append("r.starts_at < ?")
            parameters.append(as_utc(parse_datetime(to_date)))
        if space_id:
            conditions.append("r.space_id = ?")
            parameters.append(space_id)
        if status in {"pending", "approved"}:
            conditions.append("r.status = ?")
            parameters.append(status)
        query = """
            SELECT r.*, s.name AS space_name, s.color AS space_color, u.name AS organizer,
                   sr.recurrence_rule, sr.weekdays AS recurrence_weekdays,
                   sr.until_date AS recurrence_until
            FROM reservations r
            JOIN spaces s ON s.id = r.space_id
            JOIN users u ON u.id = r.user_id
            LEFT JOIN series sr ON sr.id = r.series_id
            WHERE
        """ + " AND ".join(conditions) + " ORDER BY r.starts_at, r.title"
        return [
            serialize_reservation(row)
            for row in connection.execute(query, parameters).fetchall()
        ]

    @app.post("/api/reservations", status_code=201)
    def create_reservation(
        payload: ReservationInput,
        user: sqlite3.Row = Depends(current_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, object]:
        starts_at = parse_datetime(payload.starts_at)
        ends_at = parse_datetime(payload.ends_at)
        if ends_at <= starts_at:
            raise HTTPException(422, "La fin doit être après le début.")
        if connection.execute(
            "SELECT EXISTS(SELECT 1 FROM spaces WHERE id = ?)",
            (payload.space_id,),
        ).fetchone()[0] == 0:
            raise HTTPException(404, "Salle introuvable.")

        occurrence_starts = recurrence_starts(starts_at, payload.recurrence)
        duration = ends_at - starts_at
        series_id = new_id() if payload.recurrence else None
        if payload.recurrence and series_id:
            connection.execute(
                "INSERT INTO series (id, recurrence_rule, weekdays, until_date, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    series_id,
                    payload.recurrence.frequency,
                    ",".join(str(day) for day in sorted(set(payload.recurrence.weekdays))),
                    payload.recurrence.until_date.isoformat(),
                    utc_now(),
                ),
            )
        ids: list[str] = []
        conflict_map: dict[str, dict[str, object]] = {}
        for index, occurrence_start in enumerate(occurrence_starts):
            occurrence_end = occurrence_start + duration
            reservation_id = new_id()
            ids.append(reservation_id)
            connection.execute(
                """
                INSERT INTO reservations (
                    id, series_id, occurrence_index, title, description, space_id,
                    starts_at, ends_at, original_start, status, user_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    reservation_id,
                    series_id,
                    index,
                    payload.title.strip(),
                    payload.description.strip(),
                    payload.space_id,
                    as_utc(occurrence_start),
                    as_utc(occurrence_end),
                    as_utc(occurrence_start),
                    user["id"],
                    utc_now(),
                ),
            )
            for conflict in find_conflicts(
                connection,
                payload.space_id,
                as_utc(occurrence_start),
                as_utc(occurrence_end),
                reservation_id,
            ):
                conflict_map[str(conflict["id"])] = conflict
        connection.commit()
        changed = reservations_for(connection, ids)
        email_warnings = notify_new_booking_request(connection, changed)
        return {
            "reservations": changed,
            "conflicts": list(conflict_map.values()),
            "email_warnings": email_warnings,
        }

    @app.patch("/api/reservations/{reservation_id}")
    def update_reservation(
        reservation_id: str,
        payload: ReservationUpdate,
        user: sqlite3.Row = Depends(current_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> dict[str, object]:
        reservation = connection.execute(
            "SELECT * FROM reservations WHERE id = ?",
            (reservation_id,),
        ).fetchone()
        if reservation is None:
            raise HTTPException(404, "Réservation introuvable.")
        if reservation["status"] == "cancelled":
            raise HTTPException(409, "Cette réservation a déjà été annulée.")
        is_admin = user["role"] == "admin"
        owns_reservation = reservation["user_id"] == user["id"]
        if payload.action in {"approve", "reject", "move", "recurrence"} and not is_admin:
            raise HTTPException(403, "Cette action est réservée à l'administration.")
        if payload.action in {"edit", "cancel"} and not is_admin and (
            not owns_reservation or reservation["status"] != "pending"
        ):
            raise HTTPException(403, "Vous pouvez modifier uniquement vos demandes en attente.")
        if payload.action == "move" and not is_admin:
            raise HTTPException(403, "Cette action est réservée à l'administration.")
        if payload.action == "edit" and is_admin is False and payload.scope != "one":
            raise HTTPException(403, "Les membres peuvent modifier une demande à la fois.")

        if payload.action == "recurrence":
            targets: list[sqlite3.Row] = []
            target_ids: list[str] = []
        else:
            targets = active_occurrences(connection, reservation, payload.scope)
            target_ids = [row["id"] for row in targets]
        if payload.action in {"approve", "reject"}:
            targets = [target for target in targets if target["status"] == "pending"]
            if not targets:
                raise HTTPException(409, "Aucune demande en attente dans cette sélection.")
            target_ids = [row["id"] for row in targets]
        if payload.action == "approve":
            conflicts: dict[str, dict[str, object]] = {}
            for target in targets:
                for conflict in find_conflicts(
                    connection,
                    target["space_id"],
                    target["starts_at"],
                    target["ends_at"],
                    target["id"],
                ):
                    if conflict["id"] not in target_ids:
                        conflicts[str(conflict["id"])] = conflict
            if conflicts and not payload.allow_conflicts:
                raise HTTPException(
                    409,
                    detail={
                        "message": "Des réservations se chevauchent.",
                        "conflicts": list(conflicts.values()),
                    },
                )
            for target in targets:
                connection.execute(
                    "UPDATE reservations SET status = 'approved', rejection_reason = '' WHERE id = ?",
                    (target["id"],),
                )
                connection.execute(
                    "INSERT INTO decisions (id, reservation_id, admin_id, action, created_at) "
                    "VALUES (?, ?, ?, 'approved', ?)",
                    (new_id(), target["id"], user["id"], utc_now()),
                )
        elif payload.action == "reject":
            for target in targets:
                connection.execute(
                    "UPDATE reservations SET status = 'rejected', rejection_reason = ? WHERE id = ?",
                    (payload.rejection_reason.strip(), target["id"]),
                )
                connection.execute(
                    "INSERT INTO decisions (id, reservation_id, admin_id, action, comment, created_at) "
                    "VALUES (?, ?, ?, 'rejected', ?, ?)",
                    (new_id(), target["id"], user["id"], payload.rejection_reason.strip(), utc_now()),
                )
        elif payload.action == "cancel":
            for target in targets:
                connection.execute(
                    "UPDATE reservations SET status = 'cancelled', is_exception = 1 WHERE id = ?",
                    (target["id"],),
                )
        elif payload.action == "recurrence":
            target_ids = replace_series_recurrence(connection, reservation, payload)
        elif payload.action in {"move", "edit"}:
            if payload.action == "move":
                if not payload.starts_at or not payload.ends_at:
                    raise HTTPException(422, "Le début et la fin sont requis.")
                new_start = parse_datetime(payload.starts_at)
                new_end = parse_datetime(payload.ends_at)
                if new_end <= new_start:
                    raise HTTPException(422, "La fin doit être après le début.")
                space_id = payload.space_id or reservation["space_id"]
                if connection.execute(
                    "SELECT EXISTS(SELECT 1 FROM spaces WHERE id = ?)",
                    (space_id,),
                ).fetchone()[0] == 0:
                    raise HTTPException(404, "Salle introuvable.")
                shift = new_start - parse_datetime(reservation["starts_at"])
                for target in targets:
                    if payload.scope == "one":
                        target_start = new_start
                        target_end = new_end
                    else:
                        target_start = parse_datetime(target["starts_at"]) + shift
                        target_end = parse_datetime(target["ends_at"]) + shift
                    connection.execute(
                        """
                        UPDATE reservations
                        SET starts_at = ?, ends_at = ?, original_start = ?,
                            space_id = ?, is_exception = ?
                        WHERE id = ?
                        """,
                        (
                            as_utc(target_start),
                            as_utc(target_end),
                            (
                                as_utc(target_start)
                                if payload.scope != "one" and not target["is_exception"]
                                else target["original_start"]
                            ),
                            space_id,
                            1 if payload.scope == "one" else target["is_exception"],
                            target["id"],
                        ),
                    )
            else:
                if all(
                    value is None
                    for value in (
                        payload.title,
                        payload.description,
                        payload.starts_at,
                        payload.ends_at,
                        payload.space_id,
                    )
                ):
                    raise HTTPException(422, "Aucune modification à enregistrer.")
                for target in targets:
                    target_start = (
                        parse_datetime(payload.starts_at)
                        if payload.starts_at is not None
                        else parse_datetime(target["starts_at"])
                    )
                    target_end = (
                        parse_datetime(payload.ends_at)
                        if payload.ends_at is not None
                        else parse_datetime(target["ends_at"])
                    )
                    if target_end <= target_start:
                        raise HTTPException(422, "La fin doit être après le début.")
                    target_space = payload.space_id or target["space_id"]
                    if connection.execute(
                        "SELECT EXISTS(SELECT 1 FROM spaces WHERE id = ?)",
                        (target_space,),
                    ).fetchone()[0] == 0:
                        raise HTTPException(404, "Salle introuvable.")
                    connection.execute(
                        """
                        UPDATE reservations
                        SET title = COALESCE(?, title),
                            description = COALESCE(?, description),
                            starts_at = ?,
                            ends_at = ?,
                            original_start = CASE WHEN ? = 1 THEN ? ELSE original_start END,
                            space_id = ?,
                            is_exception = CASE WHEN ? = 1 THEN 1 ELSE is_exception END
                        WHERE id = ?
                        """,
                        (
                            payload.title.strip() if payload.title is not None else None,
                            payload.description.strip() if payload.description is not None else None,
                            as_utc(target_start),
                            as_utc(target_end),
                            int(payload.scope != "one" and not target["is_exception"]),
                            as_utc(target_start),
                            target_space,
                            int(payload.scope == "one" and reservation["series_id"] is not None),
                            target["id"],
                        ),
                    )

        changed = reservations_for(connection, target_ids)
        conflicts_after_change: dict[str, dict[str, object]] = {}
        if payload.action in {"move", "edit", "recurrence"}:
            for changed_item in changed:
                for conflict in find_conflicts(
                    connection,
                    str(changed_item["space_id"]),
                    str(changed_item["starts_at"]),
                    str(changed_item["ends_at"]),
                    str(changed_item["id"]),
                ):
                    if conflict["id"] not in target_ids:
                        conflicts_after_change[str(conflict["id"])] = conflict
            if conflicts_after_change and not payload.allow_conflicts:
                connection.rollback()
                raise HTTPException(
                    409,
                    detail={
                        "message": "Ce déplacement crée un chevauchement.",
                        "conflicts": list(conflicts_after_change.values()),
                    },
                )
        connection.commit()
        email_warnings = notify_reservation_change(connection, payload.action, changed)
        return {
            "reservations": changed,
            "conflicts": list(conflicts_after_change.values()),
            "email_warnings": email_warnings,
        }

    @app.get("/api/requests")
    def list_requests(
        user: sqlite3.Row = Depends(admin_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> list[dict[str, object]]:
        del user
        query = """
            SELECT r.*, s.name AS space_name, s.color AS space_color, u.name AS organizer,
                   sr.recurrence_rule, sr.weekdays AS recurrence_weekdays,
                   sr.until_date AS recurrence_until
            FROM reservations r
            JOIN spaces s ON s.id = r.space_id
            JOIN users u ON u.id = r.user_id
            LEFT JOIN series sr ON sr.id = r.series_id
            WHERE r.status = 'pending'
            ORDER BY r.created_at, r.starts_at
        """
        return [
            serialize_reservation(row)
            for row in connection.execute(query).fetchall()
        ]

    @app.get("/api/my-reservations")
    def my_reservations(
        user: sqlite3.Row = Depends(current_user),
        connection: sqlite3.Connection = Depends(get_connection),
    ) -> list[dict[str, object]]:
        query = """
            SELECT r.*, s.name AS space_name, s.color AS space_color, u.name AS organizer,
                   sr.recurrence_rule, sr.weekdays AS recurrence_weekdays,
                   sr.until_date AS recurrence_until
            FROM reservations r
            JOIN spaces s ON s.id = r.space_id
            JOIN users u ON u.id = r.user_id
            LEFT JOIN series sr ON sr.id = r.series_id
            WHERE r.user_id = ? AND r.status IN ('pending', 'approved', 'rejected')
            ORDER BY r.starts_at DESC
        """
        return [
            serialize_reservation(row)
            for row in connection.execute(query, (user["id"],)).fetchall()
        ]

    return app


app = create_app()

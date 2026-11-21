"""Shared accounts: who is calling, and the dependencies every app module uses.

An app module never reads the session cookie itself. It declares
`user: CurrentUser` or `admin: AdminUser` and receives an `Account`.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, Request, Response

from .config import Settings
from .db import connect, utc_now
from .errors import Forbidden, TooManyRequests, Unauthorized
from .mail import Mailer
from .security import hash_token, new_token

SESSION_COOKIE = "creneau_session"
SESSION_DAYS = 14
AUTH_FAILURE_LIMIT = 5
AUTH_FAILURE_WINDOW_SECONDS = 900

Role = Literal["admin", "member"]


@dataclass(frozen=True)
class Account:
    id: str
    name: str
    email: str
    role: Role
    active: bool

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Account:
        return cls(
            id=row["id"],
            name=row["name"],
            email=row["email"],
            role=row["role"],
            active=bool(row["active"]),
        )


# --- Request-scoped dependencies -------------------------------------------


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_mailer(request: Request) -> Mailer:
    return request.app.state.mailer


def get_db(settings: Annotated[Settings, Depends(get_settings)]) -> Iterator[sqlite3.Connection]:
    with closing(connect(settings.database_path)) as connection:
        yield connection


AppSettings = Annotated[Settings, Depends(get_settings)]
AppMailer = Annotated[Mailer, Depends(get_mailer)]
Db = Annotated[sqlite3.Connection, Depends(get_db)]


def account_for_session(connection: sqlite3.Connection, token: str | None) -> Account | None:
    if not token:
        return None
    row = connection.execute(
        """
        SELECT u.* FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1
        """,
        (hash_token(token), utc_now()),
    ).fetchone()
    return Account.from_row(row) if row else None


def optional_user(request: Request, db: Db) -> Account | None:
    return account_for_session(db, request.cookies.get(SESSION_COOKIE))


def current_user(request: Request, db: Db) -> Account:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise Unauthorized("Connectez-vous pour continuer.")
    account = account_for_session(db, token)
    if account is None:
        raise Unauthorized("Votre session a expiré. Reconnectez-vous.")
    return account


def admin_user(user: Annotated[Account, Depends(current_user)]) -> Account:
    if not user.is_admin:
        raise Forbidden("Cette action est réservée à l'administration.")
    return user


OptionalUser = Annotated[Account | None, Depends(optional_user)]
CurrentUser = Annotated[Account, Depends(current_user)]
AdminUser = Annotated[Account, Depends(admin_user)]


# --- Sessions ----------------------------------------------------------------


def create_session(connection: sqlite3.Connection, user_id: str) -> str:
    token = new_token()
    expires_at = datetime.now(UTC) + timedelta(days=SESSION_DAYS)
    connection.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (hash_token(token), user_id, expires_at.isoformat(timespec="seconds")),
    )
    return token


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=SESSION_DAYS * 24 * 60 * 60,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax")


# --- Brute-force throttling --------------------------------------------------


class AuthThrottle:
    """Persistent failed-attempt counter, keyed by client IP and identity."""

    def __init__(self, connection: sqlite3.Connection, request: Request, identity: str = "") -> None:
        client_ip = request.client.host if request.client else "unknown"
        self.connection = connection
        self.key = hashlib.sha256(f"{client_ip}|{identity}".encode()).hexdigest()

    def check(self) -> None:
        window_start = (datetime.now(UTC) - timedelta(seconds=AUTH_FAILURE_WINDOW_SECONDS)).isoformat(
            timespec="seconds"
        )
        self.connection.execute("DELETE FROM auth_failures WHERE attempted_at <= ?", (window_start,))
        attempts = self.connection.execute(
            "SELECT COUNT(*) FROM auth_failures WHERE key_hash = ? AND attempted_at > ?",
            (self.key, window_start),
        ).fetchone()[0]
        if attempts >= AUTH_FAILURE_LIMIT:
            raise TooManyRequests(
                "Trop de tentatives. Réessayez dans quelques minutes.",
                headers={"Retry-After": str(AUTH_FAILURE_WINDOW_SECONDS)},
            )

    def record_failure(self) -> None:
        self.connection.execute(
            "INSERT INTO auth_failures (key_hash, attempted_at) VALUES (?, ?)",
            (self.key, utc_now()),
        )

    def clear(self) -> None:
        self.connection.execute("DELETE FROM auth_failures WHERE key_hash = ?", (self.key,))

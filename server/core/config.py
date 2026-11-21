"""Deployment settings, read once from the environment at startup.

Every app module receives the same `Settings` object, so configuration that
belongs to the whole place (database, public URL, time zone, mail) lives here
rather than being re-read from `os.environ` deep inside request handlers.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigurationError(Exception):
    """Raised at startup when an environment variable is malformed."""


@dataclass(frozen=True)
class SmtpSettings:
    sender: str = ""
    sender_name: str = "Créneau"
    host: str = "smtp-relay.gmail.com"
    port: int = 587
    username: str = ""
    password: str = ""


@dataclass(frozen=True)
class Settings:
    database_path: Path = Path("data/creneau.sqlite3")
    public_url: str = ""
    cookie_secure: bool = False
    # Wall-clock time zone of the place. Recurring bookings repeat at the same
    # local time across daylight-saving changes, and emails show local times.
    timezone: ZoneInfo = field(default_factory=lambda: ZoneInfo("Europe/Paris"))
    smtp: SmtpSettings = field(default_factory=SmtpSettings)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> Settings:
        def get(name: str, default: str = "") -> str:
            return environ.get(name, default).strip()

        port_text = get("CRENEAU_SMTP_PORT", "587")
        try:
            port = int(port_text)
        except ValueError as error:
            raise ConfigurationError("CRENEAU_SMTP_PORT must be a port number.") from error
        if not 1 <= port <= 65535:
            raise ConfigurationError("CRENEAU_SMTP_PORT must be between 1 and 65535.")

        timezone_name = get("CRENEAU_TIMEZONE", "Europe/Paris")
        try:
            timezone = ZoneInfo(timezone_name)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ConfigurationError(
                f"CRENEAU_TIMEZONE is not a known IANA time zone: {timezone_name!r}."
            ) from error

        return cls(
            database_path=Path(get("CRENEAU_DB_PATH", "data/creneau.sqlite3")),
            public_url=get("CRENEAU_PUBLIC_URL").rstrip("/"),
            cookie_secure=get("CRENEAU_COOKIE_SECURE").lower() == "true",
            timezone=timezone,
            smtp=SmtpSettings(
                sender=get("CRENEAU_EMAIL_FROM"),
                host=get("CRENEAU_SMTP_HOST", "smtp-relay.gmail.com"),
                port=port,
                username=get("CRENEAU_SMTP_USERNAME"),
                # Passwords are not stripped: surrounding spaces may be significant.
                password=environ.get("CRENEAU_SMTP_PASSWORD", ""),
            ),
        )

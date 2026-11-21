from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from server.backup import backup_database
from server.core import mail
from server.core.config import ConfigurationError, Settings, SmtpSettings
from server.core.db import connect
from server.core.migrations import Migration, migrate, statements
from server.main import create_app


def test_database_connection_can_cross_fastapi_worker_threads(tmp_path):
    connection = connect(tmp_path / "threaded.sqlite3")
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            results = list(
                executor.map(lambda value: connection.execute("SELECT ?", (value,)).fetchone()[0], range(3))
            )
        assert results == [0, 1, 2]
    finally:
        connection.close()


def test_health_and_readiness_report_database_availability(settings, mailer):
    with TestClient(create_app(settings, mailer=mailer)) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/api/ready").json() == {"status": "ready"}
        settings.database_path.unlink()
        assert client.get("/api/ready").status_code == 503


def test_sqlite_backup_is_consistent_and_never_overwrites(tmp_path):
    source = tmp_path / "source.sqlite3"
    destination = tmp_path / "backups" / "copy.sqlite3"
    connection = connect(source)
    try:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('preserved')")
    finally:
        connection.close()

    assert backup_database(source, destination) == destination.resolve()
    backup = connect(destination)
    try:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert backup.execute("SELECT value FROM sample").fetchone()[0] == "preserved"
    finally:
        backup.close()
    with pytest.raises(FileExistsError):
        backup_database(source, destination)
    with pytest.raises(ValueError):
        backup_database(source, source)


def test_pre_migration_database_is_adopted_without_data_loss(tmp_path, mailer):
    """Databases created by the first MVP have no schema_migrations table and
    no `active` / `original_start` columns."""
    database_path = tmp_path / "legacy.sqlite3"
    connection = connect(database_path)
    try:
        for statement in (
            """CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
               password_hash TEXT NOT NULL, role TEXT NOT NULL, created_at TEXT NOT NULL)""",
            """CREATE TABLE spaces (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
               description TEXT NOT NULL DEFAULT '', color TEXT NOT NULL, created_at TEXT NOT NULL)""",
            """CREATE TABLE reservations (id TEXT PRIMARY KEY, series_id TEXT,
               occurrence_index INTEGER NOT NULL DEFAULT 0, title TEXT NOT NULL,
               description TEXT NOT NULL DEFAULT '', space_id TEXT NOT NULL, starts_at TEXT NOT NULL,
               ends_at TEXT NOT NULL, status TEXT NOT NULL, user_id TEXT NOT NULL,
               rejection_reason TEXT NOT NULL DEFAULT '', is_exception INTEGER NOT NULL DEFAULT 0,
               created_at TEXT NOT NULL)""",
        ):
            connection.execute(statement)
        connection.execute(
            "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
            ("legacy-admin", "Legacy Admin", "legacy@example.com", "hash", "admin", "2026-01-01"),
        )
        connection.execute(
            "INSERT INTO spaces VALUES ('only-space', 'Only space', '', '#123456', '2026-01-01')"
        )
        connection.execute(
            """INSERT INTO reservations (id, title, space_id, starts_at, ends_at, status, user_id, created_at)
               VALUES ('r1', 'Kept', 'only-space', '2026-11-19T10:00+00:00', '2026-11-19T11:00+00:00',
                       'approved', 'legacy-admin', '2026-01-01')"""
        )
    finally:
        connection.close()

    settings = Settings(database_path=database_path)
    with TestClient(create_app(settings, mailer=mailer)):
        pass

    connection = connect(database_path)
    try:
        assert connection.execute("SELECT active FROM users").fetchone()[0] == 1
        assert (
            connection.execute("SELECT original_start FROM reservations").fetchone()[0]
            == "2026-11-19T10:00+00:00"
        )
        # Existing spaces suppress the default seed.
        assert [row[0] for row in connection.execute("SELECT name FROM spaces")] == ["Only space"]
        modules = {row[0] for row in connection.execute("SELECT module FROM schema_migrations")}
        assert modules == {"core", "creneau"}
    finally:
        connection.close()


def test_default_spaces_are_seeded_once(clients, settings, mailer):
    admin, _ = clients
    for space in admin.get("/api/creneau/spaces").json():
        assert admin.delete(f"/api/creneau/spaces/{space['id']}").status_code == 204

    with TestClient(create_app(settings, mailer=mailer)) as restarted:
        restarted.cookies = admin.cookies
        assert restarted.get("/api/creneau/spaces").json() == []


def test_failed_migration_rolls_back_and_is_retried(tmp_path):
    database_path = tmp_path / "migrations.sqlite3"

    def broken(connection):
        connection.execute("CREATE TABLE half_done (id INTEGER)")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        migrate(database_path, [("sample", [Migration(1, "broken", broken)])])
    migrate(
        database_path,
        [("sample", [Migration(1, "fixed", statements("CREATE TABLE half_done (id INTEGER)"))])],
    )

    connection = connect(database_path)
    try:
        assert (
            connection.execute("SELECT name FROM schema_migrations WHERE module = 'sample'").fetchone()[0]
            == "fixed"
        )
    finally:
        connection.close()


def test_settings_are_read_and_validated_from_the_environment():
    settings = Settings.from_env(
        {
            "CRENEAU_DB_PATH": "/tmp/x.sqlite3",
            "CRENEAU_PUBLIC_URL": "https://creneau.example/",
            "CRENEAU_COOKIE_SECURE": "TRUE",
            "CRENEAU_TIMEZONE": "America/Montreal",
            "CRENEAU_SMTP_PORT": "2525",
        }
    )
    assert settings.public_url == "https://creneau.example"
    assert settings.cookie_secure is True
    assert settings.timezone == ZoneInfo("America/Montreal")
    assert settings.smtp.port == 2525
    with pytest.raises(ConfigurationError):
        Settings.from_env({"CRENEAU_SMTP_PORT": "smtp"})
    with pytest.raises(ConfigurationError):
        Settings.from_env({"CRENEAU_TIMEZONE": "Mars/Olympus"})


def test_smtp_sender_uses_starttls_and_optional_workspace_auth(monkeypatch):
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            calls.append(("connect", host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def ehlo(self):
            calls.append(("ehlo",))

        def starttls(self, context):
            calls.append(("starttls", context))

        def login(self, username, password):
            calls.append(("login", username, password))

        def send_message(self, message):
            calls.append(("message", message))

    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    mailer = mail.SmtpMailer(
        SmtpSettings(
            sender="reservations@example.com", username="mailer@example.com", password="test-only-password"
        )
    )

    mailer.send("member@example.com", "Subject", "Body")

    assert calls[0] == ("connect", "smtp-relay.gmail.com", 587, mail.SMTP_TIMEOUT_SECONDS)
    assert [call[0] for call in calls].count("starttls") == 1
    assert ("login", "mailer@example.com", "test-only-password") in calls
    message = next(call[1] for call in calls if call[0] == "message")
    assert message["To"] == "member@example.com"
    assert message.get_content().strip() == "Body"


def test_smtp_sender_refuses_incomplete_configuration():
    with pytest.raises(mail.EmailConfigurationError):
        mail.SmtpMailer(SmtpSettings()).send("member@example.com", "Subject", "Body")

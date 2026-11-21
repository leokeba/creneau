from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server.core.config import Settings
from server.main import create_app

PASSWORD = "secure-password"


@dataclass
class RecordingMailer:
    sent: list[tuple[str, str, str]] = field(default_factory=list)
    error: Exception | None = None

    def send(self, recipient: str, subject: str, body: str) -> None:
        if self.error:
            raise self.error
        self.sent.append((recipient, subject, body))


@pytest.fixture
def mailer() -> RecordingMailer:
    return RecordingMailer()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(database_path=tmp_path / "test.sqlite3", public_url="https://creneau.example")


@pytest.fixture
def make_client(settings: Settings, mailer: RecordingMailer) -> Iterator:
    app = create_app(settings, mailer=mailer)
    clients: list[TestClient] = []

    def make() -> TestClient:
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in reversed(clients):
        client.__exit__(None, None, None)


@pytest.fixture
def clients(make_client) -> tuple[TestClient, TestClient]:
    """An admin (first account) and an invited member, each with a session."""
    admin = make_client()
    registered = admin.post(
        "/api/auth/register", json={"name": "Ada Admin", "email": "ada@example.com", "password": PASSWORD}
    )
    assert registered.status_code == 200
    assert registered.json()["user"]["role"] == "admin"

    token = admin.post("/api/invitations").json()["token"]
    member = make_client()
    joined = member.post(
        "/api/auth/register",
        json={"name": "Sam Member", "email": "sam@example.com", "password": PASSWORD, "invite_token": token},
    )
    assert joined.status_code == 200
    assert joined.json()["user"]["role"] == "member"
    return admin, member

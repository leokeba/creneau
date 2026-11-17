from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

import main
from backup import backup_database
from main import connect, create_app, initialize_database


@pytest.fixture
def clients(tmp_path, monkeypatch) -> Iterator[tuple[TestClient, TestClient]]:
    monkeypatch.setattr(main, "send_email", lambda *_args: None)
    app = create_app(tmp_path / "test.sqlite3")
    admin = TestClient(app)
    admin.__enter__()
    admin_response = admin.post(
        "/api/auth/register",
        json={"name": "Ada Admin", "email": "ada@example.com", "password": "secure-password"},
    )
    assert admin_response.status_code == 200

    invitation_response = admin.post("/api/invitations")
    assert invitation_response.status_code == 201
    member = TestClient(app)
    member.__enter__()
    member_response = member.post(
        "/api/auth/register",
        json={
            "name": "Sam Member",
            "email": "sam@example.com",
            "password": "secure-password",
            "invite_token": invitation_response.json()["token"],
        },
    )
    assert member_response.status_code == 200
    assert member_response.json()["user"]["role"] == "member"
    try:
        yield admin, member
    finally:
        member.__exit__(None, None, None)
        admin.__exit__(None, None, None)


def create_request(client: TestClient, starts_at: str, ends_at: str, recurrence=None):
    space_id = client.get("/api/spaces").json()[0]["id"]
    return client.post(
        "/api/reservations",
        json={
            "title": "Atelier partagé",
            "description": "",
            "space_id": space_id,
            "starts_at": starts_at,
            "ends_at": ends_at,
            "recurrence": recurrence,
        },
    )


def test_database_connection_can_cross_fastapi_worker_threads(tmp_path):
    connection = connect(tmp_path / "threaded.sqlite3")
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            results = list(
                executor.map(
                    lambda value: connection.execute("SELECT ?", (value,)).fetchone()[0],
                    range(3),
                )
            )
        assert results == [0, 1, 2]
    finally:
        connection.close()


def test_health_and_readiness_report_database_availability(tmp_path):
    database_path = tmp_path / "ready.sqlite3"
    with TestClient(create_app(database_path)) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/api/ready").json() == {"status": "ready"}
        database_path.unlink()
        assert client.get("/api/ready").status_code == 503


def test_sqlite_backup_is_consistent_and_never_overwrites(tmp_path):
    source = tmp_path / "source.sqlite3"
    destination = tmp_path / "backups" / "copy.sqlite3"
    connection = connect(source)
    try:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('preserved')")
        connection.commit()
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


def test_existing_database_migration_adds_member_access_fields(tmp_path):
    database_path = tmp_path / "legacy.sqlite3"
    connection = connect(database_path)
    try:
        connection.execute(
            """
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'member')),
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
            ("legacy-admin", "Legacy Admin", "legacy@example.com", "hash", "admin", "2026-01-01"),
        )
        connection.commit()
    finally:
        connection.close()

    initialize_database(database_path)
    connection = connect(database_path)
    try:
        admin = connection.execute(
            "SELECT active FROM users WHERE id = 'legacy-admin'"
        ).fetchone()
        invitation_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'invitations'"
        ).fetchone()
        auth_failure_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'auth_failures'"
        ).fetchone()
        assert admin["active"] == 1
        assert invitation_table is not None
        assert auth_failure_table is not None
    finally:
        connection.close()


def test_signup_bootstrap_and_authentication(clients):
    admin, member = clients

    assert admin.get("/api/session").json()["user"]["role"] == "admin"
    assert member.get("/api/session").json()["user"]["role"] == "member"
    assert admin.post(
        "/api/auth/register",
        json={"name": "Uninvited", "email": "uninvited@example.com", "password": "secure-password"},
    ).status_code == 403
    assert member.post("/api/auth/logout").status_code == 204
    assert member.post("/api/reservations", json={}).status_code == 401


def test_invitation_is_one_time_and_can_be_revoked(clients):
    admin, _ = clients
    invitation = admin.post("/api/invitations").json()
    listed = admin.get("/api/invitations")
    assert listed.status_code == 200
    assert all("token" not in item for item in listed.json())

    revoked = admin.delete(f"/api/invitations/{invitation['id']}")
    assert revoked.status_code == 204
    rejected = admin.post(
        "/api/auth/register",
        json={
            "name": "Revoked Invite",
            "email": "revoked@example.com",
            "password": "secure-password",
            "invite_token": invitation["token"],
        },
    )
    assert rejected.status_code == 400

    usable = admin.post("/api/invitations").json()
    registration = {
        "name": "New Member",
        "email": "new@example.com",
        "password": "secure-password",
        "invite_token": usable["token"],
    }
    assert admin.post("/api/auth/register", json=registration).status_code == 200
    duplicate_use = admin.post(
        "/api/auth/register",
        json={**registration, "email": "second@example.com"},
    )
    assert duplicate_use.status_code == 400
    assert admin.post(
        "/api/auth/login",
        json={"email": "ada@example.com", "password": "secure-password"},
    ).status_code == 200
    assert admin.delete(f"/api/invitations/{usable['id']}").status_code == 409


def test_expired_invitation_cannot_register_a_member(clients):
    admin, _ = clients
    invitation = admin.post("/api/invitations").json()
    connection = connect(admin.app.state.database_path)
    try:
        connection.execute(
            "UPDATE invitations SET expires_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", invitation["id"]),
        )
        connection.commit()
    finally:
        connection.close()

    expired = admin.post(
        "/api/auth/register",
        json={
            "name": "Expired Invite",
            "email": "expired@example.com",
            "password": "secure-password",
            "invite_token": invitation["token"],
        },
    )
    assert expired.status_code == 400


def test_deactivated_member_loses_access_but_keeps_reservations(clients):
    admin, member = clients
    created = create_request(member, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z")
    member_id = member.get("/api/session").json()["user"]["id"]

    deactivated = admin.patch(f"/api/members/{member_id}", json={"active": False})
    assert deactivated.status_code == 200
    assert deactivated.json()["active"] is False
    assert member.get("/api/session").json()["user"] is None
    assert member.get("/api/my-reservations").status_code == 401
    assert member.post(
        "/api/auth/login",
        json={"email": "sam@example.com", "password": "secure-password"},
    ).status_code == 403
    assert created.json()["reservations"][0]["id"] in {
        item["id"] for item in admin.get("/api/reservations").json()
    }

    reactivated = admin.patch(f"/api/members/{member_id}", json={"active": True})
    assert reactivated.status_code == 200
    assert reactivated.json()["active"] is True
    assert member.post(
        "/api/auth/login",
        json={"email": "sam@example.com", "password": "secure-password"},
    ).status_code == 200


def test_invitation_and_member_management_are_admin_only(clients):
    admin, member = clients

    assert member.post("/api/invitations").status_code == 403
    assert member.get("/api/invitations").status_code == 403
    assert member.get("/api/members").status_code == 403
    admin_id = admin.get("/api/session").json()["user"]["id"]
    assert admin.patch(f"/api/members/{admin_id}", json={"active": False}).status_code == 409


def test_login_rate_limit_rejects_repeated_failures(clients):
    _, member = clients
    for _ in range(5):
        assert member.post(
            "/api/auth/login",
            json={"email": "sam@example.com", "password": "wrong-password"},
        ).status_code == 401
    limited = member.post(
        "/api/auth/login",
        json={"email": "sam@example.com", "password": "secure-password"},
    )
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "900"


def test_invitation_email_sends_the_existing_shareable_link(clients, monkeypatch):
    admin, _ = clients
    invitation = admin.post("/api/invitations").json()
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setenv("CRENEAU_PUBLIC_URL", "https://creneau.example")
    monkeypatch.setenv("CRENEAU_EMAIL_FROM", "reservations@example.com")
    monkeypatch.setattr(main, "send_email", lambda *args: sent.append(args))

    response = admin.post(
        f"/api/invitations/{invitation['id']}/email",
        json={"email": "new-member@example.com", "token": invitation["token"]},
    )

    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert sent[0][0] == "new-member@example.com"
    assert sent[0][1] == "Votre invitation à rejoindre Créneau"
    assert f"https://creneau.example/?invite={invitation['token']}" in sent[0][2]


def test_smtp_sender_uses_starttls_and_optional_workspace_auth(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append(("connect", host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def ehlo(self):
            sent.append(("ehlo",))

        def starttls(self, context):
            sent.append(("starttls", context))

        def login(self, username, password):
            sent.append(("login", username, password))

        def send_message(self, message):
            sent.append(("message", message))

    monkeypatch.setenv("CRENEAU_EMAIL_FROM", "reservations@example.com")
    monkeypatch.setenv("CRENEAU_SMTP_USERNAME", "mailer@example.com")
    monkeypatch.setenv("CRENEAU_SMTP_PASSWORD", "test-only-password")
    monkeypatch.setattr(main.smtplib, "SMTP", FakeSMTP)

    main.send_email("member@example.com", "Subject", "Body")

    assert sent[0] == ("connect", "smtp-relay.gmail.com", 587, main.SMTP_TIMEOUT_SECONDS)
    assert [item[0] for item in sent].count("starttls") == 1
    assert ("login", "mailer@example.com", "test-only-password") in sent
    message = next(item[1] for item in sent if item[0] == "message")
    assert message["To"] == "member@example.com"
    assert message.get_content().strip() == "Body"


def test_booking_emails_cover_requests_and_decisions(clients, monkeypatch):
    admin, member = clients
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(main, "send_email", lambda *args: sent.append(args))
    created = create_request(member, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z")
    assert created.status_code == 201
    reservation_id = created.json()["reservations"][0]["id"]
    assert sent[0][0] == "ada@example.com"
    assert sent[0][1] == "Nouvelle demande de réservation"
    assert created.json()["email_warnings"] == []

    approved = admin.patch(f"/api/reservations/{reservation_id}", json={"action": "approve"})
    assert approved.status_code == 200
    assert sent[1][0] == "sam@example.com"
    assert sent[1][1] == "Votre réservation est confirmée"

    cancelled = admin.patch(f"/api/reservations/{reservation_id}", json={"action": "cancel"})
    assert cancelled.status_code == 200
    assert sent[2][0] == "sam@example.com"
    assert sent[2][1] == "Votre réservation a été annulée"

    rejected_request = create_request(member, "2026-11-20T10:00:00Z", "2026-11-20T11:00:00Z")
    rejected_id = rejected_request.json()["reservations"][0]["id"]
    rejected = admin.patch(
        f"/api/reservations/{rejected_id}",
        json={"action": "reject", "rejection_reason": "Espace indisponible"},
    )
    assert rejected.status_code == 200
    assert sent[-1][0] == "sam@example.com"
    assert sent[-1][1] == "Votre demande n’a pas été retenue"
    assert "Espace indisponible" in sent[-1][2]


def test_booking_succeeds_and_reports_email_delivery_failures(clients, monkeypatch):
    _, member = clients

    def fail_email(*args):
        raise main.EmailDeliveryError("SMTP unavailable")

    monkeypatch.setattr(main, "send_email", fail_email)
    response = create_request(member, "2026-11-21T10:00:00Z", "2026-11-21T11:00:00Z")

    assert response.status_code == 201
    assert response.json()["email_warnings"] == [
        "L’action a réussi, mais un e-mail n’a pas pu être envoyé."
    ]
    assert response.json()["reservations"][0]["id"] in {
        item["id"] for item in member.get("/api/my-reservations").json()
    }


def test_custom_weekday_requests_create_individual_occurrences(clients):
    _, member = clients
    response = create_request(
        member,
        "2026-11-16T10:00:00Z",
        "2026-11-16T11:00:00Z",
        {"frequency": "custom", "weekdays": [0, 2], "until_date": "2026-11-24"},
    )

    assert response.status_code == 201
    occurrences = response.json()["reservations"]
    assert len(occurrences) == 3
    assert [item["occurrence_index"] for item in occurrences] == [0, 1, 2]
    assert len({item["series_id"] for item in occurrences}) == 1
    assert [item["starts_at"][:10] for item in occurrences] == [
        "2026-11-16",
        "2026-11-18",
        "2026-11-23",
    ]


def test_overlaps_are_reported_and_require_admin_confirmation(clients):
    admin, member = clients
    first = create_request(member, "2026-11-18T10:00:00Z", "2026-11-18T11:00:00Z")
    first_id = first.json()["reservations"][0]["id"]
    assert admin.patch(
        f"/api/reservations/{first_id}",
        json={"action": "approve"},
    ).status_code == 200

    second = create_request(admin, "2026-11-18T10:30:00Z", "2026-11-18T11:30:00Z")
    second_id = second.json()["reservations"][0]["id"]

    assert first.status_code == 201
    assert len(second.json()["conflicts"]) == 1
    conflict = admin.patch(
        f"/api/reservations/{second_id}",
        json={"action": "approve"},
    )
    assert conflict.status_code == 409
    assert len(conflict.json()["detail"]["conflicts"]) == 1
    approved = admin.patch(
        f"/api/reservations/{second_id}",
        json={"action": "approve", "allow_conflicts": True},
    )
    assert approved.status_code == 200


def test_single_occurrence_move_is_preserved_by_series_change(clients):
    admin, member = clients
    created = create_request(
        member,
        "2026-11-16T10:00:00Z",
        "2026-11-16T11:00:00Z",
        {"frequency": "weekly", "until_date": "2026-11-30"},
    )
    occurrences = created.json()["reservations"]
    moved = admin.patch(
        f"/api/reservations/{occurrences[1]['id']}",
        json={
            "action": "move",
            "scope": "one",
            "starts_at": "2026-11-25T13:00:00Z",
            "ends_at": "2026-11-25T14:00:00Z",
            "space_id": occurrences[1]["space_id"],
        },
    )
    assert moved.status_code == 200
    assert moved.json()["reservations"][0]["is_exception"] is True

    series_change = admin.patch(
        f"/api/reservations/{occurrences[0]['id']}",
        json={
            "action": "move",
            "scope": "series",
            "starts_at": "2026-11-16T12:00:00Z",
            "ends_at": "2026-11-16T13:00:00Z",
            "space_id": occurrences[0]["space_id"],
        },
    )
    assert series_change.status_code == 200
    current = {item["id"]: item for item in admin.get("/api/reservations").json()}
    assert current[occurrences[0]["id"]]["starts_at"] == "2026-11-16T12:00+00:00"
    assert current[occurrences[1]["id"]]["starts_at"] == "2026-11-25T13:00+00:00"


def test_following_move_shifts_selected_and_future_occurrences(clients):
    admin, member = clients
    created = create_request(
        member,
        "2026-11-16T10:00:00Z",
        "2026-11-16T11:00:00Z",
        {"frequency": "weekly", "until_date": "2026-11-30"},
    )
    occurrences = created.json()["reservations"]

    moved = admin.patch(
        f"/api/reservations/{occurrences[1]['id']}",
        json={
            "action": "move",
            "scope": "following",
            "starts_at": "2026-11-23T12:00:00Z",
            "ends_at": "2026-11-23T13:00:00Z",
            "space_id": occurrences[1]["space_id"],
        },
    )

    assert moved.status_code == 200
    assert [item["starts_at"] for item in moved.json()["reservations"]] == [
        "2026-11-23T12:00+00:00",
        "2026-11-30T12:00+00:00",
    ]
    current = {item["id"]: item for item in admin.get("/api/reservations").json()}
    assert current[occurrences[0]["id"]]["starts_at"] == "2026-11-16T10:00+00:00"


def test_series_recurrence_change_preserves_moved_exceptions(clients):
    admin, member = clients
    created = create_request(
        member,
        "2026-11-16T10:00:00Z",
        "2026-11-16T11:00:00Z",
        {"frequency": "weekly", "until_date": "2026-11-30"},
    )
    occurrences = created.json()["reservations"]
    moved = admin.patch(
        f"/api/reservations/{occurrences[1]['id']}",
        json={
            "action": "move",
            "scope": "one",
            "starts_at": "2026-11-25T13:00:00Z",
            "ends_at": "2026-11-25T14:00:00Z",
        },
    )
    assert moved.status_code == 200

    changed = admin.patch(
        f"/api/reservations/{occurrences[0]['id']}",
        json={
            "action": "recurrence",
            "scope": "series",
            "starts_at": "2026-11-16T10:00:00Z",
            "ends_at": "2026-11-16T11:00:00Z",
            "recurrence": {
                "frequency": "custom",
                "weekdays": [0, 2],
                "until_date": "2026-11-30",
            },
        },
    )

    assert changed.status_code == 200
    updated = {item["id"]: item for item in admin.get("/api/reservations").json()}
    exception = updated[occurrences[1]["id"]]
    assert exception["starts_at"] == "2026-11-25T13:00+00:00"
    assert exception["original_start"] == "2026-11-23T10:00+00:00"
    assert exception["is_exception"] is True
    assert exception["recurrence_frequency"] == "custom"
    assert exception["recurrence_weekdays"] == [0, 2]


def test_following_recurrence_change_splits_series(clients):
    admin, member = clients
    created = create_request(
        member,
        "2026-11-16T10:00:00Z",
        "2026-11-16T11:00:00Z",
        {"frequency": "weekly", "until_date": "2026-11-30"},
    )
    occurrences = created.json()["reservations"]
    changed = admin.patch(
        f"/api/reservations/{occurrences[1]['id']}",
        json={
            "action": "recurrence",
            "scope": "following",
            "starts_at": "2026-11-24T12:00:00Z",
            "ends_at": "2026-11-24T13:00:00Z",
            "recurrence": {
                "frequency": "weekly",
                "until_date": "2026-12-01",
            },
        },
    )

    assert changed.status_code == 200
    updated = {item["id"]: item for item in admin.get("/api/reservations").json()}
    original = updated[occurrences[0]["id"]]
    new_series = updated[occurrences[1]["id"]]
    assert original["series_id"] == occurrences[0]["series_id"]
    assert original["recurrence_until"] == "2026-11-16"
    assert new_series["series_id"] != original["series_id"]
    assert new_series["starts_at"] == "2026-11-24T12:00+00:00"
    assert new_series["recurrence_until"] == "2026-12-01"


def test_recurrence_change_conflicts_roll_back_without_override(clients):
    admin, member = clients
    created = create_request(
        member,
        "2026-11-16T10:00:00Z",
        "2026-11-16T11:00:00Z",
        {"frequency": "weekly", "until_date": "2026-11-30"},
    )
    reservation = created.json()["reservations"][0]
    external = create_request(member, "2026-11-18T10:00:00Z", "2026-11-18T11:00:00Z")
    assert external.status_code == 201

    body = {
        "action": "recurrence",
        "scope": "series",
        "starts_at": "2026-11-16T10:00:00Z",
        "ends_at": "2026-11-16T11:00:00Z",
        "recurrence": {
            "frequency": "custom",
            "weekdays": [0, 2],
            "until_date": "2026-11-25",
        },
    }
    blocked = admin.patch(f"/api/reservations/{reservation['id']}", json=body)
    assert blocked.status_code == 409
    assert len(blocked.json()["detail"]["conflicts"]) == 1
    original = {item["id"]: item for item in admin.get("/api/reservations").json()}
    assert original[reservation["id"]]["recurrence_frequency"] == "weekly"
    assert len([item for item in original.values() if item["series_id"] == reservation["series_id"]]) == 3

    allowed = admin.patch(
        f"/api/reservations/{reservation['id']}",
        json={**body, "allow_conflicts": True},
    )
    assert allowed.status_code == 200


def test_multi_day_overlap_is_detected_across_the_full_period(clients):
    _, member = clients
    first = create_request(
        member,
        "2026-11-18T10:00:00Z",
        "2026-11-20T10:00:00Z",
    )
    second = create_request(
        member,
        "2026-11-19T09:00:00Z",
        "2026-11-19T11:00:00Z",
    )

    assert first.status_code == 201
    assert len(second.json()["conflicts"]) == 1


def test_members_cannot_approve_or_change_another_members_request(clients):
    admin, member = clients
    created = create_request(admin, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z")
    reservation_id = created.json()["reservations"][0]["id"]

    assert member.patch(
        f"/api/reservations/{reservation_id}",
        json={"action": "approve"},
    ).status_code == 403
    assert member.patch(
        f"/api/reservations/{reservation_id}",
        json={"action": "cancel"},
    ).status_code == 403

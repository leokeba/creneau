from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from main import connect, create_app, initialize_database


@pytest.fixture
def clients(tmp_path) -> Iterator[tuple[TestClient, TestClient]]:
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
        assert admin["active"] == 1
        assert invitation_table is not None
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

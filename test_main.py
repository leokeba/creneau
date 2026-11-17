from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from main import connect, create_app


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

    member = TestClient(app)
    member.__enter__()
    member_response = member.post(
        "/api/auth/register",
        json={"name": "Sam Member", "email": "sam@example.com", "password": "secure-password"},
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


def test_signup_bootstrap_and_authentication(clients):
    admin, member = clients

    assert admin.get("/api/session").json()["user"]["role"] == "admin"
    assert member.get("/api/session").json()["user"]["role"] == "member"
    assert member.post("/api/auth/logout").status_code == 204
    assert member.post("/api/reservations", json={}).status_code == 401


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

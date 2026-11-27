import pytest

from server.core.mail import EmailDeliveryError

from .conftest import PASSWORD

API = "/api/creneau"


def space_id(client) -> str:
    return client.get(f"{API}/spaces").json()[0]["id"]


def create_request(client, starts_at: str, ends_at: str, recurrence=None, title="Atelier partagé"):
    return client.post(
        f"{API}/reservations",
        json={
            "title": title,
            "description": "",
            "space_id": space_id(client),
            "starts_at": starts_at,
            "ends_at": ends_at,
            "recurrence": recurrence,
        },
    )


def weekly_series(client, until="2026-11-30"):
    created = create_request(
        client, "2026-11-16T10:00:00Z", "2026-11-16T11:00:00Z", {"frequency": "weekly", "until_date": until}
    )
    assert created.status_code == 201
    return created.json()["reservations"]


def current(client) -> dict[str, dict]:
    return {item["id"]: item for item in client.get(f"{API}/reservations").json()}


# --- Access ------------------------------------------------------------------


def test_agenda_and_spaces_require_a_session(clients, make_client):
    _, member = clients
    create_request(member, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z")
    anonymous = make_client()
    assert anonymous.get(f"{API}/reservations").status_code == 401
    assert anonymous.get(f"{API}/spaces").status_code == 401


def test_members_cannot_approve_or_change_another_members_request(clients):
    admin, member = clients
    reservation_id = create_request(admin, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z").json()[
        "reservations"
    ][0]["id"]

    assert member.post(f"{API}/reservations/{reservation_id}/approve", json={}).status_code == 403
    assert member.post(f"{API}/reservations/{reservation_id}/cancel", json={}).status_code == 403
    assert member.patch(f"{API}/reservations/{reservation_id}", json={"title": "Mine now"}).status_code == 403


def test_members_edit_their_pending_requests_one_at_a_time(clients):
    admin, member = clients
    occurrences = weekly_series(member)
    first = occurrences[0]["id"]

    renamed = member.patch(f"{API}/reservations/{first}", json={"title": "Renommé"})
    assert renamed.status_code == 200
    assert renamed.json()["reservations"][0]["title"] == "Renommé"
    assert (
        member.patch(f"{API}/reservations/{first}", json={"scope": "series", "title": "Tout"}).status_code
        == 403
    )

    assert admin.post(f"{API}/reservations/{first}/approve", json={}).status_code == 200
    assert member.patch(f"{API}/reservations/{first}", json={"title": "Encore"}).status_code == 403


def test_space_administration(clients):
    admin, member = clients
    body = {"name": "Studio", "description": "Son", "color": "#123abc"}
    assert member.post(f"{API}/spaces", json=body).status_code == 403
    created = admin.post(f"{API}/spaces", json=body)
    assert created.status_code == 201
    assert admin.post(f"{API}/spaces", json=body).status_code == 409
    space = created.json()
    renamed = admin.patch(f"{API}/spaces/{space['id']}", json={**body, "name": "Studio son"})
    assert renamed.json()["name"] == "Studio son"
    assert admin.patch(f"{API}/spaces/missing", json=body).status_code == 404

    in_use = space_id(admin)
    create_request(admin, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z")
    assert admin.delete(f"{API}/spaces/{in_use}").status_code == 409
    assert admin.delete(f"{API}/spaces/{space['id']}").status_code == 204


# --- Requests, decisions and email --------------------------------------------


def test_booking_emails_cover_requests_and_decisions(clients, mailer):
    admin, member = clients
    created = create_request(member, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z")
    assert created.status_code == 201
    reservation_id = created.json()["reservations"][0]["id"]
    assert mailer.sent[-1][:2] == ("ada@example.com", "Nouvelle demande de réservation")
    # Emails show the place's local time (Europe/Paris), not UTC.
    assert "19/11/2026 11:00–12:00" in mailer.sent[-1][2]
    assert created.json()["email_warnings"] == []

    assert admin.post(f"{API}/reservations/{reservation_id}/approve", json={}).status_code == 200
    assert mailer.sent[-1][:2] == ("sam@example.com", "Votre réservation est confirmée")

    assert admin.post(f"{API}/reservations/{reservation_id}/cancel", json={}).status_code == 200
    assert mailer.sent[-1][:2] == ("sam@example.com", "Votre réservation a été annulée")

    rejected_id = create_request(member, "2026-11-20T10:00:00Z", "2026-11-20T11:00:00Z").json()[
        "reservations"
    ][0]["id"]
    rejected = admin.post(f"{API}/reservations/{rejected_id}/reject", json={"reason": "Espace indisponible"})
    assert rejected.status_code == 200
    assert mailer.sent[-1][:2] == ("sam@example.com", "Votre demande n’a pas été retenue")
    assert "Espace indisponible" in mailer.sent[-1][2]


def test_people_are_not_emailed_about_their_own_actions(clients, mailer):
    admin, member = clients
    create_request(admin, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z")
    assert mailer.sent == []
    own = create_request(member, "2026-11-20T10:00:00Z", "2026-11-20T11:00:00Z").json()["reservations"][0][
        "id"
    ]
    sent_before = len(mailer.sent)
    assert member.post(f"{API}/reservations/{own}/cancel", json={}).status_code == 200
    assert len(mailer.sent) == sent_before


def test_booking_succeeds_and_reports_email_delivery_failures(clients, mailer):
    _, member = clients
    mailer.error = EmailDeliveryError("SMTP unavailable")
    response = create_request(member, "2026-11-21T10:00:00Z", "2026-11-21T11:00:00Z")

    assert response.status_code == 201
    assert response.json()["email_warnings"] == ["L’action a réussi, mais un e-mail n’a pas pu être envoyé."]
    assert response.json()["reservations"][0]["id"] in {
        item["id"] for item in member.get(f"{API}/reservations/mine").json()
    }


def test_pending_list_is_admin_only_and_shrinks_with_decisions(clients):
    admin, member = clients
    first = create_request(member, "2026-11-19T10:00:00Z", "2026-11-19T11:00:00Z").json()["reservations"][0][
        "id"
    ]
    create_request(member, "2026-11-20T10:00:00Z", "2026-11-20T11:00:00Z")
    assert member.get(f"{API}/reservations/pending").status_code == 403
    assert len(admin.get(f"{API}/reservations/pending").json()) == 2
    admin.post(f"{API}/reservations/{first}/approve", json={})
    assert len(admin.get(f"{API}/reservations/pending").json()) == 1
    assert admin.post(f"{API}/reservations/{first}/approve", json={}).status_code == 409


# --- Overlaps ------------------------------------------------------------------


def test_overlaps_are_reported_and_require_admin_confirmation(clients):
    admin, member = clients
    first = create_request(member, "2026-11-18T10:00:00Z", "2026-11-18T11:00:00Z")
    first_id = first.json()["reservations"][0]["id"]
    assert admin.post(f"{API}/reservations/{first_id}/approve", json={}).status_code == 200

    second = create_request(admin, "2026-11-18T10:30:00Z", "2026-11-18T11:30:00Z")
    second_id = second.json()["reservations"][0]["id"]
    assert len(second.json()["conflicts"]) == 1

    blocked = admin.post(f"{API}/reservations/{second_id}/approve", json={})
    assert blocked.status_code == 409
    assert len(blocked.json()["detail"]["conflicts"]) == 1
    allowed = admin.post(f"{API}/reservations/{second_id}/approve", json={"allow_conflicts": True})
    assert allowed.status_code == 200


def test_multi_day_overlap_is_detected_across_the_full_period(clients):
    _, member = clients
    assert create_request(member, "2026-11-18T10:00:00Z", "2026-11-20T10:00:00Z").status_code == 201
    second = create_request(member, "2026-11-19T09:00:00Z", "2026-11-19T11:00:00Z")
    assert len(second.json()["conflicts"]) == 1


# --- Recurrence and occurrence edits -------------------------------------------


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
    assert [item["occurrence_index"] for item in occurrences] == [0, 1, 2]
    assert len({item["series_id"] for item in occurrences}) == 1
    assert [item["starts_at"][:10] for item in occurrences] == ["2026-11-16", "2026-11-18", "2026-11-23"]


def test_weekly_series_keeps_its_local_time_across_daylight_saving(clients):
    """Paris leaves summer time on 2026-10-25: 10:00 local is 08:00Z before, 09:00Z after."""
    _, member = clients
    response = create_request(
        member,
        "2026-10-19T08:00:00Z",
        "2026-10-19T09:00:00Z",
        {"frequency": "weekly", "until_date": "2026-11-02"},
    )
    assert [item["starts_at"] for item in response.json()["reservations"]] == [
        "2026-10-19T08:00+00:00",
        "2026-10-26T09:00+00:00",
        "2026-11-02T09:00+00:00",
    ]


def test_series_edit_shifts_each_occurrence_instead_of_collapsing_them(clients):
    admin, member = clients
    occurrences = weekly_series(member)
    edited = admin.patch(
        f"{API}/reservations/{occurrences[0]['id']}",
        json={
            "scope": "series",
            "title": "Nouveau nom",
            "starts_at": "2026-11-16T09:00:00Z",
            "ends_at": "2026-11-16T10:30:00Z",
        },
    )
    assert edited.status_code == 200
    assert [
        (item["title"], item["starts_at"], item["ends_at"]) for item in edited.json()["reservations"]
    ] == [
        ("Nouveau nom", "2026-11-16T09:00+00:00", "2026-11-16T10:30+00:00"),
        ("Nouveau nom", "2026-11-23T09:00+00:00", "2026-11-23T10:30+00:00"),
        ("Nouveau nom", "2026-11-30T09:00+00:00", "2026-11-30T10:30+00:00"),
    ]


def test_single_occurrence_move_is_preserved_by_series_change(clients):
    admin, member = clients
    occurrences = weekly_series(member)
    moved = admin.patch(
        f"{API}/reservations/{occurrences[1]['id']}",
        json={"scope": "one", "starts_at": "2026-11-25T13:00:00Z", "ends_at": "2026-11-25T14:00:00Z"},
    )
    assert moved.status_code == 200
    assert moved.json()["reservations"][0]["is_exception"] is True

    series_change = admin.patch(
        f"{API}/reservations/{occurrences[0]['id']}",
        json={"scope": "series", "starts_at": "2026-11-16T12:00:00Z", "ends_at": "2026-11-16T13:00:00Z"},
    )
    assert series_change.status_code == 200
    state = current(admin)
    assert state[occurrences[0]["id"]]["starts_at"] == "2026-11-16T12:00+00:00"
    assert state[occurrences[1]["id"]]["starts_at"] == "2026-11-25T13:00+00:00"
    assert state[occurrences[2]["id"]]["starts_at"] == "2026-11-30T12:00+00:00"


def test_following_move_shifts_selected_and_future_occurrences(clients):
    admin, member = clients
    occurrences = weekly_series(member)

    moved = admin.patch(
        f"{API}/reservations/{occurrences[1]['id']}",
        json={"scope": "following", "starts_at": "2026-11-23T12:00:00Z", "ends_at": "2026-11-23T13:00:00Z"},
    )

    assert moved.status_code == 200
    assert [item["starts_at"] for item in moved.json()["reservations"]] == [
        "2026-11-23T12:00+00:00",
        "2026-11-30T12:00+00:00",
    ]
    assert current(admin)[occurrences[0]["id"]]["starts_at"] == "2026-11-16T10:00+00:00"


def test_series_recurrence_change_preserves_moved_exceptions(clients):
    admin, member = clients
    occurrences = weekly_series(member)
    moved = admin.patch(
        f"{API}/reservations/{occurrences[1]['id']}",
        json={"scope": "one", "starts_at": "2026-11-25T13:00:00Z", "ends_at": "2026-11-25T14:00:00Z"},
    )
    assert moved.status_code == 200

    changed = admin.put(
        f"{API}/reservations/{occurrences[0]['id']}/recurrence",
        json={
            "scope": "series",
            "starts_at": "2026-11-16T10:00:00Z",
            "ends_at": "2026-11-16T11:00:00Z",
            "recurrence": {"frequency": "custom", "weekdays": [0, 2], "until_date": "2026-11-30"},
        },
    )

    assert changed.status_code == 200
    state = current(admin)
    exception = state[occurrences[1]["id"]]
    assert exception["starts_at"] == "2026-11-25T13:00+00:00"
    assert exception["original_start"] == "2026-11-23T10:00+00:00"
    assert exception["is_exception"] is True
    assert exception["recurrence_frequency"] == "custom"
    assert exception["recurrence_weekdays"] == [0, 2]
    series = sorted(
        (item for item in state.values() if item["series_id"] == occurrences[0]["series_id"]),
        key=lambda item: item["occurrence_index"],
    )
    assert [item["original_start"][:10] for item in series] == [
        "2026-11-16",
        "2026-11-18",
        "2026-11-23",
        "2026-11-25",
        "2026-11-30",
    ]


def test_following_recurrence_change_splits_series(clients):
    admin, member = clients
    occurrences = weekly_series(member)
    changed = admin.put(
        f"{API}/reservations/{occurrences[1]['id']}/recurrence",
        json={
            "scope": "following",
            "starts_at": "2026-11-24T12:00:00Z",
            "ends_at": "2026-11-24T13:00:00Z",
            "recurrence": {"frequency": "weekly", "until_date": "2026-12-01"},
        },
    )

    assert changed.status_code == 200
    state = current(admin)
    original = state[occurrences[0]["id"]]
    new_series = state[occurrences[1]["id"]]
    assert original["series_id"] == occurrences[0]["series_id"]
    assert original["recurrence_until"] == "2026-11-16"
    assert new_series["series_id"] != original["series_id"]
    assert new_series["starts_at"] == "2026-11-24T12:00+00:00"
    assert new_series["recurrence_until"] == "2026-12-01"


def test_shortening_a_series_cancels_the_extra_occurrences(clients):
    admin, member = clients
    occurrences = weekly_series(member)
    changed = admin.put(
        f"{API}/reservations/{occurrences[0]['id']}/recurrence",
        json={
            "starts_at": "2026-11-16T10:00:00Z",
            "ends_at": "2026-11-16T11:00:00Z",
            "recurrence": {"frequency": "weekly", "until_date": "2026-11-23"},
        },
    )
    assert changed.status_code == 200
    assert occurrences[2]["id"] not in current(admin)


def test_recurrence_change_conflicts_roll_back_without_override(clients):
    admin, member = clients
    reservation = weekly_series(member)[0]
    assert create_request(member, "2026-11-18T10:00:00Z", "2026-11-18T11:00:00Z").status_code == 201

    body = {
        "scope": "series",
        "starts_at": "2026-11-16T10:00:00Z",
        "ends_at": "2026-11-16T11:00:00Z",
        "recurrence": {"frequency": "custom", "weekdays": [0, 2], "until_date": "2026-11-25"},
    }
    url = f"{API}/reservations/{reservation['id']}/recurrence"
    blocked = admin.put(url, json=body)
    assert blocked.status_code == 409
    assert len(blocked.json()["detail"]["conflicts"]) == 1
    state = current(admin)
    assert state[reservation["id"]]["recurrence_frequency"] == "weekly"
    assert len([item for item in state.values() if item["series_id"] == reservation["series_id"]]) == 3

    assert admin.put(url, json={**body, "allow_conflicts": True}).status_code == 200
    assert member.put(url, json={**body, "allow_conflicts": True}).status_code == 403


@pytest.mark.parametrize(
    ("recurrence", "message"),
    [
        (
            {"frequency": "weekly", "until_date": "2026-11-01"},
            "La fin de la récurrence doit suivre son début.",
        ),
        ({"frequency": "weekly", "until_date": "2028-01-01"}, "La récurrence ne peut pas dépasser un an."),
        (
            {"frequency": "custom", "weekdays": [], "until_date": "2026-12-01"},
            "Choisissez au moins un jour de la semaine.",
        ),
        (
            {"frequency": "custom", "weekdays": [0, 1, 2, 3, 4], "until_date": "2027-06-01"},
            "La série est limitée à 52 occurrences.",
        ),
    ],
)
def test_invalid_recurrences_are_rejected(clients, recurrence, message):
    _, member = clients
    response = create_request(member, "2026-11-16T10:00:00Z", "2026-11-16T11:00:00Z", recurrence)
    assert response.status_code == 422
    assert response.json()["detail"] == message


# --- Cancellation by the organizer --------------------------------------------


def test_members_cancel_their_approved_upcoming_bookings_and_admins_are_told(clients, mailer):
    admin, member = clients
    reservation_id = create_request(member, "2030-03-05T10:00:00Z", "2030-03-05T11:00:00Z").json()[
        "reservations"
    ][0]["id"]
    assert admin.post(f"{API}/reservations/{reservation_id}/approve", json={}).status_code == 200

    cancelled = member.post(f"{API}/reservations/{reservation_id}/cancel", json={})
    assert cancelled.status_code == 200
    assert cancelled.json()["reservations"][0]["status"] == "cancelled"
    recipient, subject, body = mailer.sent[-1]
    assert (recipient, subject) == ("ada@example.com", "Réservation annulée par son organisateur")
    assert "Sam Member a annulé sa réservation « Atelier partagé »" in body


def test_withdrawing_a_pending_request_does_not_email_admins(clients, mailer):
    _, member = clients
    reservation_id = create_request(member, "2030-03-05T10:00:00Z", "2030-03-05T11:00:00Z").json()[
        "reservations"
    ][0]["id"]
    sent_before = len(mailer.sent)
    assert member.post(f"{API}/reservations/{reservation_id}/cancel", json={}).status_code == 200
    assert len(mailer.sent) == sent_before


def test_members_cannot_cancel_an_approved_booking_that_has_started(clients):
    admin, member = clients
    reservation_id = create_request(member, "2026-01-05T10:00:00Z", "2026-01-05T11:00:00Z").json()[
        "reservations"
    ][0]["id"]
    admin.post(f"{API}/reservations/{reservation_id}/approve", json={})

    blocked = member.post(f"{API}/reservations/{reservation_id}/cancel", json={})
    assert blocked.status_code == 409
    assert admin.post(f"{API}/reservations/{reservation_id}/cancel", json={}).status_code == 200


def test_members_cancel_the_rest_of_their_approved_series(clients):
    admin, member = clients
    created = create_request(
        member,
        "2030-03-04T10:00:00Z",
        "2030-03-04T11:00:00Z",
        {"frequency": "weekly", "until_date": "2030-03-25"},
    )
    first, second, *_ = created.json()["reservations"]
    assert (
        admin.post(f"{API}/reservations/{first['id']}/approve", json={"scope": "series"}).status_code == 200
    )

    cancelled = member.post(f"{API}/reservations/{second['id']}/cancel", json={"scope": "following"})
    assert cancelled.status_code == 200
    assert len(cancelled.json()["reservations"]) == 3
    remaining = current(admin)
    assert remaining[first["id"]]["status"] == "approved"
    assert second["id"] not in remaining


def test_every_admin_receives_new_requests(clients, make_client, mailer):
    admin, member = clients
    third = admin.post("/api/invitations").json()["token"]
    other = (
        make_client()
        .post(
            "/api/auth/register",
            json={"name": "Lou", "email": "lou@example.com", "password": PASSWORD, "invite_token": third},
        )
        .json()["user"]
    )
    assert admin.patch(f"/api/members/{other['id']}", json={"role": "admin"}).status_code == 200

    create_request(member, "2030-03-05T10:00:00Z", "2030-03-05T11:00:00Z")
    recipients = {
        recipient for recipient, subject, _ in mailer.sent if subject == "Nouvelle demande de réservation"
    }
    assert recipients == {"ada@example.com", "lou@example.com"}

from server.core.db import connect

from .conftest import PASSWORD


def test_signup_bootstrap_and_authentication(clients):
    admin, member = clients

    assert admin.get("/api/session").json()["user"]["role"] == "admin"
    assert member.get("/api/session").json()["user"]["role"] == "member"
    uninvited = admin.post(
        "/api/auth/register",
        json={"name": "Uninvited", "email": "uninvited@example.com", "password": PASSWORD},
    )
    assert uninvited.status_code == 403
    assert member.post("/api/auth/logout").status_code == 204
    assert member.get("/api/session").json()["user"] is None
    assert member.post("/api/creneau/reservations", json={}).status_code == 401


def test_invitation_is_one_time_and_can_be_revoked(clients):
    admin, _ = clients
    invitation = admin.post("/api/invitations").json()
    listed = admin.get("/api/invitations")
    assert listed.status_code == 200
    assert all("token" not in item for item in listed.json())

    assert admin.delete(f"/api/invitations/{invitation['id']}").status_code == 204
    revoked = admin.post(
        "/api/auth/register",
        json={
            "name": "Revoked Invite",
            "email": "revoked@example.com",
            "password": PASSWORD,
            "invite_token": invitation["token"],
        },
    )
    assert revoked.status_code == 400

    usable = admin.post("/api/invitations").json()
    registration = {
        "name": "New Member",
        "email": "new@example.com",
        "password": PASSWORD,
        "invite_token": usable["token"],
    }
    assert admin.post("/api/auth/register", json=registration).status_code == 200
    reused = admin.post("/api/auth/register", json={**registration, "email": "second@example.com"})
    assert reused.status_code == 400
    assert (
        admin.post("/api/auth/login", json={"email": "ada@example.com", "password": PASSWORD}).status_code
        == 200
    )
    assert admin.delete(f"/api/invitations/{usable['id']}").status_code == 409


def test_failed_registration_does_not_consume_the_invitation(clients):
    admin, _ = clients
    invitation = admin.post("/api/invitations").json()
    duplicate_email = {
        "name": "Duplicate",
        "email": "sam@example.com",
        "password": PASSWORD,
        "invite_token": invitation["token"],
    }
    assert admin.post("/api/auth/register", json=duplicate_email).status_code == 409
    fresh = {**duplicate_email, "email": "fresh@example.com"}
    assert admin.post("/api/auth/register", json=fresh).status_code == 200


def test_expired_invitation_cannot_register_a_member(clients, settings):
    admin, _ = clients
    invitation = admin.post("/api/invitations").json()
    connection = connect(settings.database_path)
    try:
        connection.execute(
            "UPDATE invitations SET expires_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", invitation["id"]),
        )
    finally:
        connection.close()

    expired = admin.post(
        "/api/auth/register",
        json={
            "name": "Expired Invite",
            "email": "expired@example.com",
            "password": PASSWORD,
            "invite_token": invitation["token"],
        },
    )
    assert expired.status_code == 400


def test_deactivated_member_loses_access_but_keeps_reservations(clients):
    admin, member = clients
    space_id = admin.get("/api/creneau/spaces").json()[0]["id"]
    created = member.post(
        "/api/creneau/reservations",
        json={
            "title": "Atelier",
            "space_id": space_id,
            "starts_at": "2026-11-19T10:00:00Z",
            "ends_at": "2026-11-19T11:00:00Z",
        },
    )
    member_id = member.get("/api/session").json()["user"]["id"]

    deactivated = admin.patch(f"/api/members/{member_id}", json={"active": False})
    assert deactivated.status_code == 200
    assert deactivated.json()["active"] is False
    assert member.get("/api/session").json()["user"] is None
    assert member.get("/api/creneau/reservations/mine").status_code == 401
    login = {"email": "sam@example.com", "password": PASSWORD}
    assert member.post("/api/auth/login", json=login).status_code == 403
    assert created.json()["reservations"][0]["id"] in {
        item["id"] for item in admin.get("/api/creneau/reservations").json()
    }

    reactivated = admin.patch(f"/api/members/{member_id}", json={"active": True})
    assert reactivated.status_code == 200
    assert reactivated.json()["active"] is True
    assert member.post("/api/auth/login", json=login).status_code == 200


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
        wrong = member.post(
            "/api/auth/login", json={"email": "sam@example.com", "password": "wrong-password"}
        )
        assert wrong.status_code == 401
    limited = member.post("/api/auth/login", json={"email": "sam@example.com", "password": PASSWORD})
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "900"


def test_unknown_email_and_wrong_password_are_indistinguishable(clients):
    _, member = clients
    unknown = member.post("/api/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    wrong = member.post("/api/auth/login", json={"email": "sam@example.com", "password": "wrong-password"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


def test_invitation_email_sends_the_existing_shareable_link(clients, mailer):
    admin, _ = clients
    invitation = admin.post("/api/invitations").json()

    response = admin.post(
        f"/api/invitations/{invitation['id']}/email",
        json={"email": "new-member@example.com", "token": invitation["token"]},
    )

    assert response.status_code == 200
    assert response.json() == {"sent": True}
    recipient, subject, body = mailer.sent[-1]
    assert recipient == "new-member@example.com"
    assert subject == "Votre invitation à rejoindre Créneau"
    assert f"https://creneau.example/?invite={invitation['token']}" in body


def test_invitation_email_requires_the_matching_token(clients):
    admin, _ = clients
    first = admin.post("/api/invitations").json()
    second = admin.post("/api/invitations").json()
    mismatched = admin.post(
        f"/api/invitations/{first['id']}/email",
        json={"email": "someone@example.com", "token": second["token"]},
    )
    assert mismatched.status_code == 403


def test_validation_errors_have_a_readable_message(clients):
    _, member = clients
    response = member.post("/api/auth/login", json={"email": "x"})
    assert response.status_code == 422
    assert response.json()["detail"]["message"] == "Certaines informations sont invalides."

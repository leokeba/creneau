import re

import pytest

from server.core.accounts import public_link
from server.core.config import Settings
from server.core.db import connect
from server.core.mail import EmailConfigurationError

from .conftest import PASSWORD

NEW_PASSWORD = "another-secure-password"


def user_id(client) -> str:
    return client.get("/api/session").json()["user"]["id"]


def reset_token_from(body: str) -> str:
    match = re.search(r"\?reset=([\w-]+)", body)
    assert match, body
    return match.group(1)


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


# --- Password reset and own account ------------------------------------------


def test_password_reset_email_sets_a_new_password_and_signs_out_elsewhere(clients, make_client, mailer):
    _, member = clients
    visitor = make_client()

    assert visitor.post("/api/auth/password-reset", json={"email": " Sam@Example.com "}).status_code == 204
    recipient, subject, body = mailer.sent[-1]
    assert (recipient, subject) == ("sam@example.com", "Réinitialisation de votre mot de passe Créneau")
    assert "https://creneau.example/?reset=" in body
    token = reset_token_from(body)

    reset = visitor.post("/api/auth/password-reset/confirm", json={"token": token, "password": NEW_PASSWORD})
    assert reset.status_code == 200
    assert reset.json()["user"]["email"] == "sam@example.com"
    assert visitor.get("/api/session").json()["user"]["email"] == "sam@example.com"
    # Every earlier session ends with the old password.
    assert member.get("/api/session").json()["user"] is None
    old = {"email": "sam@example.com", "password": PASSWORD}
    assert member.post("/api/auth/login", json=old).status_code == 401
    new = {"email": "sam@example.com", "password": NEW_PASSWORD}
    assert member.post("/api/auth/login", json=new).status_code == 200

    reused = visitor.post("/api/auth/password-reset/confirm", json={"token": token, "password": PASSWORD})
    assert reused.status_code == 400


def test_password_reset_request_does_not_reveal_who_has_an_account(clients, make_client, mailer):
    admin, member = clients
    visitor = make_client()
    sent_before = len(mailer.sent)
    unknown = visitor.post("/api/auth/password-reset", json={"email": "nobody@example.com"})
    assert unknown.status_code == 204
    assert len(mailer.sent) == sent_before

    admin.patch(f"/api/members/{user_id(member)}", json={"active": False})
    deactivated = visitor.post("/api/auth/password-reset", json={"email": "sam@example.com"})
    assert deactivated.status_code == 204
    assert len(mailer.sent) == sent_before


def test_password_reset_delivery_failure_is_not_reported(clients, make_client, mailer):
    from server.core.mail import EmailDeliveryError

    mailer.error = EmailDeliveryError("relay down")
    response = make_client().post("/api/auth/password-reset", json={"email": "sam@example.com"})
    assert response.status_code == 204


def test_password_reset_requests_are_rate_limited(clients, make_client):
    visitor = make_client()
    for _ in range(5):
        assert visitor.post("/api/auth/password-reset", json={"email": "sam@example.com"}).status_code == 204
    assert visitor.post("/api/auth/password-reset", json={"email": "sam@example.com"}).status_code == 429


def test_only_the_latest_reset_link_works_and_expired_ones_fail(clients, make_client, mailer, settings):
    visitor = make_client()
    visitor.post("/api/auth/password-reset", json={"email": "sam@example.com"})
    first = reset_token_from(mailer.sent[-1][2])
    visitor.post("/api/auth/password-reset", json={"email": "sam@example.com"})
    second = reset_token_from(mailer.sent[-1][2])

    replaced = visitor.post(
        "/api/auth/password-reset/confirm", json={"token": first, "password": NEW_PASSWORD}
    )
    assert replaced.status_code == 400

    connection = connect(settings.database_path)
    try:
        connection.execute("UPDATE password_resets SET expires_at = '2000-01-01T00:00:00+00:00'")
    finally:
        connection.close()
    expired = visitor.post(
        "/api/auth/password-reset/confirm", json={"token": second, "password": NEW_PASSWORD}
    )
    assert expired.status_code == 400


@pytest.mark.parametrize(
    ("public_url", "allowed"),
    [
        ("https://creneau.example.com", True),
        ("http://localhost:5173", True),
        ("http://debian-nvidia.local:5173", True),
        ("http://192.168.10.59:5173", True),
        ("http://creneau.example.com", False),
        ("http://8.8.8.8", False),
        ("", False),
    ],
)
def test_emailed_links_need_https_outside_the_local_network(tmp_path, public_url, allowed):
    settings = Settings(database_path=tmp_path / "unused.sqlite3", public_url=public_url)
    if allowed:
        assert public_link(settings, "reset", "abc") == f"{public_url}/?reset=abc"
    else:
        with pytest.raises(EmailConfigurationError):
            public_link(settings, "reset", "abc")


def test_password_change_needs_the_current_password_and_keeps_only_this_session(clients, make_client):
    _, member = clients
    other_device = make_client()
    login = {"email": "sam@example.com", "password": PASSWORD}
    assert other_device.post("/api/auth/login", json=login).status_code == 200

    wrong = member.post(
        "/api/account/password", json={"current_password": "not-my-password", "new_password": NEW_PASSWORD}
    )
    assert wrong.status_code == 422
    assert wrong.json()["detail"] == "Le mot de passe actuel est incorrect."

    changed = member.post(
        "/api/account/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert changed.status_code == 204
    assert member.get("/api/session").json()["user"]["email"] == "sam@example.com"
    assert other_device.get("/api/session").json()["user"] is None
    assert other_device.post("/api/auth/login", json=login).status_code == 401
    new_login = {"email": "sam@example.com", "password": NEW_PASSWORD}
    assert other_device.post("/api/auth/login", json=new_login).status_code == 200


def test_members_rename_themselves(clients):
    _, member = clients
    renamed = member.patch("/api/account", json={"name": "  Sam Renamed  "})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Sam Renamed"
    assert member.get("/api/session").json()["user"]["name"] == "Sam Renamed"
    assert member.patch("/api/account", json={"name": "  x "}).status_code == 422


def test_admin_reset_link_lets_a_member_choose_a_new_password(clients, make_client):
    admin, member = clients
    member_id = user_id(member)

    assert member.post(f"/api/members/{member_id}/password-reset").status_code == 403
    assert admin.post(f"/api/members/{user_id(admin)}/password-reset").status_code == 409
    created = admin.post(f"/api/members/{member_id}/password-reset")
    assert created.status_code == 201
    token = created.json()["token"]

    confirmed = make_client().post(
        "/api/auth/password-reset/confirm", json={"token": token, "password": NEW_PASSWORD}
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["user"]["id"] == member_id

    admin.patch(f"/api/members/{member_id}", json={"active": False})
    assert admin.post(f"/api/members/{member_id}/password-reset").status_code == 409


# --- Roles -------------------------------------------------------------------


def test_admins_promote_and_demote_other_accounts(clients):
    admin, member = clients
    admin_id, member_id = user_id(admin), user_id(member)

    assert member.patch(f"/api/members/{admin_id}", json={"role": "member"}).status_code == 403
    promoted = admin.patch(f"/api/members/{member_id}", json={"role": "admin"})
    assert promoted.status_code == 200
    assert promoted.json()["role"] == "admin"
    # The change applies to the open session straight away.
    assert member.get("/api/members").status_code == 200

    demoted = member.patch(f"/api/members/{admin_id}", json={"role": "member"})
    assert demoted.status_code == 200
    assert admin.get("/api/members").status_code == 403
    assert admin.get("/api/session").json()["user"]["role"] == "member"


def test_the_place_always_keeps_an_active_admin(clients):
    admin, member = clients
    admin_id, member_id = user_id(admin), user_id(member)

    assert admin.patch(f"/api/members/{admin_id}", json={"role": "member"}).status_code == 409
    assert admin.patch(f"/api/members/{member_id}", json={}).status_code == 422

    admin.patch(f"/api/members/{member_id}", json={"role": "admin"})
    still_admin = admin.patch(f"/api/members/{member_id}", json={"active": False})
    assert still_admin.status_code == 409
    assert still_admin.json()["detail"] == "Retirez d’abord les droits d’administration de ce compte."

    admin.patch(f"/api/members/{member_id}", json={"role": "member"})
    admin.patch(f"/api/members/{member_id}", json={"active": False})
    inactive = admin.patch(f"/api/members/{member_id}", json={"role": "admin"})
    assert inactive.status_code == 409
    assert inactive.json()["detail"] == "Réactivez d’abord ce compte."

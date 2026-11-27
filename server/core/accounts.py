"""HTTP routes for shared accounts: session, sign-up, password reset, own
account, invitations, members.

These routes belong to the place, not to Créneau: a future sibling app reuses
the same accounts and the same session cookie.
"""

from __future__ import annotations

import ipaddress
import logging
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from .auth import (
    SESSION_COOKIE,
    Account,
    AdminUser,
    AppMailer,
    AppSettings,
    AuthThrottle,
    CurrentUser,
    Db,
    OptionalUser,
    Role,
    clear_session_cookie,
    create_session,
    set_session_cookie,
)
from .config import Settings
from .db import connect, new_id, transaction, utc_now
from .errors import (
    AppError,
    BadGateway,
    Conflict,
    Forbidden,
    Invalid,
    NotFound,
    ServiceUnavailable,
    Unauthorized,
)
from .mail import EmailConfigurationError, EmailDeliveryError, valid_email_address
from .security import dummy_password_hash, hash_password, hash_token, new_token, tokens_match, verify_password

INVITATION_DAYS = 7
# A link requested by email is short-lived; one an admin hands over lasts a day.
RESET_EMAIL_LIFETIME = timedelta(hours=1)
RESET_ADMIN_LIFETIME = timedelta(hours=24)
logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


# --- Schemas -----------------------------------------------------------------


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    role: Role
    active: bool

    @classmethod
    def of(cls, account: Account) -> UserOut:
        return cls(**account.__dict__)


class MemberOut(UserOut):
    created_at: str


class SessionOut(BaseModel):
    user: UserOut | None
    has_users: bool


class AuthResult(BaseModel):
    user: UserOut


class RegisterInput(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    invite_token: str | None = Field(default=None, min_length=16, max_length=256)


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class MemberUpdate(BaseModel):
    active: bool | None = None
    role: Role | None = None


class ProfileInput(BaseModel):
    name: str = Field(min_length=2, max_length=80)


class PasswordChangeInput(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class PasswordResetRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class PasswordResetInput(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    password: str = Field(min_length=10, max_length=128)


class CreatedPasswordReset(BaseModel):
    expires_at: str
    # Returned once, at creation; only its hash is stored.
    token: str


class InvitationOut(BaseModel):
    id: str
    created_at: str
    expires_at: str
    redeemed_at: str | None
    revoked_at: str | None


class CreatedInvitation(BaseModel):
    id: str
    expires_at: str
    # Returned once, at creation; only its hash is stored.
    token: str


class InvitationEmailInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    token: str = Field(min_length=16, max_length=256)


class EmailSent(BaseModel):
    sent: bool


def normalize_email(value: str) -> str:
    email = value.strip().lower()
    if not valid_email_address(email):
        raise Invalid("Adresse e-mail invalide.")
    return email


def _local_network_host(hostname: str | None) -> bool:
    """Hosts only reachable from this machine or the local network (mDNS, private IPs)."""
    if not hostname:
        return False
    if hostname == "localhost" or hostname.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return address.is_loopback or address.is_private


def public_link(settings: Settings, parameter: str, token: str) -> str:
    """A link carrying a one-use token, for emails.

    Plain HTTP is accepted only for local-network hosts: anywhere else the
    token would cross the internet unencrypted.
    """
    base_url = settings.public_url
    if not base_url:
        raise EmailConfigurationError("Set CRENEAU_PUBLIC_URL to the public Créneau URL.")
    parsed = urlsplit(base_url)
    if not parsed.netloc or parsed.scheme not in {"https", "http"}:
        raise EmailConfigurationError("CRENEAU_PUBLIC_URL must be an absolute HTTP or HTTPS URL.")
    if parsed.scheme != "https" and not _local_network_host(parsed.hostname):
        raise EmailConfigurationError("CRENEAU_PUBLIC_URL must use HTTPS outside the local network.")
    return f"{base_url}/?{parameter}={quote(token, safe='')}"


def invite_url(settings: Settings, token: str) -> str:
    return public_link(settings, "invite", token)


# --- Health ------------------------------------------------------------------


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def readiness(settings: AppSettings) -> dict[str, str]:
    # Not using the Db dependency: connecting would silently recreate a missing file.
    if not settings.database_path.is_file():
        raise ServiceUnavailable("La base de données n’est pas disponible.")
    try:
        with closing(connect(settings.database_path)) as connection:
            connection.execute("SELECT COUNT(*) FROM users").fetchone()
    except (OSError, sqlite3.Error) as error:
        logger.exception("Database readiness check failed.")
        raise ServiceUnavailable("La base de données n’est pas disponible.") from error
    return {"status": "ready"}


# --- Session and authentication ---------------------------------------------


@router.get("/session")
def get_session(user: OptionalUser, db: Db) -> SessionOut:
    has_users = db.execute("SELECT EXISTS(SELECT 1 FROM users)").fetchone()[0]
    return SessionOut(user=UserOut.of(user) if user else None, has_users=bool(has_users))


INVALID_INVITATION = "Cette invitation est invalide, expirée ou déjà utilisée."


@router.post("/auth/register")
def register(
    payload: RegisterInput,
    request: Request,
    response: Response,
    db: Db,
    settings: AppSettings,
) -> AuthResult:
    """The first account bootstraps the place as admin; later ones need an invitation."""
    email = normalize_email(payload.email)
    throttle = AuthThrottle(db, request)
    throttle.check()
    try:
        with transaction(db):
            has_users = db.execute("SELECT EXISTS(SELECT 1 FROM users)").fetchone()[0]
            if has_users and payload.invite_token is None:
                raise Forbidden("L’inscription se fait uniquement sur invitation.")
            account = Account(
                id=new_id(),
                name=payload.name.strip(),
                email=email,
                role="member" if has_users else "admin",
                active=True,
            )
            db.execute(
                """
                INSERT INTO users (id, name, email, password_hash, role, active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (account.id, account.name, email, hash_password(payload.password), account.role, utc_now()),
            )
            if has_users:
                assert payload.invite_token is not None
                redeemed = db.execute(
                    """
                    UPDATE invitations SET redeemed_at = ?, redeemed_by = ?
                    WHERE token_hash = ? AND redeemed_at IS NULL
                      AND revoked_at IS NULL AND expires_at > ?
                    """,
                    (utc_now(), account.id, hash_token(payload.invite_token), utc_now()),
                )
                if redeemed.rowcount != 1:
                    raise AppError(INVALID_INVITATION)
            token = create_session(db, account.id)
    except AppError:
        throttle.record_failure()
        raise
    except sqlite3.IntegrityError as error:
        throttle.record_failure()
        raise Conflict("Cette adresse e-mail est déjà utilisée.") from error
    throttle.clear()
    set_session_cookie(response, token, settings)
    return AuthResult(user=UserOut.of(account))


@router.post("/auth/login")
def login(
    payload: LoginInput,
    request: Request,
    response: Response,
    db: Db,
    settings: AppSettings,
) -> AuthResult:
    email = payload.email.strip().lower()
    throttle = AuthThrottle(db, request, email)
    throttle.check()
    row = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    password_ok = verify_password(payload.password, row["password_hash"] if row else dummy_password_hash())
    if row is None or not password_ok:
        throttle.record_failure()
        raise Unauthorized("Adresse e-mail ou mot de passe incorrect.")
    if not row["active"]:
        throttle.record_failure()
        raise Forbidden("Ce compte a été désactivé. Contactez l’administration du lieu.")
    throttle.clear()
    token = create_session(db, row["id"])
    set_session_cookie(response, token, settings)
    return AuthResult(user=UserOut.of(Account.from_row(row)))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, db: Db) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
    response = Response(status_code=204)
    clear_session_cookie(response)
    return response


# --- Password reset ----------------------------------------------------------

INVALID_RESET = "Ce lien de réinitialisation est invalide, expiré ou déjà utilisé."


def _issue_password_reset(
    db: sqlite3.Connection, user_id: str, lifetime: timedelta, created_by: str | None = None
) -> CreatedPasswordReset:
    token = new_token()
    reset = CreatedPasswordReset(
        expires_at=(datetime.now(UTC) + lifetime).isoformat(timespec="seconds"), token=token
    )
    with transaction(db):
        # A new link replaces any earlier one that was not used.
        db.execute("DELETE FROM password_resets WHERE user_id = ? AND used_at IS NULL", (user_id,))
        db.execute(
            """
            INSERT INTO password_resets (id, token_hash, user_id, created_by, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (new_id(), hash_token(token), user_id, created_by, utc_now(), reset.expires_at),
        )
    return reset


@router.post("/auth/password-reset", status_code=204)
def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    db: Db,
    settings: AppSettings,
    mailer: AppMailer,
) -> Response:
    """Email a reset link. The answer is the same whether or not the address has
    an account, so this does not reveal who is a member."""
    email = payload.email.strip().lower()
    throttle = AuthThrottle(db, request, "password-reset")
    throttle.check()
    # Every request counts, successful or not: this caps the emails one client can trigger.
    throttle.record_failure()
    try:
        public_link(settings, "reset", "check")
    except EmailConfigurationError as error:
        logger.warning("Password reset email is unavailable: %s", error)
        raise ServiceUnavailable(
            "La réinitialisation par e-mail n’est pas disponible. Contactez l’administration du lieu."
        ) from error
    row = db.execute("SELECT * FROM users WHERE email = ? AND active = 1", (email,)).fetchone()
    if row is not None:
        reset = _issue_password_reset(db, row["id"], RESET_EMAIL_LIFETIME)
        try:
            mailer.send(
                email,
                "Réinitialisation de votre mot de passe Créneau",
                (
                    f"Bonjour {row['name']},\n\n"
                    "Une réinitialisation du mot de passe de votre compte Créneau a été demandée.\n\n"
                    "Choisissez un nouveau mot de passe avec ce lien, valable une heure :\n"
                    f"{public_link(settings, 'reset', reset.token)}\n\n"
                    "Si vous n’êtes pas à l’origine de cette demande, ignorez cet e-mail : "
                    "votre mot de passe reste inchangé.\n\n— Créneau"
                ),
            )
        except (EmailConfigurationError, EmailDeliveryError):
            # Reporting the failure would reveal that the account exists.
            logger.exception("Password reset email could not be sent.")
    return Response(status_code=204)


@router.post("/auth/password-reset/confirm")
def confirm_password_reset(
    payload: PasswordResetInput,
    request: Request,
    response: Response,
    db: Db,
    settings: AppSettings,
) -> AuthResult:
    """Set a new password from a reset link, sign out every other device, sign in here."""
    throttle = AuthThrottle(db, request, "password-reset-confirm")
    throttle.check()
    try:
        with transaction(db):
            row = db.execute(
                """
                SELECT u.* FROM password_resets r JOIN users u ON u.id = r.user_id
                WHERE r.token_hash = ? AND r.used_at IS NULL AND r.expires_at > ? AND u.active = 1
                """,
                (hash_token(payload.token), utc_now()),
            ).fetchone()
            if row is None:
                raise AppError(INVALID_RESET)
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(payload.password), row["id"]),
            )
            db.execute(
                "UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                (utc_now(), row["id"]),
            )
            db.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
            token = create_session(db, row["id"])
    except AppError:
        throttle.record_failure()
        raise
    throttle.clear()
    set_session_cookie(response, token, settings)
    return AuthResult(user=UserOut.of(Account.from_row(row)))


# --- Own account -------------------------------------------------------------


@router.patch("/account")
def update_profile(payload: ProfileInput, user: CurrentUser, db: Db) -> UserOut:
    name = payload.name.strip()
    if len(name) < 2:
        raise Invalid("Le nom doit contenir au moins 2 caractères.")
    db.execute("UPDATE users SET name = ? WHERE id = ?", (name, user.id))
    return UserOut.of(replace(user, name=name))


@router.post("/account/password", status_code=204)
def change_password(payload: PasswordChangeInput, user: CurrentUser, request: Request, db: Db) -> Response:
    """Keeps this session and signs out every other device."""
    # Same key as sign-in for this address: both are password guesses.
    throttle = AuthThrottle(db, request, user.email)
    throttle.check()
    row = db.execute("SELECT password_hash FROM users WHERE id = ?", (user.id,)).fetchone()
    if not verify_password(payload.current_password, row["password_hash"]):
        throttle.record_failure()
        raise Invalid("Le mot de passe actuel est incorrect.")
    current_token = request.cookies.get(SESSION_COOKIE, "")
    with transaction(db):
        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(payload.new_password), user.id)
        )
        db.execute(
            "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user.id, hash_token(current_token))
        )
        db.execute("DELETE FROM password_resets WHERE user_id = ? AND used_at IS NULL", (user.id,))
    throttle.clear()
    return Response(status_code=204)


# --- Invitations -------------------------------------------------------------


@router.post("/invitations", status_code=201)
def create_invitation(admin: AdminUser, db: Db) -> CreatedInvitation:
    token = new_token()
    invitation = CreatedInvitation(
        id=new_id(),
        expires_at=(datetime.now(UTC) + timedelta(days=INVITATION_DAYS)).isoformat(timespec="seconds"),
        token=token,
    )
    db.execute(
        """
        INSERT INTO invitations (id, token_hash, created_by, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (invitation.id, hash_token(token), admin.id, utc_now(), invitation.expires_at),
    )
    return invitation


@router.get("/invitations")
def list_invitations(_admin: AdminUser, db: Db) -> list[InvitationOut]:
    rows = db.execute(
        """
        SELECT id, created_at, expires_at, redeemed_at, revoked_at
        FROM invitations ORDER BY created_at DESC LIMIT 50
        """
    ).fetchall()
    return [InvitationOut(**dict(row)) for row in rows]


@router.delete("/invitations/{invitation_id}", status_code=204)
def revoke_invitation(invitation_id: str, _admin: AdminUser, db: Db) -> Response:
    invitation = db.execute(
        "SELECT redeemed_at, revoked_at FROM invitations WHERE id = ?", (invitation_id,)
    ).fetchone()
    if invitation is None:
        raise NotFound("Invitation introuvable.")
    if invitation["redeemed_at"] is not None:
        raise Conflict("Cette invitation a déjà été utilisée.")
    if invitation["revoked_at"] is None:
        db.execute("UPDATE invitations SET revoked_at = ? WHERE id = ?", (utc_now(), invitation_id))
    return Response(status_code=204)


@router.post("/invitations/{invitation_id}/email")
def email_invitation(
    invitation_id: str,
    payload: InvitationEmailInput,
    _admin: AdminUser,
    db: Db,
    settings: AppSettings,
    mailer: AppMailer,
) -> EmailSent:
    email = normalize_email(payload.email)
    invitation = db.execute(
        "SELECT token_hash, expires_at, redeemed_at, revoked_at FROM invitations WHERE id = ?",
        (invitation_id,),
    ).fetchone()
    if invitation is None:
        raise NotFound("Invitation introuvable.")
    # The admin proves they hold the link: tokens are never readable after creation.
    if not tokens_match(payload.token, invitation["token_hash"]):
        raise Forbidden("Le lien d’invitation ne correspond pas.")
    if (
        invitation["redeemed_at"] is not None
        or invitation["revoked_at"] is not None
        or invitation["expires_at"] <= utc_now()
    ):
        raise Conflict("Cette invitation n’est plus utilisable.")
    try:
        mailer.send(
            email,
            "Votre invitation à rejoindre Créneau",
            (
                "Bonjour,\n\nVous êtes invité à rejoindre l’agenda partagé Créneau.\n\n"
                f"Créez votre compte avec ce lien à usage unique :\n{invite_url(settings, payload.token)}\n\n"
                f"Ce lien expire dans {INVITATION_DAYS} jours.\n\n— Créneau"
            ),
        )
    except EmailConfigurationError as error:
        logger.warning("Invitation email configuration is incomplete: %s", error)
        raise ServiceUnavailable("La messagerie n’est pas configurée. Le lien reste utilisable.") from error
    except EmailDeliveryError as error:
        logger.exception("Invitation email delivery failed for invitation %s.", invitation_id)
        raise BadGateway("L’e-mail n’a pas pu être envoyé. Le lien reste utilisable.") from error
    return EmailSent(sent=True)


# --- Members -----------------------------------------------------------------


def _member_out(row: sqlite3.Row) -> MemberOut:
    return MemberOut(**UserOut.of(Account.from_row(row)).model_dump(), created_at=row["created_at"])


@router.get("/members")
def list_members(_admin: AdminUser, db: Db) -> list[MemberOut]:
    rows = db.execute(
        """
        SELECT * FROM users
        ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END, name COLLATE NOCASE
        """
    ).fetchall()
    return [_member_out(row) for row in rows]


def _get_member(db: sqlite3.Connection, member_id: str) -> sqlite3.Row:
    member = db.execute("SELECT * FROM users WHERE id = ?", (member_id,)).fetchone()
    if member is None:
        raise NotFound("Membre introuvable.")
    return member


@router.patch("/members/{member_id}")
def update_member(member_id: str, payload: MemberUpdate, admin: AdminUser, db: Db) -> MemberOut:
    """Change another account's role or access.

    Deactivation keeps the account and its history; it only revokes access.
    Admins cannot change their own account here, so the place always keeps at
    least one active admin.
    """
    if payload.active is None and payload.role is None:
        raise Invalid("Aucune modification à enregistrer.")
    member = _get_member(db, member_id)
    if member_id == admin.id:
        raise Conflict("Vous ne pouvez pas modifier votre propre rôle ni désactiver votre propre compte.")
    role = payload.role or member["role"]
    active = bool(member["active"]) if payload.active is None else payload.active
    if role == "admin" and not active:
        raise Conflict(
            "Réactivez d’abord ce compte."
            if payload.role == "admin"
            else "Retirez d’abord les droits d’administration de ce compte."
        )
    with transaction(db):
        db.execute("UPDATE users SET role = ?, active = ? WHERE id = ?", (role, int(active), member_id))
        if not active:
            db.execute("DELETE FROM sessions WHERE user_id = ?", (member_id,))
            db.execute("DELETE FROM password_resets WHERE user_id = ? AND used_at IS NULL", (member_id,))
    return _member_out(_get_member(db, member_id))


@router.post("/members/{member_id}/password-reset", status_code=201)
def create_member_password_reset(member_id: str, admin: AdminUser, db: Db) -> CreatedPasswordReset:
    """A reset link for the admin to hand over, for when email is not an option."""
    member = _get_member(db, member_id)
    if member_id == admin.id:
        raise Conflict("Changez votre mot de passe depuis « Mon compte ».")
    if not member["active"]:
        raise Conflict("Réactivez d’abord ce compte.")
    return _issue_password_reset(db, member_id, RESET_ADMIN_LIFETIME, created_by=admin.id)

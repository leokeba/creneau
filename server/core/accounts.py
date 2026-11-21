"""HTTP routes for shared accounts: session, sign-up, invitations, members.

These routes belong to the place, not to Créneau: a future sibling app reuses
the same accounts and the same session cookie.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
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


class MemberStatusInput(BaseModel):
    active: bool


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


def invite_url(settings: Settings, token: str) -> str:
    base_url = settings.public_url
    if not base_url:
        raise EmailConfigurationError("Set CRENEAU_PUBLIC_URL to the public Créneau URL.")
    parsed = urlsplit(base_url)
    if not parsed.netloc or parsed.scheme not in {"https", "http"}:
        raise EmailConfigurationError("CRENEAU_PUBLIC_URL must be an absolute HTTP or HTTPS URL.")
    if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise EmailConfigurationError("CRENEAU_PUBLIC_URL must use HTTPS outside localhost.")
    return f"{base_url}/?invite={quote(token, safe='')}"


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


@router.patch("/members/{member_id}")
def update_member_status(member_id: str, payload: MemberStatusInput, admin: AdminUser, db: Db) -> MemberOut:
    """Deactivation keeps the account and its history; it only revokes access."""
    member = db.execute("SELECT * FROM users WHERE id = ?", (member_id,)).fetchone()
    if member is None:
        raise NotFound("Membre introuvable.")
    if member["role"] != "member":
        raise Conflict("Un compte administrateur ne peut pas être désactivé ici.")
    if member_id == admin.id:
        raise Conflict("Vous ne pouvez pas désactiver votre propre compte.")
    with transaction(db):
        db.execute("UPDATE users SET active = ? WHERE id = ?", (int(payload.active), member_id))
        if not payload.active:
            db.execute("DELETE FROM sessions WHERE user_id = ?", (member_id,))
    return _member_out(db.execute("SELECT * FROM users WHERE id = ?", (member_id,)).fetchone())

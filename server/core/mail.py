"""Outgoing email.

Apps depend on the `Mailer` protocol, never on SMTP directly; the app factory
injects the real `SmtpMailer`, and tests inject a recording one.
"""

from __future__ import annotations

import logging
import re
import smtplib
import ssl
from collections.abc import Iterable
from email.message import EmailMessage
from email.utils import formataddr
from typing import Protocol

from .config import SmtpSettings

SMTP_TIMEOUT_SECONDS = 10
logger = logging.getLogger(__name__)


class EmailConfigurationError(Exception):
    pass


class EmailDeliveryError(Exception):
    pass


class Mailer(Protocol):
    def send(self, recipient: str, subject: str, body: str) -> None: ...


def valid_email_address(value: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value))


class SmtpMailer:
    """Google Workspace SMTP relay (STARTTLS), with optional SMTP AUTH."""

    def __init__(self, settings: SmtpSettings) -> None:
        self.settings = settings

    def send(self, recipient: str, subject: str, body: str) -> None:
        settings = self.settings
        if not valid_email_address(settings.sender):
            raise EmailConfigurationError("Set CRENEAU_EMAIL_FROM to a valid Workspace sender address.")
        if not settings.host:
            raise EmailConfigurationError("Set CRENEAU_SMTP_HOST.")
        if bool(settings.username) != bool(settings.password):
            raise EmailConfigurationError(
                "Set both CRENEAU_SMTP_USERNAME and CRENEAU_SMTP_PASSWORD, or neither."
            )
        if not valid_email_address(recipient):
            raise EmailConfigurationError("The recipient email address is invalid.")

        message = EmailMessage()
        message["From"] = formataddr((settings.sender_name, settings.sender))
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        try:
            with smtplib.SMTP(settings.host, settings.port, timeout=SMTP_TIMEOUT_SECONDS) as client:
                client.ehlo()
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
                if settings.username:
                    client.login(settings.username, settings.password)
                client.send_message(message)
        except (OSError, smtplib.SMTPException) as error:
            raise EmailDeliveryError("The SMTP relay could not deliver the message.") from error


CONFIGURATION_WARNING = "L’action a réussi, mais la configuration e-mail est incomplète."
DELIVERY_WARNING = "L’action a réussi, mais un e-mail n’a pas pu être envoyé."


def send_notifications(
    mailer: Mailer,
    recipients: Iterable[str],
    subject: str,
    body: str,
    *,
    event: str,
) -> list[str]:
    """Best-effort delivery: the action already succeeded, so failures become
    user-facing warnings instead of errors."""
    warnings: list[str] = []
    for recipient in dict.fromkeys(recipients):
        try:
            mailer.send(recipient, subject, body)
        except EmailConfigurationError as error:
            logger.warning("Email configuration prevents %s notification: %s", event, error)
            warnings.append(CONFIGURATION_WARNING)
            break
        except EmailDeliveryError:
            logger.exception("Email delivery failed for %s notification.", event)
            if DELIVERY_WARNING not in warnings:
                warnings.append(DELIVERY_WARNING)
    return warnings

"""Email messages and the delivery adapter (O5; T3 B3).

**Rendering.** Plain text only, from fixed templates. The only variable parts are the link
(built from the configured Web origin and, for token emails, the token in the URL
*fragment*: ``/verify-email#token=...`` and ``/reset-password#token=...``; a fragment is never
sent to a server, so it cannot reach access logs, and the Web pages must also send
``Referrer-Policy: no-referrer``) and the recipient, an address that passed
``canonical_email`` (no whitespace or control characters, so no header injection). No user
input is ever placed in a message. ``Message-ID`` is derived from the outbox ID, so a
redelivered message has the same ID (the idempotency key, where a provider honours it).

**Delivery.** ``EmailSender`` is the provider abstraction; ``SmtpSender`` is the only
implementation in T3 (Mailpit locally and in CI; the production provider is chosen before
T6). Every network step has a timeout. Failures raise ``DeliveryError`` with the exception
class name and whether the failure is permanent (an SMTP 5xx reply); the server's reply text
is never kept, logged or stored, because it may contain the address.
"""

from __future__ import annotations

import smtplib
import ssl
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import formatdate
from typing import Final, Protocol

from app.auth.events import Template

SUBJECTS: Final[dict[Template, str]] = {
    "verify_email": "Finish creating your Pebble account",
    "reset_password": "Choose a new Pebble password",
    "account_exists": "You already have a Pebble account",
    "password_changed": "Your Pebble password was changed",
}

_BODIES: Final[dict[Template, str]] = {
    "verify_email": (
        "Welcome to Pebble.\n\n"
        "To confirm your email address and choose a password, open this link within 24 "
        "hours:\n\n"
        "{link}\n\n"
        "The link works once. If you have several of these emails, use the newest.\n\n"
        "If you didn't ask for a Pebble account, ignore this message. Nobody can use an "
        "account with this address unless they open the link.\n"
    ),
    "reset_password": (
        "Someone asked to reset the password of your Pebble account.\n\n"
        "To choose a new password, open this link within 30 minutes:\n\n"
        "{link}\n\n"
        "If you did not ask for this, ignore this message: your password has not changed.\n"
    ),
    "account_exists": (
        "Someone tried to create a Pebble account with this email address, but it already "
        "has an account.\n\n"
        "If this was you, sign in, or reset your password if you have forgotten it:\n\n"
        "{link}\n\n"
        "If this was not you, you can ignore this message.\n"
    ),
    "password_changed": (
        "The password of your Pebble account was just changed, and other signed-in devices "
        "were signed out.\n\n"
        "If you did not do this, reset your password now:\n\n"
        "{link}\n"
    ),
}

_PATHS: Final[dict[Template, str]] = {
    "verify_email": "/verify-email",
    "reset_password": "/reset-password",
    "account_exists": "/sign-in",
    "password_changed": "/reset-password",
}


def email_link(web_base_url: str, template: Template, token: str | None) -> str:
    """The link of an email; a token goes in the fragment, never the query or path."""
    link = f"{web_base_url}{_PATHS[template]}"
    return f"{link}#token={token}" if token is not None else link


def render(
    *,
    outbox_id: uuid.UUID,
    template: Template,
    to_address: str,
    mail_from: str,
    web_base_url: str,
    token: str | None,
) -> EmailMessage:
    if ("\r" in to_address) or ("\n" in to_address):
        raise ValueError("recipient address contains a line break")
    message = EmailMessage(policy=SMTP_POLICY)
    message["From"] = mail_from
    message["To"] = to_address
    message["Subject"] = SUBJECTS[template]
    message["Date"] = formatdate(usegmt=True)
    domain = mail_from.rsplit("@", 1)[1]
    message["Message-ID"] = f"<{outbox_id}@{domain}>"
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(_BODIES[template].format(link=email_link(web_base_url, template, token)))
    return message


class DeliveryError(Exception):
    """A failed delivery: the exception class name and whether retrying is pointless."""

    def __init__(self, error_class: str, *, permanent: bool) -> None:
        super().__init__(error_class)
        self.error_class = error_class
        self.permanent = permanent


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> None: ...


@dataclass(frozen=True, slots=True)
class SmtpSender:
    host: str
    port: int
    security: str = "starttls"
    timeout: float = 10.0
    _context: ssl.SSLContext = field(default_factory=ssl.create_default_context, repr=False)

    def _connect(self) -> smtplib.SMTP:
        if self.security == "tls":
            return smtplib.SMTP_SSL(
                self.host, self.port, timeout=self.timeout, context=self._context
            )
        client = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
        if self.security == "starttls":
            client.starttls(context=self._context)
        return client

    def send(self, message: EmailMessage) -> None:
        try:
            with self._connect() as client:
                client.send_message(message)
        except smtplib.SMTPRecipientsRefused as error:
            codes = [code for code, _reply in error.recipients.values()]
            permanent = bool(codes) and all(500 <= code < 600 for code in codes)
            raise DeliveryError(type(error).__name__, permanent=permanent) from None
        except smtplib.SMTPResponseException as error:
            raise DeliveryError(
                type(error).__name__, permanent=500 <= error.smtp_code < 600
            ) from None
        except (smtplib.SMTPException, OSError) as error:
            raise DeliveryError(type(error).__name__, permanent=False) from None

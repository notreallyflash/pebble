"""Opaque tokens, digests and keyed derivations (transition record §6.2, §6.5, §6.7; N2, O8).

Every value here is either random from the OS CSPRNG (``secrets``) or a keyed HMAC-SHA256
with a distinct, versioned domain-separation label, so one derivation can never stand in
for another even if two of them were ever computed with the same key.

* Session tokens: 32 random bytes, sent as URL-safe base64 (43 characters). The database
  stores only ``token_digest(token)`` (SHA-256).
* Email tokens (N2): never stored. The database stores a random 32-byte ``seed`` and the
  digest of ``derive_email_token(key, purpose, seed)``; the outbox dispatcher re-derives the
  token when it sends the email. A database copy alone yields no usable token.
* CSRF token (O8): ``HMAC(csrf_key, session token digest)``; it changes whenever the session
  token changes, and needs no storage.
* Rate-limit subjects (O7): ``HMAC(rate_limit_key, kind, value)``; raw emails and IP addresses
  are never stored.
* Security-event IP identifiers (O17): a 64-bit prefix of ``HMAC(rate_limit_key, ip)`` under
  its own label. The rate-limit key's purpose is pseudonymising subjects; the label keeps the
  logged identifier unrelated to any stored subject HMAC.

The functions take raw key bytes (``app.config.decode_key``) and never log anything.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from typing import Final, Literal

TOKEN_BYTES: Final = 32
DIGEST_BYTES: Final = 32
# URL-safe base64 of 32 bytes without padding.
TOKEN_LENGTH: Final = 43
_TOKEN_PATTERN: Final = re.compile(r"^[A-Za-z0-9_-]{43}$")

EmailTokenPurpose = Literal["email_verification", "password_reset"]
EMAIL_TOKEN_PURPOSES: Final[frozenset[str]] = frozenset({"email_verification", "password_reset"})
SubjectKind = Literal["email", "ip", "email_ip", "account"]
SUBJECT_KINDS: Final[frozenset[str]] = frozenset({"email", "ip", "email_ip", "account"})

_EMAIL_TOKEN_LABEL: Final = b"pebble/email-token/v1"
_CSRF_LABEL: Final = b"pebble/csrf/v1"
_SUBJECT_LABEL: Final = b"pebble/rate-limit-subject/v1"
_EVENT_IP_LABEL: Final = b"pebble/event-ip/v1"


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _hmac(key: bytes, *parts: bytes) -> bytes:
    if len(key) < 32:
        raise ValueError("HMAC keys must be at least 32 bytes")
    # Length-prefixed parts: no two different part lists produce the same message.
    message = b"".join(len(part).to_bytes(4, "big") + part for part in parts)
    return hmac.new(key, message, hashlib.sha256).digest()


def new_session_token() -> str:
    """A fresh opaque session token (256 bits from the OS CSPRNG)."""
    return _encode(secrets.token_bytes(TOKEN_BYTES))


def new_seed() -> bytes:
    """A fresh random seed for an email token (stored; useless without the email token key)."""
    return secrets.token_bytes(TOKEN_BYTES)


def is_well_formed_token(token: str) -> bool:
    """True for a 43-character URL-safe base64 string (the shape of every Pebble token)."""
    return bool(_TOKEN_PATTERN.fullmatch(token))


def token_digest(token: str) -> bytes:
    """SHA-256 of a well-formed token: the only form in which tokens are stored or looked up."""
    if not is_well_formed_token(token):
        raise ValueError("malformed token")
    return hashlib.sha256(token.encode("ascii")).digest()


def derive_email_token(key: bytes, purpose: EmailTokenPurpose, seed: bytes) -> str:
    """The emailed token for ``seed``; purposes are separated, so tokens never cross over."""
    if purpose not in EMAIL_TOKEN_PURPOSES:
        raise ValueError("unknown email token purpose")
    if len(seed) != TOKEN_BYTES:
        raise ValueError("email token seeds are 32 bytes")
    return _encode(_hmac(key, _EMAIL_TOKEN_LABEL, purpose.encode("ascii"), seed))


def csrf_token(key: bytes, session_token_digest: bytes) -> str:
    """The CSRF token of the session whose token has this SHA-256 digest."""
    if len(session_token_digest) != DIGEST_BYTES:
        raise ValueError("session token digests are 32 bytes")
    return _encode(_hmac(key, _CSRF_LABEL, session_token_digest))


def csrf_token_matches(key: bytes, session_token_digest: bytes, presented: str | None) -> bool:
    """Constant-time comparison of a presented CSRF token with the session's token."""
    if presented is None or not is_well_formed_token(presented):
        return False
    expected = csrf_token(key, session_token_digest)
    return hmac.compare_digest(expected.encode("ascii"), presented.encode("ascii"))


def subject_digest(key: bytes, kind: SubjectKind, value: str) -> bytes:
    """Pseudonymous rate-limit subject: HMAC of the kind and its canonical value."""
    if kind not in SUBJECT_KINDS:
        raise ValueError("unknown rate-limit subject kind")
    return _hmac(key, _SUBJECT_LABEL, kind.encode("ascii"), value.encode("utf-8"))


def event_ip_identifier(key: bytes, ip: str) -> str:
    """Pseudonymous identifier of a client IP (or /64 subject) for security events."""
    return _hmac(key, _EVENT_IP_LABEL, ip.encode("utf-8"))[:8].hex()

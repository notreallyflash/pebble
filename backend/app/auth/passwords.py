"""Password policy (O2) and Argon2id hashing (O4).

Policy (approved 2026-12-09, NIST SP 800-63B-4 for password-only authentication):

* Passwords are normalised to Unicode NFC, identically when a password is set and when it
  is verified, so the same password typed on different keyboards or platforms matches.
  NFC is the only change: nothing is trimmed, case-folded or otherwise altered.
* Length is counted in Unicode code points of the NFC form: at least 15, at most 128.
* Any Unicode is allowed (spaces, emoji, any script). No composition rules. Pasting and
  password managers are expected. A string that cannot be encoded as UTF-8 (a lone
  surrogate) is refused, because it cannot be hashed reproducibly.
* A password equal to the account's email address is refused, compared case-insensitively
  (``casefold``) after NFC.
* Breached passwords are refused separately (``app.auth.breach``).

Hashing (O4):

* Argon2id, initially m = 19 MiB (19456 KiB), t = 2, p = 1, 16-byte salt, 32-byte output.
  The parameters are stored in the encoded hash. They are raised only after measuring on the
  deployment instance.
* At most ``max_concurrency`` (2) hashes or verifications run at once per process; a caller
  waits at most ``acquire_timeout`` seconds for a slot, then gets ``HashingCapacityError``.
  Deployment-wide capacity is processes x 2.
* ``needs_rehash`` is true only when a stored hash is weaker than the current parameters
  (or not Argon2id); a later decrease of the parameters never triggers a downgrade.
* ``verify_unknown_account`` runs a full verification against a dummy hash made with the
  current parameters, so an unknown email still costs one Argon2id verification.
* Callers never hold a database connection while calling ``hash`` or ``verify`` (N3); the
  authentication flows in B2 enforce and test this.
"""

from __future__ import annotations

import logging
import secrets
import threading
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final, Literal

from argon2 import PasswordHasher as _Argon2Hasher
from argon2 import Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

logger = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH: Final = 15
MAX_PASSWORD_LENGTH: Final = 128
DEFAULT_MAX_CONCURRENCY: Final = 2
DEFAULT_ACQUIRE_TIMEOUT_SECONDS: Final = 10.0

PolicyViolation = Literal["too_short", "too_long", "invalid_characters", "matches_email"]


class PasswordPolicyError(ValueError):
    """The password does not meet the policy. Carries a code, never the password."""

    def __init__(self, code: PolicyViolation) -> None:
        super().__init__(code)
        self.code: PolicyViolation = code


class HashingCapacityError(RuntimeError):
    """No hashing slot became free in time (the process is saturated)."""


def normalize_password(password: str) -> str:
    """NFC normalisation: the only transformation ever applied to a password."""
    return unicodedata.normalize("NFC", password)


def check_password_policy(password: str, email: str | None = None) -> str:
    """Return the NFC-normalised password, or raise ``PasswordPolicyError``."""
    normalized = normalize_password(password)
    try:
        normalized.encode("utf-8")
    except UnicodeEncodeError:
        raise PasswordPolicyError("invalid_characters") from None
    if len(normalized) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError("too_short")
    if len(normalized) > MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError("too_long")
    if email is not None and normalized.casefold() == normalize_password(email).casefold():
        raise PasswordPolicyError("matches_email")
    return normalized


@dataclass(frozen=True, slots=True)
class Argon2Parameters:
    time_cost: int = 2
    memory_cost_kib: int = 19456
    parallelism: int = 1
    hash_len: int = 32
    salt_len: int = 16


CURRENT_PARAMETERS: Final = Argon2Parameters()


class PasswordHasher:
    """Argon2id hashing with a per-process concurrency limit. Thread-safe."""

    def __init__(
        self,
        parameters: Argon2Parameters = CURRENT_PARAMETERS,
        *,
        max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
        acquire_timeout: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        self.parameters = parameters
        self.max_concurrency = max_concurrency
        self._acquire_timeout = acquire_timeout
        self._slots = threading.BoundedSemaphore(max_concurrency)
        self._argon2 = _Argon2Hasher(
            time_cost=parameters.time_cost,
            memory_cost=parameters.memory_cost_kib,
            parallelism=parameters.parallelism,
            hash_len=parameters.hash_len,
            salt_len=parameters.salt_len,
            type=Type.ID,
        )
        # A hash of a random, discarded password, with the current parameters.
        self._dummy_hash = self._argon2.hash(secrets.token_urlsafe(32))

    @contextmanager
    def _slot(self) -> Iterator[None]:
        if not self._slots.acquire(timeout=self._acquire_timeout):
            raise HashingCapacityError("no password hashing capacity available")
        try:
            yield
        finally:
            self._slots.release()

    def hash(self, password: str) -> str:
        """Hash a password that has passed ``check_password_policy``."""
        normalized = normalize_password(password)
        with self._slot():
            return self._argon2.hash(normalized)

    def verify(self, stored_hash: str, password: str) -> bool:
        normalized = normalize_password(password)
        try:
            candidate: str | bytes = normalized
            normalized.encode("utf-8")
        except UnicodeEncodeError:
            # A lone surrogate (valid JSON, never a valid password): it can match nothing,
            # but it still costs one full verification so that it is not a fast path.
            stored_hash = self._dummy_hash
            candidate = normalized.encode("utf-8", "surrogatepass")
        with self._slot():
            try:
                return self._argon2.verify(stored_hash, candidate) and candidate is normalized
            except VerifyMismatchError:
                return False
            except InvalidHashError:
                # The stored value is not a usable hash; never log it.
                logger.warning("stored password hash is not a valid Argon2 hash")
                return False
            except VerificationError:
                return False

    def verify_unknown_account(self, password: str) -> bool:
        """Spend one full verification on the dummy hash; always False."""
        self.verify(self._dummy_hash, password)
        return False

    def needs_rehash(self, stored_hash: str) -> bool:
        """True when ``stored_hash`` is weaker than the current parameters."""
        try:
            stored = extract_parameters(stored_hash)
        except InvalidHashError:
            return True
        current = self.parameters
        return (
            stored.type is not Type.ID
            or stored.version < 19
            or stored.time_cost < current.time_cost
            or stored.memory_cost < current.memory_cost_kib
            or stored.parallelism < current.parallelism
            or stored.hash_len < current.hash_len
            or stored.salt_len < current.salt_len
        )

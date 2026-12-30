"""Breached-password check against Have I Been Pwned's Pwned Passwords range API (O3).

k-anonymity: the password's SHA-1 is computed locally (from the NFC form the hash will be
made of), only its first five hexadecimal characters are sent, and the returned suffixes
are compared locally. The password and its full SHA-1 never leave the process and are never
logged. ``Add-Padding`` makes every response a similar size.

Outcomes:

* ``COMPROMISED`` - the service answered and listed the password: the caller refuses it;
* ``NOT_FOUND`` - the service answered and did not list it;
* ``UNAVAILABLE`` - disabled, timed out, unreachable or an unusable answer: the caller
  accepts the password (fail open, approved).

The whole check has a strict two-second wall-clock limit: it runs on a small worker pool
and the caller stops waiting at the deadline. The worker enforces the same total deadline
while reading, so a slowly dripping response cannot hold a worker beyond it (each network
wait is also bounded by two seconds); a late result is discarded. An empty answer is
treated as unusable: real answers are padded and never empty. Redirects, proxies from the
environment and ``.netrc`` are not used.
"""

from __future__ import annotations

import enum
import hashlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Final, Protocol

import httpx

from app.auth.passwords import normalize_password

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS: Final = 2.0
MAX_RESPONSE_BYTES: Final = 2 * 1024 * 1024
_PREFIX_LENGTH: Final = 5
_SUFFIX_LENGTH: Final = 35
_HEX: Final = frozenset("0123456789ABCDEF")


class BreachResult(enum.Enum):
    COMPROMISED = "compromised"
    NOT_FOUND = "not_found"
    UNAVAILABLE = "unavailable"


class BreachChecker(Protocol):
    def check(self, password: str) -> BreachResult: ...


class DisabledBreachChecker:
    """Used when ``PEBBLE_HIBP_ENABLED`` is false."""

    def check(self, password: str) -> BreachResult:
        return BreachResult.UNAVAILABLE


def sha1_prefix_and_suffix(password: str) -> tuple[str, str]:
    digest = hashlib.sha1(
        normalize_password(password).encode("utf-8"), usedforsecurity=False
    ).hexdigest()
    upper = digest.upper()
    return upper[:_PREFIX_LENGTH], upper[_PREFIX_LENGTH:]


def suffix_listed(body: str, suffix: str) -> bool | None:
    """True if ``suffix`` is listed with a positive count; None if the body is malformed.

    Padding entries have a count of 0 and are ignored.
    """
    if not body.strip():
        return None
    found = False
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        candidate, separator, count_text = line.partition(":")
        candidate = candidate.upper()
        if (
            not separator
            or len(candidate) != _SUFFIX_LENGTH
            or not set(candidate) <= _HEX
            or not count_text.isdigit()
        ):
            return None
        if candidate == suffix and int(count_text) > 0:
            found = True
    return found


class HibpRangeChecker:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
        workers: int = 4,
    ) -> None:
        self._timeout = timeout
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout),
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": "pebble-backend", "Add-Padding": "true"},
        )
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hibp")

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._client.close()

    def check(self, password: str) -> BreachResult:
        prefix, suffix = sha1_prefix_and_suffix(password)
        future = self._executor.submit(self._lookup, prefix, suffix)
        try:
            return future.result(timeout=self._timeout)
        except FutureTimeout:
            future.cancel()
            logger.warning("breached-password check unavailable: deadline exceeded")
            return BreachResult.UNAVAILABLE

    def _lookup(self, prefix: str, suffix: str) -> BreachResult:
        deadline = time.monotonic() + self._timeout
        try:
            with self._client.stream("GET", f"/range/{prefix}") as response:
                if response.status_code != httpx.codes.OK:
                    logger.warning(
                        "breached-password check unavailable: HTTP %d", response.status_code
                    )
                    return BreachResult.UNAVAILABLE
                received = bytearray()
                for chunk in response.iter_bytes():
                    if time.monotonic() > deadline:
                        logger.warning("breached-password check unavailable: deadline exceeded")
                        return BreachResult.UNAVAILABLE
                    received.extend(chunk)
                    if len(received) > MAX_RESPONSE_BYTES:
                        logger.warning("breached-password check unavailable: response too large")
                        return BreachResult.UNAVAILABLE
        except httpx.HTTPError as error:
            logger.warning("breached-password check unavailable: %s", type(error).__name__)
            return BreachResult.UNAVAILABLE
        listed = suffix_listed(received.decode("ascii", errors="replace"), suffix)
        if listed is None:
            logger.warning("breached-password check unavailable: malformed response")
            return BreachResult.UNAVAILABLE
        return BreachResult.COMPROMISED if listed else BreachResult.NOT_FOUND

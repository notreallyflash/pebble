"""O2 password policy, O4 Argon2id hashing and O3 breached-password range check."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import unicodedata
from collections.abc import Iterator

import httpx
import pytest
from argon2 import PasswordHasher as RawArgon2
from argon2 import Type, extract_parameters

from app.auth.breach import (
    BreachResult,
    DisabledBreachChecker,
    HibpRangeChecker,
    sha1_prefix_and_suffix,
    suffix_listed,
)
from app.auth.passwords import (
    CURRENT_PARAMETERS,
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    Argon2Parameters,
    HashingCapacityError,
    PasswordHasher,
    PasswordPolicyError,
    check_password_policy,
    normalize_password,
)

# Small parameters keep the suite fast; production parameters are asserted separately.
FAST = Argon2Parameters(time_cost=1, memory_cost_kib=1024, parallelism=1)
GOOD = "correct horse battery staple"


@pytest.fixture(scope="module")
def hasher() -> PasswordHasher:
    return PasswordHasher(FAST)


# -------------------------------------------------------------------- O2 policy


def test_length_boundaries_are_15_and_128_code_points() -> None:
    assert (MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH) == (15, 128)
    assert check_password_policy("a" * 15) == "a" * 15
    assert check_password_policy("a" * 128) == "a" * 128
    with pytest.raises(PasswordPolicyError) as short:
        check_password_policy("a" * 14)
    assert short.value.code == "too_short"
    with pytest.raises(PasswordPolicyError) as long:
        check_password_policy("a" * 129)
    assert long.value.code == "too_long"


def test_length_counts_code_points_not_bytes() -> None:
    assert check_password_policy("é" * 15) == "é" * 15  # 30 UTF-8 bytes
    assert check_password_policy("🔐" * 128) == "🔐" * 128  # 512 UTF-8 bytes
    with pytest.raises(PasswordPolicyError):
        check_password_policy("🔐" * 14)


def test_length_is_measured_after_nfc() -> None:
    decomposed = "é" * 15  # 30 code points, 15 after NFC
    assert check_password_policy(decomposed) == "é" * 15
    short_after_nfc = "é" * 14 + "x"  # 29 code points, 15 after NFC
    assert len(check_password_policy(short_after_nfc)) == 15
    with pytest.raises(PasswordPolicyError):
        check_password_policy("é" * 7)  # 14 code points, 7 after NFC


def test_nothing_but_nfc_is_changed() -> None:
    for password in (
        "  leading and trailing spaces  ",
        "\ttabs\tand\nnewlines\n inside",
        "MiXeD CaSe Is KePt AS iS",
        "ﬁligature-is-not-compatibility-folded",  # NFKC would change it; NFC does not
        "Ångström sign Å stays distinct from Å",
    ):
        assert check_password_policy(password) == unicodedata.normalize("NFC", password)
    assert check_password_policy(" " * 15) == " " * 15
    assert check_password_policy("  padded password  ") == "  padded password  "
    assert "ﬁ" in check_password_policy("ﬁligature-is-not-compatibility-folded")


def test_no_composition_rules() -> None:
    for password in (
        "aaaaaaaaaaaaaaa",
        "123456789012345",
        "               ",
        "パスワードは十五文字以上必要です",
    ):
        assert check_password_policy(password)


def test_lone_surrogates_are_refused() -> None:
    with pytest.raises(PasswordPolicyError) as excinfo:
        check_password_policy("valid-prefix-\ud800-and-more")
    assert excinfo.value.code == "invalid_characters"


@pytest.mark.parametrize(
    "password",
    ["someone.long@example.com", "SOMEONE.LONG@EXAMPLE.COM", "Someone.Long@Example.com"],
)
def test_password_equal_to_the_email_is_refused(password: str) -> None:
    with pytest.raises(PasswordPolicyError) as excinfo:
        check_password_policy(password, "someone.long@example.com")
    assert excinfo.value.code == "matches_email"


def test_password_containing_the_email_is_allowed() -> None:
    assert check_password_policy("someone.long@example.com!", "someone.long@example.com")


def test_policy_errors_never_contain_the_password() -> None:
    secret = "sekret-sekret-sekret-" * 10
    with pytest.raises(PasswordPolicyError) as excinfo:
        check_password_policy(secret)
    assert secret not in str(excinfo.value)
    assert secret not in repr(excinfo.value)


# ---------------------------------------------------------------- O4 Argon2id


def test_production_parameters_are_the_approved_values() -> None:
    assert (
        Argon2Parameters(
            time_cost=2, memory_cost_kib=19456, parallelism=1, hash_len=32, salt_len=16
        )
        == CURRENT_PARAMETERS
    )


def test_hash_is_argon2id_with_parameters_encoded() -> None:
    production = PasswordHasher()
    encoded = production.hash(GOOD)
    assert encoded.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    parameters = extract_parameters(encoded)
    assert (parameters.type, parameters.hash_len, parameters.salt_len) == (Type.ID, 32, 16)
    assert production.verify(encoded, GOOD)
    assert GOOD not in encoded


def test_hash_and_verify(hasher: PasswordHasher) -> None:
    encoded = hasher.hash(GOOD)
    assert hasher.verify(encoded, GOOD)
    assert not hasher.verify(encoded, GOOD + " ")
    assert not hasher.verify(encoded, GOOD.upper())
    assert hasher.hash(GOOD) != encoded  # random salt


def test_verification_uses_nfc_on_both_sides(hasher: PasswordHasher) -> None:
    composed = "café-au-lait-and-croissant"
    decomposed = "café-au-lait-and-croissant"
    assert composed != decomposed
    assert hasher.verify(hasher.hash(decomposed), composed)
    assert hasher.verify(hasher.hash(composed), decomposed)


@pytest.mark.parametrize("stored", ["", "not-a-hash", "$argon2id$v=19$garbage", "$2b$12$abc"])
def test_invalid_stored_hashes_fail_closed_without_logging_them(
    hasher: PasswordHasher, stored: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    assert not hasher.verify(stored, GOOD)
    if stored:
        assert stored not in caplog.text
    assert GOOD not in caplog.text


def test_unknown_account_still_performs_one_verification(
    hasher: PasswordHasher, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    real = hasher._argon2

    class Spy:
        def verify(self, stored: str, password: str | bytes) -> bool:
            calls.append(stored)
            return real.verify(stored, password)

    monkeypatch.setattr(hasher, "_argon2", Spy())
    assert hasher.verify_unknown_account(GOOD) is False
    assert len(calls) == 1
    assert calls[0].startswith("$argon2id$v=19$m=1024,t=1,p=1$")


def test_lone_surrogate_never_matches_but_costs_a_full_verification(
    hasher: PasswordHasher, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSON can carry a lone surrogate; sign-in must neither crash nor take a fast path."""
    calls: list[str] = []
    real = hasher._argon2

    class Spy:
        def verify(self, stored: str, password: str | bytes) -> bool:
            calls.append(stored)
            return real.verify(stored, password)

    encoded = hasher.hash(GOOD)
    monkeypatch.setattr(hasher, "_argon2", Spy())
    assert hasher.verify(encoded, "\ud800" * 20) is False
    assert hasher.verify_unknown_account("\ud800") is False
    assert calls == [hasher._dummy_hash, hasher._dummy_hash]


def test_dummy_hash_uses_the_current_parameters() -> None:
    production = PasswordHasher()
    parameters = extract_parameters(production._dummy_hash)
    assert (parameters.memory_cost, parameters.time_cost, parameters.parallelism) == (
        19456,
        2,
        1,
    )


def test_rehash_only_when_stored_parameters_are_weaker() -> None:
    production = PasswordHasher()
    current = production.hash(GOOD)
    assert not production.needs_rehash(current)
    weaker = [
        RawArgon2(time_cost=1, memory_cost=19456, parallelism=1).hash(GOOD),
        RawArgon2(time_cost=2, memory_cost=8192, parallelism=1).hash(GOOD),
        RawArgon2(time_cost=2, memory_cost=19456, parallelism=1, hash_len=16).hash(GOOD),
        RawArgon2(time_cost=2, memory_cost=19456, parallelism=1, salt_len=8).hash(GOOD),
        RawArgon2(time_cost=2, memory_cost=19456, parallelism=1, type=Type.I).hash(GOOD),
    ]
    for stored in weaker:
        assert production.needs_rehash(stored), stored[:40]
    stronger = RawArgon2(time_cost=3, memory_cost=65536, parallelism=2).hash(GOOD)
    assert not production.needs_rehash(stronger)  # never downgraded
    assert production.verify(stronger, GOOD)
    assert production.needs_rehash("garbage")
    assert production.needs_rehash(current.replace("$v=19$", "$v=16$"))


def test_at_most_two_hashes_run_at_once() -> None:
    limited = PasswordHasher(FAST, max_concurrency=2)
    active = 0
    peak = 0
    lock = threading.Lock()
    real = limited._argon2

    class Slow:
        def hash(self, password: str) -> str:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            return real.hash(password)

    limited._argon2 = Slow()  # type: ignore[assignment]
    threads = [threading.Thread(target=limited.hash, args=(GOOD,)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 2
    assert PasswordHasher(FAST).max_concurrency == 2


def test_saturated_hasher_refuses_after_the_acquire_timeout() -> None:
    limited = PasswordHasher(FAST, max_concurrency=1, acquire_timeout=0.05)
    assert limited._slots.acquire()  # occupy the only slot
    try:
        with pytest.raises(HashingCapacityError):
            limited.verify(limited._dummy_hash, GOOD)
    finally:
        limited._slots.release()
    assert not limited.verify(limited._dummy_hash, GOOD)  # works again


# ----------------------------------------------------------- O3 breached passwords

PREFIX, SUFFIX = sha1_prefix_and_suffix(GOOD)


def _body(*lines: str) -> str:
    return "\r\n".join(lines)


def _checker(handler: httpx.MockTransport, timeout: float = 2.0) -> HibpRangeChecker:
    return HibpRangeChecker("https://api.pwnedpasswords.com", transport=handler, timeout=timeout)


def test_prefix_and_suffix_come_from_the_nfc_sha1() -> None:
    digest = hashlib.sha1(GOOD.encode()).hexdigest().upper()  # noqa: S324
    assert (digest[:5], digest[5:]) == (PREFIX, SUFFIX)
    decomposed = sha1_prefix_and_suffix("café-au-lait-and-croissant")
    assert decomposed == sha1_prefix_and_suffix("café-au-lait-and-croissant")


def test_only_the_five_character_prefix_is_sent() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=_body("0" * 35 + ":3"))

    checker = _checker(httpx.MockTransport(handler))
    assert checker.check(GOOD) is BreachResult.NOT_FOUND
    checker.close()
    (request,) = seen
    assert str(request.url) == f"https://api.pwnedpasswords.com/range/{PREFIX}"
    assert request.method == "GET"
    assert request.content == b""
    assert request.headers["Add-Padding"] == "true"
    sent = str(request.url) + str(dict(request.headers))
    assert SUFFIX not in sent
    assert GOOD not in sent
    assert "authorization" not in {name.lower() for name in request.headers}


def test_listed_password_is_compromised() -> None:
    body = _body("0" * 35 + ":1", SUFFIX.lower() + ":42", "F" * 35 + ":0")
    checker = _checker(httpx.MockTransport(lambda _r: httpx.Response(200, text=body)))
    assert checker.check(GOOD) is BreachResult.COMPROMISED
    checker.close()


def test_padding_entries_with_count_zero_do_not_count() -> None:
    body = _body(SUFFIX + ":0", "0" * 35 + ":5")
    checker = _checker(httpx.MockTransport(lambda _r: httpx.Response(200, text=body)))
    assert checker.check(GOOD) is BreachResult.NOT_FOUND
    checker.close()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="unavailable"),
        httpx.Response(429, text="slow down"),
        httpx.Response(301, headers={"Location": "https://elsewhere.example/"}),
        httpx.Response(200, text="<html>not the range format</html>"),
        httpx.Response(200, text=_body("XYZ:1")),
        httpx.Response(200, text=""),  # real answers are padded, never empty
    ],
)
def test_unusable_answers_fail_open(response: httpx.Response) -> None:
    checker = _checker(httpx.MockTransport(lambda _r: response))
    assert checker.check(GOOD) is BreachResult.UNAVAILABLE
    checker.close()


def test_network_errors_fail_open_without_logging_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    caplog.set_level(logging.DEBUG)
    checker = _checker(httpx.MockTransport(handler))
    assert checker.check(GOOD) is BreachResult.UNAVAILABLE
    checker.close()
    assert "ConnectError" in caplog.text
    for secret in (GOOD, SUFFIX, PREFIX + SUFFIX):
        assert secret not in caplog.text


def test_the_two_second_deadline_is_strict() -> None:
    release = threading.Event()

    def handler(_request: httpx.Request) -> httpx.Response:
        release.wait(5)
        return httpx.Response(200, text=_body(SUFFIX + ":9"))

    checker = _checker(httpx.MockTransport(handler), timeout=0.2)
    started = time.monotonic()
    result = checker.check(GOOD)
    elapsed = time.monotonic() - started
    release.set()
    checker.close()
    assert result is BreachResult.UNAVAILABLE
    assert elapsed < 0.6


def test_a_slowly_dripping_answer_is_cut_off_inside_the_worker() -> None:
    class Drip(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            for _ in range(100):
                time.sleep(0.02)
                yield b"0" * 35 + b":1\r\n"

    checker = _checker(
        httpx.MockTransport(lambda _r: httpx.Response(200, stream=Drip())), timeout=0.2
    )
    started = time.monotonic()
    result = checker._lookup(PREFIX, SUFFIX)  # the worker itself, without the caller
    elapsed = time.monotonic() - started
    checker.close()
    assert result is BreachResult.UNAVAILABLE
    assert elapsed < 0.6


def test_oversized_responses_fail_open() -> None:
    body = _body(*(["0" * 35 + ":1"] * 60_000))
    checker = _checker(httpx.MockTransport(lambda _r: httpx.Response(200, text=body)))
    assert checker.check(GOOD) is BreachResult.UNAVAILABLE
    checker.close()


def test_disabled_checker_never_calls_out() -> None:
    assert DisabledBreachChecker().check(GOOD) is BreachResult.UNAVAILABLE


def test_suffix_parser() -> None:
    assert suffix_listed("", SUFFIX) is None
    assert suffix_listed("\r\n", SUFFIX) is None
    assert suffix_listed("0" * 35 + ":2", SUFFIX) is False
    assert suffix_listed(SUFFIX + ":1", SUFFIX) is True
    assert suffix_listed(SUFFIX + ":x", SUFFIX) is None
    assert suffix_listed(SUFFIX + "1", SUFFIX) is None


def test_normalize_password_is_nfc() -> None:
    assert normalize_password("é") == "é"

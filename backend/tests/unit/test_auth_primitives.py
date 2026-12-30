"""T3 B1 primitives: tokens and keyed derivations, email normalisation, rate-limit policy."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re

import pytest

from app.auth import crypto
from app.auth.emails import InvalidEmailError, canonical_email, rate_limit_email
from app.auth.rate_limit import ACTION_LIMITS, DAY, HOUR, MINUTE, Limit, subjects

KEY_A = bytes(range(32))
KEY_B = bytes(range(1, 33))
SEED = bytes(range(100, 132))
TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9_-]{43}$")


# ---------------------------------------------------------------------------- tokens


def test_session_tokens_are_256_bit_url_safe_and_unique() -> None:
    tokens = {crypto.new_session_token() for _ in range(2000)}
    assert len(tokens) == 2000
    for token in list(tokens)[:50]:
        assert TOKEN_SHAPE.match(token)
        raw = base64.urlsafe_b64decode(token + "=")
        assert len(raw) == 32


def test_session_tokens_have_no_visible_bias() -> None:
    # 64,000 random bytes: each byte value should appear about 250 times.
    raw = b"".join(base64.urlsafe_b64decode(crypto.new_session_token() + "=") for _ in range(2000))
    counts = [raw.count(bytes([value])) for value in range(256)]
    assert min(counts) > 150
    assert max(counts) < 360


def test_seeds_are_32_random_bytes() -> None:
    seeds = {crypto.new_seed() for _ in range(500)}
    assert len(seeds) == 500
    assert {len(seed) for seed in seeds} == {32}


def test_token_digest_is_sha256_of_the_token_text() -> None:
    token = crypto.new_session_token()
    assert crypto.token_digest(token) == hashlib.sha256(token.encode("ascii")).digest()
    assert len(crypto.token_digest(token)) == 32


@pytest.mark.parametrize(
    "token",
    [
        "",
        "short",
        "A" * 42,
        "A" * 44,
        "A" * 43 + "\n",
        "A" * 42 + "=",
        "A" * 42 + "+",
        "A" * 42 + "/",
        "é" * 43,
    ],
)
def test_malformed_tokens_are_refused_before_hashing(token: str) -> None:
    assert not crypto.is_well_formed_token(token)
    with pytest.raises(ValueError, match="malformed token"):
        crypto.token_digest(token)


# --------------------------------------------------------------- N2: email tokens


def test_email_token_is_an_hmac_of_purpose_and_seed_with_the_email_key() -> None:
    token = crypto.derive_email_token(KEY_A, "password_reset", SEED)
    assert TOKEN_SHAPE.match(token)
    parts = (b"pebble/email-token/v1", b"password_reset", SEED)
    message = b"".join(len(part).to_bytes(4, "big") + part for part in parts)
    expected = hmac.new(KEY_A, message, hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(token + "=") == expected


def test_email_token_derivation_is_deterministic_and_separated() -> None:
    reset = crypto.derive_email_token(KEY_A, "password_reset", SEED)
    assert reset == crypto.derive_email_token(KEY_A, "password_reset", SEED)
    assert reset != crypto.derive_email_token(KEY_A, "email_verification", SEED)
    assert reset != crypto.derive_email_token(KEY_B, "password_reset", SEED)
    assert reset != crypto.derive_email_token(KEY_A, "password_reset", bytes(32))
    # The seed alone is not the token, and neither is its digest.
    assert reset.encode() != base64.urlsafe_b64encode(SEED).rstrip(b"=")


def test_email_token_derivation_refuses_unknown_purposes_and_bad_inputs() -> None:
    with pytest.raises(ValueError, match="purpose"):
        crypto.derive_email_token(KEY_A, "invitation", SEED)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="32 bytes"):
        crypto.derive_email_token(KEY_A, "password_reset", SEED[:16])
    with pytest.raises(ValueError, match="at least 32 bytes"):
        crypto.derive_email_token(KEY_A[:16], "password_reset", SEED)


# ---------------------------------------------------------------------- O8: CSRF


def test_csrf_token_is_bound_to_the_session_and_key() -> None:
    first = crypto.token_digest(crypto.new_session_token())
    second = crypto.token_digest(crypto.new_session_token())
    token = crypto.csrf_token(KEY_A, first)
    assert TOKEN_SHAPE.match(token)
    assert token == crypto.csrf_token(KEY_A, first)
    assert token != crypto.csrf_token(KEY_A, second)  # rotates with the session
    assert token != crypto.csrf_token(KEY_B, first)
    assert crypto.csrf_token_matches(KEY_A, first, token)
    assert not crypto.csrf_token_matches(KEY_A, second, token)
    assert not crypto.csrf_token_matches(KEY_B, first, token)


@pytest.mark.parametrize("presented", [None, "", "x", "A" * 43, "A" * 44])
def test_missing_or_wrong_csrf_tokens_never_match(presented: str | None) -> None:
    digest = crypto.token_digest(crypto.new_session_token())
    assert not crypto.csrf_token_matches(KEY_A, digest, presented)


def test_derivations_are_domain_separated_even_with_one_key() -> None:
    digest = bytes(range(32))
    csrf = crypto.csrf_token(KEY_A, digest)
    subject = crypto.subject_digest(KEY_A, "account", digest.hex())
    email = crypto.derive_email_token(KEY_A, "email_verification", digest)
    assert len({csrf, email, base64.urlsafe_b64encode(subject).rstrip(b"=").decode()}) == 3


# ---------------------------------------------------------------- O7: subjects


def test_subject_digest_is_keyed_and_kind_separated() -> None:
    value = "user@example.com"
    digest = crypto.subject_digest(KEY_A, "email", value)
    assert len(digest) == 32
    assert digest == crypto.subject_digest(KEY_A, "email", value)
    assert digest != crypto.subject_digest(KEY_B, "email", value)
    assert digest != crypto.subject_digest(KEY_A, "account", value)
    assert value.encode() not in digest
    with pytest.raises(ValueError, match="kind"):
        crypto.subject_digest(KEY_A, "cookie", value)  # type: ignore[arg-type]


def test_subjects_build_the_email_and_ip_pair() -> None:
    assert subjects(email="a@example.com", ip="192.0.2.1") == {
        "email": "a@example.com",
        "ip": "192.0.2.1",
        "email_ip": "a@example.com\n192.0.2.1",
    }
    assert subjects(account_id="0b6c...") == {"account": "0b6c..."}


def test_rate_limit_thresholds_are_exactly_the_approved_values() -> None:
    assert {
        "sign_in": (
            Limit("email_ip", 5, 15 * MINUTE),
            Limit("email_ip", 20, DAY),
            Limit("email", 50, DAY),
            Limit("ip", 100, HOUR),
        ),
        "registration": (Limit("ip", 10, HOUR), Limit("email", 3, HOUR)),
        "verification_resend": (Limit("email", 3, HOUR), Limit("ip", 20, HOUR)),
        "password_reset_request": (Limit("email", 3, HOUR), Limit("ip", 20, HOUR)),
        "password_reset_completion": (Limit("ip", 30, HOUR),),
        "email_verification": (Limit("ip", 30, HOUR),),
        "password_change": (Limit("account", 5, 15 * MINUTE), Limit("account", 20, DAY)),
    } == ACTION_LIMITS


# ---------------------------------------------------------------- emails (N4)


@pytest.mark.parametrize(
    "raw",
    [
        "User@Example.COM",  # mixed case is kept exactly
        "first.last+tag@example.com",  # dots and plus-tags are not rewritten
        "first.last@example.com",
        "user@münchen.de",  # an internationalised domain is kept as written
        "user@xn--mnchen-3ya.de",
        "o'neil_x-y@sub.example.co.uk",
    ],
)
def test_valid_addresses_are_returned_unchanged(raw: str) -> None:
    assert canonical_email(raw) == raw


def test_nfc_is_the_only_transformation() -> None:
    decomposed = "user@mu\u0308nchen.de"  # u + COMBINING DIAERESIS
    composed = "user@münchen.de"
    assert decomposed != composed
    assert canonical_email(decomposed) == composed
    assert canonical_email(composed) == composed


@pytest.mark.parametrize(
    "raw",
    [
        " user@example.com",
        "user@example.com ",
        "\tuser@example.com",
        "user@example.com\n",
        "user@example.com\r\n",
        "\u00a0user@example.com",  # NO-BREAK SPACE
        "user@example.com\u3000",  # IDEOGRAPHIC SPACE
    ],
)
def test_leading_or_trailing_whitespace_is_refused_not_trimmed(raw: str) -> None:
    with pytest.raises(InvalidEmailError):
        canonical_email(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "user\x00@example.com",
        "us\x07er@example.com",
        "user@exam\x7fple.com",
        "user\u200b@example.com",  # ZERO WIDTH SPACE (format character)
        "user@exa\u200dmple.com",  # ZERO WIDTH JOINER
        "\ufeffuser@example.com",  # BYTE ORDER MARK
        "user\u202e@example.com",  # RIGHT-TO-LEFT OVERRIDE
    ],
)
def test_control_and_format_characters_are_refused(raw: str) -> None:
    with pytest.raises(InvalidEmailError):
        canonical_email(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "no-at-sign",
        "a@b",
        "a..b@example.com",
        "ü@example.com",  # SMTPUTF8 local part
        "Name <user@example.com>",
        '"quoted"@example.com',
        "user@[192.0.2.1]",
        "user@localhost",
        "user@example.test",  # special-use domain
        "user@exa mple.com",
        "a" * 250 + "@example.com",
    ],
)
def test_invalid_emails_are_refused_without_echoing(raw: str) -> None:
    with pytest.raises(InvalidEmailError) as excinfo:
        canonical_email(raw)
    assert str(excinfo.value) == "the email address is not valid"
    if raw.strip():
        assert raw not in repr(excinfo.value)


def test_mixed_case_addresses_share_one_rate_limit_subject() -> None:
    first = canonical_email("User@Example.com")
    second = canonical_email("user@EXAMPLE.com")
    assert first != second  # stored as submitted; citext makes them one account
    assert rate_limit_email(first) == rate_limit_email(second) == "user@example.com"

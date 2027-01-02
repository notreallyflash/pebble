"""Supported currencies and their decimal places (``app.currencies``, ``app.money``)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app import currencies
from app.money import MoneyError, require_currency_precision
from app.spaces.fields import _known_currency


def test_every_supported_currency_has_an_explicit_number_of_decimal_places() -> None:
    assert set(currencies.DECIMAL_PLACES) == currencies.CURRENCIES
    assert len(currencies.CURRENCIES) == 155
    assert set(currencies.DECIMAL_PLACES.values()) == {0, 2, 3}
    for code in currencies.CURRENCIES:
        assert len(code) == 3 and code.isascii() and code.isupper(), code
        assert _known_currency(code) == code  # the API accepts exactly this list
    with pytest.raises(ValueError, match="ISO 4217"):
        _known_currency("XXX")


@pytest.mark.parametrize(
    ("code", "places"),
    [("JPY", 0), ("KRW", 0), ("ISK", 0), ("EUR", 2), ("USD", 2), ("GBP", 2), ("SEK", 2)]
    + [(code, 3) for code in ("BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND")],
)
def test_known_decimal_places(code: str, places: int) -> None:
    assert currencies.decimal_places(code) == places


def test_the_three_decimal_and_no_decimal_currencies_are_exactly_these() -> None:
    by_places = {
        places: {code for code, value in currencies.DECIMAL_PLACES.items() if value == places}
        for places in (0, 3)
    }
    assert by_places[3] == {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}
    assert by_places[0] == {
        "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "VND",
        "VUV", "XAF", "XOF", "XPF",
    }  # fmt: skip


@pytest.mark.parametrize("code", ["XXX", "eur", "", "EURO", "XAU", "BTC"])
def test_an_unknown_currency_has_no_default_precision(code: str) -> None:
    with pytest.raises(ValueError, match="unsupported currency"):
        currencies.decimal_places(code)
    with pytest.raises(ValueError, match="unsupported currency"):
        require_currency_precision(Decimal("1"), code)


@pytest.mark.parametrize(
    ("code", "amount"),
    [
        ("JPY", "0"), ("JPY", "-1500"), ("JPY", "100.00"), ("JPY", "1E+3"),
        ("EUR", "0.01"), ("EUR", "-0.10"), ("EUR", "5"), ("EUR", "5.5000"),
        ("KWD", "0.001"), ("KWD", "-12.345"), ("KWD", "1.5"),
    ],
)  # fmt: skip
def test_amounts_within_the_precision_pass_unchanged(code: str, amount: str) -> None:
    require_currency_precision(Decimal(amount), code)


@pytest.mark.parametrize(
    ("code", "amount"),
    [
        ("JPY", "0.1"), ("JPY", "-1500.5"), ("EUR", "0.001"), ("EUR", "-0.005"),
        ("USD", "19.999"), ("KWD", "0.0001"), ("KWD", "-1.2345"),
    ],
)  # fmt: skip
def test_amounts_with_more_places_are_refused_not_rounded(code: str, amount: str) -> None:
    with pytest.raises(MoneyError) as caught:
        require_currency_precision(Decimal(amount), code)
    assert code in str(caught.value)
    assert amount not in str(caught.value)


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-Infinity"])
def test_only_finite_amounts_have_a_precision(amount: str) -> None:
    with pytest.raises(MoneyError):
        require_currency_precision(Decimal(amount), "EUR")

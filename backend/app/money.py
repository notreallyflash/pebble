"""Money handling conventions (docs/architecture/system-architecture.md#financial-consistency).

Re-applied from the reviewed A3 archive in T2 (unchanged apart from this docstring). There is
no monetary data before M5; these helpers fix the representation in advance:
PostgreSQL ``NUMERIC(19,4)``, Python ``Decimal``, decimal strings in the API, never floats.

* ``parse_amount`` accepts only strings (rejecting floats, ints and bools), requires a finite
  value with at most 4 decimal places and at most 15 integer digits (``NUMERIC(19,4)``).
* ``format_decimal`` renders without exponent or trailing zeros, for hashing and responses.
* ``Amount`` is a Pydantic type that parses and serialises with these rules.
* ``require_currency_precision`` refuses an amount with more decimal places than its currency
  has (``app.currencies``): JPY none, EUR two, KWD three. Nothing is ever rounded. Places are
  counted by value, so ``10.50`` and ``10.5`` are the same EUR amount.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

from app.currencies import decimal_places

MAX_SCALE = 4
MAX_INTEGER_DIGITS = 15  # NUMERIC(19,4): 19 digits, 4 after the point
_AMOUNT_PATTERN = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")


class MoneyError(ValueError):
    pass


def parse_amount(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        text = format_decimal(value) if value.is_finite() else str(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise MoneyError("amounts must be decimal strings, not numbers")
    if not _AMOUNT_PATTERN.fullmatch(text):
        raise MoneyError("amount is not a plain decimal string")
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise MoneyError("amount is not a decimal") from exc
    if not amount.is_finite():
        raise MoneyError("amount must be finite")
    _sign, digits, exponent = amount.as_tuple()
    if not isinstance(exponent, int):
        raise MoneyError("amount must be finite")
    scale = max(0, -exponent)
    integer_digits = max(0, len(digits) + exponent)
    if scale > MAX_SCALE:
        raise MoneyError(f"at most {MAX_SCALE} decimal places")
    if integer_digits > MAX_INTEGER_DIGITS:
        raise MoneyError(f"at most {MAX_INTEGER_DIGITS} integer digits")
    return amount


def format_decimal(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise MoneyError("only finite Decimal values can be formatted")
    text = format(value.normalize(), "f")
    return "0" if text in ("-0", "0") else text


def require_currency_precision(amount: Decimal, currency: str) -> None:
    """Raise ``MoneyError`` if ``amount`` cannot be written exactly in ``currency``."""
    places = decimal_places(currency)
    if not isinstance(amount, Decimal) or not amount.is_finite():
        raise MoneyError("only finite Decimal values are amounts")
    exponent = amount.normalize().as_tuple().exponent
    if not isinstance(exponent, int) or -exponent > places:
        raise MoneyError(
            f"{currency} amounts have no decimal places"
            if places == 0
            else f"{currency} amounts have at most {places} decimal places"
        )


Amount = Annotated[
    Decimal,
    BeforeValidator(parse_amount),
    PlainSerializer(format_decimal, return_type=str, when_used="always"),
    WithJsonSchema({"type": "string", "pattern": _AMOUNT_PATTERN.pattern, "format": "decimal"}),
]

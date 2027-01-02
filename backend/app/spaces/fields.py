"""Input types shared by the M4 routes: names and currency codes."""

from __future__ import annotations

import unicodedata
from typing import Annotated, Final

from pydantic import AfterValidator, Field

from app.currencies import CURRENCIES

MAX_NAME_LENGTH: Final = 100
_REFUSED_CATEGORIES: Final = frozenset({"Cc", "Cs", "Zl", "Zp"})
# Bidirectional overrides and isolates can make one name look like another.
_BIDI_CONTROLS: Final = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def _clean_name(value: str) -> str:
    name = unicodedata.normalize("NFC", value).strip()
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise ValueError(f"must be 1 to {MAX_NAME_LENGTH} characters")
    if any(unicodedata.category(c) in _REFUSED_CATEGORIES or c in _BIDI_CONTROLS for c in name):
        raise ValueError("contains characters that are not allowed")
    return name


def _known_currency(value: str) -> str:
    if value not in CURRENCIES:
        raise ValueError("must be an ISO 4217 currency code such as EUR")
    return value


# The raw bound is generous; the exact limit applies after trimming and NFC.
Name = Annotated[str, Field(min_length=1, max_length=400), AfterValidator(_clean_name)]
Currency = Annotated[str, Field(min_length=3, max_length=3), AfterValidator(_known_currency)]

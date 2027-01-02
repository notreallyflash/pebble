"""Supported currencies and how many decimal places each one has (ISO 4217 minor units).

The one place that knows either. A currency is supported only if it is listed here with an
explicit number of decimal places: there is no default for an unknown code. The list is the
active ISO 4217 national and regional tender (no fund codes, precious metals or test codes).

Amounts are stored as ``NUMERIC(19,4)`` whatever the currency; this table decides how many of
those places a user may actually enter (``app.money.require_currency_precision``).
"""

from __future__ import annotations

from typing import Final

_NO_DECIMALS: Final = """
    BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX VND VUV XAF XOF XPF
"""
_TWO_DECIMALS: Final = """
    AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BMD BND BOB BRL BSD BTN BWP BYN BZD CAD
    CDF CHF CNY COP CRC CUP CVE CZK DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD
    GTQ GYD HKD HNL HTG HUF IDR ILS INR IRR JMD KES KGS KHR KPW KYD KZT LAK LBP LKR LRD LSL
    MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD PAB PEN
    PGK PHP PKR PLN QAR RON RSD RUB SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP
    SZL THB TJS TMT TOP TRY TTD TWD TZS UAH USD UYU UZS VED VES WST XCD XCG YER ZAR ZMW ZWG
"""
_THREE_DECIMALS: Final = """
    BHD IQD JOD KWD LYD OMR TND
"""


def _table() -> dict[str, int]:
    table: dict[str, int] = {}
    for places, codes in ((0, _NO_DECIMALS), (2, _TWO_DECIMALS), (3, _THREE_DECIMALS)):
        for code in codes.split():
            if code in table:
                raise ValueError(f"{code} is listed twice")
            table[code] = places
    return table


DECIMAL_PLACES: Final[dict[str, int]] = _table()
CURRENCIES: Final = frozenset(DECIMAL_PLACES)


def decimal_places(currency: str) -> int:
    """The decimal places of a supported currency. An unknown code is an error, never a guess."""
    try:
        return DECIMAL_PLACES[currency]
    except KeyError:
        raise ValueError(f"unsupported currency: {currency!r}") from None

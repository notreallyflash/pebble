"""Money helpers (reviewed A3 cases) and money in API responses: decimal strings only."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from app.main import create_app
from app.money import Amount, MoneyError, format_decimal, parse_amount


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12.34", "12.34"),
        ("0", "0"),
        ("-250.5", "-250.5"),
        ("100.0000", "100"),
        ("999999999999999.9999", "999999999999999.9999"),
    ],
)
def test_parse_and_format(text: str, expected: str) -> None:
    assert format_decimal(parse_amount(text)) == expected


@pytest.mark.parametrize(
    "bad",
    [
        10.5,
        10,
        True,
        False,
        None,
        "1e3",
        "NaN",
        "Infinity",
        "12.34567",
        "1234567890123456",
        "01.5",
        "+5",
        " ",
        "1,000.00",
        "0x10",
    ],
)
def test_parse_rejects(bad: Any) -> None:
    with pytest.raises(MoneyError):
        parse_amount(bad)


def test_format_rejects_non_decimal() -> None:
    with pytest.raises(MoneyError):
        format_decimal(1.5)  # type: ignore[arg-type]
    with pytest.raises(MoneyError):
        format_decimal(Decimal("NaN"))


def test_format_never_uses_exponent() -> None:
    assert format_decimal(Decimal("1E+5")) == "100000"
    assert format_decimal(Decimal("0.0001")) == "0.0001"
    assert format_decimal(Decimal("-0.00")) == "0"


class Payment(BaseModel):
    amount: Amount


def test_amount_type_accepts_strings_and_serialises_as_string() -> None:
    model = Payment.model_validate({"amount": "42.50"})
    assert model.amount == Decimal("42.5")
    assert model.model_dump_json() == '{"amount":"42.5"}'
    assert model.model_dump()["amount"] == "42.5"


@pytest.mark.parametrize("bad", [42.5, 42, True, "4.20001", None])
def test_amount_type_rejects_numbers_booleans_and_excess_scale(bad: Any) -> None:
    with pytest.raises(ValidationError):
        Payment.model_validate({"amount": bad})


def test_amount_json_schema_is_string() -> None:
    schema = Payment.model_json_schema()
    assert schema["properties"]["amount"]["type"] == "string"
    assert schema["properties"]["amount"]["format"] == "decimal"


# ----------------------------------------------------------------- through the API


class Wallet(BaseModel):
    balance: Amount
    history: list[Amount]


def _client() -> TestClient:
    app = create_app()

    @app.post("/echo", response_model=Wallet)
    def echo(wallet: Wallet) -> Wallet:
        return wallet

    return TestClient(app, raise_server_exceptions=False)


def _numbers(value: Any) -> list[Any]:
    """Every JSON number (int or float, not bool) anywhere in a decoded document."""
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [value]
    if isinstance(value, dict):
        return [n for item in value.values() for n in _numbers(item)]
    if isinstance(value, list):
        return [n for item in value for n in _numbers(item)]
    return []


def test_money_responses_carry_decimal_strings_never_json_numbers() -> None:
    response = _client().post("/echo", json={"balance": "10.50", "history": ["1", "-2.25"]})
    assert response.status_code == 200
    body = json.loads(response.text, parse_float=Decimal)
    assert body == {"balance": "10.5", "history": ["1", "-2.25"]}
    assert _numbers(body) == []


def test_money_requests_refuse_json_numbers() -> None:
    response = _client().post("/echo", json={"balance": 10.5, "history": []})
    assert response.status_code == 422
    assert response.json()["type"] == "urn:pebble:problem:validation-error"

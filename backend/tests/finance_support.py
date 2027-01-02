"""Test support for the M5 finance routes: the server's date limit, stored counts, and the
steps of a transaction creation run by hand in an open database transaction.

The two-connection tests hold one request half done (its locks taken, its rows not yet
committed) on a direct owner connection acting as the member, send the other request through
the API, and wait until PostgreSQL reports that it is waiting for the first.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text

from app.finance import dates
from app.idempotency import request_hash
from tests.spaces_support import People, Person

SetToday = Callable[[date], None]


@pytest.fixture
def server_today(people: People) -> Iterator[SetToday]:
    """Set the latest date the server accepts, for this test's app only."""
    overrides = people.stack.app.dependency_overrides

    def set_today(day: date) -> None:
        overrides[dates._latest_accepted_date] = lambda: day

    try:
        yield set_today
    finally:
        overrides.pop(dates._latest_accepted_date, None)


def join(owner: Person, member: Person, space_id: str) -> None:
    accepted = member.post(f"/invitations/{owner.invite(space_id, member.email)[1]}/accept")
    assert accepted.status_code == 200, accepted.text


def archive_space(people: People, space_id: str, by: Person) -> None:
    with people.owner.begin() as connection:
        connection.execute(
            text("UPDATE app.spaces SET archived_at = now(), archived_by = :by WHERE id = :id"),
            {"by": by.id, "id": space_id},
        )


def space_state(people: People, space_id: str) -> tuple[Any, ...]:
    """(currency, locked, version) as stored."""
    ((currency, locked, version),) = people.rows(
        "SELECT primary_currency::text, currency_locked_at IS NOT NULL, version"
        " FROM app.spaces WHERE id = :id",
        id=space_id,
    )
    return currency, locked, version


def written(people: People, space_id: str) -> tuple[int, int, int]:
    """(transactions, receipts, transaction audit entries) stored for the space."""
    ((transactions, receipts, entries),) = people.rows(
        "SELECT (SELECT count(*) FROM app.transactions WHERE space_id = :id),"
        " (SELECT count(*) FROM app.transaction_receipts WHERE space_id = :id),"
        " (SELECT count(*) FROM app.audit_log WHERE space_id = :id"
        "   AND entity_type = 'transaction')",
        id=space_id,
    )
    return int(transactions), int(receipts), int(entries)


def balance(person: Person, space_id: str, wallet_id: str) -> str:
    response = person.get(f"/spaces/{space_id}/wallets/{wallet_id}")
    assert response.status_code == 200, response.text
    return str(response.json()["balance"])


def as_member(connection: Connection, person: Person) -> None:
    connection.execute(
        text("SELECT set_config('pebble.user_id', :id, true)"), {"id": str(person.id)}
    )


def stored_hash(body: dict[str, Any], space_id: str) -> bytes:
    """The fingerprint ``create_transaction`` stores for ``body`` sent to ``space_id``."""
    return request_hash(
        {
            "type": body["type"],
            "amount": Decimal(body["amount"]),
            "category_id": uuid.UUID(body["category_id"]),
            "wallet_id": uuid.UUID(body["wallet_id"]),
            "occurred_on": date.fromisoformat(body["occurred_on"]),
            "note": body.get("note"),
            "expected_primary_currency": body["expected_primary_currency"],
        },
        path_params={"space_id": uuid.UUID(space_id)},
    )


def lock_request_key(connection: Connection, person: Person, key: str) -> None:
    """The first lock of a creation: the creator's request key, whatever the space."""
    connection.execute(
        text("SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(:name, 0))"),
        {"name": f"pebble:transaction-key:{person.id}:{uuid.UUID(key)}"},
    )


def wait_until_blocked_by(
    owner: Engine, holder: Connection, pending: Future[Any], timeout: float = 10.0
) -> None:
    """Until some backend waits for a lock ``holder`` has, of any kind (a row, a
    transaction, an advisory lock). ``pending`` is the request expected to wait: if it
    answers instead, it did not wait, and the test fails with what it answered."""
    pid = holder.execute(text("SELECT pg_catalog.pg_backend_pid()")).scalar_one()
    deadline = time.monotonic() + timeout
    with owner.connect() as connection:
        while time.monotonic() < deadline:
            if pending.done():
                response = pending.result()
                raise AssertionError(
                    f"the request answered without waiting: {response.status_code} {response.text}"
                )
            waiting = connection.execute(
                text(
                    "SELECT count(*) FROM pg_catalog.pg_stat_activity AS a"
                    " WHERE :pid = ANY (pg_catalog.pg_blocking_pids(a.pid))"
                ),
                {"pid": pid},
            ).scalar_one()
            if waiting:
                return
            connection.rollback()
            time.sleep(0.01)
    raise AssertionError(f"nothing started waiting for backend {pid}")


def take_creation_locks(
    connection: Connection, person: Person, space_id: str, body: dict[str, Any]
) -> date:
    """The locks of a creation, in their order: the space (C51), then the wallet (C54)."""
    as_member(connection, person)
    held = connection.execute(
        text("SELECT app.lock_space_currency(:id, :expected)"),
        {"id": space_id, "expected": body["expected_primary_currency"]},
    ).scalar_one()
    assert held == body["expected_primary_currency"]
    opening_date: date | None = connection.execute(
        text("SELECT app.lock_wallet_for_record(:space_id, :wallet_id)"),
        {"space_id": space_id, "wallet_id": body["wallet_id"]},
    ).scalar_one()
    assert opening_date is not None
    return opening_date


def insert_transaction_as(
    connection: Connection, person: Person, space_id: str, body: dict[str, Any]
) -> str:
    """What a creation request does, in an open transaction: both locks, the transaction with
    its key and fingerprint, and its receipt with the balance the database computes."""
    take_creation_locks(connection, person, space_id, body)
    transaction_id = str(uuid.uuid4())
    connection.execute(
        text(
            "INSERT INTO app.transactions (id, space_id, type, amount, occurred_on, wallet_id,"
            " category_id, note, created_by, client_request_id, client_request_hash)"
            " VALUES (:id, :space_id, :type, :amount, :occurred_on, :wallet_id, :category_id,"
            " :note, :by, :key, :hash)"
        ),
        {
            "id": transaction_id,
            "space_id": space_id,
            "type": body["type"],
            "amount": Decimal(body["amount"]),
            "occurred_on": date.fromisoformat(body["occurred_on"]),
            "wallet_id": body["wallet_id"],
            "category_id": body["category_id"],
            "note": body.get("note"),
            "by": person.id,
            "key": body["client_request_id"],
            "hash": stored_hash(body, space_id),
        },
    )
    connection.execute(
        text(
            "INSERT INTO app.transaction_receipts"
            " (transaction_id, space_id, wallet_balance, warnings)"
            " SELECT :id, :space_id, b.balance,"
            " CASE WHEN b.balance < 0 THEN ARRAY['negative_balance'] ELSE '{}'::text[] END"
            " FROM app.wallet_balances(:space_id) AS b WHERE b.wallet_id = :wallet_id"
        ),
        {"id": transaction_id, "space_id": space_id, "wallet_id": body["wallet_id"]},
    )
    return transaction_id

"""Test support for the M4 routes: people with a session, and cleanup of everything they own.

``Person`` calls the API as one signed-in user (an Android bearer session, so several people
share one client without sharing cookies). The runtime role cannot delete spaces, members,
invitations, wallets, audit rows or used profiles, so the cleanup runs as ``pebble_owner`` and
removes only what belongs to this test's accounts.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

from tests.auth_support import insert_account, issue_session
from tests.b3_support import B3Stack


def delete_spaces_of(owner: Engine, profile_ids: list[uuid.UUID]) -> None:
    """Delete these profiles and every space one of them created, as the owner."""
    spaces = "SELECT id FROM app.spaces WHERE created_by = ANY(:ids)"
    with owner.begin() as connection:
        for statement in (
            f"DELETE FROM app.audit_log WHERE space_id IN ({spaces})",  # noqa: S608
            f"DELETE FROM app.wallets WHERE space_id IN ({spaces})",  # noqa: S608
            f"DELETE FROM app.invitations WHERE space_id IN ({spaces})",  # noqa: S608
            f"DELETE FROM app.space_members WHERE space_id IN ({spaces})",  # noqa: S608
            "DELETE FROM app.spaces WHERE created_by = ANY(:ids)",
            "DELETE FROM app.profiles WHERE id = ANY(:ids)",
        ):
            connection.execute(text(statement), {"ids": profile_ids})


@dataclass
class Person:
    stack: B3Stack
    id: uuid.UUID
    email: str
    token: str = field(repr=False)

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        response: httpx.Response = self.stack.client.request(
            method, f"/v1{path}", json=body, headers={"Authorization": f"Bearer {self.token}"}
        )
        return response

    def get(self, path: str) -> httpx.Response:
        return self.call("GET", path)

    def post(self, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        return self.call("POST", path, body)

    def family(self, name: str = "Home", currency: str = "EUR") -> str:
        response = self.post(
            "/spaces",
            {"client_request_id": str(uuid.uuid4()), "name": name, "primary_currency": currency},
        )
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    def wallet_body(
        self, name: str = "Everyday", amount: str = "0", currency: str = "EUR"
    ) -> dict[str, Any]:
        return {
            "client_request_id": str(uuid.uuid4()),
            "name": name,
            "opening_balance": amount,
            "opening_date": "2026-12-01",
            "expected_primary_currency": currency,
        }

    def wallet(self, space_id: str, name: str = "Everyday", amount: str = "0") -> dict[str, Any]:
        """A new wallet in an EUR space, as the API returns it."""
        response = self.post(f"/spaces/{space_id}/wallets", self.wallet_body(name, amount))
        assert response.status_code == 201, response.text
        created: dict[str, Any] = response.json()
        return created

    def invite(self, space_id: str, email: str) -> tuple[str, str]:
        """The invitation's ID and its link token."""
        response = self.post(
            f"/spaces/{space_id}/invitations",
            {"client_request_id": str(uuid.uuid4()), "email": email},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        return body["invitation"]["id"], body["token"]


@dataclass
class People:
    stack: B3Stack
    owner: Engine
    ids: list[uuid.UUID] = field(default_factory=list)

    def add(self, name: str, *, verified: bool = True) -> Person:
        """A signed-in user, as registration leaves one (account and profile)."""
        email = self.stack.email(name)
        with self.stack.db.begin() as connection:
            account_id = insert_account(connection, email=email, verified=verified)
            connection.execute(text("SELECT app.register_profile(:id)"), {"id": account_id})
            token = issue_session(connection, account_id, "android")
        self.ids.append(account_id)
        return Person(self.stack, account_id, email, token)

    def rows(self, sql: str, **values: Any) -> list[Any]:
        """Observe the stored state as the owner (not subject to RLS)."""
        with self.owner.begin() as connection:
            return list(connection.execute(text(sql), values))

    def end_membership(self, space_id: str, person: Person, status: str = "removed") -> None:
        """What removal (M8) will do: the membership ends, the row stays."""
        with self.owner.begin() as connection:
            connection.execute(
                text(
                    "UPDATE app.space_members SET status = :status, ended_at = now()"
                    " WHERE space_id = :space_id AND profile_id = :id"
                ),
                {"status": status, "space_id": space_id, "id": person.id},
            )

    def expire(self, invitation_id: str) -> None:
        with self.owner.begin() as connection:
            connection.execute(
                text(
                    "UPDATE app.invitations SET created_at = now() - interval '8 days',"
                    " expires_at = now() - interval '1 day' WHERE id = :id"
                ),
                {"id": invitation_id},
            )

    def actions(self, space_id: str) -> list[tuple[str, str, str]]:
        return [
            (row.entity_type, row.action, row.actor_type)
            for row in self.rows(
                "SELECT entity_type, action, actor_type FROM app.audit_log"
                " WHERE space_id = :id ORDER BY occurred_at, id",
                id=space_id,
            )
        ]


@pytest.fixture
def people(b3: B3Stack, owner_engine: Engine) -> Iterator[People]:
    created = People(b3, owner_engine)
    try:
        yield created
    finally:
        delete_spaces_of(owner_engine, created.ids)


def assert_problem(response: httpx.Response, status: int, slug: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["type"] == f"urn:pebble:problem:{slug}"

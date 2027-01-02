"""Committed OpenAPI document: generated without secrets or a database, deterministic, current."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app import openapi_export
from app.main import create_app

BACKEND = Path(__file__).resolve().parents[2]
COMMITTED = BACKEND / "openapi.json"


def test_committed_document_matches_the_generated_bytes() -> None:
    assert COMMITTED.read_bytes() == openapi_export.render_openapi()
    assert openapi_export.check() is True


def test_document_format_is_sorted_lf_and_newline_terminated() -> None:
    data = COMMITTED.read_bytes()
    assert b"\r" not in data
    assert data.endswith(b"}\n") and not data.endswith(b"\n\n")
    assert data == (json.dumps(json.loads(data), indent=2, sort_keys=True) + "\n").encode()


def test_generation_is_identical_across_processes_and_hash_seeds() -> None:
    outputs = set()
    for seed in ("0", "1", "4242"):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PEBBLE_")}
        env["PYTHONHASHSEED"] = seed
        result = subprocess.run(  # fixed argument list, no shell
            [
                sys.executable,
                "-c",
                "import sys, app.openapi_export as o; sys.stdout.buffer.write(o.render_openapi())",
            ],
            cwd=BACKEND,
            env=env,
            capture_output=True,
            check=True,
        )
        outputs.add(result.stdout)
    assert outputs == {COMMITTED.read_bytes()}


def test_generation_needs_no_settings_or_database() -> None:
    assert not any(name.upper().startswith("PEBBLE_") for name in os.environ)
    assert json.loads(openapi_export.render_openapi())["info"] == {
        "title": "Pebble API",
        "version": "0.1.0",
    }


def test_drift_is_detected_byte_for_byte(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"
    openapi_export.write(target)
    assert openapi_export.check(target) is True
    target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))  # same JSON, other bytes
    assert openapi_export.check(target) is False
    assert openapi_export.check(tmp_path / "missing.json") is False


def test_cli_check_and_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "openapi.json"
    monkeypatch.setattr(openapi_export, "OPENAPI_PATH", target)
    assert openapi_export.main(["--check"]) == 1  # missing
    target.write_bytes(b"{}\n")
    assert openapi_export.main(["--check"]) == 1  # stale
    assert "npm run openapi" in capsys.readouterr().err
    assert openapi_export.main(["--write"]) == 0
    assert openapi_export.main(["--check"]) == 0
    assert target.read_bytes() == COMMITTED.read_bytes()


class Widget(BaseModel):
    name: str
    count: int


def _input_app() -> FastAPI:
    app = create_app()

    @app.get("/things/{thing_id}")
    def thing(thing_id: int, limit: int = 10) -> dict[str, int]:
        return {"id": thing_id, "limit": limit}

    @app.post("/widgets", status_code=201)
    def widget(body: Widget) -> Widget:
        return body

    @app.get("/plain")
    def plain() -> dict[str, str]:
        return {"ok": "yes"}

    return app


def _conforms(value: Any, schema: dict[str, Any], components: dict[str, Any]) -> list[str]:
    """Check ``value`` against the subset of JSON Schema that Pebble's problem schemas use.

    Unknown keywords fail the check, so a schema change cannot silently weaken this test.
    """
    if "$ref" in schema:
        return _conforms(value, components[schema["$ref"].rsplit("/", 1)[1]], components)
    known = {"type", "const", "properties", "required", "additionalProperties", "items"}
    known |= {"title", "description"}
    unknown = set(schema) - known
    if unknown:
        return [f"unsupported schema keywords {sorted(unknown)}"]
    problems: list[str] = []
    expected_type = {"object": dict, "array": list, "string": str, "integer": int}
    if "type" in schema and not isinstance(value, expected_type[schema["type"]]):
        return [f"{value!r} is not {schema['type']}"]
    if "const" in schema and value != schema["const"]:
        problems.append(f"{value!r} != const {schema['const']!r}")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        missing = set(schema.get("required", ())) - set(value)
        if missing:
            problems.append(f"missing {sorted(missing)}")
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            problems.append(f"undeclared {sorted(set(value) - set(properties))}")
        for key, item in value.items():
            if key in properties:
                problems += _conforms(item, properties[key], components)
    if isinstance(value, list) and "items" in schema:
        for item in value:
            problems += _conforms(item, schema["items"], components)
    return problems


def test_operations_with_input_declare_the_exact_422_problem() -> None:
    schema = _input_app().openapi()
    for path, method in (("/things/{thing_id}", "get"), ("/widgets", "post")):
        responses = schema["paths"][path][method]["responses"]
        assert set(responses["422"]["content"]) == {"application/problem+json"}
        assert responses["422"]["content"]["application/problem+json"]["schema"] == {
            "$ref": "#/components/schemas/ValidationProblemDetails"
        }
        assert set(responses["default"]["content"]) == {"application/problem+json"}
    assert "422" not in schema["paths"]["/plain"]["get"]["responses"]
    validation = schema["components"]["schemas"]["ValidationProblemDetails"]
    assert set(validation["required"]) == {"type", "title", "status", "detail", "errors"}
    assert validation["additionalProperties"] is False
    assert "HTTPValidationError" not in json.dumps(schema)
    assert "ValidationError" not in json.dumps(schema).replace("ValidationProblemDetails", "")


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get", "/things/abc", None),
        ("get", "/things/1?limit=many", None),
        ("post", "/widgets", {"name": "w"}),
        ("post", "/widgets", {"name": 5, "count": "x", "secret": "hunter2"}),
        ("post", "/widgets", None),
    ],
    ids=["path", "query", "missing-field", "wrong-types", "no-body"],
)
def test_real_422_responses_conform_to_the_generated_contract(
    method: str, path: str, payload: dict[str, Any] | None
) -> None:
    app = _input_app()
    schema = app.openapi()
    route = path.split("?")[0]
    operation_path = "/things/{thing_id}" if route.startswith("/things") else route
    declared = schema["paths"][operation_path][method]["responses"]["422"]
    response = TestClient(app).request(method.upper(), path, json=payload)
    assert response.status_code == 422
    media_type = response.headers["content-type"]
    assert media_type in declared["content"]
    body = response.json()
    assert (
        _conforms(body, declared["content"][media_type]["schema"], schema["components"]["schemas"])
        == []
    )
    assert body["errors"]
    assert "hunter2" not in response.text


def test_the_conformance_check_can_fail() -> None:
    schema = _input_app().openapi()
    components = schema["components"]["schemas"]
    ref = {"$ref": "#/components/schemas/ValidationProblemDetails"}
    good = {
        "type": "urn:pebble:problem:validation-error",
        "title": "Validation failed",
        "status": 422,
        "detail": "The request is not valid.",
        "errors": [{"location": ["body"], "message": "m"}],
    }
    assert _conforms(good, ref, components) == []
    assert _conforms({**good, "input": "x"}, ref, components)
    assert _conforms({k: v for k, v in good.items() if k != "errors"}, ref, components)
    assert _conforms({**good, "status": 400}, ref, components)
    assert _conforms({**good, "errors": [{"location": "body", "message": "m"}]}, ref, components)
    assert _conforms(
        {**good, "errors": [{"location": ["b"], "message": "m", "input": 1}]}, ref, components
    )


def test_the_operation_inventory_is_exactly_health_auth_m4_and_finance_routes() -> None:
    schema = json.loads(COMMITTED.read_text(encoding="utf-8"))
    operations = {(method, path) for path, item in schema["paths"].items() for method in item}
    assert operations == {
        ("get", "/health"),
        ("post", "/v1/auth/web/sign-in"),
        ("post", "/v1/auth/android/sign-in"),
        ("get", "/v1/auth/session"),
        ("delete", "/v1/auth/session"),
        ("post", "/v1/auth/sessions/revoke-others"),
        ("post", "/v1/auth/registrations"),
        ("post", "/v1/auth/email-verifications"),
        ("post", "/v1/auth/email-verifications/check"),
        ("post", "/v1/auth/email-verifications/resend"),
        ("post", "/v1/auth/password-resets"),
        ("post", "/v1/auth/password-resets/complete"),
        ("put", "/v1/auth/password"),
        ("get", "/v1/me/profile"),
        ("patch", "/v1/me/profile"),
        ("get", "/v1/me/spaces"),
        ("post", "/v1/me/personal-space"),
        ("post", "/v1/spaces"),
        ("get", "/v1/spaces/{space_id}"),
        ("patch", "/v1/spaces/{space_id}"),
        ("get", "/v1/spaces/{space_id}/members"),
        ("get", "/v1/spaces/{space_id}/invitations"),
        ("post", "/v1/spaces/{space_id}/invitations"),
        ("delete", "/v1/spaces/{space_id}/invitations/{invitation_id}"),
        ("post", "/v1/spaces/{space_id}/invitations/{invitation_id}/reissue"),
        ("get", "/v1/invitations/{token}"),
        ("post", "/v1/invitations/{token}/accept"),
        ("post", "/v1/invitations/{token}/decline"),
        ("get", "/v1/spaces/{space_id}/wallets"),
        ("post", "/v1/spaces/{space_id}/wallets"),
        ("get", "/v1/spaces/{space_id}/wallets/{wallet_id}"),
        ("patch", "/v1/spaces/{space_id}/wallets/{wallet_id}"),
        ("get", "/v1/spaces/{space_id}/categories"),
        ("post", "/v1/spaces/{space_id}/categories"),
        ("patch", "/v1/spaces/{space_id}/categories/{category_id}"),
        ("post", "/v1/spaces/{space_id}/categories/{category_id}/archive"),
        ("get", "/v1/spaces/{space_id}/transactions"),
        ("post", "/v1/spaces/{space_id}/transactions"),
    }


# ------------------------------------------------------------- T3 B2 security


def _document() -> dict[str, Any]:
    document: dict[str, Any] = json.loads(COMMITTED.read_bytes())
    return document


def test_cookie_csrf_and_bearer_schemes_are_declared_distinctly() -> None:
    schemes = _document()["components"]["securitySchemes"]
    assert schemes["sessionCookie"] | {"description": ""} == {
        "type": "apiKey",
        "in": "cookie",
        "name": "__Host-pebble_session",
        "description": "",
    }
    assert schemes["csrfToken"] | {"description": ""} == {
        "type": "apiKey",
        "in": "header",
        "name": "X-CSRF-Token",
        "description": "",
    }
    assert schemes["bearerToken"] | {"description": ""} == {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "opaque",
        "description": "",
    }


def test_every_auth_operation_declares_its_security() -> None:
    paths = _document()["paths"]
    cookie_or_bearer: list[dict[str, list[str]]] = [{"sessionCookie": []}, {"bearerToken": []}]
    unsafe: list[dict[str, list[str]]] = [
        {"sessionCookie": [], "csrfToken": []},
        {"bearerToken": []},
    ]
    assert paths["/v1/auth/web/sign-in"]["post"]["security"] == []
    assert paths["/v1/auth/android/sign-in"]["post"]["security"] == []
    assert paths["/v1/auth/session"]["get"]["security"] == cookie_or_bearer
    assert paths["/v1/auth/session"]["delete"]["security"] == unsafe
    assert paths["/v1/auth/sessions/revoke-others"]["post"]["security"] == unsafe
    assert paths["/v1/auth/password"]["put"]["security"] == unsafe
    for public in (
        "/v1/auth/registrations",
        "/v1/auth/email-verifications",
        "/v1/auth/email-verifications/check",
        "/v1/auth/email-verifications/resend",
        "/v1/auth/password-resets",
        "/v1/auth/password-resets/complete",
    ):
        assert paths[public]["post"]["security"] == [], public
    # No compatibility aliases for the B2 draft paths.
    assert "/v1/auth/sign-out" not in paths
    assert "/v1/auth/sign-out-other-sessions" not in paths
    # Every unsafe operation outside the public sign-in routes requires CSRF with the cookie.
    for path, item in paths.items():
        for method, operation in item.items():
            if method in ("post", "put", "patch", "delete") and operation.get("security"):
                for requirement in operation["security"]:
                    if "sessionCookie" in requirement:
                        assert "csrfToken" in requirement, (method, path)


def test_no_response_schema_exposes_a_session_token_hash() -> None:
    text = COMMITTED.read_text(encoding="utf-8")
    assert "token_hash" not in text
    android = _document()["components"]["schemas"]["AndroidSignInResponse"]["properties"]
    web = _document()["components"]["schemas"]["WebSignInResponse"]["properties"]
    assert "token" in android and "token" not in web


# ------------------------------------------------------------- T3 B3 contracts


def test_b3_status_codes_and_bodies() -> None:
    paths = _document()["paths"]
    for accepted in (
        "/v1/auth/registrations",
        "/v1/auth/email-verifications/resend",
        "/v1/auth/password-resets",
    ):
        responses = paths[accepted]["post"]["responses"]
        assert set(responses) == {"202", "422", "default"}, accepted
        schema = responses["202"]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/Accepted"}
    for no_content, method in (
        ("/v1/auth/email-verifications", "post"),
        ("/v1/auth/email-verifications/check", "post"),
        ("/v1/auth/password-resets/complete", "post"),
        ("/v1/auth/password", "put"),
    ):
        responses = paths[no_content][method]["responses"]
        assert set(responses) == {"204", "422", "default"}, no_content
        assert "content" not in responses["204"]


def test_b3_request_bodies_mark_secrets_as_passwords() -> None:
    schemas = _document()["components"]["schemas"]
    for model, secret_fields in {
        "TokenRequest": {"token"},
        "PasswordCreation": {"token", "password"},
        "PasswordResetCompletion": {"token", "password"},
        "PasswordChangeRequest": {"current_password", "new_password"},
    }.items():
        properties = schemas[model]["properties"]
        for name in secret_fields:
            assert properties[name]["format"] == "password", (model, name)
            assert properties[name]["writeOnly"] is True, (model, name)
        assert schemas[model]["additionalProperties"] is False


def test_registration_takes_an_email_address_and_nothing_else() -> None:
    """No password before the emailed link proves control of the address (account
    pre-hijacking): the only body with a verification token and a password is the creation."""
    document = _document()
    schemas = document["components"]["schemas"]

    def body(path: str) -> Any:
        content = document["paths"][path]["post"]["requestBody"]["content"]
        return schemas[content["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]]

    registration = body("/v1/auth/registrations")
    assert set(registration["properties"]) == {"email"}
    assert registration["additionalProperties"] is False
    assert set(body("/v1/auth/email-verifications/check")["properties"]) == {"token"}
    assert set(body("/v1/auth/email-verifications")["required"]) == {"token", "password"}


def test_no_token_digest_seed_or_hash_appears_in_any_schema() -> None:
    text = COMMITTED.read_text(encoding="utf-8")
    for forbidden in ("token_hash", "seed", "password_hash", "subject_hmac"):
        assert forbidden not in text, forbidden

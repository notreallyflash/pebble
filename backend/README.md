# backend

Python service: business rules, authorisation, validation, financial calculations, transaction-safe operations, and the OpenAPI contract for both clients ([system architecture](../docs/architecture/system-architecture.md#backend)). It uses FastAPI, SQLAlchemy 2.x and Alembic on PostgreSQL (Neon when hosted), with first-party, backend-managed authentication ([architecture transition record](../docs/architecture/architecture-transition-2026-12-08.md)).

**Status (2026-12-09):** T1 was accepted and merged through PR #9 (`95679b0`); T2, the application foundation, through PR #10 (`f90c1d6`). **T3, first-party authentication, is in progress on `t3/auth-foundation`:** batch B1 (the `app_auth` schema, primitives and configuration) is implemented locally. There is no authentication endpoint, no application table in `app` and no business endpoint yet.

| Phase | Scope | State |
|---|---|---|
| T1 | Python 3.13 project with SQLAlchemy 2.0, Alembic and psycopg 3; the forward-only Alembic baseline; unit and database test suites; the local PostgreSQL 17, PgBouncer and Mailpit stack (root `compose.yaml`, `infra/`) | Accepted (PR #9) |
| T2 | FastAPI application foundation (`app/`): settings, runtime engine and startup role guard, request transaction lifecycle, problem details, liveness health, idempotency and money helpers, committed OpenAPI document | Accepted (PR #10) |
| T3 | First-party authentication with server-side sessions | In progress: B1 (schema, primitives, configuration) implemented locally |

## Contents

| Path | Purpose | Since |
|---|---|---|
| `pyproject.toml`, `uv.lock` | Python 3.13 project (`requires-python >=3.13,<3.14`); runtime dependencies SQLAlchemy 2.0, Alembic, psycopg 3 (T1), FastAPI, pydantic-settings and uvicorn (T2); argon2-cffi, email-validator and httpx (T3; httpx moved from the development group, where it served the test client, for the breached-password check); development tools pytest, ruff and mypy (strict). Everything is locked. `opentelemetry-api` arrives only as a required dependency of FastAPI 0.166 and is not used | T1, T2 |
| `.python-version` | `3.13`, so uv selects Python 3.13 even if another version is the system default | T1 |
| `alembic.ini` | Alembic configuration. It contains **no database URL** | T1 |
| `migrations/env.py` | Reads `PEBBLE_MIGRATION_DATABASE_URL`, refuses any login other than a non-superuser `pebble_owner` and any pooled URL (PgBouncer port 56433, Neon `-pooler` hosts), and runs online only | T1 |
| `migrations/versions/` | Forward-only revisions. The baseline sets schema privileges, the global default privileges and `app.current_user_id()` | T1 |
| `migrations/script.py.mako` | Revision template: `upgrade()` starts with `SET LOCAL lock_timeout`, `downgrade()` raises `NotImplementedError` | T1 |
| `app/config.py` | Settings from `PEBBLE_*` environment variables only (no dotenv file); one runtime URL | T2 |
| `app/db/engine.py`, `app/db/role_guard.py` | Runtime engine and pool; connect-time login check; startup role guard | T2 |
| `app/db/session.py`, `app/db/identity.py` | Per-request session and transaction; transaction-local identity | T2 |
| `app/errors.py`, `app/api/health.py`, `app/main.py` | Problem details, liveness endpoint, app factory and lifespan | T2 |
| `app/idempotency.py`, `app/money.py` | Idempotency and money helpers (no callers yet) | T2 |
| `app/openapi_export.py`, `openapi.json` | Deterministic OpenAPI export and the committed document | T2 |
| `app/auth/` | Authentication primitives: tokens and keyed derivations, email normalisation, password policy and Argon2id, breached-password check, database rate limits (B1; no endpoint yet) | T3 |
| `migrations/versions/20261209_9dc99c11277d_auth_schema.py` | The six `app_auth` tables and their exact runtime grants | T3 |
| `tests/unit/` | Migration policy, local-runner safety, application units, security regressions, OpenAPI and CI workflow checks (no database needed) | T1, T2 |
| `tests/database/` | Roles, privileges, default privileges, `app.current_user_id()`, PgBouncer authentication, pooling isolation and runtime timeouts, as the real logins | T1 |
| `tests/integration/` | The application against the local stack: startup guard, transaction lifecycle and identity isolation through PgBouncer, timeouts, pool exhaustion, privilege boundaries | T2 |

## Working with it

uv manages the environment; never install packages into a system Python. Run everything from the **repository root**:

```sh
uv sync --locked --project backend    # create or update backend/.venv from uv.lock
npm run lint                           # ruff format --check, ruff check, mypy --strict
npm run test:unit                      # backend/tests/unit
npm run db:migrate                     # Alembic upgrade to head (needs the local stack)
npm run db:test                        # database and integration suites (needs the local stack)
npm run openapi                        # regenerate backend/openapi.json
npm run openapi:check                  # fail if backend/openapi.json is stale
```

Pass pytest options through both npm and the runner with two `--`: `npm run db:test -- -- tests/integration -k identity`.

To run the server locally (not needed for tests), export the runtime URL and the three authentication keys (`PEBBLE_RATE_LIMIT_HMAC_KEY`, `PEBBLE_EMAIL_TOKEN_KEY`, `PEBBLE_CSRF_KEY`, from the files of the same names in `infra/local/.secrets/`) yourself, optionally the Web app's origin (`PEBBLE_WEB_ORIGINS=http://localhost:5173`), and start uvicorn: `PEBBLE_DATABASE_URL=postgresql+psycopg://pebble_backend:<password>@127.0.0.1:56433/pebble uv run --locked --directory backend uvicorn app.main:create_app --factory --no-access-log --no-proxy-headers`. The access log would print raw paths and query strings. `--no-proxy-headers` is required (N6): uvicorn otherwise trusts `X-Forwarded-For` from `127.0.0.1`, and rate limits would key on a client-chosen address. Never put the owner's URL in `PEBBLE_DATABASE_URL`; the settings refuse it.

The local stack, credentials and every `db:*` command are described in [CONTRIBUTING](../docs/CONTRIBUTING.md#local-database). The test suites are described in [tests/README.md](../tests/README.md).

New revision: `uv run --locked --directory backend alembic revision -m "short description"`, then review it line by line ([database changes](../docs/CONTRIBUTING.md#database-changes)).

## Database roles

- **`pebble_owner`** owns the `app`, `app_auth` and `pebble_migrations` schemas and runs migrations over the **direct** connection (local port 56432). It is never used on the request path.
- **`pebble_backend`** is the runtime role: `NOBYPASSRLS`, no role memberships, owns nothing and cannot create objects. Locally it can connect **only through PgBouncer** (port 56433, transaction mode). [`infra/db/pg_hba.conf`](../infra/db/pg_hba.conf) rejects it on the direct port. This rule passed in an isolated throwaway stack and is active on `pebble-local` since that stack was recreated on 2026-12-08. A `pebble-local` stack started before the rule existed keeps accepting direct runtime logins until it is recreated with `npm run db:down`, then `npm run db:up` (no reset needed).
- Request identity is transaction-local (`set_config('pebble.user_id', …, true)`) and read with `app.current_user_id()`. No session state is kept on pooled connections.

## Application foundation (T2)

**Construction.** `app.main.create_app(settings=None)` builds the app without reading the environment or connecting; the OpenAPI export uses this. On startup the lifespan loads `Settings` (unless given), creates the engine, runs the role guard and only then stores the engine and session factory on `app.state`. If the guard refuses, startup fails and the engine is disposed. Shutdown disposes the engine.

**Settings** (`PEBBLE_` prefix, environment only): `PEBBLE_DATABASE_URL` (required; must be `postgresql+psycopg`, user `pebble_backend`, with host and database, never the direct port 56432, and no query parameters other than `sslmode`, `sslrootcert` and `channel_binding`, so `host`, `port` or `options` cannot redirect the connection or override timeouts), `PEBBLE_DB_POOL_SIZE` (default 2), `PEBBLE_DB_POOL_TIMEOUT_SECONDS` (default 5), `PEBBLE_DB_CONNECT_TIMEOUT_SECONDS` (default 10). There is no field for the owner URL: `PEBBLE_MIGRATION_DATABASE_URL` is never read into the settings even when it is set, and unknown fields passed directly are rejected (`extra="forbid"`). The URL is a `SecretStr` and validation errors never repeat it.

**Runtime versus migration connections.** The application uses only `pebble_backend` through PgBouncer. Alembic alone reads `PEBBLE_MIGRATION_DATABASE_URL` (`pebble_owner`, direct port). The local runner removes `PEBBLE_MIGRATION_DATABASE_URL` from every pytest process. The database and integration suites still receive the owner URL once, as `PEBBLE_TEST_OWNER_URL`, for owner-side catalog checks and for observing commits; application code never reads that name (tested).

**Engine.** `QueuePool`, `max_overflow=0`, pre-ping, ROLLBACK on return through the redacting `reset_connection` handler (never `DISCARD ALL`), `prepare_threshold=None`, `hide_parameters=True`. Every new connection is checked to be `pebble_backend` for both `current_user` and `session_user`.

**Role guard.** At startup the guard reads the catalogs and refuses unless the login is exactly `pebble_backend` with the §5.1 attributes, no memberships or `SET`/`USAGE` paths to other roles, owns nothing, has no `CREATE` or `TEMPORARY` on the database, no `CREATE` on any schema, `USAGE` on `app` and `app_auth`, none on `pebble_migrations`, and the §5.8 timeouts both as role settings and as the values actually in force on its session.

**Request transaction.** Endpoints take `session: DbSession`. Each request gets its own session with `autobegin=False` and one explicit transaction. The transaction commits after the endpoint returns and the response is serialised, but before the response is sent, so a failed commit becomes an error response. Any exception, including a raised `Problem`, rolls back. No connection is used until the first statement.

**Endpoints that use the database must be plain `def`, never `async def`.** SQLAlchemy and psycopg are synchronous (O10). FastAPI runs `def` endpoints in its thread pool; an `async def` endpoint would run each blocking query on the event loop and stall every other request. At startup, before settings or the database are touched, the lifespan walks every route, including included routers, and refuses to start if any `async def` endpoint or dependency has `DbSession` anywhere in its dependency tree (`assert_sync_database_endpoints`). `async def` remains fine for endpoints that never use the database, such as `/health`.

**Identity.** `bind_identity` runs `SELECT pg_catalog.set_config('pebble.user_id', :user_id, true)` when the transaction begins. The value is transaction-local and disappears at commit or rollback, so pooled server connections never carry it. Only a `VerifiedIdentity` can be bound. `get_verified_identity` takes no request input and returns `None` until T3 authentication replaces it, so headers, cookies, query parameters and bodies can never set the identity.

**Errors.** Every error is `application/problem+json` (RFC 9457) with `type` `urn:pebble:problem:<slug>`, `title` and `status`, and sometimes `detail` or extensions. 404 and 405 never reflect the path. 422 has exactly `type`, `title`, `status`, `detail` and `errors` (a list of `{location, message}`), never the submitted input. The handler builds this body from the `ValidationProblemDetails` model, and every operation that accepts parameters or a body declares that same model as its `422` response in OpenAPI. FastAPI's own `HTTPValidationError` schema never appears. Pool exhaustion gives `503 database-busy`, and statement or lock timeouts (`57014`, `55P03`) give `503 database-timeout`. Any other database or unexpected error gives a bare 500. Error logs name the method and route template, never the raw path. Database errors are logged by exception class and SQLSTATE only, with no traceback, SQL text, parameters or server message (DETAIL can contain row values). This covers `DBAPIError`, other SQLAlchemy errors, raw psycopg errors, application errors raised from a database error, and a failed rollback. Other unexpected errors are logged with their traceback, which may contain values. Production log handling and traceback redaction are open decision O17.

**Server and pool log boundary.** Starlette's `ServerErrorMiddleware` re-raises every exception that reached the catch-all handler so the ASGI server can log it, and uvicorn logs it with its full `__cause__`/`__context__` chain. `DatabaseErrorRedactionMiddleware` sits inside it (and inside FastAPI's telemetry layer), directly around the exception handlers. If an escaping exception has a database error anywhere in its cause, context or exception-group members, the middleware replaces it with a fresh `RedactedDatabaseError`. That error carries only class names, the SQLSTATE and code locations (file, line, function), and has no chain. Both redacted error types are raised with `raise_unchained`, which clears `__context__` itself rather than only hiding it as `raise ... from None` does, so no reference to the original exception remains. The client still gets the generic 500 problem, and the server still logs the failure. Exceptions without a database error, including cancellation and process-control exceptions, pass through unchanged. Likewise, the pool's rollback on return is done by `reset_connection` (SQLAlchemy's custom reset event) instead of the built-in reset. Its rules are the same: a test runs identical check-in scenarios against SQLAlchemy's built-in reset and requires identical rollbacks, so an upgrade that changes them fails. But a failed ROLLBACK becomes a `PoolResetError` with class and SQLSTATE only. SQLAlchemy still logs it and invalidates the connection, and the next checkout gets a new one. Tests run a real uvicorn server and a real `QueuePool`, with negative controls that show the leak without these safeguards.

**Health.** `GET /health` returns `{"status": "ok"}` and never touches the database (liveness only; there is no readiness endpoint).

**Idempotency helper** (`app/idempotency.py`, no callers yet). `request_hash(body, path_params=...)` hashes canonical JSON of the body without `client_request_id`, plus the path parameters; floats are refused. `insert_or_replay` runs the insert inside a savepoint. Only a unique violation on the named key constraint is treated as a replay: same hash gives `200` with `Idempotent-Replayed: true`, a different hash gives `409 idempotency-key-reuse`. Every other error propagates and the savepoint discards partial writes. **Callers must authenticate and authorise against the target resource before calling it**, because a replay returns a stored record. If a conflicting record can no longer be found, it raises `ReplayTargetUnavailable`; the product response is an open decision (membership loss).

**Money** (`app/money.py`). `Amount` is a `Decimal` with at most 4 decimal places and 15 integer digits (`NUMERIC(19,4)`), accepted and emitted only as a JSON decimal string; floats, exponents and non-finite values are refused. No financial model or table exists yet (M5).

**OpenAPI.** `npm run openapi` writes `backend/openapi.json` (sorted keys, two-space indent, LF, UTF-8, trailing newline); `npm run openapi:check` and CI fail on any byte difference. Generation needs no settings or database.

## Authentication foundation (T3, in progress)

B1 adds the `app_auth` schema (revision `9dc99c11277d`) and the building blocks; B2 adds sessions, transport and sign-in; B3 adds registration, verification, reset, change password and the email outbox. Decisions: [transition record §10](../docs/architecture/architecture-transition-2026-12-08.md#10-outstanding-technical-decisions).

**Keys.** The application needs three independent secrets, each the URL-safe base64 of at least 32 random bytes (`python -c "import secrets; print(secrets.token_urlsafe(32))"`): `PEBBLE_RATE_LIMIT_HMAC_KEY`, `PEBBLE_EMAIL_TOKEN_KEY` and `PEBBLE_CSRF_KEY`. Startup fails if one is missing, short, malformed or equal to another. Locally, `npm run db:up`, `db:migrate` and `db:test` create them in `infra/local/.secrets/` when missing (never replacing existing ones) and pass them only to the test process. Rotating a key invalidates what it protects: outstanding email links (email-token key), CSRF tokens and therefore Web requests until the page reloads (CSRF key), and current rate-limit windows (rate-limit key). There is no rotation mechanism in the MVP.

**Email addresses.** The submitted address is normalised to NFC and otherwise stored exactly as submitted (no trimming, lower-casing, IDNA encoding or rewriting of dots, plus-tags or aliases); leading or trailing whitespace and control or format characters are refused, not repaired; `email-validator` validates without DNS checks; uniqueness is case-insensitive through `citext`, and lookups compare with `CAST(:email AS public.citext)`.

**Passwords.** NFC is the only transformation, applied identically when a password is set and verified; length is 15 to 128 code points after NFC; nothing is trimmed; any Unicode is allowed; a password equal to the email is refused. Hashes are Argon2id (19 MiB, t = 2, p = 1), at most two at a time per process; an unknown account still costs one verification against a dummy hash. The breached-password check sends five SHA-1 characters to the Pwned Passwords range API (`PEBBLE_HIBP_ENABLED`, `PEBBLE_HIBP_BASE_URL`), stops waiting after two seconds and accepts the password if the service is unavailable.

**Tokens.** Session tokens are 256 random bits; only their SHA-256 is stored. Email tokens are never stored: the row holds a random seed and the token's SHA-256, and the token is re-derived from the seed with the email-token key when the email is sent. The CSRF token is an HMAC of the session token's digest.

**Rate limits.** Fixed windows in `app_auth.rate_limits`, aligned to database time, keyed by HMACs of the email, email and IP, IP or account; one atomic upsert per limit. Callers commit the attempt in its own transaction before verifying a password.

**Sessions and transport (B2).** Routes under `/v1/auth`:

| Route | Purpose |
|---|---|
| `POST /web/sign-in` | Web only: exact allowed `Origin` required (login CSRF), no `Authorization`; sets `__Host-pebble_session` (`Secure; HttpOnly; SameSite=Strict; Path=/`, no `Domain`, `Max-Age` 7 days) and returns the CSRF token, never the session token |
| `POST /android/sign-in` | Android only: refused with `Origin`, any `Sec-Fetch-*` header, a session cookie or `Authorization`; returns the opaque bearer token once; no cookie |
| `GET /session` | The account and session; the CSRF token for cookie sessions |
| `DELETE /session` | Sign-out: revokes the current session only and clears the cookie; idempotent, but Origin and CSRF rules still apply |
| `POST /sessions/revoke-others` | Revokes every other session of the account, keeping the current one |

- **Lifetimes:** Web idle 12 h, absolute 7 days; Android idle 30 days, absolute 90 days. `last_seen_at` is written at most every 15 minutes, as the last statement before commit, and the idle expiry slides to `LEAST(now() + idle, absolute)`. At most 10 active sessions per account: under the account lock, the least recently used beyond the newest 9 are revoked (`session_cap`) before a new one is inserted; sign-in never fails because of the cap.
- **Transport:** the session type is fixed by the sign-in route. A Web session is accepted only from the cookie, an Android session only from `Authorization: Bearer`; a cookie with any `Authorization` header is `400 ambiguous-credentials`; a bearer request with browser markers is `400 wrong-transport`. Every unsafe cookie request needs an exactly allowed `Origin`, no contradicting `Sec-Fetch-Site` (an extra check, never enough alone) and `X-CSRF-Token`; failures are `403`.
- **Identity:** the request transaction looks the session up as its first statement, on its only connection, and binds the account with the transaction-local `set_config` before the endpoint runs. Endpoints that need a caller declare `CurrentSession` (`app.auth.dependencies`). A missing, unknown, expired, revoked or wrong-transport session, or a disabled or unverified account, is the generic `401 unauthenticated`.
- **Sign-in (N3):** rate-limit transaction (committed), read transaction, Argon2 on no connection, final transaction. The final transaction locks the account row, then re-reads the account state and credential version in a separate statement (a fresh READ COMMITTED snapshot after the lock), so a password reset or change that commits meanwhile always wins (correction B). Wrong password, unknown email, invalid address, over-long password and disabled account are the same `401 invalid-credentials`; only the correct password of an unverified account is `403 email-not-verified`. Over-long passwords and invalid addresses cost no Argon2. A blocked attempt is `429` with `Retry-After` and costs no lookup or hashing.
- **Rate-limit IP subject:** the IPv4 address, or the IPv6 /64 (one subscriber or instance usually holds a whole /64).
- **CORS:** exact configured origins only (`PEBBLE_WEB_ORIGINS`, none by default), with credentials; allowed request headers are `Content-Type` and `X-CSRF-Token`, so a browser cannot send `Authorization`.
- **Public routes (binding for B3).** Transport problems (ambiguous credentials, a bearer token
from a browser, a refused Origin or CSRF token, an unknown session) are only *recorded* by the
request session; `CurrentSession` raises them. A route that does not declare
`CurrentSession` never sees them: a refused cookie request simply runs without identity. The
unauthenticated B3 routes (registration, email verification, verification resend, password
reset request and completion) must therefore enforce the browser rules themselves, as Web
sign-in does: a request carrying `Origin` must carry exactly an allowed one, a request marked
`Sec-Fetch-Site: cross-site` or `none` is refused, and neither may rely on
`CurrentSession`. Requests without browser markers (the Android app) are not subject to
Origin checks, and CSRF tokens do not apply because there is no session.
- **Lock order:** every transaction that changes an account's credential or sessions locks the account row first. B3 (password reset and change) must follow it.

**Not in T2:** application tables, RLS policies and RLS isolation tests (M4), financial models and endpoints (M5), a readiness endpoint, hosted deployment (T6, after O21).

## Planned (not implemented)

- **T3:** first-party authentication: Argon2id passwords, opaque server-side sessions, email verification and password reset ([authentication architecture](../docs/architecture/architecture-transition-2026-12-08.md#6-authentication-architecture)).

Money: the T2 helper exists, but no monetary values are stored until M5. Amounts use Python `Decimal` and are serialised as decimal strings, never floats ([financial consistency](../docs/architecture/system-architecture.md#financial-consistency)).

*Superseded 2026-12-08, not a current plan:* Supabase JWT verification on every request, RLS through Supabase JWT claims, and the M4 stage A3 FastAPI scaffold (its reviewed money helper was re-applied in T2). They are replaced by first-party authentication and the transaction-local `pebble.user_id` identity ([architecture transition record](../docs/architecture/architecture-transition-2026-12-08.md)).

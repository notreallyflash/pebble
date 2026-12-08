# backend

Python service: business rules, authorisation, validation, financial calculations, transaction-safe operations, and the OpenAPI contract for both clients ([system architecture](../docs/architecture/system-architecture.md#backend)). It uses FastAPI, SQLAlchemy 2.x and Alembic on PostgreSQL (Neon when hosted), with first-party, backend-managed authentication ([architecture transition record](../docs/architecture/architecture-transition-2026-12-08.md)).

**Status (2026-12-08):** transition phase T1 is implemented and verified locally. Awaiting a green GitHub CI run on PR #9 and product-owner acceptance. **There is no application code yet.**

| Phase | Scope | State |
|---|---|---|
| T1 | Python 3.13 project with SQLAlchemy 2.0, Alembic and psycopg 3; the forward-only Alembic baseline; unit and database test suites; the local PostgreSQL 17, PgBouncer and Mailpit stack (root `compose.yaml`, `infra/`) | Implemented locally |
| T2 | FastAPI application skeleton (`app/`) and the SQLAlchemy request lifecycle | Planned |
| T3 | First-party authentication with server-side sessions | Planned |

## Contents

| Path | Purpose | Since |
|---|---|---|
| `pyproject.toml`, `uv.lock` | Python 3.13 project (`requires-python >=3.13,<3.14`); runtime dependencies SQLAlchemy 2.0, Alembic and psycopg 3; development tools pytest, ruff and mypy (strict). Everything is locked | T1 |
| `.python-version` | `3.13`, so uv selects Python 3.13 even if another version is the system default | T1 |
| `alembic.ini` | Alembic configuration. It contains **no database URL** | T1 |
| `migrations/env.py` | Reads `PEBBLE_MIGRATION_DATABASE_URL`, refuses any login other than a non-superuser `pebble_owner` and any pooled URL (PgBouncer port 56433, Neon `-pooler` hosts), and runs online only | T1 |
| `migrations/versions/` | Forward-only revisions. The baseline sets schema privileges, the global default privileges and `app.current_user_id()` | T1 |
| `migrations/script.py.mako` | Revision template: `upgrade()` starts with `SET LOCAL lock_timeout`, `downgrade()` raises `NotImplementedError` | T1 |
| `tests/unit/` | Migration policy and local-runner safety (no database needed) | T1 |
| `tests/database/` | Roles, privileges, default privileges, `app.current_user_id()`, PgBouncer authentication, pooling isolation and runtime timeouts, as the real logins | T1 |
| `tests/integration/` | API tests against the local database | Placeholder; T2 |
| `app/` | FastAPI application | Not created; T2 |

## Working with it

uv manages the environment; never install packages into a system Python. Run everything from the **repository root**:

```sh
uv sync --locked --project backend    # create or update backend/.venv from uv.lock
npm run lint                           # ruff format --check, ruff check, mypy --strict
npm run test:unit                      # backend/tests/unit
npm run db:migrate                     # Alembic upgrade to head (needs the local stack)
npm run db:test                        # database suite (needs the local stack)
```

The local stack, credentials and every `db:*` command are described in [CONTRIBUTING](../docs/CONTRIBUTING.md#local-database). The test suites are described in [tests/README.md](../tests/README.md).

New revision: `uv run --locked --directory backend alembic revision -m "short description"`, then review it line by line ([database changes](../docs/CONTRIBUTING.md#database-changes)).

## Database roles

- **`pebble_owner`** owns the `app`, `app_auth` and `pebble_migrations` schemas and runs migrations over the **direct** connection (local port 56432). It is never used on the request path.
- **`pebble_backend`** is the runtime role: `NOBYPASSRLS`, no role memberships, owns nothing and cannot create objects. Locally it can connect **only through PgBouncer** (port 56433, transaction mode). [`infra/db/pg_hba.conf`](../infra/db/pg_hba.conf) rejects it on the direct port. This rule passed in an isolated throwaway stack and is active on `pebble-local` since that stack was recreated on 2026-12-08. A `pebble-local` stack started before the rule existed keeps accepting direct runtime logins until it is recreated with `npm run db:down`, then `npm run db:up` (no reset needed).
- Request identity is transaction-local (`set_config('pebble.user_id', …, true)`) and read with `app.current_user_id()`. No session state is kept on pooled connections.

## Planned (not implemented)

- **T2:** FastAPI skeleton on SQLAlchemy: the engine and startup role guard (§5.1 of the transition record), the per-request SQLAlchemy session and transaction lifecycle, a health endpoint, one problem-details error format, the [idempotency contract](../docs/architecture/system-architecture.md#idempotency-contract) as shared helpers, and a generated OpenAPI document committed to the repository.
- **T3:** first-party authentication: Argon2id passwords, opaque server-side sessions, email verification and password reset ([authentication architecture](../docs/architecture/architecture-transition-2026-12-08.md#6-authentication-architecture)).

Money: no monetary values exist in M4. When they arrive (M5), amounts use Python `Decimal` and are serialised as decimal strings, never floats ([financial consistency](../docs/architecture/system-architecture.md#financial-consistency)).

*Superseded 2026-12-08, not a current plan:* Supabase JWT verification on every request, RLS through Supabase JWT claims, and the M4 stage A3 FastAPI scaffold. They are replaced by first-party authentication and the transaction-local `pebble.user_id` identity ([architecture transition record](../docs/architecture/architecture-transition-2026-12-08.md)).

# Test organisation

**Status:** the database baseline suite exists (M4 stage A2); every other suite is planned. Commands marked planned will be confirmed when each project is scaffolded and do not work yet.

> **Transitional (2026-12-08).** The stack moved to Neon PostgreSQL, Alembic and first-party authentication ([transition record](../docs/architecture/architecture-transition-2026-12-08.md)). Rows below that mention Supabase, JWT verification, `supabase/tests/` or stages A3–A6 describe the superseded plan. **Approved test layout (decision O13):** pytest only, no pgTAP; database, role, grant, RLS and pooling tests in `backend/tests/database/`, connecting as the real `pebble_backend` login (never `SET ROLE`) and going through PgBouncer in transaction mode for identity-isolation tests; cross-component security and isolation tests in `tests/isolation/`. Useful A2 pgTAP checks are ported to pytest in T1. This table is rewritten in T1 (database), T2 (backend) and T3 (authentication security suite). The suites' purposes, the isolation requirements and the synthetic-data rules are unchanged.

Convention ([system architecture](../docs/architecture/system-architecture.md#repository-structure), confirmed in M4 stage A1): **tests that span components live in this `tests/` folder; unit tests live inside each component.**

| Suite | Location | What it covers | Planned command | Planned from |
|---|---|---|---|---|
| Backend unit | `backend/tests/unit/` | JWT verification, problem-details errors, idempotency hashing, request validation, money serialisation (from M5) | `pytest backend/tests/unit` | M4 stage A3 |
| Backend integration | `backend/tests/integration/` | API endpoints against a local Supabase database: authorisation, idempotent replay and conflicts, state transitions | `pytest backend/tests/integration` | M4 stage A3 |
| Database and RLS | `supabase/tests/database/` | Constraints, triggers, RLS policies per role and user, grants, `SECURITY DEFINER` helpers | **Available:** `npm run db:test` (or `npm run db:check` for reset, lint and tests) | M4 stage A2 (baseline in place) |
| Isolation and security | `tests/isolation/` | Cross-user and cross-space access denial (personal ↔ family, member ↔ non-member, current ↔ former member, invitee before acceptance); no identity leakage between pooled connections; the backend role cannot bypass RLS | `pytest tests/isolation` | M4 foundation |
| End to end | `tests/e2e/` | The M4 vertical slice: sign up → personal space → create family space → invite → accept with a verified email | `pytest tests/e2e` | M4 foundation |
| API contract | `tests/contract/` | The committed OpenAPI document matches the generated one | planned | M4 stage A4 |
| Web | `web/` (alongside the code) | Lint, type checks, unit and component tests | `npm run lint`, `npm test` | M4 stage A6 |
| Android | `android/app/src/test/` and `android/app/src/androidTest/` | Unit tests and instrumented UI tests | `./gradlew testDebugUnitTest` | M4 stage A5 |

## Rules

- Isolation and security tests run in CI against a **local** database (Supabase until 2026-12-08; PostgreSQL 17 with Docker Compose from T1) and block release ([security model](../docs/architecture/system-architecture.md#security-model)). They never run against a hosted project.
- Tests use synthetic data only; never real people, emails or financial records.
- Privileged credentials (previously the Supabase service-role key; from T1 the owner/migration role) may be used by test setup, never by the application's request path.
- Financial invariant tests (balances, transfers, including property-based tests) start in M5, not M4.

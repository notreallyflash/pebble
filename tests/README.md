# Test organisation

**Status:** the backend unit suite and the database suite exist (transition phase T1); the backend integration suite and the OpenAPI drift check were added in T2 (awaiting review). Every other suite is planned; its command will be confirmed when its project is scaffolded.

Convention ([system architecture](../docs/architecture/system-architecture.md#repository-structure), confirmed in M4 stage A1): **tests that span components live in this `tests/` folder; unit tests live inside each component.**

**Approved test layout (decision O13):** pytest is the only database test framework; there is no pgTAP. Database tests connect as the real `pebble_backend` login (never `SET ROLE`) through PgBouncer in transaction mode, and owner-side catalog checks connect as `pebble_owner` over the direct port. See the [transition record](../docs/architecture/architecture-transition-2026-12-08.md#510-database-testing-o13).

| Suite | Location | What it covers | Command | Since |
|---|---|---|---|---|
| Backend unit | `backend/tests/unit/` | Forward-only migration policy (one head, `SET LOCAL lock_timeout` first in every `upgrade()`, every `downgrade()` raises, no URL in `alembic.ini`); safety of the local runner (`dbctl.py`), including mocked `db:reset` runs that check command order (inventory, shutdown, port check, revalidation, removal) and that nothing is removed on a refusal, an unexpected volume or a port still taken after shutdown; the port check against real loopback sockets (a listener and a bound socket are taken, and on Linux, `TIME_WAIT` left by a stopped server is not), its platform socket option and its error handling; consistency of `compose.yaml` with `infra/db/pg_hba.conf`. From T2: settings, engine, role-guard rules, request session lifecycle, identity binding, the startup refusal of `async def` database endpoints, problem details and the 422 contract checked against real responses, database-error logging without SQL or server text, health, idempotency, money, OpenAPI determinism and drift, CI workflow properties, and static security regressions (dependency set, no session-level SQL, no owner URL or dotenv in `app/`); the runner gives `db:test` one pytest invocation and never passes it `PEBBLE_MIGRATION_DATABASE_URL` (the owner URL reaches tests only as `PEBBLE_TEST_OWNER_URL`) | `npm run test:unit` | T1, T2 |
| Database, roles and pooling | `backend/tests/database/` | See [Database suite](#database-suite-t1) | `npm run db:test` (or `npm run db:check`) | T1 |
| Backend integration | `backend/tests/integration/` | T2: the application against the local stack through PgBouncer: startup role guard, transaction lifecycle, identity isolation and spoofing, timeouts, pool exhaustion, privilege boundaries ([README](../backend/tests/integration/README.md)). Later: authorisation, idempotent replay and conflicts, state transitions | `npm run db:test` (with the database suite) | T2 |
| Isolation and security | `tests/isolation/` | Cross-user and cross-space access denial through the API (personal ↔ family, member ↔ non-member, current ↔ former member, invitee before acceptance); the backend role cannot bypass RLS | planned | M4 foundation |
| End to end | `tests/e2e/` | The M4 vertical slice: sign up → personal space → create family space → invite → accept with a verified email | planned | M4 foundation |
| API contract | `backend/tests/unit/test_openapi.py`; `tests/contract/` later | The committed OpenAPI document matches the generated one byte for byte (T2, also a CI step). Client contract tests later | `npm run openapi:check` | T2; T5 |
| Web | `web/` (alongside the code) | Lint, type checks, unit and component tests | planned | T6 |
| Android | `android/app/src/test/` and `android/app/src/androidTest/` | Unit tests and instrumented UI tests | planned (`./gradlew testDebugUnitTest`) | T6 |

## Database suite (T1)

`npm run db:test` restarts the PgBouncer container (open pooled connections are dropped; data is untouched), so every pooled server session is new, then runs pytest against the local `pebble-local` stack. It covers:

- **Roles (§5.1):** exact attributes of `pebble_owner` and `pebble_backend`. No memberships in either direction, and no `MEMBER`, `USAGE` or `SET` path to any other role. `SET ROLE` is refused for both logins. `pebble_backend` owns nothing in any database, and its complete list of privileges is exactly `CONNECT`, `USAGE` on `public`, `app` and `app_auth`, and `EXECUTE` on `app.current_user_id()`. Neither role has `CREATE` or `TEMPORARY` on the database, and `PUBLIC` has no database privileges.
- **Schemas:** all three schemas are owned by `pebble_owner`, with non-null ACLs and no `PUBLIC` entries. The runtime role has no `CREATE` on any schema (including `public`) and no access to `pebble_migrations`. `citext` is in `public` and usable by the runtime role. Real `CREATE` attempts by the runtime login fail with `42501`.
- **Default privileges (§5.2):** the global `pg_default_acl` entries for `pebble_owner` functions and types have no `PUBLIC` grantee. New functions, enums, domains and composite types are neither executable nor usable until explicitly granted; the probes are created and rolled back. No function or type in `app` or `app_auth` is available to `PUBLIC`, and a `NULL` ACL counts as a failure. Every application function has a fixed `search_path`.
- **`app.current_user_id()` (§5.5):** definition properties (invoker, `STABLE`, `search_path=""`, owner, `NULLIF` syntax, qualified calls). Returns `NULL` when the setting is absent or empty, returns the UUID when valid, and fails closed with `22P02` on malformed input. `EXECUTE` is held by `pebble_backend` and the owner only.
- **Pooling isolation (§5.6):** through PgBouncer (at most 2 server connections, LIFO reuse), identity is gone after commit, rollback and a failed transaction, and on reuse of the same client connection. A server connection reused by another client, as proven by `pg_backend_pid()`, carries no identity. Interleaved clients never see each other's identity. Twenty sequential clients are served by at most 2 server sessions with no leak.
- **PgBouncer authentication:** `pebble_backend` reaches PostgreSQL as itself through SCRAM pass-through, which works only if PgBouncer's verifier is byte-identical to `pg_authid`. A wrong password is rejected, and so is `pebble_owner` through the pooler. `pebble_backend` is rejected by `pg_hba.conf` on the direct PostgreSQL port, while `pebble_owner` still connects there.
- **Timeouts (§5.8):** `statement_timeout` 15s, `lock_timeout` 3s and `idle_in_transaction_session_timeout` 30s are configured, and in effect on two server sessions that started after the PgBouncer restart. The owner's sessions do not inherit them.
- **Migrations:** the database is at the single Alembic head, and the version table in `pebble_migrations` is private to `pebble_owner`.
- **RLS guard:** every table in `app` has RLS enabled. **At T1 there are no tables, so this passes vacuously.** RLS policy behaviour tests start with the M4 identity and space foundation.

`npm run db:test` runs the database and integration suites in one pytest invocation. Pass pytest options after two `--`, for example `npm run db:test -- -- -k identity`.

CI additionally builds the database from empty and through a stepwise upgrade, running the suite after each (see [CONTRIBUTING](../docs/CONTRIBUTING.md#testing)).

## Rules

- Isolation and security tests run in CI against a **local** database (PostgreSQL 17 with Docker Compose since T1) and block release ([security model](../docs/architecture/system-architecture.md#security-model)). They never run against a hosted project.
- Tests use synthetic data only; never real people, emails or financial records.
- Privileged credentials (the owner/migration role) may be used by test setup and catalog checks, never by the application's request path.
- Financial invariant tests (balances, transfers, including property-based tests) start in M5, not M4.

## History

Until 2026-12-08 the database suite was pgTAP in `supabase/tests/database/` (`npm run db:test` on the A2 Supabase stack, now `npm run supabase:test`), and backend unit tests were planned around Supabase JWT verification (stage A3). Both are superseded by the [transition record](../docs/architecture/architecture-transition-2026-12-08.md). The A2 checks that still apply (role attributes, no default grants, unexposed schema) are now covered by the pytest suite above. The Supabase-specific checks (`anon`, `authenticated`, `service_role`) were dropped.

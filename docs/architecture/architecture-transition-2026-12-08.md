# Architecture transition — Neon, SQLAlchemy, Alembic and first-party authentication

**Status:** Technology pivot **approved by the product owner on 2026-12-08**. **Revision 2 (2026-12-08):** corrected after an independent architecture review; records the product owner's T1 decisions (O13, O14, O18), the three-tier role model, schema separation, the RLS and function-security design, database timeouts, CI timing and Supabase retirement timing. **T1 accepted (2026-12-09):** merged into `main` through PR #9 (merge commit `95679b0`) after green GitHub CI runs 48144475803 (PR) and 48235793742 (`main`); see [T1 status](#t1-status-2026-12-08). **T2 accepted (2026-12-09):** merged into `main` through PR #10 (merge commit `f90c1d6`) after green GitHub CI runs 48261441703 (PR) and 48262952369 (`main`); decisions O10, O11 and the O21 waiver are recorded below; see [T2 status](#t2-status-2026-12-09). **T3 approved and in progress (2026-12-09):** the product owner decided O1–O9, O17 (events), O19, O20 and the T3 architecture decisions N1–N7 ([§10](#10-outstanding-technical-decisions)); batches B1 (`6091fe8`) and B2 (`bd2ff29`) are accepted and committed on `t3/auth-foundation` (draft PR #11), and B3 is implemented locally, uncommitted and awaiting review; its durable-intake revision `3d86e34029a5` was applied to the local database on 2026-12-10. On 2026-12-27 the whole of B3, email-only registration included, passed the full suite and the timing tests in private CI, on ephemeral databases; it has not been run in full locally ([T3 status](#t3-status-2026-12-09), [B3 verification state](#b3-verification-state-2026-12-10)). Also on 2026-12-27 the product owner approved the design for sign-in throttling and account recovery (H2); it is **not implemented**, and the finding it addresses (F2) stays open; failing tests that reproduce the findings exist only on a private branch ([§6.10](#610-sign-in-throttling-and-account-recovery-h2)). No Neon, Render, Vercel or email resource exists. Domain rules are unchanged.

Related documents: [system architecture](system-architecture.md), [technical decisions](technical-decisions.md) (D1–D15), [database design](database-design.md), [changelog](../planning/changelog.md#2026-12-08--architecture-pivot-approved).

### How statements are labelled

| Label | Meaning |
|---|---|
| **[Decision]** | Approved by the product owner (2026-12-08 unless stated) |
| **[Verified]** | External fact checked on 2026-12-08 against the official documentation in [§15](#15-references) |
| **[Recommendation]** | Proposed by the technical lead; not approved |
| **[Validate]** | Assumption or behaviour that must be tested or re-checked at implementation or provisioning time |
| *open* | Not decided; listed in [§10](#10-outstanding-technical-decisions) |

## Contents

1. [Approved stack](#1-approved-stack)
2. [Superseded decisions](#2-superseded-decisions)
3. [Unchanged domain and product rules](#3-unchanged-domain-and-product-rules)
4. [Repository structure](#4-repository-structure)
5. [Database architecture](#5-database-architecture)
6. [Authentication architecture](#6-authentication-architecture)
7. [Local development infrastructure](#7-local-development-infrastructure)
8. [Deployment topology](#8-deployment-topology)
9. [A3 archive and reuse assessment](#9-a3-archive-and-reuse-assessment)
10. [Outstanding technical decisions](#10-outstanding-technical-decisions)
11. [Security and operational risks](#11-security-and-operational-risks)
12. [Phased implementation plan](#12-phased-implementation-plan)
13. [Remaining Supabase references](#13-remaining-supabase-references)
14. [Architecture review reconciliation](#14-architecture-review-reconciliation)
15. [References](#15-references)

---

## 1. Approved stack

**[Decision]**

| Area | Approved 2026-12-08 | Previously (2026-12-06/07) |
|---|---|---|
| Android | Kotlin, Jetpack Compose | Unchanged |
| Web | **Vite, React, TypeScript** (authenticated single-page app) | Next.js, TypeScript |
| Backend | Python 3.13, FastAPI | Unchanged |
| Database | **Neon PostgreSQL** | Supabase PostgreSQL |
| Data access | **SQLAlchemy 2.x** (typed ORM models, explicit SQL where clearer) | psycopg 3, no ORM |
| Migrations | **Alembic**, the only migration system, forward-only | Supabase CLI SQL migrations |
| Authentication | **First-party, backend-managed: Argon2id passwords, opaque server-side sessions** | Supabase Auth, JWT verification in FastAPI |
| Web hosting | **Vercel** (static build) | Not selected |
| Backend hosting | **Render**, subject to tier and operational review | Not selected |
| Email | **Transactional email provider, selection pending** | Supabase Auth's built-in email |
| File storage | None in the MVP; evaluate S3 only for a concrete feature | Supabase Storage (disabled) |
| Local infrastructure | **Docker Compose: PostgreSQL 17, PgBouncer (transaction mode), Mailpit** | Supabase CLI local stack |
| Task runner | **Root npm scripts** (Windows-compatible) | Root npm scripts (Supabase CLI) |
| API contract | OpenAPI generated by FastAPI; generated clients | Unchanged |
| Analytics | SQL, Pandas | Unchanged |

**Why Vite + React for Web:** the Web companion ([D11](technical-decisions.md#d11-client-platform-scope-approved)) is entirely behind sign-in, so server-side rendering and SEO bring nothing, and Next.js would add a second server runtime beside FastAPI.

**Why first-party sessions, not JWTs:** opaque tokens with server-side state can be revoked immediately (password reset, sign-out, account deletion) with one row update and need no signing keys. The approved design does **not** use JWTs for authentication.

**Not introduced without a concrete requirement:** Redis, message brokers, Kubernetes, microservices, S3, a second backend runtime, an additional task runner (Make, just, Invoke).

## 2. Superseded decisions

These decisions are **superseded as of 2026-12-08**. Their original records stay in the [changelog](../planning/changelog.md) and are marked superseded where they appear; history is not rewritten.

| Superseded decision | Originally recorded | Replaced by |
|---|---|---|
| Supabase Auth as the identity provider | Stack, 2026-12-06 | First-party authentication ([§6](#6-authentication-architecture)) |
| Supabase CLI SQL migrations as the single source of truth; "Alembic is not used" | M4 choices, 2026-12-06 | Alembic, forward-only ([§5.3](#53-alembic-migration-policy-o14)) |
| No ORM (psycopg 3 only) | M4 tooling, 2026-12-07 ([decision 8](../planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)) | SQLAlchemy 2.x; psycopg 3 remains the recommended driver |
| FastAPI verifies Supabase JWTs; PyJWT | Security model, 2026-12-06; tooling, 2026-12-07 | Opaque session tokens verified against hashed rows ([§6](#6-authentication-architecture)) |
| Next.js for the Web companion | Stack, 2026-12-06; tooling, 2026-12-07 | Vite, React, TypeScript |
| `request.jwt.claims`, `auth.uid()` and the A3 `app.current_user_id()` that wrapped `auth.uid()` as `SECURITY DEFINER` | A2 finding; A3 (uncommitted) | A transaction-local `pebble.user_id` setting read by a `SECURITY INVOKER` helper ([§5.5](#55-request-identity-and-appcurrent_user_id)) |
| Profile created by a database trigger on Supabase sign-up ([decision 4](../planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase), first half) | 2026-12-07 | Account and profile created together in the backend registration transaction. The second half of decision 4 (personal space created by an idempotent bootstrap call after the user selects the currency) is **unchanged** |
| Supabase Data API lockdown ([decision 2](../planning/changelog.md#2026-12-07--m4-decisions-approved-and-stage-a2-local-supabase)) | 2026-12-07 | Not applicable: no Data API exists. The intent (no client reaches tables directly) is preserved |
| Service-role key rules | Security model, 2026-12-06 | Not applicable. Equivalent rule: the platform administrator and `pebble_owner` are never used on the request path |
| Local Supabase stack (Supabase CLI 3.5.0, `supabase/config.jsonc`, pgTAP tests via `supabase test db`) | A2, 2026-12-07 | Root `compose.yaml` with PostgreSQL 17, PgBouncer and Mailpit; pytest database tests ([§7](#7-local-development-infrastructure)). The Supabase stack stays **until T4** |
| Implementation sequence steps 2–3 (local Supabase; FastAPI skeleton with JWT verification) | Technical decisions, 2026-12-06 | [§12](#12-phased-implementation-plan) |
| *(T0 revision 1)* `FORCE ROW LEVEL SECURITY` recommendation | This document, revision 1 | **Withdrawn**: `ENABLE` only ([§5.6](#56-row-level-security-and-function-security)) |
| *(T0 revision 1)* Runtime role created "by the owner role" | This document, revision 1 | **Corrected**: roles are created by the platform administrator ([§5.1](#51-three-tier-role-model)) |

**Historical stages:**
- **A1** (`698c7ac`, committed): repository hygiene. Still valid; obsolete Supabase and Next.js `.gitignore` entries are removed in T4.
- **A2** (`623cba5`, committed): local Supabase stack and baseline migration. Superseded as an implementation; its **security intent** (restricted runtime role, unexposed application schema, no default grants) carries into the Alembic baseline. Its useful pgTAP checks are ported to pytest in T1.
- **A3** (never committed): FastAPI skeleton built on Supabase JWTs. Archived outside the repository ([§9](#9-a3-archive-and-reuse-assessment)); the A3 files were removed from the working tree before T1 (§13).

## 3. Unchanged domain and product rules

The pivot changes **technology only**. None of the following changed:

- **Domain rules D1–D15** ([technical decisions](technical-decisions.md)), P1 (refunds deferred) and the proposed default category list (still proposed).
- **Approved product requirements** ([PRD](../product/product-requirements.md)), including section 13 (lifecycle) and section 14 (client platform scope).
- **M2 UX decisions UX-1 to UX-13** and the approved flows **F1–F5** ([M2 decision brief](../design/m2-ux-decision-brief.md), [user flows](../design/user-flows.md)).
- **The M4 product-owner decisions of 2026-12-07** other than those superseded in §2: personal space named `Personal` with an explicitly chosen currency; seven-calendar-day invitation expiry with a stored `expired` status, side-effect-free reads and stale invitations expired inside write transactions; system audit events with a nullable actor and an explicit actor type (`user` | `system`); Owner-only invitation token rotation ("reissue link"); Android application ID `com.notreallyflash.pebble`, minimum SDK 26.
- **Data rules** ([database design](database-design.md)): personal and family space separation; exactly one active Owner per family space; Owner-only invitations with verified, matching email; composite same-space foreign keys; atomic single-row same-space transfers; personally paid family expenses; ledger-derived balances with negative-balance warnings; one ISO 4217 currency per space, locked after the first financial record; `NUMERIC(19,4)`, `Decimal` and decimal strings; idempotent creation and optimistic concurrency; append-only `audit_log` in the same transaction as the change; former-member attribution and pseudonymous profile tombstones; `404` for non-members with the invitation-token exception.
- **Defence in depth:** backend authorisation **and** RLS on application tables, with a runtime role that cannot bypass RLS.

**Consequence for D12.** [D12](technical-decisions.md#d12-invitation-delivery-approved) is unchanged: invitations are shared as links and never emailed. First-party email verification and password reset, however, require Pebble to send email, which Supabase Auth previously did. The MVP therefore depends on a transactional email provider ([O5](#10-outstanding-technical-decisions)).

## 4. Repository structure

**[Decision] (O18)**

```text
pebble/
├── compose.yaml                 # local infrastructure: PostgreSQL 17, PgBouncer, Mailpit (T1)
├── package.json                 # root npm scripts: the only task runner
├── infra/
│   ├── db/
│   │   ├── bootstrap-roles.sql  # reviewed role provisioning (local and Neon)
│   │   └── pg_hba.conf          # local host-based authentication (runtime role via PgBouncer only)
│   └── local/
│       ├── pgbouncer.ini        # reviewed PgBouncer configuration (mounted read-only)
│       ├── dbctl.py             # cross-platform runner behind npm run db:* and lint
│       └── .secrets/            # generated local credentials; Git-ignored
├── backend/
│   ├── alembic.ini
│   ├── migrations/
│   │   ├── env.py
│   │   └── versions/            # forward-only Alembic revisions
│   ├── app/                     # FastAPI application code
│   └── tests/
│       ├── unit/
│       ├── integration/
│       └── database/            # pytest database, role, grant, RLS and pooling tests
├── web/                         # Vite / React / TypeScript Web companion
├── android/                     # Kotlin / Jetpack Compose app
├── tests/
│   └── isolation/               # cross-component security and isolation tests
├── docs/
└── supabase/                    # retired; frozen until T4
```

- Every repository tree in the documentation uses this layout: root `compose.yaml`, `infra/db/`, `infra/local/`.
- **Task runner:** root npm scripts only. They run through `cmd.exe` on Windows, so they avoid bash-only syntax: no `$VAR` expansion, no single-quoted arguments, no inline `VAR=value command`, no `rm -rf` or other POSIX-only tools (`&&` is acceptable in `cmd.exe`). Cross-platform logic goes into small Python scripts run with `uv run`.
- **Script names:** the new infrastructure uses `db:*` (plus `lint` and `test:unit`). In T1 the Supabase scripts were **renamed to `supabase:*`** (not removed); the Supabase CLI dependency stays until T4.

## 5. Database architecture

### 5.1 Three-tier role model

**[Decision]**

| Tier | Role | Attributes and memberships | Used for | Never used for |
|---|---|---|---|---|
| Platform administrator | Local PostgreSQL superuser (development); Neon project-owner role, for example `neondb_owner` (hosted) | Platform default | Running `infra/db/bootstrap-roles.sql`: creating and altering `pebble_owner` and `pebble_backend`, setting passwords and role defaults, creating required extensions and the three schemas owned by `pebble_owner` | The FastAPI application; regular migrations |
| Schema owner | `pebble_owner` | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS`; **no role memberships** | Owns `app`, `app_auth`, `pebble_migrations` and every object in them; runs Alembic over the **direct** connection | The request path |
| Runtime | `pebble_backend` | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS`; **zero direct or transitive role memberships** | The FastAPI request path over the **pooled** connection | Migrations, administration |

- **`pebble_owner` privileges:** only what migrations need: `CONNECT` on the database, ownership of its three schemas (created by the bootstrap script with `AUTHORIZATION pebble_owner`), and nothing else at database level. Creating a trusted extension such as `citext` needs `CREATE` on the database, so **required extensions are created by the bootstrap script** (platform administrator) [Recommendation; Validate on Neon], and the baseline revision only asserts they exist. `pebble_owner` has no `CREATE` on the database unless a later change genuinely needs it, in which case the bootstrap is amended and reviewed.
- **`pebble_backend` privileges:** `CONNECT`; `USAGE` on `app` and `app_auth`, and on `public` only so that it can use the `citext` type installed there by the bootstrap (none on `pebble_migrations`); explicit per-object table and function grants made by migrations. It owns no objects and has **no `CREATE` on the database or any schema** (including `public`).
- **Database-level privileges [Decision, adopted in T1 2026-12-08]:** the bootstrap runs `REVOKE ALL ON DATABASE … FROM PUBLIC`, which also removes PostgreSQL's default `PUBLIC` `TEMPORARY` (and `CONNECT`) grant, then grants only `CONNECT` to `pebble_owner` and `pebble_backend`. Neither role can create temporary tables. It is retained because no T1 component needs temporary tables (Alembic, psycopg and the test suite do not), because temporary tables are unsupported on the transaction-pooled path (§5.9), and because it removes an unaudited place for the runtime role to create objects. Tests check it two ways: `has_database_privilege` (`TEMPORARY` false for `PUBLIC` and both roles) and a real `CREATE TEMPORARY TABLE` by the runtime login, which fails with `42501`. A later migration that needs temporary tables must propose a reviewed bootstrap change for `pebble_owner` only.
- **Runtime connection path [Decision, local, T1]:** `pebble_backend` may connect only through PgBouncer. Locally, `infra/db/pg_hba.conf` admits it only from PgBouncer's pinned container address and rejects it from every other address, including the published direct port (§7). The hosted equivalent on Neon, where the pooled and direct endpoints share the same roles, is [Validate] in [O21](#10-outstanding-technical-decisions).
- **`NOINHERIT` is not a safeguard against `SET ROLE`.** A role can `SET ROLE` to any role it is a member of regardless of `NOINHERIT`, so the requirement is **no memberships at all**, verified rather than assumed.
- **Neon [Verified]:** the project-owner role (`neondb_owner`) and roles created through the Console or API are granted membership of `neon_superuser`, whose documented attributes include `CREATEDB`, `CREATEROLE`, `BYPASSRLS` (projects created after 2023-08-15) and `REPLICATION`, and whose memberships include `pg_read_all_data` and `pg_write_all_data`. Roles created with SQL `CREATE ROLE` are **not** members of `neon_superuser`. Neon accepts plaintext passwords only for SQL-created roles, and `pg_stat_statements` can record `ALTER ROLE … PASSWORD` text, so passwords are set from `psql`, never from the Neon SQL Editor. **Therefore both application roles are created through reviewed SQL in `infra/db/bootstrap-roles.sql`, never through the Console or API.** [Validate] at provisioning: that `neondb_owner` holds `CREATEROLE` in the project as created, and that no automatic membership is added to SQL-created roles.

**Role guard — required checks [Decision].** The backend's startup guard (T2) and the database test suite (T1) verify, for the connected runtime role:

| Check | Expected |
|---|---|
| `current_user` and `session_user` | both `pebble_backend` |
| `rolsuper`, `rolbypassrls`, `rolcreaterole`, `rolcreatedb`, `rolreplication` | all false |
| Direct memberships (`pg_auth_members` where `member` = role) | none |
| Transitive memberships (recursive over `pg_auth_members`, or `pg_has_role` against every role) | none |
| Object ownership (`pg_class`, `pg_namespace`, `pg_proc`, `pg_type` and other catalogs by owner) | none |
| `has_database_privilege(…, 'CREATE')` | false |
| `has_schema_privilege(…, 'CREATE')` for every schema | false |
| `USAGE` on `pebble_migrations` | false |

The equivalent checks for `pebble_owner` (attributes, no memberships) run in the database test suite.

### 5.2 Schemas and default privileges

**[Decision]**

| Schema | Contents | RLS | `pebble_backend` |
|---|---|---|---|
| `app` | Profiles, spaces, memberships, invitations, audit log and financial tables | **Enabled on every table** (catalog test enforces it) | `USAGE`; per-table grants; functions by explicit `EXECUTE` |
| `app_auth` | Accounts, credentials, sessions, verification and reset tokens, rate limits, the email outbox, pending registration, resend and reset requests (B3) | **Not used**: reached only by the backend, through explicit, restricted grants; never reachable by clients | `USAGE`; narrow per-table, and where useful per-column, grants |
| `pebble_migrations` | Alembic version table (`version_table_schema = "pebble_migrations"`) | Not applicable | **No access** |

- **Default function and type privileges [Verified + Decision].** PostgreSQL grants `EXECUTE` on functions and procedures, and `USAGE` on data types (including domains), to `PUBLIC` by default. Per-schema default privileges are *added to* the global defaults and cannot revoke a globally granted privilege. The baseline therefore runs the **global** form, without `IN SCHEMA`, for both object kinds:

  ```sql
  ALTER DEFAULT PRIVILEGES FOR ROLE pebble_owner
  REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

  ALTER DEFAULT PRIVILEGES FOR ROLE pebble_owner
  REVOKE USAGE ON TYPES FROM PUBLIC;
  ```

  - **Who runs it [Decision; validated in T1].** PostgreSQL lets a role change its own default privileges and those of roles it is a member of; when `FOR ROLE` is omitted, the current role is used. Both statements therefore run in the **first Alembic revision**, which connects as `pebble_owner` over the direct connection, so `pebble_owner` sets its own defaults. No membership in `pebble_owner` is granted to the platform administrator or to `pebble_backend`, and the platform administrator does not run these statements. **T1 result:** baseline revision `5766b14584e8` runs both statements. `migrations/env.py` and the revision's own precondition both check that `current_user` and `session_user` are `pebble_owner`. The resulting `pg_default_acl` rows have `defaclrole = pebble_owner`, `defaclnamespace = 0` and no `PUBLIC` grantee, and the database suite asserts this. No role membership was granted.
  - **Scope [Verified].** Default privileges apply only to objects created *afterwards*, and only to objects created by `pebble_owner` (the role that creates an object determines which defaults apply). The statements therefore run before any function or type is created; each function and type then receives explicit grants to `pebble_backend` (`EXECUTE`, `USAGE`) where required.
  - **Catalog tests [Decision].** The database suite asserts that `pg_default_acl` holds global entries (`defaclnamespace = 0`) for `pebble_owner` for functions (`f`) and types (`T`) with no `PUBLIC` grantee, and that no function (`proacl`) or type (`typacl`) in `app` or `app_auth` is usable by `PUBLIC`. A `NULL` `proacl` or `typacl` means the built-in defaults, including `PUBLIC` access, so a `NULL` entry fails the test.
- `REVOKE ALL ON SCHEMA … FROM PUBLIC` for all three schemas.
- Every security-sensitive function has a fixed `search_path` (see §5.6); a catalog test asserts that every function in `app` and `app_auth` has `proconfig` containing `search_path`.

### 5.3 Alembic migration policy (O14)

**[Decision]**

- **Forward-only.** Every revision's `downgrade()` raises `NotImplementedError`. Mistakes are corrected by new forward revisions; applied revisions are never edited.
- **Local:** development databases are disposable and recreated (`db:reset`, then upgrade to head).
- **Production:** fix-forward revisions. Neon point-in-time recovery is a **disaster-recovery option only after** the plan's retention window and recovery behaviour have been verified ([O15](#10-outstanding-technical-decisions)).
- **Connections:** migrations run as `pebble_owner` over the **direct** connection, never through PgBouncer. Neon documents schema migrations and `CREATE INDEX CONCURRENTLY` as direct-connection work [Verified].
- **Locking:** every revision sets an explicit `lock_timeout` for its own transaction (`SET LOCAL lock_timeout = …`); the value is chosen per revision and reviewed. A lint or test checks that each revision sets it.
- **Indexes:** ordinary transactional `CREATE INDEX` for initial schema construction. `CREATE INDEX CONCURRENTLY` (inside Alembic's `autocommit_block()`) only where justified by large, live tables.
- **Explicit DDL:** RLS enabling and policies, functions, triggers (including the deferred one-active-Owner constraint trigger), partial unique indexes, composite foreign keys, `CHECK` constraints and grants are written explicitly and reviewed line by line. Autogenerate is a drafting aid only.
- **CI checks:** upgrade from an empty database to head; a stepwise upgrade through every revision in order; the database test suite against the result. `alembic check` (models versus schema) becomes meaningful once T2 introduces models; in T1 there are no models, so it is wired but not an exit criterion.
- No new files are ever added to `supabase/migrations/`, and those files are never applied to Neon.

### 5.4 SQLAlchemy, sessions and financial precision

**T2 decisions (approved by the product owner 2026-12-09):**

- **Synchronous SQLAlchemy 2.x on psycopg 3 [Decision, O10].** No async engine, no `asyncpg`. Endpoints that use the database are plain `def` functions run in FastAPI's thread pool.
- **Runtime pool [Decision, O11]:** `QueuePool` with a configurable size (local default 2, matching PgBouncer's two server connections), `max_overflow=0`, a 5-second checkout timeout and `pool_pre_ping=True`. Exhaustion maps to `503 database-busy`.
- **Only the runtime URL in the application [Decision]:** the application settings accept exactly one database URL, which must authenticate as `pebble_backend` with the `postgresql+psycopg` driver and must not use the direct port. The application never holds, loads or exposes `PEBBLE_MIGRATION_DATABASE_URL`; tests prove it.
- **Health [Decision]:** `GET /health` is liveness only and never queries PostgreSQL. There is no readiness endpoint in T2.
- **Commit timing (verified on FastAPI 0.166):** the request session is a `scope="function"` dependency. Its exit code runs after the response is serialised and before it is sent, so a failed commit produces an error response, never a success.

**Original recommendations (implemented in T2 as written, except the first bullet, which now uses `autobegin=False` plus one explicit `session.begin()`):**

- One `Session` per request; the request's work runs inside one explicit transaction (`with Session(engine) as s, s.begin():`) [Verified pattern].
- **Identity on every transaction:** set `pebble.user_id` in an `after_begin` session event from the request's verified identity, so any transaction the session starts, including an implicit autobegin, carries it.
- **`expire_on_commit=False`** on request sessions. By default, committing expires loaded objects so that attribute access reloads them in a new transaction [Verified]; such a reload could run without identity and be silently filtered by RLS.
- **Pool reset on return: rollback [Decision].** `DISCARD ALL` is **not** used through transaction pooling [Decision].
- **Prepared statements [Decision]:** psycopg automatic server-side prepared statements disabled with `prepare_threshold=None`, unless a pooler configuration with protocol-level prepared statements is explicitly tested. Neon's PgBouncer supports protocol-level prepared statements (`max_prepared_statements=1000`) and rejects SQL-level `PREPARE` [Verified].
- **Money:** `Numeric(19, 4, asdecimal=True)` mapped to `Decimal`; no `Float` column type for money (test-enforced). API amounts use A3's `Amount` type (decimal strings in and out). **Trap:** FastAPI's `jsonable_encoder` turns `Decimal` into a JSON number when a value bypasses a Pydantic response model (raw dicts, problem-details extensions); responses carrying money must use `Amount`-typed models, and a test asserts no money field is emitted as a JSON number.
- **Optimistic concurrency:** explicit `UPDATE … WHERE id = :id AND version = :client_version`, mapping zero affected rows to `409`. SQLAlchemy's `version_id_col` compares with the version it loaded, not the client's, so it is not sufficient on its own.
- Models are schema-qualified (`schema="app"` / `"app_auth"`); nothing depends on `search_path`.

### 5.5 Request identity and `app.current_user_id()`

**[Decision]**

- After the backend verifies the session, the request transaction runs `select pg_catalog.set_config('pebble.user_id', :user_id, true)`. The third argument makes it **transaction-local**: it disappears at commit or rollback. Session-level `SET`, persistent session variables, `LISTEN` and session advisory locks are never used on the pooled application connection.
- **`app.current_user_id()`** — `SECURITY INVOKER` (it only reads the transaction-local setting):
  - `STABLE`; `SET search_path = ''`; function references fully qualified. The body is:

    ```sql
    NULLIF(
        pg_catalog.current_setting('pebble.user_id', true),
        ''
    )::uuid
    ```

    `pg_catalog.current_setting` is a function and stays schema-qualified. `NULLIF` is SQL syntax (a conditional expression), not a function in `pg_catalog`, so it is written unqualified; `pg_catalog.nullif(…)` does not exist.
  - Returns `NULL` when the setting is absent or empty (`current_setting('pebble.user_id', true)` returns `NULL` before first use and `''` after a transaction that set it has ended).
  - An invalid UUID **fails closed with an error** (the `::uuid` cast raises).
  - Owned by `pebble_owner`; `EXECUTE` granted explicitly to `pebble_backend` only; no `PUBLIC` execution.
- **Limitation (documented, accepted):** RLS keyed on a custom transaction-local setting protects against **accidental unscoped queries** (a missing `WHERE`, a wrong join, an endpoint that forgets a membership check). It does **not** protect against a compromised backend process, SQL injection, or malicious code that can call `set_config` itself, because the runtime role can set the value. The previous Supabase design had the same limitation.

### 5.6 Row-level security and function security

**[Decision]**

- **`ENABLE ROW LEVEL SECURITY` on every `app` table; `FORCE ROW LEVEL SECURITY` is not applied indiscriminately.** Rationale:
  - The runtime role is not the table owner and has `NOBYPASSRLS`, so `ENABLE` already subjects it to policies [Verified: table owners normally bypass RLS unless `FORCE` is set; superusers and `BYPASSRLS` roles always bypass].
  - Tests use the real runtime role, so `FORCE` is not needed to make tests meaningful.
  - Narrow `SECURITY DEFINER` membership helpers read membership tables as their owner. With `FORCE` on those tables, the helpers would be subject to the same policies that call them, risking recursive evaluation or unexpected filtering [design reasoning; the PostgreSQL page notes that security-definer functions are the documented way for policies to read data the caller cannot, but does not describe the recursion case].
  - Any future use of `FORCE` on a specific table needs a written justification and a test.
- With RLS enabled and no policy, access is default-deny [Verified]; every table therefore has explicit policies per command.
- **`SECURITY DEFINER` helpers**, only where genuinely needed (membership checks such as `is_active_member(space_id)` and `member_role(space_id)`, and the activity-history read in §5.7):
  - owned by `pebble_owner`;
  - `SET search_path = ''`, with every object fully qualified (so no unqualified name can resolve to a `pg_temp` object);
  - no dynamic SQL;
  - restricted arguments and returned fields; no generic privileged query functions;
  - created and granted in the same transaction: `REVOKE ALL … FROM PUBLIC`, then `GRANT EXECUTE … TO pebble_backend` [Verified practice];
  - policies that use sub-selects or helpers consider the documented race-condition guidance (for example `FOR SHARE` where a membership change could race) [Verified guidance].
- Exact helper implementations belong to the M4 identity and space foundation, not T1.

### 5.7 Audit log

**[Decision]** (implementation in the M4 foundation):
- Insert-only for the runtime role: `INSERT` privilege, no unrestricted `SELECT`.
- Audit IDs are generated by the application (UUID), so inserts need neither `RETURNING` nor `SELECT`; the ORM must not emit `RETURNING` for audit inserts.
- Activity-history reads go through one narrowly scoped `SECURITY DEFINER` function that checks active membership and returns an explicit field allowlist ([D8](technical-decisions.md#d8-change-history-approved)).
- An audit record and its business change commit in the same transaction.
- **Idempotency replays write no audit record:** the audit insert happens in the same savepoint as the record insert (or after the replay decision), so a replay or a lost unique-key race leaves no orphan audit row.

### 5.8 Runtime timeouts

**[Decision]** initial defaults for `pebble_backend`, set with `ALTER ROLE pebble_backend SET …` in the bootstrap script:

| Setting | Value |
|---|---:|
| `statement_timeout` | 15 s |
| `lock_timeout` | 3 s |
| `idle_in_transaction_session_timeout` | 30 s |

- Role defaults apply when a **server** connection starts. Neon documents that `ALTER ROLE … SET` applies to new server connections only, and that settings such as `statement_timeout` persist on a pooled server connection [Verified]. **Existing pooled server connections keep earlier values until they close.** After changing these values, recycle the pool (local: restart PgBouncer; Neon: [Validate] the mechanism).
- **Validated in T1:** the values are in effect on newly created PgBouncer server connections. The test reads `current_setting` through the pooler on two concurrent server sessions whose `backend_start` is later than the PgBouncer restart that `npm run db:test` performs. `npm run db:bootstrap` also restarts PgBouncer after applying role settings.
- Migration connections (`pebble_owner`, direct) set their own explicit `lock_timeout` per revision (§5.3), independent of the runtime defaults.

### 5.9 Neon pooled and direct connections

**[Verified]** facts from Neon's connection-pooling documentation:
- Neon uses PgBouncer in **transaction mode**. The pooled hostname is the direct hostname with `-pooler` added to the endpoint ID.
- Unsupported in transaction mode (Neon's list, which defers to PgBouncer's for completeness): session `SET`/`RESET`, `LISTEN`/`NOTIFY`, `WITH HOLD` cursors, SQL-level `PREPARE`/`DEALLOCATE`, temporary tables with `PRESERVE`/`DELETE ROWS`, `LOAD`, session-level advisory locks. A session `SET` changes the server connection and can leak to other clients; `SET LOCAL` inside a transaction is the documented alternative.
- Limits: `max_client_conn = 10000`; `default_pool_size = 0.9 × max_connections` per user and database; `query_wait_timeout = 120` s; `max_connections` depends on compute size.
- Direct connections are documented for schema migrations, `pg_dump`/`pg_restore`, `CREATE INDEX CONCURRENTLY` and session state.

**Design response [Decision]:** runtime over the pooled URL with transaction-local identity only; migrations over the direct URL; no session state on the pooled path. Runtime SQLAlchemy pool: decided in T2 (O11, §5.4); the hosted size is re-checked against Neon limits in O21 before any hosted runtime.

### 5.10 Database testing (O13)

**[Decision]**
- **pytest only; no pgTAP.**
- Database tests connect as the **actual `pebble_backend` login**, not via `SET ROLE`; owner-side assertions connect as `pebble_owner`.
- Real PostgreSQL 17 connections; isolation tests go **through PgBouncer in transaction mode**.
- Catalog queries assert schemas, roles (§5.1 guard table), privileges, default privileges (global function and type revocations, §5.2), function properties (`prosecdef`, `provolatile`, `proconfig`), and RLS (`relrowsecurity` on every `app` table).
- Useful A2 pgTAP checks are ported where still relevant (role attributes, no default grants, unexposed schema); Supabase-specific checks (`anon`, `authenticated`, `service_role`) are dropped.
- **RLS policy tests** (from the M4 foundation onward) cover personal and family spaces, members, non-members and former members, for select, insert, update and delete, plus a deliberately unscoped query that must still return only the caller's rows.
- **Identity isolation tests** (from T1): through PgBouncer, identity is absent after commit, after rollback, after an exception, and on a reused client or server connection; two clients interleaving transactions never see each other's identity.
- **Locations:** `backend/tests/database/` (database, roles, grants, RLS, pooling); `tests/isolation/` (cross-component, API-level security and isolation, from the M4 foundation).

## 6. Authentication architecture

**[Decision]** for the direction. This section keeps the design as reviewed on 2026-12-08; the values it left open (O1–O9, O19, O20) were **decided on 2026-12-09** and are in [§10](#10-outstanding-technical-decisions), which prevails. Items tagged **(T3 requirement)** were added by the architecture review and are binding requirements for T3 implementation.

### 6.1 Accounts, credentials and profiles

- Tables live in `app_auth` (accounts, credentials, sessions, tokens, rate limits, the email outbox and, from B3, pending registration, resend and reset requests); `profiles` lives in `app`.
- Passwords hashed with **Argon2id** (recommended library: `argon2-cffi`); parameters in O4; hashes upgraded on sign-in when parameters change [Recommendation].
- Email stored as `citext` with a **plain `UNIQUE` constraint**: accounts are hard-deleted on account deletion, so no partial "non-deleted" uniqueness is needed.
- **Email verification is required before normal sign-in.** Every refused sign-in, including one with the correct password of an unverified account, gets the same generic `401` (changed 2026-12-11; it was previously allowed to say that verification is required). A distinct answer would reveal whether the address already had an account. Only the security event records the difference.
- **Email first, then the password (decided 2026-12-27):** registration takes only an email address and creates a *pending* account: unverified, without a credential. The first password is chosen through the emailed link, and token consumption, the credential and `email_verified_at` commit in one transaction. Before this, registration took a password and a click on the genuine link activated it, so someone could register another person's address with their own password and gain access when the owner clicked (account pre-hijacking). Checking a link (`204` or the generic `400`) consumes nothing and never returns the address.
- **Profile separation:** `profiles.id` equals the account ID with **no foreign key** to `app_auth`, so the pseudonymous tombstone outlives the deleted account.
- **Registration** creates the account (pending until its password is created); from M4 it creates the profile in the same transaction (N1: T3 has no `app.profiles`). Since B3 that transaction is the background worker's ([T3 status](#t3-status-2026-12-09), durable intake). The personal space is created by the idempotent bootstrap call after the user selects the currency (2026-12-07 decision, unchanged).
- **Unverified-account squatting (T3 requirement):** completing a password reset through the emailed link proves control of the address, so it marks the email verified and replaces the password (or creates the first one). *Approved design, not implemented (2026-12-27):* a reset request for a pending account will send the verification link instead of a reset link ([§6.10](#610-sign-in-throttling-and-account-recovery-h2)). Unverified accounts are purged after seven days unless a verification link is still live (O20).

### 6.2 Sessions

- Opaque tokens from a CSPRNG (`secrets.token_bytes`, at least 256 bits [Recommendation]); only the **SHA-256 hash** is stored.
- `sessions`: token hash (unique), account ID, client type (`web` | `android`), created, last seen, idle and absolute expiry, revoked at.
- Every request: hash, look up, check not revoked, not expired, account active and verified; failure is `401` with a generic problem type.
- **Session fixation (T3 requirement):** a new token on every successful sign-in and on password reset; a client-supplied or pre-existing token is never adopted; the CSRF token rotates with the session.
- **Transport binding (T3 requirement):** `web` sessions are accepted only from the cookie (with CSRF checks); `android` sessions only from the `Authorization: Bearer` header.
- **Revocation:** sign-out revokes the current session; password reset and account deletion revoke **all** sessions in the same transaction.
- Lifetimes, renewal and `last_seen` write frequency: O1.

### 6.3 Web cookies and CSRF

- Cookie: `HttpOnly`, `Secure`, `SameSite=Strict` (O8), `Path=/`, host-only on the API host with the `__Host-` prefix (O9).
- **CSRF protection is required:** `Origin` (and `Sec-Fetch-Site`) verification on every state-changing request, including **sign-in itself** (login CSRF), plus a per-session CSRF token in a request header (O8).
- **Cookie and domain topology: decided on 2026-12-09** (O9, [§8](#8-deployment-topology)); the domain itself is registered in T6.
- The session token is never stored in `localStorage` or readable by JavaScript.

### 6.4 Android bearer tokens

- `Authorization: Bearer <token>`; CSRF does not apply.
- Stored encrypted with an Android Keystore-backed key (for example DataStore with Tink) [Recommendation]; excluded from Auto Backup; never logged (including HTTP logging interceptors).

### 6.5 Email verification and password reset tokens

- Random high-entropy tokens sent as links; only SHA-256 hashes stored with purpose, account, seed, expiry, `consumed_at` and `superseded_at`.
- **Single use:** conditional update `WHERE consumed_at IS NULL AND superseded_at IS NULL AND expires_at > now()`; issuing a new token supersedes the live one of the same purpose. *Approved design, not implemented (2026-12-27):* a new request no longer supersedes a live link; the same link may be sent again ([§6.10](#610-sign-in-throttling-and-account-recovery-h2)).
- **Password reset revokes all sessions** and outstanding reset tokens in the same transaction. Lifetimes: O6.
- Invitation tokens stay separate, in `app.invitations`.

### 6.6 Enumeration resistance

- Generic responses for sign-in failure, registration, verification resend and reset requests; an existing-email registration returns the same response as a new one, and the email explains the situation to the real owner.
- **Timing parity (T3 requirement):** unknown emails hash a dummy password; **emails are queued in an outbox table and sent after the response**, so sending time cannot reveal whether an account exists. No message broker is introduced.
- **As implemented in B3:** registration, verification resend and reset request go further: the route does no account lookup at all. It stores the request durably and answers `202` after the commit, and the background worker does the account-dependent work (see [T3 status](#t3-status-2026-12-09), durable intake).
- The invitation endpoints' `403` for a mismatched or unverified email to an authenticated caller is unchanged ([access control](database-design.md#access-control)).

### 6.7 Rate limiting and abuse

- Database-backed counters in `app_auth`, keyed by action and an **HMAC** of the subject (email, account, client IP), never raw values; expired rows purged. The HMAC key is a backend secret.
- Applied at least to sign-in, registration, verification resend, reset request and reset submission.
- **Argon2id cost as a denial-of-service lever (T3 requirement):** rate limits are checked **before** hashing, and concurrent hashing is bounded.
- **Proxy coupling:** the client IP comes only from explicitly trusted proxy headers on Render. O9 was decided in favour of a custom domain with a separate API host, so Web requests reach Render directly rather than through a Vercel rewrite, which would have made per-IP limits meaningless. The proxy configuration on Render is validated in T6 (O7).
- Thresholds: O7 (no lockout, no server-side delay).
- **Approved design, not implemented (2026-12-27):** new password budgets, remembered devices, email quotas and an authenticated Cloudflare ingress replace the thresholds and the proxy approach above ([§6.10](#610-sign-in-throttling-and-account-recovery-h2)). Until then, the finding on the current limits (F2) is open.

### 6.8 Account deletion

- Deletes the `app_auth` account and credentials, all sessions, all verification and reset tokens and the outbox rows addressed to the account; the profile becomes a tombstone ([database design, lifecycle](database-design.md#lifecycle-and-deletion)). Rate-limit rows hold only HMACs and expire. Pending requests in `app_auth.auth_requests` (B3) are keyed by address, not account, so deletion does not remove them: they are deleted when processed and expire after 24 hours (an expired request is never processed, and its row is deleted by the next maintenance pass); a pending reset or resend then finds no account and does nothing, and a pending registration completes as a new registration of that address. M4 decides whether deletion also removes pending requests for the address.
- Personal-account deletion remains blocked while the user owns a family space with other active members (PRD section 13).

### 6.9 Out of scope for the MVP unless approved

MFA, social sign-in, passkeys, email change, a session-listing UI, JWT access tokens. "Change password while signed in" was brought into scope on 2026-12-09 (O19) and is implemented in B3; it revokes the account's other sessions.

### 6.10 Sign-in throttling and account recovery (H2)

**Approved design, not implemented (product owner, 2026-12-27).** Nothing in this section exists in application code, in a migration or on any host. Only failing regression tests exist, on a private branch ([Stage 1 record](#stage-1-record-2026-12-27)). The implemented limits are still those of O7. Terms: **F2** is the authentication review's finding on the sign-in and recovery rate limits; **H2** is the work that fixes it. (They are unrelated to user flow F2 and research hypothesis H2.)

- **F2 stays open** until H2 is implemented and validated. It is a release blocker: the limits per email address can be used up by requests that do not come from the account's owner.
- **The ingress design is unproven** until its staging acceptance passes ([ingress](#ingress-approved-design-not-implemented-unproven)).
- Pebble is not ready for deployment.

#### Principles

- Four controls stay separate: account guessing limits, remembered-device allowances, IP abuse limits, and load shedding (`503`, never counted as a failed attempt).
- **A remembered-device token is never an authenticator.** It only selects which attempt budget applies. It cannot sign in, act as a session, or replace the password or an emailed link.
- The H3 guarantees (email-only registration) are kept: registration accepts no password; only an emailed link can create one; links are single-use; checking a link consumes nothing; every account state gets the same public responses.

#### Password budgets (approved design, not implemented)

| Budget | Counts | Limit per rolling 24 hours | Annualised sustained rate |
|---|---|---|---|
| Sign-in, unknown clients | Refused sign-ins for the account | 50 | 18,250 |
| Sign-in, remembered devices | Refused sign-ins, all of the account's remembered devices combined | 50 | 18,250 |
| Password change | Wrong current passwords | 20 | 7,300 |
| **All endpoints that check a password** | | **120** | **43,800** |

- The annualised figures are rates, not annual caps; nothing enforces a yearly limit.
- Within these budgets: email and IP address together, 5 failures per 15 minutes and 20 per 24 hours; each remembered device, 5 per 15 minutes and 10 per 24 hours; password change, 5 wrong current passwords per 15 minutes.
- The password-change budget is separate, so refused sign-ins cannot stop a signed-in owner from changing the password.
- **Successful password changes while signed in:** at most 20 per account per rolling 24 hours, each creating one logical event for the [security digest](#security-digest). A completed reset does not count towards this limit and is never refused because of it.
- **Deliberate deviation from NIST SP 800-63B-4.** NIST allows at most 100 consecutive failed attempts and then requires the authenticator to be disabled. Pebble limits the rate and never disables the password, so that others cannot lock the owner out. **This policy does not comply with that requirement**, and Pebble must not claim that it does.

#### Counter semantics (approved design, not implemented)

- **Rolling windows** use database time and are half-open: an entry counts from its own instant until exactly 15 minutes or 24 hours later.
- **Reserve before hashing.** An attempt reserves one entry in every counter that applies, in one transaction, before Argon2id. If any limit is reached, nothing is reserved except the IP total, and the answer is `429` with `Retry-After`.
- Every `401` counts the same, whatever its cause. A success gives back its own reservation and clears the failures for that email and IP address. A `503` gives its reservation back. A crash leaves it counted.
- Unknown addresses are counted and answered like known ones.
- **Clearing.** The account's old-password counters are cleared only in the final transaction of a successful password reset or first-time password creation. That one transaction consumes the link, saves the password, revokes all sessions and remembered devices, clears the account's sign-in and password-change failures and the completing client's email-and-IP failures, and remembers the completing client as one new device.
- **Nothing else clears them:** not a request, a link check, a failed, repeated or rolled-back completion, nor a device's rotation, expiry, revocation or re-issue. IP counters and email quotas are never cleared by a reset.
- **Races.** An attempt reserved before the new password was saved never tests the new password. It is checked against the dummy hash and refused. The order is decided from the reservation time and `changed_at`, which is taken from the database clock after the counter lock is held.

#### Remembered devices (approved design, not implemented)

- At most five per account, for 90 days without extension. Only a SHA-256 hash of the 256-bit token is stored.
- A successful sign-in issues one if the client has none. The token does not change on ordinary sign-ins, so two simultaneous sign-ins with one token create two sessions and leave it unchanged.
- Reset and account disabling revoke all devices. Password change and sign-out of other sessions revoke the others and rotate the current one. A rotated device keeps its failure history.
- **Web:** `__Host-pebble_device_<id>=<token>; Max-Age=7776000; Path=/; Secure; HttpOnly; SameSite=Strict`, with no `Domain` attribute. The name stays the same for each device, so a late response cannot replace another device's valid cookie.
- **Android:** the token is returned with an increasing issue number and stored encrypted with a Keystore-backed key. The app keeps only the token with the higher number.
- **Responses:** an endpoint that issues or rotates a device token answers Android with `200` and a JSON body holding the new token and its issue number. Web receives the token only in the cookie, never in a body. This changes the API contract of endpoints that answer `204` today (Stage 4).
- **Email requests:** when a request arrives with a device token, the server checks the token and stores the result as a marker on the stored request, so that the worker can apply the device's allowance. The marker is never taken from a value the client supplies.

#### IP limits (provisional, not implemented)

| Subject | Limit per hour |
|---|---|
| Sign-in requests per IP address, unknown clients | 600 |
| Refused sign-ins per IP address, unknown clients | 100 |
| Registration, resend and reset requests per IP address, combined | 50 |
| Invalid links per IP address | 30 |
| Submissions per valid link | 20 |

**Links.** The server looks a link up before it applies any limit:

- **Not valid** (unknown, expired, used or cancelled): it counts towards the IP limit. The answer is `400`, or `429` once that limit is reached.
- **Valid and unexpired:** it keeps working from an IP address that has used up its invalid-link limit. It never counts towards that limit and is never refused because of it. It stays subject to its own submission limit, single use, expiry, the concurrency rules and load shedding.
- **Checking a valid link** uses none of its 20 submissions. **Submitting a password** does: one slot is reserved atomically, before any password check or hashing. The 21st submission in the hour gets `429`. The limit belongs to the link, whichever IP addresses submit it.
- **Simultaneous submissions of one valid link** each reserve a slot. One wins and completes normally. The others get `400` and keep their slots used, but do not count as invalid links for the IP address.
- **Load shedding:** a submission answered with an explicit `503` gets its own slot back, but only if the server can confirm that it was not processed or that its transaction was rolled back. If the process crashes after the reservation, or the outcome is unknown for any other reason, the slot stays used.
- **Consequence:** a blocked IP address can still cause one database lookup for each well-formed link it sends. Only load shedding limits that.

A remembered device has its own limits instead of the per-IP ones: 30 sign-in requests per hour and 5 email requests per 15 minutes. All these numbers are test assumptions until staging measurements support them. Per-IP limits ship only if the ingress is proven.

#### Email quotas (approved design, not implemented)

Quotas belong to a **mailbox**: all addresses with the same normalised form ([alias rule](#recipient-alias-normalisation)). For an address outside Gmail that is the address itself. They are stored against a keyed hash, so deleting and re-registering an account does not reset them. The public answer is always the same `202`; the background worker applies the quotas.

| Category | Used by | Rolling hour | Rolling 24 hours |
|---|---|---|---|
| Recovery, normal | Verified accounts only | 2 | 16: after six, one every two hours |
| Recovery, remembered-device reserve | Verified accounts only | 1 | 4, used only when the normal quota cannot serve the request now |
| Canonical registration | The mailbox's canonical address | 1 | 2 |
| Alias registration | All other forms of the address, combined | 1 per address | 2 |
| Account-exists notice | The mailbox | 1 | 1 |

- **The categories are independent.** Using up one never reduces another, so registration requests for aliases cannot delay the recovery of a verified account or the registration of the canonical address.
- **A new request never changes or cancels a live link.** This replaces "a new token supersedes the live one" for requests; completing a reset or creating a password still ends the account's other links.
- **Reset link:** 30 minutes, at most **one resend** of the same link with the same expiry. A request while a link is live sends nothing if an email for it is still unsent, if the link already has two emails, if the last one finished less than 10 minutes ago, or if less than 10 minutes remain.
- **Verification link:** 24 hours; the same link is sent again, at least one hour later and within the quota, so normally at most once.
- **Pending accounts:** a reset request for an account that was never verified is treated as a verification request. It uses the registration quota and sends the account's verification link: the live one if there is one, otherwise a new one. It never sends a reset link.
- **Refused registrations leave nothing behind:** if the quota refuses, the worker creates no account and no link. At most 14 pending alias accounts can therefore be created for a mailbox in seven days, after which unverified accounts are purged (O20).
- **Why at most 16:** two per hour puts the sixth email at least two hours after the first, and each later one needs a further two hours, so a 17th falls outside the 24-hour window.
- A slot is used when the email is queued and is never given back. The checks and the queueing share one transaction under a lock on the mailbox's quota row.

**Accepted trade-offs:** if both canonical registration emails are lost, the next can be up to 24 hours away. Two alias requests a day are enough to block further alias registrations for that mailbox; the canonical address stays available. Because an address outside Gmail is its own canonical address, it also gets two verification emails per 24 hours.

##### Recipient alias normalisation

Known aliases of one mailbox share its quotas. The rule is specific to each provider. The first version supports Gmail only:

1. It applies only when the domain is `gmail.com` or `googlemail.com` (Google documents them as the same mailbox).
2. In the lower-cased local part, remove everything from the first `+`, then remove every dot, and use `gmail.com` as the domain.
3. If the local part is quoted, or nothing would be left, use the address unchanged.

- For every other domain, **plus tags and dots are left alone.** This includes Google Workspace and other custom domains, where dots can distinguish addresses.
- **The canonical address** is the result of the rule: no dots, no plus tag, `gmail.com`. Only that exact form (ignoring case) uses the canonical quota. Dotted, plus-tag and `googlemail.com` forms use the alias quota, because Pebble cannot tell which dotted form its owner prefers and there can be hundreds of them.
- **A neutral hint** is shown to everyone on the registration page, whatever was entered: Gmail users who receive no email can register the address without dots or a plus tag, and must then sign in with exactly that address. It says nothing about any account.
- The result is used only to compute the mailbox hash. It is never stored, shown or logged, never used for sign-in or lookup, and never the address an email is sent to.
- **Accounts are never merged and stored addresses never change.** Each alias remains its own account, with its own password budgets.
- The rule has a version number. Changing it, or adding a provider, uses the same two-hash transition as key rotation, so that quotas are not reset.

##### Fair recovery between accounts that share a mailbox

- **One durable turn per account.** When a recovery request of a verified account cannot be served because of the quota or the waiting-email limit, the worker records a turn for the account. It is not lost, refused or expired after 24 hours. Further requests for the same account do not add turns.
- **Order:** each free slot goes to the waiting account that was served longest ago; an account never served comes first, then the oldest request. A resend counts as a turn.
- **A turn ends** when the provider has accepted, or may have accepted, the account's recovery email, when the account completes a reset, or when it is disabled or deleted. If the email expires unsent, for example during an outage, the turn goes back to waiting with its original time.
- The link is created only when the turn is served, so waiting does not shorten its 30 minutes. The email says when the request was made.
- The remembered-device reserve does not wait for a turn.

**Any number of accounts.** After the first six emails, a slot becomes free every two hours. With *V* verified accounts all requesting constantly, each is served at least every 2 × *V* hours, and the longest time without a usable link is **120 × *V* − 20 minutes**:

| Verified accounts | 1 | 2 | 3 | 4 | 5 | 8 | 12 | 20 |
|---|---|---|---|---|---|---|---|---|
| Longest wait (minutes) | 100 | 220 | 340 | 460 | 580 | 940 | 1,420 | 2,380 |

- These figures assume that the provider accepts each email and none is lost. A lost email costs a further turn. From 13 accounts on, a turn can take longer than a day.
- **There is no cap on the verified accounts of a mailbox, so the recovery wait has no upper limit.** Each verified account adds up to two hours. The registration quotas limit only how fast the number grows (two alias accounts per 24 hours, and the canonical address once), not how large it becomes.
- **Who can add to it:** anyone who can open the mailbox, not only its legitimate owner. That includes the other users of a shared mailbox and someone with compromised access to it. Someone without access cannot verify accounts there, but can request recovery for verified accounts whose addresses they know, and so keep those accounts' turns in use.
- **Availability trade-off:** accounts added in this way keep slowing recovery for every account of the mailbox, even after the access has ended, until they are deleted or disabled. The remembered-device reserve helps only in part: its four emails a day are shared by the mailbox, and another account's remembered device can use them. Someone with access to the mailbox can also use the recovery links themselves, which is the more serious problem and one that no quota solves.
- **Why no cap is set:** it would have to refuse a legitimate registration without explaining why, since the public answer is the same for every address, and nothing yet supports a particular number. Rotation still guarantees every account its turn, however long the queue.
- A remembered device can still get a link from the reserve, up to four times a day for the mailbox.

#### Notification events and handoffs (approved design, not implemented)

A **logical event** is something Pebble has to tell the recipient. A **handoff** is one attempt to give an email to the provider. A **delivery** is what reaches the inbox; Pebble can neither count nor guarantee it.

| Category, per mailbox and rolling 24 hours | Logical events, at most | Possibly accepted handoffs, at most |
|---|---|---|
| Recovery | 20 (16 normal and 4 reserve) | 20 |
| Canonical registration | 2 | 2 |
| Alias registration | 2 | 2 |
| Account exists | 1 | 1 |
| Signed-in password changes | 20 per account | 20 security digests, shared by both kinds of event |
| Completed resets | 21 with one account, 22 with two, 23 with three or more | (included above) |
| **Total, one verified account** | **66** | **45** |

- **66 is a conservative upper bound, not a proven maximum.** Paper schedules have reached 65; the actual maximum is unknown until exhaustive tests against a reference model establish it. With two verified accounts the bound is 87 events, with three 108, and each further account adds 20. **The limit of 45 handoffs does not grow with the number of accounts.**
- A handoff that was accepted or whose outcome is ambiguous uses a slot, repeats included. A definite failure gives its slot back. The slot is reserved in the transaction that records the start of the handoff. Categories have separate slots, so digests cannot delay a recovery email.
- **Neither total is a maximum for deliveries.** Mail systems can lose or duplicate a message after accepting it.

##### Security digest

All password events of a mailbox are reported in one digest email. This is a condition of the approval of 45 handoffs:

1. Each signed-in change and each completed reset stores its own event, in the same transaction as the password. First-time password creation stores none.
2. A mailbox has at most one waiting digest. When its handoff starts, it takes **every** event not yet reported, with no maximum, whichever of the mailbox's accounts it belongs to. If that would exceed the provider's message size, it takes the oldest events that fit and the rest wait.
3. Events are marked reported only when the provider accepts the handoff that listed them. An event stored after a handoff started waits for the next one.
4. With no slot free, events wait for one. Any single accepted handoff can report everything stored before it, so 20 are enough for any number of events and accounts.
5. Unreported events are never dropped by a retry limit, a full quota or maintenance. They are deleted only with their account, or under the retention policy after an operator has closed them as undelivered (point 6).
6. **Cleanup:** the reference from an event to its digest email is cleared when that email is deleted, so deleting the email never deletes an event. Maintenance keeps an `uncertain` or permanently failed digest while any event it contained is neither reported nor closed by an operator. The kept record is minimal (no message text, address or link), and it stops the same notification from being generated again. It is purged seven days after the last of those events was reported or closed. Other finished emails are purged after seven days.
   - **Operator resolution** is explicit and recorded. An operator either requeues the events, which stay unreported until the provider accepts a new digest, or closes them as undelivered. Closed events are left out of every later digest unless an operator explicitly requeues them. Neither action marks an event as reported; only an accepted handoff does.
7. **Account deletion is separate:** deleting an account deletes its own events. If it was the recipient of a digest, that email goes with it, and the other accounts' events stay unreported until a new digest reports them.

**Contents:** one section per account with its masked identifier, and for each event its kind (password changed, or password reset completed) and its time in UTC. **Nothing else:** no token, link, full address of another account, account ID, IP address, device, session, attempt count or financial data. The template can receive only these three fields, and the outbox refuses a digest row that refers to a token, so one account's digest cannot carry another account's tokens. The email is sent to the stored address of the account with the oldest unreported event; accounts are not merged.

**What a digest does reveal:** that the same mailbox holds other Pebble accounts, their masked addresses and when their passwords changed. This is accepted, because each of those accounts was verified through that mailbox.

**Masked identifier:** computed from the stored address when the digest is written, and never stored.

- In the local part, each part between dots is replaced by its first character and `***`; a plus tag becomes `+`, its first character and `***`. The number of asterisks is always three, so lengths are not shown. A quoted local part becomes `***`.
- The domain is shown in full.
- If two accounts in the same digest would look the same, `(1)`, `(2)` and so on are added in order of account creation.

| Stored address | Shown as |
|---|---|
| `johnsmith@gmail.com` | `j***@gmail.com` |
| `john.smith@gmail.com` | `j***.s***@gmail.com` |
| `johnsmith+work@gmail.com` | `j***+w***@gmail.com` |

#### Delivery states (approved design, not implemented)

| From | Event | To |
|---|---|---|
| Queued | Claimed by the worker | Sending |
| Sending | Crash before the handoff marker is committed | Queued |
| Sending | Definite temporary failure | Queued, with a delay; the marker is cleared |
| Sending | Accepted by the provider | Accepted |
| Sending | Definite permanent failure | Failed |
| Sending | Timeout or lost connection once the whole message may have been sent, or crash after the marker | Ambiguous |
| Queued | Link expired, used or cancelled, or attempts used up | Failed |

- The handoff marker is committed immediately before the provider is contacted, and only by the worker that still holds the claim. A late confirmation of the same handoff may change Ambiguous to Accepted.
- A connection that fails before the whole message has been sent is a definite temporary failure, because the provider cannot have accepted it. (The current code does not make this distinction.)
- A **retry** repeats the same email after a definite failure. A **resend** is a new email with the same link and uses a quota slot.
- **Exactly-once delivery is not possible** in any category.

##### Retry and expiry

| | Recovery | Registration, account exists | Security digest |
|---|---|---|---|
| Delay after definite failures | 30 seconds, doubling to at most 5 minutes | 30 seconds, doubling to at most 1 hour | 30 seconds, doubling to at most 1 hour |
| Attempts | 8 | 30 | No final stop: at most 54 in the first 24 hours and 48 in any later 24 hours |
| Expires | With its link, 30 minutes | With its link, or 24 hours for account-exists | **Never while events are unreported** |
| After an ambiguous outcome | Never retried automatically | Never retried automatically | At most three possibly accepted handoffs, then one more after the provider accepts any other email |
| Operator alert stored | No | No | After 72 hours without success, or at once after a permanent failure or the last ambiguous attempt |

- **Jitter:** each actual delay is chosen at random between half of the listed delay and all of it. A new event joins the waiting digest and does not shorten its delay.
- **The 72-hour alert does not stop the retries** after definite temporary failures.
- After a permanent failure, or once the ambiguous attempts are used, automatic retries pause so that they neither repeat a refused email nor create unlimited duplicates. A permanently failed digest is never retried automatically; an ambiguous one only as listed above. The events stay unreported. Only a genuinely new event or an operator's requeue starts a new digest; a timer, a restart, cleanup or the deletion of an account never generates a replacement. The new digest takes every outstanding event of the mailbox, those of the earlier digest included, and must contain the event that started it. The earlier digest is then **superseded**: any automatic repeats it had left end, and it is never sent again.
- All repeats of one digest use the same `Message-ID` and count towards the 20 handoffs. A digest whose contents grew is a new message.
- **The alert is a stored record.** Stage 2 writes it to the database in the same transaction as the state it reports, so a crash or restart cannot lose it. It holds no address, token or link. It is not an email to the mailbox, so it counts towards neither the waiting emails nor the handoffs.
- **A stored alert is not a working alert.** Nobody is notified until Stage 6 adds logging and notification. **Digest delivery and its retry policy stay disabled in production until Stage 6 has verified that alerts really reach an operator** ([release requirements](#stages-and-separate-release-requirements)). Until then, events are stored and wait. This gate applies to production only, not to Stage 2 work, private CI or staging tests.
- **Configuration:** `SECURITY_DIGEST_DELIVERY_ENABLED` is off unless it is set explicitly. An unknown environment refuses to start, so it sends no mail. CI uses isolated test email infrastructure only. Staging may turn delivery on. This switch controls digests only; production's other emails are not affected by it.
- **Staging recipient allowlist:** in staging, every outgoing email of any kind, operator notifications included, may go only to an allowlisted test address. One central check enforces this immediately before the provider is contacted, and staging does not start with email configured but no allowlist. A refused email is a definite permanent failure: the provider is not contacted, no handoff slot stays used and nothing is retried. A refused recovery email also ends its turn, and the events of a refused digest stay unreported. Production does not use the allowlist.
- **Staging and production never share** database credentials, quota keys, provider credentials or encryption secrets.

##### Waiting emails for one mailbox

| Category | Waiting emails, at most |
|---|---|
| Recovery | 3, at most one per account |
| Canonical registration | 1 |
| Alias registration | 2, at most one per address |
| Account exists | 1 |
| Security digest | 1 |
| **Total** | **8** |

- **The maximum is exactly eight: 3 + 1 + 2 + 1 + 1.** It is reached only when at least three verified accounts share the mailbox and the canonical address is still pending. With two verified accounts the maximum is seven, with one it is six. An email counts while it is queued or being sent; once its link or lifetime has ended it is never sent and no longer counts.
- **This limits waiting email records only.** It does not limit stored security events, which have no maximum, or outstanding recovery turns, of which there is at most one per verified account. Neither is discarded because the limit is reached.
- It holds after an outage of any length: links and account-exists notices expire, and a digest gathers all events. At most three recovery emails can wait because at most three can be queued in an hour (two normal and one reserve) and each expires within 30 minutes. Further recovery requests wait as turns, not as emails.
- Requests made during an outage still use quota slots, so a new recovery link can take up to about two further hours after it, or longer when accounts share the mailbox.
- **Priority:** recovery, canonical registration, security digest, alias registration, account exists. Each worker batch of five first takes the oldest due email of every category and then fills the remaining places in that order, so no category is starved.

#### Address-key rotation (approved design, not implemented)

Mailbox quotas and address-based counters depend on a keyed hash, so replacing the key at once would reset them. Each row therefore records a non-secret key number and, for mailboxes, the normalisation version. The link between an account and its mailbox hash is stored for both keys during the change.

1. **Add** the new key to every instance; writes still use the old one.
2. **Switch** writes to the new key. Every check locks the rows for both keys in a fixed order and applies the limit to their combined entries.
3. **Wait** at least 48 hours, longer than any window.
4. **Remove** the old key once no unexpired row uses it.

The application refuses to start if an unexpired row uses a key it does not have. Both hashes are computed for every address, whether or not it has an account. A leaked key is replaced with the same steps. IP identifiers in security events change with the key, so the time of the switch is recorded.

#### Ingress (approved design, not implemented; unproven)

Per-IP limits need a client address that callers cannot choose. Neither `X-Forwarded-For` nor a direct connection to Render provides one, so the API is placed behind Pebble's own Cloudflare zone.

**Approved path, the only origin allowed:** one proxied `CNAME` from `api.<domain>` to Pebble's named Render service; host header and SNI `api.<domain>`; port 443; encryption mode Full (strict); plain HTTP blocked at the edge; the service's `onrender.com` hostname disabled.

**Trusted headers.** Two Request Header Transform Rules, the last ones in their phase and the only ones that touch `X-Pebble-*`:

| Order | Applies when | Action |
|---|---|---|
| 1 | Host is the API **and** `cf.worker.upstream_zone` is empty | Set `X-Pebble-Client-IP` from `ip.src` and `X-Pebble-Edge-Auth` to a long random secret, replacing anything the caller sent |
| 2 | Host is the API **and** `cf.worker.upstream_zone` is **not** empty | **Remove both headers** |

**The application** requires exactly one `X-Pebble-Edge-Auth`, compared in constant time, and then exactly one valid `X-Pebble-Client-IP`. Otherwise it refuses the request before any account work. It ignores every other address header, and uvicorn keeps `--no-proxy-headers`. The secret exists only in the Cloudflare rule and the API's settings, is never logged, and has two accepted values during rotation. Only `GET /health` is exempt; it returns `{"status":"ok"}` and nothing else.

**Worker requests.** A WAF custom rule also blocks every request to the API for which `cf.worker.upstream_zone` is not empty. **WAF blocking alone is not sufficient proof.** Cloudflare's documentation treats two cases differently: with `global_fetch_strictly_public`, a Worker's request to its own zone passes through the WAF; without it, the request goes straight to the origin and skips Cloudflare's security settings. The transform rules must therefore withhold the trusted headers on their own, and this must be shown with a **deployed** Worker, because the flag has no effect in local development. `CF-Worker` and `CF-Connecting-IP` are not used as evidence.

For a regional hostname, `cf.worker.upstream_zone` is empty for Workers in other zones, so both controls would miss them. The API hostname is not a regional hostname and must not become one without a new review.

**Every rule phase is covered.** Origin Rules run before the header rules, so an unapproved one could send the secret to another server.

| Phase or feature | Policy on the API hostname |
|---|---|
| Redirects (single and bulk), URL Rewrite Rules, Configuration Rules, **Origin Rules**, Managed Transforms, Page Rules | Prohibited |
| URL normalisation | Default setting |
| WAF custom rules | The Worker block and the plain-HTTP block; no Skip rule |
| Rate limiting, managed rules, Access | Only as in the approved configuration |
| Request Header Transform Rules | The two rules above |
| Cache Rules | Bypass cache only |
| Snippets, Cloud Connector, Worker routes and custom domains, Load Balancing, regional hostnames | Prohibited |
| Logging | Must not record the secret header |

A rule can match the API without naming it, so every rule in the zone is reviewed.

**Change control and monitoring.** Changes are made only through reviewed configuration, by very few people with multi-factor authentication. A read-only job compares DNS, encryption, every rule phase, Workers and logging with the approved configuration at least every five minutes and after each deployment, and raises an alert if it stops reporting. Monitoring detects; it cannot prevent a leak that happens between two checks. Any unapproved change to routing, encryption, Workers, Snippets or logging therefore means rotating the secret immediately. Anyone who can read the zone's rules can read the secret.

**If the proof fails,** per-IP limits do not ship on this hosting. A Cloudflare outage or a broken rule makes the API unavailable; it does not open it.

#### Acceptance criteria (none has been run)

**Ingress, on staging. Release is blocked until all pass:**

- Forged, repeated and differently cased `X-Pebble-*` headers and forged standard address headers never change the recorded address.
- **Deployed Workers:** same zone with `global_fetch_strictly_public` on, same zone with it off, and another zone, each also sending forged `X-Pebble-*` headers. None reaches a protected route. Repeated on a separate test zone **with the WAF rule disabled**, to show that the trusted headers are absent without it.
- Direct requests to Render by either hostname and through its private network are refused; so are missing, wrong and repeated secrets. Secret rotation causes no failed request.
- On the test zone, with a dummy secret, one unapproved change in each phase, in DNS and in encryption raises an alert within five minutes. Stopping the monitor raises one too.
- Plain HTTP never reaches an origin. `/health` returns exactly its fixed body, and similar paths are refused.

**Passwords and devices:**

- Exactly 50, 50 and 20 failures are allowed, and 120 in total, also with 200 parallel attempts on two instances.
- Rotation, expiry, revocation and re-issue never add attempts. Reset and first-time creation clear once, including under simultaneous, repeated and rolled-back completions.
- An attempt racing a reset never tests the new password uncounted. Recovery works with both sign-in budgets used up and five devices remembered.
- Forged, expired, revoked and sixth devices, simultaneous sign-ins and late responses behave as specified. A token alone never signs in.

**Links:**

- After 30 invalid links from one IP address, further invalid ones get `429`, while valid links from it can still be checked and used to create or reset a password, one at a time and simultaneously. Expired and used links are still refused.
- One link accepts exactly 20 submissions an hour from any mix of IP addresses; checks use none.
- Of simultaneous submissions of one link, exactly one succeeds. The others get `400`, each has used a slot, and the IP address's invalid-link count is unchanged.
- A submission refused with `503` because the server is busy leaves the link's allowance as it was, also when others are submitted at the same time. A crash after the reservation leaves the slot used.
- Registration, resend and reset together accept exactly 50 requests an hour from one IP address, in any mix.

**Email:**

- Controlled-clock tests one microsecond before, at and after every limit; exhaustive short sequences against a reference model; property tests with recorded seeds. Random simulation alone is not evidence.
- **Quotas:** the third canonical and the third alias email in 24 hours are refused. 45 handoffs are reached and the 46th waits or is refused. Using up any category leaves every other one unaffected. 50 parallel requests from different aliases on two instances queue exactly the allowed number, and refused registrations create no account or link.
- **Logical events:** never more than the bound of 66 for one verified account (87 for two, 108 for three). The reference model establishes the actual maximum, and the documentation is then corrected to it.
- **Pending accounts:** a reset request sends only the verification link, also when the account becomes verified at the same time.
- **Rotation:** with 1, 2, 3, 4, 5, 12, 13 and 20 verified accounts under constant requests, no wait exceeds 120 × *V* − 20 minutes. With more than three accounts waiting, no turn is lost, duplicated or served twice, also after 24 hours, a restart, an outage and deletion of an account in the queue.
- **Digest:** 41 events of one account, and events of several accounts, are all reported within 20 handoffs, including events stored during a handoff, after ambiguous outcomes and in an oversized digest. Reset still completes after 20 password changes.
- **Digest contents:** only masked identifiers, event kinds and times, checked against every token, link, full address and ID of all accounts in the mailbox. Masks for dots, tags, quoted parts, one-character parts and duplicates are as specified.
- **Outage:** simulated outages of 71, 72 and 73 hours with 1, 2, 3 and 5 verified accounts never leave more than 6, 7, 8 and 8 waiting emails, with recovery turns and unreported events counted separately; they store the operator alert at 72 hours, keep retrying within the listed attempts and lose no event or turn.
- **Digest cleanup:** maintenance never deletes an unreported event, nor an `uncertain` or permanently failed digest that contained one. After cleanup and a restart, the same notification is not generated again. Operator resolution never marks an event as reported. Deleting the recipient's account leaves the other accounts' events unreported; those that were never handed off still get their first digest, and the rest wait for a new event or a requeue.
- **Staging allowlist:** for every kind of email, an address outside the list is never contacted, the email fails once without a retry, and no security event is lost.
- **Operator alert:** exactly one is stored for each digest and cause, it survives a crash and a restart, and it contains no address, token or link. Its delivery is accepted separately, in Stage 6.
- Every state change, with a crash before and after the marker.
- **Aliases:** Gmail plus tags, dots, `googlemail.com` and combinations share one mailbox, and only the exact canonical form uses the canonical quota; the same forms at Workspace and other domains are not combined. Accounts, stored addresses, sign-in and recipients are unchanged.
- Key rotation at every step, with instances on different steps and with deletion and re-registration, allows no extra attempt or email. Removing a key too early prevents startup.

**Regression and load:** all H3 takeover, single-use, uniform-response, timing and migration tests pass. From one IP address, 150 sign-ins in 60 seconds with one in five failing, and 40 registrations in an hour, produce no `429` or `503`.

#### Open items for H2

- The IP limits are provisional.
- The actual maximum of logical events is not established; 66 is an upper bound.
- The number of accounts for each mailbox should be watched without storing addresses; a cap, or a way to remove unwanted accounts, can be reconsidered if real use shows long waits.
- The production email provider (O5) must report temporary, permanent and ambiguous outcomes distinctly enough for the delivery states.

#### Stages and separate release requirements

Each stage needs its own approval.

| Stage | Work | State |
|---|---|---|
| 0 | This documentation | Done |
| 1 | Failing tests that reproduce the findings | **Done:** deliberately red, on a private branch only ([record](#stage-1-record-2026-12-27)) |
| 2 | Links, IP limits for links and email requests, mailbox quotas, recovery turns, security digest, delivery states, stored operator alerts | Not started |
| 3 | Rolling counters, IP limits for sign-in, key rotation | Not started |
| 4 | Remembered devices, the server-verified marker on stored requests, device-token responses | Not started |
| 5 | Full private CI and independent review; F2 can close only after this passes | Not started |
| 6 | The release requirements below, operator alert delivery included | Not started |
| 7 | Application-side ingress verification: the trusted headers and the edge secret | Not started |
| 8 | Staging proof of the ingress on Cloudflare and Render (T6) | Not started |

##### Stage 1 record (2026-12-27)

The tests assert the approved behaviour, so they fail until it is implemented. They reproduce F2 and two related review findings (N1 and N3, not decisions N1 and N3 in [§10](#10-outstanding-technical-decisions)): a stranger's request cancels a link already sent, and people behind one IP address use up shared limits.

| Private CI, commit `c4e77b6`, run 52152444393 | Result |
|---|---|
| New regression tests | **42 fail as expected** |
| New controls, which must pass before and after H2 | 5 pass |
| Existing database and integration tests | All 471 pass |
| Stepwise migration and second test pass | Skipped, because the first pass failed |

- Every failure was checked against the behaviour it reproduces; none is a setup error, a timeout or a `503`.
- Expected to pass after Stage 2: 32. After Stage 3: 7 more. After Stage 4: the last 3.
- **The branch stays red on purpose and must not be merged into the private `main`.** Its draft pull request exists only to run CI. Nothing of it is in the public repository or in this working tree.
- Existing tests that assert the old behaviour change together with the code that replaces it.

##### Release requirements outside H2

Two findings are **not resolved by H2** and must be closed before any release:

- **Worker blocking** (review finding N2, not decision N2 in [§10](#10-outstanding-technical-decisions)): one slow mail or database operation can hold up the single background worker.
- **Security event logging:** no log handler is configured, so authentication security events are not recorded. The same work must deliver the stored operator alerts of the [security digest](#retry-and-expiry) to a person, and prove that it does. Until then, digest delivery and its retry policy stay disabled in production.

## 7. Local development infrastructure

**[Decision]** (implemented in T1, 2026-12-08; Compose project `pebble-local`):

| Service | Defined in | Host binding |
|---|---|---|
| PostgreSQL 17 (direct; migrations, tests as owner) | `compose.yaml` | `127.0.0.1:56432` |
| PgBouncer, transaction pooling (runtime, isolation tests) | `compose.yaml`, config in `infra/local/` | `127.0.0.1:56433` |
| Mailpit SMTP | `compose.yaml` | `127.0.0.1:56434` |
| Mailpit UI | `compose.yaml` | `127.0.0.1:56435` |

- Ports were re-checked immediately before the first start on 2026-12-08 and were free. `npm run db:up` re-checks them every time and refuses to start if one is taken; it never picks other ports. Other local projects use 5432, 5433 and 55321–55326, and the retired Supabase stack uses 56420–56429.
- Images are pinned by release tag and OCI index digest, verified 2026-12-08: `postgres:17.12-bookworm` (Docker Official Image), `edoburu/pgbouncer:v1.26.1-p0` (community image, PgBouncer 1.26.1; it has no Git tag, so its entrypoint was verified byte-identical to source commit `f0b69975ff`), and `axllent/mailpit:v1.34.1` (official). Digests are in `compose.yaml`.
- Bootstrap: the local administrator runs `infra/db/bootstrap-roles.sql` through psql inside the postgres container (socket, `peer` authentication). The file contains no passwords. Passwords are generated with Python's `secrets` module into the Git-ignored `infra/local/.secrets/`, which is restricted to the current user. They are reused across restarts and resets and set with psql's `\password`, so libpq computes the SCRAM-SHA-256 verifier client-side and nothing is hand-rolled. The stored `pebble_backend` verifier is copied byte for byte into PgBouncer's auth file, which lists only `pebble_backend` and is mounted read-only. PgBouncer uses `auth_type = scram-sha-256`, has no `auth_query` and no admin users, and its database entry has no forced `user=`.
- **Host-based authentication:** PostgreSQL uses the repository's `infra/db/pg_hba.conf` (`-c hba_file=…`), not the file in the data volume. The `db` network has a fixed subnet `10.213.88.0/24`, with dynamic addresses limited to `10.213.88.128/25`, and PgBouncer is pinned to `10.213.88.10`. Observed on Docker Desktop: pooled connections reach PostgreSQL from PgBouncer's address, and connections through the published port arrive from the network gateway. The rules are: socket `peer`; `pebble_backend` to `pebble` only from `10.213.88.10/32` (SCRAM); `pebble_backend` from anywhere else `reject`; every other TCP login SCRAM; no replication. A unit test keeps `compose.yaml` and `pg_hba.conf` consistent; a database test shows `pebble_backend` refused on the direct port while `pebble_owner` connects.
- PgBouncer runs in transaction mode with `default_pool_size = 2`, `max_db_connections = 2`, `server_round_robin = 0` (LIFO), `max_prepared_statements = 0`, `query_wait_timeout = 10` s, and an empty `server_reset_query` with `server_reset_query_always = 0`, so there is no `DISCARD ALL`. The small pool makes the isolation tests exercise real server-connection reuse.
- The application reads only a runtime URL (PgBouncer, `pebble_backend`; T2). Alembic alone reads the owner URL (direct PostgreSQL, `pebble_owner`). Settings refuse a runtime URL that does not authenticate as `pebble_backend`.
- The local Supabase stack remains untouched until T4 and does not share ports with this stack.

## 8. Deployment topology

```mermaid
flowchart LR
  A[Android app] -- HTTPS, bearer token --> R[FastAPI on Render]
  W[Browser] -- static assets --> V[Vercel: Vite build]
  W -- HTTPS, session cookie + CSRF --> R
  R -- pooled URL, pebble_backend --> N[(Neon PostgreSQL)]
  M[Alembic release step] -- direct URL, pebble_owner --> N
  P[Operator, bootstrap SQL] -- direct URL, project owner --> N
  R -- HTTPS API --> E[Transactional email provider]
```

- **Web:** static Vite build on Vercel; also serves `/.well-known/assetlinks.json` for App Links and the invitation-acceptance route once a hosted domain exists.
- **Backend:** one FastAPI service on Render with runtime credentials only. Migrations run as a separate release step with `pebble_owner`.
- **Database:** Neon, same region as Render (*open*, O15).
- **Environments:** local, staging, production; separate databases, credentials and email configuration. No production credentials in CI or on developer machines.
- **Cookie and domain topology (O9, decided 2026-12-09: option 1; domain registered in T6):** `vercel.app` and `onrender.com` are public suffixes, so default hostnames make the session cookie third-party. The options were (1) a custom domain with Web and API on subdomains of one registrable domain, **chosen**; and (2) a Vercel rewrite of `/api/*` to Render (one origin, but it affects client-IP rate limiting, §6.7).
- **API ingress (approved design, not implemented; unproven):** requests to `api.<domain>` pass through Pebble's own Cloudflare zone before Render, and the API refuses any request without the zone's authenticated headers ([§6.10](#ingress-approved-design-not-implemented-unproven)). The diagram above shows the topology without it.
- **Render tier:** free instances sleep and have limited memory; Argon2id and cold starts make a paid instance likely (O16).

## 9. A3 archive and reuse assessment

**Archive:** stored outside the repository in a local archive, as the folder `A3-supabase-backend-20261208` and `A3-supabase-backend-20261208.zip`: binary-capable patches, byte-identical copies, `MANIFEST.md` and `SHA256SUMS`. Verified on creation (applies cleanly to `623cba5`, reproduces every file) and re-verified read-only on 2026-12-08 before revision 2 (all 37 checksums match; ZIP CRC and contents match; working-tree A3 files identical to the archive). `backend/.env.local`, caches and virtual environments are excluded. The A3 files were removed from the working tree before T1, after this verification (§13).

| A3 module | Assessment | Notes |
|---|---|---|
| `app/money.py` | **Reuse** | Strings only, no floats, `NUMERIC(19,4)` bounds, Pydantic `Amount` |
| `app/idempotency.py` | **Reuse; adapt** | Canonical JSON and SHA-256 are independent; `insert_or_replay` maps `IntegrityError` on the key constraint inside `session.begin_nested()`; audit insert inside the same savepoint (§5.7) |
| `app/errors.py` | **Reuse** | RFC 9457 problem details |
| `app/config.py` | **Reuse with changes** | Keep prefix, `SecretStr`, no production defaults, runtime-role username check; remove JWT settings; add owner URL (migrations only), cookie, CSRF, HMAC and email settings |
| `app/db/pool.py` | **Replace; extend the checks** | Its role check is **insufficient** (only `rolsuper`/`rolbypassrls`); replace with the full guard in §5.1. `prepare_threshold=None` kept. `DISCARD ALL` reset **dropped**; rollback reset |
| `app/db/request_tx.py` | **Rewrite** | Same transaction-local principle with `pebble.user_id`, via a session event (§5.4) |
| `app/main.py`, `app/api/health.py` | **Adapt** | |
| `app/auth/*`, `app/api/v1/me.py` | **Retire** | Supabase JWT verification |
| `scripts/local_db_setup.py` | **Retire; reuse the idea** | Password generation into an ignored env file |
| `supabase/migrations/20261207200000_app_current_user_id.sql` and test | **Retire** | Replaced by the `SECURITY INVOKER` helper (§5.5) |
| Unit tests for money, idempotency, errors | **Reuse** | Without JWT cases |
| JWT and integration tests | **Retire** | |
| `pyproject.toml`, `uv.lock` | **Rebuild in T1/T2** | Drop PyJWT; add SQLAlchemy, Alembic, psycopg, pytest tooling (T1), argon2-cffi (T3) |

Reuse happens only by re-applying selected archive files in an approved phase, with review.

## 10. Outstanding technical decisions

**Decided 2026-12-08 (no longer open):** O12 (auth tables in `app_auth` without RLS, explicit restricted grants), O13 (§5.10), O14 (§5.3), O18 (§4).

**Decided 2026-12-09 (T2):** O10, synchronous SQLAlchemy on psycopg 3; O11, local pool 2, `max_overflow=0`, timeout 5 s, pre-ping, size configurable per deployment and to be re-sized from Render instances and Neon limits before T6 (§5.4).

**Decided 2026-12-09 (T3, product owner):**
- **O1 sessions:** Web idle 12 h, absolute 7 days; Android idle 30 days, absolute 90 days; idle expiry extended only, never past the absolute limit; `last_seen_at` written at most every 15 minutes by a conditional update; at most 10 active sessions per account, enforced under concurrency; a sign-out-other-sessions operation; no session-listing UI.
- **Email addresses (T3 preflight; confirmed in the B1 review):** the submitted address is normalised to NFC and otherwise stored exactly as submitted (no trimming, lower-casing, IDNA encoding or rewriting of dots, plus-tags or aliases); leading or trailing whitespace and control or format characters are refused, not repaired; `email-validator` validates without DNS checks; uniqueness is case-insensitive through `citext`, and lookups compare with `CAST(:email AS public.citext)`.
- **O2 passwords:** 15 to 128 characters (code points after NFC); any Unicode; NFC applied identically when setting and verifying; nothing trimmed or otherwise changed; no composition rules; paste and password managers allowed; a password equal to the email is refused.
- **O3:** HIBP Pwned Passwords range check at registration, reset and change; five SHA-1 characters sent; strict two-second timeout; fail open when unavailable, refuse when listed; configurable; stubbed in tests.
- **O4:** Argon2id m = 19 MiB, t = 2, p = 1, raised only after measuring on the deployment instance; at most two concurrent hashes per process (deployment capacity is processes × 2); no database connection held while hashing; rehash on sign-in when the stored parameters are weaker; dummy hash for unknown accounts.
- **O5:** SMTP to Mailpit locally and in tests behind a provider abstraction; the production provider is chosen before T6; no broker or external queue. *Amended 2026-12-27 (approved design, not implemented):* delivery states, bounded retries and no automatic retry after an ambiguous outcome, except for security digests ([§6.10](#610-sign-in-throttling-and-account-recovery-h2)).
- **O6:** verification tokens 24 h, reset tokens 30 minutes; a new token supersedes the live one; single use, consumed atomically, expiry by database time. *Amended 2026-12-27 (approved design, not implemented):* lifetimes are unchanged, but a new request no longer supersedes a live link; a reset link may be resent once ([§6.10](#610-sign-in-throttling-and-account-recovery-h2)).
- **O7:** fixed-window database counters on HMAC subjects. Sign-in: email+IP 5 per 15 minutes and 20 per day, email 50 per day, IP 100 per hour; a successful sign-in resets the email+IP counters. Registration: IP 10 per hour, email 3 per hour. Verification resend and reset request: email 3 per hour, IP 20 per hour. Reset completion and verification: IP 30 per hour. Password change: per account. Limits checked and committed before Argon2; `429` with `Retry-After`; no permanent lockout and no server-side sleep; identical for known and unknown emails. Client IPs come only from explicitly trusted proxies (uvicorn `forwarded_allow_ips`); none are trusted locally or in tests; the Render topology is validated in T6. *Amended 2026-12-27 (approved design, not implemented):* these limits are still what the code does; they will be replaced by the budgets, quotas and ingress of [§6.10](#610-sign-in-throttling-and-account-recovery-h2).
- **O8 CSRF:** `SameSite=Strict`; exact Origin allow-list for browser requests (missing, malformed or unknown Origin refused on unsafe requests); `X-CSRF-Token` = HMAC(CSRF key, session-token digest) on every unsafe cookie request, returned at sign-in and by `GET /v1/auth/session` and rotated with the session; `Sec-Fetch-Site` as an additional check, never sufficient alone; Bearer requests have no cookie CSRF; a cookie together with a Bearer header is refused.
- **O9:** custom first-party domain, `app.<domain>` (Vercel) and `api.<domain>` (Render); host-only `__Host-pebble_session` cookie on the API host; exact-origin CORS with credentials, never a wildcard; origins configurable in T3; registration and deployment in T6. *Amended 2026-12-27 (approved design, not implemented; unproven):* the API host is served through Pebble's own Cloudflare zone ([§6.10](#ingress-approved-design-not-implemented-unproven)).
- **Android:** the opaque token is returned once by the Android sign-in route; stored in DataStore with a Keystore-backed AEAD key; excluded from Auto Backup; never logged; cleared on 401 or sign-out; no refresh tokens.
- **O17 (events):** `auth.sign_in.succeeded|failed|rate_limited`, `auth.session.revoked`, `auth.reset.requested|completed`, `auth.verification.completed`, `auth.email.sent|failed`, carrying only an account ID, an HMAC-derived IP identifier and a reason code.
  *Implementation note (B3, awaiting review):* the decided names are kept unchanged. B3 adds `auth.password.changed`, `auth.registration.accepted` and `auth.rate_limited` (rate-limited registration, resend and reset requests), and, for durable intake (D4), `auth.request.accepted`, `auth.request.failed` and `auth.verification.requested`. The intake events carry a request ID and never an IP identifier. Every event's vocabulary is a closed list in `backend/app/auth/events.py`.
- **O19:** change password while signed in is in scope: current password required, policy and breach check, verification outside any connection, atomic update, other sessions revoked, current session kept.
- **O20:** unverified accounts are purged seven days after creation by the maintenance pass, using database time. *Amended 2026-12-27:* an account is kept while it has a live, unexpired verification link, so that a link requested late in the window keeps its 24 hours.
- **N1:** T3 creates only `app_auth` objects; M4 creates `app.profiles`, backfills profiles and adds profile creation to registration. **N2:** email tokens are derived (HMAC of purpose and a random seed with the email-token key); only the seed and SHA-256(token) are stored. **N3:** authentication endpoints use separate short transactions (rate limit; credential read; final state change) with Argon2 outside any connection and never two pooled connections at once; business endpoints keep the T2 model. **N4:** `argon2-cffi`, `httpx` (runtime), `email-validator`; stdlib SMTP. **N5:** three independent keys (above). **N6:** trusted proxies only by explicit configuration (*amended 2026-12-27, approved design, not implemented:* no proxy address is trusted; the client address comes only from the authenticated header of [§6.10](#ingress-approved-design-not-implemented-unproven)). **N7:** forward-only `npm run db:migrate` on the local database is authorised during T3; no reset, down, up or volume change.
- **Corrections (2026-12-09):** (A) the session type comes from separate Web and Android sign-in routes, never from a request field; (B) the final sign-in transaction re-checks the credential version and account state under the account row lock, which password reset and change also take first; (C) the session cap is enforced under the same lock; (D) no cascade from `app_auth` may reach `app`; (E) timing parity is measured in bands, without artificial sleeps, and existing-account notifications are rate-limited.

**O21 waived for T2 [Decision, 2026-12-09]:** the product owner explicitly waived the Neon verification spike as a precondition of T2, because T2 uses only the local stack. It stays **mandatory before any hosted runtime and before T6**. No Neon resource was created.

The table below is the original list. For every decided row, the decisions above replace its recommendation (for example, O8 is `SameSite=Strict` and O7 has no progressive delay). What remains:

- **Open decisions:** O15, O16 and O21.
- **Decided, with work left for T6:** O4 (measure Argon2id on the deployment instance before raising its parameters), O5 (choose the production email provider), O7 (prove the ingress and the client address on staging, [§6.10](#ingress-approved-design-not-implemented-unproven)), O9 (register and deploy the domain and its Cloudflare zone), O11 (re-size the runtime pool from Render instances and Neon limits) and O17 (production logging and error reporting).

| # | Decision | Recommendation for review | Blocks |
|---|---|---|---|
| O1 | Session lifetimes (idle, absolute, per client), renewal, `last_seen` write frequency | Shorter idle timeout on Web than Android; absolute cap on both; throttle `last_seen` writes | T3 |
| O2 | Password policy | Length-based, no composition rules (NIST SP 800-63B); bounded maximum length | T3 |
| O3 | Breached-password checking | k-anonymity range query at registration and reset, or none in the MVP | T3 |
| O4 | Argon2id parameters | Current OWASP guidance, measured on the chosen Render instance | T3 |
| O5 | Transactional email provider | Deliverability, data handling, HTTPS API; SPF, DKIM, DMARC | T3 staging, launch |
| O6 | Verification and reset token lifetimes | Short for reset, longer for verification | T3 |
| O7 | Rate-limit thresholds, lockout versus delay, trusted proxies | Progressive delay; decide with O9 | T3 |
| O8 | CSRF mechanism and `SameSite` | Origin/Fetch-Metadata plus per-session header token; `SameSite=Lax` | T3 |
| O9 | Cookie and domain topology | Custom domain (also serves App Links) | Web sign-in, T6 |
| O15 | Neon plan, region, branching for CI/previews, scale-to-zero, PITR retention | Same region as Render; verify PITR before relying on it | T6 |
| O16 | Render tier and region | Paid instance for staging and production | T6 |
| O17 | Logging, error reporting, authentication security-event logging | Structured logs without tokens, emails or amounts | T3 (events), T6 |
| O19 | "Change password while signed in" in MVP scope | Include; revoke other sessions | T3 |
| O20 | Unverified-account purge window | Short window, documented | T3 |
| O21 | Neon verification spike (role creation by `neondb_owner`, no automatic memberships, extension creation, timeout behaviour through the pooler, PITR, and whether `pebble_backend` can be kept off the direct endpoint). **Waived for T2 on 2026-12-09; mandatory before any hosted runtime** | Throwaway project, no production data | Any hosted runtime, T6 |

**Still open from earlier decisions (unchanged):** default category list; default wallet names; ownership transfer and member removal in an archived space (M8); wallet `opening_date` semantics (M5); monthly budget model (M6); goal adjustments (M6); hosted domain (linked to O9); Web family-overview entry route; legal and privacy-policy review.

## 11. Security and operational risks

| Risk | Impact | Mitigation |
|---|---|---|
| Owning authentication | Password storage, enumeration, brute force and reset flows become Pebble's responsibility | §6, T3 security test suite, OWASP ASVS authentication and session chapters |
| Runtime role privileged through a role membership | RLS bypassed via `SET ROLE` or inherited privileges | Roles created by reviewed SQL; zero-membership guard at startup and in tests (§5.1) |
| Identity leaking between pooled requests | Cross-user data exposure | Transaction-local identity only; PgBouncer isolation tests after commit, rollback, exception, reuse |
| Runtime role bypassing the pooler | Pooled-path guarantees tested only through PgBouncer; extra direct connections | Locally, `pg_hba.conf` admits `pebble_backend` only from PgBouncer (§7, tested); hosted equivalent in O21 |
| SQL injection or compromised backend | RLS identity can be forged | Parameterised queries only; RLS documented as defence against bugs, not compromise (§5.5) |
| `SECURITY DEFINER` misuse | Privilege escalation | Narrow helpers only, empty `search_path`, fully qualified names, no dynamic SQL, no `PUBLIC` execute (§5.6) |
| Function `EXECUTE` and type `USAGE` defaulting to `PUBLIC` | Unintended callable functions or usable types | Global default-privilege revocations, run by `pebble_owner` before any function or type is created (§5.2); catalog tests |
| Web and API cross-site | Web sign-in fails or CSRF protection weakened | One custom domain for Web and API (O9, decided 2026-12-09; registered in T6); never use `localStorage` |
| Stale timeouts on pooled connections | New limits not applied | Recycle pool after changes; T1 test (§5.8) |
| Sign-in and recovery limits per email address can be used up by others (F2, open) | The owner cannot sign in or recover the account; release blocker | Approved design, not implemented: [§6.10](#610-sign-in-throttling-and-account-recovery-h2) |
| Many verified accounts in one mailbox, for example a shared or compromised one | Recovery wait grows without an upper limit | Accepted trade-off in an approved design, not implemented: fair turns, no cap, number of accounts watched ([§6.10](#fair-recovery-between-accounts-that-share-a-mailbox)) |
| Ingress controls bypassed or weakened (design unproven) | Forged client addresses; per-IP limits ineffective; leaked edge secret | Authenticated headers withheld from Worker requests, prohibited features, monitoring; staging proof before release, otherwise no per-IP limits ([§6.10](#ingress-approved-design-not-implemented-unproven)) |
| Password-guessing policy departs from NIST SP 800-63B-4 | Guessing continues at a limited rate instead of the password being disabled | Deliberate: 120 checks per account per day at most (approved design, not implemented), length and breach checks (O2, O3); no compliance claim |
| Email deliverability and timing | Blocked sign-up; enumeration through timing | Provider with domain authentication; outbox (§6.6) |
| Floating-point money | Wrong balances | `Numeric(19,4)`, `Amount` models, JSON-number test (§5.4) |
| Neon cold starts and pool limits | Latency; connection exhaustion | Small runtime pool; O15/O16 |
| Supabase stack and A3 files still present | Accidental use or commit | Frozen; `supabase:*` script names; §13 inventory; T4 |

## 12. Phased implementation plan

Each phase needs explicit approval to start. The M4 identity and space foundation begins after T3. Re-estimate the roadmap after T3.

| Phase | Work | Exit criteria |
|---|---|---|
| **T0 — Preserve and document** | A3 archive; transition record (revisions 1 and 2); documentation reconciliation | Archive verified; documents consistent; product-owner review |
| **T1 — Local database, Alembic baseline and minimal CI** | See [T1 entry and exit criteria](#t1-entry-and-exit-criteria). **Accepted; merged through PR #9 on 2026-12-09** ([status](#t1-status-2026-12-08)) | See below |
| **T2 — Backend skeleton on SQLAlchemy** | Re-apply reviewed A3 modules; engine with the §5.1 guard; session lifecycle (§5.4); health endpoint; money JSON test. **Accepted; merged through PR #10 on 2026-12-09** ([status](#t2-status-2026-12-09)) | Unit and integration tests pass in CI; startup refuses a non-compliant role; no PyJWT |
| **T3 — First-party authentication** | Requires O1–O8, O17 (events), O19, O20 (**decided 2026-12-09**, §10). **Signed off locally on 2026-12-30 ([sign-off](#t3-local-sign-off-2026-12-30)); not pushed or merged. H2 (sign-in throttling and recovery) is a [release requirement](#release-requirements-carried-out-of-t3), not part of T3** ([status](#t3-status-2026-12-09)). `app_auth` schema objects, registration, verification, sign-in, sign-out, reset, rate limits, outbox; Mailpit locally | Security suite passes: generic responses, timing parity, fixation, transport binding, single-use tokens, reset revokes sessions, CSRF incl. login, rate limits before hashing; no plaintext token or password in database or logs |
| **T4 — Supabase retirement** | Separate review and approval: remove `supabase/`, the Supabase CLI dependency and `supabase:*` scripts, `package-lock.json` entries, obsolete `.gitignore` entries; stop the old containers and decide on their volumes; delete `backend/.env.local` (retired local credentials) | §13 shows no remaining active reference; CI green on the Compose stack only |
| **T5 — CI expansion** | Add contract tests, secrets scanning, Web and Android jobs as those projects appear | Full CI green on every pull request |
| **T6 — Client scaffolds and hosting** | Empty Vite/React/TypeScript project; empty Android project; staging on Neon, Render, Vercel after O15, O16, O21 and the T6 parts of O4, O5, O7, O9, O11 and O17 ([§10](#10-outstanding-technical-decisions)) | Staging health endpoint; Web build deploys; migrations applied only by the release step; ingress acceptance passed ([§6.10](#acceptance-criteria-none-has-been-run)) |
| **M4 foundation** | Identity and spaces schema, memberships, invitations, RLS policies and helpers, audit foundation ([implementation sequence](technical-decisions.md#implementation-sequence)) | Cross-space isolation tests (database and `tests/isolation/`) pass; vertical slice sign-up → personal space → family → invitation → accept with verified email |

### T1 entry and exit criteria

**Entry (all required):**
1. This revision reviewed and committed with product-owner approval.
2. A decision on the A3 working-tree files (they occupy `backend/pyproject.toml`, `backend/uv.lock`, `backend/tests/` and modify `package.json`), taken after a fresh archive checksum check.
3. Approval to add T1 dependencies (SQLAlchemy, Alembic, psycopg, pytest, ruff, mypy) and to rename the Supabase npm scripts to `supabase:*`.
4. Ports 56432–56435 re-checked and free; Docker available.

**Exit:**
1. `npm run db:up` (or the approved name) starts PostgreSQL 17, PgBouncer (transaction mode) and Mailpit, bound to `127.0.0.1` on the approved ports; no credentials committed.
2. `infra/db/bootstrap-roles.sql` creates `pebble_owner` and `pebble_backend` with the §5.1 attributes, the three schemas owned by `pebble_owner`, and the §5.8 runtime defaults.
3. Alembic (direct URL, `pebble_owner`, version table in `pebble_migrations`) builds the baseline from an empty database; a stepwise upgrade passes; every `downgrade()` raises `NotImplementedError`; every revision sets `lock_timeout`.
4. Baseline: `citext` present (created by the bootstrap); `REVOKE ALL` on the schemas from `PUBLIC`; global default-privilege revocations for `pebble_owner` (`EXECUTE` on functions and `USAGE` on types from `PUBLIC`, §5.2), executed by the first revision as `pebble_owner`; `USAGE` on `app` and `app_auth` for `pebble_backend`; `app.current_user_id()` as specified in §5.5.
5. pytest database suite (`backend/tests/database/`) passes, connecting as the real roles: the §5.1 guard table; owner attributes and memberships; global default-privilege entries for `pebble_owner` functions and types without `PUBLIC`; no function executable and no type usable by `PUBLIC`; every function has a fixed `search_path`; helper behaviour (absent, empty, valid, invalid); identity isolation through PgBouncer after commit, rollback, exception and connection reuse; runtime timeouts in effect on new pooled server connections.
6. Minimal CI on every pull request: formatting check, ruff, strict mypy, pytest unit tests, database tests through PgBouncer, Alembic upgrade checks against a fresh PostgreSQL database. No production credentials or cloud resources.
7. `docs/CONTRIBUTING.md` and `tests/README.md` describe the new local workflow; §13 updated.
8. Supabase directory, dependency, containers, volumes and `backend/.env.local` untouched.

### T1 status (2026-12-08)

**Accepted 2026-12-09.** Merged into `main` through PR #9 with merge commit `95679b0` after green GitHub CI runs 48144475803 (PR) and 48235793742 (`main`). The record below is kept as written during implementation.

| Exit criterion | Result |
|---|---|
| 1. Stack | `npm run db:up` starts `pebble-local` (PostgreSQL 17.12, PgBouncer 1.26.1, Mailpit 1.34.1), all healthy and bound to `127.0.0.1` on ports 56432–56435. No credentials are committed |
| 2. Bootstrap | Roles, attributes, zero memberships, three schemas owned by `pebble_owner`, `citext` in `public`, §5.8 timeouts. Re-runs are idempotent |
| 3. Alembic | Baseline built from an empty database. A stepwise upgrade also ran on a freshly reset volume. The downgrade raises, and `lock_timeout` is set first (unit-tested) |
| 4. Baseline | Schema `REVOKE ALL … FROM PUBLIC`, global default-privilege revocations run as `pebble_owner`, `USAGE` on `app` and `app_auth` for `pebble_backend`, and `app.current_user_id()` per §5.5 |
| 5. Database suite | Passed (`backend/tests/database/`, real logins, runtime through PgBouncer), including a negative control showing that a session-level setting *would* leak across the pool |
| 6. CI | `.github/workflows/ci.yml` written and reviewed locally, with every step reproduced locally. **Not yet run on GitHub:** it runs once the branch is pushed or a pull request is opened, which needs separate approval. The Linux-only file-permission path is exercised there for the first time |
| 7. Documentation | `docs/CONTRIBUTING.md`, `tests/README.md` and §13 updated |
| 8. Supabase untouched | Supabase directory, dependency declaration, containers, volumes and `backend/.env.local` unchanged |

Additional T1 hardening, adopted on 2026-12-08: the bootstrap revokes **all** database privileges from `PUBLIC`, including `TEMPORARY`, and grants only `CONNECT` to the two application roles (§5.1; previously deferred in §14). Inside the container, socket connections use `peer`. Every TCP connection uses SCRAM-SHA-256, and `pebble_backend` is rejected everywhere except from PgBouncer (§7).

**Correction pass after the independent T1 audit (2026-12-08):**
- `db:reset` now validates the complete volume inventory before stopping the stack and again before removing anything. It refuses on any unexpected volume or failed inspection, and treats end of input at the prompt as a refusal. Mocked unit tests check command order and that nothing is deleted.
- `pebble_backend` can no longer log in on the direct port. This was verified in a separate, throwaway Compose project (`pebble-hbatest`, other ports) built from this `compose.yaml`: bootstrap, Alembic from empty and the full database suite passed, then the project was removed. The persistent `pebble-local` stack was then recreated with `npm run db:down` and `npm run db:up`. This was not a reset: the same data volume, cluster, roles, credentials and revision were kept, and no bootstrap was needed. `npm run db:check` passed there (72 tests): `pebble_backend` is accepted through PgBouncer and refused on port 56432 with a `pg_hba.conf` rejection, while `pebble_owner` still connects directly.
- Documentation status corrected in README, `backend/README.md`, `supabase/README.md`, the system architecture, CONTRIBUTING and `tests/README.md`.

**First GitHub CI run (PR #9, run 48133315093, 2026-12-08):** the quality job passed (lint, strict mypy, 38 unit tests). In the database job, startup, bootstrap, Alembic from empty and the database suite passed (72 tests). The step "Reset this job's database to empty" then failed: `required loopback port(s) already in use: 56433 (pgbouncer)`. The stepwise upgrade and the second suite were skipped, and cleanup passed.

**Follow-up correction (2026-12-08):**
- **Cause, reproduced on Linux.** Running the CI job's commands in a disposable Docker-in-Docker environment reproduced the identical error. After the stack stopped, nothing listened on 56433. The only sockets left on it were `TIME_WAIT` connections owning that port, from connections closed on the server side during the suite. The port check's plain `bind()` failed on them with `EADDRINUSE`, while a bind with `SO_REUSEADDR`, as Docker uses, succeeded. A socket-level reproduction gave the same result. It also showed that a listener (on `127.0.0.1` or `0.0.0.0`, with or without `SO_REUSEADDR`) and a bound socket are still reported as taken with `SO_REUSEADDR`.
- **Second defect found.** In the T1 order, `db:reset` removed the data volume *before* checking ports, so this refusal came after the data was already deleted. The reproduction confirmed it.
- **Fix.** The port check now binds with `SO_REUSEADDR` on Linux and macOS, and keeps `SO_EXCLUSIVEADDRUSE` on Windows. `SO_REUSEPORT` is not used. Only "address in use" and "permission denied" count as taken; any other socket error stops the command. `db:reset` now checks ports after stopping the stack and before revalidating and removing the volume, so a port that is still taken leaves the data in place ([Resetting](../CONTRIBUTING.md#resetting-the-local-database)).
- **Verified.** The unit suite passes on Windows and Linux; on Linux it includes a real `TIME_WAIT` regression test. In the disposable Linux environment, the full CI sequence passed with the fix: bootstrap, Alembic from empty, the suite, a reset, the stepwise upgrade and the suite again. A reset with 56433 really occupied was refused and kept the volume; `db:check` then passed on the old data. `db:check` also passed on the persistent `pebble-local` stack (72 tests, no reset).

T1 is complete only after review **and** a green CI run on GitHub. RLS *policy* tests start with the M4 foundation, because T1 creates no tables.

### T2 status (2026-12-09)

**Accepted 2026-12-09.** Merged into `main` through PR #10 with merge commit `f90c1d6` after green GitHub CI runs 48261441703 (PR) and 48262952369 (`main`). The record below is kept as written during implementation.

Implemented on branch `t2/backend-foundation` from `main` at `95679b0`. **Uncommitted; awaiting product-owner review, then a GitHub CI run.** T2 is not complete until that review and a green CI run. Checked locally on Windows 11 with Docker Desktop against the persistent `pebble-local` stack, using read-only and rolled-back statements only. No Alembic revision and no table was added.

| Workstream | Delivered |
|---|---|
| B1 Configuration and database | `app/config.py` (only `PEBBLE_*` environment variables, no dotenv file, one runtime URL validated as `pebble_backend` + psycopg + pooler), `app/db/engine.py` (§5.4 pool, `prepare_threshold=None`, rollback reset, connect-time `current_user`/`session_user` check), `app/db/role_guard.py` (startup guard on the §5.1 table: attributes, memberships, ownership, database and schema privileges, role settings) and the lifespan in `app/main.py`, which disposes the engine even when the guard refuses |
| B2 Request lifecycle | `app/db/session.py` (one session and one explicit transaction per request, commit after serialisation and before sending, rollback on any exception), `app/db/identity.py` (transaction-local `set_config(..., true)` from a `VerifiedIdentity` only; no request input; T2 has no authentication so identity is NULL), `app/errors.py` (RFC 9457 problem details; pool timeout and SQLSTATE `57014`/`55P03` map to 503; no SQL, input or stack in responses; database errors logged by class and SQLSTATE only), `app/api/health.py` (liveness only); a startup check refuses `async def` endpoints or dependencies that use the synchronous session |
| B3 Helpers and contract | `app/idempotency.py` (canonical body + path hashing, float refusal, savepoint insert-or-replay matching only the named unique constraint; callers authorise first), `app/money.py` (A3 helper re-applied: `Decimal`, scale 4, decimal strings), `app/openapi_export.py` and the committed `backend/openapi.json` with `npm run openapi` / `openapi:check`; operations with input declare the exact 422 problem body (`ValidationProblemDetails`), tested against real responses |
| B4 Security and CI | Unit security regressions (dependency set, no session-level SQL, no owner URL or dotenv in the app), integration tests through PgBouncer (startup guard, identity isolation, commit and rollback observed with `LISTEN`/`NOTIFY`, timeouts, pool exhaustion, refused privileged statements), and CI gates for lock consistency and OpenAPI drift |

**Boundaries.** RLS isolation of application data is **not** tested in T2, because there are no application tables; it starts with the M4 foundation. `get_verified_identity` returns `None` until T3. The idempotency helper has no caller yet. Behaviour when a replay target is not visible to the caller (for example after membership loss) raises `ReplayTargetUnavailable` and is an **open product decision** for M4/M5. Production log handling and traceback redaction remain O17. Database errors are already kept out of Pebble's logs, uvicorn's error log and SQLAlchemy's pool log, with no SQL, parameters or server text (see `backend/README.md`, server and pool log boundary).

**Dependencies.** Runtime adds FastAPI 0.166.0, pydantic-settings 2.16.4 and uvicorn 0.56.0; development adds httpx 0.28.1. `opentelemetry-api` 1.46.1 is a mandatory transitive dependency of FastAPI 0.166; Pebble neither imports nor configures it (test-enforced). Starlette 1.10's test client prefers `httpx2` and emits a deprecation warning when it falls back to `httpx`; that one warning is filtered in pytest and `httpx2` was **not** added (a product-owner decision if wanted). No PyJWT, `psycopg_pool`, Redis or `asyncpg`.

### T3 status (2026-12-09)

**Approved 2026-12-09; in progress on `t3/auth-foundation` from `main` at `f90c1d6`.** Decisions are in [§10](#10-outstanding-technical-decisions). T3 is delivered in four reviewed batches: **B1** schema, primitives and configuration; **B2** sessions, identity and transport; **B3** registration, verification, reset and outbox; **B4** security acceptance and closure.

**B1 (accepted 2026-12-09; commit `6091fe8`, draft PR #11, CI run 48280171689 green):**

| Area | Delivered |
|---|---|
| Schema | Alembic revision `9dc99c11277d` (forward-only, `lock_timeout` first, run as `pebble_owner`): `app_auth.accounts`, `password_credentials`, `sessions`, `account_tokens`, `rate_limits`, `email_outbox`. No RLS (O12). Only SHA-256 digests of tokens, random seeds for email tokens and HMACs of rate-limit subjects are stored; every digest column is checked to be 32 bytes. One live token per account and purpose (partial unique index); `password_credentials.version` for the sign-in/reset race (correction B). The revision asserts its own grant set and refuses to run on a non-empty `app_auth` |
| Grants | `pebble_backend`: `SELECT`, `INSERT` and (except `password_credentials`) `DELETE` on the six tables, and `UPDATE` only on the listed state columns (19 columns); nothing for `PUBLIC`; no `TRUNCATE`, `REFERENCES`, `TRIGGER` or `MAINTAIN`; nothing owned by the runtime. Pinned by catalog tests. B3 revision `3d86e34029a5` adds a seventh table, `auth_requests`: `SELECT`, `INSERT`, `DELETE` and `UPDATE` on `attempts`, `next_attempt_at` and `last_error_class` only (22 `UPDATE` columns in all); never on the stored address. Revision `7c1f0b9a52de` (2026-12-27; applied only to ephemeral CI databases) drops the table's `password_hash` column and changes no privilege |
| Primitives | `app/auth/crypto.py` (256-bit session tokens, SHA-256 digests, N2 email-token derivation, O8 CSRF derivation, rate-limit subject HMACs, all domain-separated); `app/auth/emails.py` (NFC only; surrounding whitespace and control or format characters refused, never trimmed; `email-validator` without DNS); `app/auth/passwords.py` (O2 policy with NFC, Argon2id 19 MiB / t=2 / p=1, two concurrent hashes per process, dummy hash, rehash only when weaker); `app/auth/breach.py` (O3 HIBP range check, strict 2-second deadline, fail open); `app/auth/rate_limit.py` (O7 thresholds, atomic upserts, database-time windows, `Retry-After`) |
| Configuration | `PEBBLE_RATE_LIMIT_HMAC_KEY`, `PEBBLE_EMAIL_TOKEN_KEY`, `PEBBLE_CSRF_KEY` (required, URL-safe base64 of at least 32 bytes, all different; startup fails otherwise); `PEBBLE_HIBP_ENABLED`, `PEBBLE_HIBP_BASE_URL` (https only). `npm run db:up`/`db:migrate`/`db:test` create the three local key files in `infra/local/.secrets/` when missing and pass them to the test process only |
| Dependencies | Runtime adds `argon2-cffi` 25.1.0, `email-validator` 2.4.0 (with its required `dnspython`, unused because deliverability checks are off) and `httpx` 0.28.1 (moved from the development group for the HIBP check) |

**Carried into B2 and B3 (from the B1 review):** email lookups must compare `email = CAST(:email AS public.citext)`, because `citext` compared with a `text` or `varchar` parameter is case-sensitive (verified), with a mixed-case lookup test; the sliding idle refresh must set `idle_expires_at = LEAST(now() + idle, absolute_expires_at)` (a `CHECK` enforces it); token issuance should take the account row lock first, so that concurrent issuance is serialised rather than surfacing the `account_tokens_live_key` violation; the outbox must pair `verify_email` with `email_verification` tokens and `reset_password` with `password_reset` tokens (asserted in code and tests); sign-in must bound the submitted password length before verification.

**B2 (accepted 2026-12-09; commit `bd2ff29`, draft PR #11, CI run 48291330738 green):**

| Area | Delivered |
|---|---|
| Routes | `POST /v1/auth/web/sign-in` (exact allowed `Origin`, no `Authorization`; `__Host-pebble_session` cookie only, CSRF token in the body), `POST /v1/auth/android/sign-in` (refused with `Origin`, `Sec-Fetch-*`, a session cookie or `Authorization`; bearer token once in the body), `GET /v1/auth/session`, `DELETE /v1/auth/session` (sign-out, idempotent), `POST /v1/auth/sessions/revoke-others` (the paths of the approved preflight contract; a B2 draft briefly used `POST /v1/auth/sign-out` and `POST /v1/auth/sign-out-other-sessions`, corrected in the B2 review without aliases); all `Cache-Control: no-store` |
| Transport (O8, O9, correction A) | `app/auth/transport.py`: header-only checks before any database use. Web sessions only from the cookie, Android sessions only from `Authorization: Bearer` (the session's `client_type` must match the transport); cookie plus `Authorization` refused (`400`); bearer with browser markers refused (`400`); every unsafe cookie request needs an exactly allowed `Origin`, no contradicting `Sec-Fetch-Site` and the HMAC `X-CSRF-Token` (`403`). Exact-origin CORS with credentials (`app/auth/cors.py`, `PEBBLE_WEB_ORIGINS`, none by default); `Authorization` is not an allowed CORS request header |
| Identity | The T2 placeholder dependency is gone. The request transaction looks the session up as its first statement and binds the account with the transaction-local `set_config` before the endpoint runs; `VerifiedIdentity` is built only in `app/auth/sessions.py` (test-enforced). The T2 PgBouncer isolation test now uses real bearer sessions |
| Sessions (O1, correction C) | Lookup checks revocation, idle and absolute expiry, client type and an active, verified account; `last_seen_at` refreshed at most every 15 minutes with `idle_expires_at = LEAST(now() + idle, absolute_expires_at)`, as the last statement before commit (so the session row is never held while a request waits for the account lock) and claimed with `FOR UPDATE SKIP LOCKED` (so requests never wait for each other); at most 10 active sessions, least recently used revoked (`session_cap`) under the account lock, with victims locked and re-checked so a concurrent sign-out keeps its reason; Web sign-in revokes the session the browser already held for the same account |
| Sign-in (N3, correction B) | Rate-limit transaction committed before anything else; read transaction (`CAST(:email AS public.citext)`); Argon2 on no connection (dummy hash for unknown accounts; over-long passwords and invalid addresses refused without hashing); final transaction locks the account row, re-reads state and credential version in a separate statement, stores a rehash, enforces the cap, inserts the session and resets the email-and-IP counters. One pooled connection at a time, none during hashing (test-enforced) |
| Finding fixed during B2 | The first version read the credential version in the locking statement (`SELECT … JOIN … FOR UPDATE OF a`). After a lock wait PostgreSQL re-checks only the locked row, so the joined credential row came from the old snapshot, and a reset committed during the wait went unseen. The concurrency test caught it; the state is now read after the lock in its own statement |
| Proxy (N6) | The documented local server command uses `--no-proxy-headers` (test-enforced); the application reads only the ASGI peer address. Rate-limit IP subjects are the IPv4 address or the IPv6 /64 (IPv4-mapped addresses count as IPv4) |
| Independent review | No blocker. Fixed: the sliding refresh locked the session row before the account row (a deadlock between two account-locking requests, or with a sign-in enforcing the cap); the cap update could overwrite a concurrent sign-out; IPv6 clients were limited per address, not per /64; Web sign-in left the previously held session live. Tests strengthened: the cap race now releases every sign-in into its final transaction together; new deterministic tests for `SKIP LOCKED`, for no session lock while waiting for the account, and for the cap against a concurrent sign-out. Each new or strengthened test was shown to fail with its fix reverted |

**Public routes (binding for B3; implemented there as `require_public_request`).** Transport problems (ambiguous credentials, a bearer token
from a browser, a refused Origin or CSRF token, an unknown session) are only *recorded* by the
request session; `CurrentSession` raises them. A route that does not declare
`CurrentSession` never sees them: a refused cookie request simply runs without identity. The
unauthenticated B3 routes (registration, email verification, verification resend, password
reset request and completion) must therefore enforce the browser rules themselves, as Web
sign-in does: a request carrying `Origin` must carry exactly an allowed one, a request marked
`Sec-Fetch-Site: cross-site` or `none` is refused, and neither may rely on
`CurrentSession`. Requests without browser markers (the Android app) are not subject to
Origin checks, and CSRF tokens do not apply because there is no session.

**B3 (implemented on `t3/auth-foundation`; uncommitted, awaiting review; revision `3d86e34029a5` applied to `pebble-local` on 2026-12-10). What has and has not been verified is in [B3 verification state](#b3-verification-state-2026-12-10):**

| Area | Delivered |
|---|---|
| Routes | `POST /v1/auth/registrations`, `POST /v1/auth/email-verifications/check`, `POST /v1/auth/email-verifications`, `POST /v1/auth/email-verifications/resend`, `POST /v1/auth/password-resets`, `POST /v1/auth/password-resets/complete` (public), `PUT /v1/auth/password` (signed in, cookie or bearer); all `Cache-Control: no-store`; in `backend/openapi.json` with exact security and status codes; no schema exposes a digest, seed, hash or subject HMAC |
| Public transport | `require_public_request` runs before body parsing: any `Authorization` header is refused (with a cookie `400 ambiguous-credentials`, otherwise `400 wrong-transport`); a cookie or browser markers require exactly an allowed `Origin` and no contradicting `Sec-Fetch-Site`; requests without markers (Android) pass |
| Registration (§6.1, correction E; email-only since 2026-12-27) | Route: an email address only; rate limit and the stored request in one transaction (durable intake, below). Worker, in the transaction that completes the request: `INSERT … ON CONFLICT ON CONSTRAINT accounts_email_key DO NOTHING`. New: a pending account (no credential), verification token and `verify_email` intent. Pending: account locked; a new token superseding the live one, and `verify_email`. Verified: account locked; `account_exists` at most once per 24 hours. Disabled: nothing |
| Password creation (§6.1, 2026-12-27) | `POST /v1/auth/email-verifications/check`: rate limit, then a read; `204` or `400`, nothing else. `POST /v1/auth/email-verifications` (token and password): rate limit; token read; policy, HIBP and Argon2id on no connection; final transaction locks the account, re-checks that it is active and unverified, consumes the token, stores the credential, marks the address verified and supersedes an outstanding reset token |
| Verification, resend, reset (§6.5) | Resend and reset request are stored by the route and issued by the worker. Conditional single-use consumption under the account lock; superseding on issuance; reset completion replaces the credential (version + 1), marks the address verified, revokes all sessions (`password_reset`), supersedes reset and verification tokens and queues `password_changed` (none for an account's first password) |
| Password change (N3) | Session lookup and account rate limit; read; Argon2 verify, policy, HIBP and hash on no connection; final transaction locks the account, re-checks the account, the session and the credential version (`409` on a concurrent change), revokes other sessions (`password_change`) |
| Timing (§6.6) | Measured with production Argon2id and the real database: at service level (both steps of each operation) the existing-address registration path is weakly distinguishable (P(slower) 0.60 to 0.67) and the known-address reset request clearly so (0.87 to 0.94). With durable intake the routes do no account lookup before the `202`; the work before the response is the same for every address. Timing over real HTTP with the durable intake is measured by `test_auth_timing.py`, kept as a regression test: it passed in private CI on 2026-12-27 (twice in one run; every path within its parity band of 0.35 to 0.65) and has not been run locally with this design. No artificial delay. *Historical:* an interim mitigation ran the account work as a FastAPI background task after the response (over HTTP 0.36 to 0.56) and was replaced before acceptance because an accepted request could be lost |
| Durable intake (D1 to D4, approved 2026-12-09) | Revision `3d86e34029a5` (applied to `pebble-local` on 2026-12-10): `app_auth.auth_requests` holds **pending requests only** (kind, canonical address, attempts, next attempt, last error class, 24-hour expiry; its `password_hash` column is removed by `7c1f0b9a52de`, written on 2026-12-27 and applied only to ephemeral CI databases). Route: the rate limit and the insert in one transaction; `202` only after its commit, `500` if it fails. Worker: claims due requests (`MATERIALIZED` CTE, `SKIP LOCKED`, batch 10, 60-second lease counted as an attempt); per request one transaction re-locks it under the claimed attempt count, does the account work and deletes it; failures retry after 10 s doubling to 1 h; after 10 attempts the request is given up (deleted); a stopping worker hands back unprocessed claims. Retry, give-up and release all require the claimed attempt count, so a worker whose lease ran out cannot act on a newer claim. Maintenance deletes requests past their expiry. Each request given up or expired emits `auth.request.failed` (`attempts_exhausted` or `request_expired`). The worker is on by default, runs without SMTP (intents stay `pending`), and only `PEBBLE_ENVIRONMENT=test` may disable it. **Least privilege (pre-migration review):** the runtime cannot update the stored address; deleting given-up requests instead of keeping a `dead` state removed the need for that privilege (D1 allows immediate deletion) |
| Outbox and delivery (O5, O6) | Claim in a `MATERIALIZED` CTE with `FOR UPDATE SKIP LOCKED`, lease 300 s, batch 5; guarded state updates; backoff 30 s doubling to 3600 s, 8 attempts; refusals (template and token mismatch, spent token, inactive account, already verified); at-least-once with a stable `Message-ID`; SMTP `starttls`, `tls` or loopback-only `none`; plain-text templates with fragment links; verified end to end through Mailpit |
| Maintenance (O20) | Six bounded tasks (unverified accounts without a live verification link, rate-limit windows, finished outbox rows, spent tokens, ended sessions, expired stored requests), each batch selected and locked once (`MATERIALIZED` CTE, `SKIP LOCKED`), at most 20 batches per task per pass, run by the worker every 10 minutes on its own one-connection engine |
| Events (O17, D4) | `pebble.auth.events`, JSON, closed vocabularies for event, reason and template; IP as a keyed 8-byte identifier; emitted after commit. Request events (`auth.request.accepted`, `auth.request.failed`, and the worker's `auth.registration.accepted`, `auth.verification.requested`, `auth.reset.requested`) carry the request ID and never an IP identifier |
| Worker and lifespan | One `AuthRuntime` per process (built once, closed exactly once on every shutdown and startup-failure path, unit-tested). One worker thread with its own one-connection engine: stored requests, then email dispatch (if SMTP is configured), then maintenance when due; stopped before the runtime is closed and the engine disposed. Stop waits up to 30 s; a pass that outlives it is logged as an error and the worker's engine is then disposed by the thread when the pass ends, never while in use (unit-tested) |
| Findings fixed during B3 | (1) The maintenance tests found that `DELETE … WHERE id IN (SELECT … LIMIT n FOR UPDATE SKIP LOCKED)` could delete more than `n` rows: PostgreSQL planned a nested-loop semi-join that re-ran the subquery per row, and rows the statement had already deleted were skipped, so `LIMIT` picked further ones. Every maintenance batch and the outbox claim now select their rows once in a `MATERIALIZED` CTE; tests pin both bounds. The B2 session-cap statement has the same plan shape but stays correct (the kept rows come first and are never modified); a test now pins it. (2) Public routes accepted a bearer `Authorization` header without browser markers; they now refuse any `Authorization`. (3) Measured timing differences, mitigated by durable intake (above) |
| Local runner and CI | Integration tests run stored requests by ID and run the global passes behind a fence that locks pre-existing rows; `db:test` now also requires Mailpit to be running; CI's `dbctl up` already waits for every service's health check, Mailpit's `readyz` included, before the suites |

#### B3 verification state (2026-12-10)

**Updated 2026-12-27:** the generic refusal of unverified sign-ins (2026-12-11) and email-only registration (2026-12-27) came after the local results recorded here. The code and tests with both changes then passed CI in a private copy of the repository (the same `ci.yml`, on ephemeral databases that are discarded; run 52126299588). Revision `7c1f0b9a52de` has not been applied to `pebble-local` or any other persistent database.

**Updated 2026-12-30:** B3 is committed (`0f7863a`) and reviewed; see the [local sign-off](#t3-local-sign-off-2026-12-30). The rest of this section is the record as it stood before that.

No hosted database exists. **T3 is not ready for deployment:** a finding on the sign-in rate limits (F2) is open, and B4 has not started. The design that addresses F2 is approved but not implemented; its regression tests are deliberately red on a private branch ([§6.10](#stage-1-record-2026-12-27)).

Except for the private CI row, everything below is local (`pebble-local`, Windows 11).

| State | Items |
|---|---|
| Implemented and locally verified | Revision `3d86e34029a5` (parent `9dc99c11277d`) applied by `npm run db:migrate`. Acceptance groups A–H have each passed once on the migrated database, 290 tests in all, **but not in one run** ([sequence](#b3-acceptance-sequence) below). Rows that were in the database beforehand were unchanged. Ruff and strict mypy pass |
| Verified in private CI on Linux (2026-12-27), not locally | The upgrade from empty and the stepwise upgrade through `7c1f0b9a52de`, each followed by the full database and integration suites in one run (471 tests, all passed both times), B2's session and race tests and response-time parity over real HTTP (`test_auth_timing.py`) included. The upgrade of a database that already holds a waiting registration and a live verification link (`test_auth_migration_upgrade.py`; the services run there as `pebble_owner`) |
| Implemented, not fully verified | Locally, the current working tree as a whole: no acceptance group has been rerun since the latest redaction-hook change, `7c1f0b9a52de` is not applied, and the timing tests and the full `npm run db:test` run have not been run on the migrated database; an earlier full local run that stalled is undiagnosed. The worker as a long-running process |
| Next T3 batch, not started | **B4**, security acceptance and closure |
| Deferred to later phases | `app.profiles`, profile creation at registration and account deletion (M4); production email provider, SMTP authentication, trusted-proxy configuration, production log handling, Argon2id measurement on the deployment instance and runtime-pool sizing (T6); hosted verification (O21, before any hosted runtime) |
| Not implemented | H2, the approved design for sign-in throttling and recovery, address-key rotation included ([§6.10](#610-sign-in-throttling-and-account-recovery-h2)); rotation of the email-token and CSRF keys and a session-listing UI (neither is planned for the MVP); the Web and Android sign-in screens (T6 onwards), so the links in Pebble's emails have no pages to open yet |

##### B3 acceptance sequence

All on 2026-12-10, on the migrated database:

1. **A–E passed:** A, schema, roles and migration state (90); B, intake (16); C, test isolation (1); D, registration (123); E, password lifecycle (24).
2. **F failed one of its 16 tests,** and the run stopped. The Mailpit delivery test needs the background worker, which the shared test settings turn off.
3. **The test was corrected,** and the integration suite's first redaction changes were made. Then **F–H passed:** F, outbox and Mailpit delivery (16); G, maintenance (11); H, lifecycle races (9).
4. **The redaction hooks were changed again** (`backend/tests/integration/conftest.py`).

A–E were not rerun after step 3, and no group has been rerun since step 4. The total of 290 adds the passing results of steps 1 and 3; it is not the result of one run, and it does not show that the current working tree passes.

**Remaining (B4):** security acceptance and closure: the independent review of B3, the complete threat walk-through, and T3 sign-off. Not T3 targets: a hosted SMTP provider (no email resources are provisioned), account deletion (M4) and rotation of the email-token and CSRF keys. H2 is separate work with its own stages ([§6.10](#stages-and-separate-release-requirements)).

#### T3 local sign-off (2026-12-30)

The product owner asked for a bounded sign-off, without extending T3 into H2. It replaces the remaining B4 work.

- **Candidate:** `a0c2c93`, three commits on top of `bd2ff29`, the head of draft PR #11 (B1 and B2). PR #11's branch is an ancestor, so it can later be fast-forwarded.
- **Review:** B3 and its integration with B1 and B2 were read in full: lock order, checks repeated after the account lock, single-use tokens, credential versions, session revocation, stored requests and the outbox. No new serious defect was found. This was one review, not an external audit.
- **Checked on this commit:** 705 unit tests passed and 1 was skipped (Linux only); Ruff, strict mypy and the OpenAPI check pass.
- **Not checked on this commit:** the database and integration suites, because the local Docker stack was not running. The evidence for them is the private CI run of 2026-12-27 (471 tests). **They must pass in CI before T3 is merged.**

#### Release requirements carried out of T3

None blocks local development of M4. **All must be closed before any release.**

| # | Requirement | Where |
|---|---|---|
| R1 | A stranger can use up an address's sign-in limit (50 a day) and lock its owner out (F2) | H2; `app/auth/rate_limit.py` |
| R2 | A stranger's request cancels a live verification or reset link, and uses the address's three requests an hour | H2; `app/auth/email_tokens.py` |
| R3 | People behind one IP address share its limits | H2; `app/auth/rate_limit.py` |
| R4 | One slow mail or database operation holds up the single background worker | [Outside H2](#release-requirements-outside-h2); `app/auth/worker.py` |
| R5 | No log handler is configured, so security events are not recorded | [Outside H2](#release-requirements-outside-h2); `app/auth/events.py` |
| R6 | Trusted proxy and client address, email provider, Argon2id measurement and pool sizes | T6 ([§10](#10-outstanding-technical-decisions)) |
| R7 | Invitation tokens are part of the API path, so server and proxy access logs must leave out `/v1/invitations/*` paths (a token is useless without a session for the invited address) | Added by M4; T6 |

**Not part of T3:** account deletion. When M4 adds it, deleting the `app_auth.accounts` row cascades only to `app_auth` rows (nothing outside `app_auth` references it, test-enforced), and the profile tombstone and audit history in `app` are kept as approved.

## 13. Remaining Supabase references

Categories: **historical** (accurate record; keep), **retired implementation** (superseded code or config, kept until T4), **pending removal** (active-looking text or config scheduled for change), **accidental active dependency** (current material relying on Supabase by mistake).

| Location | Classification | Action |
|---|---|---|
| `docs/planning/changelog.md` entries before 2026-12-08 | Historical | Keep unchanged |
| Superseded rows and notes in [technical decisions](technical-decisions.md), [system architecture](system-architecture.md), [database design](database-design.md), [milestones](../planning/milestones.md), [roadmap](../planning/roadmap.md), `web/README.md`, `android/README.md` | Historical | Keep, marked superseded |
| `supabase/` (config, A2 baseline migration, pgTAP tests, seed, README) | Retired implementation | Frozen; README marked retired; T4 |
| A3 working-tree files (`supabase/migrations/20261207200000_app_current_user_id.sql`, `supabase/tests/database/010_current_user_id.test.sql`, `backend/app/**`, `backend/scripts/local_db_setup.py`, `backend/.env.example`, `backend/tests/**`, `backend/pyproject.toml`, `backend/uv.lock`, A3 changes to `backend/README.md` and `package.json`) | Historical (archived outside the repository) | Removed from the working tree before T1 after archive verification; T1 created new `backend/pyproject.toml`, `uv.lock` and `tests/` |
| `backend/README.md`, committed A1 text ("Verify the Supabase JWT on every request") | Resolved | Rewritten in the T1 correction pass (2026-12-08) for the approved architecture; the old plan is kept as a one-line superseded note |
| Root `package.json`: `supabase` devDependency and `supabase:*` scripts | Pending removal | Scripts renamed from `db:*` to `supabase:*` in T1 (done); dependency and scripts removed in T4 |
| `package-lock.json` (Supabase CLI 3.5.0 and its dependency tree) | Pending removal | Updated in T4 with the dependency removal |
| `node_modules/` Supabase CLI binary | Pending removal (generated, ignored) | On 2026-12-08 `node_modules/` held only npm's hidden lockfile (package folders missing; cause unknown; before T1 work). `supabase:*` scripts need `npm ci` until T4. The T1 scripts need no npm packages |
| `backend/.env.local` (ignored; local credentials and settings for the retired stack) | Pending removal | Not read or deleted now; delete in T4 |
| `backend/.venv/` (ignored) | Resolved | Reconciled by `uv sync` in T1: A3 packages (PyJWT, FastAPI, psycopg_pool and others) removed; only the locked T1 dependencies remain |
| `supabase/.temp/`, `supabase/.branches/` (ignored) | Pending removal (generated) | T4 |
| `.gitignore` Supabase and Next.js entries (A1) | Pending removal | T4 |
| Running containers `supabase_*_pebble` and Docker volume `supabase_db_pebble` (persists after containers stop) | Pending removal | Untouched until T4; T4 decides whether the volume is removed |
| `docs/CONTRIBUTING.md` retired Supabase commands | Retired implementation | Rewritten in T1. Only a short "Retired Supabase stack (until T4)" block remains; removed in T4 |
| `tests/README.md` Supabase and JWT rows | Historical | Rewritten in T1; history kept in its "History" section |
| Accidental active dependencies | **None found** | Verified on 2026-12-08 (revision 2): no current architecture statement presents Supabase as the target |

## 14. Architecture review reconciliation

Findings of the independent review (2026-12-08). "Resolved (T0)" means the decision is recorded in documentation now; later phases implement it.

| Finding | Summary | Disposition |
|---|---|---|
| B1 | A3 working tree collides with T1 paths | Resolved: A3 archived and removed from the working tree before T1 |
| B2 | Runtime role created by the owner role | Resolved (T0): three-tier model (§5.1) |
| B3 | Startup guard too weak; `NOINHERIT` assumption | Resolved (T0): full guard and zero memberships (§5.1); implemented T1 (tests), T2 (startup) |
| B4 | `db:*` script name clash | Resolved: `supabase:*` rename done in T1; dependency kept until T4 (§4) |
| I1 | FORCE RLS conflicts with definer helpers | Resolved (T0): `ENABLE` only (§5.6) |
| I2 | Identity helper should be invoker | Resolved (T0): §5.5; implemented T1 |
| I3 | Default `EXECUTE` to `PUBLIC` | Resolved (T0): global revocations for functions and types, run by `pebble_owner` (§5.2); implemented T1 |
| I4 | Audit log `RETURNING`/`SELECT` and history reads | Resolved (T0): §5.7; implemented in the M4 foundation |
| I5 | Auth tables versus the RLS invariant | Resolved (T0): `app_auth` schema (§5.2) |
| I6 | RLS limits and isolation test layers | Resolved (T0): §5.5, §5.10 |
| I7 | PgBouncer required locally and in CI | Resolved (T0): §7, T1 |
| I8 | SQLAlchemy session lifecycle, `DISCARD ALL` | Resolved (T0) as design: §5.4; implemented T2 |
| I9 | Role timeouts | Resolved (T0): §5.8; validated T1 |
| I10 | Neon assumptions | Partly verified (§5.1, §5.9); remainder O21 |
| I11–I17 | Fixation, outbox, squatting, Argon2 DoS, proxy coupling, transport binding, change-password scope | Resolved (T0) as T3 requirements (§6); implemented in T3 B2 and B3, including O19 (decided 2026-12-09) |
| I18 | `accounts.email` uniqueness wording | Resolved (T0): plain `UNIQUE` (§6.1) |
| I19 | FastAPI `Decimal` to JSON number | Recorded (§5.4); implemented T2 |
| I20 | `version_id_col` versus client version | Recorded (§5.4); implemented M5 |
| I21 | Idempotency savepoint and audit ordering | Recorded (§5.7); implemented M4 foundation |
| I22 | Stale "open" statements from 2026-12-07 | Resolved (T0): system architecture and database design corrected |
| I23 | Open items written as settled | Resolved (T0): labels in this revision; O14 decided |
| I24 | CONTRIBUTING contradictions and repository trees | Resolved (T0) |
| I25 | Missing inventory entries | Resolved (T0): §13 |
| I26 | CI too late | Resolved (T0): minimal CI in T1 |
| TEMP | Revoke database `TEMP` from `PUBLIC` | Adopted in T1 (§5.1): implemented in the bootstrap and tested; no longer deferred |
| Deferred | Aggregate balance range; currency-lock race; Android logging hygiene | Later phases (M4 foundation, M5, M7) |

## 15. References

Checked on 2026-12-08 (Neon pages last updated 2026-12-01 and 2026-11-26; SQLAlchemy 2.0 page dated 2026-12-04, partly read verbatim). Re-check before provisioning.

- Neon — Manage roles: <https://neon.com/docs/manage/roles>
- Neon — Connection pooling: <https://neon.com/docs/connect/connection-pooling>
- PostgreSQL 17 — Row security policies: <https://www.postgresql.org/docs/17/ddl-rowsecurity.html>
- PostgreSQL 17 — CREATE FUNCTION: <https://www.postgresql.org/docs/17/sql-createfunction.html>
- PostgreSQL 17 — ALTER DEFAULT PRIVILEGES: <https://www.postgresql.org/docs/17/sql-alterdefaultprivileges.html>
- SQLAlchemy 2.0 — Session basics: <https://docs.sqlalchemy.org/en/20/orm/session_basics.html>

For [§6.10](#610-sign-in-throttling-and-account-recovery-h2), checked on 2026-12-27. Re-check before the ingress is built.

- NIST SP 800-63B-4 — Authenticators: <https://pages.nist.gov/800-63-4/sp800-63b/authenticators/>
- OWASP — Device cookies: <https://owasp.org/www-community/Slow_Down_Online_Guessing_Attacks_with_Device_Cookies>
- Gmail — Dots in addresses: <https://support.google.com/mail/answer/7436150>
- Gmail — Plus aliases: <https://support.google.com/mail/answer/22370>
- Gmail — `googlemail.com`: <https://support.google.com/mail/answer/10313>
- Cloudflare — Phase order: <https://developers.cloudflare.com/ruleset-engine/reference/phases-list/>
- Cloudflare — Request header transform rules: <https://developers.cloudflare.com/rules/transform/request-header-modification/>
- Cloudflare — `cf.worker.upstream_zone`: <https://developers.cloudflare.com/ruleset-engine/rules-language/fields/reference/cf.worker.upstream_zone/>
- Cloudflare — Block Worker subrequests: <https://developers.cloudflare.com/waf/custom-rules/use-cases/block-worker-subrequests/>
- Cloudflare — Worker compatibility flags: <https://developers.cloudflare.com/workers/configuration/compatibility-flags/>
- Cloudflare — Origin Rules: <https://developers.cloudflare.com/rules/origin-rules/>
- Cloudflare — Full (strict) encryption: <https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/>
- Render — Private network: <https://render.com/docs/private-network>

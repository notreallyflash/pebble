# System architecture

**Status:** The client platform scope, the idempotency contract and the security principles were approved on 2026-12-06. **On 2026-12-08 the product owner approved a technology pivot:** Neon PostgreSQL, SQLAlchemy 2.x, Alembic, first-party backend-managed authentication with server-side sessions, and a Vite + React Web companion, hosted on Vercel (Web) and Render (backend, subject to review). The full record, including superseded decisions, open items, risks and the transition plan, is in the [architecture transition record](architecture-transition-2026-12-08.md). Sections below describe the **target** architecture; superseded statements are kept and marked. **Implementation status:** transition phase T1 (local PostgreSQL 17, PgBouncer and Mailpit stack, role bootstrap, Alembic baseline, pytest database suite, minimal CI) was accepted and merged on 2026-12-09 ([T1 status](architecture-transition-2026-12-08.md#t1-status-2026-12-08)). Transition phase T2, the FastAPI foundation (settings, runtime engine and startup role guard, request transaction lifecycle, problem details, liveness health check, idempotency and money helpers, committed OpenAPI document), was accepted and merged on 2026-12-09 ([T2 status](architecture-transition-2026-12-08.md#t2-status-2026-12-09)). Transition phase T3, first-party authentication, is in progress: batches B1 and B2 are accepted, and B3 is implemented locally and awaiting review ([T3 status](architecture-transition-2026-12-08.md#t3-status-2026-12-09)). Application tables, the Web and Android apps and all hosted resources are not implemented yet. Domain decisions are in [technical decisions](technical-decisions.md); the data model is in the [database design](database-design.md).

## High-level components

```mermaid
flowchart LR
  A[Android app - Kotlin / Compose] -- bearer session token --> C[FastAPI backend: API, auth, sessions]
  B[Web app - Vite / React / TypeScript] -- session cookie + CSRF --> C
  C -- pooled URL, runtime role --> E[(Neon PostgreSQL)]
  C --> G[Transactional email provider]
  C --> F[Analytics queries / Pandas]
```

Deployment topology: [transition record, section 8](architecture-transition-2026-12-08.md#8-deployment-topology).

## Responsibilities

### Android
Primary, full-featured client. Kotlin and Jetpack Compose; authentication UX and session handling (bearer session token stored with Android Keystore-backed encryption); all MVP financial, planning and family workflows; invitation sharing (share sheet) and acceptance (App Links); API consumption, local UI state, and on-device storage of unsent entries and the last-used wallet per space.

### Web
Focused companion. **Vite, React and TypeScript** (a static single-page app; Next.js was superseded on 2026-12-08); cookie-based session handling; responsive pages for the companion scope defined in [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp), including the invitation-acceptance page and a minimal account page.

Client scope is a user-interface decision only. The backend exposes every approved capability to any authenticated client, and authorisation never depends on a client hiding a feature.

### Backend
Python and FastAPI; **authentication and sessions** (registration, email verification, sign-in, sign-out, password reset), business rules, authorisation, validation, financial calculations, transaction-safe operations, and OpenAPI contract for both clients. Data access through SQLAlchemy 2.x; schema changes through Alembic.

Foundation (T2, [§5.4](architecture-transition-2026-12-08.md#54-sqlalchemy-sessions-and-financial-precision)): synchronous SQLAlchemy on psycopg 3; settings only from `PEBBLE_*` environment variables, with exactly one database URL, the runtime `pebble_backend` URL through the pooler (the migration owner's URL never reaches the application); a startup guard that refuses to serve if the runtime role is over-privileged; one session and one explicit transaction per request, committed after the response is serialised and before it is sent, rolled back on any error; the verified identity set transaction-locally; RFC 9457 problem-details errors; `GET /health` as liveness only. The OpenAPI document is generated and committed as `backend/openapi.json`, and CI fails if it drifts.

### Database
Neon PostgreSQL holds all persistent data and is the source of truth. Clients never connect to the database; every read and write goes through the FastAPI backend. Roles, pooling and migrations: [transition record, section 5](architecture-transition-2026-12-08.md#5-database-architecture).

### Email
A transactional email provider (selection pending) sends account emails only: verification and password reset, and two notices (password changed; registration attempted for an existing address). They are queued in a database outbox and sent over SMTP by a background worker; only local delivery to Mailpit exists so far. Invitations are still shared as links and never emailed ([D12](technical-decisions.md#d12-invitation-delivery-approved)).

### Supabase (superseded 2026-12-08)
Previously: Supabase Auth for identity and Supabase PostgreSQL for persistent data, with clients using the Supabase Auth SDKs for sign-in only and the Supabase Data API disabled. Replaced by first-party authentication and Neon. The local Supabase configuration in `supabase/` is retired and is removed in a later, approved phase.

### Analytics
SQL for aggregations where practical; Pandas for analysis tasks where it adds value. Maintain one shared definition for financial metrics.

## Repository structure

Approved 2026-12-06: **one monorepo** in the existing Pebble repository. Target layout updated 2026-12-08:

```text
pebble/
├── compose.yaml   # local infrastructure: PostgreSQL 17, PgBouncer, Mailpit
├── package.json   # root npm scripts (the only task runner)
├── infra/
│   ├── db/        # bootstrap-roles.sql: reviewed role provisioning
│   └── local/     # PgBouncer configuration and local support files
├── backend/       # FastAPI (app/), Alembic (alembic.ini, migrations/), tests (unit/, integration/, database/)
├── web/           # Vite / React / TypeScript Web companion
├── android/       # Kotlin / Jetpack Compose client
├── tests/         # cross-component tests; isolation/ for security and isolation tests
└── docs/          # product, research, design, architecture and planning documentation
```

Approved 2026-12-08 (decision O18); full tree in the [transition record, section 4](architecture-transition-2026-12-08.md#4-repository-structure). `supabase/` (the Supabase CLI project from stage A2) is retired and stays only until transition phase T4.

Test convention (confirmed in M4 stage A1, locations updated 2026-12-08): unit and integration tests live inside each component; database, role, grant, RLS and pooling tests live in `backend/tests/database/`; cross-component security and isolation tests live in `tests/isolation/`; API contract tests in `tests/`.

## Database migrations

Approved 2026-12-08 (supersedes the 2026-12-06 choice of Supabase CLI SQL migrations):
- **Alembic revisions** are the **single source of truth** for all database changes: tables, constraints, indexes, functions, triggers, grants and RLS policies. No other migration system runs alongside it, and no new files are added to `supabase/migrations/`.
- RLS policies, `SECURITY DEFINER` functions, triggers, partial indexes and complex constraints are written explicitly in revisions and reviewed; autogenerate is only a drafting aid.
- Schema changes are made only through new revisions, never by editing the database directly. An applied revision is never edited.
- **Forward-only** (decision O14): every `downgrade()` raises `NotImplementedError`; mistakes are corrected by new revisions; local databases are recreated; production uses fix-forward revisions. Each revision sets an explicit `lock_timeout`.
- Migrations run as `pebble_owner` through the **direct** connection; the application runs as `pebble_backend` through the **pooled** (PgBouncer, transaction mode) connection. The Alembic version table lives in the `pebble_migrations` schema, which the runtime role cannot access.
- A fresh database must be buildable from the revisions alone, locally (root `compose.yaml`, PostgreSQL 17) and in CI, which also runs a stepwise upgrade through every revision.
- Policy details: [transition record, section 5.3](architecture-transition-2026-12-08.md#53-alembic-migration-policy-o14).

*Superseded (2026-12-06 to 2026-12-08):* Supabase CLI SQL migrations in `supabase/migrations/` as the single source of truth, with Alembic not used.

## Security model

- **Every request authenticated:** FastAPI verifies an opaque session token on every request (authentication tables in `app_auth`): it hashes the token (SHA-256), finds the matching unrevoked, unexpired session and takes the account ID from it. Web sends the token in a secure `HttpOnly` cookie with CSRF protection; Android sends it as a bearer token. Design: [transition record, section 6](architecture-transition-2026-12-08.md#6-authentication-architecture). *Superseded 2026-12-08: verification of a Supabase JWT (signature, expiry, audience) with the user ID taken from `sub`.*
- **Backend authorisation:** the backend checks the requested space and record against the user's active membership and role, using the [role matrix](technical-decisions.md#d2-family-roles-approved). It never trusts a client-supplied space ID without checking membership.
- **Database roles (three tiers):** a platform administrator runs only the reviewed bootstrap SQL; `pebble_owner` owns the schemas and runs migrations; `pebble_backend` serves requests. Both application roles are `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS` with no role memberships; `pebble_backend` owns nothing and has no `CREATE` anywhere. The backend's startup guard and the database tests verify identity, flags, direct and transitive memberships, ownership and `CREATE` privileges. Neither the administrator nor `pebble_owner` is ever used on the request path. *(Previously stated for the Supabase service-role key.)* Details: [transition record, section 5.1](architecture-transition-2026-12-08.md#51-three-tier-role-model).
- **Schemas:** `app` (application tables, RLS on every table), `app_auth` (authentication tables, no RLS, explicit restricted grants, backend-only), `pebble_migrations` (Alembic version table, no runtime access).
- **RLS as defence in depth, including for backend queries:**
  - `ENABLE ROW LEVEL SECURITY` on every `app` table. `FORCE ROW LEVEL SECURITY` is **not** applied by default: the runtime role is not the owner and cannot bypass RLS, and forcing RLS on tables read by `SECURITY DEFINER` membership helpers risks recursive evaluation or unexpected filtering.
  - Within each request's transaction, the backend sets the verified user ID transaction-locally (`set_config('pebble.user_id', …, true)`); policies use `app.current_user_id()`, a `SECURITY INVOKER`, `STABLE` function with an empty `search_path` that returns `NULL` when unset and fails closed on an invalid value. *Superseded 2026-12-08: setting the JWT claims so that policies based on `auth.uid()` apply.*
  - RLS implements the same rules as the backend. It protects against accidental unscoped queries, **not** against SQL injection, a compromised backend process or code that sets the identity itself.
- **Function security:** `EXECUTE` on new functions and `USAGE` on new types are revoked from `PUBLIC` globally for `pebble_owner` (set by `pebble_owner` itself in the first migration) and granted explicitly. `SECURITY DEFINER` is used only for narrow membership and activity-history helpers: owned by `pebble_owner`, empty `search_path`, fully qualified names, no dynamic SQL, restricted arguments and fields, no `PUBLIC` execute. Details: [transition record, sections 5.2, 5.5 and 5.6](architecture-transition-2026-12-08.md#56-row-level-security-and-function-security).
- **Not found for non-members:** requests for a space the user is not an active member of return **404**, so other spaces' existence is not revealed. Invitation endpoints (`/v1/invitations/{token}`) are the only exception, described below; they are separate from the space's endpoints and grant no access to its records.
- **Personal-space isolation:** personal-space records are inaccessible to family members. Automated cross-space isolation tests (personal ↔ family, current ↔ former member) run in CI against a local PostgreSQL 17 database (previously: a local Supabase instance) and block release.
- **Verified email for invitations:** accounts verify their email address through Pebble's own single-use, hashed verification tokens before normal sign-in, and choose their password only through that emailed link (previously: email confirmation in Supabase Auth). Viewing, accepting or declining an invitation requires the invitation token from the link, an authenticated session and a verified email matching the invitation:
  - An unknown token returns `404`; an email mismatch or unverified email returns `403`. Neither reveals any space information.
  - With a match, the invitee sees only the invitation (space name, inviter, status, expiry) and can only accept or decline it.
  - Access to the space's records begins only when acceptance creates an active membership ([state transitions](database-design.md#state-transitions)).
- **Account-enumeration resistance:** sign-in, registration, verification-resend and password-reset responses are generic and do not reveal whether an email is registered.
- **Secrets:** use secure secret management; never commit credentials, database URLs or provider keys.

## Financial consistency

- Use PostgreSQL `NUMERIC` and Python `Decimal` for monetary values. Serialise amounts as **decimal strings** in the API, never as JSON numbers. Clients use `BigDecimal` (Kotlin) or a decimal library (TypeScript).
- Store each financial event, including a transfer, as one row. Write each user-requested change and its audit entry, attributed to the requesting user, in the same database transaction. System-initiated writes, such as invitation expiry, are audited with a null actor and actor type `system` (approved 2026-12-07), also in the same transaction as the change.
- Derive wallet balances from the ledger; never treat a cached value as authoritative. Return a warning for negative balances.
- Exclude transfers and contributions from income and expense analytics. Goal contributions do not move money.
- Make creation idempotent ([contract](#idempotency-contract)) and use optimistic concurrency (version check, HTTP 409) for edits.
- Rules and constraints: [PRD section 6](../product/product-requirements.md#6-financial-rules-and-definitions) and the [database design](database-design.md).

## API domains

Authentication and sessions (registration, email verification, sign-in, sign-out, password reset) and profile; spaces and memberships (including ownership transfer, leaving, removal, archiving and deletion); invitations; wallets and balances; transactions (income, expense, transfer, contribution, personally paid expense); categories; activity history; family overview; budgets; savings goals and goal contributions; analytics; user export and deletion.

Routes are space-scoped and versioned (for example `/v1/spaces/{space_id}/transactions`). FastAPI generates the OpenAPI document, which is committed. Android and Web clients are generated from it. Errors use one consistent problem-details format.

Account export and deletion are client-independent backend endpoints, used by both clients.

Invitation links ([D12](technical-decisions.md#d12-invitation-delivery-approved)) are not emailed. A transactional email provider is still needed for account verification and password reset (since 2026-12-08). Android App Links and the Web acceptance page require a hosted domain. The topology is decided (O9, 2026-12-09: Web and API on subdomains of one custom domain); the domain itself is registered in T6 ([transition record, section 8](architecture-transition-2026-12-08.md#8-deployment-topology)).

The endpoints each core flow needs are listed in the [user flows](../design/user-flows.md).

## Idempotency contract

Approved 2026-12-06. Applies to every endpoint that creates a user record: family spaces, invitations, wallets, categories, transactions, budgets, savings goals and goal contributions. The table-by-table data model (columns, actor column, uniqueness, natural keys) is in the [database design](database-design.md#idempotency-by-table). State transitions, such as invitation acceptance and ownership transfer, are covered separately below.

**Client:**
- Generates a UUID `client_request_id` once per create action (when the entry form opens) and sends it in the request body.
- Reuses the same key for every retry of that action, including after an app restart (Android keeps unsent entries with their key on the device).
- Generates a new key for a new action, even if the values are identical.

**Server:**
- Validates the request, then computes a hash of the **normalised payload**: the validated fields in canonical form (for example, amounts as normalised decimals and the target `space_id` from the path), excluding the key itself.
- Stores `client_request_id` and the payload hash (`client_request_hash`, SHA-256 of the canonical JSON) on the created row. Uniqueness is `(actor, client_request_id)` per table, where the actor is the authenticated user who created the row (`created_by`, or `invited_by` for invitations). A key is therefore scoped to one user and one resource type.

| Case | Response |
|---|---|
| New key | `201 Created` with the record |
| Same key, same normalised payload | `200 OK` with the original record (in its current state) and the header `Idempotent-Replayed: true`; nothing new is written |
| Same key, different normalised payload | `409 Conflict`, problem type `idempotency-key-reuse` |
| Two identical requests at the same time | One insert wins; the other hits the unique constraint, re-reads the record and returns the replay response |
| Original record later soft-deleted | `200 OK` replay of the deleted record; it is not recreated |
| New key, but a natural key already exists (an existing monthly budget, or a pending invitation for the same email) | `409 Conflict` with a specific problem type (`already-exists`, `invitation-pending`) |

**Exception:** an invitation replay returns the invitation without its link, because only the token's hash is stored. Recovery is the Owner-only "reissue link" token rotation (approved 2026-12-07), described in the [database design](database-design.md#idempotency-by-table).

**Not covered by keys:**
- **Updates** use optimistic concurrency: the client sends the record's `version`; a stale version returns `409 Conflict`.
- **Deletes** are naturally repeatable: deleting an already deleted record returns `204 No Content`.
- **State transitions** do not use keys:
  - accepting, declining or revoking an invitation
  - ownership transfer, member removal and leaving
  - archiving and unarchiving a family space

  Invitation expiry is not a request. Reads never write: a read reports a pending invitation past `expires_at` as expired without changing the row, and accept and decline refuse it. The stored status becomes `expired` inside write transactions that touch the invitation, before a replacement invitation is allowed (approved 2026-12-07).

  Each user-requested transition uses row locks or a conditional update in one transaction:
  - A repeat after success returns the same success response, writes nothing and adds no audit entry.
  - A request that conflicts with the current state returns `409` with a problem type naming that state.
  - Owner-only operations return `403` to Members and `404` to non-members. Accepting and declining are authorised by token, session and verified email instead (see the [security model](#security-model) and the [database access-control rules](database-design.md#access-control)).
  - One narrow exception: a request to transfer ownership to the person who is already the Owner returns `200` with no change to any active member, because it changes nothing and roles are visible to all members. Every other ownership-transfer request from someone who is not the Owner is rejected (`403` for Members, `404` for non-members).
  - Each user-requested transition writes one audit entry attributed to the requesting user. Invitation expiry is never attributed to a user; it is recorded with a null actor and actor type `system` (approved 2026-12-07).

  Per-operation rules: [database design, state transitions](database-design.md#state-transitions).

Keys do not expire in the MVP, because they are stored on the record.

## Deployment and operations

Selected 2026-12-08: **Vercel** for the static Web build, **Render** for the FastAPI backend (subject to tier and operational review), **Neon** for PostgreSQL, a transactional email provider (pending). Not provisioned yet. Still to define before launch: regions, development, staging and production environments, how migrations are applied to each (a release step with the owner role), backups and point-in-time restore, monitoring, error reporting, and release processes. Topology and open items: [transition record, sections 8 and 10](architecture-transition-2026-12-08.md#8-deployment-topology).

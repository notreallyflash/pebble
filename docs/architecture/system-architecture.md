# System architecture

**Status:** The stack, the security model, the M4 repository and migration choices, the client platform scope and the idempotency contract are approved (2026-12-06). Deployment providers and environments are not yet selected. Domain decisions are in [technical decisions](technical-decisions.md); the data model is in the [database design](database-design.md).

## High-level components

```mermaid
flowchart LR
  A[Android app - Kotlin / Compose] --> C[FastAPI backend]
  B[Web app - Next.js / TypeScript] --> C
  C --> D[Supabase Auth]
  C --> E[Supabase PostgreSQL]
  C --> F[Analytics queries / Pandas]
```

## Responsibilities

### Android
Primary, full-featured client. Kotlin and Jetpack Compose; authentication UX and session handling; all MVP financial, planning and family workflows; invitation sharing (share sheet) and acceptance (App Links); API consumption, local UI state, and on-device storage of unsent entries and the last-used wallet per space.

### Web
Focused companion. Next.js and TypeScript; session handling; responsive pages for the companion scope defined in [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp), including the invitation-acceptance page and a minimal account page.

Client scope is a user-interface decision only. The backend exposes every approved capability to any authenticated client, and authorisation never depends on a client hiding a feature.

### Backend
Python and FastAPI; business rules, authorisation, validation, financial calculations, transaction-safe operations, and OpenAPI contract for both clients.

### Supabase
Supabase Auth for identity and PostgreSQL for persistent data. Clients use the Supabase Auth SDKs for sign-in and session handling only. All financial data is read and written through the FastAPI backend; database tables are not exposed to clients through the Supabase Data API.

### Analytics
SQL for aggregations where practical; Pandas for analysis tasks where it adds value. Maintain one shared definition for financial metrics.

## Repository structure

Approved 2026-12-06: **one monorepo** in the existing Pebble repository.

```text
pebble/
├── backend/    # Python / FastAPI service
├── web/        # Next.js / TypeScript client
├── android/    # Kotlin / Jetpack Compose client
├── supabase/   # Supabase CLI project: config and SQL migrations
├── docs/       # Product, research, design, architecture and planning documentation
└── tests/      # Cross-component tests
```

Proposed convention for `tests/`: tests that span components live here, such as database policy and cross-space isolation tests, and API contract tests. Unit tests live inside each component. Confirm this convention when scaffolding in M4 step 1.

## Database migrations

Approved 2026-12-06:
- **Supabase CLI SQL migrations** (`supabase/migrations/`) are the **single source of truth** for all database changes: tables, constraints, indexes, functions, triggers and RLS policies.
- Alembic or any other migration tool is **not** used alongside it.
- Schema changes are made only through new migration files, never by editing the database directly.
- A fresh database must be buildable from the migrations alone, both locally (Supabase CLI) and in CI.

## Security model

- **Every request authenticated:** FastAPI verifies the Supabase JWT on every request (signature, expiry, audience) and takes the user ID from `sub`.
- **Backend authorisation:** the backend checks the requested space and record against the user's active membership and role, using the [role matrix](technical-decisions.md#d2-family-roles-approved). It never trusts a client-supplied space ID without checking membership.
- **RLS as defence in depth, including for backend queries:**
  - The backend connects with a database role that does **not** bypass RLS.
  - Within each request's transaction, it sets the user's JWT claims and role, so policies based on `auth.uid()` apply.
  - RLS implements the same rules as the backend.
- **Service-role key:** never used on the request path. It is reserved for administrative jobs such as account deletion.
- **Not found for non-members:** requests for a space the user is not an active member of return **404**, so other spaces' existence is not revealed. Invitation endpoints (`/v1/invitations/{token}`) are the only exception, described below; they are separate from the space's endpoints and grant no access to its records.
- **Personal-space isolation:** personal-space records are inaccessible to family members. Automated cross-space isolation tests (personal ↔ family, current ↔ former member) run in CI against a local Supabase instance and block release.
- **Verified email for invitations:** email confirmation is enabled in Supabase Auth. Viewing, accepting or declining an invitation requires the invitation token from the link, an authenticated session and a verified email matching the invitation:
  - An unknown token returns `404`; an email mismatch or unverified email returns `403`. Neither reveals any space information.
  - With a match, the invitee sees only the invitation (space name, inviter, status, expiry) and can only accept or decline it.
  - Access to the space's records begins only when acceptance creates an active membership ([state transitions](database-design.md#state-transitions)).
- **Secrets:** use secure secret management; never commit credentials or service-role keys.

## Financial consistency

- Use PostgreSQL `NUMERIC` and Python `Decimal` for monetary values. Serialise amounts as **decimal strings** in the API, never as JSON numbers. Clients use `BigDecimal` (Kotlin) or a decimal library (TypeScript).
- Store each financial event, including a transfer, as one row. Write each user-requested change and its audit entry, attributed to the requesting user, in the same database transaction. The audit treatment of system-initiated writes, such as invitation expiry, is an [open decision](database-design.md#open-items).
- Derive wallet balances from the ledger; never treat a cached value as authoritative. Return a warning for negative balances.
- Exclude transfers and contributions from income and expense analytics. Goal contributions do not move money.
- Make creation idempotent ([contract](#idempotency-contract)) and use optimistic concurrency (version check, HTTP 409) for edits.
- Rules and constraints: [PRD section 6](../product/product-requirements.md#6-financial-rules-and-definitions) and the [database design](database-design.md).

## API domains

Authentication/profile integration; spaces and memberships (including ownership transfer, leaving, removal, archiving and deletion); invitations; wallets and balances; transactions (income, expense, transfer, contribution, personally paid expense); categories; activity history; family overview; budgets; savings goals and goal contributions; analytics; user export and deletion.

Routes are space-scoped and versioned (for example `/v1/spaces/{space_id}/transactions`). FastAPI generates the OpenAPI document, which is committed. Android and Web clients are generated from it. Errors use one consistent problem-details format.

Account export and deletion are client-independent backend endpoints, used by both clients.

Invitation links ([D12](technical-decisions.md#d12-invitation-delivery-approved)) need no transactional email provider. Android App Links and the Web acceptance page require a hosted domain, chosen with the deployment providers.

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

**Exception:** an invitation replay returns the invitation without its link, because only the token's hash is stored. The proposed recovery (an Owner-only "reissue link") is described in the [database design](database-design.md#idempotency-by-table) and awaits confirmation.

**Not covered by keys:**
- **Updates** use optimistic concurrency: the client sends the record's `version`; a stale version returns `409 Conflict`.
- **Deletes** are naturally repeatable: deleting an already deleted record returns `204 No Content`.
- **State transitions** do not use keys:
  - accepting, declining or revoking an invitation
  - ownership transfer, member removal and leaving
  - archiving and unarchiving a family space

  Invitation expiry is not a request. Reads never write: a read reports a pending invitation past `expires_at` as expired without changing the row, and accept and decline refuse it. How the stored status is persisted is an [open item](database-design.md#open-items).

  Each user-requested transition uses row locks or a conditional update in one transaction:
  - A repeat after success returns the same success response, writes nothing and adds no audit entry.
  - A request that conflicts with the current state returns `409` with a problem type naming that state.
  - Owner-only operations return `403` to Members and `404` to non-members. Accepting and declining are authorised by token, session and verified email instead (see the [security model](#security-model) and the [database access-control rules](database-design.md#access-control)).
  - One narrow exception: a request to transfer ownership to the person who is already the Owner returns `200` with no change to any active member, because it changes nothing and roles are visible to all members. Every other ownership-transfer request from someone who is not the Owner is rejected (`403` for Members, `404` for non-members).
  - Each user-requested transition writes one audit entry attributed to the requesting user. Invitation expiry is never attributed to a user; whether and how it is recorded in the audit log is an [open item](database-design.md#open-items).

  Per-operation rules: [database design, state transitions](database-design.md#state-transitions).

Keys do not expire in the MVP, because they are stored on the record.

## Deployment and operations

Not yet selected: deployment providers, hosting regions and environments. Before launch, define development, staging and production environments, how migrations are applied to each, backups, monitoring, error reporting, and release processes.

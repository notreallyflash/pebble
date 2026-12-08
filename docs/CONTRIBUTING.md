# Contributing to Pebble

Pebble has completed product definition (M1) and low-fidelity UX (M2), and is starting the backend and data foundation (M4). See [milestones](planning/milestones.md) for the planned order.

## Working principles

- Keep product requirements and implementation aligned.
- Document changes that affect financial calculations, privacy, permissions, or data structure.
- Prefer small, reviewable changes.
- Do not commit secrets, API keys, database credentials, personal financial data, or real user records.
- Use synthetic data for screenshots, demos, tests, and documentation.

> **Transitional (2026-12-08).** The product owner approved Neon PostgreSQL, SQLAlchemy, Alembic, first-party authentication and Vite + React for Web ([architecture transition record](architecture/architecture-transition-2026-12-08.md)). The new local stack (root `compose.yaml`, `infra/`) does not exist yet; it is built in transition phase T1, and the [Local database](#local-database) commands below are the **retired** A2 Supabase workflow, kept only until T4. Until T1: add no new files under `supabase/migrations/`, and make no schema change anywhere.

## Repository layout

One monorepo ([system architecture](architecture/system-architecture.md#repository-structure)):

| Folder | Contents | Status |
|---|---|---|
| `backend/` | Python / FastAPI service: `app/`, Alembic (`alembic.ini`, `migrations/`), `tests/unit/`, `tests/integration/`, `tests/database/` | Placeholder; Alembic and database tests in transition phase T1, application skeleton in T2 (the uncommitted A3 skeleton is archived and superseded) |
| `web/` | Vite / React / TypeScript Web companion (Next.js superseded 2026-12-08) | Placeholder; scaffolded in transition phase T6 |
| `android/` | Kotlin / Jetpack Compose Android app | Placeholder; scaffolded in transition phase T6 |
| `supabase/` | Supabase CLI configuration and SQL migrations | **Retired 2026-12-08**; frozen until removal in transition phase T4; see [supabase/README.md](../supabase/README.md) |
| `infra/` | `db/bootstrap-roles.sql` (reviewed role provisioning) and `local/` (PgBouncer configuration and local support files); the root `compose.yaml` defines the local stack | Planned; transition phase T1 |
| `tests/` | Cross-component tests, including `isolation/` ([test organisation](../tests/README.md)) | Planned |
| `docs/` | Product, research, design, architecture and planning documentation | Active |

Each component folder has a README describing its responsibilities.

## Initial setup

1. Clone the repository and work on a branch (see [Branches](#branches)).
2. Use an editor that honours [`.editorconfig`](../.editorconfig): UTF-8, LF line endings, final newline, no trailing whitespace.
3. Line endings are fixed by [`.gitattributes`](../.gitattributes): LF for everything, CRLF only for Windows batch files. Windows users do not need `core.autocrlf` to get correct files.

### Toolchain (approved 2026-12-07; Supabase CLI and Next.js rows superseded 2026-12-08)

| Tool | Version | Used for | Notes |
|---|---|---|---|
| Docker Desktop | current | Local stack: retired Supabase stack until T4; root `compose.yaml` (PostgreSQL 17, PgBouncer, Mailpit) from T1 | Must be running before any local database command |
| Node.js and npm | Node 22 | Root tooling and, later, the Web app | `npm ci` at the repository root |
| Supabase CLI | **3.5.0, exact** | *Retired:* A2 local stack only | Root dev dependency until T4; its npm scripts are renamed `supabase:*` when T1 starts. Not used for new work |
| Python | 3.13 | Backend and migrations (from T1) | Pinned in `backend/.python-version` |
| uv | current | Python environments and dependencies (from T1) | Windows: `winget install --id=astral-sh.uv -e` |
| Android Studio | current, with its bundled JDK | Android app (from T6) | Set `JAVA_HOME` only in the shell that runs Gradle; put the SDK path in the ignored `android/local.properties` (`sdk.dir=…`). Do not change permanent system environment variables |

### Local database

**From T1 (planned, not yet available):** root npm `db:*` scripts start the root `compose.yaml` stack, bound to `127.0.0.1`: PostgreSQL 17 direct on port 56432 (migrations), PgBouncer in transaction mode on 56433 (application and isolation tests), Mailpit SMTP on 56434 and its UI on 56435. Scripts run through `cmd.exe` on Windows, so they use no bash-only syntax. The exact commands are documented here when T1 lands.

**Retired (A2, kept until T4):** the Supabase stack below. Do not use it for new work.

```sh
npm ci
npm run db:start   # retired local Supabase stack (renamed supabase:start in T1)
npm run db:check   # retired: reset, lint and pgTAP tests (renamed supabase:check in T1)
```

Details are in [supabase/README.md](../supabase/README.md). Commands for the backend, Web and Android projects are added when each is scaffolded.

## Environment and secrets

- Real environment files (`.env`, `.env.*`, `*.env`) are ignored by Git. Commit only templates named `.env.example` (or `*.env.example`), containing placeholders, never real values.
- Development and production configuration are kept separate.
- Privileged database credentials (the owner/migration role; previously the Supabase service-role key) are never used on the application's request path and never reach a client bundle.
- Android signing keys (`*.jks`, `*.keystore`, `keystore.properties`), `local.properties` and `google-services.json` are ignored and must never be committed.
- The repository is public: anything committed, even briefly, should be treated as published. If a secret is committed, rotate it; removing it from Git is not enough.

## Database changes

**From 2026-12-08, Alembic revisions in `backend/migrations/versions/` are the only source of truth for the schema** ([database migrations](architecture/system-architecture.md#database-migrations)); the Alembic environment is created in transition phase T1.

- No direct changes to a database.
- **Forward-only:** every `downgrade()` raises `NotImplementedError`; an applied revision is never edited; corrections are new revisions. Local databases are recreated rather than downgraded.
- Each revision sets an explicit `lock_timeout`. Initial schema uses ordinary transactional `CREATE INDEX`; `CREATE INDEX CONCURRENTLY` only where large, live tables justify it.
- Revisions run as `pebble_owner` over the direct connection, never through PgBouncer. They are tested on the local stack and in CI (upgrade from empty, stepwise upgrade) first; applying them to a hosted database needs explicit approval.
- RLS policies, functions, triggers, grants and complex constraints are written explicitly and reviewed; see the [function and RLS rules](architecture/architecture-transition-2026-12-08.md#56-row-level-security-and-function-security).

*Superseded 2026-12-08:* Supabase CLI SQL migrations in `supabase/migrations/` were the only source of truth, tested on the local Supabase stack.

## Financial changes

Any change to balances, transfers, budgets, or savings calculations should include:
- the intended invariant or rule;
- edge cases;
- tests that verify expected behaviour;
- notes on impact to historical records and analytics.

Monetary values use PostgreSQL `NUMERIC(19,4)`, Python `Decimal`, decimal strings in the API and `BigDecimal` in Kotlin; never floating point ([financial consistency](architecture/system-architecture.md#financial-consistency)).

## Branches

- `main` holds reviewed work. Do not commit to it directly.
- Use a short branch per piece of work, named after its milestone or type, for example `m4/preparation`, `docs/…`, `ux/…`, `feat/…`, `fix/…`.
- Merge through a pull request.

## Commit messages

Use clear, action-oriented messages, for example:
- `docs: clarify family space permissions`
- `chore: add repository hygiene files`
- `feat(api): add wallet creation endpoint`
- `fix(android): preserve transaction form state`
- `test(ledger): cover transfer balance invariants`

Before committing, run `git diff --check` (no whitespace errors) and keep relative Markdown links working.

## Testing

Test organisation and planned suites are described in [tests/README.md](../tests/README.md). Cross-component tests live in `tests/`; unit tests live inside each component.

## Suggested issue areas

Product research; UX and accessibility; Android; Web; Backend and database; Security and privacy; Testing and documentation.

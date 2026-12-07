# Contributing to Pebble

Pebble has completed product definition (M1) and low-fidelity UX (M2), and is starting the backend and data foundation (M4). See [milestones](planning/milestones.md) for the planned order.

## Working principles

- Keep product requirements and implementation aligned.
- Document changes that affect financial calculations, privacy, permissions, or data structure.
- Prefer small, reviewable changes.
- Do not commit secrets, API keys, service-role keys, personal financial data, or real user records.
- Use synthetic data for screenshots, demos, tests, and documentation.

## Repository layout

One monorepo ([system architecture](architecture/system-architecture.md#repository-structure)):

| Folder | Contents | Status |
|---|---|---|
| `backend/` | Python / FastAPI service | Placeholder; scaffolded in M4 stage A3 |
| `web/` | Next.js / TypeScript Web companion | Placeholder; scaffolded in M4 stage A6 |
| `android/` | Kotlin / Jetpack Compose Android app | Placeholder; scaffolded in M4 stage A5 |
| `supabase/` | Supabase CLI configuration and SQL migrations | Placeholder; set up in M4 stage A2 |
| `tests/` | Cross-component tests ([test organisation](../tests/README.md)) | Planned |
| `docs/` | Product, research, design, architecture and planning documentation | Active |

Each component folder has a README describing its responsibilities.

## Initial setup

1. Clone the repository and work on a branch (see [Branches](#branches)).
2. Use an editor that honours [`.editorconfig`](../.editorconfig): UTF-8, LF line endings, final newline, no trailing whitespace.
3. Line endings are fixed by [`.gitattributes`](../.gitattributes): LF for everything, CRLF only for Windows batch files. Windows users do not need `core.autocrlf` to get correct files.

**Planned tooling** (not yet required, because no project is scaffolded): Docker (for the local Supabase stack), the Supabase CLI, Python for the backend, Node.js and npm for the Web app, and Android Studio with its bundled JDK for the Android app. Exact versions and setup commands will be added here when each project is created in M4 stage A.

## Environment and secrets

- Real environment files (`.env`, `.env.*`, `*.env`) are ignored by Git. Commit only templates named `.env.example` (or `*.env.example`), containing placeholders, never real values.
- Development and production configuration are kept separate.
- The Supabase service-role key is never used on the application's request path and never reaches a client bundle.
- Android signing keys (`*.jks`, `*.keystore`, `keystore.properties`), `local.properties` and `google-services.json` are ignored and must never be committed.
- The repository is public: anything committed, even briefly, should be treated as published. If a secret is committed, rotate it; removing it from Git is not enough.

## Database changes

Supabase CLI SQL migrations in `supabase/migrations/` are the only source of truth for the schema. No Alembic or other migration tool; no direct changes to a database. A migration that has been applied is never edited; corrections are new migrations. Migrations are tested on the local Supabase stack first, and applying them to a hosted database needs explicit approval ([database migrations](architecture/system-architecture.md#database-migrations)).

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

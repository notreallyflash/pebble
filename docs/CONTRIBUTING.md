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
| `supabase/` | Supabase CLI configuration and SQL migrations | Local stack and baseline migration (M4 stage A2); see [supabase/README.md](../supabase/README.md) |
| `tests/` | Cross-component tests ([test organisation](../tests/README.md)) | Planned |
| `docs/` | Product, research, design, architecture and planning documentation | Active |

Each component folder has a README describing its responsibilities.

## Initial setup

1. Clone the repository and work on a branch (see [Branches](#branches)).
2. Use an editor that honours [`.editorconfig`](../.editorconfig): UTF-8, LF line endings, final newline, no trailing whitespace.
3. Line endings are fixed by [`.gitattributes`](../.gitattributes): LF for everything, CRLF only for Windows batch files. Windows users do not need `core.autocrlf` to get correct files.

### Toolchain (approved 2026-12-07)

| Tool | Version | Used for | Notes |
|---|---|---|---|
| Docker Desktop | current | Local Supabase stack | Must be running before `npm run db:start` |
| Node.js and npm | Node 22 | Root tooling and, later, the Web app | `npm ci` at the repository root |
| Supabase CLI | **3.5.0, exact** | Local stack, migrations, database tests | Root dev dependency; run through the npm scripts or `npx supabase`, never a global install |
| Python | 3.13 | Backend (from M4 stage A3) | Pinned in `backend/.python-version` |
| uv | current | Python environments and dependencies (from A3) | Windows: `winget install --id=astral-sh.uv -e` |
| Android Studio | current, with its bundled JDK | Android app (from A5) | Set `JAVA_HOME` only in the shell that runs Gradle; put the SDK path in the ignored `android/local.properties` (`sdk.dir=…`). Do not change permanent system environment variables |

### Local database

```sh
npm ci
npm run db:start   # local Supabase stack
npm run db:check   # blank-database reset, lint and database tests
```

Details, local URLs and the security configuration are in [supabase/README.md](../supabase/README.md). Commands for the backend, Web and Android projects are added when each is scaffolded.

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

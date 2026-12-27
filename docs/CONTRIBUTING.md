# Contributing to Pebble

Pebble has completed product definition (M1) and low-fidelity UX (M2), and is starting the backend and data foundation (M4). See [milestones](planning/milestones.md) for the planned order.

## Working principles

- Keep product requirements and implementation aligned.
- Document changes that affect financial calculations, privacy, permissions, or data structure.
- Prefer small, reviewable changes.
- Do not commit secrets, API keys, database credentials, personal financial data, or real user records.
- Use synthetic data for screenshots, demos, tests, and documentation.

> **Transitional (2026-12-08).** The product owner approved Neon PostgreSQL, SQLAlchemy, Alembic, first-party authentication and Vite + React for Web ([architecture transition record](architecture/architecture-transition-2026-12-08.md)). Transition phase T1 adds the new local stack (root `compose.yaml`, `infra/`), the Alembic baseline and the pytest database suite described under [Local database](#local-database). The retired A2 Supabase workflow is kept, renamed to `supabase:*`, only until T4. Add no new files under `supabase/migrations/`; every schema change is a reviewed Alembic revision.

## Repository layout

One monorepo ([system architecture](architecture/system-architecture.md#repository-structure)):

| Folder | Contents | Status |
|---|---|---|
| `backend/` | Python / FastAPI service: `app/`, Alembic (`alembic.ini`, `migrations/`), `tests/unit/`, `tests/integration/`, `tests/database/` | Alembic baseline, `pyproject.toml`/`uv.lock` and the database suite from T1; application foundation (`app/`) in T2; authentication (`app/auth/`) in T3, in progress (the uncommitted A3 skeleton is archived and superseded) |
| `web/` | Vite / React / TypeScript Web companion (Next.js superseded 2026-12-08) | Placeholder; scaffolded in transition phase T6 |
| `android/` | Kotlin / Jetpack Compose Android app | Placeholder; scaffolded in transition phase T6 |
| `supabase/` | Supabase CLI configuration and SQL migrations | **Retired 2026-12-08**; frozen until removal in transition phase T4; see [supabase/README.md](../supabase/README.md) |
| `infra/` | `db/bootstrap-roles.sql` (reviewed role provisioning), `db/pg_hba.conf` (local connection rules), `local/pgbouncer.ini`, `local/dbctl.py` (the runner behind `npm run db:*`) and the Git-ignored `local/.secrets/`; the root `compose.yaml` defines the local stack | Active from T1 |
| `tests/` | Cross-component tests, including `isolation/` ([test organisation](../tests/README.md)) | Structure only; suites from the M4 foundation |
| `docs/` | Product, research, design, architecture and planning documentation | Active |

Each component folder has a README describing its responsibilities.

## Initial setup

1. Clone the repository and work on a branch (see [Branches](#branches)).
2. Use an editor that honours [`.editorconfig`](../.editorconfig): UTF-8, LF line endings, final newline, no trailing whitespace.
3. Line endings are fixed by [`.gitattributes`](../.gitattributes): LF for everything, CRLF only for Windows batch files. Windows users do not need `core.autocrlf` to get correct files.

### Toolchain (approved 2026-12-07; Supabase CLI and Next.js rows superseded 2026-12-08)

| Tool | Version | Used for | Notes |
|---|---|---|---|
| Docker Desktop | current | Local stack: root `compose.yaml` (PostgreSQL 17, PgBouncer, Mailpit); the retired Supabase stack until T4 | Must be running before any local database command. The T1 stack is limited to about 700 MiB of memory |
| Node.js and npm | Node 22 | Root task runner (`npm run …`) and, later, the Web app | The T1 scripts need no npm packages. `npm ci` installs only the retired Supabase CLI |
| Supabase CLI | **3.5.0, exact** | *Retired:* A2 local stack only | Root dev dependency until T4; its scripts are renamed `supabase:*` (T1). Not used for new work |
| Python | 3.13 | Backend, migrations, tests and `infra/local/dbctl.py` | Pinned in `backend/.python-version` and `requires-python`; uv selects 3.13 even if another Python is the system default |
| uv | 0.13 or later (CI pins 0.13.13) | Python environments and dependencies | Windows: `winget install --id=astral-sh.uv -e`. Dependencies are locked in `backend/uv.lock` |
| Android Studio | current, with its bundled JDK | Android app (from T6) | Set `JAVA_HOME` only in the shell that runs Gradle; put the SDK path in the ignored `android/local.properties` (`sdk.dir=…`). Do not change permanent system environment variables |

### Local database

The local stack is Compose project **`pebble-local`** (root [`compose.yaml`](../compose.yaml)), with every host port bound to `127.0.0.1`:

| Service | Port | Used by |
|---|---:|---|
| PostgreSQL 17 (direct) | 56432 | Alembic and owner-side tests, as `pebble_owner`. `pebble_backend` is **rejected** here |
| PgBouncer (transaction pooling) | 56433 | The runtime role `pebble_backend`, which can connect only this way (from T2, the backend; now the database suite) |
| Mailpit SMTP | 56434 | Outgoing email in development (from T3) |
| Mailpit web UI | 56435 | <http://127.0.0.1:56435> |

All commands run from the repository root and work in Windows PowerShell 5.1, `cmd.exe` and POSIX shells. Each is a root npm script that calls [`infra/local/dbctl.py`](../infra/local/dbctl.py) through uv. Every Docker Compose call is pinned to `-f <repo>/compose.yaml --project-directory <repo> -p pebble-local`, so no other project is ever affected.

```sh
uv sync --locked --project backend   # once, and after dependency changes
npm run db:up          # create missing local secrets, check ports, start the stack and wait until healthy
npm run db:bootstrap   # roles, schemas, citext, timeouts and passwords (safe to re-run)
npm run db:migrate     # Alembic upgrade to head as pebble_owner over the direct port
npm run db:test        # restarts PgBouncer, then runs the pytest database and integration suites
```

| Script | What it does |
|---|---|
| `db:up` | Generates any missing credential file, refuses to start if a port is already in use (it never picks other ports or stops other projects), then `docker compose up --wait`. [Port check](#port-check) |
| `db:down` | Stops and removes this project's containers and network. **The data volume is kept** |
| `db:status`, `db:logs` | Container state; the last 200 log lines (`npm run db:logs -- pgbouncer` for one service) |
| `db:bootstrap` | Runs [`infra/db/bootstrap-roles.sql`](../infra/db/bootstrap-roles.sql) as the platform administrator, sets the role passwords, syncs the PgBouncer auth file and restarts PgBouncer |
| `db:migrate` | `alembic upgrade heads`, then checks that the database is at head. `-- --stepwise` upgrades one revision at a time |
| `db:test` | **Restarts the PgBouncer container** (open pooled connections are dropped; data is untouched) so every pooled server session is new, then runs `backend/tests/database/` and `backend/tests/integration/`. Needs PostgreSQL, PgBouncer and Mailpit running |
| `db:check` | Stack healthy, database at head, then `db:test` (so it also restarts PgBouncer). It never resets or changes data |
| `db:reset` | **Destructive.** See [Resetting](#resetting-the-local-database) |
| `lint` | `ruff format --check`, `ruff check` and `mypy --strict` (backend and `infra/local`) |
| `test:unit` | `backend/tests/unit/` (no database needed) |

#### Local credentials

- `db:up` creates `infra/local/.secrets/` (Git-ignored), with random 256-bit passwords from Python's `secrets` module for the local administrator (`postgres`), `pebble_owner` and `pebble_backend`, plus `pgbouncer/userlist.txt`. From T3 it also holds the application's three authentication keys (`rate_limit_hmac_key`, `email_token_key`, `csrf_key`), which the runner passes to the test process as `PEBBLE_*` variables. Files are created only when missing and are **reused across restarts and resets**; nothing rotates them automatically. On Windows the folder is limited to your account and SYSTEM; elsewhere it is mode `0700`.
- No password appears in Git, in SQL files, on a command line, in container environment variables or in output. PostgreSQL reads the administrator password through a Compose file secret (`POSTGRES_PASSWORD_FILE`).
- Role passwords are set with psql's `\password` (libpq computes the SCRAM-SHA-256 verifier) inside the postgres container, with statement logging off. The stored `pebble_backend` verifier is then copied unchanged into PgBouncer's auth file. Only `pebble_backend` is listed there, so `pebble_owner` cannot connect through PgBouncer.
- To use a credential yourself (for example with a GUI client on port 56432), read it from the file. Do not paste it into scripts, issues or chat.
- **Rotating an application role's password** (`pebble_owner` or `pebble_backend`): delete only that role's file, run `npm run db:up` to generate a new one, then `npm run db:bootstrap`, which sets the role's password from its file. For `pebble_backend` the bootstrap also updates PgBouncer's auth file and restarts PgBouncer. Until it finishes, that role cannot log in with the new file.
- **The administrator (`postgres`) password is different: do not delete its file to rotate it.** PostgreSQL reads that file only when it initialises an empty data volume, and neither `db:up` nor `db:bootstrap` changes the stored password. Deleting the file would only leave it out of step with the database. There is no command for rotating this password.
- The three authentication keys are not database passwords; [what changing one invalidates](../backend/README.md#authentication-foundation-t3-in-progress) is described with the backend.
- **Docker Desktop limitation:** the folder's Windows permissions do not carry into containers. Inside them, the mounted administrator password file and the PgBouncer auth file are readable by any process in that container, and Docker Desktop's Linux VM can read them. This is accepted for local development only: Docker access is equivalent to administrator access on the machine, and these credentials exist only for `pebble-local`.
- `backend/.env.local` belongs to the retired Supabase stack until T4. The new stack does not use it.

#### Resetting the local database

`npm run db:reset` deletes **only** the `pebble-local_pgdata` volume. It lists every volume labelled with project `pebble-local`, plus any volume named exactly `pebble-local_pgdata`, and requires each to carry the Compose labels project `pebble-local` and volume `pgdata`. The order is fixed:

1. Confirm (below).
2. Create any missing credential file; existing ones are reused.
3. Check the volume inventory.
4. Stop `pebble-local` (`docker compose down`; volumes are kept).
5. Check that every host port is free ([port check](#port-check)).
6. Check the volume inventory again.
7. Remove `pebble-local_pgdata`, and nothing else.
8. Recreate the stack, bootstrap and migrate (pass `-- --no-migrate` to stop after the bootstrap).

It refuses, removing nothing, if any volume is unexpected or cannot be inspected. If a port is still taken after the stack has stopped, it refuses **before** removing the volume: the stack stays down and the data is kept. Free the port, then run `db:reset` again, or `db:up` to keep the existing data. It asks you to type `pebble-local` to confirm. Without a terminal it refuses unless `CI=true` and `--yes` are both set. It never uses `docker volume prune` and never regenerates credentials. Fresh-database and stepwise-upgrade checks run in CI's disposable environment.

#### Port check

`db:up` and `db:reset` treat a port as taken if something accepts connections on it, if another socket holds it, or if binding it is not permitted (for example, a Windows excluded port range). They never pick other ports. Any other error while checking stops the command rather than being read as free or taken. On Linux and macOS the check binds with `SO_REUSEADDR`, as Docker does, so `TIME_WAIT` connections that a stopped stack leaves on its own ports do not count as taken. A real listener still does. On Windows the check binds with `SO_EXCLUSIVEADDRUSE`. `SO_REUSEPORT` is never used.

#### Connection rules

PostgreSQL reads its host-based authentication rules from [`infra/db/pg_hba.conf`](../infra/db/pg_hba.conf), not from the data volume. `pebble_backend` is accepted only from PgBouncer's fixed address (`10.213.88.10` on the `db` network, `10.213.88.0/24`), so the runtime role cannot bypass the pooler. Connections through the published port arrive from the network gateway and are refused for that role. `pebble_owner` and the local administrator use SCRAM-SHA-256 over TCP; inside the container the socket uses `peer`. If `10.213.88.0/24` collides with a network on your machine, `npm run db:up` fails without starting anything; report it rather than editing the address in only one file.

A stack started before this rule existed keeps its old network. Run `npm run db:down`, then `npm run db:up`. The data volume and credentials are kept; no reset or bootstrap is needed.

#### Retired Supabase stack (until T4)

```sh
npm run supabase:start   # retired A2 local Supabase stack; not for new work
npm run supabase:check   # retired: reset, lint and pgTAP tests
```

Both stacks can run at the same time: the Supabase stack uses ports 56420–56429. Details are in [supabase/README.md](../supabase/README.md). Commands for the Web and Android projects are added when each is scaffolded.

## Environment and secrets

- Real environment files (`.env`, `.env.*`, `*.env`) are ignored by Git. Commit only templates named `.env.example` (or `*.env.example`), containing placeholders, never real values.
- Local database credentials live only in the Git-ignored `infra/local/.secrets/` (see [Local credentials](#local-credentials)). CI generates throwaway credentials per run; it has no repository secrets.
- Development and production configuration are kept separate.
- Privileged database credentials (the owner/migration role; previously the Supabase service-role key) are never used on the application's request path and never reach a client bundle. The backend's settings have no field for the owner URL, and the local runner removes `PEBBLE_MIGRATION_DATABASE_URL` from every pytest process (test fixtures get the owner URL only as `PEBBLE_TEST_OWNER_URL`).
- The backend reads configuration only from `PEBBLE_*` environment variables, never from a dotenv file.
- Android signing keys (`*.jks`, `*.keystore`, `keystore.properties`), `local.properties` and `google-services.json` are ignored and must never be committed.
- The repository is public: anything committed, even briefly, should be treated as published. If a secret is committed, rotate it; removing it from Git is not enough.

## Database changes

**From 2026-12-08, Alembic revisions in `backend/migrations/versions/` are the only source of truth for the schema** ([database migrations](architecture/system-architecture.md#database-migrations)). The baseline revision (T1) sets schema privileges, the global default privileges and `app.current_user_id()`.

- No direct changes to a database.
- **Forward-only:** every `downgrade()` raises `NotImplementedError`; an applied revision is never edited; corrections are new revisions. Local databases are recreated rather than downgraded.
- Each revision begins with `op.execute("SET LOCAL lock_timeout = '…'")`. The revision template ([`script.py.mako`](../backend/migrations/script.py.mako)) starts every revision with this, and a unit test enforces it along with the `NotImplementedError` downgrade. Initial schema uses ordinary transactional `CREATE INDEX`; `CREATE INDEX CONCURRENTLY` only where large, live tables justify it.
- Create a revision with `uv run --locked --directory backend alembic revision -m "short description"`. Review the file line by line; autogenerate is a drafting aid only. `migrations/env.py` refuses any URL that is not `pebble_owner` on the direct port, and runs online only (no `--sql`).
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

## Backend endpoints

- Endpoints and dependencies that use the database (`session: DbSession`) are plain `def`, never `async def`: SQLAlchemy is synchronous, and FastAPI runs `def` endpoints in a thread pool. The application refuses to start otherwise.
- Raise errors (`Problem`, `HTTPException`); never return error bodies. Every error is `application/problem+json`.
- Never take a user ID from headers, cookies, query parameters or bodies: identity comes only from the authentication layer (T3).
- If an endpoint changes the API, run `npm run openapi` and commit `backend/openapi.json`.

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

Before opening a pull request, run `npm run lint`, `npm run test:unit`, `npm run openapi:check` and, with the stack up, `npm run db:check` (database and integration suites). If you changed the API, run `npm run openapi` and commit the regenerated `backend/openapi.json`. CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs the same checks on every pull request and on pushes to `main`, plus `uv lock --check`. It also runs an upgrade from an empty database and a stepwise upgrade on a disposable copy of the stack. Its first run on GitHub (PR #9, 2026-12-08) failed at the reset step because of a port-check defect, since corrected.

## Suggested issue areas

Product research; UX and accessibility; Android; Web; Backend and database; Security and privacy; Testing and documentation.

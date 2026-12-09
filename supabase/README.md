# supabase

> **Retired on 2026-12-08.** The product owner approved Neon PostgreSQL with **Alembic** as the only migration system ([architecture transition record](../docs/architecture/architecture-transition-2026-12-08.md)). This folder is frozen: add no new migrations here, and never apply these files to Neon. It stays until its approved removal (transition phase T4). The rest of this README describes stage A2 as it was built and is kept as a historical record.

> **Commands changed in T1 (2026-12-08).** The Supabase scripts were renamed to `supabase:*` and are shown that way below. The `db:*` scripts now operate on the new local stack (Compose project `pebble-local`), not on Supabase; see [CONTRIBUTING](../docs/CONTRIBUTING.md#local-database). The Supabase CLI dependency, this folder and the local Supabase containers and volume are retained, unchanged, until their approved removal in transition phase T4.

Supabase CLI project: local development configuration and SQL migrations ([database migrations](../docs/architecture/system-architecture.md#database-migrations)).

**Status:** M4 stage A2. Local stack, baseline migration (roles, schema and grants; no application tables) and baseline database tests. **No hosted Supabase project is linked** from this repository, and nothing here has been applied to a hosted database.

## Contents

| Path | Purpose |
|---|---|
| `config.jsonc` | Local stack configuration (Supabase CLI 3.5.0 uses JSONC instead of the older `config.toml`) |
| `migrations/` | SQL migrations, the single source of truth for the schema |
| `tests/database/` | pgTAP database tests, run with `supabase test db` |
| `seed.sql` | Local-only seed data (empty; synthetic data only) |
| `.gitignore` | CLI working files (`.temp/`, `.branches/`) and local env files |

## Local setup

Requirements: Docker Desktop running, Node.js 22 and npm. The Supabase CLI is pinned to **3.5.0** as a root development dependency; do not use a globally installed CLI.

From the repository root:

```sh
npm ci                    # installs the pinned Supabase CLI
npm run supabase:start    # starts the local Supabase stack (first run pulls Docker images)
npm run supabase:check    # db reset, db lint and pgTAP tests from a blank database
npm run supabase:status   # local URLs; prints local-only keys, do not paste them anywhere
npm run supabase:stop
```

Local services: API gateway and Auth `http://127.0.0.1:56421` (Auth at `/auth/v1`), database `127.0.0.1:56422`, Studio `http://127.0.0.1:56423`, email inbox (Mailpit) `http://127.0.0.1:56424`.

Pebble uses ports **56420–56429** instead of the CLI defaults (54320–54329), because Windows can reserve the default range for Hyper-V. If a port is refused, check `netsh interface ipv4 show excludedportrange protocol=tcp` and pick another free block in `config.jsonc`.

## Security configuration (approved 2026-12-07)

- **Data API disabled.** PostgREST is off (`api.enabled = false`), no schema is exposed (`api.schemas = []`) and new tables are not auto-exposed. Clients use Supabase Auth only; all application data goes through the FastAPI backend.
- **`app` schema** holds application tables (from M4 foundation). It is never exposed, and `anon`, `authenticated` and `service_role` have no privileges on it. Default privileges grant nothing automatically: every object gets explicit grants in its own migration. Accidental objects in `public` are not granted to `anon` or `authenticated` either.
- **`pebble_backend` role:** the FastAPI request path connects as this role. It has `NOBYPASSRLS`, is not a superuser, cannot create roles or databases, does not inherit privileges, owns no objects and cannot create objects in `app` or `public`. It can read the request's transaction-local JWT claims (`request.jwt.claims`) but has no access to the `auth` schema. The helper that exposes the user ID to RLS policies is added with the RLS work (M4 A3/B2). Its password is **not** in Git; it is set per environment outside migrations (configured in M4 stage A3). The service-role key is never used on the request path.
- **Email confirmation required** (`auth.email.enable_confirmations = true`). Locally, confirmation emails are captured by the email inbox at `http://127.0.0.1:56424`; nothing is sent.
- Realtime, Storage, Edge Functions and Analytics are disabled because Pebble does not use them.

## Rules

- SQL migrations in `supabase/migrations/` are the single source of truth for the schema: tables, constraints, indexes, functions, triggers and RLS policies. Alembic or any other migration tool is not used.
- Changes are made only through new migration files (`npx supabase migration new <name>`). A migration that has been applied is never edited; a fix is a new migration.
- A fresh database must build from the migrations alone, locally and in CI (`npm run supabase:check`; named `db:check` before T1).
- Migrations are tested locally first. Linking a hosted project or applying migrations to a hosted database needs explicit approval.
- `supabase/.temp/`, `supabase/.branches/` and real environment files are ignored by Git.

Database and RLS tests live in `supabase/tests/database/` ([test organisation](../tests/README.md)).

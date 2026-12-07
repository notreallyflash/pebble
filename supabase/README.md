# supabase

Supabase CLI project: local development configuration and SQL migrations ([database migrations](../docs/architecture/system-architecture.md#database-migrations)).

**Status:** placeholder (M4 stage A1). The Supabase CLI project (`config.toml`, `migrations/`, database tests) is created in M4 stage A2. No hosted Supabase project is linked from this repository.

Rules (approved 2026-12-06):
- SQL migrations in `supabase/migrations/` are the single source of truth for the schema: tables, constraints, indexes, functions, triggers and RLS policies. Alembic or any other migration tool is not used.
- Changes are made only through new migration files. A migration that has been applied is never edited; a fix is a new migration.
- A fresh database must build from the migrations alone, locally and in CI.
- Migrations are tested locally first. Applying migrations to a hosted database needs explicit approval.
- CLI working files (`supabase/.temp/`, `supabase/.branches/`) and real environment files are ignored.

Database and RLS tests will live in `supabase/tests/` ([test organisation](../tests/README.md)).

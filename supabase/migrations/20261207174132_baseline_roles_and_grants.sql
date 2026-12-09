-- Pebble M4 stage A2: baseline roles, schema and grants.
--
-- No application tables. Approved decisions (2026-12-07):
--   * The backend connects as a dedicated role, pebble_backend, with NOBYPASSRLS. It owns no
--     application objects and receives only the privileges each later migration grants explicitly.
--   * Application tables are not reachable through the Supabase Data API: they live in the `app`
--     schema, which is never exposed, and anon/authenticated/service_role get no privileges on it.
--   * The service-role key is never used on the request path.
-- The role has no password here. A password is set per environment, outside migrations and Git.

-- ---------------------------------------------------------------------------
-- Extensions
-- ---------------------------------------------------------------------------

-- Case-insensitive email matching for invitations (M4 foundation).
create extension if not exists citext with schema extensions;

-- ---------------------------------------------------------------------------
-- Backend role
-- ---------------------------------------------------------------------------

do $$
begin
  if not exists (select 1 from pg_catalog.pg_roles where rolname = 'pebble_backend') then
    create role pebble_backend
      login
      nosuperuser
      nocreatedb
      nocreaterole
      noinherit
      noreplication
      nobypassrls;
  end if;
end
$$;

-- Attributes are not re-asserted with ALTER ROLE: on Supabase the migration role (postgres) is not a
-- superuser and may not alter these attributes. The database tests verify them on every run
-- (supabase/tests/database/000_baseline.test.sql) and fail if the role could bypass RLS.

-- Let the migration/admin role step down into pebble_backend (SET ROLE) without inheriting its
-- privileges, so database tests can run statements exactly as the backend would. This grants
-- pebble_backend nothing.
grant pebble_backend to postgres with inherit false, set true;

comment on role pebble_backend is
  'Pebble FastAPI request path. NOBYPASSRLS; owns no application objects; privileges are granted explicitly per object.';

-- ---------------------------------------------------------------------------
-- Application schema
-- ---------------------------------------------------------------------------

create schema if not exists app authorization postgres;

comment on schema app is
  'Pebble application tables. Never exposed through the Supabase Data API. Accessed only through the FastAPI backend as pebble_backend, under RLS.';

revoke all on schema app from public;
revoke all on schema app from anon, authenticated, service_role;

-- The backend may resolve objects in `app` but may not create anything there.
grant usage on schema app to pebble_backend;

-- Future objects created by postgres (the migration role) in `app` grant nothing by default.
-- Each table, sequence and function receives explicit grants in its own migration.
alter default privileges for role postgres in schema app revoke all on tables from public;
alter default privileges for role postgres in schema app revoke all on sequences from public;
alter default privileges for role postgres in schema app revoke all on functions from public;
alter default privileges for role postgres in schema app revoke all on tables from anon, authenticated, service_role;
alter default privileges for role postgres in schema app revoke all on sequences from anon, authenticated, service_role;
alter default privileges for role postgres in schema app revoke all on functions from anon, authenticated, service_role;

-- ---------------------------------------------------------------------------
-- Public schema: no accidental exposure
-- ---------------------------------------------------------------------------
-- Supabase grants anon/authenticated/service_role access to new objects in `public` by default.
-- Pebble keeps no application objects in `public`; if one is created by mistake it gets no grants.

alter default privileges for role postgres in schema public revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on functions from anon, authenticated;

-- ---------------------------------------------------------------------------
-- RLS claims
-- ---------------------------------------------------------------------------
-- The backend sets the request's JWT claims transaction-locally (set_config('request.jwt.claims',
-- ..., true)). pebble_backend gets no access to the `auth` schema: the migration role cannot grant
-- it (it holds USAGE on `auth` without grant option), and the backend must not read auth tables.
-- The helper that exposes the authenticated user ID to RLS policies is added with the RLS work
-- (M4 stage A3/B2), not here.

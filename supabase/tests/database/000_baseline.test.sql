-- M4 stage A2 baseline: backend role, application schema, grants and Data API exposure.
-- Runs inside one transaction and rolls back; objects created here never persist.
begin;
create extension if not exists pgtap with schema extensions;
set local search_path = extensions, public;

select plan(28);

-- Backend role attributes --------------------------------------------------------------------

select has_role('pebble_backend', 'pebble_backend role exists');
select is((select rolbypassrls from pg_roles where rolname = 'pebble_backend'), false,
  'pebble_backend does not bypass RLS');
select is((select rolsuper from pg_roles where rolname = 'pebble_backend'), false,
  'pebble_backend is not a superuser');
select is((select rolcreaterole or rolcreatedb or rolreplication from pg_roles where rolname = 'pebble_backend'), false,
  'pebble_backend cannot create roles or databases, or replicate');
select is((select rolinherit from pg_roles where rolname = 'pebble_backend'), false,
  'pebble_backend does not inherit privileges');
select ok(not pg_has_role('pebble_backend', 'service_role', 'MEMBER'),
  'pebble_backend is not a member of service_role');
select ok(not pg_has_role('pebble_backend', 'postgres', 'MEMBER'),
  'pebble_backend is not a member of postgres');
select ok(not pg_has_role('pebble_backend', 'authenticated', 'MEMBER'),
  'pebble_backend is not a member of authenticated');

-- Ownership ----------------------------------------------------------------------------------

select is(
  (select count(*)::int from pg_class c join pg_roles r on r.oid = c.relowner where r.rolname = 'pebble_backend'),
  0, 'pebble_backend owns no tables, views or sequences');
select is(
  (select count(*)::int from pg_proc p join pg_roles r on r.oid = p.proowner where r.rolname = 'pebble_backend'),
  0, 'pebble_backend owns no functions');
select is(
  (select count(*)::int from pg_namespace n join pg_roles r on r.oid = n.nspowner where r.rolname = 'pebble_backend'),
  0, 'pebble_backend owns no schemas');

-- Application schema -------------------------------------------------------------------------

select has_schema('app', 'application schema exists');
select is((select nspowner::regrole::text from pg_namespace where nspname = 'app'), 'postgres',
  'app schema is owned by postgres, not the backend role');
select ok(has_schema_privilege('pebble_backend', 'app', 'USAGE'), 'pebble_backend can use app');
select ok(not has_schema_privilege('pebble_backend', 'app', 'CREATE'), 'pebble_backend cannot create in app');
select ok(not has_schema_privilege('anon', 'app', 'USAGE'), 'anon cannot use app');
select ok(not has_schema_privilege('authenticated', 'app', 'USAGE'), 'authenticated cannot use app');
select ok(not has_schema_privilege('service_role', 'app', 'USAGE'), 'service_role cannot use app');
select ok(not has_schema_privilege('pebble_backend', 'public', 'CREATE'), 'pebble_backend cannot create in public');

-- Default privileges: a future table in app is granted to nobody automatically ---------------

create table app.__a2_probe (id int primary key);
select ok(not has_table_privilege('anon', 'app.__a2_probe', 'SELECT'), 'new app table: no anon SELECT');
select ok(not has_table_privilege('authenticated', 'app.__a2_probe', 'SELECT,INSERT,UPDATE,DELETE'),
  'new app table: no authenticated access');
select ok(not has_table_privilege('pebble_backend', 'app.__a2_probe', 'SELECT,INSERT,UPDATE,DELETE'),
  'new app table: no backend access until explicitly granted');

-- An accidental table in public is not exposed to anon/authenticated either.
create table public.__a2_probe (id int primary key);
select ok(not has_table_privilege('anon', 'public.__a2_probe', 'SELECT,INSERT,UPDATE,DELETE'),
  'new public table: no anon access');
select ok(not has_table_privilege('authenticated', 'public.__a2_probe', 'SELECT,INSERT,UPDATE,DELETE'),
  'new public table: no authenticated access');

-- No application objects exist in public at all (only tables created by this test).
select is(
  (select count(*)::int from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'public' and c.relkind in ('r', 'p', 'v', 'm') and c.relname <> '__a2_probe'),
  0, 'public schema contains no tables or views');

-- RLS claims: the backend role can read the request's JWT claims, transaction-locally ---------

select ok(not has_schema_privilege('pebble_backend', 'auth', 'USAGE'),
  'pebble_backend has no access to the auth schema');

select set_config('request.jwt.claims',
  '{"sub":"00000000-0000-4000-8000-000000000001","role":"authenticated"}', true);
-- Read the claims as pebble_backend (which cannot see pgTAP in `extensions`), then assert.
set local role pebble_backend;
select set_config('pebble_test.sub_as_backend',
  current_setting('request.jwt.claims', true)::jsonb ->> 'sub', true);
reset role;
select is(current_setting('pebble_test.sub_as_backend'), '00000000-0000-4000-8000-000000000001',
  'pebble_backend reads the transaction-local JWT claims');

select has_extension('extensions', 'citext', 'citext extension is installed in the extensions schema');

select * from finish();
rollback;

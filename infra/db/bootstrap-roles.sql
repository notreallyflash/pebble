-- Pebble database bootstrap (transition phase T1).
--
-- Runs as the PLATFORM ADMINISTRATOR, never as pebble_owner or pebble_backend.
-- Locally: infra/local/dbctl.py pipes this file to psql inside the postgres
-- container (socket, peer authentication) in a single transaction.
--
-- Contains NO passwords. Role passwords are provisioned separately by dbctl.py
-- with psql's \password meta-command (client-side SCRAM-SHA-256), so neither a
-- plaintext password nor a verifier ever appears in a SQL file or a server log.
--
-- Safe to re-run: every statement creates or reconciles to the approved state.
-- Source of truth: docs/architecture/architecture-transition-2026-12-08.md §5.

\set ON_ERROR_STOP on

-- 1. Application roles -------------------------------------------------------

DO $bootstrap$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'pebble_owner') THEN
        CREATE ROLE pebble_owner;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'pebble_backend') THEN
        CREATE ROLE pebble_backend;
    END IF;
END
$bootstrap$;

-- Exact approved attributes, reapplied on every run.
ALTER ROLE pebble_owner
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS
    CONNECTION LIMIT -1;
ALTER ROLE pebble_backend
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS
    CONNECTION LIMIT -1;

-- Zero role memberships in either direction. NOINHERIT alone would still allow
-- SET ROLE to a granted role, so any membership found is revoked.
DO $bootstrap$
DECLARE
    m record;
BEGIN
    FOR m IN
        SELECT r.rolname AS granted_role, u.rolname AS member_role, g.rolname AS grantor_role
        FROM pg_catalog.pg_auth_members AS am
        JOIN pg_catalog.pg_roles AS r ON r.oid = am.roleid
        JOIN pg_catalog.pg_roles AS u ON u.oid = am.member
        JOIN pg_catalog.pg_roles AS g ON g.oid = am.grantor
        WHERE r.rolname IN ('pebble_owner', 'pebble_backend')
           OR u.rolname IN ('pebble_owner', 'pebble_backend')
    LOOP
        EXECUTE pg_catalog.format(
            'REVOKE %I FROM %I GRANTED BY %I CASCADE',
            m.granted_role, m.member_role, m.grantor_role
        );
    END LOOP;
END
$bootstrap$;

-- 2. Runtime-role timeouts (§5.8) --------------------------------------------
-- Applied to pebble_backend only. They take effect on NEW server sessions;
-- dbctl.py restarts PgBouncer after bootstrap so no pooled session keeps old values.

ALTER ROLE pebble_backend SET statement_timeout = '15s';
ALTER ROLE pebble_backend SET lock_timeout = '3s';
ALTER ROLE pebble_backend SET idle_in_transaction_session_timeout = '30s';

-- 3. Database-level privileges -------------------------------------------------
-- PUBLIC loses the default CONNECT and TEMPORARY; each role gets CONNECT only.
-- Neither application role receives CREATE or TEMPORARY on the database.

DO $bootstrap$
BEGIN
    EXECUTE pg_catalog.format('REVOKE ALL ON DATABASE %I FROM PUBLIC', pg_catalog.current_database());
    EXECUTE pg_catalog.format(
        'REVOKE ALL ON DATABASE %I FROM pebble_owner, pebble_backend', pg_catalog.current_database()
    );
    EXECUTE pg_catalog.format(
        'GRANT CONNECT ON DATABASE %I TO pebble_owner, pebble_backend', pg_catalog.current_database()
    );
END
$bootstrap$;

-- 4. public schema and citext -------------------------------------------------
-- Decision (T1): citext lives in public, installed by the platform administrator.
-- No fourth application schema is introduced for extensions.

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM pebble_owner, pebble_backend;
GRANT USAGE ON SCHEMA public TO pebble_owner, pebble_backend;

CREATE EXTENSION IF NOT EXISTS citext WITH SCHEMA public;

DO $bootstrap$
BEGIN
    IF NOT EXISTS (
        SELECT
        FROM pg_catalog.pg_extension AS e
        JOIN pg_catalog.pg_namespace AS n ON n.oid = e.extnamespace
        WHERE e.extname = 'citext' AND n.nspname = 'public'
    ) THEN
        RAISE EXCEPTION 'citext is installed outside schema public; refusing to continue';
    END IF;
END
$bootstrap$;

-- 5. Application schemas ----------------------------------------------------------
-- Owned by pebble_owner. PUBLIC revocations, runtime USAGE grants, default
-- privileges and all objects are created by the Alembic baseline, connected as
-- pebble_owner.

CREATE SCHEMA IF NOT EXISTS app AUTHORIZATION pebble_owner;
CREATE SCHEMA IF NOT EXISTS app_auth AUTHORIZATION pebble_owner;
CREATE SCHEMA IF NOT EXISTS pebble_migrations AUTHORIZATION pebble_owner;

ALTER SCHEMA app OWNER TO pebble_owner;
ALTER SCHEMA app_auth OWNER TO pebble_owner;
ALTER SCHEMA pebble_migrations OWNER TO pebble_owner;

-- The runtime role never gets the migration schema.
REVOKE ALL ON SCHEMA pebble_migrations FROM pebble_backend;

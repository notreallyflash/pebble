# Backend integration tests

Tests that run the FastAPI application against the real local stack, with the runtime
role `pebble_backend` through PgBouncer (transition phase T2 onwards). They run with the
database suite: `npm run db:test` (or `npm run db:check`). To run only these:
`npm run db:test -- -- tests/integration`.

- `test_startup_guard.py`: the guard accepts the real runtime role, returns its connection,
  and refuses the owner; the engine refuses an owner URL; the app starts and disposes.
- `test_request_lifecycle.py`: identity is transaction-local and never leaks across pooled
  connections. The test pins one of PgBouncer's two server connections with an open read-only
  runtime transaction, so every application request must reuse the other one. It asserts that
  reuse (one backend PID for every request) before checking that each request saw only its own
  identity or none. Headers, query parameters and cookies cannot set the identity (in T2 this
  holds trivially, since no identity source exists; the test guards T3's authentication).
  Commit, rollback and a
  failed commit are observed from another session with `LISTEN`/`NOTIFY`; statement and lock
  timeouts and pool exhaustion map to 503 problems.
- `test_auth_sessions.py` (T3 B2): sign-in on both routes, transport separation, Origin and
  CSRF, generic failures, rate limits before Argon2, session expiry and refresh, sign-out, identity
  binding and connection discipline, through the real application.
- `test_auth_races.py` (T3 B2): the session cap and the reset-versus-sign-in re-check under
  concurrency, on separate real connections, waiting on database lock facts rather than sleeps.
- `test_security_boundaries.py`: the test process has no `PEBBLE_MIGRATION_DATABASE_URL`, and the
  owner password is held only by `PEBBLE_TEST_OWNER_URL` (for the owner fixtures); privileged statements
  fail as bare 500 problems without database details and leave nothing behind; the pool is
  healthy afterwards.

In the T2 tests every statement is read-only, refused, or rolled back; nothing persists. The T3 tests commit random `@example.com` accounts, their sessions and rate-limit rows for random test IPs as the runtime role, and delete exactly those rows afterwards. The owner login is
used only for direct catalog checks and to listen for notifications. RLS isolation of
application data is not tested here yet: T2 has no application tables (M4).

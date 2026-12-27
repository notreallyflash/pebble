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
  identity or none (real bearer sessions since T3 B2). Headers, query parameters and cookies
  cannot set the identity.
  Commit, rollback and a
  failed commit are observed from another session with `LISTEN`/`NOTIFY`; statement and lock
  timeouts and pool exhaustion map to 503 problems.
- `test_auth_sessions.py` (T3 B2): sign-in on both routes, transport separation, Origin and
  CSRF, generic failures, rate limits before Argon2, session expiry and refresh, sign-out, identity
  binding and connection discipline, through the real application.
- `test_auth_races.py` (T3 B2): the session cap and the reset-versus-sign-in re-check under
  concurrency, on separate real connections, waiting on database lock facts rather than sleeps.
- `test_auth_registration.py` (T3 B3): email-only registration (identical answers for new,
  pending, verified and disabled addresses; a submitted password refused; rate limits; the
  `202` only after the stored request commits, a `500` when that insert fails, and a failed
  processing attempt rolled back and retried), the account pre-hijacking attack, the link
  check (discloses and consumes nothing), password creation (one use, one generic refusal,
  policy, HIBP and busy hashing leave the link usable, rollback after each write, no
  connection held while hashing), resend, and the public-route transport rules (any `Authorization` refused, Origin and
  `Sec-Fetch-Site` for browser requests).
- `test_auth_password_lifecycle.py` (T3 B3): reset request and completion, password change
  over cookie and bearer (Origin, CSRF, wrong current password, concurrent change `409`,
  sessions revoked or kept), and connection discipline on the real request engine: no
  connection checked out during Argon2 or HIBP, one at a time.
- `test_auth_outbox.py` (T3 B3): the dispatcher with real rows: claims bounded by the batch,
  leases and their expiry, concurrent dispatchers on disjoint rows without waiting,
  refusals, retries and `dead`, a crash between sending and marking (same `Message-ID`),
  SMTP delivery to Mailpit and links that verify and reset, and the worker end to end.
- `test_auth_lifecycle_races.py` (T3 B3): concurrent registration, password creation (against
  itself, a resend, a registration, a reset and the account's deletion), issuance,
  reset completion, reset or change against sign-in, concurrent changes, reset against change,
  and the session cap keeping exactly the most recently used sessions.
- `test_auth_maintenance.py` (T3 B3): each maintenance task on backdated rows (the strict
  seven-day boundary, accounts kept by a live verification link, verified and locked accounts, a verification committed under the lock,
  cascades, current rate-limit windows, unfinished outbox rows, live tokens, current
  sessions), batch and pass bounds, two concurrent passes on disjoint rows, and the worker.
- `test_auth_intake.py` (T3 B3, durable intake): processing commits the account work and
  the request's completion together, and a failure rolls both back; concurrent claims never
  share a request; a lease blocks a second claim; crash recovery after the lease, with the
  stale worker unable to complete, retry or give up the new claim; a worker slower than its
  lease is overtaken and does nothing; no claim after a stop, and unprocessed claims handed
  back mid-pass; the last attempt (also after a crash) deletes the request with an
  `auth.request.failed` event and no secret in the logs; expiry deletes with an event and
  skips a request a worker holds; the real worker loop without SMTP leaves the intent
  pending; every route stores the request without reading accounts.
- `test_auth_test_isolation.py` (T3 B3): rows planted before the fence (an old unverified
  account with a due email, an expired rate-limit window, an expired and a due stored
  request) survive the real dispatcher, an unrestricted intake claim and the maintenance
  pass, while the test's own equivalent rows are processed.
- `test_auth_migration_upgrade.py` (T3 B3): revision `7c1f0b9a52de` applied to a database that
  holds a waiting registration and an unverified account with a live link, in a throwaway
  database created beside `pebble` and dropped afterwards: only `password_hash` and its two
  checks go, every row survives, and both registrations can be completed with a new password
  (the one submitted before is refused). The services run as `pebble_owner` there, because
  `pebble_backend` may connect only to `pebble`.
- `test_auth_timing.py` (T3 B3): timing of registration, resend and reset request for every
  account state, at service level (accept and process) and over real HTTP (uvicorn: only
  the intake before the `202`; the stored requests are processed afterwards and their
  outcomes checked), with production Argon2id; `-s` prints n, median, P90 and P(slower). The
  HTTP tests require the 95% interval of P(slower) to lie within 0.35 to 0.65 for every path.
  Passed in private CI on 2026-12-27; not run locally since revision `3d86e34029a5` was applied.
- `test_security_boundaries.py`: the test process has no `PEBBLE_MIGRATION_DATABASE_URL`, and the
  owner password is held only by `PEBBLE_TEST_OWNER_URL` (for the owner fixtures); privileged statements
  fail as bare 500 problems without database details and leave nothing behind; the pool is
  healthy afterwards.

In the T2 tests every statement is read-only, refused, or rolled back; nothing persists. The T3 tests commit random `@example.com` accounts (with their credentials, sessions, tokens and outbox rows) and rate-limit rows for random test IPs as the runtime role, and delete exactly those rows afterwards; Mailpit messages they send are deleted by ID. Stored requests are processed only by ID (`only=`), never globally. The maintenance pass and the email dispatcher are global by design; their tests run behind a fence (`foreign_rows_fenced`) that locks every pre-existing `app_auth` row, so those passes skip rows the tests did not create, and checks afterwards that none of them changed. The owner login is
used only for direct catalog checks, to listen for notifications and, in `test_auth_migration_upgrade.py`, for its throwaway database. RLS isolation of
application data is not tested here yet: there are no application tables until M4.

The suite needs `pebble-local` at migration head `7c1f0b9a52de` and Mailpit running. Hooks
in `conftest.py` redact the passwords of the two configured database URLs
(`PEBBLE_DATABASE_URL`, `PEBBLE_TEST_OWNER_URL`) in this suite's test reports: tracebacks,
comparisons and captured output. `tests/unit/test_integration_redaction.py` tests this with
made-up passwords (passed in private CI on 2026-12-27). It is not general secret redaction:
other passwords are recognised only in some forms, and `-s` output and errors while collecting
tests are not covered. The database suite has no such hooks
([handling test output](../../../tests/README.md#handling-test-output)).

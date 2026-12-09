# Backend integration tests

Reserved for tests that exercise the FastAPI application against a real local
database (transition phase T2 onwards): request handling, the startup role guard,
and the transaction-scoped identity set by the backend.

T1 has no application yet, so this folder intentionally holds no tests. The database
and PgBouncer security suite for T1 lives in `../database/`.

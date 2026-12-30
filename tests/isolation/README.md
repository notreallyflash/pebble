# Cross-component isolation tests

Reserved for end-to-end privacy and isolation tests that span the backend API and
the database: personal-space privacy, family-space membership, and cross-space
access attempts (M4 identity and space foundation onwards).

Until a second component exists, the M4 suites live with the backend, where CI runs them:
`backend/tests/database/test_space_isolation.py` (row-level security with plain SQL) and
`backend/tests/integration/test_spaces_*.py` and `test_invitations.py` (through the API).
The M5 wallet suites are next to them: `backend/tests/database/test_wallet_isolation.py` and
`backend/tests/integration/test_wallets_api.py`.

The T1 database-level isolation suite (request identity through PgBouncer transaction
pooling) lives in `backend/tests/database/`. See [tests/README.md](../README.md).

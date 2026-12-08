# Cross-component isolation tests

Reserved for end-to-end privacy and isolation tests that span the backend API and
the database: personal-space privacy, family-space membership, and cross-space
access attempts (M4 identity and space foundation onwards).

The T1 database-level isolation suite (request identity through PgBouncer transaction
pooling) lives in `backend/tests/database/`. See [tests/README.md](../README.md).

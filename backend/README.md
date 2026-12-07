# backend

Python and FastAPI service: business rules, authorisation, validation, financial calculations, transaction-safe operations, and the OpenAPI contract for both clients ([system architecture](../docs/architecture/system-architecture.md#backend)).

**Status:** placeholder (M4 stage A1). The FastAPI project is created in M4 stage A3; nothing is scaffolded yet.

Planned responsibilities (M4 preparation):
- Verify the Supabase JWT on every request.
- Run each request's queries in one transaction under the user's RLS claims, with a database role that does not bypass RLS. The service-role key is never used on the request path.
- One problem-details error format.
- The [idempotency contract](../docs/architecture/system-architecture.md#idempotency-contract) as shared helpers.
- Generated OpenAPI document, committed to the repository.

Money: no monetary values exist in M4. When they arrive (M5), amounts use Python `Decimal` and are serialised as decimal strings, never floats ([financial consistency](../docs/architecture/system-architecture.md#financial-consistency)).

Unit and integration tests for the service will live in `backend/tests/` ([test organisation](../tests/README.md)).

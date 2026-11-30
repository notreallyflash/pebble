# System architecture

**Status:** Proposed architecture for validation.

## High-level components

```mermaid
flowchart LR
  A[Android app - Kotlin / Compose] --> C[FastAPI backend]
  B[Web app - Next.js / TypeScript] --> C
  C --> D[Supabase Auth]
  C --> E[Supabase PostgreSQL]
  C --> F[Analytics queries / Pandas]
```

## Responsibilities

### Android
Kotlin and Jetpack Compose; authentication UX and session handling; space-aware financial workflows; API consumption and local UI state.

### Web
Next.js and TypeScript; responsive finance dashboard and management workflows; API consumption and session handling.

### Backend
Python and FastAPI; business rules, authorisation, validation, financial calculations, transaction-safe operations, and OpenAPI contract for both clients.

### Supabase
Supabase Auth for identity and PostgreSQL for persistent data. Database policies are an additional security boundary, not a substitute for backend checks.

### Analytics
SQL for aggregations where practical; Pandas for analysis tasks where it adds value. Maintain one shared definition for financial metrics.

## Security model

- Authenticate each request.
- Authorise access to the requested space and record.
- Validate membership and role on the backend.
- Apply database row-level security policies as defence in depth.
- Never trust a space ID supplied by the client without checking membership.
- Keep personal-space records inaccessible to family members.
- Use secure secret management; never commit credentials or service-role keys.

## Financial consistency

- Use PostgreSQL `NUMERIC` and Python `Decimal` for monetary values.
- Use atomic database transactions for multi-record operations.
- Ensure transfers are balanced and linked.
- Exclude transfers from income/expense analytics.
- Keep goal contributions distinct from spending.
- Define reversal, edit, deletion, and audit behaviours before production use.

## API domains

Authentication/profile integration; spaces and memberships; invitations; wallets; transactions; categories; budgets; savings goals and contributions; analytics; user export and deletion.

## Deployment and operations

Deployment providers and environments are not yet selected. Before launch, define development/staging/production environments, database migrations, backups, monitoring, error reporting, and release processes.

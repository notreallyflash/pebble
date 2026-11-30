# Database design

**Status:** Conceptual data model. Validate relationships, constraints, and financial invariants before migrations.

## Core entities

| Table | Purpose | Important relationships |
|---|---|---|
| `profiles` | User profile and preferences | One profile per authenticated user |
| `spaces` | Personal or family financial context | Created by a user; has members |
| `space_members` | Membership and role | Links profiles to spaces |
| `invitations` | Pending/revoked/expired invitations | Belongs to a space; issued by a member |
| `wallets` | Manually managed money containers | Belongs to one space |
| `categories` | Income/expense classification | System or space-scoped categories |
| `transactions` | Income, expense, and transfers | Belongs to a space and wallet(s) |
| `budgets` | Budget period and status | Belongs to one space |
| `budget_categories` | Category limits within budgets | Links budgets and categories |
| `savings_goals` | Savings target | Belongs to one space |
| `goal_contributions` | Goal funding events | Links goal and source wallet/transaction as designed |
| `recurring_payments` | Future recurring items | Post-MVP candidate |
| `notifications` | User-visible alerts | Scoped to user and/or space |

## Space model

A user has a private personal space and may belong to several family spaces. Every wallet, transaction, budget, and goal is scoped to one space. A record does not become shared merely because its creator belongs to a family space.

Suggested space fields: ID, name, type (personal/family), primary currency, creator, created timestamp, updated timestamp.

Suggested membership fields: space ID, user/profile ID, role, membership status, joined timestamp.

## Transaction modelling

A transaction needs an ID and space ID; type (income, expense, transfer); fixed-precision amount; currency or enforced space currency; date/time; category for income/expense where applicable; source wallet and optional destination wallet for transfers; description/note; creator and audit timestamps; and reversal/deletion metadata according to the final audit policy.

For transfers, choose and document one consistent representation before implementation: either a transfer record that atomically affects both wallets, or a linked pair of ledger entries. Do not model a transfer as income plus expense.

## Wallet balances

Decide whether balances are derived from opening balance plus ledger entries or stored as cached balances maintained transactionally. A derived ledger is easier to audit; a cached balance can improve read performance but must be updated atomically and periodically reconciled. The final design should make one source authoritative.

## Access control

- Every financial record must be checked against the user's membership in its space.
- Personal spaces must be accessible only to their owner.
- Family roles must define read/write/manage permissions.
- Invitations should expire and be revocable.
- Server-side authorisation and database row-level security should agree.

## Constraints to define

Monetary precision and allowed scale; negative wallet balances; wallet archival; category deletion and historical references; transaction edit/delete/reversal rules; idempotency for transaction creation; time zone and budget date boundaries; currency code standard and validation; family owner transfer and final-owner deletion rules.

## Initial relationship sketch

```mermaid
erDiagram
  PROFILES ||--o{ SPACE_MEMBERS : joins
  SPACES ||--o{ SPACE_MEMBERS : contains
  SPACES ||--o{ WALLETS : owns
  SPACES ||--o{ TRANSACTIONS : contains
  SPACES ||--o{ BUDGETS : contains
  SPACES ||--o{ SAVINGS_GOALS : contains
  SPACES ||--o{ INVITATIONS : issues
  WALLETS ||--o{ TRANSACTIONS : participates_in
  BUDGETS ||--o{ BUDGET_CATEGORIES : defines
  SAVINGS_GOALS ||--o{ GOAL_CONTRIBUTIONS : receives
```

This is an initial conceptual model, not a final schema.

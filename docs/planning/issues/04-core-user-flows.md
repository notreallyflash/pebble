# Specify and review Pebble's five core user flows

## Objective
Turn the core flows into complete low-fidelity specifications, including system feedback, edge cases and data/API implications, and pass the UX review gate before the database schema is locked.

## Flows
See [user flows](../../design/user-flows.md):
- F1. Dashboard and space switching.
- F2. Quick-add transaction.
- F3. Personally paid family expense.
- F4. Family invitations.
- F5. Family overview.

## Edge cases to cover
- Validation errors and failed network requests.
- Duplicate submission prevention (idempotency).
- Expired, revoked, or already-used invitations; email mismatch or unverified email.
- Restricted membership permissions; removal while viewing a space.
- Archived wallets, categories and spaces.

## Acceptance criteria
- [ ] Each flow has a clear start and successful end state.
- [ ] Empty, loading, error, and permission-restricted states are considered.
- [ ] Fields, validation and data/API implications are listed for each flow.
- [ ] Transfers and contributions are not represented as income or expenses.
- [ ] Personal records remain isolated from family-space records.
- [ ] UX review gate outcome recorded in the changelog.

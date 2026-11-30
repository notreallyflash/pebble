# Contributing to Pebble

Pebble is currently in its product-definition and UX-planning stage.

## Working principles

- Keep product requirements and implementation aligned.
- Document changes that affect financial calculations, privacy, permissions, or data structure.
- Prefer small, reviewable changes.
- Do not commit secrets, API keys, service-role keys, personal financial data, or real user records.
- Use synthetic data for screenshots, demos, tests, and documentation.

## Suggested issue areas

Product research; UX and accessibility; Android; Web; Backend and database; Security and privacy; Testing and documentation.

## Commit messages

Use clear, action-oriented messages, for example:
- `docs: clarify family space permissions`
- `feat(api): add wallet creation endpoint`
- `fix(android): preserve transaction form state`
- `test(ledger): cover transfer balance invariants`

## Financial changes

Any change to balances, transfers, budgets, or savings calculations should include the intended invariant or rule, edge cases, tests that verify expected behaviour, and notes on impact to historical records and analytics.

# Product requirements document

**Status:** Working draft  
**Product:** Pebble  
**Platforms:** Android and Web  
**Audience:** Individuals and families  
**Initial account model:** Manual wallet management; no bank integrations

## 1. Problem and opportunity

People may track income, spending, budgets, and savings across separate tools or informal records. Household finances add coordination needs, while users still need privacy for personal money. Pebble aims to bring these activities together while keeping personal and intentionally shared finances distinct.

This problem framing is a product hypothesis and should be validated with user research.

## 2. Goals

- Give users a clear view of money held in manually managed wallets.
- Make recording income, expenses, and transfers straightforward.
- Help users set budgets and monitor spending.
- Help users define savings goals and track contributions.
- Support selected shared household finances.
- Keep personal financial data private from other space members by default.
- Provide consistent access on Android and Web.

## 3. Non-goals for the initial release

- Direct bank account connections or automatic bank synchronisation.
- Initiating real-world bank payments or money transfers.
- Credit, lending, or credit-scoring products.
- Investment execution or stock trading.
- Financial advice or automated investment recommendations.

## 4. Users and spaces

### Personal space
A private financial workspace for one user. Other users cannot see its records.

### Family space
A shared workspace created by an owner. Invited members can access only the records and capabilities permitted by their membership role.

### Membership
A user may belong to their own personal space and multiple family spaces. Invitations must be accepted before access is granted. Membership should be revocable.

### Privacy rule
A personal wallet or transaction must never become visible to family members merely because its owner belongs to a family space. Shared records must be explicitly created in the family space.

## 5. Functional requirements

### Must have — MVP

**Accounts and preferences**
- Register, sign in, sign out, and recover access.
- Maintain a user profile.
- Select a preferred display currency.
- Select and switch between accessible spaces.

**Wallets**
- Create, edit, archive, and view manually managed wallets.
- Record an opening balance.
- Display wallet balance and associated activity.
- Associate every wallet with exactly one space.

**Transactions**
- Record income, expense, and transfer transactions.
- Edit and delete transactions with appropriate balance recalculation.
- Assign categories to income and expense transactions.
- Select wallet, amount, date, and optional note.
- View transaction history with search and filters.
- Store the creator for shared records.
- Ensure transfers are not counted as income or expenses.

**Budgets**
- Create a budget for a period.
- Set overall or category spending limits.
- Show amount spent and amount remaining.
- Indicate when spending approaches or exceeds a limit.

**Savings goals**
- Create a goal with target amount and optional target date.
- Record contributions and supported adjustments.
- Show progress toward the target.
- Keep goal contributions distinct from ordinary expenses.

**Insights**
- Show income versus expenses for a selected period.
- Show spending by category.
- Show spending trends over time.
- Show savings progress and budget performance.
- Exclude internal transfers from income and expense totals.

**Family spaces**
- Create a family space.
- Invite members and accept invitations.
- View members and their roles.
- Create shared wallets, transactions, budgets, and goals.
- Restrict access according to membership and record ownership rules.

**Platform and data**
- Synchronise supported data between Android and Web.
- Validate authorisation on the backend.
- Provide a way to export user data and request account/data deletion.
- Protect sensitive data in transit and at rest through the chosen infrastructure.

### Should have — post-MVP

- Recurring transactions, bills, and subscriptions.
- CSV import.
- Exportable financial reports.
- Family-level reports.
- More detailed role and permission controls.
- Custom dashboard widgets.
- Allowance and family financial-literacy tools.

### Could have — later exploration

- Receipt scanning and assisted transaction entry.
- AI-generated spending summaries.
- Custom savings challenges.
- Multi-currency transaction recording and exchange-rate conversion.
- Cash-flow forecasting.

## 6. Financial rules and definitions

- Store monetary values using fixed-precision decimal types. Avoid binary floating-point for financial amounts.
- Use a consistent transaction currency per space in the first release.
- A transfer is an internal movement between wallets, represented as linked debit and credit entries or an equivalent balanced transfer record. It is not income or expense.
- Savings contributions are allocations toward a goal, not automatically expenses.
- Reports must not double-count transfers or goal allocations.
- Every wallet, transaction, budget, and goal belongs to a space.
- Record timestamps and the user responsible for creating or changing shared records.
- Define how archived wallets, deleted transactions, reversals, and historical balances behave before implementation.

## 7. Currency approach

Distinguish a user's preferred display currency from the currency in which a space records transactions.

For MVP:
- Each space has one primary currency.
- Transactions in that space use that currency.
- A user can choose their preferred display currency.
- Different spaces may use different primary currencies.
- Conversion of transactions between currencies is deferred until multi-currency support is designed.

## 8. Quality requirements

- **Security:** enforce space membership and permissions on the server and database layer.
- **Privacy:** do not expose personal records through family membership.
- **Consistency:** balance-changing operations must be atomic.
- **Usability:** core tasks should have clear feedback and sensible validation.
- **Accessibility:** support readable contrast, scalable text, and accessible control labels.
- **Reliability:** handle network failures without silently losing financial entries.
- **Maintainability:** document API contracts, data model decisions, and financial invariants.
- **Cross-platform consistency:** calculations and permission rules must be shared by the backend, not independently reimplemented in clients.

## 9. Proposed UX targets

These are design targets, not measured performance:
- Add a transaction in under 30 seconds for a familiar user.
- Create a budget in under 90 seconds.
- Create a savings goal in under 60 seconds.
- Invite a family member in under 90 seconds.
- At least 80% task completion without assistance in usability tests.

## 10. Success measures to define

Instrument and evaluate onboarding completion, first wallet creation, first transaction, weekly/monthly active use, budget creation and review, savings goal activity, family invitation acceptance, task completion, and user-reported clarity. Set quantitative targets after establishing a baseline.

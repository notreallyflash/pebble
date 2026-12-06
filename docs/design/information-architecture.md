# Information architecture

## Product-level structure

The app is organised around spaces. A user can have a personal space and belong to multiple family spaces. Financial records are scoped to the active space.

Android is the primary, full-featured client; Web is a focused companion ([PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp)). Both use the same terminology and the same information model for the features they share. Role names shown to users are **Owner** and **Member**.

## Android navigation

Primary bottom navigation:
- Home
- Activity
- Wallets
- Insights

A prominent add-transaction action should be reachable from the main navigation. Budgets and savings goals can be surfaced from the dashboard and their dedicated sections, with final navigation placement tested in prototypes.

Suggested additional destinations: Budgets, Savings goals, Family space, Profile and settings.

**MVP scope note:** in the first release, budgets and savings goals are available in personal spaces only. Shared budgets and goals in family spaces are deferred ([PRD section 12](../product/product-requirements.md#12-family-space-mvp-scope--decision)). How family-space navigation handles this is a design decision for M2 and M3.

## Web navigation

Companion scope only ([PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp)). Persistent sidebar, collapsing to a menu on narrow screens:
- Dashboard (personal space)
- Transactions (personal space only: income and expense history, search, review, entry and editing)
- Spending summaries
- Family overview (read-only; replaces the dashboard when a family space is active)
- Account (sign out, data export, account deletion)

Invitation acceptance is a standalone page reached from the invitation link, outside the sidebar.

## Shared global elements

- Active space switcher.
- Current space name/type and primary currency.
- Profile and settings (Android) or the account page (Web).
- Notifications/alerts where appropriate.
- Clear global add-transaction action (on Web, personal space only).

## Key information hierarchy

### Dashboard
Active space context, current-month overview, wallet balances, monthly budget status, savings goals, recent transactions, and shortcuts to common actions (personal spaces). A family space opens the family overview instead ([F1](user-flows.md#f1-dashboard-and-space-switching)).

### Transactions
Type filters (income, expense, transfer, contribution); search and date filters; category and wallet filters; details and edit actions. On Web: personal-space income and expense only.

### Wallets
Wallet list and aggregate balance; wallet detail and activity; create/edit/archive wallet.

### Budgets
One overall monthly limit; spent and remaining this month; set or edit the limit (Android). Category limits are deferred.

### Savings
Goal list and progress; goal details and contribution history; create goal and record contribution.

### Insights
Income vs expenses; category breakdown; trends over time; budget performance; savings progress.

### Family space
Shared overview; members and roles; invitations (Owner); shared financial records; activity history. Overview content is defined in [technical decisions D3](../architecture/technical-decisions.md#d3-family-overview-approved). On Web, only the overview is available, read-only, with no family transaction list.

## Responsive behaviour

Layouts may differ between Android and Web. On narrow screens, prioritise one-column layouts and reachable primary actions; on wide screens, use space for navigation and comparison without excessive dashboard density.

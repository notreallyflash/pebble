# Information architecture

## Product-level structure

The app is organised around spaces. A user can have a personal space and belong to multiple family spaces. Financial records are scoped to the active space.

## Android navigation

Primary bottom navigation:
- Home
- Activity
- Wallets
- Insights

A prominent add-transaction action should be reachable from the main navigation. Budgets and savings goals can be surfaced from the dashboard and their dedicated sections, with final navigation placement tested in prototypes.

Suggested additional destinations: Budgets, Savings goals, Family space, Profile and settings.

## Web navigation

Persistent sidebar:
- Dashboard
- Transactions
- Wallets
- Budgets
- Savings goals
- Analytics
- Bills (post-MVP)
- Family space
- Settings

## Shared global elements

- Active space switcher.
- Current space name/type and primary currency.
- User profile and settings access.
- Notifications/alerts where appropriate.
- Clear global add-transaction action.

## Key information hierarchy

### Dashboard
Active space context, current-period overview, wallet balances, budget status, savings goals, recent transactions, and shortcuts to common actions.

### Transactions
Income, expense, and transfer filters; search and date filters; category and wallet filters; details and edit actions.

### Wallets
Wallet list and aggregate balance; wallet detail and activity; create/edit/archive wallet.

### Budgets
Period overview; category limits and progress; create/edit budget.

### Savings
Goal list and progress; goal details and contribution history; create goal and record contribution.

### Insights
Income vs expenses; category breakdown; trends over time; budget performance; savings progress.

### Family space
Shared overview; members and roles; invitations; shared financial records.

## Responsive behaviour

Web and Android should share the same information model and terminology, but not necessarily identical layouts. On narrow screens, prioritise one-column layouts and reachable primary actions; on wide screens, use space for navigation and comparison without excessive dashboard density.

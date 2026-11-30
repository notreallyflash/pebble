# Core user journeys

## 1. Record a transaction

**Goal:** Add an income or expense to the correct wallet and space.

1. User opens the dashboard.
2. Active space is clearly visible.
3. User selects the add-transaction action.
4. User chooses income, expense, or transfer.
5. User enters amount.
6. For income/expense, user selects category.
7. User selects wallet, date, and optional note.
8. User reviews and saves.
9. Pebble confirms the save and updates the wallet balance and relevant summaries.

**Important states:** validation error, offline/network failure, duplicate-tap prevention, archived wallet, and insufficient transfer source balance if that rule is adopted.

## 2. Switch between personal and family spaces

**Goal:** Move between private and shared financial contexts safely.

1. User opens the space switcher.
2. Pebble lists spaces the user belongs to.
3. User selects a space.
4. Dashboard, navigation context, and financial data update.
5. The active space remains visible on transaction and wallet creation screens.

**Privacy requirement:** switching spaces must not merge or reveal records from the previous space.

## 3. Create a family space and invite a member

**Goal:** Set up a shared area for selected household finances.

1. User creates a family space and sets its name and primary currency.
2. Creator becomes the owner.
3. Owner invites a member.
4. Invitee accepts the invitation.
5. Membership and role become active.
6. Members can access shared records according to permissions.

**Important states:** invalid/expired/revoked invitation, already a member, invitation declined, and member removal.

## 4. Create a savings goal

**Goal:** Track progress toward a defined target.

1. User opens savings goals in the active space.
2. User enters goal name, target amount, and optional target date.
3. User saves the goal.
4. User records contributions.
5. Progress and remaining amount update.
6. Goal can be marked completed when its target is reached.

**Financial distinction:** a contribution is not automatically an expense in spending reports.

## 5. Review monthly finances

**Goal:** Understand how the space performed over a selected period.

1. User opens Insights.
2. User selects a period.
3. Pebble shows income, expenses, and net change.
4. User reviews category breakdown and trends.
5. User checks budget performance and savings progress.
6. User can navigate from a summary to relevant transactions.

**Financial distinction:** internal transfers must not inflate income or expense totals.

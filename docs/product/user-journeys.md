# Core user journeys

## 1. Record a transaction

**Goal:** Add an income or expense to the correct wallet and space.

1. User opens the dashboard.
2. Active space is clearly visible.
3. User selects the add-transaction action.
4. User chooses income, expense, or transfer.
5. User enters amount.
6. For income/expense, user selects category.
7. The wallet is preselected by the [default-wallet rule](product-requirements.md#5-functional-requirements), or the user chooses one. Date defaults to today; the note is optional.
8. User reviews and saves.
9. Pebble confirms the save and updates the wallet balance and relevant summaries.

**Important states:** validation error, offline/network failure, duplicate-tap prevention, archived wallet, and a negative-balance warning (negative balances are allowed and never block a record).

**Other record types (approved 2026-12-06):** contributions into or out of a space, and family expenses paid personally by a member (Android only). See [PRD section 5](product-requirements.md#5-functional-requirements) and flows [F2](../design/user-flows.md#f2-quick-add-transaction) and [F3](../design/user-flows.md#f3-personally-paid-family-expense).

**Platforms:** on Web, this journey covers income and expense in the personal space only.

## 2. Switch between personal and family spaces

**Goal:** Move between private and shared financial contexts safely.

1. User opens the space switcher.
2. Pebble lists spaces the user belongs to.
3. User selects a space.
4. Dashboard, navigation context, and financial data update.
5. The active space remains visible on transaction and wallet creation screens.

**Privacy requirement:** switching spaces must not merge or reveal records from the previous space.

**Platforms:** on Web, selecting a family space shows only its read-only overview ([F5](../design/user-flows.md#f5-family-overview)).

## 3. Create a family space and invite a member

**Goal:** Set up a shared area for selected household finances.

1. User creates a family space and sets its name and primary currency.
2. Creator becomes the owner.
3. Owner enters the invitee's email and shares the invitation link through the Android share sheet.
4. Invitee opens the link in the Android app or, without the app, on the Web acceptance page.
5. Invitee signs in or signs up; their verified email must match the invitation.
6. Invitee accepts, and the membership becomes active.
7. Members can access shared records according to permissions.

**Important states:** invalid, expired or revoked invitation, email mismatch or unverified email, already a member, invitation declined, and member removal. Family creation and invitations are Android-only; see [F4](../design/user-flows.md#f4-family-invitations).

## 4. Create a savings goal

**Goal:** Track progress toward a defined target.

1. User opens savings goals in the active space. In the MVP this is a personal space; shared goals in family spaces are deferred ([PRD section 12](product-requirements.md#12-family-space-mvp-scope--decision)).
2. User enters goal name, target amount, and optional target date.
3. User saves the goal.
4. User records contributions.
5. Progress and remaining amount update.
6. Goal can be marked completed when its target is reached.

**Financial distinction:** a goal contribution is not an expense in spending reports and does not change wallet balances.

**Platforms:** Android only in the MVP.

## 5. Review monthly finances

**Goal:** Understand how the space performed over a selected period.

1. User opens Insights.
2. User selects a period.
3. Pebble shows income, expenses, and net change.
4. User reviews category breakdown and trends.
5. User checks the monthly budget and savings progress (Android).
6. User can navigate from a summary to relevant transactions.

**Financial distinction:** internal transfers and contributions must not inflate income or expense totals.

**Platforms:** Web shows spending summaries (income vs. expenses and spending by category) only.

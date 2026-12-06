# Product requirements document

**Status:** Working draft\
**Product:** Pebble\
**Platforms:** Android (primary, full-featured) and Web (focused companion); see [section 14](#14-client-platform-scope-mvp)\
**Audience:** Individuals and families\
**Initial account model:** Manual wallet management; no bank integrations\
**Research input:** [Findings, round 1](../research/findings-round-1.md) (10 questionnaire responses, exploratory)

## 1. Problem and opportunity

People may track income, spending, budgets, and savings across separate tools or informal records. Household finances add coordination needs, while users still need privacy for personal money. Pebble aims to bring these activities together while keeping personal and intentionally shared finances distinct.

This problem framing is a product hypothesis and should be validated with user research.

**Round 1 research status:** the personal-finance part of the problem has preliminary support. Respondents mostly track from memory or bank and payment history, and the time and effort of recording transactions is the leading barrier. The household part is untested: the sample had no couples or families. See [section 11](#11-open-research-questions).

## 2. Goals

- Give users a clear view of money held in manually managed wallets.
- Make recording income, expenses, and transfers straightforward.
- Help users set budgets and monitor spending.
- Help users define savings goals and track contributions.
- Support selected shared household finances.
- Keep personal financial data private from other space members by default.
- Provide a full-featured Android app and a focused Web companion, both applying the same backend financial rules.

## 3. Non-goals for the initial release

- Direct bank account connections or automatic bank synchronisation.
- Initiating real-world bank payments or money transfers.
- Credit, lending, or credit-scoring products.
- Investment execution or stock trading.
- Financial advice or automated investment recommendations.
- Friend-to-friend expense splitting or settle-up. This remains an open research question ([R2](#11-open-research-questions)).
- Reimbursement or debt tracking between any people, including family members.
- Moving existing personal records into a family space. Deferred; see [deferred considerations](#deferred-considerations).
- Transfers between wallets in different spaces. Money moving between spaces is recorded as two unlinked contributions instead ([section 6](#6-financial-rules-and-definitions)).
- Shared budgets and shared savings goals in family spaces. Deferred until further validation; see [section 12](#12-family-space-mvp-scope--decision).

## 4. Users and spaces

### Personal space
A private financial workspace for one user. Other users cannot see its records.

### Family space
A shared workspace created by an owner. Invited members can access only the records and capabilities permitted by their membership role.

### Membership
A user may belong to their own personal space and multiple family spaces. Invitations must be accepted before access is granted. Membership should be revocable.

### Roles
Each family space has exactly one **Owner**; everyone else is a **Member**. There are only these two roles. "Owner" is also the label shown in the interface; it is not renamed "Admin". Permissions are listed under Family spaces in [section 5](#5-functional-requirements), with the full matrix in [technical decisions D2](../architecture/technical-decisions.md#d2-family-roles-approved). No family role grants access to personal-space records. Lifecycle rules are in [section 13](#13-account-and-space-lifecycle).

### Privacy rule
A personal wallet or transaction must never become visible to family members merely because its owner belongs to a family space. Shared records must be explicitly created in the family space.

In the MVP, every record is created directly in the currently selected space and stays in that space. Existing personal records cannot be moved into, or shared with, a family space. Any future migration or sharing capability is a [deferred consideration](#deferred-considerations).

### Shared household finance vs. shared expenses with friends
Round 1 research showed two different kinds of "sharing", which this PRD keeps distinct:

- **Shared household finance** (what family spaces are designed for): members jointly record and review shared financial records in a shared space, while personal records stay private. In the MVP this covers shared wallets and transactions; shared budgets and savings goals are deferred ([section 12](#12-family-space-mvp-scope--decision)).
- **Shared expenses with friends** (informal cost-splitting): occasional costs split with friends and settled by transfer, usually without a record. Respondents' pain points were reminding people to pay back, working out splits and remembering who paid.

Most sharing reported in Round 1 was the second kind. Family spaces are **not** designed to settle up or track debts between people. Friend-to-friend expense splitting is **not** part of the MVP ([section 3](#3-non-goals-for-the-initial-release)). Whether Pebble should address it later is an open research question ([R2](#11-open-research-questions)).

## 5. Functional requirements

### Must have — MVP

**Quick transaction entry — high priority**

Round 1 research identified the time needed to record transactions (5/10) and forgetting to record them (5/10) as the leading barriers to sustained tracking. Quick entry is therefore a high-priority product and UX requirement and a primary design focus for the transaction flow.

- Make adding an expense or income reachable in one step from the main screens of the active space.
- Ask the user only for what usually changes each time (amount, type, and category for income or expenses). Prefill the other required fields with sensible, editable defaults, such as today's date and a default wallet. The note stays optional.
- **Default wallet (approved):** remember the last-used wallet separately for each space and device. If the space has exactly one active wallet, select it automatically. If it has several and none was used before, the user must choose; never select an arbitrary wallet.
- Let a familiar user record a typical transaction within the [UX target](#9-proposed-ux-targets) of under 30 seconds; validate this in usability testing.
- Confirm a successful save clearly, and never lose an entry silently on network failure (see [section 8](#8-quality-requirements)).
- Show the active space in the entry flow so records are not added to the wrong space.

The specific techniques (which defaults to use, recent or suggested categories, entry prompts or reminders) are design decisions to validate. They are not committed features.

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
- Record income, expense, transfer and contribution records, as defined in [section 6](#6-financial-rules-and-definitions).
- In a family space, an expense can be recorded as paid personally by a member (see Family spaces).
- Edit and delete transactions with appropriate balance recalculation.
- Assign categories to income and expense transactions.
- Select wallet, amount, date, and optional note. A personally paid family expense names the payer instead of a wallet.
- View transaction history with search and filters.
- Store the creator for shared records.
- Prevent duplicate records from repeated submissions, such as double taps or retries after a network failure ([idempotency contract](../architecture/system-architecture.md#idempotency-contract)).
- Allow negative wallet balances: warn the user when a record leaves a wallet negative, but do not block it.

**Categories**
- Seed a default set of income and expense categories into each new space ([proposed list](../architecture/technical-decisions.md#proposed-default-category-list), pending approval).
- Categories are scoped to their space. In a personal space, its owner manages them. In a family space, the Owner manages the shared categories and Members select from them.
- Transfers and contributions do not use categories.

**Budgets** (personal spaces in the MVP; shared budgets are deferred)
- Set **one overall monthly budget** (spending limit) per personal space.
- Show amount spent and amount remaining for the month.
- Indicate when spending approaches or exceeds the limit.
- Category-specific limits are deferred to Should-have.

**Savings goals** (personal spaces in the MVP; shared goals are deferred)
- Create a goal with target amount and optional target date.
- Record contributions and supported adjustments.
- Show progress toward the target.
- Keep goal contributions distinct from ordinary expenses and from wallet balances ([section 6](#6-financial-rules-and-definitions)).

**Insights**
- Show income versus expenses for a selected period.
- Show spending by category.
- Show spending trends over time.
- Show savings progress and budget performance (in spaces that have budgets and goals; personal spaces in the MVP).
- Exclude transfers and contributions from income and expense totals.

**Family spaces** (scope approved 2026-12-06; see [section 12](#12-family-space-mvp-scope--decision); rules from [technical decisions](../architecture/technical-decisions.md))
- Create a family space. The creator becomes its Owner.
- Exactly one Owner per family space. The Owner controls invitations, member removal, roles, ownership transfer and archiving. Members cannot invite others in the MVP.
- Invite members (Owner) with a shareable link bound to the invitee's email address; no email is sent by Pebble in the MVP. The invitee accepts or declines after signing in with a **verified** email that matches the invitation. Invitation tokens are stored hashed, expire and can be revoked. Acceptance works in the Android app and on a minimal Web page.
- View members and their roles.
- Create shared wallets (Owner and Members).
- Record shared transactions, with the creator of each shared record attributed. Members can edit their own shared transactions; the Owner can correct any shared transaction.
- **Expenses paid personally:** record a family expense paid with a member's own money.
  - The payer can be any current member and is recorded separately from the creator.
  - The record never references or exposes the payer's personal wallets or balances.
  - It counts in family spending but does not change shared wallet balances.
  - No reimbursement or debt tracking.
- **Family overview:**
  - shared wallet balances and total
  - spending this month, showing total spending, the amount paid from shared wallets and the amount paid personally
  - recent shared activity with who recorded it
  - family members
  - a quick-add action
  - No shared budgets, shared goals, per-member comparisons or debt settlement.
- **Activity history:** all current members can view a readable history of who created, edited or deleted each shared record, and when. Raw audit data and security metadata are not shown to members.
- When a member leaves or is removed, their historical records and attribution are kept and shown as a former member.
- Isolate personal and shared records: restrict access according to membership and record ownership rules, and never expose personal-space records through family membership.

**Platform and data**
- Synchronise supported data between Android and Web.
- Validate authorisation on the backend.
- Provide a way to export user data and request account/data deletion. These are backend capabilities available to any authenticated client; both clients expose them ([section 14](#14-client-platform-scope-mvp)).
- Protect sensitive data in transit and at rest through the chosen infrastructure.

### Should have — post-MVP

- Recurring transactions, bills, and subscriptions.
- Category-specific budget limits.
- Bulk transaction entry and CSV import (not before M7 is complete).
- Wider Web scope beyond the companion features in [section 14](#14-client-platform-scope-mvp).
- Exportable financial reports.
- Shared budgets and shared savings goals in family spaces, once further research validates them ([section 12](#12-family-space-mvp-scope--decision)).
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
- A transfer is an internal movement between two different wallets in the same space, stored as one atomic record with a positive amount. It is not income or expense.
- A contribution moves money into or out of a space from outside it. It changes the wallet balance but is not income or expense. Contributions recorded in two spaces are never linked.
- A personally paid family expense counts in family spending but changes no wallet balance.
- Savings-goal contributions record progress toward a goal. They are not expenses or income, and they do not move money or change wallet balances.
- Reports must not double-count transfers, contributions or goal contributions.
- Every wallet, transaction, budget, and goal belongs to a space.
- Record timestamps and the user responsible for creating or changing shared records.
- Wallet balances are derived from the opening balance and the wallet's records; they are never stored as the source of truth. Negative balances are allowed (see the warning requirement in section 5).
- Archived wallets keep their history and balance but accept no new or edited records.
- Deleted transactions are soft-deleted and excluded from balances and reports.
- Corrections are made by editing records; each change is recorded in the activity history. There are no separate reversal records in the MVP.
- Historical balances are calculated from records dated on or before the chosen date.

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
- Add a transaction in under 30 seconds for a familiar user. **Primary target**, given the Round 1 finding that entry time is a leading barrier.
- Create a budget in under 90 seconds.
- Create a savings goal in under 60 seconds.
- Invite a family member in under 90 seconds.
- At least 80% task completion without assistance in usability tests.

## 10. Success measures to define

Instrument and evaluate onboarding completion, first wallet creation, first transaction, weekly/monthly active use, budget creation and review, savings goal activity, family invitation acceptance, task completion, and user-reported clarity. Set quantitative targets after establishing a baseline.

## 11. Open research questions

These questions come from [Round 1 findings](../research/findings-round-1.md#10-open-questions-for-future-research). Answers may change requirements; until then, the requirements above stand.

| # | Question | Why it matters | Related requirements |
|---|---|---|---|
| R1 | Do couples, families and people managing household costs value a separate shared space, and how do they decide what to share? | No household participants in Round 1; a family-space slice is in MVP scope, and shared budgets and goals are deferred pending evidence | Family spaces; privacy rule |
| R2 | Is the early shared need household finance, friend cost-splitting, or both? | Round 1 sharing was mostly informal splitting with friends, which family spaces do not address | Section 4 (shared household finance vs. friends); friend splitting is a non-goal for the MVP |
| R3 | Which entry patterns achieve fast entry in practice? | Entry time is the leading barrier | Quick transaction entry |
| R4 | Would reminders or prompts reduce forgetting, or feel intrusive? | Forgetting to record is as common a barrier as entry time | Quick transaction entry; possible post-MVP feature |
| R5 | Which summaries (spent vs. budget, top categories, trends) do users find most useful? | Insight formats were not tested | Insights |
| R6 | What privacy assurances do users need before adding information to a shared space? | Privacy concerns came up in concept reactions and free text | Privacy rule; family spaces |
| R7 | How do pricing and advertising expectations affect adoption? | Paying for the app and ads were both mentioned as reasons to hesitate | Business model (not yet defined) |

### Resolved product decisions (2026-12-06)

- **Family-space scope in the MVP:** Option B approved. See [section 12](#12-family-space-mvp-scope--decision).
- **Moving records into a shared space:** not supported in the MVP. Records are created directly in the currently selected space. The [product vision](product-vision.md) and the privacy rule in [section 4](#4-users-and-spaces) now agree.
- **Friend expense splitting:** not in the MVP. It stays an open research question (R2).
- **Domain rules D1–D10** (transfers, contributions, roles, family overview, personally paid expenses, balances, transfer model, categories, change history, lifecycle, design timing): approved. See [technical decisions](../architecture/technical-decisions.md).
- **Development strategy (D11–D15):** Android-led MVP with a Web companion ([section 14](#14-client-platform-scope-mvp)); one overall monthly budget; shareable invitation links; the quick-add default-wallet rule; the idempotency contract; Owner as the user-facing role label. See [technical decisions](../architecture/technical-decisions.md#d11-client-platform-scope-approved).

### Open product decisions

- **Default category list:** proposed in [technical decisions D7](../architecture/technical-decisions.md#proposed-default-category-list), pending approval.

### Deferred considerations

These are explicitly deferred. They are not MVP requirements and not commitments:
- **Moving or sharing existing personal records into a family space.** This would need rules for history, balances, creator attribution, visibility and reversal before it could be considered.
- **Shared budgets and shared savings goals** in family spaces, pending further validation (R1).
- **Refunds.** Explicit refunds are not supported in the MVP, and refunds are never recorded as ordinary income. A linked refund or expense-adjustment workflow remains **unspecified and unsupported**; it will not be built until its effect on the original expense, wallet balance, category reports and budget month is fully specified ([technical decisions P1](../architecture/technical-decisions.md#p1-refund-handling-deferred)).

## 12. Family-space MVP scope — decision

**Status:** Decided 2026-12-06. Option B was approved by the product owner and is reflected in [section 5](#5-functional-requirements) and the [changelog](../planning/changelog.md).

### Context (at the time of the decision)

- Family spaces (creation, invitations, roles, shared wallets, transactions, budgets and goals) are a significant part of the Must-have scope and of the backend permission model.
- Round 1 neither supports nor contradicts household demand. It had no couples or families, 0/7 people who shared expenses reported trouble keeping shared bills separate from personal budgets, and concept reactions were mixed (3 fit very well, 3 useful in some situations, 2 privacy concerns, 1 prefers a combined space, 1 unsure).
- The roadmap already notes that family sharing and permissions "deserve early technical validation because they affect the whole data model."

### Options considered

| Option | Description | Benefits | Risks |
|---|---|---|---|
| A. Keep the current scope | All family-space Must-haves remain in the MVP | Delivers the full vision; no scope change | Large scope built on an untested assumption; schedule risk |
| B. Space model plus a minimal family slice | Keep the space-aware data model, backend permissions and the space switcher. MVP family features are limited to creating a family space, inviting and accepting members, basic roles, and shared wallets and transactions with creator attribution. Shared budgets and goals follow once Round 2 research supports them | Keeps the vision testable end to end and protects the data model; reduces family UI scope | Shared budgets and goals arrive later than currently planned |
| C. Defer family features | Keep the space-aware data model; release personal spaces first and all family features in a later release | Smallest MVP; focuses on the validated quick-entry problem | The core differentiator is not testable at launch; vision depends on a later release |

### Decision

**Option B: space model plus a minimal family slice.**

1. The space-aware data model and backend permission architecture stay in the MVP.
2. MVP family features are:
   - creating a family space
   - inviting and accepting members
   - basic membership roles
   - shared wallets
   - shared transactions with creator attribution
   - proper isolation between personal and shared financial records
3. Shared budgets and shared savings goals are deferred until further validation.
4. Records are created in the currently selected space; moving existing personal records into a family space is not supported (see [deferred considerations](#deferred-considerations)).
5. Family collaboration remains part of Pebble's product vision. It has a dedicated milestone, [M8](../planning/milestones.md), and a roadmap phase.

### Follow-up research

Round 2 interviews with couples, families and people managing household costs (3–5 participants) are recommended. They would inform whether and when shared budgets and goals are added (R1), and what privacy assurances users need (R6). Round 2 is a recommendation, not a scheduled commitment.

## 13. Account and space lifecycle

Approved 2026-12-06 ([technical decisions D9](../architecture/technical-decisions.md#d9-account-and-space-lifecycle-approved)). Shared financial history is preserved for remaining members.

| Event | Rule |
|---|---|
| Personal account deletion | Not allowed while the user owns a family space that has other active members; they must transfer ownership first. The user's personal space and its records are permanently deleted, as are family spaces where they are the only remaining member. Their memberships in other family spaces end. Shared records they created or paid for remain, attributed to an anonymised former member. |
| Owner leaving a family space | Not possible while Owner. The Owner transfers ownership first. If no other members remain, the Owner archives or deletes the space instead. |
| Transferring ownership | The Owner selects a current Member. The change is immediate, the previous Owner becomes a Member, and the change appears in the activity history. |
| Removing a family member | Owner only; the Owner cannot remove themselves. Access ends immediately. The member's historical records and attribution are kept and shown as a former member. They can be re-invited later. A member leaving voluntarily has the same effect. |
| Archiving a family space | Owner only. The space becomes read-only: no new or edited records and no invitations (pending invitations are revoked). Members can still view it, see its history and leave. The Owner can unarchive it. |
| Permanently deleting a family space | Owner only, and only after the space is archived and no other active members remain. All of the space's records are deleted. |

**Anonymisation on account deletion:**
- The person's name and contact details are removed, and their sign-in identity is deleted.
- Shared records and history keep a reference to an anonymous former-member placeholder and display "Former member (account deleted)".
- History stores member references, not names, so no personal details remain in it.
- Because records by the same deleted person can still be grouped together, this is pseudonymisation rather than full anonymisation.

**Flagged for legal and privacy-policy review.** No retention periods are defined in this PRD. Items to review:
- statutory retention of financial records
- whether pseudonymisation satisfies erasure requests
- persistence of deleted data in backups
- retention of history for permanently deleted spaces
- whether a user's data export includes family-space records

## 14. Client platform scope (MVP)

**Approved 2026-12-06.** Android is the primary, full-featured client. Web is a focused companion. Feature parity is not a goal for the MVP.

The **backend supports every approved capability** regardless of which client exposes it. Client limits are user-interface scope only: both clients use the same FastAPI backend, API and financial rules.

| Capability | Android | Web |
|---|:---:|:---:|
| Sign up, sign in, recover access | ✅ | ✅ |
| Space switching | ✅ | ✅ (a family space shows only its read-only overview) |
| Personal dashboard (balances, month summary, budget and goal status) | ✅ | ✅ |
| Income and expense entry | ✅ personal and family spaces | ✅ personal space only |
| Transfers and contributions | ✅ | ❌ |
| Transaction history, search, review, editing and deletion | ✅ (per role) | ✅ personal-space income and expense only |
| Family transaction creation (including personally paid expenses), history, search and editing | ✅ | ❌ |
| Family overview (shared balances, monthly totals, recent shared activity, members) | ✅ with quick-add | ✅ read-only |
| Family activity history | ✅ | ❌ |
| Family administration (create space, invite, members, ownership, leave, remove, archive, delete) | ✅ | ❌ |
| Invitation acceptance | ✅ | ✅ minimal page |
| Negative-balance warning | ✅ | ✅ |
| Spending summaries (income vs. expenses, spending by category) | ✅ | ✅ |
| Trends, budget performance and goal progress insights | ✅ | ❌ |
| Wallet and category management | ✅ | ❌ |
| Monthly budget and savings-goal management | ✅ | ❌ |
| Profile and preferences (display name, display currency) | ✅ | ❌ |
| Account: sign out, data export, account deletion | ✅ | ✅ minimal account page |
| Bulk entry and CSV import | ❌ (after M7) | ❌ (after M7) |

Flow-level platform behaviour is specified in the [user flows](../design/user-flows.md).

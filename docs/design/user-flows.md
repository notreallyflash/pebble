# User flows

**Status:** The five core flows below (F1–F5) were approved for the M2 low-fidelity UX phase on 2026-12-06. They are specified at the level of fields, interactions, validation, edge cases and data/API implications. Wireframes for them are low-fidelity and greyscale ([wireframe rules](#low-fidelity-wireframe-rules)). Product rules are canonical in the [PRD](../product/product-requirements.md); this document describes how users move through them.

## UX review gate

The five flows are reviewed before any financial schema is locked or any financial endpoint is built ([milestones](../planning/milestones.md), [roadmap](../planning/roadmap.md)).

- **Reviewers:** the product owner, with the project teacher's feedback.
- **Inputs:** the F1–F5 specifications and their low-fidelity wireframes.
- **Pass criteria:**
  - Every flow has a start, a successful end state, and the empty, loading, error and permission-restricted states that apply.
  - Fields, validation and edge cases are listed for each flow.
  - Each flow's data and API implications are either confirmed or recorded as a change to the [database design](../architecture/database-design.md) or [system architecture](../architecture/system-architecture.md).
  - Platform behaviour matches the [Android and Web scope](../product/product-requirements.md#14-client-platform-scope-mvp).
- **Outcome:** recorded in the [changelog](../planning/changelog.md). Passing the gate unlocks the M4 foundation work (identity, spaces and financial schema; endpoints).

## Low-fidelity wireframe rules

- Greyscale boxes, system fonts and placeholder icons only.
- No colour palette, typography choices, illustrations or brand styling. These come from the existing Figma project in M3 ([design resources](design-resources.md)); the wireframes must not create a competing visual identity.
- Android layouts first. Web layouts only for screens in the Web companion scope.

---

## F1. Dashboard and space switching

**Goal:** see the active space at a glance and move safely between personal and family spaces.

```mermaid
flowchart TD
  A[Open Pebble] --> B[Dashboard of the active space]
  B --> C[Header shows active space name, type and currency]
  C --> D[Open space switcher]
  D --> E[List personal space and family spaces]
  E --> F{Select a space}
  F -->|Personal space| G[Personal dashboard: balances, month summary, budget, goals, recent records]
  F -->|Family space| H[Family overview - F5]
  G --> C
  H --> C
```

| Aspect | Specification |
|---|---|
| Fields shown | Space list: name, type (personal or family), primary currency, the user's role, archived flag. Personal dashboard: wallet balances and total, this month's income and spending, monthly budget status, savings goal progress, recent transactions, quick-add. A family space opens its overview (F5). |
| Interactions | The active space name and type are always visible in the header. Switching replaces all space data on screen. On launch, the last-used space opens if the user is still an active member; otherwise the personal space opens. The last-used space is stored on the device. |
| Validation and edge cases | Only a personal space exists (the switcher still shows it, with a "create family space" entry on Android). Active space archived: read-only banner, entry actions hidden. Removed from a space while viewing it: the API returns 404, the client shows a notice and returns to the personal space. No wallets yet: an empty state leading to wallet creation (Android) or a note that wallets are managed in the Android app (Web). |
| Data and API | `GET /v1/me/spaces` (memberships with role and status). `GET /v1/spaces/{space_id}/dashboard` (personal spaces). No schema change. |
| Platforms | Android: full. Web: space switching and the personal dashboard; a family space shows only its read-only overview. |

## F2. Quick-add transaction

**Goal:** record a typical transaction in under 30 seconds ([PRD quick entry](../product/product-requirements.md#5-functional-requirements)). Record types and their accounting rules are defined in [PRD section 6](../product/product-requirements.md#6-financial-rules-and-definitions).

```mermaid
flowchart TD
  A[Tap quick-add in the active space] --> B{Choose type - expense by default}
  B -->|Expense| C[Enter amount]
  B -->|Income| C
  B -->|Transfer - Android| T[Enter amount]
  B -->|Contribution - Android| K{Direction: in or out?}
  C --> D[Pick category - recent first]
  D --> E{Wallet preselected by the default-wallet rule?}
  E -->|Yes| S[Save]
  E -->|No| W[Choose wallet] --> S
  T --> U[Choose source and destination wallets in this space]
  U --> V{Source and destination differ?}
  V -->|No| U
  V -->|Yes| S
  K -->|In - money arrives from outside this space| KA[Enter amount]
  K -->|Out - money leaves this space| KA
  KA --> KW{Wallet preselected by the default-wallet rule?}
  KW -->|Yes| S
  KW -->|No| KC[Choose wallet - no category] --> S
  S --> R{Result}
  R -->|Saved| OK[Confirm, show negative-balance warning if returned]
  R -->|Network failure| RT[Keep entry, retry with the same request ID]
  R -->|Validation error| FE[Show the field error in place]
  OK -->|Contribution saved| NB[Note: recorded in this space only. Record the other side in the other space if needed]
```

| Aspect | Specification |
|---|---|
| Record types | Four distinct types: **income**, **expense**, **transfer** and **contribution** (direction **in** or **out**). A contribution is not income, expense or transfer. |
| Fields | **Income and expense:** amount, category (recent first), wallet, date, optional note. **Transfer:** amount, source wallet, destination wallet (both in the active space), date, optional note; no category. **Contribution:** direction (in or out, required, no default), amount, wallet, date, optional note; no category. Amounts are decimal strings greater than 0, with no more decimal places than the space currency allows. Date defaults to today (local time). A `client_request_id` is generated when the form opens. |
| Effects | Income and contribution-in increase the selected wallet's balance; expense and contribution-out decrease it; a transfer moves the amount between two wallets in the space. Transfers and contributions are excluded from income and expense totals and from spending summaries. |
| Contributions across spaces | A contribution is recorded only in the active space. Pebble never creates or links a matching record in another space. If the money also needs recording elsewhere (for example, the personal side of money put into a family wallet), the user switches space and records that entry explicitly. The two entries may differ in date or amount; Pebble does not reconcile them ([D1](../architecture/technical-decisions.md#d1-transfers-and-contributions-between-spaces-approved)). |
| Default wallet | Preselected for income, expense and contribution according to the [PRD default-wallet rule](../product/product-requirements.md#5-functional-requirements); stored on the device. Transfers always require an explicit source and destination. |
| Interactions | Reachable in one tap from the main screens of the active space. Numeric keypad first. The active space stays visible, so a contribution is not recorded in the wrong space. Clear save confirmation; after a contribution, the confirmation notes that only this space was updated. The negative-balance warning appears after saving and never blocks the record. |
| Validation and edge cases | All types: amount missing, zero, negative or with too many decimal places; archived wallet or space; double tap; network loss and retry; removed from the space during entry. Income and expense: category missing, archived or of the wrong kind; no categories of the chosen kind. Transfer: same source and destination. Contribution: direction not chosen; a category is never requested or accepted. |
| Error states | Field errors are shown in place (problem-details responses). Network failures keep the entry and retry with the same `client_request_id`; a 409 for a reused key with a different payload is shown as "this entry was already saved differently" and the user reviews it. A 404 for the space returns the user to the personal space. |
| Data and API | `POST /v1/spaces/{space_id}/transactions` with `type` and, for contributions, `contribution_direction`. The response returns the record, the affected wallet balances and any `warnings` (for example `negative_balance`). Retries follow the [idempotency contract](../architecture/system-architecture.md#idempotency-contract). Recent categories come from a read endpoint based on the user's own transactions in that space. No schema change. |
| Platforms | Android: income, expense, transfer and contribution, in personal and family spaces; personally paid family expenses are F3. Web: income and expense in the personal space only; transfers and contributions are not available on Web in the MVP. |

## F3. Personally paid family expense

**Goal:** record a family expense paid with a member's own money, without exposing any personal wallet.

```mermaid
flowchart TD
  A[Quick-add in a family space] --> B[Choose Expense]
  B --> C{Paid from}
  C -->|Shared wallet| D[Standard expense - F2]
  C -->|Paid personally| E[Choose payer - active members, default me]
  E --> F[Enter amount, category, date, optional note]
  F --> G[Save]
  G --> H[Shown as: Paid by A - Recorded by B]
  H --> I[Counts in family spending, no wallet balance changes]
```

| Aspect | Specification |
|---|---|
| Fields | "Paid from" choice: shared wallet or paid personally. When paid personally: payer (active members only, defaulting to the current user), category, amount, date, optional note; no wallet field. |
| Interactions | The choice appears only in family spaces. Copy explains that Pebble does not track repayment. |
| Validation and edge cases | Payer is no longer an active member at save time (rejected with a clear message). The Owner later corrects the record. A former member as payer shows "Former member". |
| Privacy | The flow requests no personal-space data. The record stores only the payer's profile ID ([D4](../architecture/technical-decisions.md#d4-personally-paid-family-expenses-approved)). |
| Data and API | The transactions endpoint with `funding_source = member_personal` and `paid_by_profile_id`. The member list returns display names and roles only. No schema change. |
| Platforms | Android only. On Web, these expenses appear only within the read-only family overview's totals and recent activity. |

## F4. Family invitations

**Goal:** the Owner invites a person, who accepts securely in the Android app or, as a fallback, on Web. Rules: [PRD section 5, Family spaces](../product/product-requirements.md#5-functional-requirements).

```mermaid
flowchart TD
  A[Owner creates family space: name, currency] --> B[Owner enters invitee email]
  B --> C[Backend creates hashed, expiring token]
  C --> D[Owner shares link via Android share sheet]
  D --> E{Invitee opens link}
  E -->|Android app installed| F[App opens invitation]
  E -->|No Android app| G[Minimal Web acceptance page]
  F --> H[Sign in or sign up]
  G --> H
  H --> I{Verified email matches invitation?}
  I -->|No| J[Explain mismatch, nothing revealed]
  I -->|Yes| K[Show space name and inviter]
  K --> L{Accept?}
  L -->|Accept| M[Membership active, open family space]
  L -->|Decline| N[Invitation declined]
```

| Aspect | Specification |
|---|---|
| Fields | Create space: name, primary currency (ISO 4217). Invite: invitee email. Owner view: pending invitations with email, created date and expiry; revoke action. |
| Interactions | Members never see invite actions. Before sign-in with a matching verified email, the link reveals nothing about the space. After accepting, the invitee lands in the family space. The Web page offers accept or decline, then directs the user to the Web companion or the Android app. |
| Validation and edge cases | Expired, revoked, declined or already accepted invitation. Already a member. Email mismatch or unverified email. Owner inviting their own email. Invitee has no account yet (sign up first, then return to the invitation). A pending invitation already exists for that email (show it instead of creating a duplicate). Space archived after the invitation was sent (invitation revoked). |
| Data and API | `POST /v1/spaces` (family). `POST`, `GET` and `DELETE /v1/spaces/{space_id}/invitations` (Owner). `GET /v1/invitations/{token}` and `POST /v1/invitations/{token}/accept` or `/decline` (authenticated invitee). Data: [database design](../architecture/database-design.md#invitations). Retries and repeated accept, decline or revoke requests follow [idempotency by table](../architecture/database-design.md#idempotency-by-table), including the proposed "reissue link" recovery when a create response is lost. Android App Links need a hosted domain, which depends on the deployment choice. |
| Platforms | Android: full. Web: acceptance page only. |

## F5. Family overview

**Goal:** members see the state of the shared space without exposing personal records. Content: [PRD section 5, Family spaces](../product/product-requirements.md#5-functional-requirements).

```mermaid
flowchart TD
  A[Select a family space - F1] --> B[Family overview]
  B --> C[Shared wallet balances and total]
  B --> D[This month: total, paid from shared wallets, paid personally]
  B --> E[Recent shared activity with who recorded it]
  B --> F[Members and roles, pending invitations for the Owner]
  E -->|Android| G[Open the record, edit per role]
  E -->|Web| H[Read-only, no navigation to a family transaction list]
  B -->|Android| I[Quick-add - F2 or F3]
```

| Aspect | Specification |
|---|---|
| Interactions | "This month" means records dated in the current calendar month. On Android, an activity item opens the record. On Web, the overview is read-only: activity items are not linked to a family transaction list, search or editing. |
| Validation and edge cases | New space with no wallets or records. Owner is the only member. Archived space (read-only banner). Records created or paid by former members. A member removed while viewing (404, return to the personal space). |
| Data and API | `GET /v1/spaces/{space_id}/overview`; Owner-only fields omitted for Members. No schema change. |
| Platforms | Android: full, with quick-add. Web: read-only overview (shared balances, monthly totals, recent shared activity, members). |

---

## Other flows

### Create savings goal (personal spaces)

```mermaid
flowchart TD
  A[Open Savings goals] --> B[Create goal]
  B --> C[Enter name, target and optional date]
  C --> D[Save goal]
  D --> E[Record goal contributions over time]
  E --> F[Update goal progress]
```

Android only in the MVP. Goal contributions do not move money or change wallet balances.

### Set the monthly budget (personal spaces)

Android only in the MVP: enter one overall monthly spending limit for the personal space; Pebble shows spent and remaining for the current month and warns when spending approaches or exceeds the limit. Category limits are deferred ([PRD](../product/product-requirements.md#5-functional-requirements)).

## Flow design requirements

- Keep the active space visible throughout financial entry.
- Use type-specific forms for income, expense, transfer and contribution.
- Do not request a category for a transfer or a contribution.
- Explain validation errors at the point of action.
- Confirm destructive actions and make recovery behaviour explicit.
- Never lose an entry silently: keep unsent entries on the device until they are saved or discarded.

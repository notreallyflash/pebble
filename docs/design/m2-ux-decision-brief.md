# M2 UX decision brief and wireframe production plan

**Milestone:** M2 — UX structure and low-fidelity flows\
**Date:** 2026-12-06\
**Status:** **Decisions A–E and items 1–6 approved by the product owner on 2026-12-06, with amendments**; see [Product-owner decisions](#product-owner-decisions-2026-12-06). **M2 UX decisions UX-1 to UX-7** from the F2 wireframe review and **UX-8** from the F3 review were approved on the same date; see [M2 UX decisions](#m2-ux-decisions). **UX-9** and **UX-10** were approved in the F4 first-pass review, and F4 received final product-owner approval on 2026-12-07. **UX-11 to UX-13** were approved in the F5 first-pass review, and F5 received final product-owner approval on 2026-12-07. The product owner then authorised the final M2 integration of the approved F1–F5 flows, and on 2026-12-07 approved M2 (low-fidelity flows) and the F1–F5 integration ([§4](#4-decision-record-and-next-step)). Open dependencies remain open ([§2.7](#27-open-dependencies-how-the-wireframes-show-them)). Nothing here changes D1–D15 or other approved product documentation.\
**Inputs:** [M2 UX audit](m2-ux-audit.md), [user flows](user-flows.md), [information architecture](information-architecture.md), [screen inventory](screen-inventory.md), [design system direction](design-system.md), [PRD](../product/product-requirements.md), [technical decisions D1–D15](../architecture/technical-decisions.md).

Labels:
- **Approved:** already decided in the documents linked here.
- **PO decision:** decided by the product owner in this brief on 2026-12-06.
- **Undecided / open dependency:** still open.
- **Recommendation:** text kept from the proposal stage. Where it differs from a PO decision, the PO decision applies.

---

## Product-owner decisions (2026-12-06)

These decisions are binding for M2 wireframes. Where the reasoning sections below differ, **this table applies**.

| # | Decision | PO decision |
|---|---|---|
| A | Android navigation | **Home · Activity · Wallets · Insights** in the primary navigation, with a floating **Add** button. Personal information stays completely isolated in family spaces. Family Insights is an **M9 dependency**, outside M2's scope. |
| B | Space switching | A **top-bar space chip** opens a **bottom sheet**. It shows each space's name, Personal or Family type, currency, the user's role and archived status. **No balances or amounts** in the switcher. Quick-add has a **fixed, read-only space context**; switching spaces requires closing quick-add first. |
| C | Personal and family separation | Budgets and goals remain **personal-space features**. Family screens never expose personal financial information. The family payer picker shows **active member names and roles only**. |
| D | Family overview | Follows the approved F5 requirements exactly: shared balances, the current-month spending split, recent activity with payer and recorder attribution, members, **Owner-only** pending invitations, and quick-add. **No** family budgets, goals, debt tracking or per-member spending comparisons. |
| E | Figma organisation | A new page **`M2 — Low-fidelity flows`** in the existing Figma file. The existing Page 1, Screens and Wireframes content is preserved without modification. |
| 1 | Record-type labels | Explicit labels **`Contribution in`** and **`Contribution out`**. *(Amended; replaces "Money in/out".)* |
| 2 | Wallet field | **Conditional on the transaction type.** Preselect the last-used or only wallet where applicable. A **personally paid family expense shows no shared-wallet field**. *(Amended.)* |
| 3 | Submission failure | **No persistent unsent-entry queue and no Home banner.** Design a submission-failure state with **Retry** and **preserved form data** only. *(Amended; replaces the unsent-entries list and banner.)* |
| 4 | Web invitation acceptance | Confirm success and offer **`Open Pebble app`**. Do **not** advertise a Web family overview until that scope is confirmed. *(Amended.)* |
| 5 | Repayment guidance (F3) | State that Pebble **does not track repayments** and that repayments **should not be recorded as another expense**. Do **not** suggest recording a repayment as money out of a shared wallet. *(Amended; the open suggestion in §2.4 is rejected.)* |
| 6 | Tagline | **Deferred to M3.** No brand copy in the wireframes. |

**Still open:** the dependencies in [§2.7](#27-open-dependencies-how-the-wireframes-show-them), family Insights (M9, [§2.8](#28-insights-in-a-family-space-not-an-m2-gate-item)), and the Web-overview hand-off scope (decision 4).

## M2 UX decisions

Approved by the product owner during the low-fidelity wireframe reviews: **UX-1 to UX-7** in the F2 review, **UX-8** in the F3 review, **UX-9** and **UX-10** in the F4 first-pass review, and **UX-11 to UX-13** in the F5 first-pass review. These are **M2 UX decisions** that govern client behaviour and wireframes. They are **not** technical decisions: they do not change D1–D15, the [PRD](../product/product-requirements.md), the [idempotency contract](../architecture/system-architecture.md#idempotency-contract) or any API.

| # | Decision | PO decision |
|---|---|---|
| UX-1 | 409 conflict recovery | **Option B.** No single-record API endpoint is added for this flow. The client keeps an **immutable snapshot of the original submitted payload** with its `client_request_id`. When a 409 `idempotency-key-reuse` occurs, the **Retrieve saved entry** action replays that exact original normalised payload with the same key; the existing contract then returns the original record, and the client shows a clear recovered result. **Edited form values are never replayed with an existing request ID.** |
| UX-2 | Unfinished entry after an app restart | At most **one unfinished quick-add draft per space**. The original draft and its request ID stay on the device until saved or explicitly discarded. Opening Add in that space shows **"Resume unsaved entry?"** with the amount, type and date where available, and the actions **Resume** (restores the exact original payload and request ID) and **Discard** (requires confirmation). A new entry never silently overwrites the draft. **No** unsent-entry queue page, Home banner or Activity banner. Resolves the open dependency in [§2.3](#23-unsent-entries-question-6); D14 is unchanged. |
| UX-3 | Required fields | **Save stays disabled until every required field is valid**, with an inline explanation at the missing or invalid field. Income and expense: a positive valid amount, a valid category and a valid wallet. Transfer: a positive valid amount and explicit, different From and To wallets in the same space. Contribution: a positive valid amount, an explicit direction and a valid wallet. The optional note and the default date never block Save. An archived or otherwise invalid category or wallet blocks submission. |
| UX-4 | Discard confirmation | Confirm only when closing would discard entered or changed data. An untouched quick-add form closes straight back to the screen it came from. Discarding a failed, unsent submission always asks for confirmation. Choices: **Keep editing** and **Discard**. |
| UX-5 | Category management | Category management is **outside F1–F5** and awaits its own design. In the F2 no-categories state, **Add category** stays disabled and is annotated. In family spaces only the Owner manages categories. No category screens or endpoints are invented. |
| UX-6 | Sample data | Generic category and wallet names in the wireframes are **illustrative sample data**. Default category and wallet naming is still pending approval ([§2.7](#27-open-dependencies-how-the-wireframes-show-them)). |
| UX-7 | Restored draft is read-only | A restored unsaved draft is **immutable until its original submission is resolved**. Its original details are shown read-only (no Edit or Change controls). The only primary action is **Retry**, which replays the exact original payload with its existing `client_request_id`; **Discard** requires confirmation. A successful replay confirms the original record; no replacement record is created, and edited values are never sent with the original request ID. Editing after a successful recovery belongs to the standard transaction-editing workflow, not draft recovery. Applies to every quick-add type and every space. |
| UX-8 | Preserve entered values when changing Paid from (F3 review) | When switching between **Shared wallet** and **Paid personally**: preserve the amount, date and optional note. Preserve the category when it remains valid in the destination path. The payer applies only to Paid personally. Retain the payer when returning to Paid personally if that person is still an active family member. Require another active payer if the previous payer is no longer active. Never expose personal-wallet information in the family flow. |
| UX-9 | Decline confirmation (F4 review) | Declining an invitation asks for confirmation on Android and on the Web acceptance page, because a declined invitation is final and reissuing a link is unresolved. Choices: **Keep invitation** and **Decline**. Joining later needs a new invitation from the Owner. |
| UX-10 | Family-space currency is chosen explicitly (F4 review) | When creating a family space, the Owner must **explicitly choose** the primary currency in the currency picker. No currency is preselected or inferred, for example from the user's locale. The chosen currency is kept on the Ready screen and the later creation screens. Each space has one primary currency, as already approved; this decision does not allow changing the currency after financial activity begins. |
| UX-11 | Family overview layout (F5 review) | Refines [decision D](#d-family-overview) without changing it. Section order: **Shared wallets** (total, then each shared wallet), **This month** (Total spending, Paid from shared wallets, Paid personally), **Recent shared activity** (the latest **five** records), **Members**. Figures are shown as labelled text, not a chart. No personal wallet balances or personal-space information. |
| UX-12 | Web overview read-only copy (F5 review) | The Web family overview states exactly: "Read-only on the web. To add or change records, use the Pebble app on Android." It has no links to individual records and no family transaction list. The latest five shared-activity records are display-only summaries and form part of the approved Web overview. They are not a browsable family transaction list. They have no links, pagination or See all action, and Web does not provide family transaction search or history. |
| UX-13 | Archived-space invitation copy (F5 review) | In an archived family space, the Owner's overview states exactly: "No invitations can be sent while the space is archived." alongside the note that archiving revoked pending invitations. No invitation functionality exists for archived spaces. |

---

## 1. Primary decisions (A–E)

### A. Android navigation

**Approved:**
- **[IA](information-architecture.md#android-navigation):** the bottom navigation is Home, Activity, Wallets and Insights, with a prominent add-transaction action. Suggested further destinations are Budgets, Savings goals, Family space, and Profile and settings. Where budgets and goals sit "is tested in prototypes".
- **[PRD](../product/product-requirements.md#5-functional-requirements):** quick-add is reachable in one tap from the main screens of the active space.
- **Family-space navigation:** how it treats personal-only budgets and goals "is a design decision for M2 and M3".

**Undecided:**
- the add action's form (floating button or centre tab)
- where budgets, goals, profile and family administration live
- whether tabs change between personal and family spaces

**Recommendation:**
- **Bottom bar:** four tabs, **Home · Activity · Wallets · Insights**, as approved in the IA, labelled with text and icons. The four tabs are the same in every space, so the structure never shifts under the user.
- **Add:** a floating action button above the bar, on Home, Activity and Wallets. It opens F2 in the active space.
- **Home** opens:
  - in a personal space, the personal dashboard (F1), with cards for monthly budget status and savings goals that open their detail screens (P12–P15)
  - in a family space, the family overview (F5)
- **Activity** lists the active space's transactions (P06). In a family space, the record-level change history (P22) opens from a record.
- **Wallets** shows the active space's wallets (P09).
- **Insights** in a personal space covers spending summaries, trends, budget and goal performance (M9). The family-space content is a dependency for M9, not an M2 blocker (see §2.8).
- **Profile and settings:** an avatar button in the top bar opens profile, preferences, export and deletion (P20).
- **Family administration** (members, invitations, ownership, archive) opens from the family overview's Members section and a "Space settings" menu, Owner actions only.

**Reasoning:**
- It implements the approved IA as written.
- A floating button is the standard Android pattern for one primary action and keeps quick-add reachable with one thumb.
- Keeping tabs constant across spaces avoids two different apps in one. Budgets and goals become home-screen cards, so no tab ever goes empty in a family space.

| Alternative | Trade-off |
|---|---|
| Centre "Add" tab (five slots, as in the existing Figma bars) | Equally reachable, but it isn't a destination and it pushes a real tab out, or crowds the bar to five. |
| A Budgets/Goals tab instead of Wallets | Makes personal-only features a tab that would be empty or hidden in family spaces, contradicting §C. |
| A separate tab bar for family spaces | Clear separation, but users relearn the navigation on every switch, and two structures must be designed and tested. |

**Affects:** F1 (F1-1, F1-3), F2 (entry point), F5 (F5-1, quick-add), and every main screen.

### B. Space switching

**Approved ([F1](user-flows.md#f1-dashboard-and-space-switching)):**
- The active space's name and type are always visible in the header.
- Switching replaces all space data on screen.
- The last-used space opens if the user is still a member; otherwise the personal space opens.
- The switcher lists name, type, currency, the user's role and an archived flag, plus "Create family space" on Android.
- The active space stays visible during entry (F2, [PRD](../product/product-requirements.md#5-functional-requirements)).
- Records are created only in the selected space ([privacy rule](../product/product-requirements.md#privacy-rule)).

**Undecided:**
- the switcher's form
- how the two contexts are told apart in greyscale
- whether the space can change inside the quick-add form

**Recommendation:**
- **Space chip** at the left of the top bar on every main screen, reading for example "Home budget · Family · EUR ▾". Its label always includes the word **Personal** or **Family** and a distinct icon, so the context is never conveyed by colour alone (and the wireframes are greyscale).
- **Bottom sheet** when the chip is tapped:
  - **Personal** section with the one personal space
  - **Family spaces** section, each showing role ("Owner" or "Member") and an "Archived" badge
  - "Create family space" (Android)
  - the current space marked with a check
- **No amounts in the switcher.** This avoids showing personal totals on a screen that may be visible while discussing family finances.
- **After switching:** the screen reloads to that space's Home, with a short confirmation ("Now viewing *Home budget*"). Optional (see §3.4).
- **No space change inside quick-add.** The form header shows the space name read-only. Recording elsewhere means closing the form and switching, which matches the [contribution guidance](user-flows.md#f2-quick-add-transaction) and D1.

| Alternative | Trade-off |
|---|---|
| Navigation drawer | Hides the active context behind a menu, and drawers are no longer standard on Android. |
| Personal/Family toggle | Very clear for one family space, but breaks when a user belongs to several. |
| Space selector inside the quick-add form | Faster for some cases, but makes wrong-space entries likely, against the PRD requirement. |

**Affects:** F1 (F1-1, F1-2, F1-4), F2 (form header), F3, F4 (landing in the new space), F5.

### C. Personal versus family data

**Approved:**
- Personal records are never visible through family membership, and no family role grants access to personal-space records ([PRD privacy rule](../product/product-requirements.md#privacy-rule), D2).
- Budgets and savings goals are personal-space only in the MVP, and shared budgets and goals are deferred ([PRD section 12](../product/product-requirements.md#12-family-space-mvp-scope--decision)).
- A personally paid expense stores only the payer's profile ID and never references their personal wallets (D4).
- Contributions are recorded only in the active space and are never linked (D1).

**Undecided:** how screens avoid hinting at personal data, and what a family space shows where personal-only features would appear.

**Recommendation:**
- Budget and goal cards exist **only** on the personal dashboard. A family overview has no budget or goal section, not even a disabled placeholder or "available in your personal space" teaser.
- The family overview, Activity and Wallets in a family space show only that space's records.
- **F3 payer picker:** display names and roles only, never balances, wallets or totals.
- **Contribution confirmation:** "Recorded in *Home budget* only." It never mentions or links the other space.
- **Switcher:** shows no amounts (§B).

| Alternative | Trade-off |
|---|---|
| "Available in your personal space" notes inside family spaces | Helps discovery, but blurs the separation and invites requests for shared budgets, which are deferred. |
| Showing the user's own personal total in the family context | Convenient for the user, but mixes contexts on a shared-purpose screen, and the approved F5 content excludes it. |

**Affects:** F1, F2 (contribution confirmation), F3 (payer picker), F5.

### D. Family overview

**Approved ([PRD](../product/product-requirements.md#5-functional-requirements), [F5](user-flows.md#f5-family-overview), D3):**
- shared wallet balances and total
- spending this month: total spending, the amount paid from shared wallets and the amount paid personally
- recent shared activity with who recorded it
- family members
- quick-add
- **No** shared budgets, shared goals, per-member comparisons or debt settlement
- "This month" is the current calendar month
- On Web it is read-only, with no navigation to records

**Undecided:** section order, the number of recent items, where pending invitations appear, and the empty and archived layouts.

**Recommendation (Android; Web identical without quick-add or record links):**
1. Space chip (header), plus an archived banner when relevant.
2. **Shared balances:** a total, then the list of shared wallets. Empty: "No shared wallets yet" with "Add wallet" (Members may create shared wallets, D2).
3. **This month:** three figures with labels, "Total spending", "Paid from shared wallets" and "Paid personally". Text labels, not a chart, so the split is readable without colour.
4. **Recent shared activity:** the last 5 records. Each row shows type, category, amount, date and "Recorded by *name*", plus "Paid by *name*" for personally paid expenses and "Former member" where applicable. "See all" opens the Activity tab (Android only).
5. **Members:** names and roles. The Owner also sees "Pending invitations (n)" and "Invite". **No per-member amounts.**
6. **Quick-add** floating button (Android).

No income figure is shown, because the approved content lists spending only.

| Alternative | Trade-off |
|---|---|
| Activity first | Puts the newest records first, but the approved goal is "the state of the shared space", which balances express better. |
| Members on a separate screen only | Shorter overview, but members are part of the approved content. |
| A chart for this month's split | More visual, but needs colour or legends. Out of scope for greyscale low fidelity; can be revisited in M3. |

**Affects:** F5 (F5-1, F5-2), F3 (how personally paid expenses appear), F4 (landing and pending invitations).

### E. Figma organisation

**Approved ([design resources](design-resources.md)):**
- The original Figma file remains the design source of truth and must not be discarded or replaced.
- M2 wireframes are greyscale and create no competing visual identity.

**Undecided:** a new page in the existing file or a separate file.

**Recommendation:**
- Add a **new page, "M2 — Low-fidelity flows"**, to the existing Pebble file.
- Leave **Page 1** (Screens, Wireframes, App Description) completely unchanged: no renaming, moving or deleting.
- Inside the new page, place one section per flow (F1–F5), plus "Components (low-fi)" and "Gate review".
- Name frames by flow, screen and state, for example `F2 / Expense form / Validation – amount`.

**Reasoning:**
- One file keeps a single source of truth, as the approved resources document intends.
- Low-fi components can be reused across sections without publishing a team library.
- M3 can then work next to both the old visual work and the new flows.
- A separate page keeps the old work intact and out of the way.

| Alternative | Trade-off |
|---|---|
| Separate M2 file | Full isolation, but a second source of truth, and components can't be shared without publishing a library. |
| Figma branch of the existing file | Clean review and merge, but needs a paid Organisation plan and adds process for a solo project. |
| Reusing the existing Wireframes section | Fewer pages, but it mixes with unlabelled legacy skeletons and risks overwriting them. |

**Affects:** all flows; no product impact.

---

## 2. Further questions from the audit

Each item gives the question, what's approved, what's undecided, the recommendation, alternatives, and the screens affected.

### 2.1 Record-type wording (audit question 4)

- **Approved:**
  - four types: income, expense, transfer, contribution with direction in or out
  - direction is required, with no default
  - a contribution is not income or expense
  - after saving, a note that only this space was updated
- **Undecided:** the user-facing labels.
- **Recommendation:**
  - Type selector: **Expense · Income · Transfer · Money in/out**.
  - The direction is written out in full: "Money **into** this space (from outside)" or "Money **out of** this space (to outside)".
  - "Contribution" stays the internal and API term.
  - The confirmation reads "Saved in *space* only. If this money also needs recording elsewhere, switch space and add it there."
- **Alternatives:**
  - "Contribution" as the label: matches the documents, but users may read it as a donation.
  - "Add money / Withdraw": clear, but sounds like a bank action.
- **PO decision (amended):** use the explicit labels **`Contribution in`** and **`Contribution out`**. This replaces the "Money in/out" recommendation above. The confirmation still states that only this space was updated.
- **Affects:** F2-1, F2-4, F2-5.

### 2.2 Default-wallet indicator (question 5)

- **Approved:** the default-wallet rule ([PRD](../product/product-requirements.md#5-functional-requirements), D13). It is never arbitrary.
- **Undecided:** how a preselected wallet is made noticeable.
- **Recommendation:**
  - The wallet field is always visible above Save, pre-filled with a hint ("last used" or "only wallet"), and is one tap to change.
  - When no wallet can be preselected, the field reads "Choose a wallet" and Save stays disabled, with the reason shown.
- **Alternative:** hide the wallet in a collapsed "More" area. Faster, but risks unnoticed wrong-wallet entries.
- **PO decision (amended):** the wallet field is **conditional on the transaction type**:
  - income, expense and contributions: one wallet, preselected (last used or only wallet) where the rule applies
  - transfers: explicit source and destination, never preselected
  - **a personally paid family expense shows no shared-wallet field**
- **Affects:** F2-2, F2-3, F2-4, F3-2.

### 2.3 Unsent entries (question 6)

- **Approved:**
  - Entries are never lost silently.
  - Android keeps unsent entries with their request ID and retries with the same ID ([idempotency contract](../architecture/system-architecture.md#idempotency-contract)).
  - Network failures keep the entry.
- **Undecided:** where unsent entries are seen and managed.
- **Recommendation:**
  - On failure, the form stays open, showing "Not saved — no connection" with **Retry** and **Keep for later**.
  - Kept entries appear in a banner on that space's Home and Activity: "Unsent entries (n)". The banner opens a list with Retry and Discard for each entry. Discard needs confirmation.
- **Alternative:** a fully automatic background queue. Less effort, but the user can't tell what is saved, and conflicts (409) need a person to review them anyway.
- **PO decision (amended):** **no persistent unsent-entry queue and no Home banner.** Design a submission-failure state that keeps the form data and offers **Retry** (same request ID). The "Keep for later", banner and list recommended above are withdrawn.
- **Consistency check (resolved by [UX-2](#m2-ux-decisions), not a change):** the approved documents say an unsent entry is kept on the device, including after an app restart, until it is saved or discarded ([idempotency contract](../architecture/system-architecture.md#idempotency-contract), [flow design requirements](user-flows.md#flow-design-requirements)). The failure state meets this while the form is open. **How a preserved entry reappears after an app restart without a queue or banner** was open and is now resolved by UX-2 (below). D14 is not changed.
- **PO decision (F2 review):** resolved by [UX-2](#m2-ux-decisions): one unfinished draft per space and a "Resume unsaved entry?" prompt when Add is opened in that space. Still no queue page or banner.
- **Affects:** F2-5.

### 2.4 Repayment guidance for personally paid expenses (question 7)

- **Approved:**
  - No reimbursement or debt tracking (D4).
  - Recording a repayment as an expense double-counts spending. The MVP guidance is "a design-phase copy task" (D4 known limitation).
  - A contribution out of a space changes the wallet balance and is not spending ([PRD section 6](../product/product-requirements.md#6-financial-rules-and-definitions)).
- **Undecided:** the copy, and whether it suggests how to record a repayment.
- **Recommendation:**
  - Helper text on the "Paid personally" option: "Pebble doesn't track who owes whom. If the family later repays this, don't record the repayment as another expense."
  - **Needs your confirmation:** whether the copy should go on to suggest recording the repayment as **Money out** of the shared wallet. That would be consistent with the approved accounting rules, but it is guidance the documents don't yet state.
- **Alternative:** say nothing about repayments. Simpler, but leaves the double-counting trap that D4 identifies.
- **PO decision (amended):** the copy states that **Pebble does not track repayments** and that **repayments should not be recorded as another expense**. It does **not** suggest any other way to record a repayment; the open suggestion above is **rejected**.
- **Affects:** F3-2.

### 2.5 Web acceptance page hand-off (question 8)

- **Approved:**
  - The Web page offers accept or decline, then directs the user to the Web companion or the Android app.
  - On Web, a family space shows only its read-only overview.
- **Undecided:** what is shown after acceptance or decline.
- **Recommendation:**
  - **Accept:** "You've joined *space*" with two actions, "Open the Pebble app" (primary) and "View the family overview on the web".
  - **Decline:** "Invitation declined" with a link to the user's dashboard.
- **Alternative:** redirect straight to the Web overview. One fewer step, but it hides that recording happens in the Android app.
- **PO decision (amended):** after acceptance, the Web page **confirms success and offers `Open Pebble app`** only. It does **not** advertise the Web family overview until that hand-off scope is confirmed (**open dependency**). Decline shows a confirmation.
- **Affects:** F4-6, F4-8 (Web).

### 2.6 Tagline (question 9)

- **Approved:** wireframes carry no brand styling.
- **Undecided:** whether "Coach your way into the world of finances" stays.
- **Recommendation:** defer to M3. Not a gate item.
- **PO decision:** deferred to M3.
- **Affects:** none in M2.

### 2.7 Open dependencies: how the wireframes show them

These stay open. The wireframes show them with neutral placeholders, so the gate can proceed without inventing rules.

| Dependency | Approved or undecided | Wireframe treatment (Recommendation) | Affects |
|---|---|---|---|
| Invitation expiry period | Expiry exists; the period is open | "Expires in N days" placeholder | F4-3, F4-4, F4-7 |
| "Reissue link" | Proposed, awaiting confirmation | Draw a "Copy new link" action in the pending list, labelled *proposed* | F4-4 |
| Hosted domain for App Links | Open | Show both the app path and the Web page path; no domain text | F4-5 |
| Default category names and sample wallet names | Default category names and default wallet names: pending approval ([UX-6](#m2-ux-decisions)). Home budget sample wallet names "Shared account" and "Household cash": approved for consistency only, not approved defaults | Generic placeholder category names (for example "Shared category A"), annotated as illustrative sample data. Home budget uses Shared account (EUR 250.00) and Household cash (EUR 120.00) in F2, F3, F5, the Member variants and copied backgrounds | F2-2, F2, F3, F5 |
| Wallet `opening_date` semantics | Open; blocks historical balances (M5) | F1 empty state links to wallet creation only; the wallet form is not part of the M2 core | F1-3 |
| Ownership transfer or removal in an archived space | Open | An archived space shows the banner, "Unarchive" for the Owner and "Leave" for Members (both approved); other admin actions not drawn | F5-1 |
| Recent-categories endpoint | Described in F2 | "Recent" group at the top of the category picker | F2-2 |
| F1 switcher row → F4 create-family-space flow | **Integrated** (final M2 integration review; approved 2026-12-07) | F1 was approved with its "+ Create family space" row unlinked. All three F1 switcher rows (`2032:385`, `2034:914`, `2034:989`) open F4 Create family space (`2092:7756`); the F4 entry copy stays connected | F1-2, F4-1 |
| F1/F4 → F5 family overview | **Integrated** (final M2 integration review; approved 2026-12-07) | Links into F1's family Home frames now open F5: Owner overview (`2099:8626`) and archived Member overview (`2099:9843`). F4 "Not now" opens the new empty Owner overview (`2099:9648`), "Already a member" opens the Member overview (`2099:9000`) and accepting opens "Member — just joined" (`2108:9782`). F1 `2032:304`, `2032:344` and F4 `2092:8972` are kept, marked superseded and have no live actions | F1-1, F4-1, F4-8, F5-1 |
| Web family-overview entry route | Open ([decision 4](#product-owner-decisions-2026-12-06), [§2.5](#25-web-acceptance-page-hand-off-question-8)) | The F4 Web acceptance result does not link to the Web overview; no web address is shown while the hosted domain is undecided | F4 Web, F5 Web |

### 2.8 Insights in a family space (not an M2 gate item)

- **Approved:**
  - Insights covers income versus expenses, spending by category and trends.
  - Budget and goal performance apply only where budgets and goals exist (personal spaces).
  - Family-level reports are Should-have.
- **Undecided:** what the Insights tab shows when a family space is active.
- **Recommendation:** decide in M9. For the M2 navigation wireframes, show the tab with a neutral placeholder in family spaces.
- **PO decision:** family Insights is an **M9 dependency**, outside M2's scope.
- **Affects:** navigation only; no F1–F5 screen.

---

## 3. Wireframe production plan

### 3.1 Order

The order follows the dependencies: shared pieces first, then flows in the order users meet them, with Web screens after their Android counterparts.

| Step | Work | Output | Required |
|---|---|---|---|
| 0 | Create the "M2 — Low-fidelity flows" page and its sections | Empty page structure | Yes |
| 1 | Low-fi component kit (§3.2) | Components used by every flow | Yes |
| 2 | **F1** Android: top bar with space chip (F1-1); switcher sheet (F1-2); personal dashboard (F1-3); removed-from-space notice (F1-4) | 4 screens plus states | Yes |
| 3 | **F2** Android: type and amount (F2-1); income/expense form (F2-2); transfer (F2-3); Contribution in/out (F2-4); save result and submission failure (F2-5) | 5 screens plus states | Yes |
| 4 | **F3** Android: "Paid from" choice (F3-1); paid-personally fields (F3-2); saved record (F3-3) | 3 screens plus states | Yes |
| 5 | **F5** Android: family overview (F5-1); record opened from activity (F5-2) | 2 screens plus states | Yes |
| 6 | **F4** Android: create family space (F4-1); invite (F4-2); share (F4-3); pending invitations (F4-4); invitation landing (F4-5); details (F4-6); unavailable (F4-7); result (F4-8) | 8 screens plus states | Yes |
| 7 | **Web companion:** shell; personal dashboard and switcher (F1); income/expense form (F2); read-only family overview (F5); acceptance page and results (F4) | 5 screens plus states | Yes |
| 8 | Connect frames into click-through flows; check every state in the audit's [missing-states table](m2-ux-audit.md#6-missing-states) | Prototype links, coverage list | Yes |
| 9 | Gate review pack: the flows, decisions taken, open dependencies, data and API confirmations | One "Gate review" section | Yes |

F5 comes before F4 because F4 ends by landing in the family overview.

### 3.2 Shared components (design once, reuse)

| Component | Used in |
|---|---|
| Top app bar with **space chip** and avatar | All main screens |
| Space switcher bottom sheet (Personal and Family sections, role, archived badge) | F1, F4 |
| Bottom navigation (Home · Activity · Wallets · Insights) and **Add** floating button | All main Android screens |
| Amount entry with numeric keypad | F2, F3 |
| Type selector (Expense · Income · Transfer · Contribution in · Contribution out) | F2, F3 |
| Form field rows: category picker (with a "Recent" group), wallet picker (shown only for types that use a wallet, with "last used" or "only wallet" hint), date, note, member picker | F2, F3, F4 |
| Inline field error | F2, F3, F4 |
| List row: transaction or activity, with type label, "Recorded by" / "Paid by" / "Former member" | F1, F5 |
| Summary blocks: balance total, wallet list, "This month" three-figure block | F1, F5 |
| Banners: archived (read-only), notice (removed from space) | F1, F2, F5 |
| Snackbar or confirmation (saved; "saved in this space only") | F2, F3, F4 |
| Non-blocking warning (negative balance) | F2 |
| Confirmation dialog (revoke invitation; discard an unsaved form, as approved in [UX-4](#m2-ux-decisions)) | F2, F4 |
| Empty state block (message and next action) | F1, F2, F4, F5 |
| Loading placeholder (skeleton) | All |
| Error state block (message and retry) | All |
| Invitation card (space name, inviter, expiry, actions) | F4 |
| Web shell: sidebar (Dashboard, Transactions, Spending summaries, Family overview, Account) and header with space chip | Web screens |

### 3.3 Essential states per flow (required)

| Flow | Empty | Loading | Validation | Success | Error | Confirmation | Restricted / read-only |
|---|---|---|---|---|---|---|---|
| F1 | Only a personal space; no wallets (Android create; Web note) | Space list; dashboard | — | Switched | Removed from space (404) | — | Archived banner; Web family space shows the overview only |
| F2 | No categories of the kind; no wallets | Saving | Amount; category; same wallets; direction; wallet not chosen | Saved; "saved in this space only"; negative-balance warning | Submission failure: form data preserved, Retry; 409 "already saved differently"; space 404 | — | Archived wallet or space; Web: income and expense only |
| F3 | Owner the only member (payer = me) | Saving; members | Payer no longer active | "Paid by · Recorded by" | Network; space 404 | — | Android only |
| F4 | No pending invitations | Creating link; loading invitation | Invalid email; own email; already pending (show it) | Shared; accepted (Android: lands in F5; Web: success with `Open Pebble app`); declined | Expired, revoked, declined, already accepted; already a member; mismatch or unverified (nothing revealed) | Revoke | Members see no invite actions; Web acceptance only |
| F5 | No shared wallets or records; Owner the only member | Overview | — | — | Removed while viewing (404) | — | Archived; Owner-only fields hidden; Web read-only |

### 3.4 Optional (recommended, not required for the gate)

- "Now viewing *space*" confirmation after switching (F1).
- Larger Android layout (tablet or foldable) for F1 and F5; narrow and wide Web variants beyond the main breakpoint.
- Sign-in and registration redesign (P02, P03), beyond the invitation landing step.
- Onboarding (P01).
- Family administration beyond invitations: members list, ownership transfer, leave, archive (P18). These are approved features, not F1–F5.

---

## 4. Decision record and next step

The product owner approved A–E and items 1–6 on 2026-12-06, with the amendments in [Product-owner decisions](#product-owner-decisions-2026-12-06).

**Next step:** M2 is approved (final M2 integration sign-off, 2026-12-07, below). High-fidelity work follows the separate visual-direction rollout plan and starts only after product-owner review of that plan. Wireframe production started at step 0 of the plan, in the new Figma page only, beginning with F1.

**F1 review:** the product owner approved F1, with its "+ Create family space" row left unlinked until F4 existed. No separate dated record of the F1 review exists.

**F2 review (2026-12-06):** the product owner approved M2 UX decisions [UX-1 to UX-7](#m2-ux-decisions), and F2 was approved. **F3 review:** the product owner approved M2 UX decision [UX-8](#m2-ux-decisions), and F3 was approved. **F4 first-pass review:** the product owner approved M2 UX decisions [UX-9 and UX-10](#m2-ux-decisions) and deferred connecting the F1 switcher row to F4 ([§2.7](#27-open-dependencies-how-the-wireframes-show-them)). **F4 final review (2026-12-07):** F4 was approved by the product owner. The F1 → F4 integration link stayed deferred at that review (since integrated; see [§2.7](#27-open-dependencies-how-the-wireframes-show-them)), and the invitation expiry period, "reissue link" and hosted domain for App Links remain open. **F5 first-pass review:** the product owner approved M2 UX decisions [UX-11 to UX-13](#m2-ux-decisions) and kept Pat as the Owner in the archived-space example, consistent with F1, where Alex is a Member of Parents' house (illustrative sample data, as in [UX-6](#m2-ux-decisions)). **F5 final review (2026-12-07):** the product owner approved a clarification to UX-12 (the latest five shared-activity summaries are display-only and part of the approved Web overview), and F5 was approved. The F1/F4 → F5 integration links stayed deferred at that review (since integrated; see [§2.7](#27-open-dependencies-how-the-wireframes-show-them)), and the Web overview entry route and hosted domain remain open.

**Outside the M2 design scope (F5 review):** the Activity tab and the "See all" destination, the full transaction editing and deletion flows, the detailed change-history screen (P22), the full Unarchive and Leave flows, wallet creation, and other administrative operations not in the approved M2 flows. These remain product features; they are not cancelled. The approved Owner **Unarchive** and Member **Leave** controls stay in the archived overview with their role visibility, and the wireframes annotate their destinations as outside the current M2 flows.

**Final M2 integration review (approved by the product owner on 2026-12-07):** the product owner authorised connecting the approved F1–F5 flows and, during the review, approved: Member-context quick-add for all five transaction types with its essential form interactions; picker overlays for category, wallet, date, note and payer in the integration frames; a dedicated quick-add for a newly joined Family space with no shared wallets; Home budget versions of the F4 members and invitation screens; separate Owner save results for expense, income and transfer; and aligned sample wallet names ([§2.7](#27-open-dependencies-how-the-wireframes-show-them)). The integration frames are in their own Figma section and reuse the approved F2–F5 screens; only who is signed in, the space, the presentation of pickers and the link destinations change. Drawn:

- the F1 → F4 and F1/F4 → F5 links in [§2.7](#27-open-dependencies-how-the-wireframes-show-them), and a "Member — just joined" F5 frame for accepted invitations;
- Member (Sam) quick-add in Home budget for expense, income, transfer, contribution in and contribution out, from either wallet. Picker overlays close back onto the form that opened them with its entered values intact, or open the same transaction with only the chosen field changed. Transfers run in both directions and the To wallet is always different from the From wallet; contributions have no category. Every save, Close and Discard returns to the Member overview. Validation, failure with Retry and the restored draft ([UX-1](#m2-ux-decisions), [UX-7](#m2-ux-decisions)) have Member versions;
- for an expense paid personally, Sam is the default payer, Alex (Owner) can be chosen from the form, Sam is always the recorder, and the saved record shows payer and recorder separately. Paid from can be changed with the entered details kept ([UX-8](#m2-ux-decisions));
- Member quick-add in the newly joined Family space: an expense paid personally can be recorded with Sam (default) or Alex as payer, Sam recording; no shared wallet balance changes. Shared-wallet expenses, income, transfers and contributions show a no-shared-wallets notice. Nothing routes to Home budget, and wallet creation stays outside the M2 flows;
- invitations: Home budget versions of the F4 Owner members-and-invitations, Invite member, invitation created, share, revoke confirmation and revoked screens, and the Member view. In both Home budget and Family space, entering an email that already has a pending invitation shows the existing invitation (the approved F4 "Pending invitation already exists – shown instead" screen) and creates nothing, "View pending invitations" returns to the list, and after revoking the same email can be invited again through the approved path. In Family space this corrects a link: the screen was drawn in F4 but not reached from the members list with `sam@example.com` pending; the F4 screens themselves are unchanged. `invitee@example.com` and `sam@example.com` are illustrative placeholders;
- every Owner and Member save result shows the balances after its own transaction. Alex's expense, income and transfer saves now end on their own results; the approved shared F2 result frame is kept unchanged but is no longer reached;
- Home budget, Parents' house and the newly created "Family space" stay separate in identity, membership and navigation; F1 Home copies behind sheets, dialogs and save results show the matching F5 overview; the archived Owner example (Pat) is annotated as a standalone state.

Apart from the two link changes above (Alex's four saving screens and the Family space members list's Invite member link), Alex's original F2 and F3 frames, their full-frame pickers and their paths are unchanged. Not drawn, by design: a transfer swap control (the approved transfer form has none; the reverse direction is chosen with the From picker) and a Family space record detail view. No product policy changes.

**Final M2 integration sign-off (2026-12-07):** the product owner approved M2 — low-fidelity flows — and the F1–F5 integration described above, including the Family space duplicate-invitation correction. Verified before sign-off in the M2 Figma page: all 22 integration paths pass (Owner and Member quick-add for all five transaction types, payer choice, the newly joined Family space, Home budget and Family space invitations including duplicate prevention and re-inviting after a revoke, and F1 → F4 → F5); 328 frames and 1,110 prototype links, with no link to a missing frame and none into a superseded frame; every wireframe stays greyscale at 412 × 917. The duplicate-invitation screen is reached in Family space only from the members list's Invite member action while `sam@example.com` is pending. The open dependencies below stay open; this sign-off does not resolve them.

**Remaining open dependencies:**
- the items in [§2.7](#27-open-dependencies-how-the-wireframes-show-them)
- the Web family-overview hand-off ([§2.5](#25-web-acceptance-page-hand-off-question-8))
- family Insights (M9)

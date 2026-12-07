# Visual Direction v2: high-fidelity rollout plan

**Status:** approved by the product owner on 2026-12-07 as the execution plan for M3 high-fidelity design (milestone M3, Design system and high-fidelity prototype). High-fidelity execution is scheduled after M5 (Core finance workflows) and before M7 (Client applications), as set in the [roadmap](../planning/roadmap.md) and [milestones](../planning/milestones.md). Phase 1 has not started, and no high-fidelity production screens beyond the approved pilots have been built. The design foundation remains the approved Visual Direction v2 (approved 2026-12-07), the B2.1 brand direction, the design tokens, and the approved Android pilot `2152:354` and Web pilot `2160:1190` (Web pilots corrected to [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp) and approved in principle on 2026-12-07). M2 (low-fidelity flows and the F1–F5 integration) was approved on 2026-12-07.\
**Inputs:** [M2 UX decision brief](m2-ux-decision-brief.md), [PRD section 14 — client platform scope](../product/product-requirements.md#14-client-platform-scope-mvp), [screen inventory](screen-inventory.md), [information architecture](information-architecture.md), [user flows](user-flows.md), Figma page "Pebble — Visual Direction v2".

This plan applies the approved visual direction to the approved product scope and does not change the PRD. Android is the primary, full-featured client; Web is a focused companion, and feature parity is not a goal for the MVP.

## Approach

- **Android first, one complete flow at a time.** Each phase delivers a coherent, linked, production-quality Android flow with all essential states. Only after that flow is approved is its Web counterpart designed, and only where PRD section 14 gives Web that capability. Old screens are not converted wholesale, and the phase order below is fixed.
- **Source of truth.** Structure, copy and states come from the approved M2 wireframes; visual treatment comes from Visual Direction v2 (tokens, Poppins and Manrope text styles, components). M2 frames stay greyscale and untouched; high-fidelity frames go on a new Figma page, one section per phase.
- **Phase review and quality gate.** Before a phase is submitted for product-owner approval: token and text-style binding audit; contrast check of every new colour pair; Android fit checks at 412 × 917, 393 and 360 px; Web counterparts at 1440 × 1024 and a narrow width; prototype links; and a check against the platform matrix below. The next phase starts only after approval.
- **Historical references.** Page 1 screens (`27:2` old dashboard, `35:41` old wallet, `195:246` old insights, `194:3` old login, `36:134` old desktop view) are references only; their figures and personal sample data are not reused. The indigo balance-card pilots (`2131:142` Android, `2153:759` Web) are kept as historical comparisons.
- **Sample data** stays illustrative and consistent with the pilots (Alex, Sam, Pat; Everyday account €3,720.50, Savings €1,100.00; Home budget wallets "Shared account" and "Household cash").
- **Not in this plan:** a dark theme, and installing the B2.1 logo in the application; both need separate approval.

## Platform matrix (from PRD section 14)

| Capability | Android | Web |
|---|---|---|
| Sign up, sign in, recover access | Yes | Yes |
| Space switching | Yes | Yes; a family space shows only its read-only overview |
| Personal dashboard: balances, month summary, budget and goal status | Yes | Yes, display-only. The per-wallet balance breakdown is dashboard information, not wallet management |
| Income and expense entry | Personal and family spaces | Personal space only |
| Transfers and contributions | Yes | No |
| Transaction history, search, review, editing and deletion | Yes (per role) | Personal-space income and expense only |
| Family transaction creation (including personally paid expenses), history, search and editing | Yes | No |
| Family overview: shared balances, monthly totals, recent shared activity, members | Yes, with quick-add | Read-only |
| Family activity history | Yes | No |
| Family administration: create space, invite, members, ownership, leave, remove, archive, delete | Yes | No |
| Invitation acceptance | Yes | Minimal standalone page |
| Negative-balance warning | Yes | Yes |
| Spending summaries: income vs expenses, spending by category | Yes | Yes |
| Trends, budget performance and goal-progress insights | Yes | No |
| Wallet and category management | Yes | No |
| Monthly budget and savings-goal management | Yes | No |
| Profile and preferences | Yes | No |
| Account: sign out, data export, account deletion | Yes | Minimal account page |

**Navigation** ([information architecture](information-architecture.md#web-navigation)). Android: Home, Activity, Wallets, Insights in the bottom bar, with a prominent add action. Web sidebar: Dashboard, Transactions, Spending summaries, Account; the read-only Family overview replaces the Dashboard when a family space is active; invitation acceptance is a standalone page outside the sidebar. Web has no Wallets destination.

## Approved building blocks

- **Tokens:** Primitives 19, Semantic 30, Dimension 15. **Text styles:** 13 (Poppins headings and numbers, Manrope body and labels).
- **Components:** Button (Primary, Secondary, Tertiary × Default, Hover, Focused, Pressed, Disabled; Primary Loading), Status badge (5), Space chip, Nav item (Android), Web nav item, Input field (5 states), Transaction row (Expense, Income, Transfer × Default, Hover; the Transfer row is used on Android only), Summary card, Bottom navigation, 22 icons.
- **Android pilot** `2152:354` (light balance card), with fit checks `2152:400`, `2152:540`, `2152:680`.
- **Web pilot** `2160:1190` (light balance card): sidebar with Dashboard, Transactions, Spending summaries and Account; Add transaction for personal income and expense; total balance; monthly income and spending; recent personal income and expense; a display-only Balances card. Scope and navigation annotation: `2167:959`.

## Phases

Each phase lists its Figma source, components to reuse, new components, data and states, Android and Web scope, and dependencies.

### 1. Personal overview and space switching (P05, P04)
- **Figma source:** Android pilot `2152:354` and its fit checks; Web pilot `2160:1190`; M2 F1 section `2031:15` (dashboard default `2031:18`, empty `2031:314`, switcher `2032:385`, switcher loading `2032:504`).
- **Reuse:** balance card treatment, Summary card, Transaction row, Button, Space chip, Bottom navigation, Web nav item.
- **New components:** space switcher sheet (rows with role and archived state; "+ Create family space" on Android only), balance card as a component, skeleton loading set, empty-state block.
- **Data and states:** default, empty (no wallets), loading, offline or failed refresh with Retry, negative balance (warning badge, not red), many wallets (balance split wraps or scrolls).
- **Android:** personal dashboard and space switching, with the entry point to create a family space.
- **Web:** the approved Web overview, with total balance, monthly income and spending, recent personal income and expense, and display-only wallet balances. Space switching from the sidebar chip; no "+ Create family space". Budget status and goal status are **recorded as future display-only dashboard requirements** (PRD section 14) and are added in phase 6; no budget or goal management on Web.
- **Dependencies:** wallet `opening_date` semantics for any historical balance; final copy for empty states.

### 2. Personal transactions and wallets (P06, P08 on both clients; P09–P11 Android only)
- **Figma source:** no approved M2 wireframes (outside F1–F5); Page 1 `35:41` as reference only.
- **Reuse:** Transaction row, Summary card, Input field, Badge, Button.
- **New components:** list section header and day grouping, search and filter bar, filter chips, record detail header, confirmation dialog; Android only: record attribution row (payer and recorder for family records), wallet card and list item, wallet detail header, wallet form.
- **Data and states:** loading, empty, no results, long lists, edit and delete confirmation, archived wallet (read-only).
- **Android:** transaction history, search, review, editing and deletion for every record type (per role); wallet overview, detail and create, edit and archive.
- **Web:** P06 and P08 for personal-space income and expense only: history, search, review, editing and deletion. No transfer or contribution records or filters, and no wallet screens.
- **Dependencies:** low-fidelity structure for these screens (not covered by M2); a UX pass for editing and deletion.

### 3. Transaction entry flows (P07; F2, F3)
- **Figma source:** F2 `2041:876` (89 frames), F3 `2080:5823` (33 frames), Member variants in the M2 integration section `2114:10516`.
- **Reuse:** Input field, Button (Loading on Save prevents duplicate submission), Badge, Space chip.
- **New components:** amount entry with type selector, category picker and grid, wallet picker, payer picker (Android), date picker trigger, bottom sheet, save-result screen, inline validation message, banner (success and error).
- **Data and states:** every state drawn in M2 (validation, submission failure with Retry, restored draft, archived wallet, payer no longer active, no categories) plus loading on Save.
- **Android:** all approved transaction types in personal and family spaces: income, expense, transfer, contribution in and out, and personally paid family expenses.
- **Web:** income and expense in the personal space only, as a dialog or side panel. The type selector offers Income and Expense only; transfer, contributions and personally paid family expenses are not shown.
- **Dependencies:** default category names (UX-6); recent-categories endpoint; category management is outside F1–F5.

### 4. Family overview (P17; F5)
- **Figma source:** F5 `2099:8622` (Owner `2099:8626`, Member `2099:9000`, empty `2099:9648`, archived record `2099:9991`, Web archived `2099:10315`); "Member — just joined" in the integration section.
- **Reuse:** overview layout from phase 1, Summary card, Transaction row, Badge (Shared, archived), Button.
- **New components:** member avatar and member row, shared-wallet card, payer and recorder attribution, archived-space banner, role label.
- **Data and states:** Owner, Member, empty new space, archived (read-only; Unarchive and Leave visibility by role), no shared wallets.
- **Android:** overview with quick-add, members and activity entry points.
- **Web:** read-only overview: shared balances, monthly totals, the latest five shared-activity summaries (UX-12), members. No quick-add, no family transaction list or history, no administration.
- **Dependencies:** Web family-overview entry route; Unarchive and Leave flows are outside M2.

### 5. Family invitations and members (P18, P19 Android; P21 both)
- **Figma source:** F4 `2092:7752` (42 frames, including duplicate-pending `2092:8652` and Web pages W1–W4); Home budget variants in `2114:10516`.
- **Reuse:** Input field, Button, Badge (pending, expired), banner, dialog.
- **New components:** invitation row (pending, revoke), share hand-off card, invitation details card, minimal Web invitation page layout.
- **Data and states:** create, validation, no connection, duplicate pending shown instead, revoked, declined, email not verified, expired, signed-out link opening.
- **Android:** full family administration (create space, invite, members, ownership, leave, remove, archive, delete) and invitation acceptance.
- **Web:** invitation acceptance only, as a minimal standalone page outside the sidebar (F4 W1–W4). No member or invitation management.
- **Dependencies:** invitation expiry period, "Reissue link", hosted domain for App Links (keep neutral placeholders).

### 6. Insights and remaining screens (P01–P03, P12–P16, P20, P22)
- **Figma source:** no M2 wireframes; Page 1 `194:3` (login) and `195:246` (insights) as references only.
- **Reuse:** cards, Summary card, Button, Input field, Badge.
- **New components:** chart components (income vs expenses, spending by category; values labelled, not shown by colour alone), progress bar for budget and goal status, onboarding illustration slot, settings list row.
- **Data and states:** no data yet, partial month, loading, error; budget over limit uses warning, not red.
- **Android:** sign up, sign in and recovery; full Insights (trends, budget performance, goal progress); monthly budget and savings-goal management (P12–P15); profile and preferences; activity history (P22).
- **Web:** sign up, sign in and recovery (P01–P03); Spending summaries (income vs expenses, spending by category); minimal account page (sign out, data export, account deletion). When the phase 6 budget and goal data is available, the Web dashboard from phase 1 is updated with **display-only** budget status and goal status. No Web budget or goal management screens, trends, preferences or activity history.
- **Dependencies:** low-fidelity structure for these screens; budget and goal rules as documented in the PRD; family Insights is M9.

### 7. Web companion shell and remaining Web screens
- **Figma source:** Web pilot `2160:1190`, scope annotation `2167:959`; F4 W1–W4 and F5 W2.
- **Reuse:** Web nav item, Button hover and focus states, overview columns, Transaction row hover.
- **New components:** Web page header, sidebar collapsing to a menu on narrow widths, dialog or side panel for income and expense entry, transaction table or list for personal income and expense.
- **Data and states:** the states of the Web counterparts from phases 1–6, plus narrow-width layouts, hover and keyboard focus on every interactive element.
- **Android:** none; this phase assembles the Web companion.
- **Web:** one navigation (Dashboard, Transactions, Spending summaries, Account; Family overview in a family space) joining the Web screens approved in phases 1–6. Only what PRD section 14 gives Web; no new Web capabilities.
- **Dependencies:** whether personal destinations stay visible in the sidebar while a family space is active; Web family-overview entry route; hosted domain for the Web invitation page.

## Open dependencies

Single list of the open items named in the phases above. None is resolved by the visual approval.

| Dependency | Phases |
|---|---|
| Wallet `opening_date` semantics | 1 |
| Low-fidelity structure for screens outside F1–F5 | 2, 6 |
| UX pass for transaction editing and deletion | 2 |
| Default category and wallet names (UX-6) | 3 |
| Recent-categories endpoint | 3 |
| Web family-overview entry route | 4, 7 |
| Ownership transfer or removal in an archived space | 4, 5 |
| Invitation expiry period; "Reissue link" | 5 |
| Hosted domain for App Links and the Web invitation page | 5, 7 |
| Web sidebar while a family space is active | 7 |
| Family Insights (M9) | 6 |
| Product tagline "Money, made clearer." (proposed, not approved) | — |
| Installing the B2.1 logo in the application | — |

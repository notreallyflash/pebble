# M2 UX audit — existing Figma file

**Milestone:** M2 — UX structure and low-fidelity flows\
**Date:** 2026-12-06\
**Status:** Audit. The audit proposes nothing for approval. It records what exists, what the approved flows need, and what must be decided before the [UX review gate](user-flows.md#ux-review-gate).\
**Figma file:** [Pebble – your complete finance ecosystem](https://www.figma.com/design/FQiqgxgS54b5FWyqdNRYPU/Pebble---your-complete-finance-ecosystem?node-id=0-1) ([design resources](design-resources.md))

> **Historical baseline.** This audit records the state of the existing Figma file before the M2 wireframe work began (2026-12-06). It is a historical baseline, not a description of the current M2 prototype. Approved decisions and subsequent design outcomes are recorded in the [M2 UX decision brief](m2-ux-decision-brief.md).

## How to read this document

Every statement is labelled:

| Label | Meaning |
|---|---|
| **Approved** | Already decided in the [PRD](../product/product-requirements.md), the [user flows](user-flows.md) or [technical decisions D1–D15](../architecture/technical-decisions.md). Quoted or linked, not changed. |
| **Finding** | What the Figma file contains, as observed in this audit. |
| **Recommendation** | A proposal for M2 work. It needs the product owner's agreement and is not a requirement. |
| **Open question** | Must be answered before or at the UX review gate. |

**Method:**
- The audit is read-only, using the Figma integration (file metadata and rendered screenshots). The Figma file was not modified.
- No design variables are defined in the inspected section, and the file has no comments.
- Typefaces and colour values are judged visually from screenshots. They were **not** read from Figma styles, and are marked "visual" where relevant.

---

## 1. Executive assessment

**Finding:**
- The file is an early **personal budgeting** concept, branded "Budget Coach" in places, with the tagline "Coach your way into the world of finances".
- It has four Android screens, one Web (desktop) screen, a moodboard, a product description and greyscale layout skeletons.
- It contains **no** spaces, family features, transaction entry, wallet management, invitations or interaction states.

**Assessment:**
- **Keep: the visual direction.** The moodboard palette matches the four brand colours recorded in the [design system direction](design-system.md#brand-colours) (Pebble Gold, Soft Blue, Blue, Charcoal; visual match). Several patterns are worth reusing: the balance card, the transaction row, the period selector and the empty state.
- **Not reusable: the information architecture and scope.** They predate Pebble's personal-and-family model. The Web screen's navigation includes features outside the approved scope (investments, a separate goal tracking section, reports), and the dashboard has no notion of an active space.
- **Missing: the core flows.** F2 (quick-add), F3 (personally paid expense), F4 (invitations) and F5 (family overview) have **no existing screens**. F1 has a partial personal dashboard but no space context or switcher.
- **The wireframes are skeletons.** The existing wireframes are unlabelled layout blocks with placeholder text. They don't specify fields, validation or states, so they cannot serve as M2 deliverables.

**Conclusion:** M2 must produce the F1–F5 low-fidelity wireframes almost from scratch. The existing work is most valuable in M3, as the source of the visual language and a few component patterns. It is not a basis for the M2 flows.

---

## 2. Existing screen inventory

The Figma file has one page, **Page 1** (`0:1`), with three top-level frames.

### Screens section (`37:240`)

| Node ID | Figma frame name | Platform | What it shows (Finding) |
|---|---|---|---|
| `49:315` | Moodboard | — | Brand card ("Pebble", coins icon, tagline), two photos, four colour swatches (gold, soft blue, blue, charcoal) and a vertical icon bar (home, add, settings, notifications). |
| `194:3` | Android Compact - 4 | Android | Sign-in: wordmark, "Welcome To Pebble", email and password fields, "Forgot password", a primary button labelled "Create An Account", and "Don't have an account? Login now". |
| `27:2` | Android Compact - 2 | Android | Home dashboard: greeting with name and photo; menu, notification and settings icons; "Total Expenditure" in rupees with a "Monthly" selector; a "17%" ring labelled "Savings"; three recent transactions; a four-item bottom bar (home, add, charts, settings). |
| `195:246` | Android Compact - 5 | Android | Analysis: month stepper ("Dec 2024"), "Monthly" dropdown, Income and Expenses tabs, and two "No data available" areas; bottom bar in a different style. |
| `35:41` | Android Compact - 3 | Android | "My Wallet": total balance card (rupees, "↑20%"), "All Accounts" dropdown listing a Visa debit card and a RuPay credit card, an add button, a "Goal" progress bar ("60% possible to buy within the next month"), one "Recent Activity" row, and a three-item bottom bar in a third style. |
| `36:134` | Desktop View | Web | "Pebble - Webapp" heading and "Budget Coach" sidebar: Overview, Monthly Budget, Expenses Category, Savings Goal, Analysis, Investment, Goal Tracking, Report, General, Settings, Log out, Dark theme. Main area: welcome header with notification, download and avatar; search; four tiles (This Month Expenses, Budget, Transaction history, Investments); tagline. |
| `33:10` | ep:home-filled | — | A stray home icon outside any screen frame. |

### Wireframes section (`194:216`)

| Node ID | Figma frame name | Platform | What it shows (Finding) |
|---|---|---|---|
| `194:188` | Moodboard | — | Greyscale copy of the moodboard layout. |
| `194:70` | Android Compact - 5 | Android | Skeleton with one central card; it appears to correspond to sign-in. |
| `194:74` | Android Compact - 5 | Android | Skeleton with a bottom bar only. |
| `195:350` | Android Compact - 6 | Android | Skeleton with a horizontal band and a bottom bar. |
| `194:78` | Android Compact - 5 | Android | Skeleton with a divider line and a bottom bar. |
| `194:82` | Desktop view | Web | Greyscale desktop dashboard: "Budget Coach", "Budget Tracking Webapp", lorem ipsum. |

These wireframes are laid out in the same order as the four Android screens (sign-in, dashboard, analysis, wallet). Except for `194:70`, which frame matches which screen is inferred from position and is **not labelled** in the file. Three frames share the name "Android Compact - 5".

### Other

| Node ID | Figma frame name | What it shows (Finding) |
|---|---|---|
| `195:219` | App Description | "Pebble" wordmark, "P" logo mark, the tagline, and a description of "a smart, user-friendly budget tracking app designed to simplify personal finance … with … a coach-like experience". |

**Finding (moodboard location):** the moodboard is a frame inside this Figma file (`49:315`). This resolves the "to confirm" item in [design resources](design-resources.md#moodboard). Updating that document is left as a follow-up.

---

## 3. Mapping to the approved flows F1–F5

| Flow (Approved) | Existing screens | Coverage (Finding) |
|---|---|---|
| **F1** Dashboard and space switching | `27:2` (Android home); `36:134` and `194:82` (Web dashboard); `35:41` (shows a total balance) | **Partial, personal only.** It has a total, recent transactions and a period selector. It has no active-space header, space switcher, family entry, wallet list, monthly budget status, or "create family space" entry. The "17% Savings" ring has no defined meaning in the approved model. |
| **F2** Quick-add transaction | None. Only add icons exist (`27:2` bottom bar, `35:41` add button, moodboard icon bar) | **Missing.** There is no entry form, no type choice (income, expense, transfer, contribution), and no wallet or category picker. |
| **F3** Personally paid family expense | None | **Missing.** |
| **F4** Family invitations | `194:3` (sign-in) covers only the sign-in step | **Missing.** There are no screens to create a family space, invite, share, list pending invitations, revoke, or accept or decline. The sign-in screen has no verified-email messaging. |
| **F5** Family overview | None | **Missing** on both Android and Web. |
| Outside F1–F5 | `195:246` (Insights, P16, M9); `35:41` (Wallets, P09/P10, M5); `194:3` (P02/P03) | Useful later. They are not M2 core-flow deliverables. |

---

## 4. Requirements coverage and missing functionality

Requirements are **Approved** (linked); coverage is a **Finding**.

| Approved requirement | Source | Figma coverage |
|---|---|---|
| Active space name, type and currency always visible | [F1](user-flows.md#f1-dashboard-and-space-switching), [PRD quick entry](../product/product-requirements.md#5-functional-requirements) | None |
| Space switcher (personal space, family spaces, role, archived flag) | F1, [IA](information-architecture.md#shared-global-elements) | None |
| Personal dashboard: wallet balances and total, month income and spending, monthly budget status, goal progress, recent transactions, quick-add | F1 | Partial (total spending, recent transactions; nothing else is clearly defined) |
| One-tap quick-add from the main screens | [PRD quick entry](../product/product-requirements.md#5-functional-requirements), F2 | An add icon only |
| Four record types with type-specific forms; no category for transfers or contributions | F2, [flow design requirements](user-flows.md#flow-design-requirements) | None |
| Default-wallet rule (last used per space and device; auto-select the only active wallet; otherwise the user chooses) | [PRD](../product/product-requirements.md#5-functional-requirements), D13 | None |
| Save confirmation; non-blocking negative-balance warning; no lost entries | F2, [PRD section 8](../product/product-requirements.md#8-quality-requirements) | None |
| "Paid from" choice and payer selection; no wallet when paid personally | F3, D4 | None |
| Create family space (name, currency); invite by email; share link; pending invitations; revoke | F4, D12 | None |
| Accept or decline after sign-in with a verified, matching email; nothing revealed on mismatch | F4, [security model](../architecture/system-architecture.md#security-model) | None |
| Family overview: shared balances, this month (total, paid from shared wallets, paid personally), recent activity with who recorded it, members, quick-add | F5, D3 | None |
| Web companion scope: personal dashboard, personal income and expense, spending summaries, read-only family overview, invitation page, minimal account page | [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp), D11 | **Conflicts.** `36:134` exposes budget, goal, category and investment management on Web. |
| Owner and Member roles; "Owner" label | [PRD roles](../product/product-requirements.md#roles), D2 | None |
| Currency per space (ISO 4217), not fixed | [PRD section 7](../product/product-requirements.md#7-currency-approach) | **Conflicts.** The rupee symbol is a fixed icon on every amount. |
| Manually managed wallets; no bank connections | [PRD non-goals](../product/product-requirements.md#3-non-goals-for-the-initial-release) | **Conflicts.** `35:41` presents wallets as Visa and RuPay cards, with a refresh/sync icon. |

### Conflicts with the older BudgetCoach concept (Finding)

| Element | Node | Conflict with approved Pebble scope |
|---|---|---|
| "Budget Coach" title; "Budget Tracking Webapp" | `36:134`, `194:82` | Pebble is a personal and **family** finance product, not a budgeting coach. |
| Tagline "Coach your way into the world of finances"; coach-like product description | `49:315`, `36:134`, `195:219` | Implies coaching or advice, which is not an MVP feature. Whether the tagline stays is a brand question (see section 9). |
| "Investment" navigation and "Investments" tile | `36:134` | Investments are not in the PRD. |
| Separate "Goal Tracking", "Report" and "Expenses Category" sections on Web | `36:134` | Goals and category management are Android-only. Exportable reports are Should-have. |
| "Monthly Budget" with sub-items | `36:134` | Approved: **one overall monthly budget** per personal space (D15), managed on Android only. |
| Card brands (Visa, RuPay), refresh/sync icon | `35:41` | Suggests bank or card integration. MVP wallets are manual. |
| "60% possible to buy within the next month" | `35:41` | Implies forecasting (Could-have, later). Goals show progress only. |
| "Total Expenditure" as the headline; "17% Savings" ring | `27:2` | The approved dashboard leads with wallet balances, the month summary and budget status. "Savings %" is undefined, and goal contributions move no money. |
| Download icon in the Web header | `36:134` | Data export belongs on the minimal account page. |
| No space or family concept anywhere | all | Pebble's core model is spaces. |

---

## 5. Retain, revise, replace or create

These are **Recommendations**. Nothing in the Figma file is deleted or overwritten. Existing frames stay as the historical source, and M2 work goes in new frames (see section 8).

| Node | Frame | Recommendation | Reason |
|---|---|---|---|
| `49:315` | Moodboard | **Retain** as the M3 visual source | It matches the recorded brand colours. |
| `194:188` | Moodboard (greyscale) | **Retain** as is | Not needed for M2. |
| `195:219` | App Description | **Revise in M3/M11** | The description is of the older personal budgeting app. |
| `194:3` | Sign-in (Android) | **Revise** (low priority for M2; needed for the F4 sign-in step) | The primary button says "Create An Account" on a sign-in form, and the link "Login now" sits under "Don't have an account?". Sign-in and registration need separating (P02, P03), and the screen needs verified-email messaging. |
| `27:2` | Home (Android) | **Revise** into the F1 personal dashboard | It has a reusable greeting, period selector and recent-transactions list. It needs an active-space header and switcher and the approved dashboard content. |
| `35:41` | My Wallet (Android) | **Revise in M5/M3** as the wallet overview (P09) | The balance card is reusable. Card brands, sync, and the goal and activity mix need removing. Not an F1–F5 screen. |
| `195:246` | Analysis (Android) | **Retain** as an M9 reference | Out of M2 scope. Its empty state and month stepper are reusable patterns. |
| `36:134` | Desktop View (Web) | **Replace** the navigation and content for the Web companion; **reuse** the shell (sidebar, header, search) | Its navigation conflicts with Web scope (D11). |
| `194:70`, `194:74`, `195:350`, `194:78`, `194:82` | Wireframes | **Superseded** by new F1–F5 wireframes; keep them unchanged | They are unlabelled skeletons with no fields or states. |
| `33:10` | Stray icon | **Leave** | Housekeeping is out of scope for an audit. |
| — | — | **Create**: all F1–F5 screens listed in section 8 | No existing coverage. |

---

## 6. Missing states

**Approved:** every flow needs a start, a successful end state, and the empty, loading, error and permission-restricted states that apply ([gate criteria](user-flows.md#ux-review-gate)). The screen inventory also asks for success states ([state coverage](screen-inventory.md#interaction-and-state-coverage)).

**Finding:** the only state designed anywhere in the file is an empty state ("No data available" in `195:246`). There are no loading, validation, error, success, confirmation or permission-restricted states.

States each flow needs (from the approved flow specifications; ✅ = applies):

| State | F1 | F2 | F3 | F4 | F5 |
|---|:---:|:---:|:---:|:---:|:---:|
| **Empty** | ✅ Only a personal space; no wallets yet (Android: create wallet; Web: note that wallets are managed on Android) | ✅ No categories of the chosen kind; no wallets | ✅ Owner is the only member (payer defaults to me) | ✅ No pending invitations | ✅ New space with no wallets or records; Owner is the only member |
| **Loading** | ✅ Space list; dashboard | ✅ Saving | ✅ Saving; member list | ✅ Creating the link; loading the invitation | ✅ Overview |
| **Validation** | — | ✅ Amount missing, zero, negative or too many decimals; category missing, archived or wrong kind; same source and destination; contribution direction not chosen | ✅ Payer no longer an active member | ✅ Invalid email; Owner's own email; pending invitation already exists (show it) | — |
| **Success** | ✅ Space switched (header updates) | ✅ Saved confirmation; after a contribution, "recorded in this space only" | ✅ "Paid by A · Recorded by B" | ✅ Link shared; invitation accepted, lands in the family space; declined | — |
| **Warning (non-blocking)** | — | ✅ Negative balance after save | — | — | — |
| **Error** | ✅ Removed from a space while viewing (404: notice, return to personal space) | ✅ Network failure (keep the entry, retry with the same request ID); "already saved differently" (409); space 404 | ✅ Network failure; space 404 | ✅ Expired, revoked, declined or already accepted invitation; already a member; email mismatch or unverified email, revealing nothing | ✅ Removed while viewing (404) |
| **Confirmation** | — | ✅ Discard an unsent entry (Recommendation, derived from "never lose an entry silently") | — | ✅ Revoke an invitation | — |
| **Permission-restricted or read-only** | ✅ Archived space: read-only banner, entry actions hidden; Web shows only the read-only family overview | ✅ Archived wallet or space; transfers and contributions not offered on Web | ✅ Android only; not offered on Web | ✅ Members never see invite actions; Web is acceptance only | ✅ Archived banner; Owner-only fields hidden for Members; Web read-only with no record navigation |
| **Former member** | — | — | ✅ "Former member" as payer | — | ✅ Records by former members |

---

## 7. Shared components and design-system inconsistencies

### Reusable elements (Finding, reused as **Recommendation**)

| Element | Where | Reuse |
|---|---|---|
| Brand palette: gold, soft blue, blue, charcoal | `49:315` | M3 tokens. Already recorded in the [design system direction](design-system.md#brand-colours). |
| "Pebble" wordmark in gold; coins icon; "P" logo mark | `49:315`, `195:219` | M3 brand assets. |
| Total-balance card | `35:41` | Wallet total and family shared-balance total (F1, F5). |
| Transaction row (title, date and time, amount) | `27:2` | Recent transactions (F1) and recent shared activity (F5), with type and attribution added. |
| Period selector pill ("Monthly"); month stepper (‹ Dec 2024 ›) | `27:2`, `195:246` | Month summary (F1, F5). |
| Empty-state pattern ("No data available") | `195:246` | Basis for consistent empty states. Copy should explain the next action. |
| Goal progress bar | `35:41` | Goal progress on the personal dashboard (F1). |
| Icon bar (home, add, settings, notifications) | `49:315` | Starting point for Android navigation, to be reconciled with the [IA](information-architecture.md#android-navigation). |
| Web shell: sidebar, header, search | `36:134` | Web companion layout. |
| Form card with labelled fields | `194:3` | Authentication forms. |

### Inconsistencies (Finding)

| Issue | Evidence |
|---|---|
| **Three different bottom navigation bars** | `27:2`: white bar, four icons (home, add, charts, settings), highlighted tile. `195:246`: blue bar with a white active segment. `35:41`: dark grey bar, three icons (dashboard, add, wallet). None matches the [IA navigation](information-architecture.md#android-navigation) (Home, Activity, Wallets, Insights plus a prominent add action). |
| **Icons without text labels** | All bottom bars are icon-only. |
| **No variables, styles or shared components** | No design variables in the Screens section; icons are individual Iconify frames; two local icon symbols exist (`ph:currency-inr`, `proicons:graph`). |
| **Several typefaces (visual)** | Geometric sans on the screens; condensed capitals for the tagline (`36:134`, `195:219`); a different sans in the description. The design system direction proposes Inter as a candidate. |
| **Backgrounds vary** | Blue-to-lavender gradient (`27:2`), blue-to-white gradient (`194:3`), flat white (`35:41`, `195:246`), flat blue (`36:134`), pale teal and purple (moodboard). The purple card colour is not one of the four recorded brand colours (visual). |
| **Fixed currency** | Rupee icons sit beside amounts as separate layers. Pebble shows each space's own currency. |
| **Amount formatting** | Amounts are mixed ("9700.70", "50,500", "2350.00"), with "--" placeholders in transaction rows and no tabular alignment. The design system asks for tabular numerals. |
| **Only colour shows financial status** | The Income/Expenses tabs mark the active tab only with a red underline. Rows give no type signal for income vs expense. The [design principles](design-system.md#design-principles) require more than colour. |
| **Contrast to check** | Gold wordmark on blue; white text on the soft-blue balance card. |
| **Sample data** | A real person's name and photo, a personal travel item, and a date typo ("2924"). **Recommendation:** use neutral placeholder data in M2 wireframes. |
| **Naming and hygiene** | Frames are named by device preset ("Android Compact - n"), and three wireframes share one name. Some icon instances sit outside their frame bounds (`35:11`, `194:71`, `194:75`, `194:79`, `195:351`), and one oversized vector extends beyond the sign-in frame (`1:60`). |
| **Status bar drawn manually** | The time, signal and battery appear as separate layers on each screen. |

---

## 8. Recommended screen-by-screen structure for F1–F5

**Recommendation:**
- Create the M2 low-fidelity wireframes in a **new, separate area** of the Figma file (for example a new page "M2 — Low-fidelity flows"), leaving the existing Screens and Wireframes sections untouched.
- Follow the [wireframe rules](user-flows.md#low-fidelity-wireframe-rules): greyscale, system fonts, placeholder icons, Android first, Web only for companion screens.
- Name each frame by flow, screen and state, for example `F2 / Expense form / Validation – amount`.

Screen IDs (P04 and so on) refer to the [screen inventory](screen-inventory.md). Content and behaviour are **Approved** from the flow specifications; the screen breakdown is a **Recommendation**.

### F1 — Dashboard and space switching (P04, P05)

| # | Screen | Platform | Key content (Approved) | States |
|---|---|---|---|---|
| F1-1 | App header (shared element) | Android, Web | Active space name, type and currency; switcher trigger | Archived badge |
| F1-2 | Space switcher (sheet or menu) | Android, Web | Personal space and family spaces with type, currency, the user's role and archived flag; "Create family space" (Android) | Only a personal space; loading; error |
| F1-3 | Personal dashboard | Android, Web | Wallet balances and total, this month's income and spending, budget status, goal progress, recent transactions, quick-add | No wallets (Android: create wallet; Web: note to use Android); loading; archived banner |
| F1-4 | Removed-from-space notice | Android, Web | Notice, then return to the personal space | — |

A family space opens F5, not F1-3.

### F2 — Quick-add transaction (P07)

| # | Screen | Platform | Key content (Approved) | States |
|---|---|---|---|---|
| F2-1 | Type choice and amount (keypad first) | Android (all four types); Web (income and expense, personal space only) | Expense by default; active space visible | Validation: amount |
| F2-2 | Income or expense form | Android, Web | Category (recent first), wallet (default-wallet rule), date (today), optional note | Missing, archived or wrong-kind category; no categories; wallet must be chosen |
| F2-3 | Transfer form | Android | Source and destination wallets in the space, date, note; no category | Same source and destination |
| F2-4 | Contribution form | Android | Direction (in or out, required, no default), amount, wallet, date, note; no category | Direction not chosen |
| F2-5 | Save result | Android, Web | Confirmation; non-blocking negative-balance warning; after a contribution, "recorded in this space only" | Network failure kept for retry; "already saved differently" (409); archived wallet or space; removed from space (404) |

### F3 — Personally paid family expense (part of P07)

| # | Screen | Platform | Key content (Approved) | States |
|---|---|---|---|---|
| F3-1 | "Paid from" choice in the family expense form | Android | Shared wallet or paid personally; shown only in family spaces | — |
| F3-2 | Paid-personally fields | Android | Payer (active members, default me), category, amount, date, note; **no wallet field**; copy that Pebble does not track repayment | Payer no longer active (rejected) |
| F3-3 | Saved record view | Android | "Paid by A · Recorded by B"; counts in family spending; no wallet change | Former member as payer |

### F4 — Family invitations (P19, P21; family-space creation)

| # | Screen | Platform | Key content (Approved) | States |
|---|---|---|---|---|
| F4-1 | Create family space | Android | Name, primary currency | Validation; save error |
| F4-2 | Invite member | Android, Owner only | Invitee email | Own email; pending invitation exists (show it); invalid email |
| F4-3 | Share link | Android | Android share sheet; expiry shown | Creation error |
| F4-4 | Pending invitations (Owner) | Android | Email, created date, expiry, revoke | No pending invitations; revoke confirmation |
| F4-5 | Invitation landing, signed out | Android, Web | Sign in or sign up; **reveals nothing about the space** | No account yet: sign up, then return |
| F4-6 | Invitation details, verified match | Android, Web (minimal page) | Space name, inviter, accept or decline | Loading |
| F4-7 | Invitation unavailable | Android, Web | Mismatch or unverified email (nothing revealed); expired, revoked, declined or already accepted; already a member | — |
| F4-8 | Accepted or declined | Android, Web | Android opens the family space; Web directs to the Web companion or the Android app | — |

### F5 — Family overview (P17)

| # | Screen | Platform | Key content (Approved) | States |
|---|---|---|---|---|
| F5-1 | Family overview | Android (with quick-add); Web read-only | Shared wallet balances and total; this month: total, paid from shared wallets, paid personally; recent shared activity with who recorded it; members and roles; pending invitations (Owner, Android) | New space with nothing yet; Owner the only member; archived banner; former members' records; removed while viewing (404); Owner-only fields hidden for Members |
| F5-2 | Activity item → record | Android only | Opens the record (editing per role) | Web: items not linked |

---

## 9. Dependencies and UX questions

### Dependencies (Finding)

| Dependency | Affects | Status |
|---|---|---|
| Invitation expiry period | F4-3 and F4-4 (expiry shown), F4-7 copy | Open ([database open items](../architecture/database-design.md#open-items)) |
| "Reissue link" proposal | F4-4 (how the Owner recovers a lost link) | Proposed, awaiting confirmation |
| Hosted domain for Android App Links | F4-5 (how a link opens the app) | Open; depends on the deployment choice |
| Default category list | F2-2 (category picker content) | Proposed, pending approval |
| Wallet `opening_date` semantics | F1-3 empty state → wallet creation; F2 date field limits | Open; blocks historical balances (M5) |
| Ownership transfer or member removal in an archived space | F5 member actions on archived spaces | Open |
| Recent-categories read endpoint | F2-2 | Described in F2; to be confirmed at the gate |

### UX questions (Open question)

1. **Android navigation:** the IA lists Home, Activity, Wallets and Insights with a prominent add action. The existing bars use Home, Add, Charts and Settings. Which structure goes into the wireframes, and where does quick-add sit (centre button or floating action button)?
2. **Family spaces and personal-only features:** budgets and goals are personal-only in the MVP. What do the navigation and dashboard show for them when a family space is active? The IA leaves this to M2.
3. **Space switcher form:** header dropdown, bottom sheet or full screen? How do archived spaces appear in it?
4. **Record-type wording:** what are the user-facing labels for "contribution in" and "contribution out", and how is the "recorded in this space only" note worded?
5. **Default-wallet indicator:** how is a preselected wallet shown, so the user notices it before saving?
6. **Unsent entries:** where does a user see entries kept on the device after a network failure, and how are they retried or discarded?
7. **Repayment guidance (D4 known limitation):** what copy explains what to do if a shared wallet later repays a member?
8. **Web acceptance page:** what does it show after acceptance, and what is the hand-off to the Web companion or the Android app?
9. **Brand language:** is the tagline "Coach your way into the world of finances" kept, given that coaching is not an MVP feature? This is not an M2 blocker (wireframes carry no brand styling).
10. **Figma organisation:** may M2 add a new page to the existing file, or should the wireframes live in a separate file? This audit modifies nothing.

---

## 10. UX review gate checklist

The pass criteria are **Approved** ([UX review gate](user-flows.md#ux-review-gate)). The per-flow breakdown below applies them. Passing the gate unlocks the financial schema and endpoint design (M4 foundation).

### For every flow (F1–F5)
- [ ] The low-fidelity wireframes follow the [wireframe rules](user-flows.md#low-fidelity-wireframe-rules): greyscale, no brand styling, Android first, Web only where in scope.
- [ ] Each flow shows a start and a successful end state.
- [ ] Each flow covers the empty, loading, error and permission-restricted states that apply (section 6).
- [ ] Fields, validation and edge cases from the flow specification each appear on a screen.
- [ ] Platform behaviour matches [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp).
- [ ] The flow's data and API implications are confirmed, or recorded as a change to the database design or system architecture.

### Flow-specific checks
- [ ] **F1:** the active space name, type and currency are visible on every main screen; switching replaces all space data; the archived and removed-from-space behaviours are shown; a family space opens F5.
- [ ] **F2:** four type-specific forms; no category for transfers or contributions; contribution direction is required, with no default; the default-wallet rule is shown, including when the user must choose; save confirmation; the negative-balance warning does not block; retry without duplication, and the 409 "already saved differently" case; Web limited to personal-space income and expense.
- [ ] **F3:** "Paid from" appears only in family spaces; the payer is chosen from active members; no wallet field; attribution "Paid by · Recorded by"; no repayment tracking implied.
- [ ] **F4:** Owner-only invite actions; link shared through the share sheet; pending invitations and revoke; nothing about the space revealed before a verified, matching sign-in; every invalid-invitation state; the minimal Web acceptance page.
- [ ] **F5:** the approved overview content only (no per-member comparison, debt settlement, shared budgets or shared goals); Owner-only fields hidden for Members; Web read-only with no navigation to records.

### Decisions to record at the gate
- [ ] The answers to the UX questions in section 9 that affect the flows (at least questions 1–6).
- [ ] The dependencies in section 9 that change screen content, or how they will be shown while open: invitation expiry, "reissue link", default categories.
- [ ] Gate outcome and reviewers recorded in the [changelog](../planning/changelog.md).

---

## Not in scope of this audit

- No changes to the Figma file, approved decisions D1–D15, the database schema, migrations or endpoints.
- No high-fidelity design (M3).
- No changes to the live GitHub Project board.

# Pebble: designing and engineering a finance product people can trust

**Case study draft, 2026-12-30.** Pebble is a personal and family finance product: Android-led, with a focused Web companion.

**My role:** research, product definition, UX, visual direction and backend engineering.

## Summary

Most people who try to track their money stop. In a small questionnaire, the two reasons given most often were that recording takes too long and that people forget. Nobody said tracking tools were too complicated.

That finding set the direction for everything else. Pebble is designed around one action, recording an income or expense, and around the trust that action depends on: the number on screen has to be right every time.

This case study follows that thread through four stages:

1. **Research** that named the problem and was honest about what it could not prove.
2. **UX** that started with an audit showing the most important flow did not exist, then designed it state by state.
3. **Visual design** that replaced an early exploration with a tokenised system and two approved pilots.
4. **Engineering** that enforces the money rules in the database, so the interface never has to apologise for a wrong balance.

**Where the project stands**

| Stage | Status |
|---|---|
| Research | One questionnaire round, 10 responses. No interviews yet. |
| Low-fidelity UX | Five flows approved. Not built. |
| Visual design | Direction, tokens, components and two pilots approved. Production screens not started. |
| Backend | Accounts, spaces, membership and invitations merged. Wallets and the currency lock pass CI and are in review. |
| Clients | No connected Android or Web client. A separate Web prototype runs on invented data. |
| Outcomes | None measured. Nobody has used Pebble yet. |

**How to read the labels.** Every claim below carries one of four labels:

| Label | Meaning |
|---|---|
| **Researched** | Supported by the one research round that was run |
| **Designed** | Exists in the Figma file or the design documents; not built |
| **Implemented** | Backend code with automated tests that pass in CI |
| **Planned** | Decided or proposed; neither designed in detail nor built |

---

## 1. Product overview and problem

**Pebble helps people see where their money goes, and lets a household share selected finances without giving up personal privacy.**

A user has a private personal space and may create or join family spaces. Each space has its own wallets, records and one primary currency. Nothing moves between spaces on its own.

The problem has two halves:

- **Tracking does not last.** People stop recording because it takes too long or they forget.
- **Shared money is awkward.** Existing tools tend to be either private trackers or fully shared ledgers. Pebble's bet is a middle path: private by default, shared deliberately.

The first half is supported by research. The second is a hypothesis I have not yet validated (section 3).

Six product principles guide every decision (source: `docs/product/product-vision.md`): private by default; clear context; user-controlled accounts; understandable insights; reliable money handling; mobile first, accessible on the Web.

---

## 2. Research methodology and findings

**Status: Researched, exploratory.** Source: `docs/research/findings-round-1.md`.

### What I planned and what I ran

I planned 8 to 12 short interviews across four segments: students, working professionals, couples and families, and people coordinating shared finances.

I ran a **self-completed online questionnaire** instead, with 14 questions. It received **10 responses** on 2026-11-30. No interviews took place, so there is no observed behaviour and no follow-up probing.

### Who answered

| Characteristic | Count (of 10) |
|---|---:|
| Students | 8 |
| Working full-time | 1 |
| Had never used a budgeting or expense-tracking app | 8 |
| Shared expenses with other people in the past 30 days | 7 |
| Couples or households | 0 confirmed |

The sample is mostly students. Evidence about households is effectively absent.

### What they said

**Barriers to keeping up a tracking habit** (multi-select):

| Barrier | Count |
|---|---:|
| Recording transactions takes too much time | 5 |
| I forget to enter transactions | 5 |
| The app or method feels complicated | 0 |
| It does not support the features I need | 0 |

![Bar chart of barriers to continuing with a tracking method, of 10 respondents](assets/research-barriers.svg)

*Figure R1. Barriers to keeping up tracking, all ten options shown. Researched: 10 respondents, multi-select. The four options nobody chose matter as much as the two that five people chose.*

**How they track today:** from memory (5), banking apps or statements (4), payment-app history (4), spreadsheets (3), notes (3), a tracking app (2).

![Bar chart of tracking methods used in the past 30 days, of 10 respondents](assets/research-tracking-methods.svg)

*Figure R2. How respondents tracked money in the past 30 days. Researched: 10 respondents, multi-select.*

**Shared expenses (7 respondents):** 5 shared with friends, 1 with a partner, 1 with family. Six settled up without keeping any record. None chose "keeping shared bills separate from my personal budget" as a frustration.

![Bar chart of how shared expenses were tracked or settled, of 7 respondents](assets/research-shared-settling.svg)

*Figure R3. How shared expenses were settled. Researched: the 7 respondents who shared expenses, multi-select. This is friend cost-splitting, not household finance.*

**Reaction to the personal-plus-shared concept:** fits very well (3), useful in some situations (3), privacy concern (2), unsure (1), prefers one combined space (1).

![Bar chart of reactions to the separate shared-space concept, of 10 respondents](assets/research-concept-fit.svg)

*Figure R4. Reaction to the personal-plus-shared concept. Researched: 10 respondents, single choice, none of them a couple or household. Read as mixed, not as demand.*

The charts plot the published counts exactly. I made no chart for the free-text answers: only five or six people answered them, and themes drawn from so few answers should stay as text.

### Findings I rely on

1. **Entry effort and forgetting are the main barriers.** Medium confidence.
2. **Tracking is informal and passive.** Eight of ten had never used a tracking app. One respondent said they would skip entry if it took too long because they already keep track mentally. The real competitor is doing nothing.
3. **Complexity was not reported as a problem**, though most respondents had no app to judge.
4. **Sharing is mostly informal cost-splitting with friends**, which is a different problem from household finance.

### Limits

Ten responses, mostly students, recruitment method not recorded, self-reported answers with some internal inconsistencies (kept as submitted). These findings are directional. They do not establish demand, prevalence or statistical significance. The exact concept wording shown to respondents was not archived with the export.

---

## 3. User needs and product hypotheses

### Needs derived from Round 1

1. Record a transaction in a few seconds.
2. Get help remembering to record (the right form of help is untested).
3. See quickly where money went.
4. Get budget and category feedback.
5. Be assured about what other people can see.

A sixth need, recording who paid and who owes among friends, appeared in the data. I deliberately did not act on it: it is outside Pebble's household model, and ten responses are not enough to change direction.

### Hypotheses

| Hypothesis | Conclusion after Round 1 |
|---|---|
| H1. People want a clearer view of everyday finances | Partially supported |
| H2. Manual tracking is abandoned unless entry is quick | Supported (exploratory) |
| H3. People benefit from separate personal and shared spaces | **Inconclusive** |
| H4. People want control over what they share | Partially supported; the mechanism is untested |
| H5. Simple insights beat complicated reports | Inconclusive; not directly tested |

### Personas

Source: `docs/product/personas.md`. These are provisional archetypes. Names and ages in that document are illustrative, not research data.

| Persona | Evidence status |
|---|---|
| Student managing a limited income | Preliminary research support (8 of 10 respondents) |
| Working professional | Insufficient evidence (1 respondent) |
| Household managing shared costs | **Unvalidated** (no households in the sample) |

### From finding to decision

Each design decision below traces to a finding. Where the evidence was thin, the decision was to stay small.

| Finding (Round 1) | Decision | Where it shows |
|---|---|---|
| Time and forgetting are the top barriers (5 of 10 each) | Quick entry is the organising requirement: amount, type and category only, with date and wallet prefilled | F2 quick-add; the under-30-second target |
| 8 of 10 had never used a tracking app; half track from memory | Keep setup light: no bank connection, no long onboarding | Manual wallets; a short first-run path (proposed, not yet designed) |
| Nobody reported complexity or missing features | Do not compete on features; protect the core action | A deliberately short MVP scope |
| Privacy concerns raised by 4 respondents in different ways | State who can see what, and keep the active space on every screen | Space chip; switcher with no amounts |
| Reaction to the shared-space concept was mixed, with no households in the sample | Keep the family space, but minimal and isolated, until household research is done | Family scope limits in section 4 |
| Friends split costs informally and settle without records | Do not add bill-splitting on this evidence | Recorded as an open research question |

H2 therefore became the product's central requirement: *record an income or expense in under 30 seconds*. That is a design target. It has not been measured, because the transaction flow is not built.

---

## 4. Personal and family finance strategy

**Status: Designed and partly Implemented.** Sources: PRD sections 5, 7, 12 and 14; technical decisions D1 to D15.

The research did not validate household demand. I kept the family space anyway, as the product's differentiating bet, and constrained it so that being wrong would be cheap:

- **Family scope is minimal.** Shared wallets, shared records with attribution, an overview, invitations and two roles (Owner, Member). No family budgets, goals, debt tracking or per-member comparisons.
- **Isolation is absolute.** A family screen never shows personal data. The space switcher shows names, types, currencies and roles, and no amounts.
- **Nothing crosses spaces automatically.** A contribution is recorded only in the active space. Pebble never creates a matching record elsewhere.

![Diagram of a person, their personal space and family spaces, and the boundary between them](assets/space-membership-model.svg)

*Figure T1. The space and membership model. Spaces, membership and invitations are implemented and merged; wallets are implemented on the feature branch; categories and transactions are planned.*

Four financial rules follow from "reliable money handling":

- A transfer is not income or an expense.
- A contribution is not income.
- Balances are derived from records and never stored.
- A family expense someone paid personally counts towards family spending without changing any shared wallet.

**Platform strategy:** Android is the full client. Web is a companion for review, personal income and expense entry, and spending summaries. Feature parity is explicitly not a goal.

**Currency:** each space has one primary currency, fixed permanently by its first financial record (section 9). When an Owner creates a family space they must choose the currency explicitly; nothing is inferred from locale (decision UX-10).

---

## 5. Information architecture and user journeys

**Status: Designed.** Sources: `docs/design/information-architecture.md`, `docs/product/user-journeys.md`, `docs/design/screen-inventory.md`.

**Android navigation:** Home · Activity · Wallets · Insights, with a floating Add button. A space chip in the top bar opens a bottom sheet to switch space.

**Web navigation:** Dashboard, Transactions, Spending summaries, Account.

**Screen inventory:** 22 planned screens (P01 to P22), each marked for Android, Web or both.

**Five documented journeys:** record a transaction; switch between personal and family spaces; create a family space and invite a member; create a savings goal; review monthly finances.

One rule shaped the architecture more than any other: **the active space is visible on every screen that creates or shows a record**, and quick-add has a fixed, read-only space context. A user must close quick-add to change space. This trades one extra step in a rare case for never recording family money in a personal space by accident.

---

## 6. Initial UX audit and low-fidelity flows

### The audit

**Status: Designed (historical).** Source: `docs/design/m2-ux-audit.md`, a read-only audit of the original Figma page dated 2026-12-06.

Pebble began as an earlier exploration called "Budget Tracking App". Before designing anything new I audited those screens against the approved requirements.

| Flow | Coverage in the original screens |
|---|---|
| F1 Dashboard and space switching | Partial, personal only |
| F2 Quick-add transaction | Missing: only an add icon existed |
| F3 Personally paid family expense | Missing |
| F4 Family invitations | Missing |
| F5 Family overview | Missing |

The audit also found conflicts with the approved scope:

- A fixed rupee symbol on every amount, where the product needs a currency per space.
- Card brands (Visa, RuPay) and a sync icon, implying bank connections the product does not have.
- "Budget Coach" branding and an Investments section, neither of which is in scope.
- "Total Expenditure" as the headline figure, where the approved dashboard leads with balances.
- No concept of spaces anywhere.

The most important finding was the simplest: **the flow the research cared about most, recording a transaction, did not exist.**

### The five flows

**Status: Designed, approved 2026-12-07. Not implemented.** Sources: `docs/design/user-flows.md`, `docs/design/m2-ux-decision-brief.md`.

I drew five low-fidelity flows on a new Figma page, leaving the original page untouched:

| Flow | What it covers | Figma section |
|---|---|---|
| F1 | Dashboard and space switching | `2031:15` |
| F2 | Quick-add transaction (89 frames) | `2041:876` |
| F3 | Personally paid family expense (33 frames) | `2080:5823` |
| F4 | Family invitations (42 frames, including Web pages) | `2092:7752` |
| F5 | Family overview | `2099:8622` |
| — | Integration and Member variants | `2114:10516` |

Most of F2's 89 frames are states, not screens: validation, submission failure, a restored draft, an archived wallet, no categories. Finance apps fail users in these moments, so I drew them before any visual design.

Decisions from the wireframe reviews that I would defend in an interview:

- **UX-3:** Save stays disabled until every required field is valid, with the reason shown at the field.
- **UX-2 and UX-7:** an unsent entry survives an app restart and is replayed exactly, with the same request ID, so a retry can never create a duplicate.
- **Decision 3:** no hidden offline queue. A failed save shows Retry and keeps the form. A user always knows whether their money was recorded.
- **Decision 5:** the personally-paid flow states plainly that Pebble does not track repayments.

### Design evolution: before and after

The project has three design generations in one Figma file. Showing all three is the point: the work is the reasoning between them.

| | Original exploration | M2 low-fidelity flows | Visual Direction v2 pilots |
|---|---|---|---|
| Framing | A "Budget Coach" for one person | Personal and family spaces | Same, with the brand applied |
| Headline figure | Total expenditure | Wallet balances | Total balance on a light card |
| Recording a transaction | An add icon, no flow | 89 frames including failure and recovery | Not yet drawn in high fidelity |
| Currency | Fixed rupee symbol | One currency per space | Illustrative euro data |
| Accounts | Card brands and a sync icon | Manual wallets | Manual wallets |
| Active space | Absent | On every screen | Space chip component |
| States | Default only | Empty, loading, error, restricted | Fit checks at three widths |
| Example frames | `27:2`, `35:41`, `36:134` | `2031:18`, `2041:876` | `2152:354`, `2160:1190` |

What is still missing from the "after" column is the reason this case study is a draft: the quick-add flow has not been drawn in high fidelity, and no screen yet shows the Kuwait presentation described in section 7.

---

## 7. Visual Direction v2, branding and design system

**Status: Designed (foundation and pilots only). High-fidelity production screens have not started.** Sources: `docs/design/visual-direction-v2-rollout-plan.md`, `docs/design/design-system.md`, `docs/design/design-resources.md`.

### Where it started

The original moodboard (`49:315`) set four brand colours: Pebble Gold `#FFB743`, Soft Blue `#8FABFF`, Blue `#2F88FF` and Charcoal `#1E1E1E`.

### Visual Direction v2

Approved 2026-12-07, on its own Figma page. The foundation recorded in the repository:

- **Tokens:** 19 primitive, 30 semantic, 15 dimension.
- **Type:** 13 text styles. Poppins for headings and numbers, Manrope for body and labels.
- **Components:** Button (three kinds, with hover, focused, pressed, disabled and loading states), Status badge, Space chip, navigation items for Android and Web, Input field (5 states), Transaction row, Summary card, Bottom navigation and 22 icons.
- **Brand direction:** B2.1, with the approved brand assets at `2164:990`. Installing the logo in the application still needs separate approval.

The semantic palette moved the primary colour to a deep indigo (`#37347A`) and kept gold as the accent. These values are taken from the Web prototype's token file, which states that it mirrors the Figma variables; I have not re-read them from Figma for this draft.

Two accessibility decisions are recorded with their reasoning:

- Soft Blue is only 2.2:1 on white, so charts use a deeper step of it.
- Gold alone is 1.7:1 on white, so anything marked in gold also carries a warning outline. A negative balance uses a warning treatment and a label, never red alone.

### Pilots

| Pilot | Node | Status |
|---|---|---|
| Android, indigo balance card | `2131:142` | Earlier pilot, kept as a historical comparison |
| Android, light balance card | `2152:354` | **Approved Android pilot** (fit checks `2152:400`, `2152:540`, `2152:680`) |
| Web, indigo balance card | `2153:759` | Earlier pilot, kept as a historical comparison |
| Web, light balance card | `2160:1190` | **Light Web pilot**, approved in principle after its scope was corrected (annotation `2167:959`) |

The move from the indigo card to the light card is itself a design decision worth showing: the two Android pilots, `2131:142` and `2152:354`, belong side by side.

### What is not final

The pilots use illustrative euro sample data, and the original screens use rupees. **Neither is the intended Kuwait-first presentation.** Future screens will demonstrate Pebble with KWD and the `Asia/Kuwait` time zone: three decimal places, for example `KD 1,250.500`. The interface always shows each space's own currency; KWD is the demonstration default, not a product assumption.

High-fidelity design follows a seven-phase plan, Android first, one complete flow at a time. Phase 1 has not started. It is deliberately scheduled after the core finance backend, so screens are drawn against real response shapes.

---

## 8. Technical architecture and financial correctness

**Status: Implemented (foundation).** Sources: `docs/architecture/system-architecture.md`, `docs/architecture/database-design.md`, `docs/architecture/technical-decisions.md`, `backend/openapi.json`.

**Stack:** FastAPI, PostgreSQL 17, SQLAlchemy, Alembic and PgBouncer. Clients will be generated from the OpenAPI document.

I treated correctness as a design problem. A finance product earns trust by never being wrong about money, so each rule is enforced at the lowest layer that can enforce it. Interface copy cannot repair a wrong balance.

### Isolation: row-level security

Personal and family finances must never mix, and a former member must lose access immediately.

- **Every table has row-level security.** PostgreSQL itself decides which rows a request can see, based on the signed-in user's active memberships.
- **The backend connects as a restricted role.** It cannot bypass those policies, and it can update only the specific columns each table allows.
- **The same checks are repeated in application code.** A non-member receives "not found" and never learns that a space exists.

Two independent layers mean one mistake does not become a data leak. The test suite proves it from the outside: it signs in as an outsider and as a former member and asserts they see nothing.

### Balances: derived, never stored

A stored balance is a second copy of the truth, and copies drift.

- **No column stores a balance.** One database function computes every balance from the wallet's opening balance and its records.
- **Every screen and endpoint reads from that one function**, so two places can never disagree.
- **Correcting history corrects the balance** with no reconciliation step.

In the current slice a balance equals the opening balance, because transactions are not built. The function is where income and expenses will be added.

![Diagram of wallets flowing through one balance function into the API response](assets/derived-balance-flow.svg)

*Figure T2. How a balance reaches the screen. Implemented on the feature branch (PR #13, not merged). The dashed box is planned.*

### Exact money

- **No floating point anywhere.** Amounts are fixed-precision decimals in the database and decimal strings in the API.
- **Nothing is rounded for the user.** An amount with more decimal places than its currency allows is refused with a clear error.

### Safe retries

Mobile networks drop. A user who taps Save twice, or whose request times out, must not record an expense twice.

- **Every creation carries a request ID generated when the form opens.**
- **Repeating the same request returns the original result.** Reusing the ID with different content is refused.

This is what makes the "Retry" state in the F2 wireframes safe to design.

### Change control

- **Migrations only move forward.** Each is tested from an empty database and again one revision at a time.
- **Changes are recorded.** Changes to spaces, membership, invitations and wallets are written to an audit log.

Implemented so far: first-party authentication, personal and family spaces, membership and roles, invitations and the audit log (all merged), plus the wallet foundation in the next section.

---

## 9. Wallet foundation and the currency lock

**Status: Implemented on the feature branch and passing CI. Open as draft pull request #13; not merged and not deployed.**

### The problem

A space's currency must be changeable while it is empty and permanent once money is recorded in it. The dangerous moment is a race: the Owner changes the currency to EUR while a Member, still seeing KWD, saves a wallet with a balance of 500. Without care, that 500 silently becomes euros.

### The solution

1. **The client states what it saw.** Every request that creates money carries `expected_primary_currency`.
2. **One gate in the database.** It locks the space row, compares currencies, and marks the space as locked, all inside the same transaction as the write.
3. **A mismatch creates nothing.** The API answers `409 currency-changed` with the current currency, so the client can show it and ask again.
4. **The first financial record locks the currency for good.** A later change is refused with `409 currency-locked`. Renaming the space still works.
5. **A database trigger backstops it.** No wallet can exist in a space whose currency is not locked, whichever role writes it.

![Sequence diagram of an Owner changing currency while a Member creates the first wallet](assets/currency-lock-sequence.svg)

*Figure T3. The race and its refusal, step by step. Implemented on the feature branch (PR #13, not merged) and exercised by concurrent database tests. KWD and EUR are example currencies.*

### What the design needs from this

- The wallet list reports `currency_locked`, so the first-wallet screen can say, once and in plain words, that the currency becomes permanent. Later wallets do not repeat the warning.
- Each wallet reports its balance and a `negative_balance` warning. A negative balance is allowed; the interface shows it and never blocks.
- **Currency precision is exact.** All 155 supported currencies have an explicit number of decimal places: none for JPY, two for EUR and USD, three for KWD. An amount with too many places is refused, never rounded. I checked the table against ISO 4217 List One as published by SIX on 2026-09-17; every supported code matched.

### Permissions

Any member can create a wallet and rename one they created. Only the Owner can correct an opening balance or edit another member's wallet.

---

## 10. Testing, outcomes and limitations

### Testing

**Status: Implemented.** Evidence: GitHub Actions run `52814346549` on pull request #13.

| Check | Result |
|---|---|
| Database and integration tests, after migrating from empty | 598 passed |
| The same tests, after migrating one revision at a time | 598 passed |
| Unit tests | 830 passed, 2 skipped |
| Formatting, lint and strict type checks | Passed |

The database tests run against real PostgreSQL through PgBouncer, as the restricted runtime role. They include concurrent races on the currency lock and checks that a non-member cannot see another space's data.

The whole pipeline runs at zero cost on standard hosted runners for a public repository. A test now fails the build if the workflow ever adopts a paid runner, a cache, a registry or a deployment step.

### Outcomes so far

I can honestly claim these:

- A research round that changed the product's priority, and a record of what it did not prove.
- Five approved low-fidelity flows covering the states where finance apps usually fail.
- An approved visual direction with tokens, components and two pilots.
- A tested backend foundation in which the hardest wallet rule, the currency lock, is enforced under concurrency.

I cannot claim these:

- Any usage, retention or task-time result. Nobody has used Pebble.
- That entry takes under 30 seconds. The transaction flow is not built.
- That households want this. That hypothesis is still open.

### Limitations

- **Research:** one questionnaire, ten responses, mostly students, no interviews.
- **Design:** no usability testing; high-fidelity work has not started; existing screens show rupee and euro sample data.
- **Engineering:** wallets are in review, not merged. Transactions, categories, transfers, contributions, budgets, goals and insights are not built. There is no Android app and no deployment.
- **Web prototype:** a separate interactive demo exists on its own branch. It covers the personal space on invented data, has no sign-in, loses changes on reload and is not connected to the backend. It stores money as integer cents, which cannot represent KWD's three decimals, so it is a visual study only.

---

## 11. Future direction

**Next, in order (Planned):**

1. **Transactions.** Seeded categories (12 expense, 4 income), income and expense records, recent activity. This is the first point where the 30-second target can be built and measured.
2. **Transfers, contributions and personally paid family expenses**, completing the core money model.
3. **High-fidelity design**, Android first, drawn against real API responses and Kuwait demonstration data.
4. **Budgets and savings goals**, in personal spaces.
5. **The Android app and the Web companion.**
6. **Household research.** Interviews with couples and families, to settle H3 before the family features grow.

The decision I am most deliberate about is the last one. The family space is the product's most distinctive idea and its least validated. It stays small until research says otherwise.

---

## Appendix A. Figures

Figma file: "Pebble – your complete finance ecosystem", key `FQiqgxgS54b5FWyqdNRYPU`. Pages: Page 1 (original explorations), M2 — Low-fidelity flows, Pebble — Visual Direction v2.

**Verification.** The product owner confirmed `2131:142`, `2152:354`, `2153:759`, `2160:1190` and `2164:990` directly in the file. The other node IDs are taken from the repository's design documents and should be confirmed at export. None of these frames has been exported yet.

| Fig. | Node | Section | Caption | Kind |
|---|---|---|---|---|
| 1 | `49:315` | 7 | Original moodboard: four brand colours and a first icon set. | Historical |
| 2 | `27:2` | 6 | Original Android dashboard. It led with total expenditure in rupees and had no concept of spaces. | Historical |
| 3 | `35:41` | 6 | Original wallet screen. Card brands and a sync icon implied bank connections the product does not have. | Historical |
| 4 | `36:134` | 6 | Original Web view, branded "Budget Coach", with sections outside the approved scope. | Historical |
| 5 | `2031:18` | 6 | F1, personal dashboard wireframe. Balances lead and the active space is always visible. | Low fidelity |
| 6 | `2032:385` | 5 | F1, space switcher. Names, roles and currencies, and deliberately no amounts. | Low fidelity |
| 7 | `2041:876` | 6 | F2, quick-add: 89 frames, most of them error and recovery states. | Low fidelity |
| 8 | `2080:5823` | 6 | F3, a family expense paid personally. It counts towards family spending without changing a shared wallet. | Low fidelity |
| 9 | `2092:7752` | 6 | F4, family invitations, including the Web acceptance pages. | Low fidelity |
| 10 | `2099:8626` | 6 | F5, the Owner's family overview: shared balances and labelled figures, with no per-member comparison. | Low fidelity |
| 11 | `2164:990` | 7 | B2.1, the approved brand assets. | Brand |
| 12 | `2131:142` | 7 | Earlier Android pilot with an indigo balance card. Kept as a historical comparison. | Historical pilot |
| 13 | `2152:354` | 7 | Approved Android pilot with a light balance card. Sample data is illustrative and in euros. | Approved pilot |
| 14 | `2153:759` | 7 | Earlier Web pilot with an indigo balance card. Kept as a historical comparison. | Historical pilot |
| 15 | `2160:1190` | 7 | Light Web pilot. The Web companion shows only what its scope allows. | Pilot |

### Suggested layouts

| Layout | Figures | Purpose |
|---|---|---|
| Three phones in a row | 2, 5, 13 | The dashboard across three generations: the main before-and-after |
| Two phones side by side | 12, 13 | Indigo card versus light card: one visual decision, explained |
| Full-width flow strip | 7 | The scale of the quick-add state work; zoom callouts on three failure states |
| Two-up, phone and browser | 13, 15 | One system on two platforms with different scope |
| Annotated single frame | 6 | Privacy by design: callouts on what the switcher leaves out |
| Brand board | 1, 11 | Moodboard to approved brand assets |
| Small multiples | 8, 9, 10 | The family flows, captioned as designed and unvalidated |

Caption every historical figure with the word "historical" or "earlier". Caption every pilot with "illustrative sample data".

## Appendix B. Visual asset checklist

**Export from Figma (exists today)**

- [ ] `49:315` moodboard
- [ ] `27:2`, `35:41`, `36:134` original screens
- [ ] `2031:18` dashboard wireframe and `2032:385` space switcher
- [ ] `2041:876` F2 section, plus three individual failure-state frames (IDs to pick in the file)
- [ ] `2080:5823` F3, `2092:7752` F4, `2099:8626` F5
- [ ] `2164:990` B2.1 brand assets
- [ ] `2131:142` and `2152:354` Android pilots
- [ ] `2153:759` and `2160:1190` Web pilots
- [ ] `2152:400`, `2152:540`, `2152:680` Android fit checks
- [ ] Token, type-style and component sheets from the Visual Direction v2 page (node IDs not recorded in the repository)

**Produced from repository evidence** (in `docs/portfolio/assets/`, rebuilt by `build_assets.py`)

- [x] `research-barriers.svg` (Figure R1)
- [x] `research-tracking-methods.svg` (Figure R2)
- [x] `research-shared-settling.svg` (Figure R3)
- [x] `research-concept-fit.svg` (Figure R4)
- [x] `space-membership-model.svg` (Figure T1)
- [x] `derived-balance-flow.svg` (Figure T2)
- [x] `currency-lock-sequence.svg` (Figure T3)

**Still to produce from repository evidence**

- [ ] Planned-versus-actual research sample (the table in section 2 may be enough)
- [ ] Android navigation map
- [ ] System architecture diagram
- [ ] One annotated wallet response (`backend/openapi.json`)
- [ ] CI result screenshot (run `52814346549`); a real screenshot, not a drawing
- [ ] Roadmap strip: done, in review, planned

**Deliberately not made**

- Charts of free-text themes or of persona attributes: the evidence is too thin.
- Any screenshot of a running product: no connected client exists.
- Any redrawn version of a Figma screen: only real exports belong here.

**Not designed yet**

- [ ] Kuwait-first high-fidelity screens: onboarding, first wallet, wallet list, quick-add, category picker, confirmation, activity. These need new frames on the Visual Direction v2 page, leaving the original work untouched.

## Appendix C. What exists, by kind

| Area | Researched | Designed | Implemented | Planned |
|---|---|---|---|---|
| Fast entry as the priority | Yes | F2 wireframes | — | Transactions |
| Personal space | Partly | F1, pilots | Accounts, spaces | Dashboard data |
| Family space | **No** | F3, F4, F5 | Spaces, roles, invitations | Shared records, overview |
| Wallets | — | Original screen only | **In review (PR #13)** | Archiving |
| Currency lock and precision | — | Copy proposed | **In review (PR #13)** | — |
| Transactions and categories | Partly | F2 | — | Next |
| Budgets, goals, insights | Partly | — | — | Later |
| Android app | — | Approved pilot `2152:354` | — | Later |
| Web companion | — | Light pilot `2160:1190` | None. A separate demo-data prototype exists, not connected to the backend | Later |

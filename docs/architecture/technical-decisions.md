# Technical decisions — domain rules, data model and API foundation

**Status:** D1–D15 approved by the product owner on 2026-12-06, together with the M4 repository choice (one monorepo, still current). The 2026-12-06 M4 **migration** choice (Supabase CLI SQL migrations) is **superseded** by Alembic (2026-12-08); current database, role and migration decisions are in the [architecture transition record](architecture-transition-2026-12-08.md#5-database-architecture). **Still proposed:** the [default category list](#proposed-default-category-list). **Deferred:** [refund handling](#p1-refund-handling-deferred).

**Stack (approved 2026-12-08):** Kotlin and Jetpack Compose (Android), Vite, React and TypeScript (Web), Python and FastAPI (backend), Neon PostgreSQL, SQLAlchemy 2.x, Alembic, first-party backend-managed authentication with server-side sessions, OpenAPI. Hosting: Vercel (Web), Render (backend, subject to review). See the [architecture transition record](architecture-transition-2026-12-08.md).

*Superseded stack (2026-12-06 to 2026-12-08):* Next.js and TypeScript (Web), Supabase Auth, Supabase PostgreSQL, Supabase CLI migrations, no ORM. **The pivot changed technology only; D1–D15 below are unchanged.**

## Where each decision lives

To keep one canonical version of each rule:

| Content | Canonical document |
|---|---|
| Product rules and requirements | [PRD](../product/product-requirements.md), especially sections 5, 6 and 13 |
| Schema, constraints, balance formula and lifecycle data effects | [Database design](database-design.md) |
| Security model, repository structure, migrations and API conventions | [System architecture](system-architecture.md) |
| Technology pivot of 2026-12-08: superseded decisions, roles, authentication design, open technical decisions, risks and transition phases | [Architecture transition record](architecture-transition-2026-12-08.md) |
| Schedule | [Roadmap](../planning/roadmap.md) and [milestones](../planning/milestones.md) |
| Decision rationale, the role matrix, provisional proposals and implementation sequence | This document |

## Terminology

| Term | Meaning |
|---|---|
| **Transfer** | Money moved between two wallets in the **same** space. One atomic record. |
| **Contribution** | Money moved into or out of a space from outside it, e.g. from a personal space into a family space. Each side is recorded separately in its own space, and the two entries are not linked. |
| **Personally paid expense** | A family-space expense paid with a member's own money, not from a shared wallet. |
| **Goal contribution** | Progress recorded toward a savings goal. It moves no money and is unrelated to the contribution entries above. |

---

## D1. Transfers and contributions between spaces (approved)

- **Rule:** transfers only between two different wallets in the same space. Money moving between spaces is recorded as two unlinked contribution entries, one per space. Contributions change wallet balances but are not income or expenses and have no category. Canonical: [PRD section 6](../product/product-requirements.md#6-financial-rules-and-definitions).
- **Why:** a cross-space transfer would belong to two spaces, and would expose a personal wallet to family members.
- **Privacy:** neither contribution entry references the other space. Family members see only that money came into a family wallet, plus who recorded it.
- **Enforcement:** composite same-space foreign keys make cross-space transfers impossible to store ([database design](database-design.md#transactions)).
- **Edge cases:**
  - The two sides of a contribution may differ in date or amount, because they are entered independently. Pebble cannot reconcile them, by design.
  - No currency conversion in the MVP.
  - If the contributor later leaves the family space, the family-side entry stays.

## D2. Family roles (approved)

**Exactly one Owner** per family space; every other participant is a Member. These are the only two roles; no further role levels are planned for the MVP. "Owner" is the internal role and the user-facing label (not "Admin"). A personal space has one membership (its owner) and accepts no invitations. This matrix is the canonical permission reference.

| Capability | Owner | Member |
|---|:---:|:---:|
| View space, members, roles, shared wallets, shared transactions and activity history | ✅ | ✅ |
| Rename space; change primary currency (only before the first financial record) | ✅ | ❌ |
| Create, share, view and revoke invitations (invitee emails visible to the Owner only) | ✅ | ❌ |
| Accept or decline an invitation | Invitee only | Invitee only |
| Remove a member; change roles; transfer ownership | ✅ | ❌ |
| Archive, unarchive or permanently delete the space ([PRD section 13](../product/product-requirements.md#13-account-and-space-lifecycle)) | ✅ | ❌ |
| Leave the space | Only after transferring ownership | ✅ |
| Create shared wallets | ✅ | ✅ |
| Edit wallet details | ✅ any | ✅ own |
| Edit opening balance; archive wallet | ✅ | ❌ |
| Manage shared categories | ✅ | ❌ (select only) |
| Create shared transactions | ✅ | ✅ |
| Edit or delete own shared transactions | ✅ | ✅ |
| Correct (edit or delete) any shared transaction | ✅ | ❌ |

- Every change to a shared record is audited and shown in the activity history (D8).
- No family role grants any access to personal-space records.
- **Personal spaces (approved 2026-12-30):** a personal space has one Owner, who may rename it and change its currency under the same rules. `Personal` is its initial name, not a fixed label.
- **First financial record (approved 2026-12-30):** the first persisted, currency-denominated financial object in the space: a wallet (even with a zero opening balance), a transaction, a budget, a savings goal or a goal contribution. Categories, memberships, invitations and audit entries do not count. From then on the space's currency is locked permanently, and creating that object and changing the currency must serialise on the same space row ([database design](database-design.md#spaces)).
- **Expected currency (approved 2026-12-30):** every creation of a wallet, transaction (of any type), budget, savings goal or goal contribution sends `expected_primary_currency`, the currency the client last displayed. If the space's currency differs, the API returns `409` (`currency-changed`) and creates nothing, so the user reviews the amount in the new currency. This applies to every such creation, also after the currency is locked: the lock protects existing records, and this check protects the amount being entered. M5 and M6 both implement it ([database design](database-design.md#spaces)).
- When a member leaves or is removed, their records and attribution are kept and shown as a former member.
- **Enforcement:** the backend checks roles and RLS mirrors them. A single active Owner is enforced in the database ([database design](database-design.md#space_members)).

## D3. Family overview (approved)

- **Content:** canonical in [PRD section 5, Family spaces](../product/product-requirements.md#5-functional-requirements).
- **Rationale for the spending split:** showing *total spending* alongside *paid from shared wallets* and *paid personally* keeps family spending complete while making clear that personally paid expenses did not reduce any shared wallet (D4).
- **Exclusions:** per-member comparisons and debt settlement are excluded to avoid turning the overview into a comparison of individuals or an IOU tracker. Shared budgets and goals are deferred.
- **Implementation:** one aggregated read endpoint over `transactions`, `wallet_balances` and `space_members`; no extra tables.

## D4. Personally paid family expenses (approved)

- **Rule:** canonical in [PRD section 5, Family spaces](../product/product-requirements.md#5-functional-requirements):
  - payment source stored separately from the wallet
  - payer is any current member, recorded separately from the creator
  - counts in family spending
  - no shared-wallet balance change
  - no reimbursement or debt tracking
- **Privacy:** the record stores only the payer's profile ID. It never references the payer's personal wallets, balances or personal-space records. If the payer also tracks it personally, that is a separate, unlinked record.
- **Known limitation:** if a shared wallet later repays the member, recording that repayment as an expense would double-count the spending. MVP guidance for this case is a design-phase copy task.
- **Enforcement:** `funding_source`, `paid_by_profile_id` and the related `CHECK` constraints ([database design](database-design.md#transactions)).

## D5. Balances (approved)

- **Rule:** derived ledger balances are the source of truth. Negative balances are allowed, with a warning; legitimate records are never blocked.
  - Formula: [database design](database-design.md#wallet-balances).
  - Product rule: [PRD section 6](../product/product-requirements.md#6-financial-rules-and-definitions).
- **Why derived:** a derived balance cannot drift, is safe when edits happen at the same time, and handles edits and deletes automatically. Read cost is negligible at manual-entry volumes.
- **No duplicate or partial records:**
  - each financial event is one row
  - creation is idempotent
  - each user-requested write commits with its audit entry
  - edits use optimistic concurrency
  - See [database design](database-design.md#integrity-concurrency-and-idempotency).
- A cached balance may be added later only as a non-authoritative performance optimisation.

## D6. Transfer model (approved)

- **Rule:** one atomic record with a source wallet, a destination wallet, a positive amount, same-space validation, different source and destination, and no category.
- **Why not paired entries:** one amount applied to both wallets is balanced by construction and cannot be half-written. Paired entries need cross-row invariants.
- Double-entry would be reconsidered only if fees, currency conversion or multi-leg movements are ever approved.

## D7. Categories (approved)

- **Rule:** canonical in [PRD section 5, Categories](../product/product-requirements.md#5-functional-requirements). Defaults are seeded per space and categories are space-scoped. Personal-space categories are managed by their owner; family categories by the Owner, with Members selecting. Transfers and contributions have no category.
- Categories in use are archived, not deleted, so history keeps its labels.

### Proposed default category list

**Status: proposed, pending product-owner review.** The same set is seeded into personal and family spaces; Owners can rename, archive or add categories afterwards.

| Kind | Categories |
|---|---|
| Expense | Groceries · Eating out · Transport · Housing · Utilities · Phone and internet · Health · Personal care · Shopping · Entertainment · Subscriptions · Education · Travel · Gifts and donations · Other expenses |
| Income | Salary or wages · Allowance · Gifts received · Other income |

- "Refunds" was removed from the income list on 2026-12-06: refunds are not income ([P1](#p1-refund-handling-deferred)).
- "Eating out" and "Allowance" reflect the Round 1 sample, which was mostly students. This list is a starting point, not a research finding.

## D8. Change history (approved)

- **Rule:** canonical in [PRD section 5, Family spaces](../product/product-requirements.md#5-functional-requirements). Current members see who created, edited or deleted each shared record and when. Raw audit data and security metadata are hidden.
- **Implementation:**
  - An append-only `audit_log`, not readable by members.
  - The API builds activity entries from it using a field allowlist, limited to fields members can already see.
  - Payloads store profile IDs, never names, so anonymising a deleted account also anonymises history ([database design](database-design.md#audit_log)).

## D9. Account and space lifecycle (approved)

- **Rules:** canonical in [PRD section 13](../product/product-requirements.md#13-account-and-space-lifecycle), including the anonymisation approach and the items flagged for legal and privacy-policy review.
- **Data effects:** [database design](database-design.md#lifecycle-and-deletion).
- **Key rationale:**
  - Permanent deletion of a family space requires that no other active members remain, so shared history is never deleted while others depend on it.
  - Deleted accounts become pseudonymous tombstones, so historical attribution stays consistent without retaining personal details.

## D10. Design timing (approved)

- Detailed Figma design is postponed. M3 runs after M5 and before M7; milestone IDs are unchanged. M6 backend work may run alongside M3.
- **Refinement (2026-12-06):** M2 adds a low-fidelity UX phase for five core flows, followed by a [UX review gate](../design/user-flows.md#ux-review-gate) that must pass before the financial schema is locked. Low-fidelity wireframes are greyscale and introduce no visual identity.
- Schedule: [roadmap](../planning/roadmap.md). Design sources: [existing design resources](../design/design-resources.md), kept intact.

## D11. Client platform scope (approved)

- **Rule:** Android is the primary, full-featured client; Web is a focused companion with personal-space income and expense, a read-only family overview, a minimal account page and invitation acceptance. Canonical matrix: [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp).
- **Why:** concentrates client effort where quick entry matters most (a phone at the moment of spending) and avoids building every screen twice.
- **Backend independence:** every approved capability, including account export and deletion, exists in the API whatever a client exposes. Authorisation never relies on a client hiding a feature.

## D12. Invitation delivery (approved)

- **Rule:** shareable invitation links through the Android share sheet, bound to the invited email and accepted only with a verified matching email; no email provider. Canonical: [PRD section 5, Family spaces](../product/product-requirements.md#5-functional-requirements).
- **Why:** removes the need for a transactional email provider while keeping acceptance bound to one verified identity, so a forwarded link is useless to anyone else.
- **Note (2026-12-08, rule unchanged):** invitations are still never emailed. Since the move to first-party authentication, Pebble does need a transactional email provider for account verification and password reset, which Supabase Auth previously sent. The "no email provider" rationale now applies to invitations only ([transition record](architecture-transition-2026-12-08.md#3-unchanged-domain-and-product-rules)).
- **Flow:** [F4](../design/user-flows.md#f4-family-invitations). **Data:** [database design](database-design.md#invitations).

## D13. Quick-add default wallet (approved)

- **Rule:** canonical in [PRD quick entry](../product/product-requirements.md#5-functional-requirements).
- **Implementation:** stored on the device (Android local storage, browser storage on Web). No schema change.

## D14. Idempotency contract (approved)

- **Rule:** canonical in the [system architecture](system-architecture.md#idempotency-contract).
- **Why:** retries after network failures are expected on mobile; a stored payload hash lets the server distinguish a genuine retry from a client bug that reuses a key.

## D15. Budgets in the MVP (approved)

- **Rule:** canonical in [PRD section 5, Budgets](../product/product-requirements.md#5-functional-requirements).
- **Why:** a single monthly limit delivers the core "am I overspending?" answer with much less UI and data than per-category limits.

---

## P1. Refund handling (deferred)

**Status:** deferred design decision (product owner, 2026-12-06). Not part of the MVP.

- **Decided:** purchase refunds are **not** ordinary income. "Refunds" is not an income category.
- **Direction:** a **linked** refund or expense-adjustment model, connected to the original expense, is the preferred future design.
- **Not built until fully specified.** A specification must define the effect on:
  - the original expense (how the link is shown; whether over-refunding is prevented)
  - wallet balance (which wallet receives the money; personally paid family expenses)
  - category reports (netting against the original category; negative net spending in a period)
  - the budget month (refund month or purchase month)
- **Current state:** explicit refunds are unsupported in the MVP, and the linked workflow remains unspecified.
- An earlier, unlinked refund-record proposal (2026-12-06) is superseded; see the [changelog](../planning/changelog.md).

---

## Implementation sequence

Gate G1 is the [UX review gate](../design/user-flows.md#ux-review-gate). Steps 1–3 may run before it; nothing after it starts until it passes.

**Revised 2026-12-08.** Steps 2 and 3 as originally written are **superseded** by the technology pivot; their replacement is phases T1–T6 of the [transition plan](architecture-transition-2026-12-08.md#12-phased-implementation-plan), which run before step 4 (**changed 2026-12-30:** step 4 follows T3; T4–T6 are postponed until something depends on them). Step 1 was completed as stage A1 (repository hygiene); its remaining parts move: minimal CI into T1, CI expansion and secrets scanning into T5, empty client projects into T6. In steps 4–11 only the technology changes: "RLS" means `ENABLE ROW LEVEL SECURITY` with the Pebble identity helper `app.current_user_id()` instead of `auth.uid()`, the profile is created by the registration transaction instead of a sign-up trigger, and the Web companion uses Vite and React. Superseded wording is kept in the table and marked.

| Step | Milestone | Work | Exit check |
|---|---|---|---|
| 1 | M4 (preparation) | Monorepo scaffolding (`backend/`, `web/`, `android/`, `supabase/`, `docs/`, `tests/`); CI for lint and tests; secrets handling; per-stack `.gitignore` additions; empty Android and Web projects | CI green on an empty skeleton; no secrets in Git |
| 2 | M4 (preparation) | ~~Local Supabase via the Supabase CLI; Supabase CLI SQL migrations set up as the single source of truth (no financial schema yet)~~ **Superseded 2026-12-08** (completed locally as stage A2, `01f9d06`). Replaced by T1: root `compose.yaml` (PostgreSQL 17, PgBouncer, Mailpit), role bootstrap, forward-only Alembic baseline, pytest database tests, minimal CI | [T1 exit criteria](architecture-transition-2026-12-08.md#t1-entry-and-exit-criteria) |
| 3 | M4 (preparation) | ~~FastAPI skeleton: Supabase JWT verification, per-request RLS claims mechanism~~ **Superseded 2026-12-08** (built as uncommitted stage A3, archived). Replaced by T2 (SQLAlchemy skeleton, transaction-local identity, problem-details errors, the [idempotency contract](system-architecture.md#idempotency-contract), generated OpenAPI) and T3 (first-party authentication) | T2 and T3 exit criteria |
| G1 | M2 | **UX review gate:** F1–F5 reviewed; data and API implications confirmed | Gate outcome recorded in the changelog |
| 4 | M4 (foundation) | Identity and spaces schema: profiles, spaces, memberships, invitations, audit log; RLS; ~~sign-up trigger creating the profile and personal space~~ (superseded: the profile is created by the registration transaction, added here in M4 because T3 creates only `app_auth` objects; the personal space by the idempotent bootstrap call after currency selection, as approved on 2026-12-07) | Cross-space isolation tests pass |
| 5 | M4 (foundation) | Spaces, membership and invitation endpoints implementing D2 and D12 | Vertical slice: sign up → personal space → create family → share invitation → accept with verified email |
| 6 | M5 | Wallets, seeded categories (D7), transactions (income, expense, transfer, contribution, personally paid), `wallet_balances`, activity history (D8), dashboard and overview reads, optimistic locking; every creation checks the expected currency, and the first wallet or transaction locks it (D2) | Invariant tests (including property-based tests for balances and transfers), currency-lock race tests and isolation tests pass |
| 7 | M6 | One overall monthly budget, savings goals and goal contributions (personal spaces), backend only; creating any of them also checks the expected currency and locks it if it is the first (D2); runs in parallel with step 8 | Domain and currency-lock tests pass |
| 8 | M3 | High-fidelity design resumes from the [existing Figma file](../design/design-resources.md), Android first | Core Android prototype tested |
| 9 | M7 | Generated clients; Android full client, then the Web companion | Android MVP tasks and Web companion tasks work |
| 10 | M8 | Family overview (D3), lifecycle operations (D9) and family flows (Android; read-only overview on Web) | Family workflows work; personal records stay isolated |
| 11 | M9–M11 | Insights, quality and launch, case study | Per roadmap |

## Open items

Tracked with what each blocks in the [database design](database-design.md#open-items).

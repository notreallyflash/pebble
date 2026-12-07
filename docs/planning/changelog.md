# Changelog

Notable product and planning changes are recorded here.

## 2026-11-30

- Created the initial Pebble documentation structure.
- Recorded the personal and family space model.
- Defined the initial manual-first Android and Web product scope.
- Added the working product, design, architecture, and delivery plans.

## 2026-11-30 — Research protocol update

- Revised exploratory interview duration from 20–30 minutes to 5–8 minutes.
- Simplified the interview guide to six focused questions.
- Standardised participant recruitment through WhatsApp only.
- Updated the participant recruitment plan.

## 2026-12-06 — Research round 1 findings

- Completed initial user research as an exploratory online questionnaire (10 responses) instead of the planned short interviews.
- Added [Findings, round 1](../research/findings-round-1.md) with the method, sample, aggregate results, patterns, hypothesis evaluation, user needs, limitations and open questions. Respondents are anonymised as Q01–Q10; the raw export stays outside the repository.
- Updated the research synthesis, interview guide and recruitment plan to separate the planned interviews from the questionnaire that was actually conducted.
- PRD: promoted quick transaction entry to a high-priority requirement; separated shared household finance from shared expenses with friends; added open research questions and open product decisions; added a family-space MVP scope recommendation for review. **MVP scope is unchanged pending that decision.**
- Personas: added evidence-status labels. The student persona has preliminary research support; the couple/family persona is unvalidated.
- Product vision: added the research status of each assumption.
- Planning: proposed a unified milestone numbering scheme (not yet adopted) and recorded that family collaboration has no roadmap phase.
- Brought the GitHub issue drafts into `docs/planning/issues/` with their contents unchanged.
- Added `.gitignore` rules that keep raw research exports and identifiable participant data out of Git.

## 2026-12-06 — Product decisions approved

- **Family-space MVP scope: Option B approved.**
  - The space-aware data model and backend permission architecture stay in the MVP.
  - MVP family features: creating a family space, inviting and accepting members, basic membership roles, shared wallets, shared transactions with creator attribution, and isolation of personal and shared records.
  - Shared budgets and shared savings goals are deferred until further validation.
  - Family collaboration remains in the product vision.
- **Milestones:** adopted the unified, capability-based M1–M11 scheme. [milestones.md](milestones.md) is now the canonical reference; the [roadmap](roadmap.md) and [project board guide](github-project-board.md) refer to it, and the previous numbering is kept as a superseded crosswalk. The live GitHub Project and existing GitHub milestone assignments have not been changed.
- **Roadmap:** added phase 8, Family collaboration (M8, weeks 11–13, in parallel with phases 6–7), and renumbered phases 1–11 to match the milestone IDs. The 16-week total is unchanged.
- **Moving records between spaces:** not supported in the MVP. Records are created directly in the selected space. The product vision's privacy principle now matches the PRD. Future migration or sharing of existing records is recorded as a deferred consideration.
- **Friend expense splitting:** listed as an MVP non-goal and kept as open research question R2.
- **Consistency updates:** README MVP capabilities, persona 3 opportunities, the information architecture and the savings-goal journey now reflect personal-only budgets and goals in the MVP.

## 2026-12-06 — Technical foundation preparation

- Detailed Figma design and visual implementation postponed by product-owner direction. Existing design resources are preserved and recorded in [Existing design resources](../design/design-resources.md), including the Figma source link, brand palette and design-system references. The moodboard location is still to be confirmed.
- Added a [technical decisions proposal](../architecture/technical-decisions.md) (**proposed, not approved**) covering transfers, family roles, the family overview, personal-funds expenses, the balance model, transfer representation, database and API foundation, and an implementation sequence. No architecture, schema, scope or roadmap changes were made.

## 2026-12-06 — Technical decisions approved

- Approved domain rules D1–D10, with refinements, in [technical decisions](../architecture/technical-decisions.md):
  - same-space atomic transfers
  - unlinked cross-space contributions
  - one Owner per family space, with an Owner/Member permission matrix
  - minimal family overview
  - personally paid family expenses
  - derived balances, with negative balances allowed and warned
  - space-scoped categories
  - member-visible activity history
  - account and space lifecycle rules
  - design timing
- PRD: updated transactions, categories, family spaces, insights and financial rules; added section 13 (account and space lifecycle), with legal and privacy-policy items flagged for review. No retention periods are defined.
- Database design: rewritten as the approved conceptual model, covering composite same-space foreign keys, constraints, derived balances, audit log, lifecycle effects and indexes. No migrations were created.
- System architecture: approved security model (JWT verification, RLS also enforced for backend queries, no service-role key on the request path), money serialised as decimal strings, idempotency and optimistic concurrency.
- Roadmap: M3 (design) moved after M5 and before M7. The schedule was revised from 16 to 25 weeks, to be re-estimated after M4. Milestone IDs are unchanged.
- Journeys, flows, information architecture and README aligned with the approved rules.
- Still proposed: the default category list.

## 2026-12-06 — M4 foundation choices and documentation cleanup

- **Repository:** approved one monorepo in this repository, with `backend/`, `web/`, `android/`, `supabase/`, `docs/` and `tests/` ([system architecture](../architecture/system-architecture.md#repository-structure)).
- **Database migrations:** approved Supabase CLI SQL migrations as the single source of truth; Alembic is not used.
- **Decisions document:** renamed `technical-decisions-proposal.md` to [`technical-decisions.md`](../architecture/technical-decisions.md), with links updated. Each rule now has one canonical home:
  - product rules: PRD
  - schema: database design
  - security, repository and migrations: system architecture
  - rationale, role matrix and provisional items: technical decisions
- **Duplicates removed:**
  - repeated definitions in PRD sections 5 and 6, and overlapping non-goals
  - the lifecycle table, legal-review list and family overview content restated in technical decisions
  - the overlapping security lists in the system architecture
  - the separate crosswalk list in milestones
  - the repeated design-timing section in the roadmap
- **Stale statuses corrected** in the README and system architecture.
- **Refunds (provisional):** "Refunds" removed from the proposed income categories, because refunds are not income. A recommended refund treatment ([P1](../architecture/technical-decisions.md#p1-refund-handling-deferred)) is pending review. MVP scope is unchanged.

## 2026-12-06 — Development strategy refined before M4

Following feedback from the project teacher, the product owner approved:
- **UX before schema lock-in:** M2 gains a low-fidelity UX phase for five core flows (F1–F5), ending with a [UX review gate](../design/user-flows.md#ux-review-gate). No financial schema or financial endpoints before the gate. M4 preparation (scaffolding, CI, local Supabase, API skeleton) may run alongside M2.
- **Android-led MVP:** Android is the full-featured client; Web is a focused companion ([PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp)). The backend supports every approved capability, including account export and deletion, independently of the clients.
- **Budgets:** one overall monthly budget per personal space; category-specific limits moved to Should-have. Savings goals stay in the MVP.
- **Roles:** only Owner and Member; "Owner" is also the interface label (not "Admin").
- **Invitations:** shareable links through the Android share sheet, bound to the invited email; hashed, expiring, revocable tokens; viewing and accepting require a verified matching email; a minimal Web acceptance page. No email provider in the MVP.
- **Quick-add default wallet:** last-used wallet per space and device; the only active wallet is auto-selected; otherwise the user must choose.
- **Idempotency contract** defined ([system architecture](../architecture/system-architecture.md#idempotency-contract)), including 409 for a reused key with a different payload.
- **Refunds:** not income. A linked refund or expense-adjustment model is a deferred design decision; the unlinked refund-record proposal (P1) is superseded.
- **Bulk entry and CSV import** deferred until after M7.
- **Roadmap:** about 27 weeks (previously 25), to be re-estimated after M4. M3 stays after M5 and before M7.

Documents updated: PRD (sections 2, 4, 5, 11 and new section 14), product vision, README, user flows (F1–F5), information architecture, screen inventory (P21 and P22 added), user journeys, technical decisions (D11–D15, P1, implementation sequence), database design, system architecture, milestones, roadmap, design resources and issue drafts 03, 04 and 06. No application code or migrations.

## 2026-12-06 — Development strategy documentation corrections

- **Web family scope:** Web shows the family overview only, read-only (shared balances, monthly totals, recent shared activity, members). There is no family transaction history, search, editing or creation on Web, and no family administration. Web transaction history, search, review and editing cover personal-space income and expense only.
- **Web account page:** a minimal account page with sign-out, data export and account deletion. The backend endpoints stay client-independent.
- **Refunds:** removed the interim instruction to edit or delete the original expense. Explicit refunds are unsupported in the MVP, and the linked refund or expense-adjustment workflow remains unspecified.
- **Flows:** F1 and F2 diagrams redrawn (space switching between personal and family spaces; income, expense and transfer entry). Diagrams added for F3 and F5. F5 renamed "Family overview".
- **One canonical home per rule:** technical decisions D12–D15, the system architecture, F2, the user journeys and the roadmap now link to the PRD, the [system architecture](../architecture/system-architecture.md#idempotency-contract) or the [user flows](../design/user-flows.md) instead of restating rules.
- **F2 contributions:** the quick-add flow now covers contribution-in and contribution-out (Android only), with their wallet effect, no category, exclusion from income and expense totals, no automatic record in another space, and their validation, confirmation and error states. No accounting rules changed.
- **PRD header:** line breaks changed from trailing spaces to backslashes, so `git diff --check` is clean.

## 2026-12-06 — Review corrections (idempotency model, savings goals, planning drafts)

- **Idempotency data model:** the [database design](../architecture/database-design.md#idempotency-by-table) now specifies, for every create operation in the approved contract (family spaces, invitations, wallets, categories, transactions, budgets, savings goals, goal contributions), the request ID column, the payload hash, the actor column and the per-user, per-table uniqueness. Operations made idempotent by other means (sign-up, category seeding, invitation accept, decline and revoke, updates, deletes) are listed with their repeat responses. The system architecture contract links to it. `version` was added to `categories`, `savings_goals` and `goal_contributions` so all editable tables use optimistic concurrency.
- **Proposed, awaiting confirmation:** a replayed invitation-create cannot return the original link (only its hash is stored), so an Owner-only "reissue link" operation is proposed.
- **Savings goals:** conceptual fields defined from the approved PRD and journey 4 (name, target amount, optional target date, completion, derived progress). Goal contributions stay separate from wallets. Adjustments and goal archiving or deletion remain open for M6.
- **Issue draft 01:** now records that Round 1 was a completed questionnaire (10 responses) with no interviews, and that Round 2 household interviews are proposed, not started.
- **GitHub project board guide:** the six initial issues already exist; the drafts are reference sources to reconcile before any new issue is created. Milestone names M2 and M3 aligned with milestones.md. The live GitHub Project and issues were not changed.
- **Cleanup pass:** the database design now marks which records are system-created (profiles, memberships, the personal space, seeded categories) and which are created by user request. `version` was added to `profiles`, so every user-editable table has optimistic concurrency. `updated_by` was added to `spaces`, `wallets` and `categories`, so every space-scoped editable table records its last editor. `profiles` intentionally has no `updated_by`, because only its own user edits it. Memberships and invitations are documented as changing only through state transitions. The board guide's milestone list is labelled as a convenience copy of milestones.md. Issue draft 01 separates the completed Round 1 criteria from the proposed Round 2 work.
- **State transitions:** the [database design](../architecture/database-design.md#state-transitions) now documents, for invitation accept, decline, revoke and expiry, ownership transfer, member removal, leaving, and archiving and unarchiving a family space:
  - who may perform the operation
  - the transactional or conditional-update mechanism
  - the success response
  - the response to a repeat after success
  - the response to a conflicting state

  A transfer to the person who is already Owner returns `200` with no change. The system architecture summarises the same rules and links to them. These operations remain separate from the eight create operations that use `client_request_id`. No product rules changed.
- **New open items:** wallet `opening_date` semantics (blocks historical balances); whether ownership transfer and member removal are allowed in an archived space; the invitation expiry period (now also listed in the database design).
- **Authorisation and audit clarifications:**
  - Invitee operations (view, accept, decline) are documented as the single exception to the non-member `404` rule. They are authorised by invitation token, session and verified matching email; they reveal nothing on mismatch and grant no access to the space's records.
  - The ownership-transfer no-change repeat is stated as a narrow exception in both architecture documents; every other non-Owner transfer request is still rejected.
  - Invitation expiry is never attributed to a user. How system events are recorded in `audit_log` is a new open item.
- **Final cleanup:** the space-membership rule and the invitation-token exception are now defined once, in the database design's access-control section, and referenced elsewhere. Reads never change invitation rows: an invitation past its expiry is reported as expired, and accept and decline refuse it. How the stored status becomes `expired`, and whether expiry is audited, remain open items.
- **Audit scope wording:** the same-transaction audit rule now applies explicitly to user-requested writes, in the database design, system architecture and D5. The audit treatment of system-initiated writes (such as invitation expiry) is stated as an open decision. No decision changed.

## 2026-12-07 — M2 complete; UX review gate passed

- **M2 (UX structure and low-fidelity flows) complete.** The product owner approved the five core flows F1–F5 and their final integration review on 2026-12-07 ([M2 decision brief](../design/m2-ux-decision-brief.md#4-decision-record-and-next-step)).
- **[UX review gate](../design/user-flows.md#ux-review-gate) passed (2026-12-07).** Each flow has its start, end, empty, loading, error and permission-restricted states, fields, validation and edge cases; platform behaviour matches [PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp); data and API implications are recorded in the [database design](../architecture/database-design.md) and [system architecture](../architecture/system-architecture.md). This unblocks the M4 foundation (identity, spaces, memberships, invitations, RLS); the financial schema and endpoints follow in M5.
- **Still open, not resolved by the gate:** invitation expiry period and expiry persistence, "reissue link", audit attribution of system events, ownership transfer or removal in an archived space, wallet `opening_date` semantics, default category and wallet names, hosted domain for App Links, Web family-overview entry route ([open items](../architecture/database-design.md#open-items), [M2 open dependencies](../design/m2-ux-decision-brief.md#27-open-dependencies-how-the-wireframes-show-them)).
- **Design planning:** Visual Direction v2 and the seven-phase [high-fidelity rollout plan](../design/visual-direction-v2-rollout-plan.md) were approved on 2026-12-07. M3 has not started; it stays after M5 and before M7.
- **M4 stage A1 (repository hygiene):** placeholder folders `backend/`, `web/`, `android/`, `supabase/` and `tests/` with READMEs; `.gitattributes` (LF, CRLF for batch files) and `.editorconfig`; `.gitignore` rules for Python, Node and Next.js, Android and Gradle (including signing keys, `local.properties`, `google-services.json`) and the Supabase CLI, with `.env.*` ignored and `.env.example` templates allowed; the broad `lib/` rule removed; [contribution guide](../CONTRIBUTING.md) and [test organisation](../../tests/README.md) updated. No application code, migrations, dependencies or CI.

No product, database design or roadmap decision changed.

## 2026-12-07 — M4 decisions approved and stage A2 (local Supabase)

**Product-owner decisions for M4 (approved 2026-12-07).** These resolve the M4 open items in the [database design](../architecture/database-design.md#open-items); no other approved rule changed.

1. **Backend database role:** a dedicated `pebble_backend` role with `NOBYPASSRLS`. It owns no application tables and receives only the privileges it needs. The service-role key is never used on the normal request path.
2. **Data API:** application tables are not reachable through the Supabase Data API; unnecessary `anon`/`authenticated` grants are revoked and no application-table schema is exposed. Supabase Auth keeps working.
3. **Personal space:** named `Personal`. Its currency is selected explicitly by the user during onboarding and never inferred from locale.
4. **Sign-up:** the profile is created by an idempotent database trigger; the personal space by an idempotent backend bootstrap call after the user selects the currency. Repeated calls create no duplicates.
5. **Invitation expiry:** seven calendar days from creation, stored as `expires_at`, with an explicit `expired` status. Reads stay side-effect-free; write transactions expire stale pending invitations before allowing a replacement invitation.
6. **System audit events:** nullable `actor_profile_id` with an explicit actor type (`user` or `system`); audit writes stay atomic with the change.
7. **Invitation reissue:** a minimal Owner-only token rotation; the old token stops working immediately; only token hashes are stored.
8. **Tooling:** Python 3.13, uv, psycopg 3, PyJWT, npm, Supabase CLI 3.5.0, Kotlin and Jetpack Compose, Next.js and TypeScript.
9. **Android:** application ID and namespace `com.notreallyflash.pebble`; minimum SDK 26.

Still open: whether ownership transfer and member removal are allowed in an archived space (M8), wallet `opening_date` semantics (M5), default category and wallet names, hosted domain, Web family-overview entry route.

**M4 stage A2 (local only):**
- Root `package.json` with the Supabase CLI pinned to exactly 3.5.0 and `db:*` scripts; `backend/.python-version` pins Python 3.13.
- `supabase/config.jsonc` (the CLI 3.5.0 format): Data API (PostgREST) disabled with no exposed schemas and no auto-exposed tables; email confirmation required, with the local email inbox; Realtime, Storage, Edge Functions and Analytics disabled; local ports 56420–56429, because Windows can reserve the CLI defaults.
- Baseline migration: `citext`; the `pebble_backend` role; the unexposed `app` schema with no default grants to anyone; no `anon`/`authenticated` default grants in `public`. No application tables.
- Baseline database tests (28 checks) and an empty local seed.
- Finding: the migration role cannot grant `pebble_backend` access to the `auth` schema, so RLS policies will need a small helper that returns the authenticated user ID; it is added with the RLS work for review, not in A2.
- No hosted Supabase project was created, linked or changed.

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

## 2026-12-08 — Architecture pivot approved

**Product-owner decision (2026-12-08):** the technology stack changes to Neon PostgreSQL, SQLAlchemy 2.x, Alembic, first-party backend-managed authentication with server-side sessions, and Vite + React + TypeScript for the Web companion, hosted on Vercel (Web) and Render (backend, subject to tier and operational review). A transactional email provider is required, selection pending. No file storage in the MVP. Full record: [architecture transition record](../architecture/architecture-transition-2026-12-08.md).

**Superseded** (earlier entries in this changelog are kept unchanged as history):
- Supabase Auth as the identity provider, and FastAPI verification of Supabase JWTs (2026-12-06).
- Supabase CLI SQL migrations as the single source of truth, and "Alembic is not used" (2026-12-06).
- No ORM; PyJWT; Supabase CLI 3.5.0; Next.js (tooling decision 8, 2026-12-07). Python 3.13, uv, psycopg 3, npm, Kotlin and Jetpack Compose are unchanged.
- The profile-creating sign-up trigger (first half of decision 4, 2026-12-07); the profile is now created in the registration transaction. The personal-space bootstrap after currency selection is unchanged.
- The Supabase Data API lockdown (decision 2, 2026-12-07) no longer applies; its intent (no direct client access to tables) is kept.
- `auth.uid()`, `request.jwt.claims` and the A3 `app.current_user_id()` wrapper around `auth.uid()`; replaced by a transaction-local `pebble.user_id` setting read by a Pebble-owned helper.

**Unchanged:** D1–D15, P1, the PRD, UX-1 to UX-13, flows F1–F5, and the other 2026-12-07 M4 decisions (restricted `pebble_backend` runtime role with `NOBYPASSRLS`; `Personal` space with an explicitly chosen currency; seven-day invitation expiry with a stored `expired` status; system audit actor type; Owner-only invitation token rotation; Android application ID and minimum SDK). D12 is unchanged (invitations are never emailed); its "no email provider" rationale now applies to invitations only, because verification and password-reset email are Pebble's responsibility.

**Authentication direction approved:** Argon2id; opaque random session tokens with only SHA-256 hashes stored; backend-managed creation, expiry and revocation; verified email before normal sign-in; single-use hashed verification and reset tokens; generic responses; database-backed rate limiting; `HttpOnly` cookies with CSRF protection on Web; Keystore-protected bearer tokens on Android; password reset revokes all sessions. No custom JWTs. **Not decided:** session lifetimes, password policy, breached-password checking, Argon2id parameters, email provider, token lifetimes, rate-limit thresholds, CSRF mechanism, cookie and domain topology, hosting regions and tiers ([open decisions](../architecture/architecture-transition-2026-12-08.md#10-outstanding-technical-decisions)).

**Stage records:**
- **A1** (`b89bf1b`) and **A2** (`01f9d06`) stay committed as history. A2's local Supabase implementation is retired; its security intent carries into the Alembic baseline.
- **A3** (Supabase-based FastAPI skeleton) was never committed. It was archived outside the repository with patches, copies, a manifest and checksums, and the archive was verified by applying it to a clean checkout of `01f9d06`. The A3 files remain uncommitted in the working tree. Reusable modules (money, errors, idempotency, parts of configuration) are assessed in the [transition record](../architecture/architecture-transition-2026-12-08.md#9-a3-archive-and-reuse-assessment).

**Documents updated:** architecture transition record (new), system architecture, technical decisions (stack, D12 note, implementation sequence), database design (platform, profile creation, identity and authentication tables, account deletion), milestones (M4), roadmap (phase 4a), README, CONTRIBUTING, `tests/README.md`, `web/README.md`, `android/README.md`, `supabase/README.md` (marked retired). `backend/README.md` was not changed because it holds uncommitted A3 work.

**Not changed:** no application code, dependencies, migrations, databases, containers, environment variables or cloud resources. The `supabase/` folder and the local Supabase stack remain until the approved retirement phase (T4).

## 2026-12-08 — Architecture review corrections and T1 decisions

An independent architecture review of the T0 documentation found contradictions, an underspecified role model and stale statements. The product owner selected the following direction; documentation only, nothing implemented. Full record: [architecture transition record, revision 2](../architecture/architecture-transition-2026-12-08.md#14-architecture-review-reconciliation).

**Decisions (2026-12-08):**
- **O13, database testing:** pytest only, no pgTAP. Database tests in `backend/tests/database/` connect as the real `pebble_backend` login; identity-isolation tests go through PgBouncer in transaction mode; cross-component isolation tests in `tests/isolation/`. Useful A2 pgTAP checks are ported.
- **O14, migrations:** forward-only Alembic; every `downgrade()` raises `NotImplementedError`; fixes are new revisions; each revision sets `lock_timeout`; CI runs upgrade-from-empty and stepwise upgrades; Neon point-in-time recovery only for disaster recovery once verified.
- **O18, structure and task runner:** root `compose.yaml`; `infra/db/bootstrap-roles.sql`; `infra/local/`; `backend/alembic.ini`, `backend/migrations/`; root npm scripts only (Windows-compatible).
- **Local stack:** PostgreSQL 17 (127.0.0.1:56432), PgBouncer transaction mode (56433), Mailpit SMTP (56434) and UI (56435). Runtime through PgBouncer, migrations direct; `prepare_threshold=None`; rollback reset, no `DISCARD ALL`.
- **Roles:** three tiers — platform administrator (bootstrap only), `pebble_owner` (owns schemas, runs migrations), `pebble_backend` (runtime) — both application roles `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS`, with no role membership. Startup guard and tests check memberships (direct and transitive), ownership and `CREATE` privileges, not only flags.
- **Schemas:** `app` (RLS on every table), `app_auth` (authentication tables, no RLS, restricted grants; resolves O12), `pebble_migrations` (no runtime access).
- **RLS and functions:** `ENABLE ROW LEVEL SECURITY`, not `FORCE` by default (corrects revision 1). `app.current_user_id()` is `SECURITY INVOKER`. `SECURITY DEFINER` only for narrow membership and activity-history helpers. Global revocation of default `PUBLIC` `EXECUTE` on functions and of default `PUBLIC` `USAGE` on types for `pebble_owner`, run by `pebble_owner` itself in the first Alembic revision (no role membership granted for it).
- **Audit log:** application-generated IDs; insert-only without `RETURNING`; activity history through a scoped function; no orphan audit rows on idempotent replays.
- **Runtime timeouts:** `statement_timeout` 15 s, `lock_timeout` 3 s, `idle_in_transaction_session_timeout` 30 s on `pebble_backend`; migrations set their own `lock_timeout`.
- **CI:** minimal CI moves into T1.
- **Supabase timing:** at T1 the old npm scripts are renamed `supabase:*`; the dependency, `supabase/`, containers, volume and `backend/.env.local` stay until T4.

**Corrections:** stale statements that still called the 2026-12-07 decisions (system audit actor, invitation expiry persistence and period, "reissue link") open were updated in the system architecture and database design; technical decisions no longer present the superseded migration choice as current; CONTRIBUTING, README trees and phase labels reconciled; Supabase reference inventory completed (`package-lock.json`, `backend/.env.local`, `backend/.venv`, the `supabase_db_pebble` volume). New open items: O19 (change password while signed in), O20 (unverified-account purge window), O21 (Neon verification spike). Official Neon, PostgreSQL 17 and SQLAlchemy references recorded.

**Not changed:** no code, dependencies, migrations, databases, containers, environment variables or cloud resources; `backend/README.md` and `package.json` untouched (uncommitted A3 changes); A3 archive re-verified and unchanged.

## 2026-12-08 — T1 implemented locally (awaiting CI and acceptance)

Transition phase T1 was implemented on `m4/preparation`. Awaiting a green GitHub CI run and product-owner acceptance. The first CI run on PR #9 failed at the reset step; the follow-up is recorded below. Full record: [T1 status](../architecture/architecture-transition-2026-12-08.md#t1-status-2026-12-08).

**Implemented:**
- **Local stack:** Compose project `pebble-local` (root `compose.yaml`), with PostgreSQL 17.12, PgBouncer 1.26.1 (transaction mode, SCRAM-SHA-256, runtime role only) and Mailpit 1.34.1. Images are pinned by tag and digest, and ports 56432–56435 are bound to `127.0.0.1`.
- **Credentials:** generated locally into the Git-ignored, permission-restricted `infra/local/.secrets/` and reused across restarts and resets. Role passwords are set with psql's `\password`, and PgBouncer receives the stored verifier unchanged.
- **Role bootstrap:** `infra/db/bootstrap-roles.sql` creates the three-tier role model (§5.1), the schemas `app`, `app_auth` and `pebble_migrations` owned by `pebble_owner`, `citext` in `public` and the runtime timeouts. It revokes all database privileges from `PUBLIC`, including `TEMPORARY`, an adopted decision.
- **Connection rules:** `infra/db/pg_hba.conf` accepts `pebble_backend` only from PgBouncer's pinned address.
- **Migrations:** forward-only Alembic in `backend/migrations/`, with the baseline revision `5766b14584e8` (schema privileges, global default-privilege revocations, `app.current_user_id()`).
- **Tests:** the pytest unit and database suites in `backend/tests/`. The database tests use the real logins, with the runtime role going through PgBouncer.
- **Tooling:** the runner `infra/local/dbctl.py` behind the `db:*`, `lint` and `test:unit` scripts, and the minimal CI workflow `.github/workflows/ci.yml`. The Supabase scripts were renamed to `supabase:*`.

**Verified locally (Windows 11, Docker Desktop):**
- Lint (ruff, strict mypy) and the unit suite pass.
- The database suite passed on `pebble-local` before the audit corrections. It passed again (72 tests) after the stack was recreated with the new connection rule, without a reset.
- After the corrections it passed in full on a throwaway Compose project built from the same files: bootstrap and Alembic from an empty database, 72 tests.
- An upgrade from empty and a stepwise upgrade after a reset were run locally.
- No secret was found in Git-visible files, logs or test output.

**Independent audit corrections (same day):**
- `db:reset` validates the complete volume inventory before and after stopping the stack, never removes an unexpected volume, and treats end of input at the prompt as a refusal.
- The runtime role can no longer log in on the direct PostgreSQL port.
- Stale status text was corrected in the README, `backend/README.md`, `supabase/README.md` and the system architecture.

**First GitHub CI run and follow-up (PR #9):**
- **Result.** The first run passed the quality job and, in the database job, startup, bootstrap, Alembic from empty and the database suite (72 tests). It failed at the reset step: port 56433 was reported as in use after the stack had stopped.
- **Cause.** Reproduced on Linux in a disposable environment. The port check's plain `bind()` was refused by `TIME_WAIT` connections left on the port, although nothing was listening and Docker could bind it.
- **Fix.** The check now binds with `SO_REUSEADDR` on Linux and macOS, as Docker does, and keeps `SO_EXCLUSIVEADDRUSE` on Windows. Unexpected socket errors stop the command.
- **Reset order.** `db:reset` now checks ports after stopping the stack and before removing the data volume. In the T1 order the volume was removed first, so a refusal came after the data was already gone.
- **Verified.** The full CI sequence passed with the fix in the disposable Linux environment.

**Outstanding at the time** (all resolved on 2026-12-09, see below):
- A green GitHub CI run on PR #9 with the follow-up fix.
- Product-owner acceptance and the T1 commit.
- No Neon, Render, Vercel or email resource exists.

**Not changed:** the `supabase/` folder, the Supabase CLI dependency and `package-lock.json`, the Supabase containers and volume, and `backend/.env.local`.

## 2026-12-09 — T1 accepted; T2 backend foundation implemented locally

**T1 accepted.** PR #9 was merged into `main` with merge commit `5c72153` after green GitHub CI runs 48144475803 (PR) and 48235793742 (`main`).

**T2 decisions (product owner, 2026-12-09):** synchronous SQLAlchemy 2.x on psycopg 3 (O10); a runtime pool configurable per deployment, local default 2, `max_overflow=0`, 5-second checkout timeout, pre-ping (O11); O21 (Neon verification) waived for T2 and mandatory before any hosted runtime or T6; dependencies limited to FastAPI, pydantic-settings and uvicorn, plus httpx for tests; the application never holds the migration owner's URL; the A3 money helper re-applied; `GET /health` is liveness only; a deterministic, committed `backend/openapi.json` with a CI drift check.

**Implemented on `t2/backend-foundation` (uncommitted, awaiting review and a GitHub CI run):** see [T2 status](../architecture/architecture-transition-2026-12-08.md#t2-status-2026-12-09) and [`backend/README.md`](../../backend/README.md#application-foundation-t2).
- Settings, runtime engine, connect-time login check and startup role guard; per-request session and transaction with commit after serialisation and before sending; transaction-local identity; RFC 9457 problem details; liveness health; idempotency and money helpers; OpenAPI export.
- The local runner now runs the database and integration suites in one pytest invocation and removes `PEBBLE_MIGRATION_DATABASE_URL` from the pytest environment (`db:check` previously passed it through). New scripts: `npm run openapi`, `npm run openapi:check`.
- CI: the quality job adds `uv lock --check` and the OpenAPI drift check; the database job's two test runs now include the integration suite. Actions stay pinned to commit SHAs with `contents: read`.

**Notes:** `opentelemetry-api` is a required transitive dependency of FastAPI 0.166 and is not used. Starlette 1.10's test client warns when it falls back from `httpx2` to `httpx`; that warning is filtered in pytest and `httpx2` was not added. The response to a replay whose record the caller can no longer see (membership loss) is an open decision. RLS isolation of application data is not tested yet (no tables until M4).

**Acceptance refinements (same day, after an independent review and the acceptance audit):**
- Settings refuse URL query parameters other than TLS options, so `port`, `host` or `options` cannot bypass the pooler or override timeouts. The role guard also checks the timeouts in force on its own session.
- Operations that accept input declare the exact 422 problem body (`ValidationProblemDetails`); the runtime body is built from the same model and tested against the generated contract.
- Startup refuses `async def` endpoints or dependencies that use the synchronous `DbSession`.
- Database errors (including other SQLAlchemy errors, raw psycopg errors, chained errors and failed rollbacks) are logged by class and SQLSTATE only, with no traceback; other errors keep their traceback (O17 for production handling).
- Server and pool log boundary: `DatabaseErrorRedactionMiddleware` replaces any escaping exception whose chain contains a database error before Starlette re-raises it to uvicorn, and the pool's rollback on return uses a redacting custom `reset` handler with the built-in rules, so neither uvicorn's error log nor SQLAlchemy's pool log can print SQL, parameters or DETAIL text. Verified with a real uvicorn server, a real `QueuePool` and negative controls. The redacted errors are raised with `raise_unchained`, which removes the original exception reference, not only its rendering; the reset handler's rules are checked for parity with SQLAlchemy's built-in reset through public API.
- The identity-isolation integration test is deterministic: it pins one of PgBouncer's two server connections, proves reuse of the other, then checks isolation.

**Not changed:** no Alembic revision, table or migration; the persistent `pebble-local` volume (no reset, migrate, down or up); `supabase/`, `backend/.env.local`, the A3 archive, `m4/preparation` and the T1 backup ref; no hosted resources.

## 2026-12-09 — T2 accepted; T3 authentication approved; B1 accepted; B2 implemented locally

**T2 accepted.** PR #10 was merged into `main` with merge commit `8f40865` after green GitHub CI runs 48261441703 (PR) and 48262952369 (`main`).

**T3 decisions (product owner, 2026-12-09):** O1–O9, O17 (events), O19, O20, the architecture decisions N1–N7 and security corrections A–E, recorded in the [transition record, §10](../architecture/architecture-transition-2026-12-08.md#10-outstanding-technical-decisions). A branch ruleset for `main` requiring both CI jobs was accepted as a recommendation and will be applied only after separate approval.

**B1 implemented on `t3/auth-foundation` (uncommitted, awaiting review):** see [T3 status](../architecture/architecture-transition-2026-12-08.md#t3-status-2026-12-09).
- Alembic revision `9dc99c11277d`: six `app_auth` tables with exact runtime grants, applied to the local database with the authorised `npm run db:migrate` (forward only; the volume was kept).
- Authentication primitives in `backend/app/auth/` and three required authentication keys; the local runner generates and passes them.
- Dependencies: `argon2-cffi`, `email-validator` and `httpx` (now runtime).
- Documentation: the T2 status was corrected everywhere it still said "awaiting review".
- B1 review correction: email addresses are no longer trimmed; surrounding whitespace and control or format characters are refused, NFC is the only transformation, and case, dots and plus-tags are kept as submitted.
- B1 accepted: committed as `dbc3bcd` on `t3/auth-foundation`; draft PR #11 (stays draft until B4); GitHub CI run 48280171689 green.
- B2 (sessions, identity and transport), reviewed and committed on `t3/auth-foundation` (draft PR #11): Web and Android sign-in routes, current session (`GET /v1/auth/session`), sign-out (`DELETE /v1/auth/session`) and revoking other sessions (`POST /v1/auth/sessions/revoke-others`), the approved preflight paths, restored in the B2 review without aliases; cookie and bearer separation; Origin, Sec-Fetch-Site and CSRF checks; exact-origin CORS (`PEBBLE_WEB_ORIGINS`); in-transaction session lookup and identity binding replacing the T2 placeholder; sliding idle expiry and the 10-session cap; the three-transaction sign-in with the final re-check under the account lock. A concurrency test found and the fix removed a snapshot defect in that re-check (see the transition record). The documented local server command now disables proxy headers. An independent review found no blocker; its four findings (refresh lock order, cap overwriting a concurrent sign-out, IPv6 rate-limit subjects per /64, the orphaned previous Web session) are fixed with tests shown to fail without the fixes.
- B2 accepted: committed as `d33e98c`; GitHub CI run 48291330738 green.
- B3 (registration, verification, password lifecycle and email outbox), implemented on `t3/auth-foundation`, awaiting review; its durable-intake revision is not yet applied, so the database tests that depend on it have not run: see [T3 status](../architecture/architecture-transition-2026-12-08.md#t3-status-2026-12-09).
  - Routes `POST /v1/auth/registrations`, `/email-verifications`, `/email-verifications/resend`, `/password-resets`, `/password-resets/complete` and `PUT /v1/auth/password`; public routes refuse any `Authorization` header.
  - Single-use email tokens with superseding; reset completion and password change under the account lock, with no connection held during hashing.
  - Transactional email outbox with a dispatcher in the background worker (leases, `SKIP LOCKED`, backoff, refusals, at-least-once), SMTP delivery tested end to end with Mailpit; the bounded maintenance pass (O20); security events (O17).
  - Durable intake (decisions D1 to D4, 2026-12-09): registration, verification resend and reset request store the request in `app_auth.auth_requests` and answer `202` only after the commit (`500` if it fails), with no account lookup; the background worker does the account work in one transaction that also completes the request, retries under guarded leases, and gives up after 10 attempts. Requests are deleted when processed, given up or 24 hours old, each failure recorded by an `auth.request.failed` event; the runtime cannot update a stored address or hash. The worker runs by default, also without SMTP; only the test environment may disable it.
  - Timing measured with production Argon2id: the existing-address registration and known-address reset paths were distinguishable at service level. Timing over HTTP with durable intake is not yet measured. (Historical: an interim mitigation with FastAPI background tasks was replaced before acceptance because an accepted request could be lost.)
  - Fixed during B3: maintenance batches and the outbox claim could exceed their batch size (a plan re-running a `LIMIT … SKIP LOCKED` subquery); each batch is now chosen once in a `MATERIALIZED` CTE.
  - New revision `3d86e34029a5` (`app_auth.auth_requests`, written and not yet applied); settings `PEBBLE_AUTH_WORKER_ENABLED` and `PEBBLE_ENVIRONMENT`. `db:test` also requires Mailpit. No new dependency, no hosted resource.

## 2026-12-10 — T3 B3: migration applied locally, local acceptance run, documentation reconciled

B3 remains uncommitted on `t3/auth-foundation` and awaits review; draft PR #11 still ends at B2 (`d33e98c`). Full record: [B3 verification state](../architecture/architecture-transition-2026-12-08.md#b3-verification-state-2026-12-10).

- **Migration:** revision `3d86e34029a5` (parent `9dc99c11277d`) applied to `pebble-local` with `npm run db:migrate`. Not yet run in CI; no hosted database exists.
- **Acceptance groups:** A–E passed (254 tests). F then failed one of its 16 tests, because the Mailpit test needs the background worker that the shared test settings turn off. After that test was corrected, F–H passed (36). The total, 290, is not one run: A–E were not rerun after the correction, and no group has been rerun since the latest change to the integration suite's redaction hooks ([sequence](../architecture/architecture-transition-2026-12-08.md#b3-acceptance-sequence)).
- **Not yet run:** response-time parity over HTTP, and the full `npm run db:test` run (an earlier stall is undiagnosed). The database suite's failure output is not redacted yet ([handling test output](../../tests/README.md#handling-test-output)).
- **Documentation corrected:** stale T2 and T3 statuses; "not yet applied" and "planned" statements about B3; values still marked open although decided on 2026-12-09; the seventh `app_auth` table in the database design; `pebble_backend`'s `USAGE` on `public` (present since T1, omitted from §5.1); and the profile, which registration creates from M4, not T3.

## 2026-12-11 — T3 B3: generic refusal for unverified sign-ins

- **Decision changed ([§6.1](../architecture/architecture-transition-2026-12-08.md#61-accounts-credentials-and-profiles)):** the correct password of an unverified account now gets the same generic `401 invalid-credentials` as every other refused sign-in, instead of `403 email-not-verified`. Registering an address and then signing in with the same password revealed whether the address already had an account.
- Tests updated and added; not yet run. Like the rest of B3, uncommitted and awaiting review.

## 2026-12-27 — T3 B3: verify the email first, then create the password

- **Decision changed ([§6.1](../architecture/architecture-transition-2026-12-08.md#61-accounts-credentials-and-profiles)):** registration takes only an email address, and the account's first password is chosen through the emailed link. Before, someone could register another person's address with a password of their own, and the owner's click on the genuine link activated it (account pre-hijacking).
- **API:** `POST /v1/auth/registrations` accepts only `email`; `POST /v1/auth/email-verifications` takes the token and the new password; new `POST /v1/auth/email-verifications/check` says whether a link can be used (`204` or the generic `400`), consumes nothing and never returns the address.
- **Database:** new forward-only revision `7c1f0b9a52de` (parent `3d86e34029a5`) removes `password_hash` and its two checks from `app_auth.auth_requests`. **Not applied to any persistent database**; tested in private CI (next entry).
- **Behaviour:** registering a pending address again sends a new link; a reset that creates the first password sends no "password changed" notice; new verification email text.
- **O20 amended:** unverified accounts are still purged after seven days, but not while a verification link is live and unexpired.
- **Tests:** the database and integration tests for this change ran in private CI only (next entry). Like the rest of B3, uncommitted and awaiting review.

## 2026-12-27 — T3 B3: full suite passed in private CI

The B3 code and tests, with the generic refusal for unverified sign-ins (2026-12-11) and email-only registration (above), ran in a private copy of the repository with the same `ci.yml`. Its databases are ephemeral: nothing was applied to `pebble-local`, and no hosted database exists. Full record: [B3 verification state](../architecture/architecture-transition-2026-12-08.md#b3-verification-state-2026-12-10).

- **Before email-only registration** (run 52122887946): migrations from empty and stepwise to `3d86e34029a5`, and all 429 database and integration tests after each.
- **With email-only registration** (run 52126299588): the same to `7c1f0b9a52de`, and all 471 tests after each, the timing tests over real HTTP included.
- **Tests changed:** the comparison of refused sign-ins now compares Web with Web and Android with Android, and checks the CORS headers that differ between them. New `test_auth_migration_upgrade.py`: a waiting registration and a live verification link survive `7c1f0b9a52de`, and both registrations can be completed.
- **Still open:** B3 is uncommitted and awaiting review; the full suite and timing tests have not been run locally; a finding on the sign-in rate limits; B4. T3 is not ready for deployment.

## 2026-12-27 — T3: sign-in throttling and recovery design approved (H2, documentation only)

The product owner approved the design that will fix the finding on the sign-in and recovery rate limits (F2). **Approved design, not implemented:** no code, test or migration changed. **F2 stays open** until the design is implemented and validated, and Pebble is not ready for deployment. Full record: [section 6.10](../architecture/architecture-transition-2026-12-08.md#610-sign-in-throttling-and-account-recovery-h2); planned tables: [database design](../architecture/database-design.md#planned-changes-for-h2-approved-design-not-implemented).

- **Password budgets per rolling 24 hours:** 50 refused sign-ins from unknown clients, 50 from remembered devices combined and 20 wrong current passwords; also at most 20 successful password changes. Old-password counters are cleared only in the final transaction of a successful reset or first-time password creation. This deliberately departs from NIST SP 800-63B-4.
- **Remembered devices** select an attempt budget. They are never an authenticator.
- **Email:** a new request no longer cancels a live link; one resend per reset link; two reset emails per hour, then one every two hours after six in 24 hours, plus a reserve of four for remembered devices. At most 66 logical events and 45 possibly accepted handoffs per 24 hours, with password notices batched so that no event is dropped. Delivery cannot be guaranteed or counted.
- **Aliases:** Gmail plus-address and dot variations share recipient quotas. Accounts and stored addresses are never merged or changed, and other providers' addresses are not rewritten.
- **Ingress (O7, O9, N6):** Cloudflare in front of the API, with authenticated headers that are removed for every Worker request. **Unproven** until its staging tests pass, including tests with deployed Workers; WAF blocking alone is not accepted as proof.
- **Still open:** how never-verified alias accounts may use a mailbox's shared quota (settled in the next entry); and two separate release requirements, worker blocking and security event logging.

## 2026-12-27 — T3: quotas for shared mailboxes approved (H2, documentation only)

The product owner settled the open item on aliases and corrected the email backlog of the H2 design. **Approved design, not implemented;** F2 stays open and the ingress stays unproven. Full record: [section 6.10](../architecture/architecture-transition-2026-12-08.md#610-sign-in-throttling-and-account-recovery-h2).

- **Separate quotas for each mailbox:** recovery for verified accounts only (unchanged numbers), two canonical and two alias registration emails per 24 hours, and one account-exists notice. Alias registrations can no longer use up the recovery quota. The limit of 45 possibly accepted handoffs is unchanged.
- **Gmail:** only the exact form without dots or a plus tag has the protected quota. `gmail.com` and `googlemail.com` count as one mailbox. Workspace and other domains are not rewritten, and stored addresses never change.
- **Fair recovery:** verified accounts that share a mailbox take turns, and waiting requests are stored durably. There is no cap on accounts; the longest wait under constant requests is 120 minutes per account, less 20, so it has no upper limit as accounts are added. Anyone who can open the mailbox can add them, including users of a shared mailbox or someone with compromised access; this availability trade-off is accepted.
- **Security digest:** one per mailbox, with masked account identifiers, event kinds and times, and no tokens or links. Events are never discarded; retries continue after an alert at 72 hours.
- **Pending accounts:** a reset request sends the verification link, never a reset link.
- **Corrected:** 66 logical events is a conservative upper bound for one verified account, not a schedule shown to be reachable. The backlog limit is exactly eight waiting emails per mailbox (three recovery, one canonical and two alias registration, one account-exists, one digest), also after an outage; stored events and recovery turns are separate and not limited by it.

## 2026-12-27 — T3: failing tests for H2 recorded, last design gaps settled (documentation only)

Stage 1 of H2 is done, and the product owner settled the gaps found while reviewing the tests. **Approved design, not implemented;** F2 stays open, the ingress stays unproven and Pebble is not ready for deployment. Full record: [section 6.10](../architecture/architecture-transition-2026-12-08.md#610-sign-in-throttling-and-account-recovery-h2); planned tables: [database design](../architecture/database-design.md#planned-changes-for-h2-approved-design-not-implemented).

- **Stage 1 (tests only, private CI run 52152444393):** 42 new tests fail as expected, 5 controls pass, and all 471 existing database and integration tests pass. The stepwise migration and the second test pass were skipped because the first pass failed. The branch is deliberately red and must not be merged into the private `main`.
- **Links:** a valid, unexpired link keeps working from an IP address that has used up its invalid-link limit. Checking a link uses none of its 20 submissions an hour; each submission atomically reserves one. When submissions of one link race, one succeeds; the others get `400` and use a slot, but do not count as invalid links. A submission answered with `503` gets its slot back if the server can confirm that it was not processed; after a crash with an unknown outcome the slot stays used.
- **Digest cleanup:** deleting an email never deletes a security event. An `uncertain` or permanently failed digest is kept as a minimal record until seven days after its events have been reported or an operator has closed them. The record stops the same notification from being generated again, and closing an event never marks it as delivered. Only a new event or an operator's requeue starts a new digest, which takes all outstanding events that are not closed and supersedes the earlier digest.
- **Operator alerts:** Stage 2 stores a durable alert; Stage 6 delivers it. A stored alert is not a working alert, so digest delivery and its retry policy stay disabled in production until notification has been verified. This does not restrict Stage 2 work, private CI or staging tests. Delivery is off by default (`SECURITY_DIGEST_DELIVERY_ENABLED`); the new `staging` environment may turn it on. In staging, every outgoing email of any kind goes only to an allowlist of test recipients, and no credentials, keys or secrets are shared with production.
- **Remembered devices (Stage 4):** the server marks a stored request after checking the device token, and never trusts a client value. Android receives a new token and its issue number in a `200` JSON response; Web receives the cookie.
- **Stages:** IP limits for links and email requests are in Stage 2, those for sign-in in Stage 3. Application-side ingress verification is now Stage 7, before the staging proof (Stage 8).

## 2026-12-30 — T3 signed off locally; M4 foundation is next

- **T3:** signed off locally at `6994fbc` after a bounded review. Not pushed or merged. The database and integration suites still have to pass in CI on the merged candidate ([sign-off](../architecture/architecture-transition-2026-12-08.md#t3-local-sign-off-2026-12-30)).
- **H2** and the other known security findings are [release requirements](../architecture/architecture-transition-2026-12-08.md#release-requirements-carried-out-of-t3), not conditions for starting M4.
- **Order:** the M4 foundation (spaces and membership) follows T3 directly. T4–T6 are postponed until something depends on them.

## 2026-12-30 — M4 spaces and membership foundation implemented locally

On the local branch `feat/m4-spaces-foundation`. Not pushed; CI on PostgreSQL 17 with PgBouncer is still required.

- **Built:** profile created with the account; personal space opened after the user chooses a currency; family spaces with one Owner and Members; invitations (create, list, revoke, reissue, view, accept, decline) for the verified invited address; row-level security on every `app` table; audit entries for spaces and invitations.
- **Isolation tests:** database level (`backend/tests/database/test_space_isolation.py`) and API level (`backend/tests/integration/test_spaces_api.py`, `test_invitations.py`), plus one end-to-end journey (`test_spaces_end_to_end.py`).
- **Not built yet:** the function that lets members read the activity history (M5; entries are already written). Ownership transfer, removing or leaving, archiving and account deletion stay in M8; categories in M5.
- **Migration:** `b41c7d2e90fa` also gives every existing account a profile.
- **Space settings (added afterwards):** the Owner can rename a space and change its currency until its first financial record (`PATCH /v1/spaces/{space_id}`, migration `e2a96f4c81d7`). The database keeps the currency lock permanently. **Unverified until run on PostgreSQL in CI:** the migration, row-level security, trigger and concurrency tests.
- **Decided by the product owner (2026-12-30):** personal spaces may be renamed by their Owner. The first financial record is the first wallet (even with a zero opening balance), transaction, budget, savings goal or goal contribution; it locks the space's currency permanently. M5 and M6 must set the lock ([D2](../architecture/technical-decisions.md#d2-family-roles-approved), [`spaces`](../architecture/database-design.md#spaces)).
- **Expected currency, also decided 2026-12-30:** every creation of a monetary object in M5 and M6 must send the currency the client last displayed and is refused with `409 currency-changed` if the space's currency differs, also after the currency is locked. Documentation only; nothing is implemented yet ([D2](../architecture/technical-decisions.md#d2-family-roles-approved), [`spaces`](../architecture/database-design.md#spaces)).

## 2026-12-30 — M4 merged; M5 slice 1 (wallets and the currency gate) in draft PR #13

- **M4 merged:** pull request #12 was merged into `main` as `7642216` with a merge commit. Its CI run passed on PostgreSQL 17 with PgBouncer and Mailpit: both M4 migrations from an empty database and stepwise (head `e2a96f4c81d7`), and 549 database and integration tests after each.
- **M5 slice 1 is in draft pull request #13 (`feat/m5-wallets-foundation`), not merged.** CI passed on `02dec09`, its head on that day (run 52820100439, 2026-12-30): format, lint, strict types, the OpenAPI check and 831 unit tests; then on PostgreSQL 17 with PgBouncer and Mailpit all seven migrations from an empty database and stepwise (head `a9d4c3f17b62`), and 598 database and integration tests after each. The first run of the branch failed on one M4 test that compared the whole space response, which now carries `currency_locked`; the test was corrected in the second commit.
- **Built:** wallets with an opening balance and date (`GET` and `POST /v1/spaces/{space_id}/wallets`, `GET` and `PATCH /v1/spaces/{space_id}/wallets/{wallet_id}`); the currency gate `app.lock_space_currency`, which every monetary creation passes; `currency_locked` on every space response and on the wallet list; audit entries for creating and editing a wallet.
- **Currency gate:** `expected_primary_currency` is required. The gate locks the space row with `FOR NO KEY UPDATE`, refuses another currency with `409 currency-changed` (naming the current one) without writing anything, and sets `currency_locked_at` with the space's first wallet in the same transaction. It never changes the space `version`. A trigger refuses a wallet in a space whose currency is not locked, for every role.
- **Balances:** derived by `app.wallet_balances` and never stored. Until transactions exist, a balance is the opening balance. A negative balance is allowed and reported as the warning `negative_balance`.
- **Permissions (D2):** every member creates wallets; a Member renames the wallets they created; only the Owner changes an opening balance or its date, and edits any wallet. Enforced by the backend, row-level security and a trigger.
- **Decided while implementing, for review:** `opening_date` is sent by the client (the user's own date), stored as entered and corrected only by the Owner, like the opening balance. The server compares it with no clock, because it does not know the user's time zone; whether a future date is refused, and the open question about records dated before it, are undecided. Wallet names need not be unique. The list is ordered by creation and marks no default wallet (D13 keeps that choice on the device).
- **Currency precision (approved 2026-12-30):** `backend/app/currencies.py` is the one list of supported currencies and of the decimal places each has (ISO 4217: JPY none, EUR and USD two, KWD three). Every supported currency is listed explicitly and an unknown code has no default. An opening balance with more places than the space's currency is refused with `422`, on creation and on correction, and is never rounded. Places are counted by value (`10.50` is `10.5`). Transactions will use the same rule. Amounts are still stored as `NUMERIC(19,4)`; the database does not check the precision.
- **Not built yet:** archiving wallets, categories, transactions, transfers, contributions and the member-readable activity history.

## 2027-01-02 — M5 slice 1: one key sent to two spaces

- **Verified by reading the code:** the request fingerprint covers the path as well as the body (`request_hash` in `backend/app/idempotency.py`), and `create_wallet` passes the space as the path. The same body sent to another space is therefore a different request. The key constraint `wallets_client_request_key` is per creator, not per space, and the lookup by key is per creator too, so the later request finds the first wallet, sees another fingerprint and gets `409 idempotency-key-reuse`. Its transaction rolls back, and with it the currency lock it took on its own space. No change to the implementation was needed.
- **Tests added** to `backend/tests/integration/test_wallets_api.py`: the same key and body sent to two spaces of one creator, one after the other, at the same moment, and with the second request waiting while the first is uncommitted (committed, then rolled back). Exactly one wallet exists; the refused space keeps an unlocked currency and gains no audit entry; the refusal carries nothing of the other space's wallet.
- **Verified in CI:** run 53272358676 on `e8d69f0` passed. 831 unit tests passed (2 skipped). On PostgreSQL 17 with PgBouncer, 603 database and integration tests passed after the migrations from an empty database and again after the stepwise path: the 598 of the earlier run and the five new tests.
- **Still open:** a key whose first wallet is in a space the caller has since left. The lookup finds nothing readable and the request fails as a server error (`ReplayTargetUnavailable`), writing nothing. The answer is a product decision that has not been made.

## 2027-01-02 — Commit identifiers re-issued

- **What changed:** commit messages across the repository were corrected on 2027-01-02. Every commit from `06d79dd` onward on `main`, and every branch built on it, received a new identifier. File contents, authorship, dates and the order of commits are unchanged.
- **References updated:** commit identifiers quoted in this changelog, the backend README, the technical decisions and the architecture transition document now name the current commits.
- **CI records kept as recorded:** where an entry reports a CI run on a named commit of pull request #13 (`02dec09`, `e8d69f0`, `676d84d`), the identifier is the one the run was made on. Those runs tested the same contents as the current commits `245a1cd`, `cd09639` and `34c8f87`. Run numbers quoted for earlier merges likewise ran on the same contents under the earlier identifiers.

## 2027-01-02 — M5 slice 1 merged

- **Merged:** pull request #13 was merged into `main` as `6a869c7` with a merge commit. Wallets with opening balances, the currency gate and derived balances are now on `main`.
- **CI on `main` after the merge:** run 53294347120 passed. 831 unit tests passed (2 skipped). On PostgreSQL 17 with PgBouncer, all seven migrations applied from an empty database and stepwise (head `a9d4c3f17b62`), and 603 database and integration tests passed after each.
- **Next:** M5 slice 2 (categories, income and expense transactions, quick entry, recent transactions).

## 2027-01-02 — M5 slice 2 implemented (draft pull request #14, not merged)

- **Scope:** the [slice 2 specification](../architecture/m5-slice-2-decisions.md) (C1 to C56, T1 to T11) on branch `feat/m5-transactions`: sixteen predefined categories for every new and existing space, custom categories with rename and archive, income and expense creation, a creation receipt per transaction, and the recent transactions of a space.
- **Database:** migration `c7e1a4d95b38` adds `app.categories`, `app.transactions` and `app.transaction_receipts` with row-level security, the wallet-lock function `app.lock_wallet_for_record` (`SECURITY DEFINER`, executable by the runtime role only), and triggers for category writes, transaction writes and a wallet's opening date. `app.wallet_balances` is now the opening balance plus income minus expenses and remains the only source of a balance. Transactions and receipts can be inserted and read by the runtime role, never updated or deleted.
- **API:** `GET` and `POST /v1/spaces/{space_id}/categories`, `PATCH .../categories/{category_id}`, `POST .../categories/{category_id}/archive`, `GET` and `POST /v1/spaces/{space_id}/transactions`. A repeated creation returns the receipt of the first response, including the wallet balance as it was then. Wallet creation and correction now refuse a date after the latest date anywhere on Earth, and an opening date after the wallet's first transaction.
- **Verified in CI:** run 53299845085 on `5c8445a` passed. 941 unit tests passed (2 skipped). On PostgreSQL 17 with PgBouncer, all eight migrations applied from an empty database and stepwise, and 727 database and integration tests passed after each: the 603 of slice 1 and 124 new ones, including two-connection tests of the space and wallet locks, one key sent to two spaces, and the upgrade of a database that already holds spaces.
- **Behaviour to know:** a wallet must exist before a transaction, and the first wallet already locks the currency, so a transaction is never the record that locks it. The same key sent at one moment to a second space whose request names a wallet of the first is answered `422 unknown-wallet` until the first commits, and `409 idempotency-key-reuse` after; nothing is written in either case.
- **Still open, unchanged:** `ReplayTargetUnavailable` (a key whose first record is in a space the caller has left) stays a server error that writes nothing. Bringing wallet creation into line with C38, and the changes to older documents listed in section 14.4 of the specification, are not done.

## 2027-01-02 — M5 slice 2: one request key, two spaces (review of draft pull request #14)

- **Defect:** the specification requires that one key sent to two spaces of its creator gives one transaction and `409 idempotency-key-reuse` for the other request, also when both are sent at once ([section 14.2, item 7](../architecture/m5-slice-2-decisions.md#142-acceptance-criteria)). While the first request was still open, the second could not see its row and was answered by the checks of its own space: `422 unknown-wallet`, `409 currency-changed` or `409 space-archived`. Nothing was written, but the answer was the wrong one. The entry above described this as behaviour to know; it was a defect.
- **Reproduced** with two PostgreSQL connections in CI run 53313225137 on `11ecf2f`: 8 new tests failed, each reporting that the second request answered without waiting.
- **Correction** (`a7e375a`): a creation with a new key first takes a transaction-level advisory lock on (creator, key), then looks the key up again, and only then locks and checks its space. The lock order is key, space, wallet; every lock is still taken outside the savepoint (C39, C56). The lock decides nothing and stores nothing: authorisation, row-level security and the unique constraint on `(created_by, client_request_id)`, which stays the last safeguard (C53), are unchanged. One user's keys never delay another user's requests.
- **Not changed in the specification:** the decision record is kept as approved. The key lock is an addition to the order of C53, recorded here and in the code; it should be written into section 9 when the record is next revised by the product owner.
- **Tests added:** one request sent to two spaces one after the other, at once, waiting for a first request that commits, and waiting for one that rolls back, each for a second space with no wallet, with a wallet of its own, with another currency, and archived. Each checks that the second space keeps no transaction, receipt or audit entry and that an unlocked currency stays unlocked.
- **Verified in CI:** run 53314337077 on `a7e375a` passed. 942 unit tests passed (2 skipped); 744 database and integration tests passed after the single upgrade and 744 after the stepwise upgrade.
- **Review of the rest of the slice** against C1 to C56 and T1 to T11 (migration and backfill, category order and archiving, opening-date changes, precision, currency locking, receipts, row-level security, audit, balances) found no other contract violation. Three things are noted and left as they are, because changing them needs a decision the specification does not contain:
  - A category archived in the instant between a creation's check and its insert can still receive that one transaction. The specification defines no category lock (section 11 lists the locks).
  - Category creation and wallet creation look their key up in the same creator-wide way but take no key lock, so the same timing can give `409 category-name-taken` or a gate refusal instead of `409 idempotency-key-reuse`. Nothing is written in either case. The acceptance criteria require the key's answer for transactions only.
  - `ReplayTargetUnavailable` is unchanged and still undecided.

## 2027-01-02 — Android: first finance journey (draft pull request #15, not merged)

- **Decision (product owner):** start the Android client now, for the smallest journey the backend supports, instead of waiting for the M3 design phase. The order of the milestones is otherwise unchanged; the screens without an approved high-fidelity design are expected to change when M3 designs them.
- **Built** on branch `feat/android-finance-journey`, on top of slice 2: the Android project (`com.notreallyflash.pebble`, minimum SDK 26, Kotlin and Compose); sign in; the currency question for a new account; Home with total balance, each wallet's share and recent entries; Activity; Wallets; Add wallet; Add transaction for income and expense. Details and limits: [android/README.md](../../android/README.md).
- **API client:** generated from `backend/openapi.json` on every build, as the architecture requires, and not committed. The generator cannot express problem details with extension members as a class, so that one schema is mapped to a JSON object and the app reads refusals from the response body.
- **Design:** tokens, text styles, components and icons are those of the approved Figma page "Pebble — Visual Direction v2"; Home follows the approved Android pilot. Nothing was added to the design system. The pilot's month summary, Transfer action and Insights tab are left out because the backend has nothing for them yet. The approved logo is not installed.
- **Idempotency on the device:** one `client_request_id` per form for all its attempts; an entry is written to the device with its key before its request leaves and removed when the server has answered, so a retry after a lost answer or a restart cannot record it twice.
- **Verified in CI:** run 53304743785 on `a4e4bc9` passed. Build job: the debug app builds and 39 unit tests pass. Journey job: the app's HTTP client and view models ran one journey against the real backend on a disposable PostgreSQL 17 and PgBouncer stack (sign in, personal space, wallet, expense, income, a repeated request, a refused entry, the overview, sign out) and it passed.
- **Not verified:** the screens have not been run on a device or emulator. That remains to be done before the journey can be called working for a user.
- **CI:** a second workflow, `.github/workflows/android.yml`, on standard hosted runners with no cache, artifacts, secrets or emulator. It also runs when the backend changes, because the journey checks the app against the backend as it is.

## 2027-01-02 — Android: review of draft pull request #15

- **Corrected:**
  - Only a `4xx` answer is read as a refusal that wrote nothing. An answer that is neither a success nor a `4xx` (a `304` from a proxy, for example) was read as a refusal, which dropped the entry's request key; it now leaves the outcome unknown, like a `5xx`. Found by a new test.
  - An answer the API never gives (a redirect, a captive portal's page, a body that is not the documented one) is a failed server instead of an exception that ends the app.
  - An unsent entry and the last-used wallet now belong to one account. They survive a session the server ended, so the entry can still be sent under its key after signing in again; signing out, or another account signing in on the device, removes them. Before, an ended session removed an entry whose outcome was unknown.
  - A Keystore that fails while the token is stored leaves the token in memory for the running app instead of ending the sign-in with an exception.
- **The journey helper** (`infra/local/journey_server.py`) now starts only in GitHub Actions, only with `--disposable-database`, and only if the database holds no account. It adds no route and no setting, and serves the ordinary application on the loopback address. Unit tests cover the three conditions.
- **Android Lint** now runs in CI and fails the build on an error.
- **Verified in CI:** run 53316696994 on `843b0cb` passed. Build job: 51 unit tests passed and 1 was skipped (the journey, which runs in its own job); Lint reported 0 errors and 28 warnings (newer library versions available, two deliberate synchronous writes, one unused icon, no launcher icon because the approved logo is not installed). Journey job: passed against the backend with the request-key correction.
- **Still not verified:** the screens on a device or emulator. The computer had 3.2 GB of memory free, which is not enough to build the app or start the emulator and keep 2.5 GB free; what a run needs is listed in [android/README.md](../../android/README.md#verifying-on-a-device).
- **Known and left:** what is typed into a form and not yet sent is lost if the system ends the app in the background; dependency versions are pinned but there is no dependency lock or verification file; the Keystore store and the preference store run only on a device and have no test.

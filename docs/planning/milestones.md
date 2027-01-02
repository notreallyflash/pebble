# Project milestones

**This document is the canonical milestone reference for Pebble.** The unified, capability-based M1–M11 scheme was approved on 2026-12-06. The [roadmap](roadmap.md) and the [project board guide](github-project-board.md) refer to these IDs and do not keep their own numbering.

| ID | Milestone | Scope | Status |
|---|---|---|---|
| M1 | Product definition and discovery | Vision, requirements, assumptions, competitor landscape, user research | Drafted; Round 1 research completed |
| M2 | UX structure and low-fidelity flows | Information architecture, journeys and screen inventory updated for the approved rules and the Android-led platform scope. **Low-fidelity UX phase:** the five core flows F1–F5 (dashboard and space switching, quick-add, personally paid family expense, family invitations, family overview) as greyscale wireframes, with fields, interactions, validation, edge cases and data/API implications. No visual polish, final typography or full Figma design. Ends with the [UX review gate](../design/user-flows.md#ux-review-gate) | **Complete.** Approved by the product owner on 2026-12-07 after the final F1–F5 integration review ([M2 decision brief](../design/m2-ux-decision-brief.md#4-decision-record-and-next-step)); UX review gate passed 2026-12-07 |
| M3 | Design system and high-fidelity prototype | Design system from the existing Figma project and visual resources; high-fidelity prototype starting from the M2 flows. Android first; Web designs cover only the companion scope | Planned; after M5 and before M7. Not started |
| M4 | Backend and data foundation | **Preparation** (may run during M2): monorepo and CI scaffolding, local database and the migration pipeline, empty Android and Web projects, FastAPI skeleton (errors, idempotency contract, OpenAPI). **Revised 2026-12-08:** local PostgreSQL 17, PgBouncer and Mailpit (root `compose.yaml`), forward-only Alembic, pytest database tests and minimal CI (T1), SQLAlchemy skeleton with transaction-local identity (T2), and **first-party authentication** (accounts, email verification, sessions, password reset) — phases T1–T6 of the [transition plan](../architecture/architecture-transition-2026-12-08.md#12-phased-implementation-plan). *Superseded:* local Supabase with Supabase CLI SQL migrations, and Supabase JWT verification. No financial schema or financial endpoints. **Foundation** (after the UX review gate and T3): identity and space schema, memberships, invitations (shareable links, verified-email acceptance) and roles, RLS and backend authorisation, audit foundation, isolation tests | Preparation: A1 and A2 committed; A3 archived uncommitted; architecture pivot approved 2026-12-08; T1 (PR #9) and T2 (PR #10) accepted and merged 2026-12-09; T3 signed off locally 2026-12-30, not yet merged ([sign-off](../architecture/architecture-transition-2026-12-08.md#t3-local-sign-off-2026-12-30)); T4–T6 postponed. **Foundation** implemented on the local branch `feat/m4-spaces-foundation` (2026-12-30), including space renaming and currency changes; not merged, CI still required |
| M5 | Core finance workflows | Wallets, categories, transactions, transfers, contributions, personally paid expenses, derived balances, activity history, dashboard and family overview reads, recent categories for quick-add | In progress: slice 1 (wallets, opening balances, the currency gate, derived balances) is merged (PR #13, `6a869c7`). Slice 2 (categories, income and expense transactions, recent transactions) is in draft PR #14 and not merged. The rest is planned |
| M6 | Planning tools | One overall monthly budget per personal space; savings goals and goal contributions (personal spaces). Category-specific limits deferred. Backend and API work, alongside M3 | Planned |
| M7 | Client applications | **Android:** full MVP client. **Web:** focused companion ([PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp)). Both use the generated API clients and the M3 design. No feature parity assumed | Started early for Android, at the product owner's direction (2027-01-02): the first finance journey is in draft PR #15, built from the approved Visual Direction v2 tokens, components and Android pilot. The rest is planned and still follows M3 |
| M8 | Family collaboration | Family space creation, invitations and acceptance, basic membership roles, shared wallets, shared transactions with creator attribution, isolation of personal and shared records, family overview, membership and space lifecycle operations (Android; read-only overview and invitation acceptance on Web). Shared budgets and goals are deferred ([PRD section 12](../product/product-requirements.md#12-family-space-mvp-scope--decision)) | Planned |
| M9 | Insights and analytics | Reports and financial summaries (full on Android; spending summaries on Web) | Planned |
| M10 | Testing and deployment | Security, quality, release readiness | Planned |
| M11 | Portfolio case study | Research, decisions, process, outcome | Planned |

Platform work (Android, Web) is tracked with the project board's **Area** field rather than as separate milestones.

**Planned order (revised 2026-12-06):** M1 → M2 (with M4 preparation in parallel) → **UX review gate** → M4 foundation → M5 → M3 (with M6 in parallel) → M7 → M8 → M9 → M10 → M11. IDs identify milestones, not their order; see the [roadmap](roadmap.md) for target weeks.

## Milestones, roadmap phases and GitHub milestones

- **Milestones (this document)** define *what* is delivered and when it counts as complete.
- **[Roadmap](roadmap.md) phases** define *when* work is planned: target weeks, sequencing and exit conditions. Each phase delivers one milestone with the same number, but phases may overlap in time.
- **GitHub milestones and the GitHub Project** are the tracking tools. They should use the IDs and names above. **The live GitHub Project and any existing GitHub milestone assignments have not yet been updated** to this scheme; that migration is a separate, pending step.

## Definition of done

A milestone is complete when its scope and acceptance criteria are documented; relevant design/implementation artefacts exist; key flows and edge cases have been reviewed; known limitations are recorded; required tests pass; and documentation is updated.

## Previous numbering (superseded)

Kept for traceability while existing references and any GitHub milestones are migrated. Do not use these IDs for new work.

| Work | Former roadmap phase | Former milestones.md ID | Former project-board ID | Canonical ID |
|---|---|---|---|---|
| Product definition / discovery / research | 1 | M1 | M1 | M1 |
| UX structure and flows | 2 | M2 | M2 | M2 |
| Design system, wireframes | 3 | M3 | M3 | M3 |
| High-fidelity prototype | 3 | M4 | M3 | M3 |
| Backend and data foundation | 4 | M5 | M4 | M4 |
| Core finance (wallets, transactions, transfers) | 5 | — (within M6/M7) | M5 | M5 |
| Planning tools (budgets, goals) | 6 | — (within M6/M7) | M5 | M6 |
| Android application | 7 | M6 | — (Area field) | M7 |
| Web application | 7 | M7 | — (Area field) | M7 |
| Family collaboration | — (none) | M8 | M6 | M8 |
| Insights and analytics | 8 | M9 | M6 | M9 |
| Testing and deployment | 9 | M10 | M7 | M10 |
| Portfolio case study | 10 | M11 | M7 | M11 |

# Product and delivery roadmap

**Revised 2026-12-06; stack changed 2026-12-08** (see the [architecture transition record](../architecture/architecture-transition-2026-12-08.md); week targets are re-estimated after transition phase T3). About **27 weeks** as a planning baseline, not a committed deadline; re-estimate at the end of M4, once real implementation pace is known. Earlier baselines are recorded in the [changelog](changelog.md).

- The financial schema is not locked, and no financial endpoint is built, until the [UX review gate](../design/user-flows.md#ux-review-gate) at the end of M2 passes. M4 preparation runs alongside M2.
- M3 (high-fidelity design) runs after M5 and before M7, from the preserved [design resources](../design/design-resources.md). M2 wireframes are greyscale, so no competing visual style is created.

Phases are listed in planned order. Phase numbers keep their [milestone](milestones.md) IDs, so they are not in numeric order.

| Phase | Milestone | Target weeks | Work | Exit condition |
|---|---|---:|---|---|
| 1. Product definition | M1 | 1–2 | Problem framing, requirements, competitor review, user research | Product scope and assumptions documented |
| 2. UX structure and low-fidelity flows | M2 | 3–5 | IA, journeys and screen inventory; five core flows (F1–F5) as low-fidelity wireframes with fields, validation, edge cases and data/API implications | **UX review gate passed** (end of week 5) |
| 4a. Backend preparation | M4 | 4–5 (to re-estimate) | Monorepo and CI scaffolding, local database and migration pipeline, empty client projects, FastAPI skeleton and idempotency contract; no financial schema. **Revised 2026-12-08:** root `compose.yaml` (PostgreSQL 17, PgBouncer, Mailpit), forward-only Alembic, pytest database tests and minimal CI, SQLAlchemy, first-party authentication ([transition phases T1–T6](../architecture/architecture-transition-2026-12-08.md#12-phased-implementation-plan)) instead of local Supabase and Supabase JWTs. First-party authentication adds work not in the original estimate | CI green; a request authenticated with a first-party session reaches the API skeleton |
| 4b. Backend foundation | M4 | 6–9 (to re-estimate) | Identity and space schema, memberships, invitations, roles, RLS, audit foundation. Starts after transition phase T3 (first-party authentication) | Secure vertical slice works; isolation tests pass |
| 5. Core finance | M5 | 10–12 | Wallets, categories, transactions, transfers, contributions, personally paid expenses, derived balances, activity history, dashboard and overview reads | Reliable ledger workflows work through the API |
| 3. High-fidelity design | M3 | 13–15 | Design system and prototype from the [existing design resources](../design/design-resources.md) and the M2 flows; Android first, Web companion screens | Core Android prototype tested |
| 6. Planning tools | M6 | 13–14 | One overall monthly budget, savings goals and goal contributions (personal spaces): domain and API work | Budget and goal rules work through the API |
| 7a. Android client | M7 | 16–21 | Full Android MVP client using the M3 design and the generated API client | All Android MVP tasks work |
| 7b. Web companion | M7 | 19–22 | Web companion scope ([PRD section 14](../product/product-requirements.md#14-client-platform-scope-mvp)) | Web companion tasks work |
| 8. Family collaboration | M8 | 20–23 | Family overview, membership and space lifecycle operations, and family flows (Android; read-only overview and invitation acceptance on Web) | Shared-space workflows work, and personal records remain isolated from family members |
| 9. Insights | M9 | 23–24 | Analytics and reports (full on Android; spending summaries on Web) | Metric definitions validated |
| 10. Quality and launch | M10 | 25–26 | Security, testing, accessibility, deployment; legal and privacy-policy review of retention and deletion | Release checklist passes |
| 11. Case study | M11 | 27 | Document decisions, process, outcomes, and lessons | Portfolio case study published |

Phases describe *when* work is planned and may overlap; milestones describe *what* is delivered. GitHub milestones are the tracking tool, and their migration to this scheme is pending (see [milestones.md](milestones.md#milestones-roadmap-phases-and-github-milestones)).

## Sequencing notes

- Research should inform final screen and feature priorities.
- Define the data model and financial invariants before implementing balance-changing operations.
- Build vertical slices rather than completing every backend endpoint before either client can use them.
- The backend implements every approved capability, even where a client does not expose it yet.
- Android comes first in M3 and M7; the smaller Web companion starts once the Android client has proved the API.
- Family sharing and permissions deserve early technical validation because they affect the whole data model.

## Family collaboration (phase 8)

- Scope follows the approved MVP decision ([PRD section 12](../product/product-requirements.md#12-family-space-mvp-scope--decision)) and the approved domain rules. Shared budgets and shared savings goals are deferred until further validation and are not planned in this roadmap.
- The family data model, roles and RLS are built in phases 4b and 5. Phase 8 adds the family overview, lifecycle operations (ownership transfer, leaving, removal, archiving, deletion) and the family flows.

## Not planned in this roadmap

Post-MVP items are listed in the [PRD Should-have](../product/product-requirements.md#should-have--post-mvp). Bulk transaction entry and CSV import are not considered before M7 is complete.

## Research notes

- Phase 1 research: Round 1 was completed as an online questionnaire (10 responses). See [findings](../research/findings-round-1.md).
- Round 2 interviews with households are recommended to inform whether shared budgets and goals are added later. Round 2 is not yet scheduled.

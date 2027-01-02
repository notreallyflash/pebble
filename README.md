# Pebble

**A personal and shared financial management platform for individuals and families.**

Pebble helps people understand their money, build healthier financial habits, and manage personal and household finances in one place.

> Manage your money privately. Share only what matters.

## Product overview

Pebble is designed for individuals who want a clear view of their finances and households that want to coordinate selected expenses and goals—without giving up personal financial privacy.

Users have a private personal space and can create or join family spaces. Each space has its own financial records, and records are created directly in the selected space. In the first release, personal spaces have wallets, transactions, budgets and savings goals, and family spaces have shared wallets and transactions; shared budgets and goals are planned once validated. Switching spaces changes the financial context, and the active space should remain visible throughout the experience.

## Product principles

- **Private by default:** personal financial records are not exposed to family members.
- **Shared by choice:** family members collaborate only on records created in a shared space.
- **Manual-first:** users manage wallets and record transactions themselves in the initial release.
- **Clear and approachable:** make everyday financial activity easy to understand.
- **Reliable money handling:** transfers, balances, budgets, and savings follow explicit financial rules.
- **Android first:** Android is the full-featured app; Web is a focused companion. Both follow the same backend rules.

## Planned MVP capabilities

- Personal and family spaces, with personal and shared records kept isolated
- Quick transaction entry
- Manually managed wallets
- Income, expense, and transfer tracking
- Transaction history, search, and filters
- One overall monthly budget (personal spaces)
- Savings goals and contributions (personal spaces)
- Spending analytics and financial summaries
- Family invitations and basic membership roles
- Shared wallets and shared transactions with creator attribution
- Family expenses paid personally, without exposing personal wallets
- Family overview and shared activity history
- Cross-platform synchronisation: Android (full) and a Web companion ([platform scope](docs/product/product-requirements.md#14-client-platform-scope-mvp))

**Not in the initial scope:** direct bank integrations, payment initiation, lending, credit scoring, or investment execution. Shared budgets and savings goals, moving personal records into a family space, transfers between spaces, reimbursement or debt tracking, and friend-to-friend expense splitting are also outside the first release. See the [PRD](docs/product/product-requirements.md#3-non-goals-for-the-initial-release).

## Platforms and planned technology

| Area | Planned technology |
|---|---|
| Android | Kotlin, Jetpack Compose |
| Web | Vite, React, TypeScript |
| Backend | Python, FastAPI |
| Authentication | First-party, backend-managed (Argon2id passwords, server-side sessions) |
| Database | Neon PostgreSQL, SQLAlchemy 2.x, Alembic migrations |
| Email | Transactional email provider (selection pending), for verification and password reset |
| Hosting | Vercel (Web), Render (backend, subject to review) |
| Analytics | SQL, Pandas |
| API contract | OpenAPI |
| Product design | Figma |

Approved on 2026-12-08, replacing Supabase Auth, Supabase PostgreSQL, Supabase CLI migrations and Next.js; see the [architecture transition record](docs/architecture/architecture-transition-2026-12-08.md). **Transition phase T1 was accepted and merged on 2026-12-09 (PR #9):** the local PostgreSQL 17, PgBouncer and Mailpit stack, role bootstrap, the Alembic baseline, the pytest database suite and a minimal CI workflow ([T1 status](docs/architecture/architecture-transition-2026-12-08.md#t1-status-2026-12-08)). **Transition phase T2, the FastAPI backend foundation, was accepted and merged on 2026-12-09 (PR #10)** ([T2 status](docs/architecture/architecture-transition-2026-12-08.md#t2-status-2026-12-09)). **Transition phase T3, first-party authentication, is in progress:** the backend sign-in and session batches (B1, B2) are accepted, and registration, verification and password reset (B3) are implemented locally and awaiting review ([T3 status](docs/architecture/architecture-transition-2026-12-08.md#t3-status-2026-12-09)). Application tables, the Web and Android apps and all hosting are not implemented yet.

## Repository structure

```text
pebble/
├── README.md
├── docs/
│   ├── CONTRIBUTING.md
│   ├── product/
│   ├── research/
│   ├── design/
│   ├── architecture/
│   └── planning/
│       └── issues/
├── compose.yaml   # local PostgreSQL 17, PgBouncer, Mailpit (T1)
├── package.json   # root npm scripts (task runner)
├── infra/         # db/ (role bootstrap, pg_hba.conf), local/ (PgBouncer config, dbctl.py runner) (T1)
├── backend/       # Alembic (alembic.ini, migrations/) and tests/ (T1); FastAPI app/ and openapi.json (T2)
├── web/           # planned: Vite / React / TypeScript
├── android/       # Kotlin / Jetpack Compose: first finance journey (draft)
├── tests/         # cross-component tests, including isolation/ (structure only; suites planned)
└── supabase/      # retired (stage A2 local Supabase); removed in transition phase T4
```

Pebble is a single monorepo. From 2026-12-08, database changes are made only through forward-only Alembic migrations ([system architecture](docs/architecture/system-architecture.md#database-migrations)). The local stack, the Alembic baseline and the database suite were added in transition phase T1 (accepted); the backend foundation was added in T2 (accepted), authentication in T3 (in progress), and the Web and Android projects in T6 ([transition plan](docs/architecture/architecture-transition-2026-12-08.md#12-phased-implementation-plan)).

## Project documentation

### Product
- [Product vision](docs/product/product-vision.md)
- [Product requirements (PRD)](docs/product/product-requirements.md)
- [Provisional personas](docs/product/personas.md)
- [Competitor landscape](docs/product/competitor-analysis.md)
- [Core user journeys](docs/product/user-journeys.md)

### Research
- [Findings, round 1 (questionnaire)](docs/research/findings-round-1.md)
- [Research synthesis framework](docs/research/research-synthesis.md)
- [Interview guide](docs/research/interview-guide.md)
- [Interview notes template](docs/research/interview-notes-template.md)
- [Participant recruitment plan](docs/research/participant-recruitment.md)

### Design and UX
- [Information architecture](docs/design/information-architecture.md)
- [User flows](docs/design/user-flows.md)
- [Screen inventory](docs/design/screen-inventory.md)
- [Design system direction](docs/design/design-system.md)
- [Existing design resources (Figma)](docs/design/design-resources.md)

### Architecture
- [System architecture](docs/architecture/system-architecture.md)
- [Conceptual database design](docs/architecture/database-design.md)
- [Technical decisions](docs/architecture/technical-decisions.md) (D1–D15 approved; default category list proposed; refund handling deferred)
- [Architecture transition record, 2026-12-08](docs/architecture/architecture-transition-2026-12-08.md) (Neon, SQLAlchemy, Alembic, first-party authentication, Vite + React)

### Planning and contribution
- [Roadmap](docs/planning/roadmap.md)
- [Milestones](docs/planning/milestones.md)
- [GitHub project board setup](docs/planning/github-project-board.md)
- [Issue drafts](docs/planning/issues/)
- [Changelog](docs/planning/changelog.md)
- [Contribution guidelines](docs/CONTRIBUTING.md)

## Current status

**Product definition (M1) drafted; UX structure and low-fidelity flows (M2) complete, approved on 2026-12-07 with the UX review gate passed; M4 backend and data foundation preparation in progress.** See [milestones](docs/planning/milestones.md) for the planned order.

The product vision, working PRD, personas, journeys, information architecture, design direction, approved architecture and technical decisions, and roadmap are documented.

**Initial user research completed (Round 1).** An exploratory online questionnaire received 10 responses, mostly from students. Key directional findings:
- The time needed to record transactions, and forgetting to record them, are the leading barriers to tracking. Quick transaction entry is now a high-priority requirement.
- Reported sharing was mostly informal cost-splitting with friends, not household finance.
- Demand for shared household spaces is still untested.

See [Findings, round 1](docs/research/findings-round-1.md).

Decisions to date (family-space scope, milestones, domain rules, technical foundation and the Android-led development strategy) are recorded in the [PRD](docs/product/product-requirements.md), [technical decisions](docs/architecture/technical-decisions.md) and [changelog](docs/planning/changelog.md). M2 was approved on 2026-12-07 after the final review of the five integrated core flows, which passed the [UX review gate](docs/design/user-flows.md#ux-review-gate). On 2026-12-08 the technology stack was changed to Neon PostgreSQL, SQLAlchemy, Alembic, first-party authentication and a Vite + React Web companion; domain rules are unchanged. Next steps: the remaining [transition phases](docs/architecture/architecture-transition-2026-12-08.md#12-phased-implementation-plan) (the rest of authentication, Supabase retirement, CI expansion, client scaffolds), then the M4 identity and space foundation; financial schema and endpoints follow in M5. High-fidelity design (M3) follows core finance (M5) and comes before the client applications (M7), using the approved [rollout plan](docs/design/visual-direction-v2-rollout-plan.md). A second research round with couples and households is recommended.

Planning documents contain hypotheses and proposed decisions. Where research evidence exists it is labelled; everything else remains an assumption to be revised as evidence is collected.

## Contributing

See [CONTRIBUTING.md](docs/CONTRIBUTING.md) for project conventions. Keep financial logic, privacy, permissions, and data-model decisions documented. Never commit API keys, database credentials, personal financial data, or real user records. Raw research exports and identifiable participant data are kept outside the repository; only anonymised, aggregate findings are committed.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).

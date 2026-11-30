# Pebble

**A personal and shared financial management platform for individuals and families.**

Pebble helps people understand their money, build healthier financial habits, and manage personal and household finances in one place.

> Manage your money privately. Share only what matters.

## Product overview

Pebble is designed for individuals who want a clear view of their finances and households that want to coordinate selected expenses and goals—without giving up personal financial privacy.

Users have a private personal space and can create or join family spaces. Each space has its own wallets, transactions, budgets, and savings goals. Switching spaces changes the financial context, and the active space should remain visible throughout the experience.

## Product principles

- **Private by default:** personal financial records are not exposed to family members.
- **Shared by choice:** family members collaborate only on records created in a shared space.
- **Manual-first:** users manage wallets and record transactions themselves in the initial release.
- **Clear and approachable:** make everyday financial activity easy to understand.
- **Reliable money handling:** transfers, balances, budgets, and savings follow explicit financial rules.
- **Cross-platform:** core workflows are planned for Android and Web.

## Planned MVP capabilities

- Personal and family spaces
- Manually managed wallets
- Income, expense, and transfer tracking
- Transaction history, search, and filters
- Budgets and category limits
- Savings goals and contributions
- Spending analytics and financial summaries
- Family invitations and basic membership roles
- Cross-platform synchronisation

**Not in the initial scope:** direct bank integrations, payment initiation, lending, credit scoring, or investment execution.

## Platforms and planned technology

| Area | Planned technology |
|---|---|
| Android | Kotlin, Jetpack Compose |
| Web | Next.js, TypeScript |
| Backend | Python, FastAPI |
| Authentication | Supabase Auth |
| Database | Supabase PostgreSQL |
| Analytics | SQL, Pandas |
| API contract | OpenAPI |
| Product design | Figma |

These are current architecture choices and may evolve as they are validated.

## Repository structure

```text
pebble/
├── README.md
└── docs/
    ├── CONTRIBUTING.md
    ├── product/
    ├── design/
    ├── architecture/
    └── planning/
```

Application source directories will be introduced when implementation begins. This repository is currently in the **product definition and UX planning** stage.

## Project documentation

### Product
- [Product vision](docs/product/product-vision.md)
- [Product requirements (PRD)](docs/product/product-requirements.md)
- [Provisional personas](docs/product/personas.md)
- [Competitor landscape](docs/product/competitor-analysis.md)
- [Core user journeys](docs/product/user-journeys.md)

### Design and UX
- [Information architecture](docs/design/information-architecture.md)
- [User flows](docs/design/user-flows.md)
- [Screen inventory](docs/design/screen-inventory.md)
- [Design system direction](docs/design/design-system.md)

### Architecture
- [System architecture](docs/architecture/system-architecture.md)
- [Conceptual database design](docs/architecture/database-design.md)

### Planning and contribution
- [Roadmap](docs/planning/roadmap.md)
- [Milestones](docs/planning/milestones.md)
- [Changelog](docs/planning/changelog.md)
- [Contribution guidelines](docs/CONTRIBUTING.md)

## Current status

**Phase 1 — Product definition and UX planning**

The initial product vision, working PRD, provisional personas, journeys, information architecture, design direction, architecture proposal, and roadmap are documented. The next step is to validate assumptions with users, refine the scope, and move into wireframes and prototyping.

Planning documents contain hypotheses and proposed decisions, not validated research findings. They will be revised as evidence is collected.

## Contributing

See [CONTRIBUTING.md](docs/CONTRIBUTING.md) for project conventions. Keep financial logic, privacy, permissions, and data-model decisions documented. Never commit API keys, service-role keys, personal financial data, or real user records.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).

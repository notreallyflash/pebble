# Product and delivery roadmap

The following is a proposed 16-week sequence. It is a planning baseline, not a committed deadline. Adjust it after research, scope review, and technical validation.

| Phase | Target weeks | Work | Exit condition |
|---|---:|---|---|
| 1. Product definition | 1–2 | Problem framing, requirements, competitor review, interviews | Product scope and assumptions documented |
| 2. UX structure | 3–4 | Information architecture, journeys, flows, screen inventory | Core flows reviewed |
| 3. Design | 5–6 | Design system, wireframes, high-fidelity prototype | Core prototype tested |
| 4. Backend foundation | 7–8 | Auth, spaces, memberships, database, API foundations | Secure vertical slice works |
| 5. Core finance | 9–10 | Wallets, transactions, transfers, balances | Reliable ledger workflows work |
| 6. Planning tools | 11–12 | Budgets and savings goals | Budget and goal flows work |
| 7. Client applications | 9–13 | Android and Web integration in parallel with API development | Main tasks work on both platforms |
| 8. Insights | 14 | Analytics and reports | Metric definitions validated |
| 9. Quality and launch | 15 | Security, testing, accessibility, deployment | Release checklist passes |
| 10. Case study | 16 | Document decisions, process, outcomes, and lessons | Portfolio case study published |

## Sequencing notes

- Research should inform final screen and feature priorities.
- Define the data model and financial invariants before implementing balance-changing operations.
- Build vertical slices rather than completing every backend endpoint before either client can use them.
- Keep Android and Web behaviour consistent through shared backend rules.
- Family sharing and permissions deserve early technical validation because they affect the whole data model.

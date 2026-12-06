# Product vision

## Vision

Make everyday money management clearer and more collaborative, without sacrificing personal financial privacy.

## Product statement

Pebble is a personal and shared financial management platform that helps individuals and families understand their money, build better financial habits, and work toward financial goals together.

## Who it serves

- Individuals who want a practical view of income, spending, wallets, budgets, and savings.
- Households that want to coordinate selected expenses and goals.
- People who need personal and shared financial contexts without mixing the two.

## Core experience

A user has a private personal space and may also create or join one or more family spaces. The user switches between spaces when working with finances. Every screen that creates or displays financial records should make the active space clear.

## Product principles

1. **Private by default:** personal records remain private. Information becomes shared only when a user deliberately creates it in a shared space. In the first release, existing personal records cannot be moved into a shared space; any future migration or sharing capability is a deferred consideration ([PRD](product-requirements.md#deferred-considerations)).
2. **Clear context:** show the active space prominently to reduce accidental entries in the wrong space.
3. **User-controlled accounts:** users add and manage wallets manually in the first release.
4. **Understandable insights:** analytics should answer practical questions, not overwhelm users with charts.
5. **Reliable money handling:** balances, transfers, and summaries must follow explicit financial rules.
6. **Mobile first, accessible on the web:** Android is the full-featured app; a focused Web companion covers everyday review, personal income and expense entry, and spending summaries ([PRD section 14](product-requirements.md#14-client-platform-scope-mvp)). Both follow the same financial rules.

## Initial positioning

A friendly finance companion for managing your own money and the household finances you choose to share.

## Assumptions to validate

- People value one app that supports both private and shared financial management.
- Manual-first wallet tracking can be convenient enough for an initial release.
- Clear, simple insights are more useful for decisions than a highly complex reporting interface.
- Users understand the distinction between personal spaces and shared family spaces.

These are hypotheses, not established market facts. Validate them through interviews and usability testing.

### Research status

Status after [Round 1](../research/findings-round-1.md#6-hypothesis-evaluation) (10 questionnaire responses, exploratory). Hypothesis IDs refer to the [interview guide](../research/interview-guide.md).

| Assumption | Related hypothesis | Round 1 status |
|---|---|---|
| One app for both private and shared financial management is valued | H3 | Inconclusive; further research needed. No household participants; concept reactions mixed |
| Manual-first tracking can be convenient enough | H2 | Supported by current evidence, in H2's conditional form: entry time and forgetting are the leading barriers, so convenience depends on very fast entry |
| Clear, simple insights are more useful than complex reporting | H5 | Inconclusive; not directly tested |
| Users understand the distinction between personal and shared spaces | — (not covered by H1–H5) | Not yet tested; needs usability testing with a prototype |

**Decisions recorded 2026-12-06:**
- Principle 1 and the PRD privacy rule now agree: records are created directly in the selected space and are not moved between spaces in the first release.
- The first release includes a minimal family-space slice (shared wallets and transactions). Shared budgets and goals remain part of the vision but are deferred until further validation. See the [PRD, section 12](product-requirements.md#12-family-space-mvp-scope--decision).

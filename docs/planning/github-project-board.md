# GitHub project board setup

**Current state:** the GitHub Project and the initial six GitHub issues already exist. This guide records how the board is organised; it does not change the live Project or its issues.

## Board configuration (reference)
The board was set up as follows. Use these steps only if the board ever needs to be recreated.
1. Open https://github.com/notreallyflash/pebble.
2. Open the **Projects** tab and select **New project**.
3. Choose a **Board** view and name it **Pebble Development**.
4. Add the Pebble repository as the project's source.

## Recommended status columns
- Backlog
- Ready
- In progress
- In review
- Done

## Recommended fields
- Priority: P0 / P1 / P2
- Area: Product / Research / UX / Design / Backend / Android / Web / QA
- Phase: Discovery / UX / Design / Engineering / Launch

## Milestones

GitHub milestones use the canonical M1–M11 IDs and names defined in [milestones.md](milestones.md). For convenience, the current names are:

- M1 — Product definition and discovery
- M2 — UX structure and low-fidelity flows
- M3 — Design system and high-fidelity prototype
- M4 — Backend and data foundation
- M5 — Core finance workflows
- M6 — Planning tools
- M7 — Client applications
- M8 — Family collaboration
- M9 — Insights and analytics
- M10 — Testing and deployment
- M11 — Portfolio case study

Scope, status and order are kept only in milestones.md; if this list and milestones.md ever differ, milestones.md wins. Track Android and Web work with the **Area** field, not with separate milestones.

The board's **Phase** field (Discovery / UX / Design / Engineering / Launch) is a coarse grouping for filtering. It is not the same as the [roadmap](roadmap.md) phases.

> **Migration pending:** the live GitHub Project and any existing GitHub milestone assignments have **not** been changed to this scheme yet. Earlier guidance listed seven board milestones (M1–M7); the [superseded-numbering table](milestones.md#previous-numbering-superseded) maps them to the canonical IDs for when the migration is carried out.

## Existing issues and their Markdown drafts
The initial six GitHub issues **already exist**. Do not create them again from the drafts.

The Markdown files in [`docs/planning/issues/`](issues/) are documentation and reference sources for those existing issues. Since the issues were created, the drafts have been updated in this repository (for example, [01](issues/01-user-research.md) now records the completed Round 1 questionnaire, and [04](issues/04-core-user-flows.md) and [06](issues/06-core-wireframes.md) cover the five core flows). They may therefore differ from the live issue text.

Before creating any new issue:
1. Compare the drafts with the existing GitHub issues and reconcile any differences (update the live issue or the draft, as appropriate).
2. Check that the new work is not already covered by an existing issue.
3. Only then create new issues, add them to the board with status **Backlog**, and move only the immediate next task to **Ready**.

## Suggested labels
- `product`
- `research`
- `ux`
- `design`
- `backend`
- `android`
- `web`
- `documentation`
- `priority:high`
- `priority:medium`

Keep the first board focused. Add engineering tasks when product and design decisions are ready rather than filling the board with speculative implementation work.

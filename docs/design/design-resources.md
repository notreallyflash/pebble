# Existing design resources

**Purpose:** preserve the existing Pebble design sources and brand direction while detailed Figma design is postponed. Nothing here is a redesign; this document only records what exists so the dedicated design phase can resume from it.

**Status (2026-12-06):** detailed Figma design and visual implementation are postponed by product-owner direction. The original Figma project remains the design source of truth and must not be discarded or replaced. Client implementation (M7) starts after the design phase (M3), which now follows core finance (M5); see the [roadmap](../planning/roadmap.md). Until then, no competing visual style is created: the M2 low-fidelity wireframes are greyscale and use no brand styling ([wireframe rules](user-flows.md#low-fidelity-wireframe-rules)).

## Figma source

| Resource | Location | Verified |
|---|---|---|
| Pebble Figma design file | [Pebble – your complete finance ecosystem](https://www.figma.com/design/FQiqgxgS54b5FWyqdNRYPU/Pebble---your-complete-finance-ecosystem?node-id=0-1) | Link and file name confirmed from the project owner's published portfolio. File contents not reviewed in this repository. |

The same Figma file key also appears under an earlier file name, "Budget-Tracking-App", which indicates the file was renamed. Use the link above.

The file's sharing permissions are managed in Figma, and this repository does not change them. Check them before sharing the link more widely.

## Moodboard

The existing Pebble moodboard is referenced by [design system direction](design-system.md) and [issue draft 05](../planning/issues/05-design-system-audit.md) as the starting point for tokens. Its location is **not yet recorded**:

- **To confirm:** whether the moodboard is a page inside the Figma file above, or a separate file.
- A local Figma export named `Moodboard.fig` (dated 2024-11-05) exists outside the repository. Its metadata does not identify the project, so it is **unconfirmed** as the Pebble moodboard.
- Binary design files must not be committed to this repository. Link to them instead.

## Brand colour palette (existing)

Recorded in the [design system direction](design-system.md#brand-colours) and [issue draft 05](../planning/issues/05-design-system-audit.md) as the starting palette from the existing moodboard:

| Token | Hex |
|---|---|
| Pebble Gold | `#FFB743` |
| Soft Blue | `#8FABFF` |
| Blue | `#2F88FF` |
| Charcoal | `#1E1E1E` |

The supporting neutrals, typography (Inter as a candidate) and spacing values in [design-system.md](design-system.md) are labelled *proposed*. They are not established brand decisions and remain to be reviewed against the Figma source.

## Design-system and UX references in this repository

| Document | Content |
|---|---|
| [Design system direction](design-system.md) | Brand colours, proposed neutrals, typography, spacing, design principles |
| [Information architecture](information-architecture.md) | Navigation and information hierarchy for Android (full) and the Web companion |
| [User flows](user-flows.md) | Five core flows (F1–F5) and the UX review gate |
| [Screen inventory](screen-inventory.md) | Planned screens P01–P22, platform scope, and low- and high-fidelity priorities |
| [Issue draft 05](../planning/issues/05-design-system-audit.md) | Moodboard audit and design-token definition |
| [Issue draft 06](../planning/issues/06-core-wireframes.md) | Low-fidelity wireframes for the five core flows |

## When the design phase resumes

1. Review the Figma file and moodboard against [design-system.md](design-system.md) (issue draft 05).
2. Record any deliberate change to the brand direction in design-system.md with its rationale.
3. Replace interim client styling with the agreed tokens and components.

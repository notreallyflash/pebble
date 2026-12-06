# Design system direction

**Status:** Proposed starting point. Use the existing Pebble moodboard and screens as the source of truth where available; this document extends that work rather than replacing it.

## Brand colours

| Token | Hex | Intended use |
|---|---|---|
| Pebble Gold | `#FFB743` | Warm accent, highlights |
| Soft Blue | `#8FABFF` | Secondary accent |
| Blue | `#2F88FF` | Primary action and interactive emphasis |
| Charcoal | `#1E1E1E` | Primary text / dark surfaces |

## Proposed supporting neutrals

| Token | Hex | Intended use |
|---|---|---|
| Canvas | `#F7F7F4` | App background |
| Surface | `#FFFFFF` | Cards and input surfaces |
| Border | `#E9EAE6` | Dividers and outlines |
| Muted text | `#6B706B` | Secondary text |

Check contrast for all foreground/background combinations before implementation. Colour must not be the only way to convey financial status.

## Typography

- Inter as the initial typeface candidate.
- Semibold for section headings.
- Regular for body copy.
- Medium for balances and key numeric values.
- Use tabular numerals for financial amounts where supported.

## Layout and components

Proposed starting values:
- 4 px spacing base.
- 16 px standard card radius.
- 20 px large-card radius.
- 10 px input radius.
- 12 px button radius.
- 20 px horizontal padding on Android.
- 32 px content padding on wider Web layouts.
- 14–16 px body text; tune hierarchy through prototypes.

## Design principles

- Calm and friendly, not overly playful.
- Strong visual hierarchy for balances and transaction amounts.
- Distinguish income, expense, and transfers with more than colour alone.
- Keep the active space visible.
- Use consistent empty states and clear transaction feedback.
- Avoid dashboard overload; prioritise the next useful action.

## Existing design assets

The original Pebble moodboard and earlier screens should be reviewed before finalising tokens. Record deliberate changes here with rationale and update the Figma library accordingly.

The Figma source file, moodboard status and brand references are recorded in [Existing design resources](design-resources.md).

# Frontend

Frontend code should be organized around product areas, tested through user-visible
behavior, and verified visually when the change affects UI.

## Product-Area Modules

Substantial UI should live in product-area modules, not only type-based folders.

Good shape:

```text
src/
  exercises/
    index.ts
    models.ts
    queries.ts
    exercise-row.tsx
    exercise-row.test.tsx
  components/
    layout/
  routes/
```

Routes compose product-area modules. Product-area modules expose a small `index.ts`
interface and keep internal components, hooks, and helpers private unless another
module genuinely needs them.

Keep generic layout, navigation, and reusable primitives in shared component areas. Do
not move code to a shared package until a second real consumer exists.

## React Conventions

Prefer:

- named `export function` components
- explicit exported types
- stable callback refs for DOM-dependent behavior
- StrictMode-safe effects
- hooks before derived state, handlers, then render
- accessible names for icon buttons and custom controls

Avoid:

- component files that also own unrelated hooks, data access, and formatting
- broad `utils.ts` files
- hidden focus traps or keyboard-only dead ends
- tests that reach into implementation details instead of roles and labels

## Accessibility

Interactive overlays should handle:

- focus entry
- focus trap when modal
- keyboard navigation
- Escape or equivalent close behavior
- focus restoration
- accessible names and roles

Use semantic elements first. Use `<button>` for clickable controls, including overlay
backdrops when they are interactive.

## Visual QA

When a change affects UI, inspect it before claiming completion.

Check at least:

- mobile width around 375px
- tablet width around 768px when relevant
- desktop width around 1280px or wider

Look for text overflow, overlapping controls, broken focus states, inaccessible color
contrast, layout jumps, and empty states.

## Testing

Test interactive behavior with the same surface a user has:

- roles
- labels
- text
- keyboard and pointer interactions
- visible state changes

Skip pure styling tests unless the styling expresses behavior. Use visual review or
visual regression tooling for appearance-heavy changes.

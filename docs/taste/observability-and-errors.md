# Observability And Errors

Errors and logs should help a maintainer understand what happened without exposing
private data or forcing them to reconstruct context from scattered strings.

## Error Handling

Prefer structured errors with stable codes.

Common codes:

- `AUTH_REQUIRED`
- `FORBIDDEN`
- `NOT_FOUND`
- `INVALID_INPUT`
- `CONFLICT`
- `RATE_LIMITED`
- `INTERNAL`

Use project-specific codes when the domain needs them, but keep them stable once clients,
tests, or workflows depend on them.

## Rules

- Fail fast when an operation cannot safely continue.
- Validate business rules beyond type checks.
- Return or throw structured errors, not ambiguous booleans or unstructured strings.
- Never expose stack traces, credentials, tokens, raw request bodies, or internal URLs to
  users.
- Preserve the original error in server-side logs when it is safe to do so.

External API actions should catch provider failures and rethrow project-shaped errors
with safe context.

## Logging

Prefer wide events: one structured event per meaningful function invocation or workflow
step.

Each wide event should include:

- timestamp
- service or runtime
- version or commit when available
- function, command, workflow, or mutation name
- duration
- outcome
- safe domain identifiers
- relevant counts or decision flags
- error type and safe message on failure

Use high-cardinality fields such as user IDs, work item IDs, workout IDs, track IDs, or
run IDs when those are safe to log. These make debugging specific failures possible.

## Levels

Keep levels simple:

- `info` for normal completed events
- `error` for caught failures

Avoid sprinkling `console.log`, `debug`, or `warn` through implementation code. If a
project needs more levels, document when each level is actionable.

## Sensitive Data

Never log:

- tokens
- session IDs
- passwords
- secrets
- full request or response bodies
- private free-text user input unless explicitly approved
- personally identifying details beyond stable internal IDs

When in doubt, log shape, count, status, and ID references instead of payload content.

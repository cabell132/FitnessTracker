# Quality Gates

Mechanically checkable standards belong in scripts, hooks, CI, or deterministic
guardrails. Prose should explain why the gates exist and when to run them.

## Default Strategy

Run the narrowest complete gate that covers the risk of the change.

- File-scoped hooks should handle formatting, linting, import order, and obvious secret
  or merge-conflict checks.
- Area gates should run type checks, unit tests, architecture checks, and focused test
  suites for touched domains.
- Full-suite gates should run when a change crosses ownership boundaries or touches
  shared runtime assumptions.

Do not use a full slow suite as a substitute for knowing which risk the change creates.
Do use the full suite when the change genuinely affects cross-stack behavior.

## Required Command Shape

Each repo should expose a small set of memorable commands:

```bash
check
test
typecheck
format:check
quality:audit
```

The exact package-manager spelling can vary by repo:

- `npm run check`
- `bun run check`
- `uv run poe check`
- `make test-all`

Agents should prefer documented commands over inventing ad hoc tool invocations.

## Deterministic Invariants

Important deterministic invariants need a project-native command, not only
agent-runtime or PI hook code. Hooks are fast feedback in the editing loop; they are
product-specific and may not run on every path.

Expose one repo-owned command in Poe, package scripts, Make, or an equivalent local
entry point. Run that command in local validation and CI. Hooks should call that command,
or a thin wrapper around the same implementation, instead of duplicating the logic.

If a repo already has cohesive project ratchets, it may register one aggregate guardrail
command in `.taste/local-state.json` so `taste guardrails check` remains convenient. Do
not mirror every formatter, unit test, typecheck, or normal quality gate into local Taste
state. Keep ordinary gates in Poe/package scripts and CI; keep centrally managed module
files tracked by `.taste/managed-files.json`.

## Change Matrix

Every mature repo should document a change matrix:

- docs-only
- frontend-only
- backend-only
- shared package or type contract
- data model or migration
- infrastructure, hooks, scripts, or CI
- cross-stack workflow

For each area, name the hook-backed gates and the manual verification expected for
higher-risk changes.

## Degraded Evidence

Skipped evidence is not clean evidence.

If Git metadata, coverage data, generated files, credentials, test services, or external
systems are unavailable, the gate should report degraded evidence explicitly. A skipped
audit must not be summarized as zero findings.

## No Papering Over Failures

Do not loosen, delete, suppress, or wrap checks in `|| true` just to make a branch pass.
If a check is noisy, fix the underlying issue or record a local decision to make the gate
advisory instead of blocking.

## CI

CI should run deterministic checks that are stable enough to block merges. Expensive,
flaky, credential-heavy, or judgement-based checks can remain manual or advisory until
they are reliable.

Keep CI aligned with local commands so agents can reproduce failures before pushing.

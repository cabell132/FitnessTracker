# Taste Documents

These documents are the canonical judgement layer for Cameron's reusable project
defaults. They describe what good work should look like when a formatter, linter,
type checker, hook, or CI job cannot decide.

They were synthesized from the local project examples sampled on 2026-07-03:

- `TuneTrove-App`
- `Rekordbox`
- `FundamentalsWorkoutHub`
- `FitnessTracker`
- `sandcastle-kit`

## How To Use These Docs

Read only the documents relevant to the change:

- [`agent-workflow.md`](agent-workflow.md) for agent behavior and verification habits
- [`domain-docs.md`](domain-docs.md) for project language, ADRs, and agent navigation docs
- [`file-naming.md`](file-naming.md) for directory, code-file, and repository-file naming
- [`architecture.md`](architecture.md) for module shape, ownership, and source layout
- [`testing.md`](testing.md) for test design and test tier decisions
- [`quality-gates.md`](quality-gates.md) for local validation and CI expectations
- [`code-health.md`](code-health.md) for technical debt ratchets and health evidence
- [`git-workflow.md`](git-workflow.md) for branches, commits, and PRs
- [`observability-and-errors.md`](observability-and-errors.md) for structured errors and logs
- [`frontend.md`](frontend.md) for React, accessibility, and visual QA

## Canonical Vs Projected

In `coding-tastes`, this directory is the source of truth. When installed into a target
repo as `docs/taste/`, it is a managed copy of that source, not a place for
project-specific rules. Agent-specific surfaces should be managed projections of these
documents, not separate hand-maintained standards. Today those projections are installed
by modules such as `taste-docs`, `universal`, and `skills`; broader export generators are
future work.

Good current or future projection targets include:

- `docs/taste/*` managed copies in target repos
- root `AGENTS.md`
- local agent skills
- `docs/standards/*` in target repos
- Claude, Codex, or CommandCode-specific instruction files

Project-specific rules still belong in the target repo. For example, a reusable taste
document can say to use architecture ratchets, but the target repo owns its actual import
boundaries, legacy budgets, source module map, and validation commands.

## Placement Rule

Use this split when deciding where a preference belongs:

```text
taste = judgement about what good looks like
modules = deterministic files, tools, scripts, hooks, and config
projections = managed or generated agent-specific views of the canonical taste
target repo docs = local domain language, ADRs, policies, and exceptions
```

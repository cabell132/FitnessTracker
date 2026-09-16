# Testing

Tests should prove behavior through the same interface callers use. They should make the
code easier to change, not freeze implementation details.

## Default

Use the repo's existing runner, naming pattern, and test layout unless there is a clear
reason to change them.

Prefer:

- one behavior per test
- specific assertions over snapshots
- realistic but small fixtures
- public module interfaces over private helper calls
- dependency injection, fakes, or adapters at true external boundaries

Avoid:

- tests that only import code for coverage
- broad mocks of internals
- sleeping, polling, or wall-clock timing in unit tests
- order-dependent tests
- bulk-written tests that encode imagined behavior

## Vertical-Slice TDD

For new behavior, use one-test-at-a-time TDD when practical:

```text
PLAN -> RED -> GREEN -> REFACTOR -> REPEAT
```

Plan the public interface first. Write one failing test for the next behavior. Implement
the smallest code that passes. Refactor only while tests are green.

This is especially valuable for:

- domain logic
- backend functions
- shared utilities
- data transformations
- interactive components
- workflow decisions

It is usually unnecessary for static display components, wiring-only changes, or simple
docs/config edits.

## Test Tiers

Use explicit tiers.

Unit tests:

- fast, isolated behavior
- no real external systems
- no lifecycle polling or real sleeps
- usually milliseconds, not seconds

Integration tests:

- interactions across a few real modules
- temp databases, filesystem wiring, queues, or process lifecycle when needed
- external systems mocked at the boundary

End-to-end tests:

- critical user workflows only
- production-like path through the app
- narrower count, higher confidence

Do not let slow integration or end-to-end tests silently piggyback on the default unit
path. If a repo wants manual-only integration tests, make that explicit in docs and
scripts.

## Classification Signals

A test probably is not a unit test if it needs:

- real sleeps or polling waits
- subprocess startup/shutdown timing
- database workflow state transitions
- device or browser lifecycle
- Redis or queue producer/consumer wiring
- external API sessions
- broad filesystem orchestration

Either move it to an integration path or extract a faster interface that can be tested
as a unit.

## Placement

Prefer colocated tests for TypeScript packages and apps:

```text
thing.ts
thing.test.ts
```

For Python repos, follow the repo's established `tests/unit`, `tests/integration`, and
`tests/e2e` layout when present.

Python tiered test roots are navigation surfaces too. When an owner spans multiple
source files, mirror ownership at the directory level under the tier root, then organize
test files by public interface, behavior family, workflow, or scenario. Do not mirror
every implementation file one-to-one just because source was split.

Adapter tests stay with the adapter owner. For example, command-line, HTTP, queue, or
persistence adapter behavior should live under that adapter's test owner even when it
calls into domain modules; domain behavior should be tested through the domain seam.

Do not create shallow one-file test folders mechanically. A single focused test file is
fine for an independent leaf module or small owner; introduce an owner directory when it
improves navigation across multiple related files.

Test placement can support architecture discovery, but it does not prove source
ownership. Use it as heuristic evidence alongside source layout and imports. Once a repo
has a zero-candidate baseline, its topology guardrail should block candidate clusters and
leave the design judgement to agent review; do not encode per-cluster owner, defer,
approval, suppression, or allowlist state in the generic detector.

## Test Debt Ratchets

For mature repos with broad runtime or integration test files, treat test architecture
as code-health state.

- Name broad test files as temporary test debt instead of approved destinations for new
  scenarios.
- Track both line-count and test-case-count budgets when a deterministic checker can do
  so cheaply.
- Pair size budgets with test topology review for tier roots, owner directories, and
  flat sibling clusters so broad files do not turn into broad flat test surfaces.
- Each budget should name the owning module and explain why the file remains temporary
  debt.
- Add new coverage in focused scenario-family files named after the owning module seam,
  workflow, or behaviour family instead of appending to ratcheted monoliths.
- When cleanup shrinks a ratcheted test file, lower the budget to the current checker
  count in the same change. Raise budgets only with an explicit rationale.

The exact budgets, topology scan roots, and heuristic sensitivity belong to the project.
Reusable taste says to ratchet known test debt, keep tests navigable by owner, and make
new topology candidates block once the project establishes a clean baseline.

## Coverage

Coverage is evidence, not the goal. Do not game it with fake imports, no-op tests, or
broad suppressions. If a code-health tool needs visible coverage, add behavior-executing
tests through the owning interface.

## Verification Report

When finishing a change, say which tests ran. If relevant tests did not run, explain the
concrete blocker and whether the skipped tests are unit, integration, or end-to-end.

# Code Health

Code health is managed state. Healthy repos can show what got better, what got worse,
and which exceptions are intentional.

## Default

Prefer ratchets over broad cleanup promises.

- Changed files should not introduce unmanaged source-health problems.
- Known structural debt should be named and budgeted.
- Cleanup work should lower a visible budget or remove a named hotspot.
- Exceptions should include rationale and a path to revisit them.
- Size ratchets should be paired with source and test topology review so cleanup does not
  move debt sideways into flat sibling files.

## Health Evidence

Useful evidence includes:

- maintainability and complexity metrics
- source hotspots and churn
- dead code and unused exports
- duplication
- dependency and import-direction risk
- coverage availability
- architecture-ratchet state
- blocking topology review-gate output
- source topology inventory, including same-owner or common-prefix flat clusters
- test architecture ratchet state for broad or monolithic test files
- test topology inventory by tier root and owner directory
- degraded evidence markers when tools cannot see enough

Do not treat any single metric as proof that the design is good. Use metrics to find
where to read and where to ratchet.

## Architecture Debt

For structural debt, record both inventory and failure.

Inventory helps agents avoid copying legacy shapes. It should distinguish:

- root facades
- public module interfaces
- legacy implementations
- same-owner or common-prefix flat source clusters
- new unmanaged implementations
- ratcheted monoliths
- generated or external code

Architecture ownership is not reliably inferable from filenames. Treat same-family
sibling names, shared facade imports, and source/test placement as heuristic discovery
evidence. A generic topology guardrail reports candidates; it does not turn evidence
into persisted owner, defer, approval, suppression, or cluster-allowlist state.

File-size ratchets alone are incomplete. A source file can stay under its line budget
while related behavior spreads across flat root siblings. Pair size budgets with a
blocking topology review gate once the repo has a clean baseline, so same-owner clusters
cannot grow unnoticed.

Configured topology discovery should report every candidate and fail for candidates,
execution errors, or invalid configuration. A finding is a health-check failure that
requires deep-module judgement, not proof of a specific refactor. Refactor genuine
clusters; when evidence demonstrates a false positive, correct the detector or review a
narrow exception mechanism explicitly. Do not silence findings through configuration.

Known monoliths can keep budgets temporarily. Lower budgets when cleanup succeeds. Raise
budgets only with an explicit rationale. Keep exact topology scan roots and heuristic
sensitivity local to the repo; do not copy another repo's detector settings wholesale or
use settings as per-cluster suppression.

## Test Debt

Large test files are code-health state when they slow review, hide scenario ownership, or
invite append-only coverage. Mature repos can ratchet test debt with project-owned
budgets for both lines and test cases.

A useful test-debt budget names the owning module and explains why the broad test file is
temporary debt rather than the approved destination for new scenarios. New coverage
should move into focused scenario-family files, and cleanup that shrinks a ratcheted test
file should lower the recorded budget.

Test topology is part of the same debt picture. In tiered Python test layouts, owners
that span multiple source files should usually have directory-level homes under
`tests/unit`, `tests/integration`, or `tests/e2e`; files inside those owner directories
should be organized by interface or behavior, not as a one-to-one implementation mirror.
Adapter tests stay with the adapter owner.

Do not prescribe universal test-file thresholds. Use deterministic test architecture
guardrails when the repo has enough test surface to justify them, and keep exact budgets,
topology scan roots, and heuristic sensitivity local to that repo.

## History

Important repos should keep a lightweight health history per commit or merge. The
history can be local artifact state, CI artifact state, or a small committed scorecard.

The goal is trend visibility, not a decorative report.

## Do Not Game Tools

Avoid:

- fake tests that only import files
- no-op coverage paths
- broad suppressions
- moving code only to lower a score
- deleting useful checks because they reveal debt

When a tool's evidence model is imperfect, record the interpretation and keep behavior
tests honest.

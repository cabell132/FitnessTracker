# File and Directory Naming

Use path names that make code modules and repository-owned artifacts predictable across
platforms.

## Defaults

- Use `kebab-case` for directory names: `run-evidence-graph/`,
  `implementation-verifier/`.
- Use `camelCase` for JavaScript and TypeScript filenames: `sessionContinuation.ts`,
  `artifactPaths.mjs`.
- Preserve semantic suffixes after a camelCase code name:
  `sessionContinuation.test.mjs`, `gateEvaluation.source.test.ts`.
- Use `kebab-case` for repository-owned non-code filenames, including documentation,
  prompts, workflows, and artifacts: `run-evidence-graph.md`,
  `software-factory-dispatch.yml`.
- Preserve conventional, tool-owned, generated, or externally defined paths such as
  `README.md`, `Dockerfile`, `.github/`, package manifests, and runtime artifact names.
- Preserve fixture names when a fixture intentionally reproduces an external path
  contract.

Prefer the target repo's established convention when it has a deliberate alternative.
Do not infer architecture ownership from casing alone; naming makes navigation predictable
but does not prove where a module seam belongs.

## Enforcement and Migration

A mature TypeScript repo can use the optional `typescript-ratchets` path-naming checker.
Its project-owned policy defines scan roots, exclusions, conventional allowlists, and
explicit legacy debt. New violations and stale legacy entries should block; declared
legacy entries remain visible without blocking unrelated work.

Preview renames before applying them. A safe migration changes one basename at a time,
updates relative JavaScript and TypeScript module specifiers and repository path
references, handles case-only Git renames through an intermediate path, and refuses to
write from a dirty worktree. Generated and historical evidence may need regeneration or
manual review rather than automatic rewriting.

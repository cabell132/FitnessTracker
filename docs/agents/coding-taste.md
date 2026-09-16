# Coding taste in FitnessTracker

Managed defaults come from Cameron's `coding-tastes` repository. Read
[`../taste/README.md`](../taste/README.md) for the shared documents and
`.taste/managed-files.json` for installed files and source provenance.

## Installation choices

Installed modules are `universal`, `taste-docs`, `python`, `typescript`,
`pi-hooks`, and `codex-hooks`.

- `AGENTS.md` remains a symlink to the project-owned `CLAUDE.md`.
- `pyproject.toml` retains FitnessTracker's dependencies, lint exceptions,
  source roots, pytest configuration, coverage threshold, and release settings.
  The Python module adds health tools and Poe tasks. `uv run poe check` checks
  formatting without rewriting files.
- The Node package supports `.sandcastle/` orchestration. Its lint and format
  commands target that directory. `tsconfig.fitness-tracker.json` extends the
  managed TypeScript defaults with the actual source paths and Node types.
- PI's existing hooks remain configured alongside the coding-taste entries.
- Existing pre-commit remains the Git hook runner and invokes the managed
  Lefthook checks for Markdown and web files. Run `uv run pre-commit install`
  after cloning, once `uv sync --dev` and `npm ci` have installed dependencies.
- The existing GitHub test/release workflow runs Python checks and the Node
  tooling checks. The separate `github` module is omitted to avoid duplicating
  the workflow and replacing its release dependencies.
- Architecture ratchet modules are deferred until source and test ownership
  have been reviewed and the initial topology scan is clean. Tests use
  `tests/unit` and `tests/integration`, preserving API, store, sync, and maintenance
  ownership within each tier. See [`../../tests/README.md`](../../tests/README.md).
- The `skills` module is omitted because the user-global coding-taste skill is
  available. The pull-request skill is separate from this setup.

## Validation and updates

Run `taste doctor --target /absolute/path/to/FitnessTracker` to check managed
files. The merged agent, Python, PI, CI, and package-script configuration is
project-owned. Preview future module updates with `taste diff` and merge their
conflicts without replacing local conventions.

Run `uv run poe check` for Python checks and `npm run check` for Sandcastle
tooling. `uv run poe quality-audit` adds coverage-backed risk, dependency,
complexity, maintainability, and dead-code reports under `reports/`. Audit
findings are advisory debt evidence until the project establishes a baseline;
the audit command itself exits nonzero when it finds problems.

## Codex hooks

Review `.codex/hooks.json` and the commands under `scripts/agent-hooks/`, then
use `/hooks` in Codex to trust the project definitions. Repeat the trust review
when those definitions change. Hook reports are local runtime files under
`.taste/agent-hooks/`.

The managed hooks guard commands and patch paths, format changed files, and run
formatting, lint, type, and docstring checks at the end of an agent turn. Idle
formatting can update existing files. Tests run at idle only when
`CODEX_HOOKS_RUN_TESTS=1` is set. CI and project commands remain the verification
entry points for completed changes.

Codex idle checks use the project-owned Poe `format-check`, `lint`, `typecheck`,
and `doclint` tasks and npm `format:check`, `lint`, and `typecheck` scripts.
These preserve the configured Python and Sandcastle source scopes and avoid
checking installed dependencies or formatting unrelated files at idle. Python
and Node tests remain opt-in through `CODEX_HOOKS_RUN_TESTS=1`.

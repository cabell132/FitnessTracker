# Domain Docs

Every important repo should make its domain language easy for agents to find before
they write code.

## Standard Shape

Use a single-context layout unless the project is large enough to need more:

```text
CONTEXT.md
docs/decisions/
docs/agents/
AGENTS.md
```

`CONTEXT.md` is the domain glossary and relationship map. It defines the words agents
should use in code, tests, comments, issues, and PRs.

`docs/decisions/` records durable decisions. Use an ADR when a choice should survive the
current task, especially architecture, tooling, workflow, data model, or product-scope
decisions.

`docs/agents/` records how agents should interact with project infrastructure: issue
tracker conventions, triage labels, domain doc layout, module maps, and local workflow
rules.

`AGENTS.md` is the quick-start instruction surface. It should point to canonical docs
instead of duplicating every rule.

## Ubiquitous Language

Use exact project terms from `CONTEXT.md`.

- Add canonical terms when a project concept becomes important.
- Include "Avoid" terms when old or ambiguous language causes mistakes.
- Record relationships, not just definitions.
- Add example dialogue when a term is commonly misunderstood.

When changing code, prefer domain names over technical placeholders such as `utils`,
`helpers`, `manager`, `processor`, or `data` unless those words are genuinely the domain
concept.

## Module Maps

Large or agent-heavy repos should have an agent-facing module map. The map should tell an
agent where to start before opening hotspot files.

Good module maps list:

- the main area or domain concept
- the starting interface file
- owning implementation modules and tests
- files to avoid growing unless the change really belongs there
- relevant ADRs or guardrails

The map is navigation help, not a runtime contract.

## Standards Docs

Target repos may keep managed `docs/taste/*` copies for reusable taste and
`docs/standards/*` when the team wants local standards in that shape. Treat those files
as managed projections or local overlays. The reusable source of truth should remain in
this repo's `taste/` directory; target-specific rules belong in the target repo.

## Drift

When code changes alter domain language, architecture boundaries, validation commands,
or workflow rules, update the docs in the same change. If docs cannot be updated safely,
record the drift explicitly.

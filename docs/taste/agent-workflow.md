# Agent Workflow

Agents should work like careful maintainers: inspect first, make narrow changes, verify
the result, and report evidence.

## Default Loop

1. Restate the goal as concrete acceptance checks.
2. Read the smallest useful context: `AGENTS.md`, `CONTEXT.md`, relevant ADRs, nearby
   source, nearby tests, and existing validation commands.
3. Name assumptions that affect behavior, data safety, mergeability, or verification.
4. Make the smallest change that satisfies the goal.
5. Run the narrowest complete validation set for the risk.
6. Report what changed, what ran, and any remaining risk.

## Scope Control

Prefer surgical changes.

- Touch files that directly serve the request.
- Match the existing project style before introducing a new convention.
- Remove dead imports, variables, and code created by your own change.
- Mention unrelated debt instead of silently fixing it.
- Do not add flexibility, configuration, or abstraction for hypothetical future work.

When the local code is messy, preserve behavior first. Refactor only when the requested
change needs a clearer interface or testable shape.

## Assumptions

Do not assume silently.

- If a narrow, reversible interpretation is available, choose it and record it.
- If multiple interpretations exist and one is clearly safer or smaller, choose the
  safer option and state the tradeoff.
- If no safe interpretation exists, stop with the ambiguity, options considered, and
  the exact decision needed.

Interactive sessions can ask concise clarifying questions. AFK or issue-driven runs
should continue with a safe narrow interpretation when possible and leave a tracker
comment only when genuinely blocked.

## Success Criteria

Turn vague requests into observable checks:

- "Fix the bug" means reproduce it, change behavior, and verify the reproduction now
  passes.
- "Add validation" means invalid inputs are rejected through the owning interface and
  covered by tests.
- "Refactor" means behavior is preserved through the public interface and the
  verification command still passes.

If success cannot be verified, say why. Do not treat skipped checks as passing checks.

## Reporting

A useful final report includes:

- changed behavior or added docs
- files changed
- validation commands run
- failing or skipped commands with the concrete reason
- follow-up work only when it is a real next step

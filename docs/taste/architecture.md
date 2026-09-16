# Architecture

The default architecture taste is domain-first, interface-first, and ratchet-friendly.

## Default

Organize substantial code around the product area, domain concept, external system, or
workflow it owns. A module should expose a small interface and hide the implementation
detail needed to make that interface useful.

Good modules answer four questions:

1. What concept, data, or external system does this own?
2. What interface do callers and tests use?
3. Where can behavior vary without callers learning the implementation?
4. Why does this layout reduce future caller knowledge?

Source roots are navigation surfaces. The first entries under `src/`, an app package,
or another source root should help a reader find owners, not collect every same-owner
implementation file that was split out of a monolith.

Filenames, same-family siblings, shared facade imports, source/test placement, and
shallow singleton directory shapes are evidence for where ownership might live, not
proof. Treat them as discovery signals for after-work review of whether behavior belongs
behind a deeper owner and public seam.

## Deep Modules

Prefer deep modules: a small public interface with meaningful behavior behind it.

A module is earning its place when deleting it would spread complexity back across
callers or tests. A folder that only re-exports helpers, mirrors caller steps, or exists
only to reduce line count is not deep.

For TypeScript product-area modules, a top-level folder with an `index.ts` public
interface is often the right shape. For Python, use package-level interfaces and
feature/domain folders that keep readers, writers, models, and services close to the
concept they serve.

Do not create shallow one-file folders mechanically. A folder earns its place when it
names an owner, public seam, or variation point that is likely to hold related behavior.
A genuinely independent leaf module can stay as one file.

## Ownership

Put code with the owner of the data or external side effect.

- Code that mutates a system belongs with that system's domain module.
- Cross-domain orchestration belongs in an orchestration module, pipeline, sync service,
  or workflow layer.
- Shared code moves to a shared package only after a second real consumer exists.
- Public cross-module contracts belong in the owning module's interface files.
- Private helper types and helpers stay local to the implementation using them.

A second same-owner implementation file is a design checkpoint. If two files share an
owner, common prefix, workflow, or lifecycle, default to a named domain, feature, or
workflow package behind a small interface. Leave them as root siblings only when they are
genuinely independent leaf modules with separate owners and caller seams.

Filename similarity is not proof of architecture ownership. A blocking topology
guardrail may use it with import and placement evidence to stop completion until a
candidate is reviewed, but it must not decide the owner or refactor. It must not persist
confirmed owners, deferred candidates, approvals, suppression decisions, or cluster
allowlists. Agent review supplies the design judgement needed to resolve the gate.

Avoid global dumping grounds:

- `utils`
- `helpers`
- catch-all `types`
- broad `services`
- root-level implementation files that keep growing
- flat same-prefix source clusters that all belong to one owner

## Dependency Direction

Dependencies should flow from product/app code inward to shared code.

Typical shapes:

```text
apps -> packages -> external dependencies
orchestration -> domain modules -> shared primitives
routes/cli -> application services -> adapters/domain
```

Do not let lower-level shared packages import application code. Do not let one domain
module reach sideways into another domain module for workflow logic.

## New Source Files

Before adding a source file, name:

- owning module
- public or cross-module interface
- variation point or concentration point
- layout rationale

If those facts are hard to name, the change probably belongs in an existing module or
needs a smaller design step first.

When splitting an oversized file, deepen the owner instead of moving debt sideways into
new root siblings. Keep source-root entries as facades, package interfaces, adapters, or
independent leaf modules; put multi-file same-owner implementation behind the owner.

## Architecture Ratchets

Use project-specific architecture guardrails for mature repos:

- allowed top-level source directories
- import boundaries
- root facade budgets
- legacy monolith line budgets
- generated-file boundaries
- source ownership rules where the repo already has explicit boundaries
- blocking source/test topology review after a zero-candidate baseline is established

Pair file-size ratchets with topology review. A monolith can stay under its line budget
while related behavior spreads into flat siblings; the guardrail should make both size
and navigability visible.

Topology discovery becomes a blocking review gate after the target repo establishes a
zero-candidate baseline. A deterministic command should scan project-local roots, use
project-local sensitivity, report every evidence-backed candidate, and exit nonzero for a
candidate or invalid discovery. A finding is a gate failure and review input, not an
ownership verdict. Do not silence it through detector configuration.

Agentic review supplies the judgement: apply deep-module taste and resolve genuine
candidates. If evidence demonstrates a false positive, correct the generic detector or
review a narrow exception mechanism explicitly rather than hiding the candidate. The
target repo owns exact scan roots, heuristic sensitivity, paths, and budgets.

## Incremental Migration

Do not stop useful work for a big-bang restructure. When touching an area, improve the
module shape just enough to make the current change local, testable, and easier to
continue.

Legacy flat clusters may remain while migration proceeds, but do not activate a
zero-candidate topology gate until they are resolved. Once the gate is active, new work
must restore a clean scan before completion rather than moving the finding into a hidden
baseline or allowlist.

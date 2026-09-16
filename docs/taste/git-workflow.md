# Git Workflow

Default to trunk-based development with short-lived branches, small changes, and
deterministic gates before merge.

## Branching

`main` is the only long-lived branch unless a repo has a documented release process that
requires otherwise.

Branches should be short-lived:

- usually less than 1 day
- 2 days maximum before rebasing, splitting, or finishing
- deleted after merge

Use branch names that tell both the work type and tracker identity when a tracker exists:

```text
feature/ABC-123-short-description
fix/ABC-124-short-description
chore/ABC-125-short-description
docs/ABC-126-short-description
```

Repos that use a stricter tracker prefix can document that locally.

## Commits

Prefer small commits that each represent one coherent step. Before pushing, review the
diff and commit history.

Use Conventional Commit style when the repo has release automation:

```text
ABC-123 feat(scope): add behavior
ABC-124 fix(scope): handle missing input
ABC-125 docs: update workflow guide
```

If the repo does not require tracker keys in commits, still keep the message specific
and imperative.

## Pull Requests

Small PRs are the default.

A good PR:

- represents one logical change
- has a clear summary
- lists validation performed
- notes risky areas and skipped checks
- links the tracker item or decision that explains the work

Do not open broad cleanup PRs mixed with feature work. If cleanup is needed to make the
feature safe, keep it local to the owning module and explain why.

## Merge Strategy

Use squash-merge or rebase-merge by default. Avoid merge commits unless the repo
explicitly uses them.

Never merge a branch that leaves the documented blocking gates failing. Automation may
merge directly to `main` only when the repo documents that path and the required review
or verification gate has passed.

## Feature Flags

If a feature takes multiple PRs, hide incomplete behavior behind a simple flag or
non-reachable path. Remove the flag promptly once the feature is complete.

## What To Avoid

- long-lived feature branches
- Gitflow ceremony by default
- large PRs that combine unrelated changes
- direct pushes to `main` for normal work
- branch names without enough context to identify the work

# Hevy and True Coach Sync Workflow

This document describes automatic sync architecture and platform primitives.
For agent-operated Hevy Result sync, use [Sync Hevy Workouts](sync-hevy-workouts.md).

The automatic workflow is started by `main.py`. The script is
small because the real workflow lives in `SyncService.run()` and its directional
syncers.

`main.py` does four things:

1. Loads runtime configuration from environment variables.
2. Creates the SQLAlchemy engine for the local tracker database.
3. Builds concrete sync dependencies with `SyncDeps.from_config()`.
4. Runs `SyncService.run()`.

## System roles

- True Coach is the Coach-authored prescription source.
- Hevy is the Athlete logging and performed-results source.
- Apple Health is an evidence source for local tracker metrics and workout
  timing context.
- The local tracker database is the bridge. It stores platform snapshots,
  cross-platform links, metric rows, set rows, and sync state.

Use the terms from `CONTEXT.md`: a Routine is a planned prescription, and a
Workout is a completed training session.

## Full sync order

`SyncService.run()` executes one full sync in this order:

1. Attempt the configured Concept2 source import, then import Apple Health
   metrics and workouts and primary-profile VeSync scale readings into the local
   tracker. Concept2 source import alone does not reconcile new matches.
2. Fetch recent True Coach Workouts from the True Coach API.
3. Persist those True Coach Workouts and Workout Items locally.
4. Read the Hevy workout-events checkpoint.
5. Fetch Hevy workout events since that checkpoint.
6. Sync updated or deleted Hevy Workouts into the local tracker.
7. For each updated Hevy Workout, run the strict Hevy-to-True-Coach Result sync
   workflow. Strict-safe plans apply through the review/apply path; plans with
   warnings or blockers write review artifacts without mutating True Coach.
8. Write the new Hevy source watermark checkpoint after successfully processing
   the returned Hevy events.
9. Push tracker assessment metrics and missing VeSync scale weights to True
   Coach assessments.
10. Fetch recent True Coach Workouts again.
11. Persist the fresh True Coach snapshot again.
12. Find True Coach Workouts due today or earlier.
13. Review the due Routine replacement batch. If every plan is strict-safe, create
    the replacements, then delete the old generated Routine drafts.

The second True Coach fetch matters: earlier Hevy-to-True-Coach updates may have
changed remote Workout Item state, so Routine creation should use a fresh local
snapshot.

## Directional sync responsibilities

The service hides the individual syncers from callers, but the workflow depends
on these directional responsibilities:

- Apple Health to tracker imports health metrics and workout evidence from
  Dropbox.
- True Coach to tracker stores Coach-authored Workout and Workout Item
  snapshots locally.
- Hevy to tracker stores performed or deleted Hevy Workouts locally, extracts
  the True Coach Workout id from the Hevy Workout title, links matching tracker
  rows, and refreshes local performed set data.
- Hevy to True Coach Result sync writes review artifacts for performed Hevy
  Workouts, applies strict-safe result updates through the review/apply path,
  and marks the True Coach Workout completed only when the result workflow
  decides it is safe.
- Tracker to True Coach pushes local metric rows and missing VeSync scale weights into
  True Coach assessments. Scale weights match existing chart entries by London date
  and kilogram value before posting.
- True Coach to Hevy converts due True Coach Workouts into Hevy Routines.

## Hevy Workout import and Result sync

For all agent-operated Hevy imports and Hevy-to-True-Coach Result sync, follow
[Sync Hevy Workouts](sync-hevy-workouts.md), the definitive runbook. It owns
checkpoint rules, database verification, Concept2 corrections, mapping decisions,
result text, graphs, completion, and retries. Use the unified `sync-hevy` command documented there for agent-operated result
sync; the automatic service cascade is not a substitute for that procedure.

### Reconciliation on 12 September 2026

Nine Hevy Workouts from 1–11 September were reconciled into the main database.
All 360 source Sets and their canonical counterparts were verified, preserving
the six authoritative Concept2 measurements. Reimport now refreshes Sets on
existing Hevy exercise blocks. Three exact exercise links were restored, and
the additional dumbbell bench and cycling blocks were retained as performed
Workout Items without invented True Coach mappings.

Migration `d48a20260912` widens canonical `Sets.rpe` to float. It was applied
directly in a transaction without stamping the unverified historical Alembic
baseline; 46 rounded RPE values were recovered from Hevy source evidence.
Evidence is in `reports/hevy-db-reconcile-20260912T061442/`. No remote platform
updates ran. The incremental checkpoint was left unchanged because this was
a bounded occurrence-date reconciliation, not a complete event-feed replay.

## True Coach to Hevy Routine flow

After Hevy results and assessments have been processed, the service plans due
True Coach Workouts through the Routine creation review workflow. It deletes
existing generated Hevy Routine drafts and recreates Routines only when every
due plan is strict-safe.

For each due Workout:

1. The review service writes `report.md` and `plan.json` under
   `reports/sync-review/truecoach-to-hevy/WORKOUT_ID`.
2. True Coach Workout Items are sorted by position.
3. The Workout order and superset groups are parsed from the True Coach short
   description when available.
4. Each Workout Item is mapped to a concrete Hevy exercise template through its
   True Coach exercise link, tracker mapping, deterministic template selection,
   or explicit override.
5. Sets are parsed from the True Coach prescription with deterministic planners.
6. Template selection must account for prescription-mode evidence in the Coach
   text. Terms such as `single leg`, `SL`, `ES`, `each side`, and `alternating`
   can make a unilateral Hevy template more correct than the broad linked
   bilateral template. Prefer a narrower Template selection override for that
   Workout Item when the permanent exercise link is otherwise useful.
7. Safety classification marks plans with warnings, blockers, placeholder
   templates, missing source markers, or non-deterministic set provenance as
   review-required.
8. If any due Workout requires review, no Hevy Routine drafts are deleted or
   created.
9. If every due Workout is strict-safe, the workflow writes `hevy-request.json`,
   creates the new Hevy Routines, records `hevy-response.json`, then deletes old
   generated Routine drafts marked with `RoutineBatch: truecoach-to-hevy`.

The retired direct Routine creator is no longer an automatic path. It raises a
deprecation error instead of using placeholders, LLM-derived set structures, or
direct Hevy Routine mutation.

## Agent review workflows

The automatic workflow explains what the production sync does. When an Agent is
asked to make a nuanced Hevy write, use the command recipes instead:

- Completed Hevy Workouts to tracker and True Coach:
  [Sync Hevy Workouts](sync-hevy-workouts.md)
- Upcoming Coach prescription to Hevy Routine:
  `.pi/prompts/create-hevy-routine.md`
- Historical completed True Coach Workout to logged Hevy Workout:
  `.pi/prompts/tc-backfill-workout.md`

Those workflows generate review artifacts, expose blockers, and keep heuristic
judgement explicit before applying remote writes.

## Review workflow module shape

Review workflows in `fitness_tracker/sync_review/` follow the same module
shape even when they target different platform directions. The workflow shell
loads local source data, writes artifacts, renders reports, and coordinates
review versus apply commands. The domain planner builds deterministic plan data
from platform snapshots and local tracker rows. The decisions/request builder
validates editable decisions and converts a reviewed plan into an exact platform
request. The apply/mutation module is the only layer that performs remote
writes or local link repair.

Routine creation review is the True Coach prescription to Hevy Routine path.
`routine_prescription.py` plans Coach-authored Workout Items, mixed-mode
prescriptions, Athlete-history enrichment, template requirements, and
Split Circuit evidence. The review shell emits `plan.json`, `report.md`, and,
when apply is requested, `hevy-request.json`. The Hevy Routine request belongs
after review because numeric Hevy grouping, folder selection, and final request
shape are mutation concerns rather than source evidence.

Workout backfill review is historical performed-result transfer from a
completed True Coach Workout into a logged Hevy Workout.
`true_coach_workout_backfill.py` is the workflow shell,
`workout_backfill_performed_work.py` plans performed work, and
`workout_backfill_request.py` owns editable backfill decisions and the Hevy
Workout request shape. `workout_backfill_apply.py` performs platform mutation,
idempotency checks, remote repair, and local tracker link repair. Its artifacts
separate `plan.json`, `apple-health-evidence.json`,
`decisions.json`, `decision-validation.json`, and, after
`workout-backfill write-request`, `hevy-workout-request.json`.

Result sync review is the performed Hevy Workout to True Coach result path.
`hevy_to_true_coach_result.py` is the workflow shell,
`hevy_to_true_coach_result_planner.py` builds deterministic performed-item
mapping evidence, and `hevy_to_true_coach_result_decisions.py` owns editable
Agent decisions plus the `truecoach-update-request.json` apply request.
Result sync review artifacts include `plan.json`, `result-decisions.json`,
`decision-validation.json`, `truecoach-update-request.json`, and `report.md`.

Deterministic plan data is evidence: source Workout or Routine identifiers,
platform snapshot fields, parsed sets, Split Circuit plans, candidate mappings,
warnings, blockers, and proposed formatter output. Editable decision artifacts
record Agent or Athlete judgement: mapping overrides, selected timestamps,
explicit omissions, template choices, partial-apply approval, completion
approval, and readable context lines that preserve the same performed values.
Request artifacts are reviewed mutation payloads derived from plan plus
decisions; they should not be treated as the source audit trail.

Apply modules perform platform mutations only after validation. They may define
small writer seams for the specific platform operation they execute, such as
creating one Hevy Workout or updating True Coach Workout Items, so tests and
dry runs can verify the reviewed request. Those review apply mutation seams are
not a reintroduction of broad sync-layer port wiring; the automatic sync layer
still follows `docs/adr/0002-sync-layer-uses-concrete-wiring.md`.

## Platform primitive commands

A platform primitive command performs one explicit operation against a single
third-party platform or the local cache, without cross-platform judgement.

Use platform primitive commands for focused inspection, discovery, and explicit
single-platform writes. Keep nuanced cross-platform behaviour in `sync-review`
and `sync-apply`, where review artifacts can separate deterministic evidence
from Agent judgement.

Platform primitive command conventions:

- Commands live under the `fitness-tracker truecoach ...` and
  `fitness-tracker hevy ...` namespaces.
- Resource-first command groups are preferred, such as `workouts inspect`,
  `workout-items update-result`, `routines inspect`, and
  `exercise-templates find`.
- Hevy exercise template commands live under
  `fitness-tracker hevy exercise-templates ...`.
- For commands that expose `--json`, the --json stdout is machine-only: it must
  be a single strict JSON document. Human-facing warnings and progress messages
  go to stderr so Agents can parse stdout without filtering.
- Platform inspection is remote-first: `inspect`, `list`, and `find` commands
  read remote API truth by default. Local tracker reads must use explicit
  `cached` commands.
- Create and update commands should make mutation obvious in the command name,
  accept structured request input where practical, and write response artifacts
  when requested.
- Destructive commands should require an explicit confirmation flag such as
  `--yes`.
- Nuanced cross-platform judgement belongs in `sync-review` and `sync-apply`,
  not in platform primitive commands.
- Removed legacy command groups should not be used in Agent docs or command
  recipes.

### Implemented platform primitive surface

These commands are implemented and should be preferred in Agent workflows.

True Coach Workouts:

```bash
fitness-tracker truecoach workouts list --state pending --limit 20 --json
fitness-tracker truecoach workouts inspect --workout-id WORKOUT_ID --json
fitness-tracker truecoach workouts inspect --workout-id WORKOUT_ID --json --raw
fitness-tracker truecoach workouts cached --workout-id WORKOUT_ID --json
fitness-tracker truecoach workouts due --date YYYY-MM-DD --json
fitness-tracker truecoach workouts import-recent --pages 2 --json
```

True Coach Workout Items:

```bash
fitness-tracker truecoach workout-items inspect --item-id ITEM_ID --json
fitness-tracker truecoach workout-items inspect --item-id ITEM_ID --json --raw
fitness-tracker truecoach workout-items update-result --request REQUEST.json --dry-run --json
fitness-tracker truecoach workout-items update-result --request REQUEST.json --yes --json
fitness-tracker truecoach workout-items update-result --item-id ITEM_ID --text-file result.txt --dry-run --json
fitness-tracker truecoach workout-items update-result --item-id ITEM_ID --text-file result.txt --yes --json
```

Hevy Workouts:

```bash
fitness-tracker hevy workouts inspect WORKOUT_ID --json
fitness-tracker hevy workouts inspect WORKOUT_ID --json --raw
fitness-tracker hevy workouts cached WORKOUT_ID --json
```

Hevy Routines:

```bash
fitness-tracker hevy routines find --title "Routine Title" --json
fitness-tracker hevy routines inspect ROUTINE_ID --json
fitness-tracker hevy routines inspect ROUTINE_ID --json --raw
fitness-tracker hevy routines create-from-json request.json --response-path response.json --json
fitness-tracker hevy routines update-from-json ROUTINE_ID request.json --response-path response.json --json
fitness-tracker hevy routines delete ROUTINE_ID --yes --json
fitness-tracker hevy routines diff-json ROUTINE_ID request.json --output-path diff.md
```

Hevy Routine Folders:

```bash
fitness-tracker hevy routine-folders ensure --title "True Coach" --json
```

Hevy Exercise Templates:

```bash
fitness-tracker hevy exercise-templates find --title "Template Title" --json
fitness-tracker hevy exercise-templates fuzzy-find --title "Template Title" --limit 10 --json
fitness-tracker hevy exercise-templates delete TEMPLATE_ID --yes --json
fitness-tracker hevy exercise-templates create \
  --title "Template Title" \
  --type weight_reps \
  --equipment other \
  --muscle-group full_body \
  --dry-run \
  --json
fitness-tracker hevy exercise-templates create \
  --title "Template Title" \
  --type weight_reps \
  --equipment other \
  --muscle-group full_body \
  --yes \
  --json
fitness-tracker hevy exercise-templates ensure-from-plan PLAN.json --dry-run --json
fitness-tracker hevy exercise-templates ensure-from-plan PLAN.json --yes --json
```

Before deleting a template that has local or historical references, migrate those
references with `hevy migrate-exercise-template`.

Exercise Links:

```bash
fitness-tracker exercise-links set \
  --truecoach-exercise-id TRUECOACH_EXERCISE_ID \
  --hevy-template-id HEVY_TEMPLATE_ID
```

### Future intended platform primitive surface

These command shapes are intended but not implemented yet. Do not use them in
Agent command recipes until `fitness-tracker --help` shows them.

Exercise Links:

```bash
fitness-tracker exercise-links inspect --truecoach-exercise-id TRUECOACH_EXERCISE_ID --json
fitness-tracker exercise-links find-unlinked --json
```

### Result metadata and attachments

See the [runbook's result formatting](sync-hevy-workouts.md#result-formatting-and-athlete-comments) and [cardio graph rules](sync-hevy-workouts.md#cardio-graphs-and-verification).

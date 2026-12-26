# Sync Hevy Workouts

This is the definitive agent runbook for syncing performed Hevy Workouts into
our main fitness database and True Coach. It records Cameron's decisions from
16 September 2026. Other prompts and workflow documents link here.

A request to sync authorizes the database, Hevy, and True Coach updates below.
Run, review any unresolved correspondences, apply, and verify without another
approval question. Ask Cameron when a correspondence is ambiguous or the scope
is unknown. Do not run `main.py` for a result-sync request: it also changes
assessments and replaces Routines.

## Run the workflow

Run from the repository root and preserve existing workspace changes.

```bash
# All new/updated Workouts plus durable pending retries
uv run fitness-tracker sync-hevy --json

# One explicitly selected Hevy API UUID; does not advance the event checkpoint
uv run fitness-tracker sync-hevy --workout-id HEVY_ID --json

# Import and prepare evidence without remote writes
uv run fitness-tracker sync-hevy --workout-id HEVY_ID --review-only --json

# Inspect durable unfinished work
uv run fitness-tracker sync-hevy --status --json
```

Use the configured main database; reports or a sandbox import do not satisfy a
sync request. Public/share IDs may differ from Hevy API UUIDs. The workflow
fetches both fresh public data and rich website metadata. Authentication failures
and missing responses are errors, never empty workout lists.

## Database readiness

The main PostgreSQL database is already managed by Alembic. The sync schema was
applied and verified at revision `e16a20260916` on 16 September 2026; this is a
completed setup step, not a blocker or a migration to repeat before each sync.

If schema compatibility needs checking, run:

```bash
varlock run -- uv run alembic current
varlock run -- uv run alembic heads
varlock run -- uv run alembic check
```

If the database is behind the repository head, apply pending migrations with
`varlock run -- uv run alembic upgrade head` once live schema changes are
authorized, then repeat the checks. A normal workout-sync request does not
require re-stamping the database or replaying old manual migration scripts.
An unexpected schema difference needs investigation before continuing.
Credentials must already be configured; never print secrets.

## Sequence and source authority

1. Fetch selected or new/updated Hevy Workouts, including edits to older sessions.
2. Persist the full source and canonical performed Workout Items/Sets, commit,
   and verify measurements, exercise identities, native identities and timing.
3. Automatically check Concept2 for rowing, SkiErg and BikeErg; reconcile clear
   matches into the database and Hevy before any True Coach update.
4. Refresh the identified True Coach Workout and resolve performed-item mappings.
5. Build deterministic results, Athlete comments and available cardio graphs.
6. Apply results and generated attachments, then complete the Workout.
7. Read back platform records, verify, and retain any unfinished work for retry.

New exercise templates are fetched as needed. Extra performed work is preserved
locally even without a True Coach target. Removed source Sets/items are mirrored
locally while retaining True Coach prescriptions and Concept2 source evidence.
An existing Concept2 correspondence must remain valid when native identities
change; conflicting changes stop for review instead of moving authority silently.

## Incremental discovery and retries

Discovery reads the `SyncCheckpoint` row keyed by `hevy.workout_events` directly.
A missing row requires Cameron to establish a seed/window. Do not silently seed
from legacy files or assume the historical `2025-01-01` default is authorized.
Use the full stored catch-up window, subtract its configured overlap (normally
300 seconds), fetch all event pages and process source timestamps oldest first.
Updated events use `workout.updated_at`; deleted events use `deleted_at`.

Archive source evidence before advancing. Import, verification and registration
of durable downstream work share the checkpoint transaction. Never advance past
an event that failed import. The checkpoint measures import progress, not final
sync success. Targeted runs leave it unchanged.

`HevyWorkoutSyncState` retains each Workout's stage, source fingerprint,
decisions, evidence and failure reason. Later runs resume these IDs even outside
the event overlap. A discovery error does not prevent already-imported pending
Workouts from retrying. Do not rewind the checkpoint to force a retry.

A PostgreSQL advisory lock prevents concurrent unified sync processes from
mutating the same work. Identical remote results and corrections are no-ops;
attachment identities/receipts prevent repeated uploads. A completed Workout can
be explicitly rerun when later health exports become available.

## Concept2 matching and corrections

A fresh Concept2 check is required for relevant cardio. Match using machine,
time overlap, distance/duration and execution order. Date alone is insufficient.
Small logged discrepancies are allowed; Concept2's exact measurements are the
reason for reconciliation. Measurement splits are not separate performed Sets.
Interval finish times are derived backwards only when intervening rest is known.

| Outcome | Action |
| --- | --- |
| Unique consistent correspondence | Correct the matched Set using Concept2. |
| Successful check, no correspondence | Keep Hevy measurements and continue. |
| Ambiguous or conflicting correspondence | Pause this Workout; ask Cameron. |
| Check unavailable or failed | Keep the Hevy import; retain a retry and pause True Coach. |

`concept2-matches.json` contains candidates per `exercise_index:set_index`.
`sync-decisions.json.concept2` can select a candidate's `result_id:position` key
or explicitly choose `no_match`. Unknown keys, duplicate recording use, missing
finish evidence and out-of-workout corrections are rejected.

Confirmed matches retain exact distance and subsecond duration in the database.
For **each matched Set's completion timestamp**, use the earlier of the Hevy
completion and Concept2 finish, retaining original source evidence. If Hevy has
no completion time, use Concept2. Concept2 finish timestamps may have only minute
precision; preserve earlier Hevy seconds rather than moving the finish later.
Use the selected finish consistently in the database, Hevy, True Coach elapsed
annotations and heart-rate graph windows. Reject a selected finish whose effort
would fall outside the Workout. Do not change Workout start/end. Native Hevy edits use its
supported whole-second duration, round to nearest second, and retain exact
measurements and source IDs in `Concept2Result:` notes. Preserve other native
metadata, read back the saved payload, and refresh regenerated Set IDs.

`--review-only` does not apply Concept2 corrections; its initial result preview
can therefore still use Hevy values. The applying run regenerates results after
correction and verifies the exact final request.

## Review decisions

Artifacts live under
`reports/sync-review/hevy-to-truecoach-results/HEVY_ID/`:

- `hevy-discovered.json`, `hevy-before.json`, `hevy-after.json`: source evidence.
- `concept2-matches.json`, `hevy-corrections.json`: correspondence and corrections.
- `sync-report.md`, `report.md`, `plan.json`: summary, mappings, results and graphs.
- `sync-decisions.json`: the agent's combined decisions for resuming.
- `result-decisions.json`, `decision-validation.json`: generated result decisions.
- `truecoach-update-request.json`: exact outgoing results and graph operations.

Changed source artifacts written by the unified runner retain earlier versions
under content-digest filenames. Review/plan files are regenerated for each attempt.
Inspect the rendered graph images and the complete outgoing payload.

Edit `sync-decisions.json`, retaining its source and prescription fingerprints:

- `results.items[].override_true_coach_workout_item_id`: a resolved target.
- `results.items[].action: "omit"` with `omit_reason`: clearly additional work.
- `results.items[].athlete_notes`: `null` for automatic separation, a string for
  reviewed comments, or an empty string to omit comments.
- `performed_as` and `order_context`: meaningful substitution/order context only.

```bash
uv run fitness-tracker sync-hevy --workout-id HEVY_ID \
  --decisions reports/sync-review/hevy-to-truecoach-results/HEVY_ID/sync-decisions.json \
  --json
```

Changed source or prescription invalidates reviewed decisions. Regenerate the
review against current evidence before applying new decisions. The workflow
forces `allow_partial_apply: false` and `approve_completion: true`; resolved
extra-work omissions are allowed, unresolved mappings pause the entire Workout.
Do not edit the emitted request directly: apply rebuilds it from decisions.

| Performed/prescribed relationship | Action |
| --- | --- |
| Clear intended target, including substitution | Map to the existing True Coach item. |
| Multiple plausible targets | Ask Cameron; pause all True Coach writes for this Workout. |
| Clearly extra exercise | Retain in Hevy/database, explicitly omit from True Coach and report. |
| Unperformed prescription | Assume deliberately skipped; leave item incomplete. |

Never create True Coach exercises, invent skipped results, or duplicate one
performed Set across prescription items. Mark matched items complete and mark
the **whole Workout complete** once results and generated attachments succeed.
Skipped items remain incomplete. Do not reopen a previously completed Workout
merely because a later retry fails.

## Result formatting and Athlete comments

Use the existing deterministic formatters: one line per Set, grouped drop sets,
explicit warmup labels, reps/load, duration, or distance/time and pace. Preserve
fractional RPE and elapsed completion annotations. Concept2 pace is recalculated
from exact measurements in the existing min/km format:

```text
400m in 1 min 37.7 sec @4:04.2 min/km — @12:40 · RPE 8.5
```

Elapsed time uses the corrected Set finish relative to Workout start. Minutes
continue past 59. Each affected item includes
`@ = time into workout when marked complete`. Completion spacing is not rest.

Append Athlete exercise comments. Exclude unchanged prescription lines and
internal markers. When available, compare the original Routine creation response
using its Routine/exercise identity. Ambiguous repeated-exercise prescriptions
require review. Do not discard prose merely because it sounds instructional;
use `athlete_notes` to resolve uncertain separation without changing its meaning.
Do not add redundant exercise names or heart-rate statistics to result text.

## Cardio graphs and verification

For linked continuous Concept2 recordings, generate **one comparison per Workout
Item**, overlaying its Sets by distance (or elapsed time when recorded distance
samples are absent). Use a 15-second moving median, exact duration/average pace
summaries, BikeErg pace per km, and rowing/SkiErg pace per 500 m. Do not generate
separate per-Set heart-rate charts for these linked items.

For each explicit Hevy superset with complete supported recordings, generate
**one combined timeline**, attached to its first Workout Item. Show all efforts
in execution order on one pace axis, label the mixed native pace units, shade
estimated rest/transition gaps, and overlay heart rate on a right-hand bpm axis.
Show maximum and mean heart rate excluding rest: maximum of minute peaks and
mean of minute averages whose timestamps fall inside active intervals, including
interval endpoints. Boundary minutes can include adjacent activity. Do not infer
supersets from adjacency, bridge missing Sets, or infer rest from overlapping
intervals. A combined graph is uploaded only when all its members are included
in the reviewed result apply.

For example, three rounds of BikeErg → SkiErg → RowErg contain nine efforts and
produce four charts when recordings, timing and HR coverage are complete:

| True Coach Workout Item | Attached charts |
| --- | --- |
| BikeErg (first superset item) | Three-Set BikeErg comparison; full superset pace/HR timeline |
| SkiErg | Three-Set SkiErg comparison |
| RowErg | Three-Set RowErg comparison |

The combined chart appears once, alongside the first item's comparison. Each
comparison overlays that machine's three Sets; no separate per-Set HR charts
are attached for these linked items.

Heart-rate evidence comes from Dropbox Health Auto Export. Export timestamps use
Europe/London and are compared in UTC, including midnight crossings. Timing uses
the selected canonical Set finish minus its exact duration. Charts retain the
minute-precision timing caveat. Missing/incomplete HR coverage keeps the pace
timeline with an explicit HR omission; authentication/transport failures remain
errors. Unsupported interval segmentation or missing pace samples produces an
explicit omission. Unlinked cardio retains the existing per-Set HR fallback.

Graph generation is reusable through the normal `sync-hevy` review/apply flow;
use `--review-only` to inspect local PNGs before publishing. The implementation
lives in `fitness_tracker/sync_review/cardio_graphs/`: authoritative recording
loading, validation, rendering and review artifacts. No workout IDs, dates,
machine order or three-Set assumptions are hardcoded.

A generated graph that fails upload is a retryable failure: keep saved results,
withhold new Workout completion and retry the attachment. Preserve unrelated
attachments. Generated names contain source identity and content hash. The
attachment client verifies storage readiness, exact PNG bytes through the viewer
URL, and the saved True Coach attachment before completion. After all replacements
upload successfully, remove obsolete generated pace/HR attachments for fully
reviewed targets, preserving unrelated files. Keep old charts if a replacement
chart is missing; a chart that only lacks its HR overlay still replaces them.
Never clear a target with an empty replacement list. Cleanup failure is retryable
and withholds new Workout completion.

After applying, the runner fetches results and completion states again, including
untouched prescription items. HTTP success alone is insufficient. Inspect the
JSON outcome and evidence, and report IDs, imported counts, Concept2 matches or
fallback, Hevy corrections, results/completion, omissions, graphs and pending
retries. Never describe a failed or review-required Workout as synchronized.

Include a clickable True Coach review link in the user-facing completion report:
`https://app.truecoach.co/client/workouts/{workout_id}/edit`. Substitute the
verified **True Coach Workout ID**, not the Hevy UUID or a Workout Item ID.
For example: [Review the True Coach workout](https://app.truecoach.co/client/workouts/617194986/edit).

## Code ownership

`fitness_tracker/sync/hevy_workouts/` owns orchestration, import verification,
correspondence reconciliation and durable progress. `sync-hevy` and
`SyncService.sync_hevy_workouts()` use it. Existing result review/build/apply and
attachment clients remain the shared formatting and mutation primitives.
`sync-review`/`sync-apply` are lower-level tools; they do not replace the full
Concept2-before-True-Coach sequence above.

## Database adoption record — 16 September 2026

Before adoption, read-only inspection found no `alembic_version` table. A full
managed-schema comparison and primary-key check verified the baseline; this
established schema compatibility, not a historical record of migrations run.
A schema-only PostgreSQL clone passed upgrade, rollback and repeat-upgrade
checks before the live database was stamped at `d48a20260912` and upgraded in
one transaction. Existing set counts were unchanged, and `alembic check` passed.

Migration `e16a20260916` accepts already-present nullable Hevy native identity
and completion columns only when their types match. It adds the missing sync
progress table and canonical completion / original-distance evidence columns.
Autogeneration preserves the explicitly unmanaged anatomy tables and Hevy web
cache columns listed in `fitness_tracker/database/migration_scope.py`.

Local audit artifacts are in `reports/schema-preflight/`: the original metadata
snapshot `database-schema-20260916T172914Z.json`, schema-only backup
`before-alembic-baseline-20260916.dump`, and rehearsal/live bootstrap reports.
Do not stamp another database from this record; inspect its actual schema first.

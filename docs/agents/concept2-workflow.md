# Concept2 Logbook imports

The implementation reads Concept2 Online Logbook results recorded by ErgData.
Source evidence is stored independently of canonical Workout grouping. See the
[schema](../research/concept2-schema.md) and
[research](../research/concept2-ergdata.md).

## Measurement precedence

Cameron's rule: when rowing, BikeErg, or SkiErg efforts are recorded in the
Concept2 app, Concept2 is ground truth for their performed measurements.
Match the machine and ordered efforts to the completed Workout before applying
this precedence. Preserve unrelated Hevy results and logging metadata.

Concept2 source import alone does not update remote Hevy. During agent-operated
Hevy Result sync, confirmed matches must also correct Hevy measurements and each
matched Set's completion timestamp; follow the definitive
[Sync Hevy Workouts runbook](sync-hevy-workouts.md). On 11 September 2026, Hevy rounded fractional durations submitted through
its native v2 workout endpoint to whole seconds. When updating Hevy, retain the
exact Concept2 interval distances and times in the exercise notes with the
source result ID, and verify the saved workout by fetching it again.

## Authentication and preview

Use Varlock to inject `CONCEPT2_ACCESS_TOKEN`. The local setup helper prompts
without echoing and stores an encrypted reference in git-ignored `.env.local`:

```bash
uv run python scripts/setup_concept2_token.py
varlock run -- uv run fitness-tracker concept2 preview --output reports/concept2/preview.json
```

Preview makes GET requests only, does not connect to the database, and refuses
to overwrite an existing output file. It captures full result metadata and
available strokes for repeatable offline import. Optional `--result-id` selects
one source ID; `--from-date` and `--to-date` select an occurrence-date range.

## Disposable verification

```bash
uv run fitness-tracker concept2 init-sandbox --database-path reports/concept2/test.db
uv run fitness-tracker concept2 import --database-path reports/concept2/test.db --input reports/concept2/preview.json
uv run fitness-tracker concept2 inspect --database-path reports/concept2/test.db
```

`init-sandbox` only creates a new SQLite file and refuses existing paths. It
creates the current ORM schema for testing, not an Alembic history baseline.
Repeat import should report unchanged records. The database path is explicit;
otherwise database commands require `DATABASE_URL` in the process environment.

## Mapping and grouping

`register-equipment` accepts `--exercise-name`, `--equipment-name`, and
`--machine-type`. It reuses exact existing names, creates missing records, and
registers ExerciseEquipment compatibility. It does not set Exercise defaults.
For this account the existing Exercise is ID 62, named `Ski Erg` followed by a
trailing space. Preserve it instead of creating a second exercise.

`map-result --result-id LOCAL_ID --exercise-id ID --equipment-id ID` assigns a
source result and records its monitor's equipment association. Unlike the
preview/import filter, this command takes the **local** result ID shown by
`inspect`. Equipment details must contain a matching `concept2_machine_type`.
`register-equipment` supplies that field for new equipment; existing ambiguous
inventory must be resolved explicitly. Conflicting monitor assignments fail.

Canonical actions are explicit, local-only writes:

- `link-set --source-set-id ID --tracker-set-id ID` adds evidence to an existing
  Set with the same Exercise and Equipment, preserving its values.
- `populate-item --workout-item-id ID --source-set-id ID ...` inserts reviewed
  efforts into an existing **empty** Workout Item. Its Exercise must match;
  unknown equipment is filled, conflicting equipment is rejected. Prescription
  rest is preserved. Existing Sets can be linked or explicitly reconciled.
- `replace-item-measurements --workout-item-id ID --source-set-id ID ...`
  reconciles an existing performed item in execution order. Exercise, equipment,
  set count and distances must agree. It replaces distance/duration, preserves
  other Hevy fields, and marks the source links `measurements_authoritative`.
  Repeating a Hevy import restores these measurements in the same transaction;
  changed exercise/equipment/distance requires review and rolls back the import.
- `create-workout --title TEXT --source-set-id ID ...` creates one standalone
  Workout and one Workout Item from a reviewed ordered group sharing the same
  account, Exercise, and Equipment. Unknown Workout timestamps remain null.

All database commands accept `--database-path` for disposable work. They never
call Hevy or True Coach. No date-proximity matching or automatic canonical
grouping runs during source import. A changed linked interval structure or
mapped machine identity blocks refresh for review rather than moving links.

## Automatic sync

Once the schema is installed and the token is configured, `SyncService.run()`
imports Concept2 source data before its existing platform workflow. With no
token it skips Concept2. A source failure reports `concept2_status=failed` and
an overall failed outcome while independent existing steps continue.

The first version rescans all result pages and fetches details/strokes. It
performs an idempotent upsert in one transaction; a failed fetch or conflicting
linked change rolls back the batch. PostgreSQL imports use a transaction-scoped
advisory lock, including saved-preview imports. Concurrent import attempts fail
with a retry message. SQLite uniqueness/transaction checks protect disposable
imports; SQLite is not the production concurrency target.

The source responses we previewed contain no update timestamp, so no source
watermark is advanced. Source records and mappings are preserved on repeated
imports. New results remain unlinked until reviewed. Run targeted imports with:

```bash
varlock run -- uv run fitness-tracker concept2 import
varlock run -- uv run fitness-tracker concept2 reconcile
```

Reconciliation checks known IDs and reports `missing_or_inaccessible` results
for review. A 404 is not proof of deletion: access/account changes may also be
responsible. It never deletes local records. Authentication or transport errors
fail reconciliation instead of marking everything missing.

## Migration and rollout

Migration `c2a910202601` adds Concept2Monitor, Concept2Result, Concept2ResultSet,
and changes tracker `Sets.duration_seconds` to `Numeric(12,3)`. The ORM returns
numeric durations as floats for compatibility with existing consumers; native
Concept2 tenths remain exact integers. Integer-only Hevy request models reject
fractional durations, rather than silently truncating them. True Coach result
reviews overlay authoritative Concept2 measurements after validating Hevy
metadata, with explicit source IDs and original Hevy measurements in the plan.
The unified `sync-hevy` workflow corrects remote Hevy measurements and each
matched Set completion timestamp before True Coach updates. The result overlay
uses the earlier Hevy/Concept2 completion time and exact Concept2 pace. See the definitive
[correction rules](sync-hevy-workouts.md#concept2-matching-and-corrections).

Downgrade refuses populated Concept2 tables or fractional canonical durations.
It must not silently delete source evidence or truncate performed times.

The original preflight found no Alembic version table, so the September 10
rollout used the narrow `reports/concept2/migration.sql` script. That rollout is
complete. On 16 September the database was verified and brought under Alembic;
use the [current database guidance](sync-hevy-workouts.md#database-readiness)
for subsequent migrations. Do not replay the old manual migration.

Recheck the chosen Workout Item before adding canonical Sets: it may have
changed since preview. Do not run the full `main.py` workflow as a deployment
check, because that also mutates other platforms.

On 10 September 2026, Cameron authorized the live sequence below. The narrow
migration was applied, Hevy workout `54da21bb-dc09-4b11-a86f-dcee0f2b47a6`
was imported with all 17 items, and Workout Item 9667 was reconciled to the
three Concept2 efforts (400m / 97.7s, 300m / 76.2s, 200m / 49.5s).
All 17 True Coach result texts were then applied and fetched again to verify
exact agreement; workout 616988762 is completed. Before/after evidence lives
in `reports/concept2/today-reconciled/`. Heart-rate graphs were omitted because
local Apple Health coverage was incomplete.

## Completed workout reconciliation

Follow [Sync Hevy Workouts](sync-hevy-workouts.md) for the authoritative sequence,
matching rules, Hevy corrections, completion timestamps, True Coach results,
graph attachments, and failure handling. This document describes Concept2 tools
and historical implementation evidence, not a competing sync procedure.

## Pace PNG generation

The commands in this section generate **standalone review charts**. Automatic
`sync-hevy` charts use the [runbook's cardio graph rules](sync-hevy-workouts.md#cardio-graphs-and-verification):
one Set comparison per linked Workout Item and one combined pace/HR timeline
per supported superset. Their renderer lives in
`fitness_tracker/sync_review/cardio_graphs/`. Changing a standalone chart's
style does not change automatic sync rendering.

`fitness_tracker.sync.concept2_tracker.graphs.generate_pace_graph(documents, output)`
turns recorded Concept2 efforts into one PNG with a shared-scale panel per effort.
The Python API preserves the supplied execution order. It uses raw stroke pace,
a three-stroke median, aggregate average pace, finish times and optional average
stroke rate. The layout adjusts to the number of efforts and uses a plain session
heading. No PDF is generated and existing output files are never overwritten.

```python
import json
from pathlib import Path

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.sync.concept2_tracker.graphs import generate_pace_graph

records = json.loads(Path("reports/concept2/implementation-preview.json").read_text())
documents = [
    ResultDocument.parse(record["raw_result"], record["raw_strokes"])
    for record in records
]
documents.sort(key=lambda document: document.result.date)
generate_pace_graph(documents, Path("reports/skierg-session.png"))
```

The same operation is available without credentials or database access:

```bash
uv run fitness-tracker concept2 graph \
  --input reports/concept2/implementation-preview.json \
  --output reports/skierg-session.png
```

The CLI sorts a saved preview chronologically. For database-backed use, construct
`ResultDocument` objects from the selected `Concept2Result.raw_result` and
`raw_strokes` fields in reviewed Set order and pass them to the Python function.

The first version supports continuous rowing and SkiErg results from one account,
machine type, local day and timezone. It rejects duplicate entries, missing pace
samples, non-increasing/out-of-range stroke times, and interval entries that need
explicit stroke segmentation. Zero pace readings are gaps, not zero-second pace.
The function generates the file; attaching it remains a separate workflow step.

### Detailed BikeErg review with heart rate

Use the reusable `detailed-bike` style for one continuous BikeErg
`FixedDistanceSplits` result. It renders pace in min/km, cadence in rpm, the
opening ten seconds, source splits, exact finish time, and monitor identity.
Pace and cadence retain pale raw readings beneath a 15-sample median. Axis
bounds expand to include the recorded values; split distances and totals come
from the source rather than a fixed 25 km template.

```bash
uv run fitness-tracker concept2 graph \
  --style detailed-bike \
  --input reports/concept2/preview.json \
  --output reports/concept2/bike-review.png \
  --title "Steady State" \
  --heart-rate-csv reports/selected-cardio-review.csv \
  --heart-rate-start 2026-09-12T05:56:33.013000+00:00
```

For a linked BikeErg Set, select its reviewed item and Set from `plan.json`.
Check that the Set's `measurement_source.result_id` matches the Concept2 result
in the command's input. The command does not infer that match from dates.

Automatic comparison charts do not have per-Set HR CSVs. When a superset timeline
has HR coverage, its CSV has the same stem as its graph `file` and contains the
**whole superset**, including other efforts and rest. To use it here:

1. Find the `concept2_superset` graph whose `source_hevy_workout_item_ids`
   includes the selected item, and open its matching CSV.
2. Calculate the selected Set's start as its reviewed `completed_at` minus its
   exact `duration_seconds`. Use this start for `--heart-rate-start`; the
   superset graph's `start` is only suitable if it is also this Set's start.
3. Write a separate CSV containing only rows whose `time` is between that Set's
   start and finish, inclusive. Preserve the timezone-aware `time` and the
   `min`, `max`, `mean` columns; leave the original superset CSV intact.
4. Pass the selected-effort CSV to `--heart-rate-csv`. Do not pass the unfiltered
   superset CSV or fill gaps in its samples.

An existing per-Set HR export may be used directly after verifying that it
matches the selected effort and interval. If no matching export is available,
omit both heart-rate options to generate a pace/cadence review without HR.

The orange HR trace is drawn on the pace panel's right axis. Its band shows
minute minimum/maximum values. The displayed mean is the unweighted average of
minute means; the maximum is the highest minute maximum. The image states that
alignment is approximate and boundary minutes may include adjacent activity.
CSV timestamps must have timezones, increase at one-minute intervals, and
cover the reviewed duration without gaps. Missing, duplicate, non-finite or
inconsistent values are rejected. A source split total may differ by up to one
tenth per split; the exact Concept2 total remains authoritative and both totals
are displayed.

This command is offline, requires no credentials, and refuses to overwrite an
existing PNG. Its public Python interface is `generate_bike_review` with
`BikeReviewOptions` in `fitness_tracker.sync.concept2_tracker.bike_graph`.
Review the rendered PNG before attaching it to True Coach. For replacement,
retain the existing generated attachment's slot prefix and append the new
image's SHA-256; `TrueCoachAttachments.attach_graph` then replaces that slot
while preserving other attachments and result text. A later automatic sync
regenerates its comparison/superset layout and can remove standalone images
using generated chart filenames during obsolete-chart cleanup. Publishing a
standalone image does not change the automatic Result sync layout.

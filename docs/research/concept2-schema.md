# Concept2 schema draft

Status: implemented in the working tree; live migration and import pending.
See [operational commands](../agents/concept2-workflow.md). This refines the source
storage/linking proposal in [the integration plan](concept2-integration-plan.md)
using the three results previewed on 10 September 2026.

## Model

Reuse Exercise, Equipment, ExerciseEquipment, Workout, WorkoutItem, and Sets.
Add Concept2Monitor, Concept2Result, and Concept2ResultSet. The source Set table
supports both one continuous effort and multiple real work intervals per result.

```mermaid
erDiagram
    Exercise ||--o{ ExerciseEquipment : permits
    Equipment ||--o{ ExerciseEquipment : supports
    Equipment o|--o{ Concept2Monitor : currently_identified_by
    Concept2Monitor o|--o{ Concept2Result : recorded_on
    Exercise o|--o{ Concept2Result : mapped_to
    Equipment o|--o{ Concept2Result : performed_on
    Concept2Result ||--o{ Concept2ResultSet : contains
    Sets o|--o| Concept2ResultSet : links_source_evidence
    Workout ||--o{ WorkoutItem : contains
    Exercise ||--o{ WorkoutItem : performed_as
    Equipment o|--o{ WorkoutItem : used
    WorkoutItem ||--o{ Sets : contains
```

The Exercise describes the activity; Equipment identifies the physical setup.
A monitor identifies a device attached to that setup. Result-to-Equipment links
record the resolved equipment for that performance, so changing a monitor's
current equipment association does not rewrite history.

## Existing tables

| Table | Use |
| --- | --- |
| `Exercise` | Reuse the existing SkiErg exercise if present; otherwise create one. No separate exercise for each machine, distance, or drag factor. |
| `Equipment` | One record for the particular SkiErg, with a user-chosen name. Proposed `loading_type=air_resistance`; base-weight fields remain null. Manufacturer/model facts belong in `details`. |
| `ExerciseEquipment` | Existing `(exercise_id, equipment_id)` composite key records compatibility. |
| `WorkoutItem` | Existing `exercise_id` and `equipment_id` record the activity and equipment used in that Workout. |
| `Sets` | Existing distance and duration record each performed effort. Change `duration_seconds` from Integer to `Numeric(12,3)` to preserve fractional results. |

Exercise defaults remain optional: a monitor match identifies actual equipment
without making it the default for every future SkiErg performance.

## New: Concept2Monitor

| Column | Type / constraint | Meaning |
| --- | --- | --- |
| `serial_number` | Text, primary key | Treat the source identifier as text. |
| `equipment_id` | Nullable FK → Equipment, restrict delete | Reviewed current association with a physical setup. |

Firmware and PM version stay in each result's metadata as observations at the
time of recording. They need not be duplicated on the monitor record.
Missing serial numbers produce a null result reference, not an invented monitor.

## New: Concept2Result

| Column | Type / constraint | Meaning |
| --- | --- | --- |
| `id` | Integer, primary key | Local source-record identity. |
| `source_user_id` | BigInteger, required | Logbook account identity. |
| `source_result_id` | BigInteger, required | Logbook result identity. |
| `monitor_serial_number` | Nullable FK → Concept2Monitor, restrict delete | Recorded monitor. |
| `exercise_id` | Nullable FK → Exercise, restrict delete | Resolved local exercise; null while unmapped. |
| `equipment_id` | Nullable FK → Equipment, restrict delete | Resolved equipment for this performance; null while unknown. |
| `machine_type` | Text, required | Native type such as `skierg`, retained even before exercise mapping. |
| `workout_type` | Text, required | Native continuous/split/interval classification. |
| `ended_at_local` | Timestamp without timezone, required | Original source workout end datetime. |
| `timezone_name` | Nullable Text | Source timezone, if supplied. |
| `ended_at_utc` | Nullable Timestamp with timezone | Source UTC datetime, if supplied. |
| `distance_meters` | Integer, required, >= 0 | Source total work distance. |
| `duration_tenths` | Integer, required, >= 0 | Source total work duration, exact native units. |
| `drag_factor` | Nullable Integer | Measured result-level value, not a fixed Equipment attribute. |
| `raw_result` | JSON, required | Complete result including splits, rest, metrics, and metadata, excluding the separately stored strokes resource. |
| `raw_strokes` | Nullable JSON | Complete strokes resource in its returned shape. |
| `stroke_fetch_state` | Text check: `pending`, `available`, `unavailable` | Distinguish unfetched detail from confirmed absence. |
| `imported_at` | Timestamp with timezone, required | First successful local import time. |
| `last_fetched_at` | Timestamp with timezone, required | Last successful result fetch; not a source update watermark. |

Unique constraint: `(source_user_id, source_result_id)`. Index monitor serial,
exercise/equipment foreign keys, and workout end UTC for lookups. A check pairs
`available` with non-null `raw_strokes`, and the other states with null strokes.
A failed refresh preserves previous data/state; record the failure in the sync
report rather than turning it into a successful absence.

The preview exposed no source update timestamp. Do not label local fetch time
as `source_updated_at` or feed it into the existing source-watermark checkpoint.

## New: Concept2ResultSet

| Column | Type / constraint | Meaning |
| --- | --- | --- |
| `id` | Integer, primary key | Local identity of one source work effort. |
| `result_id` | Required FK → Concept2Result, restrict delete | Owning source result. |
| `position` | Integer, required, >= 0 | Zero-based work-effort position. |
| `tracker_set_id` | Nullable unique FK → Sets, restrict delete | Explicit link to one canonical Set. |
| `distance_meters` | Integer, required, >= 0 | This effort's work distance. |
| `duration_tenths` | Integer, required, >= 0 | This effort's work duration. |
| `rest_duration_tenths` | Nullable Integer, >= 0 | Source-reported recovery for a real interval, when present. |

Unique constraint: `(result_id, position)`. Continuous work produces one row at
position 0. Actual intervals produce one row per work interval, without an
additional aggregate Set. Continuous 100 m splits remain in `raw_result` and
never create additional Sets. Unsupported result structures remain imported as
source results with no normalized Sets until mapping is supported.

## Your preview mapped into this draft

Proposed grouping, assuming the three efforts belong to the same Workout:

```text
Exercise: SkiErg
Equipment: Concept2 SkiErg [name to confirm]
  Monitor: 432078698 (observed PM5)

Workout: 10 September training
  Workout Item: SkiErg, using that Equipment
    Set 1: 400 m, 97.700 s  ← result 120424922 / source Set 0
    Set 2: 300 m, 76.200 s  ← result 120425006 / source Set 0
    Set 3: 200 m, 49.500 s  ← result 120425058 / source Set 0
```

All three results map to that Exercise and Equipment. Their drag factors remain
154, 154, and 155 respectively. Their source records retain 63, 47, and 33
stroke samples. These are observed values, not seed data to apply automatically.

## Linking and update rules

- Map source machine type to an existing Exercise explicitly. A monitor mapping
  alone must not determine the activity: the reported machine type must agree.
- Validate the ExerciseEquipment association and consistency between resolved
  source exercise/equipment and the linked Set's Workout Item in the linking
  transaction. Ordinary foreign keys cannot enforce that cross-table rule.
- A source Set can enrich an existing Hevy-backed tracker Set. Keep both source
  links; avoid inserting another canonical effort merely because another app
  recorded it. Linking alone does not overwrite canonical values.
- Multiple results can link to different Sets of one Workout Item. Do not also
  store `workout_id` or `workout_item_id` on the result: derive them through the
  Set links and avoid inconsistent duplicate relationships.
- If equipment changes within an exercise block, use separate Workout Items,
  matching the current item-level Equipment model.
- Re-import updates source rows in place and preserves reviewed links. A source
  edit that changes interval count/order requires reconciliation before existing
  position-based links are reused. Never silently move a link to another effort.
- Source deletion and canonical overwrites remain explicit reviewed actions.
  Restricting deletes protects linked evidence until that workflow is defined.
- Missing timestamps stay unknown. Do not infer measured rest from gaps between
  minute-aligned end timestamps or from the Workout Item's prescribed rest timer.

## Implementation boundary

This is three new source tables and one canonical duration-type change; no new
exercise or equipment framework. Validate decimal duration handling in tracker
readers and external serializers before migration; integer-only destinations
need an explicit conversion policy. Existing schema-history reconciliation is
also required before live migration, as noted in the
[equipment schema documentation](../agents/equipment-schema.md).

API interpretation follows the [Concept2 metadata and result documentation](https://log.concept2.com/developers/documentation/):
the serial identifies the monitor, metadata is optional, and splits are distinct
from work intervals. See also [research findings](concept2-ergdata.md).

### Reviewed measurement precedence

`Concept2ResultSet.measurements_authoritative` defaults to false. A plain evidence
link does not overwrite a canonical Set. Explicit reconciliation of an existing
Workout Item marks reviewed source efforts authoritative and replaces its distance
and duration, retaining Hevy's other fields. Hevy refreshes restore those source
measurements transactionally. True Coach reviews use the same authoritative links
and retain the original Hevy measurements in the review artifact.

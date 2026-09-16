# Equipment database schema

The first implementation deliberately uses one `Equipment` table and a nullable
`WorkoutItem.equipment_id` foreign key. `Exercise.default_equipment_id` supplies
the default for new imported Workout Items. `ExerciseEquipment` now lists
compatible equipment independently of both defaults and actual use. The Athlete
approved this design on 2026-09-06. Add further structure when actual equipment
use requires it.

## Equipment

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | integer PK | Generated equipment identity |
| `name` | text, required | Athlete-facing name |
| `loading_type` | text, required | E.g. `plate_loaded` |
| `base_weight_kg` | numeric(12,3), nullable | Unloaded equipment mass; null means unknown |
| `logged_weight_includes_base` | boolean, nullable | Whether recorded kilograms include that mass; null means unknown |
| `details` | JSON, required | Equipment-specific facts; ORM defaults to an empty object |

`WorkoutItem.equipment_id` optionally references `Equipment.id`. The ORM exposes
`WorkoutItem.equipment`. Deleting referenced equipment is restricted. Adding the
schema does not assign existing Workout Items, and Set weights remain on `Sets.weight_kg`.
Equipment knowledge belongs to the tracker; it is not added to Hevy exercise
metadata.

## Compatible equipment and load options

`ExerciseEquipment` has just two columns: `exercise_id` and `equipment_id`.
Together they are the primary key, preventing duplicate choices. Both are
foreign keys; deleting an Exercise or Equipment removes its compatibility rows.
The existing restrictions protecting defaults and performed equipment still
apply. The ORM exposes `Exercise.equipment_options` as a collection of Equipment.
Adding or removing an option does not change an Exercise default or any Workout
Item. Defaults and performed use are not constrained to the compatibility list.

The initial seed contains 123 distinct pairs from existing defaults, recorded
equipment assignments, and the Athlete-confirmed upright-row options. Exercise
383 (Rope Cable Upright Row) can use equipment 11 (Functional Trainer) or 13
(Adjustable Pulley MS24). Its default stays null, and Thursday's Workout Item
9584 stays assigned to equipment 13. Other existing defaults were preserved.

Selectable logged loads use the existing `Equipment.details` JSON:

```json
{
  "logged_weight_options_kg": [10, 12.5, 17, 19.5, 21.5, 24, 26, 28.5],
  "weight_options_complete": false
}
```

This was the Functional Trainer's initial observed partial list from confirmed
assignments; the MS24 initially had `[33]`, subsequently corrected to 34. These are
logged kilograms, not an inferred physical stack sequence. Other equipment's
existing detail keys are unchanged. There is no separate stack table.

A missing weight in an incomplete list cannot eliminate a compatible machine.
Matching must respect logging basis and explicit assignments, and leave
ambiguous or unsupported matches unresolved. The schema addition itself did not
implement inference; the later confirmed-sequence backfill is documented below.

Migration `93e41a8b027c` creates the table only; seed data and observed options
were applied separately in the same transaction on this existing database.
Audit: `reports/equipment/compatibility/20260906T144510Z/`.

## Initial sled record

```json
{
  "name": "BLK BOX Dog Sled",
  "loading_type": "plate_loaded",
  "base_weight_kg": 32,
  "logged_weight_includes_base": false,
  "details": {
    "plate_sizes_kg": [1.25, 2.5, 5, 10, 15, 20, 25]
  }
}
```

The Athlete supplied the 32 kg specification and plate sizes, and confirmed the
new plates-only logging convention. A linked Set recorded at 120 kg therefore
represents 120 kg of plates and 152 kg of total sled mass. Total mass is derived,
not separately stored or automatically substituted into Set weights. It is not
measured pushing/pulling force. No calculator integration is implemented yet.

Push and pull are separate Exercises that can reference the same equipment.
Different weights do not require different equipment records. Plate sizes do
not establish a universal progression increment without a loading arrangement.

## Historical assignments

The historical weight conversion is separate and incomplete in Hevy. Do not
assign all historical sled blocks to the plates-only convention automatically.
Verify the actual Set weights and source links first, particularly where a block
contains a mixture of corrected and unresolved entries. Keep ambiguous blocks
unassigned. The correction audit is under
`reports/equipment/sled-history/20260906T094814Z/apply-plates-only/`.

Subsequent Athlete-authorized database assignments linked 83 sled Workout Items
to equipment ID 1, including the explicitly approved 1 July item. Their audit is
under `reports/equipment/sled-equipment-assignments/`. This does not resolve the
separate pending Hevy corrections.

An equipment link describes one resolved exercise block. Do not use one link for
every movement of a mixed Circuit. Per-Set overrides, versioned profiles and
assignment audit tables are deferred. Ordinary source refresh must not populate
or reset the tracker-owned equipment link based on an exercise name.

## Exercise defaults and dumbbells

`Exercise.default_equipment_id` is a nullable FK to `Equipment.id`; the ORM
relationship is `Exercise.default_equipment`. Deleting referenced equipment is
restricted. The True Coach-to-tracker SQL insertion copies this value into new
Workout Items. Mixed circuits and exercises without defaults remain unassigned.
Existing assignments, including explicit overrides, are preserved when defaults
change or the import runs again. Raw/manual inserts must supply their chosen
equipment explicitly; there is no database trigger or dynamic read-time fallback.

The `Dumbbells` record is equipment ID 2, with `loading_type=fixed_weight`, null
base fields, and `details.recording_basis=per_dumbbell`. Its 34 available weights
in `details.available_weights_kg` are the sorted union of the three confirmed
collections. A recorded 20 kg means one 20 kg dumbbell, even when two are used.

Initial defaults were set for 77 reviewed dumbbell Exercises and the three sled
Exercises. No existing Workout Item was reassigned by that operation. See
`reports/equipment/exercise-defaults/` for the selected Exercise IDs and backups.
New Exercise definitions start without a default until one is chosen.

## Resistance bands

Equipment ID 3 is `Resistance Bands`, with `loading_type=elastic`, null base
fields, and `details.recording_basis=band_identifier`. Each entry in
`details.variants` stores `colour`, `length_mm`, `width_mm`,
`rated_resistance_kg` (minimum/maximum), and `logged_weight_kg`.

The Athlete confirmed these logged identifiers: red 18, black 25, purple 37,
green 57. These identify the selected band; they are not measured resistance.
Bands can assist or resist depending on the Exercise. No numeric progression
or force conversion is implemented. Other historical values remain unresolved.

Defaults were assigned to 22 Exercises identified as resistance-band exercises
in their linked Hevy templates. Lateral Banded Walk remains without a default
because its band type is unconfirmed; Banded Dumbbell RDL retains its Dumbbells
default. Existing Workout Items and all Set weights were preserved. The audit
is under `reports/equipment/resistance-bands/`. No schema migration was needed.

The Athlete subsequently identified mistyped band values: 17 means red (18),
24 means black (25), and 30 or 37.5 means purple (37). These corrections were
applied to 71 band Sets in both the local Hevy cache and tracker, across 26
source workouts. Original rows and source identifiers are backed up under
`reports/equipment/resistance-bands/corrections-20260906T114802Z/`.
Only weights changed; completion times and other fields were preserved.
Remote Hevy corrections remain pending. Other values, including 10 and zero,
were not inferred or changed.

The Athlete confirmed the red band for Standing Pallof Press (Exercise 452)
on 1 September 2026. Workout Item 9554 now references Resistance Bands (3),
and `(452,3)` is listed in `ExerciseEquipment`. All three Sets retain 18 as
the red-band identifier. On the Athlete's subsequent request, the Exercise now
defaults to Resistance Bands (3); this does not prescribe a default band colour
or weight. Other performances were not assigned.
Audit: `reports/equipment/resistance-bands/pallof-20260906T204339Z/`.

## Slam balls

Equipment ID 4 is `Slam Balls`, with `loading_type=fixed_weight`, null base fields,
and `details` containing `recording_basis=per_ball` and
`available_weights_kg=[3,6,9,12,15]`.

Defaults are set for Slam Ball, Burpee Slam Ball, and Half Kneeling Around the
World Med Ball Slams. The 45 historical Workout Items whose Set weights and
source identities matched the inventory were assigned to this equipment,
covering 138 Sets. The other 76 items lack Hevy Set links and remain unassigned.
No Set values changed. Audit: `reports/equipment/slam-balls/`.

The Athlete subsequently confirmed that the three medicine-ball squeeze
Exercises (334, 341 and 348) use these same balls. Their defaults and all 63
corresponding historical Workout Items were assigned to Slam Balls, covering
163 Sets, with existing weights (including blanks) preserved. Slam Balls now
has six Exercise defaults and 108 assigned Workout Items covering 301 Sets.
Swiss-ball and kettlebell Exercises are separate equipment.

## Barbell

Equipment ID 5 is `Barbell (20 kg)`, with `loading_type=plate_loaded`,
`base_weight_kg=20`, `logged_weight_includes_base=true`, and
`details.plate_sizes_kg=[1.25,2.5,5,10,15,20,25]`. The Athlete confirmed that
bench-press weights include the 20 kg bar: 100 kg logged means 80 kg of plates
plus the bar.

Barbell Bench Press (Exercise 89) defaults to this equipment. Its 1 September
2026 Workout Item (9549) is assigned, with all five Set weights preserved:
60, 80, 100, 100 and 100 kg. Other barbell Exercises remain unassigned until
confirmed; landmine press uses the separate setup below.
Audit: `reports/equipment/barbell/20260906T124416Z/`. No Hevy changes were needed.

## Landmine

Equipment ID 6 is `Landmine`, with `loading_type=plate_loaded`,
`logged_weight_includes_base=false`, and
`details.plate_sizes_kg=[1.25,2.5,5,10,15,20,25]`. Its base weight remains null
because the bar used in this setup has not been confirmed. The Athlete confirmed
that single-arm landmine press weights mean plates only. This setup has its own
equipment record because its logging convention differs from bench press.
Recorded plate mass does not establish resistance at the handle.

Single Arm Landmine Press (Exercise 448) defaults to this equipment. Its
3 September 2026 Workout Item (9580) is assigned, with all three Sets preserved
at their existing 20 or 30 kg. Landmine Oblique Twist remains unassigned.
Audit: `reports/equipment/landmine/20260906T124601Z/`. No Hevy changes were needed.

## Kettlebells

Equipment ID 7 is `Kettlebells`, with `loading_type=fixed_weight`, null base
fields, and `details` containing `recording_basis=per_kettlebell` and
`available_weights_kg=[8,10,12,16,20,24]`, as supplied by the Athlete.

The Athlete confirmed that Kettlebell Side Bend (Exercise 15) and Half Kneeling
Bottom Up Press (Exercise 88) each use one kettlebell. Both now default to this
equipment. Their Workout Items from 1 and 3 September 2026 (9555 and 9576) are
assigned, with all six Sets preserved at 24 kg and 12 kg respectively. Other
kettlebell Exercises and earlier Workout Items were not assigned in this review.
Audit: `reports/equipment/kettlebells/20260906T124811Z/`. No Hevy changes were needed.

## New leg extension

Equipment ID 8 is `Matrix Aura G3-S71 Leg Extension (new)`, with
`loading_type=selectorized` and null base fields. Its `details` records
`manufacturer=Matrix`, `model=G3-S71`, `confirmed_stack_labels_lb=[10,25,40]`,
`stack_labels_complete=false`, and `likely_stack_max_lb=250`. The starting labels
are Athlete-confirmed; the maximum remains tentative. No full stack sequence,
pulley ratio, unloaded resistance, or conversion from stack setting to force
at the pad is inferred.

The Athlete confirmed this machine for the 3 September 2026 leg extension.
Seated Knee Extension (Exercise 25, linked to Hevy Leg Extension) now defaults
to it, and Workout Item 9582 is assigned. All three Sets remain at 59 kg; no
specific pound setting or add-on selection was inferred from that value. Earlier
leg extensions remain unassigned because they may have used the old machine.
Audit: `reports/equipment/leg-extension-new/20260906T124948Z/`. No Hevy changes were needed.

## Incline chest press

Equipment ID 9 is `Matrix Magnum MG-PL14 Incline Bench Press`, with
`loading_type=plate_loaded`, `base_weight_kg=null`, and
`logged_weight_includes_base=false`. Its `details` records
`manufacturer=Matrix`, `model=MG-PL14`, and
`plate_sizes_kg=[1.25,2.5,5,10,15,20,25]`, plus
`recording_basis=combined_plates`. The Athlete confirmed that 100 kg logged means
50 kg of plates on each side, excluding starting resistance. Published starting
resistance is not used as base mass or added to logged weights.

The Athlete confirmed this machine for the 3 September 2026 incline chest press.
Incline Chest Press Machine (Exercise 398) now defaults to it, and Workout Item
9581 is assigned. All three Sets retain their recorded 50 or 100 kg. Earlier
Workout Items were not assigned in this review.
Audit: `reports/equipment/incline-chest-press/20260906T125146Z/`.
Logging confirmation: `reports/equipment/incline-chest-press/logging-20260906T125244Z/`.
No Hevy changes were needed.

## Arm curl

Equipment ID 10 is `Matrix Aura G3-S40 Arm Curl`, with
`loading_type=selectorized`, null base fields, and `details` containing
`manufacturer=Matrix` and `model=G3-S40`. Installed stack labels, add-ons and
the mapping from those labels to logged weights remain unconfirmed. No force
ratio or starting resistance is inferred.

The Athlete confirmed this machine for the 2 September 2026 single-arm preacher
curl. Tracker Exercise 384 (`Precher Curl`, linked to the single-arm Hevy
template) now defaults to it, and Workout Item 9564 is assigned. Both Sets
remain at 23 and 32 kg. Other preacher-curl Exercises and earlier Workout Items
were not assigned in this review.
Audit: `reports/equipment/arm-curl/20260906T125355Z/`. No Hevy changes were needed.

## Separate functional trainer

Equipment ID 11 is `Matrix Aura Functional Trainer`, with
`loading_type=selectorized`, null base fields, and `details` containing
`manufacturer=Matrix`, `model_family=G3-MSFT300/400`, `machine_kind=cable`,
`recording_basis=per_cable`, and the Athlete-supplied product URL. The Athlete
confirmed that the straight-arm pulldowns and face pulls each used one cable,
with the selection on that side logged as the weight. For faceaway double cable
curls, the Athlete also confirmed per-side logging when using both cables.
The main logged-load sequence and rounding were subsequently confirmed below.
The exact installed variant and maximum remain unconfirmed.
Published ratios are not applied to logged weights.

The Athlete confirmed this separate trainer for the 2 September 2026
straight-arm pulldowns and face pulls. Straight Arm Pushdown (Exercise 35) and
Face Pull (Exercise 38) now default to it. Workout Items 9560 and 9561 are
assigned, with their six Sets preserved at 24, 26 and 28.5 kg for each Exercise.
Other cable Exercises and historical Workout Items remain unassigned in this
review, including Thursday's Face Pull item without a Hevy block link.
Audit: `reports/equipment/functional-trainer/20260906T125526Z/`.
Logging confirmation: `reports/equipment/functional-trainer/logging-20260906T125716Z/`.
No Hevy changes were needed.

The Athlete also confirmed this trainer for Wednesday's Half Kneeling Cable
Pallof Press (Exercise 456), Rope Hammer Curl (396), and Single Arm Half Kneeling
Lat Pulldown (73). Their defaults and Workout Items 9562, 9563 and 9569 now
reference equipment 11. All ten Sets are unchanged: 10 kg for Pallof presses,
17/19.5/21.5 kg for hammer curls, and 19.5/21.5/24 kg for pulldowns. This brings
the trainer to five Exercise defaults and five assigned Workout Items.
Audit: `reports/equipment/functional-trainer/assignments-20260906T130102Z/`.

Faceaway Double Cable Bicep Curl (Exercise 358) also defaults to this trainer,
and its 2 September Workout Item 9568 is assigned. The Athlete confirmed that
the logged 10 or 12.5 kg is the selection on each side when using both cables.
All six Sets are unchanged; recorded weights are not doubled. The trainer now
has six Exercise defaults and six assigned Workout Items covering 22 Sets.
Audit: `reports/equipment/functional-trainer/faceaway-curls-20260906T130230Z/`.

On 7 September, the Athlete confirmed that both the Functional Trainer (11)
and Adjustable Pulley MS24 (13) are compatible with Straight Arm Pushdown (35),
Face Pull (38), Single Arm Half Kneeling Lat Pulldown (73), Faceaway Double Cable
Bicep Curl (358), Rope Hammer Curl (396), and Half Kneeling Cable Pallof Press
(456). Six MS24 compatibility rows were added. Existing defaults and historical
assignments were preserved; compatibility does not identify past machine use.
Audit: `reports/equipment/pulley-compatibility/20260907T042144Z/`.

The Athlete subsequently confirmed both pulley setups for the reviewed cable
curls, triceps exercises, lateral raise, low-to-high fly, chop, side bends,
quadruped rotation, pull-through, B-stance RDL, wrist extension and wide bent-over
row. Forty compatibility rows were added across 20 Exercise records:
5, 10, 37, 39, 41, 42, 57, 86, 93, 233, 251, 260, 280, 372, 385, 390, 403,
431, 437 and 458. This includes both Faceaway Bicep Curl name variants.
Defaults and historical assignments were preserved. Dedicated lat pulldowns,
seated rows, TRX Face Pull, and the ambiguously mapped Forearm Curl were not
included in this confirmation.
Audit: `reports/equipment/pulley-compatibility/20260907T042437Z/`.

## Five-stack multi-station

Equipment ID 12 is `Five-Stack Cable Crossover`, with
`loading_type=selectorized`, null base fields, and `details` containing
`manufacturer=Matrix`, `model_family=G3-MS50`, `machine_kind=multi_station`, and
the Athlete-supplied product URL. This is the parent machine; individual cable
station assignments use the child record below. No crossover-specific stack or
pulley ratio is assumed for the parent.

Equipment ID 13 is `Adjustable Pulley (MS24)`, with
`loading_type=selectorized`, null base fields, and `details` containing
`parent_equipment_id=12`, `manufacturer=Matrix`, `model=MS24`, `machine_kind=cable`, and
`inventory_id=matrix-aura-five-stack-1-crossover`. The parent reference is kept
in the existing JSON details for now; it is not a database-enforced foreign key.
The main load sequence and logging basis were subsequently confirmed below.

The Athlete corrected the initial assignment: Rope Cable Upright Row (Exercise
383) has no equipment default. Its 3 September Workout Item 9584 references
child equipment 13, preserving its one Set at 33 kg. A confirmed historical
machine choice does not by itself establish a default for future upright rows.
Other Exercises and historical Workout Items were not changed by this correction.
Initial audit: `reports/equipment/five-stack/20260906T130515Z/`.
Correction: `reports/equipment/five-stack/crossover-child-20260906T130759Z/`.
No Hevy changes were needed.

## Lat pulldown station

Equipment ID 16 is `Lat Pulldown (MS51)`, with `loading_type=selectorized`,
null base fields, and `details` containing `parent_equipment_id=12`,
`manufacturer=Matrix`, `model=MS51`, and `machine_kind=lat_pulldown`.
It is a child of the Five-Stack Cable Crossover, separate from its MS24 pulley.

The Athlete confirmed it for Lat Pulldown (Exercise 76) and Supinated Lat
Pulldown (232). Both now list equipment 16 in `ExerciseEquipment`. Defaults
were initially null; the subsequent historical review below sets the MS51 default
and verified assignments. Stack options, logging
basis and transmission ratio remain unconfirmed.
Audit: `reports/equipment/lat-pulldown-ms51/`. No Hevy changes were made.

## Low row station

Equipment ID 17 is `Low Row (MS53)`, with `loading_type=selectorized`, null
base fields, and `details` containing `parent_equipment_id=12`,
`manufacturer=Matrix`, `model=MS53`, and `machine_kind=low_row`. It is a child
of the Five-Stack Cable Crossover, separate from the MS24 and MS51 stations.

The Athlete confirmed it for Single Arm Seated Row (Exercise 31) and Wide Grip
Seated Row (264). Both now list equipment 17 in `ExerciseEquipment`. Existing
defaults and historical assignments were initially unchanged; the subsequent
review below sets the MS53 default and verified assignments. Stack options, logging basis
and transmission ratio remain unconfirmed.
Audit: `reports/equipment/low-row-ms53/`. No Hevy changes were made.

## Historical cable assignments and station defaults

On 7 September, the Athlete requested historical review of all exercises
compatible with equipment 11, 13, 16 or 17, and defaults for MS51 and MS53.
Lat Pulldown (76) and Supinated Lat Pulldown (232) now default to MS51 (16).
Single Arm Seated Row (31) and Wide Grip Seated Row (264) default to MS53 (17).

Of 972 Workout Items reviewed, 42 were assigned to MS51 and 28 to MS53 based on
the Athlete's station confirmations and verified Exercise, Workout and Set
source identities and weights. The 70 items cover 296 Sets. Seven existing
assignments were preserved. All tracker and cached Hevy Set rows were unchanged.

Another 493 items had usable source links but ambiguous shared-pulley identity;
incomplete weight lists cannot rule out either machine. The remaining 402 items
have missing or conflicting source evidence, including entries with no tracker
Sets, and remain unassigned. A source note saying “End Pulley” was not treated
as a unique station identifier. No automatic inference or Hevy writes were run.
Audit: `reports/equipment/historical-cable-review/20260907T042830Z/`.

## Confirmed pulley sequences and historical matching

On 7 September the Athlete confirmed the MS24 and Functional Trainer load
sequences previously recorded as candidates in `equipment.json`. MS24 uses
whole 5 lb steps through 100 lb; the Functional Trainer uses 2.5 + 5n lb.
Logged kilograms use conversion from pounds rounded to the nearest 0.5 kg.
These are recorded selections, with no further pulley-ratio division.

Both Equipment records now carry `details.confirmed_load_sequence` with unit,
step, offset, maximum (null for the Functional Trainer), rounding increment and
confirmation date. Their `logged_weight_options_kg` lists are derived from those
sequences. The Functional Trainer list covers only the range through 72.5 lb
common to the published 300/400 configurations; its installed upper endpoint
remains unspecified. `weight_options_complete` remains false because a complete
inventory including separate add-ons and the trainer endpoint is not established.
The research inventory records confirmed mappings using `kind=lb_to_kg` and
`rounding_increment_kg=0.5`; its schema supports this mapping alongside sled mass.

The Athlete identified Thursday's MS24 upright row at 33 kg as a typo for 34 kg.
Tracker Set 24364 and cached Hevy Set 19803 were corrected to 34; Workout Item
9584 remains on MS24. All other fields were preserved. The remote Hevy correction
is pending; no remote write was attempted.

A one-off rerun of the 493 source-verified ambiguous entries assigned 221 to
the Functional Trainer and 157 to MS24, using all nonblank weights in each item
and requiring a unique confirmed main-sequence match. These 378 items cover
1,325 Sets whose values were unchanged. Existing assignments and defaults were
preserved. No continuous inference was enabled.

Of that group, 111 entries have mixed or unmatched weights and four depend on
the Functional Trainer's unspecified upper range, so they remain unresolved.
The 402 entries with source-evidence problems remain unchanged as well.
Audit: `reports/equipment/confirmed-pulley-sequences/20260907T044002Z/`.

### Rounding and possible pulley add-ons

The Athlete subsequently agreed that the historical rounding examples appear
correct: whole-kg values such as 23, 36 and 45, and finer precision such as
11.3 kg. A read-only review finds 46 entries consistent with these alternatives
to nearest-half-kg logging: 32 match the MS24 main sequence and 14 the Functional
Trainer main sequence. These were initially proposed assignments; the Athlete
subsequently authorized normalization and the changes described below.

The Athlete suggested that the 18 other unmatched entries could involve weights
added on top of the stack. The Athlete subsequently identified the add-ons as
5 lb and suggested sometimes adding 2.3 kg directly to the recorded weight.
Equipment-specific availability and the applicable logging interpretation remain
unconfirmed. An exact arithmetic check explains five of the 18 unmatched entries
as base logged weight plus 2.3 kg: 32 + 2.3 = 34.3, 23 + 2.3 = 25.3,
36 + 2.3 = 38.3, and two entries at 22.5 + 2.3 = 24.8 kg. These are candidate
explanations, not corrected resistance values or confirmed assignments.
Audit: `reports/equipment/confirmed-pulley-sequences/20260907T044002Z/add-on-2-3kg-review.json`.
Add-ons could make the two load sequences overlap; the
378 earlier weight-based assignments are inferences and should be rechecked
against confirmed add-on options. Directly confirmed session equipment remains
authoritative. No earlier assignments or weights were changed by this review.
Audit: `reports/equipment/confirmed-pulley-sequences/20260907T044002Z/rounding-and-add-ons-review.json`.

### Historical rounding normalization

The Athlete reaffirmed MS24 identity and requested aligning recorded loads with
the confirmed pound sequences and nearest-0.5-kg convention. The 46 rounding
cases were assigned to MS24 (32 items) or the Functional Trainer (14 items).
Of their 178 Sets, 117 weights changed in both tracker Sets and the local Hevy
cache across 38 source workouts. Every value mapped uniquely to a pound setting
on the selected main sequence; whole-kg and finer-precision historical values
were converted to the canonical nearest-half-kg value.

Conversions were 6→5.5, 11.3→11.5, 14→13.5, 15→14.5, 19→19.5, 20→20.5,
23→22.5, 28→28.5, 29→29.5, 36→36.5, and 45→45.5 kg. Other Set fields,
including cached completion timestamps, all other Set rows, existing assignments
and Exercise defaults were preserved. Remote Hevy corrections remain pending.

The other 69 of the original 115 entries remain unresolved, including the five
possible base-plus-2.3-kg cases. Add-on interpretations were not silently changed.
Audit: `reports/equipment/pulley-rounding/20260907T074211Z/`.

## TRX suspension trainer

Equipment ID 14 is `TRX Suspension Trainer`, with `loading_type=bodyweight`,
null base fields, and `details` containing `manufacturer=TRX` and
`machine_kind=suspension_trainer`. No effective resistance or bodyweight fraction
is inferred from the equipment identity.

Inverted Row (Exercise 299) lists it in `ExerciseEquipment`, with no default.
The Athlete confirmed TRX for the 1 and 2 September sessions: Workout Items
9548 and 9570 now reference equipment 14. All six Sets retain their original
reps and null weights. Earlier performances remain unassigned.
Audit: `reports/equipment/trx/`. No Hevy changes were needed.

## Back extension bench

Equipment ID 15 is `Matrix Magnum MG-A52 Back Extension Bench`, with
`loading_type=bodyweight` and null base fields. Details identify Matrix,
model MG-A52, and `machine_kind=back_extension_bench`, with the product URL,
manufacturer specification source and `published_angle_degrees=45`. Bench
product mass is not added to exercise loads; no effective resistance is inferred.

The Athlete identified this bench for Tuesday's back extension hold. Back
Extension (Exercise 83) lists it as compatible and, on the Athlete's explicit
request, uses equipment 15 as its default for future imports. The 1 September
Workout Item 9556 is assigned. This existing tracker item has no Hevy block link
or tracker Sets; the weekly source review separately contains Back Extension ISO
(block 6748, three Sets). This equipment assignment does not repair those source
mappings, insert Sets or change exercise identity.
Audit: `reports/equipment/back-extension-bench/`. No Hevy changes were needed.

## Weekly equipment backfill

For 31 August–6 September 2026, the Athlete requested linking remaining entries
to registered equipment. Seven dumbbell Workout Items (9547, 9550, 9551, 9552,
9567, 9575, 9579) now reference equipment 2; three band items (9544, 9545, 9592)
reference equipment 3. All ten had matching source Exercise, Workout and Set
links. Their 29 Sets, all other Set rows, defaults and existing assignments
were preserved. Blank band weights remain blank; no band colour was inferred.

SL Hip Flexor Sit Up (9571) remains unassigned because all three recorded weights
are zero. Four candidate items without Hevy block links or tracker Sets also
remain unassigned: Cyclist Goblet Squat (9583), Face Pull (9585), Banded Tricep
Stretch (9590), and Band Assisted Reverse Nordic (9601). Source-link repairs
and creation of missing tracker entries are separate work.
Audit: `reports/equipment/weekly-review/2026-08-31_2026-09-06/`.
No Hevy changes were made.

## Migration and inventory

Migration `6b8d24c91e03` creates the table and nullable link; it does not seed gym
inventory or associate past performances. The sled is inserted separately into
the configured database.

Migration `81cd09a4b672` adds the Exercise default column and FK. Dumbbell inventory
and Exercise defaults are seeded separately from this schema migration.

The existing database has no Alembic version history. This migration is applied
in isolation in one transaction rather than replaying earlier migrations or
stamping an unverified baseline. Future Alembic upgrades on that database need
its existing schema reconciled with migration history first.

`equipment.json` remains the broader research inventory. Its richer profile
structure and the earlier [equipment analysis](equipment-workout-item-analysis.md)
are not requirements for the initial database schema. The JSON's sled profile
v1 documents the former sled-plus-plates convention; the database record above
uses the newly agreed plates-only convention.

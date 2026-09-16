# Equipment and Workout Item analysis

Draft recommendation, 2026-09-06. Based on the current equipment inventory and
repository models. This is analysis, not an approved migration or a rewrite of
the inventory. It extends the earlier [schema proposal](equipment-schema.md).

Follow-up: the Athlete authorized the JSON changes. They are now recorded in the
[version 2 JSON format](equipment-json.md). The analysis below describes the
inventory before that conversion; database and performed-assignment integration
remain proposed.

## Recommendation

Keep equipment identity, available selections, recording conventions, and actual
use separate. Associate actual equipment with the performed exercise block,
normally the tracker Workout Item, with Set-level exceptions. Keep performed
kilograms on Sets. An Exercise can suggest suitable equipment, but cannot
establish which equipment was used in a particular performance.

The 23 inventory entries are not 23 interchangeable machines: they include
physical machines, grouped stations, interchangeable dumbbells, fixed-weight
balls, band variants, and a shared plate collection. Preserve these distinctions
without building a global product catalogue or a table for every machine type.

## Current implementation

- [WorkoutItem](../../fitness_tracker/database/models/tracker.py) links a Workout,
  Exercise, source-platform blocks, and Sets. It has no equipment relationship.
- The same file's Sets model holds `weight_kg`, repetitions, duration, distance,
  and RPE. These are performed values, not equipment specifications.
- [HevyAppExercise](../../fitness_tracker/database/models/hevy_app.py) holds a
  generic `equipment` string. That does not identify a gym machine or its revision.
- The domain definition allows a Workout Item to contain a Circuit, AMRAP, or
  Choice. [Routine planning](../../fitness_tracker/sync_review/routine_prescription.py)
  already represents multiple PlannedBlocks for one source item. The tracker
  model's single Exercise/source-block link does not represent all such mappings.
- [Hevy persistence](../../fitness_tracker/database/uow/hevy.py) matches blocks by
  workout and index, and Sets by parent and index. Source identity checks must
  account for content changes even when a local ID remains unchanged.
- [Tracker Set refresh](../../fitness_tracker/database/SQL/hevy/tracker/sets/update.sql)
  copies Hevy weights. [True Coach persistence](../../fitness_tracker/database/uow/true_coach.py)
  can delete removed tracker items and Sets. Equipment interpretation must survive
  independently of those source-row lifetimes without remaining falsely active.

## Suggested responsibilities

| Record | Owns | Examples |
| --- | --- | --- |
| EquipmentSetup | Actual station or interchangeable collection, optional parent equipment, identity and sourced specifications | New leg extension, a cable station, slam-ball collection |
| EquipmentLoadProfile | Versioned selection rules and the meaning of logged load for an execution configuration | Sled plus plates; per-cable recording; paired plate loading |
| WorkoutItemEquipment | Evidence-backed assignment of a profile to a performed exercise block | This leg-extension block used the new machine |
| SetEquipmentSelection | Optional physical selection and profile override for one Set | Purple band; main pin plus slider; unequal cable selections |

These are responsibility boundaries, not a requirement for exactly four tables.
Explicit selectable options can be child rows or validated profile data. Keep
stable option IDs when an assignment needs to reference a selection. Profiles
can be reused across exercises with the same execution and recording convention.

```mermaid
flowchart LR
    Exercise -->|movement identity| WorkoutItem
    WorkoutItem --> Sets
    WorkoutItem -->|performed assignment| WorkoutItemEquipment
    WorkoutItemEquipment --> EquipmentLoadProfile
    EquipmentLoadProfile --> EquipmentSetup
    Sets -->|optional details or override| SetEquipmentSelection
    SetEquipmentSelection --> EquipmentLoadProfile
```

For a simple exercise block, one current confirmed block assignment is enough.
Sets inherit it. A Set can override the profile or provide selection details;
changing weight alone does not require a new equipment assignment. Validate that
the Set belongs to the assigned block and that its selection belongs to the
effective profile. A pending contradictory Set interpretation makes that Set
unresolved rather than silently confirming the inherited choice.

For circuits, associate equipment with each resolved exercise block/effort,
retaining the parent Workout Item link. Never apply one equipment assignment to
every movement in an unresolved circuit. Use existing planned-block identities
in review artifacts initially; persisted performed-block mapping is a separate
integration requirement. Unlinked Hevy performances need explicit unresolved
or source-block context, not an invented tracker Workout Item relationship.

## Profile shape

Suggested fields: `id`, `equipment_setup_id`, `version`, `loading_kind`,
`configuration`, `recording`, `selection_rules`, `availability`, `evidence`, and
`supersedes_id`. Use a discriminated shape for `selection_rules`:

| Loading kind | Selection representation | Inventory examples |
| --- | --- | --- |
| fixed_weight | Explicit masses, or confirmed union of collections | Dumbbells, slam balls |
| selectorized | Known labels/pin positions and separately verified add-ons | Aura machines, cables |
| plate_loaded | Shared plate inventory, loading arrangement, base inclusion and limits | Smith, incline press, leg press, sled |
| elastic | Stable band variants and published ranges, with no fabricated fixed load | Four Power Band colours |

Assistance is a load meaning/direction, not a fifth loading mechanism. The dip/chin
machine is selectorized assistance; a band can provide assistance or resistance
depending on its use. For assistance, increasing the recorded number must not
automatically count as increased difficulty. Band ranges alone do not establish
a precise force or a universal progression step between colours.

Keep recording dimensions explicit: per implement/cable versus combined,
base included versus plates only, label-to-Hevy mapping, and resistance versus
assistance. Avoid encoding all combinations in a single growing enum.
Do not assume the same Hevy convention for every exercise using one machine.

An assignment should retain its target scope, profile version, origin,
confirmation status, source reference/fingerprint, and supersession details.
Freeze referenced profile versions so changing today's interpretation does not
rewrite the meaning used by an older recommendation.

For combined equipment, a configuration may reference named components: primary
machine, shared plates, attachment, or assistance band. Do not model a machine
plus band as two competing primary-machine assignments. Start with validated
component references rather than a general-purpose equipment assembly system.

## What the real inventory exposes

**Old versus new leg extension.** Keep the same Exercise but different setup
identities. The confirmed 10, 25, 40 lb labels establish a partial sequence. The
tentative 250 lb endpoint and published sliders do not prove all installed
choices. Store evidence per assertion; do not generate a complete stack from
one increment field. A new machine needs its own performance baseline.

**Cables.** The usable station is below the multi-station machine. Reference that
station/configuration, including cable count, rather than the whole five-stack
unit. Store pulley specifications as evidence; do not multiply Hevy kilograms
automatically. One recorded total cannot identify unequal left/right selections.

**Dumbbells and slam balls.** Explicit options work well. The dumbbell collections
form a confirmed union, so a single universal dumbbell increment is wrong.
Implement mass and the Athlete's logging convention are separate assertions.

**Plate-loaded equipment.** Reuse the shared 1.25, 2.5, 5, 10, 15, 20, 25 kg
denominations and confirmed sufficient-count policy. Derive feasible choices
within machine limits and the loading arrangement rather than storing every
possible combination. Equal loading on two sides would give 2.5 kg total steps;
single-post loading would permit 1.25 kg steps. These are conditional rules,
not confirmation of every machine's configuration or recorded-weight basis.

**Sled.** The confirmed convention is 32 kg plus added plates. Illustratively,
40 kg of plates gives 72 kg recorded total; this is not an assertion about a
historical workout. Preserve original entries potentially based on 32.5 kg.
Only create a session-specific corrected interpretation when supported. Surface,
distance, push/pull mode, and relevant attachment belong to performance context.
Unloaded mass must remain distinguishable from pushing force.

**Bands.** A Set can select `blk-box-power-band-purple` without claiming it equals
12 kg, 37 kg, or their midpoint. Retain actual Hevy weight if present, but mark
its interpretation unresolved when necessary. Effective band loading requires
setup/stretch context. Colour is identified within the product family.

## Changes I would make to the draft JSON schema next

1. Keep existing IDs, but make parent equipment and usable station references
   consistent. Do not flatten two cable stations into one history bucket.
2. Standardize quantity assertions as value, unit, basis, conditions, and evidence.
   The JSON currently mixes `value_kg`, `kg`, `published_stack_mass_lb`, and
   `published_facts`. Separate unloaded mass, starting resistance, stack capacity,
   minimum selection, and training capacity.
3. Separate published candidate specifications from confirmed installed facts.
   The Smith and seated-curl variants demonstrate why this is necessary.
4. Replace overloaded completeness with `options_complete`, a quantity policy,
   and recording-mapping status. A complete band or plate range does not imply a
   complete list of executable recorded kilogram loads.
5. Move execution-dependent recording conventions into reusable profiles;
   retain the source statement and uncertainty during that move.
6. Introduce the four selection-rule shapes above. Allow known partial stack
   options, generated plate combinations, and nonnumeric band choices.

The earlier proposal's versioned profiles and provenance remain useful. Revise
its requirement that every option have `recorded_weight_kg`: band selection and
unresolved physical selections must be representable without a numeric mapping.
Derive adjacency from complete inventories or confirmed plate rules. Retain
explicit adjacency evidence for incomplete stacks where needed; do not require
a materialized step table for every plate combination. Keeping numeric options
as a separate mapped view would also preserve the older numeric-only approach.

## Load calculation and integration

Resolve the performed block and Set equipment context, then retrieve comparable
history by Exercise, actual setup, and compatible execution/recording meaning.
This filter is necessary but not sufficient: prescribed effort, preparatory role,
technique, and interruptions still affect comparability. A profile version change
does not itself prove a physical change, and identical model numbers do not prove
comparable installed equipment.

Estimate the target from comparable performances, then use the chosen profile
to select an achievable load. Apply the existing progression policy to confirmed
steps. Distinguish unknown equipment, incomplete choices, and unknown recording
meaning; do not substitute a manufacturer maximum or a band range endpoint.

Planned equipment can live in Routine/recommendation review artifacts. A default
Exercise-to-setup preference may help planning, but is not performed evidence.
Equipment assignments belong to the tracker interpretation layer. Hevy remains
the owner of logged weights; write no interpreted corrections into source rows.

On sync, compare the source block/Set fingerprint before reusing an assignment.
An index alone is not durable identity. Removed or changed sources should detach
or invalidate assignments for review while preserving their evidence. Rebinding
by exercise name or a reused local ID is unsafe. Account for ORM cascades and
bulk SQL deletions when implementing this, not just foreign-key declarations.

Start by shaping the JSON around these cases, then demonstrate one confirmed
machine assignment and one sled assignment against real retrieved blocks.
Equipment replacements, Set overrides, band selection, circuit scope, and sync
reordering are the acceptance cases for the eventual integration. No database
changes or historical assignments are required to review this proposal.

# Production load recommendations: design direction

2026-09-06. The Athlete has changed the target from an isolated experiment to a
production workflow. This document proposes the implementation direction; method
names and storage choices are not yet committed interfaces. The
[agreed load rules](../research/load-calculator-spec.md) remain the behavior source.

## User workflow

The Agent receives a True Coach Workout, obtains the supporting source records,
interprets the Coach prescription and comparable Athlete performances, and produces
Working-load recommendations in the existing Routine creation review. The Athlete
can inspect the recommendation and its reasoning before applying the Routine.

The existing Agent is the orchestrator. This design does not require a new hosted
agent runtime. Existing review/apply rules and Automatic sync eligibility continue
to govern remote writes.

## Ownership and interface

Build a load-recommendation module in the application package, with a small
interface used by the Agent's tools and Routine creation review. Keep its internal
types and calculation details private until an actual caller needs them. Use the
existing concrete Store and platform clients rather than introducing a generic
provider framework.

Two operations need to be expressible through that interface:

1. Prepare source evidence for a True Coach Workout, with further scoped history
   retrieval when needed. The Agent supplies a Workout identifier or its source
   snapshot, not a reconstructed history payload.
2. Evaluate the Agent's interpretation of that evidence and return recommendations
   for review. Interpretations reference source records rather than duplicate or
   replace their performed values.

The responsibilities behind these operations are:

| Owner | Responsibility |
| --- | --- |
| Source retrieval | Load Workout context, resolve existing links, retrieve complete performed blocks and linked prescription records, expose missing/stale sources and search coverage |
| Agent | Interpret structure, role, setup, technique, grouping and comparability; record the evidence for those decisions; request further evidence when necessary |
| Numeric policy | Validate the interpreted evidence, select available loads, maintain progression meaning across exposures, and produce structured reasons |
| Existing review/apply workflow | Render recommendations, validate the exact reviewed plan and its source references, and apply that plan under existing rules |

An exercise link provides candidate history, not proof of identical equipment or
execution. The Agent must not reconstruct raw performed values in editable
decisions. Source retrieval must preserve data needed to challenge the Agent's
interpretation.

## Source evidence

The tracker already links True Coach and Hevy records through `Exercise`,
`Workout`, and `WorkoutItem`. Use those links behind the module interface, with
explicitly unresolved cases when links are absent or ambiguous. Use existing
platform inspection tools for targeted refreshes and additional evidence; retain
whether each record came from a local snapshot or a remote response.

Retrieve whole historical exercise blocks with their Workout context, source
identifiers, available timestamps, notes, ordered Sets, and linked Coach
prescriptions. Keep current and historical source snapshots independent. Stored
prescriptions may have been edited after performance; do not describe the latest
snapshot as a proven historical version.

The existing Routine planner's Set-signature lookup retains individual weights
and loses the linked prescription context. It cannot establish whole-prescription
progression. Hevy's exercise-history response is also insufficient by itself to
establish original Coach targets and grouping; hydrate linked source records.

Preserve retrieval coverage and missing links. Do not select only three results
before the Agent has determined comparability. A missing interruption note does
not prove normal conditions. Resolve role and setup from evidence, and expose
unknowns without silently converting them to confirmed facts.

## Proposed database additions

The existing schema already holds exercises, Workouts, Workout Items, performed
Sets and cross-platform links. Extend those records with the durable knowledge
needed for recommendations. These are proposed responsibilities, not a committed
table count or migration design.

The Athlete has confirmed equipment details as the initial persistence target and
wants a selective exercise-schema enrichment. Do not import the whole exercise
catalogue or persist each catalogue record as an opaque payload. The other records
below remain possible later additions, rather than part of the initial import.

| Data | Purpose and scope |
| --- | --- |
| Equipment setups and load options | Persist the Athlete's actual stations and weight collections, labels, recorded-load mappings, confirmed steps and inventory completeness |
| Selected exercise enrichment | Add source-labelled movement family, equipment category, attachment and selected execution descriptors to existing exercise identities |
| Prescription versions | Retain the Coach text and Workout context used for a recommendation, with source identifiers, observation time and source version when available |
| Interpreted prescriptions and performances | Preserve ordered targets, working/preparatory roles, grouping, setup assignments and relevant conditions, linked to specific source versions and evidence |
| Recommendations and outcome links | Retain per-effort recommended loads, policy version, supporting evidence, review/apply status and links to the eventual performed work |

Equipment knowledge can be reused across exercises. Its use in a particular
performance must be recorded at the Workout Item or effort level where needed;
one permanent station assignment on an Exercise would conflate different setups.
Preparation is likewise contextual rather than a permanent exercise property.

Interpretations need an origin, supporting source references and review status.
An Agent inference must remain distinguishable from an Athlete-confirmed fact.
Correcting an interpretation should supersede it and identify affected
recommendations rather than silently rewrite their historical rationale. A new
source version requires checking whether the earlier interpretation still applies.
This does not promote Routine feedback into durable defaults automatically.

Preserve the distinction between recommended, applied and performed loads. An
unapplied suggestion cannot advance progression; an applied Routine does not prove
that the Athlete performed it. Link outcomes using existing source relationships
and reviewed evidence, leaving uncertain links unresolved.

Progression state can be derived from this durable history. Add a cached current
state only if needed, keeping it reproducible from its supporting records and
policy version. A failed drop increase must remain discoverable after subsequent
performances leave the three-result current-strength window.

Keep the existing review artifacts as readable exports of the exact evidence and
decisions used. Avoid independently editable DB and file copies with conflicting
authority. Database deletion/update behavior must also preserve the provenance
of a reviewed recommendation when source sync replaces or removes rows.

The initial persistence work should establish equipment knowledge and selective
exercise enrichment alongside the first real Workout retrieval path.
Recommendation/outcome storage belongs with the slice that starts producing and
consuming those recommendations. Older source versions that were never captured
cannot be reconstructed simply by adding a version table.

### Equipment details and selective exercise enrichment

The [equipment schema proposal](equipment-schema.md) makes the equipment portion
concrete for discussion, including recording profiles, selectable options,
confirmed steps and contextual performed assignments. It is not an applied migration.

Keep local enrichment with the tracker-owned Exercise concept. The True Coach and
Hevy exercise tables remain representations of their respective source systems.
Join catalogue assertions by True Coach exercise ID through the existing link;
do not replace names, create new exercise links, or transfer attributes by fuzzy
name matching during import.

Proposed first attribute selection:

| Attribute | Treatment |
| --- | --- |
| Movement family | Candidate grouping context, not evidence of interchangeable strength |
| Equipment category | Generic exercise context, distinct from the actual Equipment setup |
| Attachment | Optional exercise context, subject to the Coach prescription and observed setup |
| Selected execution descriptors | Retain only reviewed distinctions needed for matching, initially laterality, isometric/dynamic execution and position/angle where supported |
| Provenance | Source identity/version, import time and review status for the selected enrichment |

The supplied catalogue has inconsistent taxonomies. For example, Straight Arm
Pushdown (True Coach ID 927497) has family `straight_arm_pulldown` but base movement
and canonical name `pull_up`. Do not copy every taxonomy level as independently
authoritative fields. Catalogue modifier keys also differ from the proposed
descriptors; ambiguous mappings need review rather than invented values.

Leave activation scores, difficulty tiers, progression/variant graphs, generated
descriptions and duplicate naming fields out of the initial selection. Categorical
muscle roles can be reconsidered when a concrete retrieval or review use needs
them; they are not required to deliver same-exercise load recommendations.

Limit the candidate import to existing linked exercises referenced by the Athlete's
Workout Items, then review a preview of exact IDs and selected field changes.
Do not insert all 4,239 catalogue entries or overwrite reviewed enrichment during
a later import. Missing source IDs, absent values and conflicts remain explicit.
The full supplied JSON remains outside the committed/imported production payload.

Equipment records should preserve labels, known load options, explicitly confirmed
adjacent steps, units/recording conventions, provenance and inventory completeness.
The confirmed interchangeable dumbbell collections form one usable inventory;
wide and narrow cable stations are separate, incomplete inventories. Do not infer
missing stack weights, barbell increments or machine conversion tolerances.

An exercise's generic equipment category does not establish the setup used in a
particular Workout Item. Keep the actual setup assignment contextual. Preparation
and interruption status must not become catalogue-derived Exercise defaults.

The Athlete has agreed to retain sourced mechanical specifications, distinguishing
pulley/configuration ratios, Minimum selectable load and Unloaded resistance from
the Athlete's starting recommendation. A replacement machine is a distinct
Equipment setup with its own performance baseline. Equal labelled weights and
pulley ratios alone do not justify transferring strength between machines;
feedback that one feels harder does not establish a numerical conversion.

## Numeric policy and progression

Current strength and progression history have different purposes:

- Current strength uses the agreed recent comparable performances, initially up
  to three within six weeks.
- Progression history records the supporting successful weight, attempted
  increase, performed outcomes, and any active rollback or staged drop retry. It
  must survive additional exposures and changes to the current-strength window.

The implementation must decide how to retain or reconstruct progression history
reliably. A recommendation alone is not a performed increase. Link actual
performances back to their source prescription and reviewed recommendation when
available; uncertain linkage remains explicit.

Calculate lower-bound completion, upper-bound progression eligibility, and
substantial shortfall separately. These are different outcomes. In particular,
reps inside the prescribed range must not be treated as a failed increase merely
because they fall below the upper bound.

Preserve explicit Coach loads and equipment recording conventions. Keep
Preparatory work distinct from working-strength evidence. Structured issue codes
and evidence references replace strings that callers must parse.

The first release must define explicit outcomes for a recommendation, a provisional
starting weight, and a case requiring further review. Those outcomes must make
their allowed loads and reasons clear without callers combining unrelated flags.
The exact types should follow actual source examples and caller needs.

Changed prescriptions, ladders, Drop sequences and Preparatory work remain in the
product scope. A production target does not establish a changed-prescription
formula, preparation exposure threshold, or undocumented progression rule.
Unsettled cases need an explicit product decision or a review-required outcome;
they must not inherit ordinary straight-Set behavior accidentally.

## First implementation slice

Deliver a usable path from one real True Coach Workout through source retrieval,
Agent interpretation, numeric selection, and the existing Routine review. Include
an ordinary straight-Set case with well-supported history and another case that
requires review because its evidence is incomplete. This slice establishes the
workflow and module interface; it does not redefine the full product as
straight-Sets only.

Start by preserving a representative real Workout and the actual shapes of the
source responses needed to interpret it. Remove credentials and unrelated personal
data from committed fixtures. Build the retrieval behavior and narrow interface
against those fixtures before defining a comprehensive public input schema.

Keep the current experimental PR as reference material during that work. Its
code, fixtures and JSON schema are not the default production design. Reuse agreed
behavior and useful test examples only after checking them against the real path.

## Acceptance evidence

- Retrieval integration tests start with a True Coach Workout and independent
  source records, exercise the real module interface, and verify links, complete
  blocks, duplicates, missing prescriptions, source freshness and date cutoffs.
- Agent evaluations start with the Workout and the same available tools as the
  deployed workflow. Check evidence selection, citations and unsupported claims;
  do not require one exact prose rendering or tool-call sequence.
- Policy tests use explicit scenarios for complete sequences of performances,
  including repeated staged-drop exposures and rep-range completion after an
  increase. Retain small isolated tests for arithmetic and equipment operations.
- Review/apply integration tests verify that source facts and reviewed loads are
  preserved and validated, Coach loads take precedence, and unresolved cases
  follow existing apply rules. Avoid regenerating a different plan during apply.
- Apply the coding-taste review before promotion: small caller interface,
  cohesive ownership, structured outcomes, independent fixtures and actionable
  errors. Passing formatters and test counts do not substitute for that review.

Operational rollout should retain each recommendation and its eventual performed
outcome so shortcomings can be inspected. Production reliability and the empirical
accuracy of a load-selection policy are separate acceptance questions.

# Fitness Tracker Context

This context defines the project vocabulary for syncing Coach prescriptions and Athlete performed results across True Coach, Hevy, Apple Health, and the local tracker. It exists so agents use the same domain terms when changing sync, review, and backfill workflows.

## Language

### Core training records

**Routine**:
A Hevy prescription the Athlete can perform in the future.
_Avoid_: Workout template, program item

**Workout**:
A performed training session recorded in True Coach, Hevy, Apple Health, or the local tracker.
_Avoid_: Routine, session blob

**Workout Item**:
A single prescribed or performed item inside a True Coach or local tracker Workout.
_Avoid_: Exercise row when the item may be a Circuit, AMRAP, or Choice

**Set**:
A structured performed or prescribed effort within a Workout Item or Hevy exercise block.
_Avoid_: Rep row, result line

**Coach prescription**:
The Coach-authored workout text that defines intended exercises, targets, rest, and structure.
_Avoid_: Athlete result, history

**Athlete feedback**:
Athlete-provided comments or post-workout Routine changes that may inform future prescriptions after review.
_Avoid_: Source of truth, automatic prescription update

**Working-load recommendation**:
Suggested weights intended to make the full prescribed working-Set sequence achievable, using one shared weight for straight Sets and separate weights where the prescription has different efforts.
_Avoid_: One-rep max estimate, guaranteed maximum capacity

**Current strength estimate**:
An estimate of the Athlete's present capacity for an exercise anchored in recent Performed results for that exercise, taking precedence over older results that exactly match the prescribed sets and reps.
_Avoid_: Historical personal best, most recent matching prescription

**Prescription-response history**:
Performed results showing how the Athlete handles different set-and-rep prescriptions for the same exercise, including older results that inform those relationships without establishing current strength.
_Avoid_: Current strength estimate, exact-match baseline

**Provisional starting weight**:
A suggested weight with an explicit basis and uncertainty when current same-exercise, same-setup performance evidence is insufficient, subject to reassessment from the next performance.
_Avoid_: Current strength estimate, cross-exercise strength conversion, automatic transfer from another machine

**Preparatory work**:
An exercise or Set intended to prepare the Athlete for later working Sets without exhausting the muscles needed for that work.
_Avoid_: Working Set, exercise-specific role inferred from its name alone

**Preparatory progression**:
An increase of each preparatory Set's target by the smallest available equipment increment after roughly four weeks of actual performances at unchanged weights with consistently completed prescribed reps.
_Avoid_: Working-Set completion-based progression, increase after four weeks without performing the exercise

**Equipment load options**:
The selectable weights for the equipment used in an exercise, which determine the available increments for load recommendations.
_Avoid_: Generic equipment category, universal weight increment

**Equipment setup**:
A specific machine, station, or weight collection used for an exercise, with its own Equipment load options and weight-label units.
_Avoid_: Equipment category, exercise identity

**Minimum selectable load**:
The lowest load option actually available for an Equipment setup in a particular configuration.
_Avoid_: Lowest observed performance, unloaded resistance, Athlete starting recommendation

**Unloaded resistance**:
The resistance of equipment before added loading, expressed with the conditions and meaning of the stated quantity.
_Avoid_: First stack setting, automatically included Recorded load, Athlete starting recommendation

**Recorded load**:
The weight logged for a Set in kilograms, which may be a rounded conversion of the selected equipment weight label.
_Avoid_: Exact equipment label, measured resistance

**Recording convention**:
What the Athlete includes in a Recorded load for a particular equipment use, such as one implement or a combined load, and whether the equipment's own weight is included.
_Avoid_: Equipment mass, measured resistance, universal exercise property

**Unloaded mass**:
The mass of equipment before additional weights are added, such as the dog sled's stated 32 kg.
_Avoid_: Unloaded resistance, measured pushing force, automatically included Recorded load

**Completion-based progression**:
An increase by the smallest available weight increment after the Athlete reaches the prescribed rep target, or the upper bound of a rep range, on every straight working Set at the same weight, retaining that weight for results within the range or a modest shortfall and excluding Preparatory work.
_Avoid_: Automatic increase after any completed Workout, warmup progression

**Substantial rep shortfall**:
A straight working-Set result where the first Set falls below the prescribed minimum reps or any later Set falls at least two reps below that minimum, assuming normal rest and no unusual interruption.
_Avoid_: Any missed rep, automatic reduction after a minor final-Set shortfall

**Performed result**:
The structured evidence of what the Athlete actually did.
_Avoid_: Prescription, plan

**Session duration target**:
A Coach prescription that defines desired total elapsed time for the whole Workout rather than work duration for one Workout Item.
_Avoid_: Exercise duration, cardio target

**Compound set prescription**:
A Coach prescription that encodes multiple linked efforts inside one Workout Item target, such as `6+6+max`, where the plus-separated parts describe intended execution structure rather than ordinary rep-range shorthand.
_Avoid_: Plain set, note-only instruction

**Drop sequence**:
A Hevy representation of a **Compound set prescription** where the linked efforts should be performed continuously without a rest timer between the reduced-load parts.
_Avoid_: Separate normal sets, failure-timer trigger

### Sync workflows

**Automatic sync**:
The unattended workflow that imports source data, updates the local tracker, and applies only policy-safe mutations.
_Avoid_: Review workflow, manual sync

**Source watermark checkpoint**:
The latest source-system update boundary that Automatic sync has successfully processed.
_Avoid_: Sync run time, local mutation time

**Review workflow**:
An artifact-producing workflow where ambiguous mappings or mutations are inspected before apply.
_Avoid_: Direct sync, silent mutation

**Apply**:
The mutation step that consumes validated review artifacts and writes to Hevy, True Coach, or the local tracker.
_Avoid_: Review, planning

**Review artifact**:
A durable file produced by a review workflow that records plans, decisions, validation, requests, reports, or manifests.
_Avoid_: Temp file, cache

**Agent decision**:
An explicit editable choice made by an Agent to resolve ambiguity before apply.
_Avoid_: Deterministic evidence, inferred default

### Routine creation and backfill

**Routine creation**:
The workflow that turns a future True Coach Workout prescription into a Hevy Routine.
_Avoid_: Workout backfill, result sync

**Routine replacement batch**:
The set of due Routine creation plans that replace the Athlete's current Hevy Routine menu together.
_Avoid_: Partial routine refresh, routine sync batch

**Routine source marker**:
The embedded True Coach Workout id on a disposable Hevy Routine used to link the later performed Hevy Workout back to its source prescription.
_Avoid_: Routine link, persisted Routine identity

**Routine batch marker**:
The marker that identifies which Routine replacement batch created a disposable Hevy Routine.
_Avoid_: Routine identity, source marker

**Workout backfill**:
The workflow that creates or links a historical Hevy Workout from an already-completed True Coach Workout.
_Avoid_: Routine creation, prescription sync

**Backfilled Workout**:
A Hevy Workout created from historical performed work rather than performed live in Hevy.
_Avoid_: Routine, planned workout

**Synthetic tracker Workout Item**:
A local tracker Workout Item created during split backfill so generated Hevy rows have stable one-to-one local links.
_Avoid_: Request-only row, duplicate source item

### Circuit language

**Circuit**:
A Coach-authored multi-exercise block intended to be performed as a grouped sequence.
_Avoid_: Generic placeholder exercise

**AMRAP**:
A time-boxed or round-based multi-exercise block where the Athlete performs as much work as prescribed in the given structure.
_Avoid_: Freeform notes

**Split Circuit**:
A Circuit or multi-exercise AMRAP represented as multiple concrete Hevy exercise blocks with shared grouping intent.
_Avoid_: Circuit placeholder, unsplit block

**Superset group**:
The Hevy grouping used to keep split Circuit or AMRAP exercises together.
_Avoid_: Circuit id, block id

### Result sync and feedback

**Result sync**:
The workflow that transfers performed Hevy Workout results back to True Coach.
_Avoid_: Routine sync, backfill

**Routine feedback**:
A reviewable difference between a performed Hevy Workout and its source Routine that may affect future prescriptions.
_Avoid_: Performed result, automatic Routine truth

**Routine feedback review loop**:
The reviewed workflow that classifies Routine feedback and turns confirmed Routine generation defects into fixes or tracked work.
_Avoid_: Routine update sync, autonomous Routine learning

**Routine generation defect**:
Routine feedback showing that Routine creation contradicted Coach prescription evidence or established project rules.
_Avoid_: Preference, session substitution

**Routine preference signal**:
Routine feedback showing an Athlete default that may shape future prescriptions when Coach prescription evidence is silent.
_Avoid_: Bug, performed result

**Routine feedback ledger**:
A durable record of classified Routine feedback whose entries may be observed, accepted, promoted, or rejected.
_Avoid_: Defaults table, issue list, automatic learning store

**Routine feedback review**:
An artifact-backed review of one Routine feedback case whose accepted classifications may be written to the Routine feedback ledger.
_Avoid_: Live Routine sync, direct Routine update

**Timer handoff**:
A Hevy Routine representation where a superset member's timer is placed on the preceding exercise so the following exercise receives the first-side timing cue for a following timed each-side exercise.
_Avoid_: Rest preference, performed rest

**Side timer**:
A Hevy Routine timer used to cue the second side of a timed each-side exercise.
_Avoid_: Rest preference, bilateral rest

**Hold timer**:
A Hevy Routine timer used to cue the work duration of a timed hold exercise.
_Avoid_: Rest preference, recovery timer

**Session-only substitution**:
Routine feedback showing an exercise change made for a specific performed session rather than as a durable prescription preference.
_Avoid_: Exercise mapping fix, Routine preference

**Completion status**:
Whether the True Coach Workout should be marked complete after result sync.
_Avoid_: Sync success, apply success

## Durable workflow rules

- A **Routine** is a prescription; a **Workout** is performed work.
- A **Source watermark checkpoint** advances from source evidence that was successfully processed, not from local wall-clock run time.
- **Routine creation** creates Hevy Routines from Coach prescriptions; **Workout backfill** creates or links historical Hevy Workouts from performed results.
- Legacy direct **Routine creation** is retired; `SyncService.create_hevy_routine()` applies through `TrueCoachToHevyReviewService`, and the old direct True Coach to Hevy syncer must fail before placeholder allocation, LLM parsing, or direct Hevy mutation can run.
- A **Routine replacement batch** is the unit of automatic Hevy Routine replacement.
- Hevy **Routines** are disposable; durable linkage comes from the **Routine source marker** carried into the later performed Workout, not from persisting Routine identity.
- During migration, the **Routine source marker** should be written to both the Routine title and notes; notes are the canonical future location.
- **Routine creation** from True Coach requires a **Routine source marker**; missing markers block apply.
- A disposable Hevy **Routine** created by **Automatic sync** should carry a **Routine batch marker** so replacement can distinguish old generated Routines from newly-created Routines.
- When there are no due Workouts, there is no **Routine replacement batch** and **Automatic sync** must not clear existing Hevy **Routines**.
- **Workout backfill** uses local tracker **Workout**, **Workout Item**, and **Set** rows as primary performed-result evidence.
- Ambiguity in **Workout backfill** belongs in **Agent decisions**, not by rewriting deterministic plans.
- **Review artifacts** are the audit trail for ambiguous or brittle workflows; **Apply** consumes validated artifacts rather than silently regenerating intent.
- **Result sync** must not mark a True Coach Workout complete while known performed Hevy items remain unresolved.
- Rest periods for **Routine creation** come from the **Coach prescription**, falling back to static defaults; they do not come from training history.
- When Coach is silent, the Athlete's promoted general default is 90s rest for non-warmup strength/accessory blocks. Inside a **Superset group**, apply this default only to the final exercise in each superset round as between-round rest unless the **Coach prescription** explicitly says otherwise.
- When Coach is silent, heavy primary compound blocks, top-set blocks, and intensity-technique blocks such as a **Compound set prescription** default to 120s rest rather than the Athlete's ordinary 90s strength/accessory default.
- Warmup sets should not be encoded into generated Hevy **Routines** unless the **Coach prescription** explicitly gives exact warmup sets; Athlete-added warmups are session execution evidence, not durable Routine structure.
- A **Compound set prescription** such as `6+6+max` should be represented as a **Drop sequence** using one normal set followed by dropset sets. Do not encode the final `max` effort as Hevy `failure` when that causes an unwanted rest timer between the dropset and failure efforts.
- A **Session duration target** must not be encoded as the duration of a single Hevy exercise set.
- LLM-derived Routine structure may inform review, but it must not make **Automatic sync** consider **Routine creation** safe to apply.
- Placeholder Hevy templates are not safe for automatic **Routine creation**; missing concrete exercise mappings require review.
- A True Coach exercise to Hevy template mapping may be valid only for a specific prescription mode; **Routine feedback** must distinguish bad mappings from mode/template incompatibility.
- Coach prescription text such as `single leg`, `SL`, `ES`, `each side`, or `alternating` is mode evidence for unilateral execution. When it materially changes the movement, prefer a matching unilateral Hevy template or item-scoped Template selection override rather than blindly using a broader bilateral permanent exercise link.
- **Split Circuit** planning is shared between **Routine creation** and **Workout backfill**, but each workflow adapts the plan to its own output shape.
- A backfilled **Split Circuit** must contain only performed work; clearly omitted exercises remain review evidence, not created Hevy rows.
- Named replacement exercises in a backfilled **Split Circuit** require an **Agent decision**.
- **Synthetic tracker Workout Items** are created only during validated apply or repair, not during side-effect-free review generation.
- **Routine feedback** is reviewable prescription-shaping signal; load, rep, and cardio-duration changes remain low-signal performed results unless explicitly promoted.
- A **Timer handoff** is not an Athlete rest preference; it is a Hevy representation choice for timed each-side exercises inside a **Superset group**.
- A **Side timer** is not an Athlete rest preference; it represents the timing cue between sides of a timed each-side exercise.
- A **Hold timer** is not an Athlete rest preference; it represents the timing cue for a timed hold exercise.
- **Automatic sync** may perform **Routine creation** only when the generated plan has no warnings or blockers; otherwise it must produce **Review artifacts** for review.
- **Automatic sync** must not clear existing Hevy **Routines** unless replacement **Routine creation** plans are ready to apply safely.
- **Automatic sync** should clear only disposable Hevy **Routines** that carry a **Routine source marker**.
- **Automatic sync** treats due **Routine creation** as one replacement batch: if any due Workout requires review, it applies none of the due Routines automatically.
- A failed **Routine replacement batch** must not leave the Athlete with a partial Hevy Routine menu.
- When a due **Routine creation** batch requires review, **Review artifacts** should be written for every due Workout in the batch, including plans that are individually safe.
- **Routine creation** review artifacts should record whether each plan was automatic-safe and why review was required.

## Relationships

- A **Coach prescription** may produce one **Routine** through **Routine creation**.
- A **Routine replacement batch** contains one or more due **Routine creation** plans.
- A **Routine** carries one **Routine source marker** when it was created from a True Coach Workout.
- A **Routine replacement batch** has one **Routine batch marker** shared by its generated Routines.
- **Automatic sync** reads from a **Source watermark checkpoint** when polling an external source incrementally.
- A **Workout** contains one or more **Workout Items**.
- A **Session duration target** belongs to one **Workout**, even when Coach writes it inside a final **Workout Item**.
- A **Workout Item** may contain one or more **Sets**.
- A **Workout backfill** consumes one completed True Coach **Workout** and may create or link one **Backfilled Workout**.
- A **Review workflow** produces **Review artifacts**.
- **Apply** consumes validated **Review artifacts** and performs mutations.
- An **Agent decision** resolves ambiguity recorded in **Review artifacts**.
- A **Split Circuit** contains multiple generated exercises that share one **Superset group**.
- A backfilled **Split Circuit** may create **Synthetic tracker Workout Items** for generated performed exercises.
- **Result sync** transfers **Performed results** from Hevy to True Coach and may update **Completion status**.
- **Routine feedback** may influence future **Coach prescription** defaults only after review.
- A **Timer handoff** belongs to one **Superset group** and points from the preceding exercise to a following timed each-side exercise.
- A **Side timer** belongs to one timed each-side exercise and represents its opposite-side cue.
- A **Hold timer** belongs to one timed hold exercise and represents its work-duration cue.

## Example dialogue

> **Dev:** "Does the Athlete need to record effort for load recommendations?"
> **Domain expert:** "RPE remains optional. The Athlete will begin recording whole-number RPE on the final working Set of each exercise when they can judge it, leaving uncertain ratings blank. Collect these ratings alongside normal training without changing recommendations, then test whether they improve predictions beyond the agreed progression rules before using them to adjust loads."
>
> **Dev:** "If the estimated starting weight for a new prescription falls between available Equipment load options, which should be selected?"
> **Domain expert:** "Round down to the available weight below the estimate. Completion-based progression of a proven weight still moves to the next available weight."
>
> **Dev:** "When Ross changes a prescription to four working Sets of 8–10 reps, what should the starting weight target?"
> **Domain expert:** "Choose a weight expected to achieve at least 8 reps on every Set, leaving room to build toward 10. Increase the weight after achieving 10, 10, 10, 10."
>
> **Dev:** "Should preceding exercises automatically reduce a Working-load recommendation?"
> **Domain expert:** "Retain exercise order and preceding work as context, but apply zero numerical adjustment until a model demonstrates improved prediction. This is an insufficient-evidence fallback, not a claim that preceding work causes no fatigue."
>
> **Dev:** "Can all the Athlete's dumbbells and cable stations share one weight increment?"
> **Domain expert:** "No. The dumbbell collections are 1–10 kg in 1 kg steps, 5–20 kg in 2.5 kg steps, and 6–50 kg in 2 kg steps. Many machines use 5–10 lb increments logged in kilograms with rounding. The wide cable station starts approximately 1 kg heavier than the narrow station; their exact load options remain to be established."
>
> **Dev:** "May a Working-load recommendation choose 15 kg between the 14 kg and 16 kg dumbbells?"
> **Domain expert:** "Yes. The Athlete uses the three dumbbell collections interchangeably, so their combined Equipment load options are available for recommendations. The wide and narrow cable stations remain separate Equipment setups."
>
> **Dev:** "Which cable stations correspond to the recurring Recorded loads in the Athlete's triceps history?"
> **Domain expert:** "The Athlete confirmed 17, 19.5, 21.5, 24, 26, and 28.5 kg as the narrow station sequence, and 18, 20.5, 22.5, 25, and 27 kg as the wide station sequence. These are observed load options, not complete stack inventories; matching historical weights can identify the Equipment setup."
>
> **Dev:** "Are Straight Arm Pushdown, Face Pull, Half Kneeling Cable Pallof Press, and Rope Hammer Curl working Sets in the opening Pull & Core blocks prescribed on 26 August and 2 September 2026?"
> **Domain expert:** "Those opening four exercises are Preparatory work; completing their prescribed reps should not automatically increase their weight. That role belongs to their context in these Workouts, not permanently to those exercise names."
>
> **Dev:** "For three working Sets of 8–10 reps, which results suggest a lower weight?"
> **Domain expert:** "Hold for 10, 9, 7; classify 7, 6, 5 or 10, 7, 5 as a Substantial rep shortfall, assuming normal rest and no unusual interruption: the first Set is below 8 reps or a later Set is at 6 reps or fewer."
>
> **Dev:** "Does 8, 8, 8 complete the progression target for three working Sets of 8–10 reps?"
> **Domain expert:** "No. Keep the weight steady while building reps within the range; 10, 10, 10 triggers Completion-based progression."
>
> **Dev:** "Should one Substantial rep shortfall reduce an established working weight?"
> **Domain expert:** "Wait for two consecutive substantial shortfalls at the established weight under the same prescription before reducing it; a newly increased weight that proves too heavy may be rolled back immediately."
>
> **Dev:** "How far should the weight decrease when a reduction is triggered?"
> **Domain expert:** "Reduce an established weight by one available equipment step, then reassess from the next performance. After a failed new increase, return to the previous successful weight."
>
> **Dev:** "Which Performed results establish the Current strength estimate when a prescription changes?"
> **Domain expert:** "Initially use up to the last three comparable performances within six weeks, giving the newest more influence. Older results may inform Prescription-response history; if there are no comparable performances within six weeks, the recommendation is a Provisional starting weight. This starting window remains subject to validation against history."
>
> **Dev:** "Should Preparatory work contribute to the Current strength estimate for working Sets?"
> **Domain expert:** "No. Preparatory performances inform Preparatory progression; estimate working-Set strength from working performances of the same exercise on the same Equipment setup. Deliberately easy preparatory Sets do not establish working capacity."
>
> **Dev:** "For three Drop sequence rounds prescribed as 10 + 10, should the first weight increase when the first efforts achieve 10, 10, 10 but the reduced-load efforts achieve 10, 10, 7?"
> **Domain expert:** "No. Hold both weights until the Athlete completes the whole prescribed sequence across all rounds; progression is assessed across the linked efforts together."
>
> **Dev:** "How does a completed Drop sequence at 24 → 21.5 kg progress on the narrow cable station?"
> **Domain expert:** "First try increasing both weights one available step to 26 → 24 kg. If all first efforts succeed but the drops fall short, retain 26 kg and return the drop weight to 21.5 kg. Retry increasing the drop weight after completing all rounds at 26 → 21.5 kg."
>
> **Dev:** "This completed True Coach **Workout** has a Circuit. Should we create a Hevy **Routine** first?"
> **Domain expert:** "No. Because it is already completed, this is **Workout backfill**. Generate review artifacts from performed results, use an **Agent decision** for any ambiguous replacement, and only create a **Backfilled Workout** during **Apply**."
>
> **Dev:** "If the Athlete skipped one exercise in the **Split Circuit**, do we still create a row for it?"
> **Domain expert:** "No. Omitted exercises remain review evidence, but the backfilled Hevy Workout and any **Synthetic tracker Workout Items** represent performed work only."

## Flagged ambiguities

- "Workout" may refer to either a True Coach planned/completed item, a Hevy logged session, an Apple Health interval, or a local tracker row; use the source name when the distinction matters.
- "Routine" must mean a Hevy prescription, not a completed Workout.
- "Sync" is too broad by itself; prefer **Automatic sync**, **Review workflow**, **Routine creation**, **Workout backfill**, or **Result sync**.
- "Circuit" and "AMRAP" may be source prescription structures; **Split Circuit** is the project term for representing them as concrete grouped Hevy exercises.

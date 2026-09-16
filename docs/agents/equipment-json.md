# Equipment JSON format

`equipment.json` format version 2 is the editable gym inventory. Its structural
contract is [equipment.schema.json](../../equipment.schema.json). It has not been
imported wholesale or connected to the load calculator. The first database slice
uses the simpler [Equipment table](equipment-schema.md), populated separately
with the sled and its new plates-only recording convention.

## Layout

| Top-level collection | Purpose |
| --- | --- |
| `equipment` | Actual setups, parent machines, interchangeable collections, and shared resources |
| `load_profiles` | Versioned selection rules, execution configuration, and recording conventions |
| `evidence` | Shared source references, original assertion statuses, and explanatory notes |

The conversion retained all 23 original equipment IDs and promoted the two nested
cable station records, retaining their existing IDs. There are now 25 equipment
records and 22 profiles. The two parent machines and the shared plate resource
have no exercise load profile of their own.

`kind` distinguishes a `container`, `setup`, `collection`, or `resource`.
`parent_equipment_id` links usable stations to their parent equipment. It does
not establish interchangeability between stations. The current two-column
station profiles leave the used cable count and individual columns unresolved.

## Equipment facts

Specifications have separate `installed`, `published`, and `unknown` collections.
Installed means accepted for this gym setup, not necessarily physically measured.
The sled's 32 kg unloaded mass is an Athlete-supplied specification; that origin
remains explicit. Published Matrix claims remain unconfirmed for the installed
revision even when ownership of the model family is confirmed.

Each assertion has a stable ID, property, value, unit, basis, conditions, variant,
status, and `evidence_ids`. Numeric quantities use `value` and `unit`. When a
manufacturer publishes both kilograms and pounds, `reported_equivalents` retains
the other published number without recalculating or assuming exact equivalence.
Nonquantity features use a null unit and a string, boolean, or string list.

Keep stack mass/capacity, training capacity, starting resistance, and unloaded
mass distinct. The older seated-curl sheet's ambiguous `starting_weight` remains
a published claim with its caveat; it is not a confirmed minimum selection.
Revision-specific claims share a `variant` description where established.
Do not select the largest or newest published variant as an installed fact.

## Loading rules

Every profile references its `equipment_setup_id` and has an ID, version, and
nullable `supersedes_id`. Its `loading_kind` must match `selection_rules.kind`.

| Kind | Selection rules |
| --- | --- |
| `fixed_weight` | Explicit labelled options; dumbbells additionally retain the confirmed source collections and sorted-union rule |
| `selectorized` | Known main labels, minimum/maximum assertions, scoped increment evidence, and separately confirmed installed add-ons |
| `plate_loaded` | Shared `plate_inventory_id`, loading arrangement, an optional base-quantity reference, and confirmed limit references |
| `elastic` | Band IDs, colours, dimensions and resistance ranges; no fixed kilogram mapping |

The plate resource owns its denominations and sufficient-quantity policy once.
Five profiles reference it. Plate combinations are not enumerated: arrangement
and applicable machine limits remain unresolved. Published machine limits stay
in specifications until their installed applicability and basis are confirmed.

Load options have stable IDs and describe physical choices. They do not implicitly
equal the Hevy `weight_kg` value. A known option can exist before its recording
mapping is established. The new leg extension retains only the confirmed
10, 25, 40 lb main labels; 250 lb is a candidate maximum. Published add-ons are
not silently copied into `installed_add_ons`.

`availability.options_complete` concerns available physical choices for the
profile, not a complete set of recorded kilogram values. The band profile's
completeness covers the four Athlete-listed variants only. `quantity_policy`
is independent: `unknown`, `sufficient_for_load_recommendations`, or
`from_plate_inventory`. Exact plate counts remain untracked and unnecessary.

## Recording and history

`recording` separates the logged unit, per-implement/per-cable/combined basis,
equipment-base inclusion, load meaning, and mapping status. `load_meaning` is
`resistance`, `assistance`, or `exercise_dependent`. These conventions are
configuration-specific; another use of the same equipment can have a different
profile. A confirmed profile is not confirmation that a particular Set used it.

The JSON retains the historical sled v1 numeric mapping: combined load includes
the referenced 32 kg base plus added plates. Its possible historical 32.5 kg
assumption remains an uncertainty with unknown affected sessions. That inventory conversion did not create a correction or historical alias. A later
Athlete-authorized correction changed selected historical weights to plates only;
its Hevy application is incomplete. See the database schema document and correction
audit before interpreting historical performances. Cable mappings remain candidates,
and their rounding hypothesis was preserved without becoming calculator policy.

The current schema models this known base-plus-added-mass mapping and unresolved
mappings. Extend it with a reviewed explicit mapping shape when another recording
convention is established; do not bypass it with an arbitrary multiplier.
Elastic profiles intentionally have no force-extension curve until one is known.

There are no Workout Item or Set assignments in this file. Future performed
assignments will reference a profile ID; physical Set selections may reference
option/band IDs. Once referenced, profile versions and selected options must be
preserved. A correction should supersede the version and trigger review of
affected interpretations. Before integration, these remain editable drafts.

## Validation

With the existing Python `jsonschema` package available:

```bash
python3 - <<'PY'
import json
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker

schema = json.loads(Path('equipment.schema.json').read_text())
inventory = json.loads(Path('equipment.json').read_text())
Draft202012Validator.check_schema(schema)
Draft202012Validator(schema, format_checker=FormatChecker()).validate(inventory)
print('Equipment JSON structure is valid.')
PY
```

JSON Schema checks shapes, required fields, loading discriminators, and recording
status consistency. It does not resolve cross-record references or establish
evidence truth. Editing also requires checking unique IDs, parent/profile/plate/
quantity/evidence references, and the scope of assertions. The version 2 migration
checked these links, retained all source URLs and original equipment IDs, and
verified the confirmed weights, band dimensions/ranges, and revision alternatives.

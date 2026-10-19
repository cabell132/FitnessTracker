"""Render coverage findings without overstating model readiness."""


def modelling_report(result: dict) -> list[str]:
    """Explain the readiness screen without claiming a fitted model or a sample-size law.

    Args:
        result (dict): Coverage results.

    Returns:
        list[str]: Markdown lines for the modelling decision and reproducibility.
    """
    return _modelling_decision(result) + _rating_guidance(result) + _reproduction(result)


def _modelling_decision(result: dict) -> list[str]:
    """Describe chronological coverage and its interpretation limits.

    Args:
        result (dict): Coverage findings and snapshot provenance.

    Returns:
        list[str]: Coverage screen and interpretation Markdown lines.
    """
    groups = result["modelling_coverage"]
    test_days = sum(len(group["eligible_test_days"]) for group in groups)
    return [
        "",
        "## Modelling decision",
        "",
        f"**{test_days} exercise/setup test dates pass the initial coverage screen.** "
        "No regression was fitted and no baseline-versus-model performance claim is made.",
        "",
        f"The optimistic screen retains {result['numeric_candidates']} rated Sets with positive "
        "load/reps, assigned numeric-loading equipment, normal Set type, and consistent "
        "source links/values. Timed/distance work, bands, bodyweight, warmup/drop Set types "
        "and unresolved identities are excluded. Equipment assignments are used as recorded; "
        "they are not newly verified here, and unknown assignments are never filled from defaults.",
        "",
        f"Of these, {result['point_candidates']} ratings are above the RPE floor, spread across "
        f"{len(groups)} exercise/setup groups, with at most "
        f"{max((g['days'] for g in groups), default=0)} rated days per group. "
        "These remain *candidates*, not confirmed comparable working Sets. Normal Hevy Set "
        "type does not prove working role, and normal parts of dropsets are still present "
        "in this optimistic count. Prescription, tempo, grouping, interruption and setup "
        "review can only reduce this candidate pool.",
        "",
        "The engineering screen requires at least three earlier rated days and two loads "
        "within six weeks for the same exercise/setup, plus a strictly later evaluation day. "
        "This is a minimal opportunity to attempt evaluation, not an academically established "
        "sample-size threshold or a claim that four sessions would be sufficient. No sets "
        "from the evaluation date contribute to its training coverage.",
        "",
        "A regression could numerically fit the available rows, but repeated Sets are not "
        "independent sessions. When load changes only between days, load effects cannot be "
        "cleanly separated from changed prescriptions, preparation and day-to-day capacity. "
        "Unrated older performances remain useful completion evidence; they do not become "
        "exact capacity labels by imputing RPE.",
        "",
    ]


def _rating_guidance(result: dict) -> list[str]:
    """Keep the Athlete-confirmed scale and next experiment together.

    Args:
        result (dict): Coverage findings and snapshot provenance.

    Returns:
        list[str]: Confirmed RPE interpretation and next-experiment Markdown lines.
    """
    return [
        "### RPE scale confirmed by the Athlete",
        "",
        "On 2026-09-19 the Athlete confirmed that ratings mean reps remaining, and that "
        "Hevy's minimum RPE 6 means **four or more reps remaining**. "
        f"There are {result['capacity_lower_bounds']} such ratings. They supply a lower bound "
        "(completed reps + 4), not an exact capacity target. In statistical terms the "
        "capacity observation is right-censored. A future model could use a censored "
        "likelihood; an initial ordinary regression should omit those point targets while "
        "retaining them for coverage and lower-bound checks. Half-point ratings are retained "
        "as recorded; no unconfirmed exact half-rep conversion is applied in this audit.",
        "",
        "### Next experiment",
        "",
        "Continue normal logging and re-run this audit after more repeated exposures. "
        "Review source identity and equipment gaps before selecting the cohort. Start with "
        "same-exercise/setup straight working Sets, treating other structures as explicitly "
        "unvalidated rather than dropping them from product scope. Compare the existing "
        "progression policy with a small RPE-aware candidate on strictly later Workouts, "
        "evaluating whole-prescription completion and RPE prediction separately. No target "
        "RPE range has been adopted. No failure testing or training changes are requested.",
        "",
    ]


def _reproduction(result: dict) -> list[str]:
    """Explain offline replay, explicit refresh and snapshot provenance.

    Args:
        result (dict): Coverage findings and snapshot provenance.

    Returns:
        list[str]: Replay instructions and snapshot-provenance Markdown lines.
    """
    return [
        "## Reproduce",
        "",
        "```bash",
        "uv run python -m scripts.audit_rpe_history",
        "```",
        "",
        "This replays the local frozen `rpe-history-snapshot.json`, writes "
        "`rpe-coverage-results.json` and this report, and needs no database or credentials.",
        "",
        "An explicit refresh replaces the local research snapshot using the configured "
        "PostgreSQL database in a read-only repeatable-read transaction:",
        "",
        "```bash",
        "varlock run -- uv run python -m scripts.audit_rpe_history --refresh",
        "```",
        "",
        "The query preserves complete blocks from six weeks before the first cached RPE, "
        "including unrated Sets and independent Hevy values/source IDs. Source observations "
        "and Coach text are current snapshots, not proven historical prescription versions. "
        "Configured rest and completion taps are not interpreted as measured recovery. "
        "The audit does not fetch newer workouts from Hevy.",
        "",
        f"Snapshot SHA-256: `{result['snapshot_sha256']}`.",
    ]


def render(result: dict) -> str:
    """Render a local research report, keeping coverage distinct from model validation.

    Args:
        result (dict): Coverage results with snapshot provenance.

    Returns:
        str: Markdown report.
    """
    lines = [
        "# RPE history audit",
        "",
        f"Snapshot captured {result['captured_at']}. Latest cached Workout: {result['latest_workout']}.",
        "No remote refresh, database writes or changes to load recommendations.",
        "",
        "## Coverage",
        "",
        f"- **{result['rated_sets']} rated Sets** across **{result['rated_workouts']} Workouts**, "
        f"{result['rated_blocks']} exercise blocks and {result['rated_exercises']} tracker exercise identities.",
        f"- Ratings span {result['first_rpe']} to {result['last_rpe']}: "
        f"{result['rated_sets']}/{result['era_sets']} Sets in that period.",
        f"- Final logged Sets rated: {result['rated_last_sets']}/{result['era_last_sets']}; "
        "this does not establish that those Sets were working Sets.",
        f"- {result['fractional_ratings']} fractional ratings retained without rounding.",
        f"- Tracker-to-Hevy rated-Set mismatches: {result['source_mismatches']}; "
        f"duplicated source links: {result['duplicate_source_sets']}.",
        f"- Performed weight/reps/RPE value discrepancies: {result['source_value_mismatches']}. "
        "Identity/link issues above are counted separately from value discrepancies.",
        f"- Rated Sets with unassigned equipment: {result['unassigned_equipment']}; "
        f"placeholder exercise identity: {result['placeholder_identity']}; "
        f"missing linked prescription: {result['missing_prescription']}. These counts overlap.",
        "",
        "### Daily coverage",
        "",
        "| Date | All Sets | Rated |",
        "| --- | ---: | ---: |",
    ]
    lines.extend(f"| {r['day']} | {r['sets']} | {r['rated']} |" for r in result["daily"])
    lines.extend(["", "### Ratings", "", "| RPE | Sets |", "| --- | ---: |"])
    lines.extend(f"| {rating} | {count} |" for rating, count in result["rpe_distribution"].items())
    lines.extend(
        [
            "",
            "### Exercise and recorded equipment",
            "",
            "Unknown equipment is a coverage bucket, not a comparable setup.",
            "",
            "| Exercise | Equipment | Rated Sets | Sessions | Loads | Numeric candidates |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    lines.extend(
        f"| {r['exercise'].strip()} | {r['equipment']} | {r['rated_sets']} | "
        f"{r['sessions']} | {r['weights']} | {r['numeric_candidates']} |"
        for r in result["exercise_coverage"]
    )
    lines.extend(modelling_report(result))
    return "\n".join(lines) + "\n"

"""Offline source validation and chronological RPE coverage analysis."""

from __future__ import annotations

import pandas as pd


def source_consistency(frame: pd.DataFrame) -> pd.Series:
    """Check source identity and performed values without repairing mismatches.

    Args:
        frame (pd.DataFrame): Snapshot Set rows.

    Returns:
        pd.Series: Whether each row has consistent linked Hevy evidence.
    """
    result = (
        frame[["set_source_id", "item_source_id", "workout_source_id", "exercise_source_id"]]
        .notna()
        .all(axis=1)
    )
    for left, right in (
        ("set_source_item_id", "item_source_id"),
        ("item_source_workout_id", "workout_source_id"),
        ("item_source_exercise_id", "exercise_source_id"),
        ("weight", "source_weight"),
        ("reps", "source_reps"),
        ("rpe", "source_rpe"),
        ("set_type", "source_type"),
    ):
        result &= frame[left].eq(frame[right]) | (frame[left].isna() & frame[right].isna())
    return result


def prepare(snapshot: dict) -> pd.DataFrame:
    """Validate and annotate the frozen source without assigning exercise roles.

    Args:
        snapshot (dict): Captured database records and provenance.

    Returns:
        pd.DataFrame: Rows with coverage and source-quality annotations.

    Raises:
        ValueError: The snapshot contains duplicate tracker Set IDs.
    """
    frame = pd.DataFrame(snapshot["rows"])
    for column in (
        "weight",
        "reps",
        "rpe",
        "duration_seconds",
        "distance_meters",
        "source_weight",
        "source_reps",
        "source_rpe",
    ):
        frame[column] = pd.to_numeric(frame[column], errors="raise")
    if frame["set_id"].duplicated().any():
        message = "Duplicate tracker Set IDs in snapshot"
        raise ValueError(message)
    frame["day"] = pd.to_datetime(frame["performed_at"], utc=True).dt.strftime("%Y-%m-%d")
    frame["rated"] = frame["rpe"].notna()
    frame["last_set"] = frame["set_index"].eq(
        frame.groupby("item_id")["set_index"].transform("max")
    )
    frame["source_consistent"] = source_consistency(frame)
    frame["duplicate_source"] = frame["set_source_id"].notna() & frame["set_source_id"].duplicated(
        keep=False
    )
    frame["valid_rating"] = frame["rpe"].between(6, 10)
    # Athlete confirmed 2026-09-19: Hevy's floor means FOUR OR MORE RIR.
    # Preserve it as a lower bound, never as an exact regression target.
    frame["capacity_lower_bound"] = frame["rated"] & frame["rpe"].eq(6)
    frame["numeric_candidate"] = (
        frame["rated"]
        & frame["valid_rating"]
        & frame["weight"].gt(0)
        & frame["reps"].gt(0)
        & frame["duration_seconds"].fillna(0).eq(0)
        & frame["distance_meters"].fillna(0).eq(0)
        & frame["equipment_id"].notna()
        & frame["loading_type"].isin(["fixed_weight", "selectorized", "plate_loaded"])
        & frame["set_type"].eq("normal")
        & frame["source_consistent"]
        & ~frame["duplicate_source"]
        & ~frame["exercise"].str.contains("PLACEHOLDER", case=False)
    )
    frame["point_candidate"] = frame["numeric_candidate"] & frame["rpe"].gt(6)
    return frame


def exercise_coverage(frame: pd.DataFrame) -> pd.DataFrame:
    """Describe exercise/setup variation without pooling unknown setups.

    Args:
        frame (pd.DataFrame): Prepared source records.

    Returns:
        pd.DataFrame: Coverage per exercise and recorded equipment assignment.
    """
    rated = frame.loc[frame["rated"]].copy()
    rated["equipment"] = rated["equipment"].fillna("Unassigned")
    rated["equipment_id"] = rated["equipment_id"].astype("Int64")
    group = rated.groupby(["exercise_id", "exercise", "equipment_id", "equipment"], dropna=False)
    return (
        group.agg(
            rated_sets=("set_id", "size"),
            sessions=("workout_id", "nunique"),
            days=("day", "nunique"),
            weights=("weight", "nunique"),
            rep_values=("reps", "nunique"),
            rpe_values=("rpe", "nunique"),
            first_day=("day", "min"),
            last_day=("day", "max"),
            numeric_candidates=("numeric_candidate", "sum"),
            point_candidates=("point_candidate", "sum"),
        )
        .reset_index()
        .sort_values(["sessions", "rated_sets"], ascending=False)
    )


def modelling_coverage(frame: pd.DataFrame) -> list[dict]:
    """Count candidate training dates and load variation before each later date.

    This is an optimistic screen, before reviewing working role, execution, rest
    purpose and prescriptions. Passing it would not establish comparability.

    Args:
        frame (pd.DataFrame): Prepared source records.

    Returns:
        list[dict]: Candidate groups and chronological evaluation opportunity counts.
    """
    candidates = frame.loc[frame["point_candidate"]]
    results = []
    for (exercise_id, equipment_id), group in candidates.groupby(["exercise_id", "equipment_id"]):
        eligible_dates = []
        for day in sorted(group["day"].unique()):
            cutoff = (pd.Timestamp(day) - pd.Timedelta(days=42)).strftime("%Y-%m-%d")
            history = group.loc[group["day"].lt(day) & group["day"].ge(cutoff)]
            if history["day"].nunique() >= 3 and history["weight"].nunique() >= 2:
                eligible_dates.append(day)
        results.append(
            {
                "exercise_id": int(exercise_id),
                "equipment_id": int(equipment_id),
                "exercise": group["exercise"].iloc[0],
                "equipment": group["equipment"].iloc[0],
                "sets": len(group),
                "days": int(group["day"].nunique()),
                "weights": sorted(group["weight"].unique().tolist()),
                "eligible_test_days": eligible_dates,
            }
        )
    return results


def source_value_mismatches(rated: pd.DataFrame) -> int:
    """Count value discrepancies separately from unresolved exercise identity.

    Args:
        rated (pd.DataFrame): Rated source rows.

    Returns:
        int: Number of rows with differing performed values.
    """
    mismatch = pd.Series(data=False, index=rated.index)
    for field in ("weight", "reps", "rpe"):
        other = rated[f"source_{field}"]
        mismatch |= ~(rated[field].eq(other) | (rated[field].isna() & other.isna()))
    return int(mismatch.sum())


def summarize(frame: pd.DataFrame) -> dict:
    """Produce machine-readable denominators, coverage and exclusion counts.

    Args:
        frame (pd.DataFrame): Prepared source records.

    Returns:
        dict: Coverage results; exclusions overlap and are not an additive funnel.
    """
    rated = frame.loc[frame["rated"]]
    era = frame.loc[frame["day"].ge(rated["day"].min())]
    positions = era.groupby("set_index").agg(sets=("set_id", "size"), rated=("rated", "sum"))
    return {
        "first_rpe": rated["day"].min(),
        "last_rpe": rated["day"].max(),
        "rated_sets": len(rated),
        "rated_workouts": int(rated["workout_id"].nunique()),
        "rated_blocks": int(rated["item_id"].nunique()),
        "rated_exercises": int(rated["exercise_id"].nunique()),
        "era_sets": len(era),
        "era_blocks": int(era["item_id"].nunique()),
        "rated_last_sets": int(rated["last_set"].sum()),
        "era_last_sets": int(era["last_set"].sum()),
        "rpe_distribution": {
            str(k): int(v) for k, v in rated["rpe"].value_counts().sort_index().items()
        },
        "fractional_ratings": int(rated["rpe"].mod(1).ne(0).sum()),
        "capacity_lower_bounds": int(rated["capacity_lower_bound"].sum()),
        "source_mismatches": int((~rated["source_consistent"]).sum()),
        "source_value_mismatches": source_value_mismatches(rated),
        "duplicate_source_sets": int(rated["duplicate_source"].sum()),
        "unassigned_equipment": int(rated["equipment_id"].isna().sum()),
        "placeholder_identity": int(
            rated["exercise"].str.contains("PLACEHOLDER", case=False).sum()
        ),
        "missing_prescription": int(rated["prescription_id"].isna().sum()),
        "numeric_candidates": int(rated["numeric_candidate"].sum()),
        "point_candidates": int(rated["point_candidate"].sum()),
        "daily": era.groupby("day")
        .agg(sets=("set_id", "size"), rated=("rated", "sum"))
        .reset_index()
        .to_dict("records"),
        "positions": positions.reset_index().to_dict("records"),
        "exercise_coverage": exercise_coverage(frame).to_dict("records"),
        "modelling_coverage": modelling_coverage(frame),
    }

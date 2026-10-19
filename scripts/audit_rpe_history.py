"""Audit RPE modelling coverage from a frozen, read-only database snapshot.

Run ``python -m scripts.audit_rpe_history`` to replay the audit offline. Refresh
explicitly with ``varlock run -- python -m scripts.audit_rpe_history --refresh``.
This research command never imports, repairs, or updates training records.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from scripts.rpe_history import (
    exercise_coverage,
    modelling_coverage,
    modelling_report,
    prepare,
    render,
    source_consistency,
    source_value_mismatches,
    summarize,
)

__all__ = [
    "exercise_coverage",
    "modelling_coverage",
    "modelling_report",
    "prepare",
    "render",
    "source_consistency",
    "source_value_mismatches",
    "summarize",
]

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs/research/rpe-history-snapshot.json"
RESULT = ROOT / "docs/research/rpe-coverage-results.json"
REPORT = ROOT / "docs/research/rpe-coverage.md"

# Include complete blocks and pre-RPE history, not just rated rows. This allows
# coverage denominators and source-link checks to be reproduced independently.
QUERY = """
SELECT s.id AS set_id, s.workout_item_id AS item_id, s.index AS set_index,
       s.type AS set_type, s.weight_kg AS weight, s.reps, s.rpe,
       s.duration_seconds, s.distance_meters, s.completed_at,
       i.workout_id, i.position AS item_position, i.equipment_id,
       i.rest AS configured_rest, w.start_date AS performed_at,
       w.title AS workout_title, w.hevy_app_id AS workout_source_id,
       e.id AS exercise_id, e.name AS exercise,
       e.hevy_app_id AS exercise_source_id,
       eq.name AS equipment, eq.loading_type,
       tc.id AS prescription_id, tc.info AS prescription,
       tc.is_circuit, tc.workout_id AS prescription_workout_id,
       w.true_coach_id AS coach_workout_id,
       i.hevy_app_id AS item_source_id, hi.workout_id AS item_source_workout_id,
       hi.exercise_id AS item_source_exercise_id,
       hi.notes AS source_notes, hi.superset_id,
       s.hevy_app_id AS set_source_id, hs.workout_item_id AS set_source_item_id,
       hs.weight_kg AS source_weight, hs.reps AS source_reps,
       hs.rpe AS source_rpe, hs.type AS source_type,
       hw.updated_at AS source_observed_at
FROM "Sets" s
JOIN "WorkoutItem" i ON i.id=s.workout_item_id
JOIN "Workout" w ON w.id=i.workout_id
JOIN "Exercise" e ON e.id=i.exercise_id
LEFT JOIN "Equipment" eq ON eq.id=i.equipment_id
LEFT JOIN "TrueCoachWorkoutItem" tc ON tc.id=i.true_coach_id
LEFT JOIN "HevyAppWorkoutItem" hi ON hi.id=i.hevy_app_id
LEFT JOIN "HevyAppSets" hs ON hs.id=s.hevy_app_id
LEFT JOIN "HevyAppWorkout" hw ON hw.id=w.hevy_app_id
WHERE w.start_date >= :since
ORDER BY w.start_date, i.position, i.id, s.index, s.id
"""

SOURCE_SUMMARY = """
SELECT COUNT(*) AS sets, COUNT(s.rpe) AS rated_sets,
       MIN(CASE WHEN s.rpe IS NOT NULL THEN w.start_time END) AS first_rpe,
       MAX(w.start_time) AS latest_workout,
       MAX(w.updated_at) AS latest_cache_update
FROM "HevyAppSets" s
JOIN "HevyAppWorkoutItem" i ON i.id=s.workout_item_id
JOIN "HevyAppWorkout" w ON w.id=i.workout_id
"""


def capture() -> None:
    """Freeze source rows using one PostgreSQL read-only repeatable-read transaction.

    Raises:
        SystemExit: No RPE is available in the configured source cache.
    """
    engine = create_engine(os.environ["DATABASE_URL"], isolation_level="REPEATABLE READ")
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            connection.execute(text("SET TRANSACTION READ ONLY"))
            summary = dict(connection.execute(text(SOURCE_SUMMARY)).mappings().one())
            first = summary["first_rpe"]
            if first is None:
                message = "No RPE recorded in the configured Hevy cache."
                raise SystemExit(message)
            since = pd.Timestamp(first).normalize() - pd.Timedelta(days=42)
            rows = connection.execute(text(QUERY), {"since": since.to_pydatetime()})
            snapshot = {
                "captured_at": datetime.now(UTC).isoformat(),
                "source": "configured PostgreSQL; local tracker and Hevy cache only",
                "transaction_read_only": connection.execute(
                    text("SHOW transaction_read_only")
                ).scalar(),
                "since": since.isoformat(),
                "source_summary": summary,
                "query": QUERY,
                "rows": [dict(row) for row in rows.mappings()],
            }
            transaction.rollback()
    finally:
        engine.dispose()
    SNAPSHOT.write_text(json.dumps(snapshot, default=str, indent=2) + "\n")


def main() -> None:
    """Capture only when requested; otherwise reproduce the audit entirely offline."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", action="store_true", help="Read configured PostgreSQL into a new snapshot"
    )
    args = parser.parse_args()
    if args.refresh:
        capture()
    raw = SNAPSHOT.read_bytes()
    snapshot = json.loads(raw)
    result = summarize(prepare(snapshot))
    result.update(
        {
            "captured_at": snapshot["captured_at"],
            "latest_workout": snapshot["source_summary"]["latest_workout"],
            "snapshot_sha256": hashlib.sha256(raw).hexdigest(),
            "source_summary": snapshot["source_summary"],
        }
    )
    RESULT.write_text(json.dumps(result, indent=2) + "\n")
    REPORT.write_text(render(result))


if __name__ == "__main__":
    try:
        main()
    except SQLAlchemyError as error:
        message = f"Read-only database audit failed ({type(error).__name__}); connection details suppressed."
        raise SystemExit(message) from None

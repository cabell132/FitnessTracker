# ruff: noqa: T201 - command-line status output contains counts only
"""Create the scale table if needed and reconcile VeSync history.

Run through Varlock so credentials stay in the child process environment:
``npm run env:run -- uv run --locked python -m scripts.sync_vesync_scale``.
"""

from __future__ import annotations

import argparse
import os

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from fitness_tracker.apis.vesync import VeSyncClient
from fitness_tracker.apis.true_coach.client import TrueCoachClient
from fitness_tracker.database import Store
from fitness_tracker.database.config import create_database_engine
from fitness_tracker.database.models.vesync import VeSyncWeighIn
from fitness_tracker.sync.vesync import sync_vesync_weigh_ins
from fitness_tracker.sync.tracker_true_coach.sync import TrackerToTrueCoachSyncronizer


def main(argv: list[str] | None = None) -> None:
    """Import the primary profile's history and optionally post kilograms to True Coach.

    Args:
        argv (list[str] | None): CLI arguments; defaults to the process arguments.

    An incompatible existing scale table raises RuntimeError before import begins.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--post-truecoach", action="store_true")
    args = parser.parse_args(argv)
    required = ("VESYNC_EMAIL", "VESYNC_PASSWORD")
    if args.post_truecoach:
        required += ("EMAIL", "TRUECOACH_PASSWORD")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        parser.error(f"Missing required environment variables: {', '.join(missing)}")

    engine = create_database_engine()
    _ensure_scale_table(engine)

    athlete_mode = os.environ.get("VESYNC_ATHLETE_MODE", "false").lower() in {"true", "1"}
    store = Store(engine)
    result = sync_vesync_weigh_ins(store, VeSyncClient.from_env(), athlete_mode=athlete_mode)
    for label, count in (
        ("Scanned", result.scanned),
        ("Imported", result.inserted),
        ("Updated", result.updated),
        ("Other profiles excluded", result.excluded),
        ("Invalid readings skipped", result.invalid),
    ):
        print(f"{label}: {count}")
    if args.post_truecoach:
        true_coach = TrueCoachClient(
            email=os.environ["EMAIL"], password=os.environ["TRUECOACH_PASSWORD"]
        )
        posted = TrackerToTrueCoachSyncronizer(store, true_coach).sync_vesync_weights()
        print(f"True Coach weight entries added: {posted}")


def _ensure_scale_table(engine: Engine) -> None:
    """Create the scale table when absent, or reject an incompatible version.

    Args:
        engine (Engine): Database connection used for table inspection and creation.

    Raises:
        RuntimeError: If the existing table does not match the importer model.
    """
    table = VeSyncWeighIn.__table__
    inspector = inspect(engine)
    if inspector.has_table(table.name):
        actual = {column["name"] for column in inspector.get_columns(table.name)}
        expected = {column.name for column in table.columns}
        if actual != expected:
            msg = "Existing VeSync table columns do not match the importer model"
            raise RuntimeError(msg)
    else:
        table.create(engine, checkfirst=True)


if __name__ == "__main__":
    main()

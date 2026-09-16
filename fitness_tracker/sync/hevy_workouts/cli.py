"""Agent CLI for the complete resumable Hevy workflow."""

import argparse
import json
import sys
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from fitness_tracker.apis.exceptions import APIError
from fitness_tracker.config import Config
from fitness_tracker.database import Store
from fitness_tracker.sync.hevy_workouts.progress import SyncProgress
from fitness_tracker.sync._deps import SyncDeps
from fitness_tracker.sync.hevy_workouts.workflow import HevyWorkoutSync


def add_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register one operation and its review/resume controls.

    Args:
        subparsers (argparse._SubParsersAction): Parent command registry.
    """
    parser = subparsers.add_parser(
        "sync-hevy", help="Import, reconcile and sync Hevy Workouts; resume pending work"
    )
    parser.add_argument("--workout-id")
    parser.add_argument("--decisions", type=Path)
    parser.add_argument(
        "--review-only",
        action="store_true",
        help="Import sources and prepare review; no remote writes",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("reports"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--status", action="store_true", help="Read pending progress without calling platforms"
    )


def run(args: argparse.Namespace) -> int:
    """Run or inspect the workflow and emit a machine-readable outcome.

    Args:
        args (argparse.Namespace): Parsed CLI arguments.

    Returns:
        int: Verified outcome and artifact references.
    """
    config = Config.from_env()
    engine = create_engine(config.database_url)
    try:
        if args.status:
            progress = SyncProgress(Store(engine))
            result = {"pending": [progress.get(i) for i in progress.pending()]}
        else:
            workflow = HevyWorkoutSync(SyncDeps.from_config(engine, config), args.output_dir)
            result = workflow.run(
                args.workout_id, decisions_path=args.decisions, review_only=args.review_only
            )
    except (ValueError, RuntimeError, SQLAlchemyError, APIError) as error:
        result = {"ok": False, "error": str(error)}
    sys.stdout.write(json.dumps(result, default=str, indent=None if args.json else 2) + "\n")
    return 0 if result.get("ok", True) else 2

"""Targeted Concept2 commands load no other platform clients."""

import argparse
from dataclasses import asdict
from datetime import date, datetime
import json
import os
from pathlib import Path
import sys

from pydantic import BaseModel, JsonValue, SecretStr, TypeAdapter, ValidationError
from sqlalchemy.engine import Engine
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from fitness_tracker.apis.concept2 import Concept2APIError, Concept2Client, ResultDocument
from fitness_tracker.database import Store
from fitness_tracker.database.models.concept2 import Concept2Result, Concept2ResultSet
from fitness_tracker.sync.concept2_tracker.graphs import generate_pace_graph
from fitness_tracker.sync.concept2_tracker.bike_graph import BikeReviewOptions, generate_bike_review
from fitness_tracker.sync.concept2_tracker.linking import (
    Concept2LinkService,
    EquipmentRegistration,
    ResultMapping,
)
from fitness_tracker.sync.concept2_tracker.sync import Concept2SyncService


class SavedDocument(BaseModel):
    """Saved preview entries must include both resource fields."""

    raw_result: dict[str, JsonValue]
    raw_strokes: dict[str, JsonValue] | None


def add_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register Concept2 commands on the existing CLI.

    Args:
        subparsers (argparse._SubParsersAction): Parent command collection.
    """
    parser = subparsers.add_parser("concept2", help="Preview, import, and link Concept2 results")
    commands = parser.add_subparsers(dest="concept2_command", required=True)
    for name in ("preview", "import"):
        command = commands.add_parser(name)
        command.add_argument("--result-id", type=int)
        command.add_argument("--from-date", type=date.fromisoformat)
        command.add_argument("--to-date", type=date.fromisoformat)
        if name == "preview":
            command.add_argument("--output", type=Path)
        else:
            command.add_argument(
                "--input", type=Path, help="Import a saved preview instead of making API requests"
            )
            _database_argument(command)
    graph = commands.add_parser("graph", help="Generate a pace PNG from a saved Concept2 preview")
    graph.add_argument("--input", type=Path, required=True)
    graph.add_argument("--output", type=Path, required=True)
    graph.add_argument("--style", choices=("pace", "detailed-bike"), default="pace")
    graph.add_argument("--heart-rate-csv", type=Path)
    graph.add_argument("--heart-rate-start", type=datetime.fromisoformat)
    graph.add_argument("--title", help="Optional session title for the detailed review")
    _local_parsers(commands)


def _database_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--database-path", type=Path, help="Explicit SQLite file; otherwise use DATABASE_URL"
    )


def _local_parsers(commands: argparse._SubParsersAction) -> None:
    for name in (
        "inspect",
        "reconcile",
        "map-result",
        "link-set",
        "create-workout",
        "register-equipment",
        "populate-item",
        "replace-item-measurements",
    ):
        command = commands.add_parser(name)
        _database_argument(command)
        if name == "map-result":
            for field in ("result-id", "exercise-id", "equipment-id"):
                command.add_argument(f"--{field}", type=int, required=True)
        elif name == "link-set":
            command.add_argument("--source-set-id", type=int, required=True)
            command.add_argument("--tracker-set-id", type=int, required=True)
        elif name in ("create-workout", "populate-item", "replace-item-measurements"):
            command.add_argument("--source-set-id", type=int, action="append", required=True)
            if name == "create-workout":
                command.add_argument("--title", required=True)
            else:
                command.add_argument("--workout-item-id", type=int, required=True)
        elif name == "register-equipment":
            command.add_argument("--exercise-name", required=True)
            command.add_argument("--equipment-name", required=True)
            command.add_argument(
                "--machine-type",
                choices=("skierg", "rower", "dynamic", "slides", "bike"),
                required=True,
            )
    sandbox = commands.add_parser("init-sandbox")
    sandbox.add_argument("--database-path", type=Path, required=True)


def run(args: argparse.Namespace) -> int:
    """Execute a targeted command, reporting errors without credential-bearing SQL.

    Args:
        args (argparse.Namespace): Parsed Concept2 command.

    Returns:
        int: Zero on success, one on validation or transport failure.
    """
    try:
        output = _execute(args)
    except (Concept2APIError, ValueError, OSError, RuntimeError) as error:
        message = "Invalid Concept2 input." if isinstance(error, ValidationError) else str(error)
        sys.stderr.write(f"{message}\n")
        return 1
    except SQLAlchemyError:
        sys.stderr.write(
            "Database operation failed; check schema, IDs, and connection configuration. Transaction rolled back.\n"
        )
        return 1
    sys.stdout.write(json.dumps(output, indent=2, default=str) + "\n")
    return 0


def _client() -> Concept2Client:
    token = os.environ.get("CONCEPT2_ACCESS_TOKEN", "").strip()
    if not token or token.startswith("varlock("):
        msg = "Run through varlock run with CONCEPT2_ACCESS_TOKEN configured."
        raise ValueError(msg)
    return Concept2Client(SecretStr(token))


def _validate_filters(args: argparse.Namespace) -> None:
    if args.from_date and args.to_date and args.from_date > args.to_date:
        msg = "from-date must not be after to-date."
        raise ValueError(msg)
    if args.result_id is not None and (args.result_id <= 0 or args.from_date or args.to_date):
        msg = "Use a positive result ID or a date range."
        raise ValueError(msg)


def _documents(args: argparse.Namespace) -> list[ResultDocument]:
    _validate_filters(args)
    client = _client()
    return (
        [client.get_result(args.result_id)]
        if args.result_id
        else client.results(from_date=args.from_date, to_date=args.to_date)
    )


def _execute(args: argparse.Namespace) -> object:
    if args.concept2_command == "graph":
        return _graph_command(args)
    if args.concept2_command == "preview":
        payload = [
            {"raw_result": doc.raw_result, "raw_strokes": doc.raw_strokes}
            for doc in _documents(args)
        ]
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x") as output:
                json.dump(payload, output, indent=2)
            return {
                "result_count": len(payload),
                "preview_file": str(args.output),
                "database_changed": False,
            }
        return payload
    if args.concept2_command == "init-sandbox":
        with args.database_path.open("x"):
            pass
        engine = create_engine(f"sqlite:///{args.database_path.resolve()}")
        store = Store(engine)
        store.init_db()
        engine.dispose()
        return {"sandbox": str(args.database_path)}
    store, engine = _store(args)
    try:
        return _local_command(args, store)
    finally:
        engine.dispose()


def _store(args: argparse.Namespace) -> tuple[Store, Engine]:
    if args.database_path:
        if not args.database_path.is_file():
            msg = "Database file does not exist; create a disposable database with init-sandbox first."
            raise ValueError(msg)
        url = f"sqlite:///{args.database_path.resolve()}"
    else:
        url = os.environ.get("DATABASE_URL", "")
        if not url:
            msg = "Provide --database-path or inject DATABASE_URL through Varlock."
            raise ValueError(msg)
    engine = create_engine(url)
    return Store(engine), engine


def _local_command(args: argparse.Namespace, store: Store) -> object:
    service = Concept2LinkService(store)
    match args.concept2_command:
        case "import":
            return _import_command(args, store)
        case "reconcile":
            return Concept2SyncService(store, _client()).reconcile()
        case "inspect":
            return [
                {
                    "result": result.to_dict(),
                    "sets": [
                        row.to_dict()
                        for row in store.query_all(Concept2ResultSet, result_id=result.id)
                    ],
                }
                for result in store.query_all(Concept2Result)
            ]
        case "register-equipment":
            return service.register_equipment(
                EquipmentRegistration(args.exercise_name, args.equipment_name, args.machine_type)
            )
        case "replace-item-measurements":
            service.replace_item_measurements(args.source_set_id, args.workout_item_id)
        case "map-result":
            service.map_result(ResultMapping(args.result_id, args.exercise_id, args.equipment_id))
        case "link-set":
            service.link_set(args.source_set_id, args.tracker_set_id)
        case "create-workout":
            return {"workout_id": service.create_workout(args.source_set_id, args.title)}
        case "populate-item":
            service.populate_item(args.source_set_id, args.workout_item_id)
    return {"status": "applied"}


def _import_command(args: argparse.Namespace, store: Store) -> dict[str, int]:
    if args.input:
        if args.result_id is not None or args.from_date or args.to_date:
            msg = "Saved-preview import cannot be combined with API filters."
            raise ValueError(msg)
        records = json.loads(args.input.read_text())
        if not isinstance(records, list):
            msg = "Expected a preview array."
            raise ValueError(msg)
        documents = [_saved_document(record) for record in records]
        return asdict(Concept2SyncService(store).import_documents(documents))
    _validate_filters(args)
    return asdict(
        Concept2SyncService(store, _client()).sync(
            result_id=args.result_id, from_date=args.from_date, to_date=args.to_date
        )
    )


def _saved_document(record: object) -> ResultDocument:
    document = SavedDocument.model_validate(record)
    return ResultDocument.parse(document.raw_result, document.raw_strokes)


def _graph_command(args: argparse.Namespace) -> dict[str, str]:
    records = TypeAdapter(list[SavedDocument]).validate_json(args.input.read_text())
    documents = sorted(
        (ResultDocument.parse(record.raw_result, record.raw_strokes) for record in records),
        key=lambda document: document.result.date,
    )
    if args.style == "detailed-bike":
        if len(documents) != 1:
            msg = "Detailed BikeErg reviews require exactly one result."
            raise ValueError(msg)
        return {
            "png": str(
                generate_bike_review(
                    documents[0],
                    args.output,
                    BikeReviewOptions(args.heart_rate_csv, args.heart_rate_start, args.title),
                )
            )
        }
    if args.heart_rate_csv or args.heart_rate_start or args.title:
        msg = "Heart-rate and title options require --style detailed-bike."
        raise ValueError(msg)
    return {"png": str(generate_pace_graph(documents, args.output))}

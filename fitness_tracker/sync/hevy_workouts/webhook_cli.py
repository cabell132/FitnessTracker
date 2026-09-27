"""Operate the Hevy webhook receiver and queued agent worker."""

import argparse
import json
import os
import sys
from pathlib import Path

import uvicorn
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError

from fitness_tracker.database import Store
from fitness_tracker.sync.hevy_workouts.webhook_http import create_app
from fitness_tracker.sync.hevy_workouts.webhook_inbox import WebhookInbox
from fitness_tracker.sync.hevy_workouts.webhook_worker import WebhookWorker

REPO = Path(__file__).resolve().parents[3]


def add_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register local receiver, worker and queue inspection commands.

    Args:
        subparsers (argparse._SubParsersAction): Parent CLI command registry.
    """
    parser = subparsers.add_parser("hevy-webhook", help="Receive and process Hevy Workout webhooks")
    actions = parser.add_subparsers(dest="webhook_action", required=True)
    actions.add_parser("serve", help="Serve the localhost-only webhook endpoint")
    actions.add_parser("worker", help="Run the single queued agent worker")
    actions.add_parser("status", help="Show durable webhook jobs as JSON")
    retry = actions.add_parser("retry", help="Queue a blocked Workout after resolving its decision")
    retry.add_argument("workout_id")


def _inbox() -> WebhookInbox:
    url = os.environ.get("DATABASE_URL")
    if not url:
        message = "DATABASE_URL is required for webhook commands"
        raise RuntimeError(message)
    engine = create_engine(url)
    if not inspect(engine).has_table("HevyWebhookJob"):
        message = "HevyWebhookJob schema is missing; check Alembic before starting"
        raise RuntimeError(message)
    return WebhookInbox(Store(engine))


def _receiver_secret() -> str:
    secret = os.environ.get("HEVY_WEBHOOK_AUTH_TOKEN", "")
    if len(secret) < 32:
        message = "HEVY_WEBHOOK_AUTH_TOKEN must have at least 32 characters"
        raise RuntimeError(message)
    return secret


def run(args: argparse.Namespace) -> int:
    """Execute one webhook command without invoking the broad sync cascade.

    Args:
        args (argparse.Namespace): Parsed webhook command.

    Returns:
        int: Exit status.
    """
    try:
        inbox = _inbox()
        if args.webhook_action == "serve":
            uvicorn.run(
                create_app(_receiver_secret(), inbox.enqueue),
                host="127.0.0.1",
                port=8792,
                access_log=False,
            )
            return 0
        if args.webhook_action == "worker":
            WebhookWorker(inbox, REPO).run_forever()
            return 0
        if args.webhook_action == "status":
            sys.stdout.write(json.dumps({"jobs": inbox.status()}) + "\n")
            return 0
        if args.webhook_action == "retry":
            queued = inbox.retry(args.workout_id)
            sys.stdout.write(json.dumps({"queued": queued, "workout_id": args.workout_id}) + "\n")
            return 0 if queued else 2
    except (RuntimeError, SQLAlchemyError, OSError) as error:
        message = str(error) if isinstance(error, RuntimeError) else "Webhook database unavailable"
        sys.stdout.write(json.dumps({"ok": False, "error": message}) + "\n")
        return 2
    return 2

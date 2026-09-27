"""Durable webhook delivery and worker handoff behavior."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine

from fitness_tracker.database import Store
from fitness_tracker.sync.hevy_workouts.webhook_inbox import WebhookInbox

WORKOUT_ID = "f1085cdb-32b2-4003-967d-53a3af8eaecb"
START = datetime(2026, 9, 27, 10, tzinfo=UTC)


def _inbox(tmp_path):
    store = Store(create_engine(f"sqlite:///{tmp_path}/webhook.db"))
    store.init_db()
    return WebhookInbox(store)


def test_delivery_is_durable_and_coalesces_during_an_active_run(tmp_path) -> None:
    inbox = _inbox(tmp_path)
    inbox.enqueue(WORKOUT_ID, now=START)
    assert inbox.next_due(now=START + timedelta(seconds=14)) is None

    first = inbox.next_due(now=START + timedelta(seconds=15))
    assert first is not None
    assert (first.generation, first.attempts) == (1, 1)

    inbox.enqueue(WORKOUT_ID, now=START + timedelta(seconds=20))
    inbox.finish(first, "complete", now=START + timedelta(seconds=21))
    second = inbox.next_due(now=START + timedelta(seconds=35))
    assert second is not None
    assert (second.generation, second.attempts) == (2, 1)
    inbox.finish(second, "complete")

    reopened = WebhookInbox(Store(create_engine(f"sqlite:///{tmp_path}/webhook.db")))
    assert reopened.status()[0]["status"] == "complete"
    assert reopened.next_due(now=START + timedelta(days=1)) is None


def test_crashed_claim_is_recovered_and_failures_back_off(tmp_path) -> None:
    inbox = _inbox(tmp_path)
    inbox.enqueue(WORKOUT_ID, now=START)
    first = inbox.next_due(now=START + timedelta(seconds=15))
    assert first is not None
    assert inbox.next_due(now=START + timedelta(minutes=1)) is None

    inbox.recover_running(now=START + timedelta(minutes=1))
    retry = inbox.next_due(now=START + timedelta(minutes=1))
    assert retry is not None
    assert retry.attempts == 2
    inbox.finish(retry, "failed", error="temporary outage", now=START + timedelta(minutes=1))
    assert inbox.next_due(now=START + timedelta(minutes=2)) is None
    assert inbox.next_due(now=START + timedelta(minutes=3)) is not None


def test_review_required_waits_for_manual_retry(tmp_path) -> None:
    inbox = _inbox(tmp_path)
    inbox.enqueue(WORKOUT_ID, now=START)
    job = inbox.next_due(now=START + timedelta(seconds=15))
    assert job is not None
    inbox.finish(job, "review_required", error="multiple plausible targets")
    assert inbox.next_due(now=START + timedelta(days=1)) is None
    assert inbox.status()[0]["last_error"] == "multiple plausible targets"

    assert inbox.retry(WORKOUT_ID, now=START + timedelta(days=1))
    resumed = inbox.next_due(now=START + timedelta(days=1))
    assert resumed is not None
    assert resumed.generation == 2
    assert resumed.attempts == 1
    assert not inbox.retry("missing")


def test_repeated_failures_stop_after_five_attempts(tmp_path) -> None:
    inbox = _inbox(tmp_path)
    inbox.enqueue(WORKOUT_ID, now=START)
    current = START + timedelta(minutes=2)
    for attempt in range(1, 6):
        job = inbox.next_due(now=current)
        assert job is not None
        assert job.attempts == attempt
        inbox.finish(job, "failed", error="temporary outage", now=current)
        current += timedelta(hours=1)
    assert inbox.status()[0]["status"] == "failed"
    assert inbox.next_due(now=current) is None

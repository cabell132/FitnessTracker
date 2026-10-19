"""Read and normalize the Hevy Workout event stream before import."""

from datetime import UTC, datetime

from fitness_tracker.apis.hevy_app.types import UpdatedWorkout, DeletedWorkout
from fitness_tracker.apis.hevy_app.workouts import HevyAppWorkouts


def fetch_events(
    workouts: HevyAppWorkouts, since: datetime
) -> list[UpdatedWorkout | DeletedWorkout]:
    """Read every source event page without advancing a checkpoint.

    Args:
        workouts (HevyAppWorkouts): Hevy source client.
        since (datetime): Overlapping source watermark boundary.

    Returns:
        list[UpdatedWorkout | DeletedWorkout]: Events in API page order.

    Raises:
        RuntimeError: If any page is missing.
    """
    first = workouts.get_workout_events(since=since)
    if first is None:
        msg = "Hevy events response missing"
        raise RuntimeError(msg)
    events = list(first.events)
    for page in range(2, first.page_count + 1):
        response = workouts.get_workout_events(since=since, page=page)
        if response is None:
            msg = "Hevy events page missing"
            raise RuntimeError(msg)
        events.extend(response.events)
    return events


def _events_without_deleted_updates(
    events: list[UpdatedWorkout | DeletedWorkout],
) -> list[UpdatedWorkout | DeletedWorkout]:
    """Ignore updates for Workouts deleted in the same event batch.

    Args:
        events (list[UpdatedWorkout | DeletedWorkout]): Source events.

    Returns:
        list[UpdatedWorkout | DeletedWorkout]: Ordered events without obsolete updates.
    """
    ordered = sorted(events, key=_event_timestamp)
    deleted_ids = {event.id for event in ordered if isinstance(event, DeletedWorkout)}
    return [
        event
        for event in ordered
        if not isinstance(event, UpdatedWorkout) or event.workout.id not in deleted_ids
    ]


def _event_timestamp(event: UpdatedWorkout | DeletedWorkout) -> datetime:
    value = event.workout.updated_at if isinstance(event, UpdatedWorkout) else event.deleted_at
    timestamp = datetime.fromisoformat(value)
    return timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp.astimezone(UTC)

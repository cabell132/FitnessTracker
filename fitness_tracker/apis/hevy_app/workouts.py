"""Hevy App workout endpoints."""

from datetime import UTC, datetime

from fitness_tracker.apis.base import parse_response
from fitness_tracker.apis.session import APISession
from fitness_tracker.apis.hevy_app.web._resource import WebSession, segment
from fitness_tracker.apis.hevy_app.web.models import WebWorkout
from fitness_tracker.apis.hevy_app.workout_update import SetCorrection, prepare_corrections
from fitness_tracker.apis.hevy_app.workout_update import EditableWorkout, prepare_update
from fitness_tracker.apis.hevy_app.types import (
    PaginatedWorkoutEvents,
    PostWorkoutsRequestBody,
    PostWorkoutsResponse,
    Workout,
    WorkoutResponse,
)


class HevyAppWorkouts:
    """Workout listing, events, and mutation helpers."""

    def __init__(self, session: APISession, web_session: WebSession | None = None) -> None:
        """Attach the REST session used for all workout calls.

        Args:
            session (APISession): Authenticated API session.
            web_session (WebSession | None): Authenticated native session required for edits.
        """
        self._session = session
        self._web_session = web_session
        self.endpoint = "/workouts"

    def get(self, page: int = 1, per_page: int = 10) -> WorkoutResponse | None:
        """List workouts with pagination.

        Args:
            page (int): Page index (1-based).
            per_page (int): Page size.

        Returns:
            WorkoutResponse | None: Parsed list payload, or ``None`` when empty.
        """
        query = {"page": page, "pageSize": per_page}
        data = self._session.make_request(method="GET", endpoint=self.endpoint, params=query)
        return parse_response(data, WorkoutResponse)

    def get_workout(self, workout_id: str) -> Workout | None:
        """Fetch one workout by id.

        Args:
            workout_id (str): Workout id.

        Returns:
            Workout | None: Parsed workout, or ``None`` when empty.
        """
        endpoint = f"{self.endpoint}/{workout_id}"
        data = self._session.make_request(method="GET", endpoint=endpoint)
        return parse_response(data, Workout)

    def get_workout_count(self) -> int:
        """Return total workouts reported by the count endpoint.

        Returns:
            int: Count, or ``0`` when the response is missing.
        """
        endpoint = f"{self.endpoint}/count"
        data = self._session.make_request(method="GET", endpoint=endpoint)
        return int(data["workout_count"]) if data and "workout_count" in data else 0

    def get_workout_events(
        self,
        page: int = 1,
        per_page: int = 10,
        since: datetime = datetime(1970, 1, 1, tzinfo=UTC),
    ) -> PaginatedWorkoutEvents | None:
        """Page workout create/update/delete events after a timestamp.

        Args:
            page (int): Page index (1-based).
            per_page (int): Page size.
            since (datetime): Lower bound; serialized with ``isoformat``.

        Returns:
            PaginatedWorkoutEvents | None: Event page, or ``None`` when empty.
        """
        query = {"page": page, "pageSize": per_page, "since": since.isoformat()}
        endpoint = f"{self.endpoint}/events"
        data = self._session.make_request(method="GET", endpoint=endpoint, params=query)
        return parse_response(data, PaginatedWorkoutEvents)

    def update_workout(  # noqa: PLR0915
        self, workout_id: str, workout: Workout
    ) -> Workout | None:
        """Apply a positional edit through v2 and verify preserved metadata.

        Args:
            workout_id (str): Existing workout ID.
            workout (Workout): Edited public snapshot with its original updated_at.

        Returns:
            Workout | None: Refreshed public workout after verified native readback.

        Raises:
            ValueError: If web auth is unavailable, snapshots conflict, structure
                changes, or readback does not match the intended writable fields.

        Native saves regenerate set IDs and may recalculate PRs. Callers caching
        native identities must refresh their mappings after a successful edit.
        """
        if self._web_session is None:
            message = "A Hevy web session is required for metadata-preserving workout edits"
            raise ValueError(message)
        if workout.id != workout_id:
            message = "Workout ID mismatch"
            raise ValueError(message)
        endpoint = f"/workout/{segment(workout_id)}"
        before = self._web_session.make_request(method="GET", endpoint=endpoint)
        current = EditableWorkout.model_validate(before)
        baseline = self.get_workout(workout_id)
        if baseline is None:
            message = "Current public workout could not be read"
            raise ValueError(message)
        intended = prepare_update(current, baseline, workout)
        latest = self._web_session.make_request(method="GET", endpoint=endpoint)
        if latest != before:
            message = "Workout changed while preparing the update"
            raise ValueError(message)
        self._web_session.make_request(
            method="PUT",
            endpoint=f"/v2/workout/{segment(workout_id)}",
            json={
                "workoutUpdate": intended.model_dump(mode="json", exclude_unset=True),
                "update_routine_values": False,
                "share_to_strava": False,
            },
        )
        actual = self._web_session.make_request(method="GET", endpoint=endpoint)
        if EditableWorkout.model_validate(actual) != intended:
            message = (
                "Hevy workout verification failed after write; inspect remote data before retrying"
            )
            raise ValueError(message)
        return self.get_workout(workout_id)

    def correct_sets(
        self, workout_id: str, expected: WebWorkout, corrections: list[SetCorrection]
    ) -> WebWorkout:
        """Correct reviewed sets through native v2 and verify every writable field.

        Args:
            workout_id (str): Hevy API Workout UUID.
            expected (WebWorkout): Reviewed source identity and metadata.
            corrections (list[SetCorrection]): Reviewed exact Concept2 corrections.

        Returns:
            WebWorkout: Result of the operation.

        Raises:
            ValueError: If evidence is missing, inconsistent, or requires review.
        """
        if self._web_session is None:
            msg = "Hevy web authentication is required for Set corrections"
            raise ValueError(msg)
        endpoint = f"/workout/{segment(workout_id)}"
        before = self._web_session.make_request(method="GET", endpoint=endpoint)
        # The raw session adds request_url; the rich reader removes that transport field.
        if (
            WebWorkout.model_validate(before).model_dump(exclude={"request_url"})
            != expected.model_dump(exclude={"request_url"})
            or expected.id != workout_id
        ):
            msg = "Hevy changed since correction review; regenerate the plan"
            raise ValueError(msg)
        current = EditableWorkout.model_validate(before)
        intended = prepare_corrections(current, expected, corrections)
        if intended == current:
            return expected
        if self._web_session.make_request(method="GET", endpoint=endpoint) != before:
            msg = "Hevy changed while preparing corrections"
            raise ValueError(msg)
        self._web_session.make_request(
            method="PUT",
            endpoint=f"/v2/workout/{segment(workout_id)}",
            json={
                "workoutUpdate": intended.model_dump(mode="json", exclude_unset=True),
                "update_routine_values": False,
                "share_to_strava": False,
            },
        )
        actual = self._web_session.make_request(method="GET", endpoint=endpoint)
        if EditableWorkout.model_validate(actual) != intended:
            msg = "Hevy correction verification failed after write; inspect before retry"
            raise ValueError(msg)
        return WebWorkout.model_validate(actual)

    def create(self, workout: PostWorkoutsRequestBody) -> PostWorkoutsResponse | None:
        """Create a workout from the POST DTO.

        Args:
            workout (PostWorkoutsRequestBody): Body wrapper accepted by the API.

        Returns:
            PostWorkoutsResponse | None: Parsed response, or ``None`` when empty.
        """
        data = self._session.make_request(
            method="POST", endpoint=self.endpoint, json=workout.model_dump()
        )
        return parse_response(data, PostWorkoutsResponse)

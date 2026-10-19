"""Transactional persistence of Concept2 source evidence."""

from datetime import UTC, datetime
from typing import Literal

from sqlalchemy.orm import Session

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.database.models.tracker import Sets, Workout, WorkoutItem
from fitness_tracker.database.models.concept2 import (
    Concept2Monitor,
    Concept2Result,
    Concept2ResultSet,
)


class Concept2ReviewRequiredError(ValueError):
    """A source change conflicts with reviewed canonical links."""


class Concept2Repository:
    """Import source rows without creating or overwriting canonical performed work."""

    def __init__(self, session: Session) -> None:
        """Bind to the caller's transaction.

        Args:
            session (Session): Existing unit-of-work session.
        """
        self.session = session

    def restore_authoritative_sets(self, true_coach_id: int) -> None:
        """Keep reviewed Concept2 measurements when Hevy refreshes the same workout.

        Args:
            true_coach_id (int): Workout scope for the current Hevy transaction.

        Raises:
            Concept2ReviewRequiredError: If a later import changes the matched exercise or distance.
        """
        self.session.flush()
        self.session.expire_all()
        rows = (
            self.session.query(Concept2ResultSet, Sets, Concept2Result, WorkoutItem)
            .join(Sets, Sets.id == Concept2ResultSet.tracker_set_id)
            .join(Concept2Result, Concept2Result.id == Concept2ResultSet.result_id)
            .join(WorkoutItem, WorkoutItem.id == Sets.workout_item_id)
            .join(Workout, Workout.id == WorkoutItem.workout_id)
            .filter(
                Workout.true_coach_id == true_coach_id,
                Concept2ResultSet.measurements_authoritative.is_(True),
            )
            .all()
        )
        for source, target, result, item in rows:
            if (item.exercise_id, item.equipment_id) != (
                result.exercise_id,
                result.equipment_id,
            ) or target.distance_meters not in {
                source.distance_meters,
                source.original_hevy_distance_meters,
            }:
                msg = "Hevy changed a Concept2-linked effort; review matching."
                raise Concept2ReviewRequiredError(msg)
            target.distance_meters = source.distance_meters
            target.duration_seconds = source.effective_duration_tenths / 10

    def upsert(self, document: ResultDocument) -> Literal["imported", "updated", "unchanged"]:
        """Insert or refresh a result and its work efforts atomically.

        Args:
            document (ResultDocument): Validated complete source evidence.

        Returns:
            Literal["imported", "updated", "unchanged"]: Change classification.
        """
        source = document.result
        row = (
            self.session.query(Concept2Result)
            .filter_by(source_user_id=source.user_id, source_result_id=source.id)
            .one_or_none()
        )
        status: Literal["imported", "updated", "unchanged"] = "imported"
        if row is None:
            row = Concept2Result(
                source_user_id=source.user_id,
                source_result_id=source.id,
                imported_at=datetime.now(UTC),
            )
        else:
            status = (
                "unchanged"
                if row.raw_result == document.raw_result and row.raw_strokes == document.raw_strokes
                else "updated"
            )
            self._check_linked_change(row, document)
        self._update_result(row, document)
        self.session.add(row)
        self.session.flush()
        self._update_efforts(row, document)
        return status

    def _check_linked_change(self, row: Concept2Result, document: ResultDocument) -> None:
        sources = (
            self.session.query(Concept2ResultSet)
            .filter_by(result_id=row.id, measurements_authoritative=True)
            .all()
        )
        if any(source.duration_estimate is not None for source in sources) and (
            row.raw_result != document.raw_result or row.raw_strokes != document.raw_strokes
        ):
            msg = "Concept2 evidence changed beneath a reviewed duration estimate; review required."
            raise Concept2ReviewRequiredError(msg)
        linked = (
            self.session.query(Concept2ResultSet)
            .filter(
                Concept2ResultSet.result_id == row.id, Concept2ResultSet.tracker_set_id.is_not(None)
            )
            .first()
        )
        old = ResultDocument.parse(row.raw_result).result
        new = document.result
        if (row.exercise_id is not None or row.equipment_id is not None) and (
            old.type,
            old.metadata.data.serial_number,
        ) != (new.type, new.metadata.data.serial_number):
            msg = "Mapped Concept2 machine identity changed; review before refreshing it."
            raise Concept2ReviewRequiredError(msg)
        if linked is None:
            return
        if old.efforts() != new.efforts() or (
            old.type,
            old.workout_type,
            old.metadata.data.serial_number,
        ) != (new.type, new.workout_type, new.metadata.data.serial_number):
            msg = "Linked Concept2 work changed; review before refreshing it."
            raise Concept2ReviewRequiredError(msg)

    def _update_result(self, row: Concept2Result, document: ResultDocument) -> None:
        source = document.result
        serial = source.metadata.data.serial_number
        if serial and self.session.get(Concept2Monitor, serial) is None:
            self.session.add(Concept2Monitor(serial_number=serial))
            self.session.flush()
        values = {
            "monitor_serial_number": serial or None,
            "machine_type": source.type,
            "workout_type": source.workout_type,
            "ended_at_local": source.date.replace(tzinfo=None),
            "ended_at_utc": source.utc_end(),
            "timezone_name": source.timezone,
            "distance_meters": source.distance,
            "duration_tenths": source.time,
            "drag_factor": source.drag_factor,
            "raw_result": document.raw_result,
            "raw_strokes": document.raw_strokes,
            "stroke_fetch_state": "available"
            if document.raw_strokes is not None
            else "unavailable",
            "last_fetched_at": datetime.now(UTC),
        }
        for name, value in values.items():
            setattr(row, name, value)

    def _update_efforts(self, row: Concept2Result, document: ResultDocument) -> None:
        existing = {
            item.position: item
            for item in self.session.query(Concept2ResultSet).filter_by(result_id=row.id).all()
        }
        for position, effort in enumerate(document.result.efforts()):
            item = existing.pop(position, None)
            if item is None:
                item = Concept2ResultSet(result_id=row.id, position=position)
                self.session.add(item)
            item.distance_meters = effort.distance
            item.duration_tenths = effort.time
            item.rest_duration_tenths = effort.rest_time
        for item in existing.values():
            self.session.delete(item)

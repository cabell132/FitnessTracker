"""Concept2 source evidence and explicit links to canonical performed Sets."""

from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    false,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, relationship

from fitness_tracker.apis.concept2 import ResultDocument
from fitness_tracker.apis.concept2.timing import StrokeTimingEstimate, applied_stroke_timing
from fitness_tracker.database.models.base import BaseModel

if TYPE_CHECKING:
    from fitness_tracker.database.models.tracker import Sets


class Concept2Monitor(BaseModel):
    """A monitor's reviewed current equipment association; serial is not a frame ID."""

    __tablename__ = "Concept2Monitor"
    serial_number = Column(String, primary_key=True)
    equipment_id = Column(Integer, ForeignKey("Equipment.id", ondelete="RESTRICT"), nullable=True)


class Concept2Result(BaseModel):
    """One Logbook entry, preserved independently of canonical Workout grouping."""

    __tablename__ = "Concept2Result"
    id = Column(Integer, primary_key=True, autoincrement=True)
    source_user_id = Column(BigInteger, nullable=False)
    source_result_id = Column(BigInteger, nullable=False)
    monitor_serial_number = Column(
        String, ForeignKey("Concept2Monitor.serial_number", ondelete="RESTRICT"), index=True
    )
    exercise_id = Column(Integer, ForeignKey("Exercise.id", ondelete="RESTRICT"), index=True)
    equipment_id = Column(Integer, ForeignKey("Equipment.id", ondelete="RESTRICT"), index=True)
    machine_type = Column(String, nullable=False)
    workout_type = Column(String, nullable=False)
    ended_at_local = Column(DateTime, nullable=False)
    timezone_name = Column(String)
    ended_at_utc = Column(DateTime(timezone=True), index=True)
    distance_meters = Column(Integer, nullable=False)
    duration_tenths = Column(Integer, nullable=False)
    drag_factor = Column(Integer)
    raw_result = Column(JSON, nullable=False)
    raw_strokes = Column(JSON(none_as_null=True))
    stroke_fetch_state = Column(String, nullable=False)
    imported_at = Column(DateTime(timezone=True), nullable=False)
    last_fetched_at = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("source_user_id", "source_result_id", name="uq_concept2_source_result"),
        CheckConstraint(
            "distance_meters >= 0 AND duration_tenths >= 0", name="ck_concept2_result_work"
        ),
        CheckConstraint("drag_factor IS NULL OR drag_factor >= 0", name="ck_concept2_drag"),
        CheckConstraint(
            "(stroke_fetch_state = 'available' AND raw_strokes IS NOT NULL) OR (stroke_fetch_state IN ('pending', 'unavailable') AND raw_strokes IS NULL)",
            name="ck_concept2_strokes",
        ),
    )


class Concept2ResultSet(BaseModel):
    """One continuous effort or work interval; a split is not another effort."""

    __tablename__ = "Concept2ResultSet"
    id = Column(Integer, primary_key=True, autoincrement=True)
    result_id = Column(
        Integer, ForeignKey("Concept2Result.id", ondelete="RESTRICT"), nullable=False
    )
    position = Column(Integer, nullable=False)
    tracker_set_id = Column(Integer, ForeignKey("Sets.id", ondelete="RESTRICT"), unique=True)
    distance_meters = Column(Integer, nullable=False)
    duration_tenths = Column(Integer, nullable=False)
    rest_duration_tenths = Column(Integer)
    original_hevy_distance_meters = Column(Integer)
    measurements_authoritative = Column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    source_result: Mapped[Concept2Result] = relationship("Concept2Result")
    tracker_set: Mapped["Sets | None"] = relationship("Sets")

    @property
    def duration_estimate(self) -> StrokeTimingEstimate | None:
        """Validate the existing canonical duration against the original stroke evidence."""
        if not self.measurements_authoritative or self.tracker_set is None:
            return None
        result = self.source_result
        if (
            result.machine_type not in {"rower", "dynamic", "slides"}
            or result.workout_type != "FixedDistanceInterval"
        ):
            return None
        return applied_stroke_timing(
            ResultDocument.parse(result.raw_result, result.raw_strokes),
            self.position,
            self.tracker_set.duration_seconds,
        )

    @property
    def effective_duration_tenths(self) -> int:
        """Return canonical work time when justified by the saved stroke evidence."""
        estimate = self.duration_estimate
        return estimate.duration_tenths if estimate is not None else self.duration_tenths

    __table_args__ = (
        UniqueConstraint("result_id", "position", name="uq_concept2_result_position"),
        CheckConstraint(
            "position >= 0 AND distance_meters >= 0 AND duration_tenths >= 0",
            name="ck_concept2_set_work",
        ),
        CheckConstraint(
            "rest_duration_tenths IS NULL OR rest_duration_tenths >= 0", name="ck_concept2_set_rest"
        ),
    )

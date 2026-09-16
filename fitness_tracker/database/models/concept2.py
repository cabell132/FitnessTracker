"""Concept2 source evidence and explicit links to canonical performed Sets."""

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

from fitness_tracker.database.models.base import BaseModel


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

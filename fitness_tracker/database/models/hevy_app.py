"""SQLAlchemy models mirroring Hevy App workout and exercise payloads.

Platform rows connect to True Coach through tracker hub tables
(:mod:`fitness_tracker.database.models.tracker`): ``secondary=Workout``,
``WorkoutItem``, or ``Exercise`` act as junction tables. See the tracker
module docstring for the star schema, ``overlaps=``, and ``secondary=``
shortcuts.
"""

from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, relationship
from sqlalchemy.sql import func

from fitness_tracker.database.models.base import BaseModel

if TYPE_CHECKING:
    from fitness_tracker.database.models.true_coach import (
        TrueCoachWorkout,
        TrueCoachExercise,
        TrueCoachWorkoutItem,
    )


class HevyAppWorkout(BaseModel):
    """Represents a workout in the Hevy app.

    Attributes:
        __tablename__ (str): The name of the table in the database.
        id (str): The unique identifier for the workout.
        title (str): The title of the workout.
        description (str): A detailed description of the workout.
        start_time (datetime): The start time of the workout.
        end_time (datetime): The end time of the workout.
        created_at (datetime): The timestamp when the workout was created.
        updated_at (datetime): The timestamp when the workout was last updated.
    Relationships:
        workout_items (list[HevyAppWorkoutItem]): The list of workout items associated with this workout.

    Methods:
        __repr__() -> str: Returns the string representation of the object.
    """  # noqa: W505

    __tablename__: str = __qualname__

    id = Column(String, primary_key=True, autoincrement=False)  # API provides id
    title = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=func.now(), nullable=False)
    updated_at = Column(DateTime, onupdate=func.now(), nullable=True)

    web_payload = Column(JSON, nullable=True)
    web_fetched_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    workout_items: Mapped[list["HevyAppWorkoutItem"]] = relationship(
        "HevyAppWorkoutItem", back_populates="workout", cascade="all, delete-orphan"
    )
    true_coach: Mapped[Optional["TrueCoachWorkout"]] = relationship(
        "TrueCoachWorkout",
        secondary="Workout",
        uselist=False,
        # Overlaps: Workout.hevy_app/true_coach, TrueCoachWorkout.hevy_app/tracker.
        overlaps="hevy_app,tracker",
    )

    def __repr__(self) -> str:
        """Return a debug representation of this workout.

        Returns:
            str: Angle-bracket summary of title and time range.
        """
        return f"<HevyAppWorkout id={self.id} title={self.title} description={self.description} start_time={self.start_time} end_time={self.end_time} created_at={self.created_at} updated_at={self.updated_at}>"


class HevyAppWorkoutItem(BaseModel):
    """One exercise block inside a logged Hevy workout."""

    __tablename__: str = __qualname__

    id = Column(Integer, primary_key=True, autoincrement=True)  # API provides id
    workout_id = Column(String, ForeignKey("HevyAppWorkout.id"), nullable=False)
    index = Column(Integer, nullable=False)
    source_exercise_id = Column(String, nullable=True)
    rest_seconds = Column(Integer, nullable=True)
    name = Column(String, nullable=False)
    notes = Column(String, nullable=False)
    superset_id = Column(Integer, nullable=True)
    exercise_id = Column(
        String, ForeignKey("HevyAppExercise.id"), nullable=True
    )  # Links to the Exercise table

    # Relationships
    workout: Mapped["HevyAppWorkout"] = relationship(
        "HevyAppWorkout", back_populates="workout_items"
    )
    true_coach: Mapped[Optional["TrueCoachWorkoutItem"]] = relationship(
        "TrueCoachWorkoutItem",
        secondary="WorkoutItem",
        uselist=False,
        # Overlaps: WorkoutItem.hevy_app/true_coach, TrueCoachWorkoutItem.tracker.
        overlaps="tracker",
    )
    exercise: Mapped["HevyAppExercise"] = relationship("HevyAppExercise")
    sets: Mapped[list["HevyAppSets"]] = relationship(
        "HevyAppSets", back_populates="workout_item", cascade="all, delete-orphan"
    )

    # Constraints
    __table_args__ = (
        UniqueConstraint("workout_id", "index", name="uq_hevy_workout_item_workout_index"),
    )

    def __repr__(self) -> str:
        """Return a debug representation of this workout item.

        Returns:
            str: Angle-bracket summary of ids and names.
        """
        return f"<HevyAppWorkoutItem id={self.id} workout_id={self.workout_id} index={self.index} name={self.name} notes={self.notes} superset_id={self.superset_id} exercise_id={self.exercise_id}>"


class HevyAppSets(BaseModel):
    """Single logged set row for a Hevy workout item."""

    __tablename__: str = __qualname__

    id = Column(Integer, primary_key=True, autoincrement=True)
    workout_item_id = Column(Integer, ForeignKey("HevyAppWorkoutItem.id"), nullable=False)
    index = Column(Integer, nullable=False)
    source_set_id = Column(String, nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    type = Column(String, nullable=False)
    weight_kg = Column(Float, nullable=True)
    reps = Column(Integer, nullable=True)
    distance_meters = Column(Integer, nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    rpe = Column(Float, nullable=True)
    source_set_id = Column(String, nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    workout_item: Mapped["HevyAppWorkoutItem"] = relationship(
        "HevyAppWorkoutItem", back_populates="sets"
    )

    # Constraints
    __table_args__ = (
        UniqueConstraint("workout_item_id", "index", name="uq_hevy_sets_workout_item_index"),
    )

    def __repr__(self) -> str:
        """Return a debug representation of this set row.

        Returns:
            str: Angle-bracket summary of load and rep fields.
        """
        return f"<HevyAppWorkoutSets id={self.id} workout_item_id={self.workout_item_id} index={self.index} type={self.type} weight_kg={self.weight_kg} reps={self.reps} distance_meters={self.distance_meters} duration_seconds={self.duration_seconds} rpe={self.rpe}>"


class HevyAppExercise(BaseModel):
    """Hevy exercise template (catalog entry)."""

    __tablename__: str = __qualname__

    id = Column(String, primary_key=True, autoincrement=False)  # Non-auto increment due to API data
    name = Column(String, nullable=False)
    type = Column(String, nullable=False)
    equipment = Column(String, nullable=False)
    default = Column(Boolean, default=False)

    # Relationships
    activated_muscles: Mapped[list["HevyAppActivatedMuscle"] | None] = relationship(
        "HevyAppActivatedMuscle", back_populates="exercises"
    )
    workout_items: Mapped[list["HevyAppWorkoutItem"] | None] = relationship(
        "HevyAppWorkoutItem", back_populates="exercise", cascade="all, delete-orphan"
    )
    true_coach: Mapped[Optional["TrueCoachExercise"]] = relationship(
        "TrueCoachExercise",
        secondary="Exercise",
        uselist=False,
        # Overlaps: Exercise.hevy_app/true_coach, TrueCoachExercise.hevy_app/tracker.
        overlaps="hevy_app,tracker",
    )

    def __repr__(self) -> str:
        """Return a debug representation of this exercise template.

        Returns:
            str: Angle-bracket summary of catalog fields.
        """
        return f"<HevyAppExercise id={self.id} name={self.name} type={self.type} equipment={self.equipment} default={self.default}>"


class HevyAppActivatedMuscle(BaseModel):
    """Primary/secondary muscle activation row for a Hevy exercise."""

    __tablename__: str = __qualname__

    id = Column(Integer, primary_key=True, autoincrement=True)
    exercise_id = Column(String, ForeignKey("HevyAppExercise.id"), nullable=False)
    muscle = Column(String, nullable=False)
    category = Column(String, nullable=False)  # e.g., 'primary', 'secondary'

    # Relationship
    exercises: Mapped[list["HevyAppExercise"] | None] = relationship(
        "HevyAppExercise", back_populates="activated_muscles"
    )

    def __repr__(self) -> str:
        """Return a debug representation of this muscle row.

        Returns:
            str: Angle-bracket summary of muscle and category.
        """
        return f"<HevyAppActivatedMuscle id={self.id} exercise_id={self.exercise_id} muscle={self.muscle} category={self.category}>"

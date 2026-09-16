"""Validated Concept2 payloads with lossless JSON source evidence."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, field_validator

NonnegativeInt = Annotated[int, Field(strict=True, ge=0)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
_JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


class Effort(BaseModel):
    """One continuous effort or actual work interval in native units."""

    distance: NonnegativeInt
    time: NonnegativeInt
    rest_time: NonnegativeInt | None = None


class WorkoutDetail(BaseModel):
    """Only intervals become normalized source Sets; splits remain raw evidence."""

    intervals: list[Effort] = Field(default_factory=list)


class MonitorMetadata(BaseModel):
    """Device identity, if recorded by ErgData."""

    serial_number: str | None = None


class MetadataResource(BaseModel):
    """Embedded metadata is wrapped in a data object."""

    data: MonitorMetadata = Field(default_factory=MonitorMetadata)

    @field_validator("data", mode="before")
    @classmethod
    def _empty_resource(cls, value: object) -> object:
        return {} if value is None or value == [] else value


class ResultPayload(BaseModel):
    """Fields used by the importer; unknown fields survive in the raw document."""

    model_config = ConfigDict(hide_input_in_errors=True)

    id: PositiveInt
    user_id: PositiveInt
    type: str
    workout_type: str
    date: datetime
    date_utc: datetime | None = None
    timezone: str | None = None
    distance: NonnegativeInt
    time: NonnegativeInt
    drag_factor: NonnegativeInt | None = None
    workout: WorkoutDetail = Field(default_factory=WorkoutDetail)
    metadata: MetadataResource = Field(default_factory=MetadataResource)

    @field_validator("metadata", "workout", mode="before")
    @classmethod
    def _optional_resource(cls, value: object) -> object:
        return {} if value is None else value

    def efforts(self) -> list[Effort]:
        """Normalize supported single-machine work, without double-counting splits.

        Returns:
            list[Effort]: Work efforts, empty for unsupported structures.
        """
        if self.type not in {"skierg", "rower", "dynamic", "slides", "bike"}:
            return []
        if self.workout_type in {
            "FixedTimeInterval",
            "FixedDistanceInterval",
            "FixedCalorieInterval",
            "FixedWattMinuteInterval",
            "VariableInterval",
            "VariableIntervalUndefinedRest",
        }:
            return self.workout.intervals
        if self.workout_type in {
            "JustRow",
            "FixedDistanceSplits",
            "FixedTimeSplits",
            "FixedCalorie",
            "FixedWattMinute",
        }:
            return [Effort(distance=self.distance, time=self.time)]
        return []

    def utc_end(self) -> datetime | None:
        """Interpret the explicit source UTC field without guessing a local timezone.

        Returns:
            datetime | None: UTC end or unknown.
        """
        if self.date_utc is None:
            return None
        return (
            self.date_utc.replace(tzinfo=UTC)
            if self.date_utc.tzinfo is None
            else self.date_utc.astimezone(UTC)
        )


@dataclass(frozen=True)
class ResultDocument:
    """Validated indexing fields alongside unmodified source JSON."""

    result: ResultPayload
    raw_result: dict[str, JsonValue]
    raw_strokes: dict[str, JsonValue] | None

    @classmethod
    def parse(cls, result: object, strokes: object = None) -> "ResultDocument":
        """Validate API or saved-preview input while retaining source fields.

        Args:
            result (object): Result JSON without embedded strokes.
            strokes (object): Strokes resource, or None for confirmed absence.

        Returns:
            ResultDocument: Validated source document.
        """
        raw = _JSON_OBJECT.validate_python(result)
        raw_strokes = _JSON_OBJECT.validate_python(strokes) if strokes is not None else None
        if raw_strokes is not None:
            TypeAdapter(list[dict[str, JsonValue]]).validate_python(raw_strokes.get("data"))
        return cls(ResultPayload.model_validate(raw), raw, raw_strokes)

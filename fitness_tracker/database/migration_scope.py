"""Preserve explicitly unmanaged schema when autogenerating ORM migrations."""

from sqlalchemy import Column
from sqlalchemy.schema import SchemaItem

_UNMANAGED_TABLES = {"BodyRegion", "MuscleGroup", "Muscle", "HevyMuscleGroupMapping"}
_UNMANAGED_COLUMNS = {
    ("HevyAppWorkout", "web_fetched_at"),
    ("HevyAppWorkout", "web_payload"),
    ("HevyAppWorkoutItem", "source_exercise_id"),
    ("HevyAppWorkoutItem", "rest_seconds"),
}


def include_migration_object(  # noqa: PLR0913 - Alembic callback signature
    object_: SchemaItem,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: SchemaItem | None,
) -> bool:
    """Exclude known unmanaged objects only while they remain outside the ORM.

    Args:
        object_ (SchemaItem): Object being compared.
        name (str | None): Database object name.
        type_ (str): Alembic object category.
        reflected (bool): Whether this came from the database.
        compare_to (SchemaItem | None): Corresponding model object, if present.

    Returns:
        bool: Whether Alembic should manage the difference.
    """
    if not reflected or compare_to is not None:
        return True
    if type_ == "table":
        return name not in _UNMANAGED_TABLES
    if isinstance(object_, Column) and object_.table is not None:
        return (object_.table.name, name) not in _UNMANAGED_COLUMNS
    return True

"""Explicit source-to-tracker links preserve exercise and equipment identity."""

from dataclasses import dataclass
from decimal import Decimal

from fitness_tracker.database import Store
from fitness_tracker.database.models.concept2 import (
    Concept2Monitor,
    Concept2Result,
    Concept2ResultSet,
)
from fitness_tracker.database.models.tracker import (
    Equipment,
    Exercise,
    ExerciseEquipment,
    Sets,
    Workout,
    WorkoutItem,
)
from fitness_tracker.database.uow.concept2 import Concept2Repository, Concept2ReviewRequiredError


@dataclass(frozen=True)
class ResultMapping:
    """Reviewed local interpretation of a source result."""

    result_id: int
    exercise_id: int
    equipment_id: int


@dataclass(frozen=True)
class EquipmentRegistration:
    """Explicit names and machine type for compatible equipment."""

    exercise_name: str
    equipment_name: str
    machine_type: str


class Concept2LinkService:
    """Apply explicit mappings; importing alone does not infer Workout grouping."""

    def __init__(self, store: Store) -> None:
        """Use the existing transactional Store.

        Args:
            store (Store): Local persistence.
        """
        self.store = store

    def register_equipment(self, registration: EquipmentRegistration) -> dict[str, int]:
        """Create or reuse local records and register their compatibility.

        Args:
            registration (EquipmentRegistration): Reviewed equipment description.

        Returns:
            dict[str, int]: Exercise and Equipment IDs for result mapping.

        Raises:
            Concept2ReviewRequiredError: If the proposed mapping or grouping is inconsistent.
        """
        if not registration.exercise_name.strip() or not registration.equipment_name.strip():
            msg = "Exercise and Equipment names must be nonempty."
            raise Concept2ReviewRequiredError(msg)
        with self.store.unit_of_work() as tx:
            session = tx.concept2.session
            exercise = (
                session.query(Exercise).filter_by(name=registration.exercise_name).one_or_none()
            )
            if exercise is None:
                exercise = Exercise(name=registration.exercise_name)
                tx.add(exercise)
            equipment = _registered_equipment(tx.concept2, registration)
            session.flush()
            if session.get(ExerciseEquipment, (exercise.id, equipment.id)) is None:
                tx.add(ExerciseEquipment(exercise_id=exercise.id, equipment_id=equipment.id))
            return {"exercise_id": exercise.id, "equipment_id": equipment.id}

    def map_result(self, mapping: ResultMapping) -> None:
        """Associate a result with compatible equipment and exercise.

        Args:
            mapping (ResultMapping): Explicit local IDs chosen during review.

        Raises:
            Concept2ReviewRequiredError: If the proposed mapping or grouping is inconsistent.
        """
        with self.store.unit_of_work() as tx:
            session = tx.concept2.session
            result = (
                session.query(Concept2Result)
                .filter_by(id=mapping.result_id)
                .with_for_update()
                .one()
            )
            if session.get(ExerciseEquipment, (mapping.exercise_id, mapping.equipment_id)) is None:
                msg = "Exercise and Equipment must be registered as compatible first."
                raise Concept2ReviewRequiredError(msg)
            equipment = session.get(Equipment, mapping.equipment_id)
            if (
                equipment is None
                or equipment.details.get("concept2_machine_type") != result.machine_type
            ):
                msg = "Equipment's concept2_machine_type must match the source result."
                raise Concept2ReviewRequiredError(msg)
            _validate_existing_links(tx.concept2, mapping)
            _associate_monitor(tx.concept2, result, mapping.equipment_id)
            result.exercise_id = mapping.exercise_id
            result.equipment_id = mapping.equipment_id

    def link_set(self, source_set_id: int, tracker_set_id: int) -> None:
        """Attach source evidence to an existing Set without overwriting values.

        Args:
            source_set_id (int): Local Concept2ResultSet ID.
            tracker_set_id (int): Existing canonical Set ID.

        Raises:
            Concept2ReviewRequiredError: If the proposed mapping or grouping is inconsistent.
        """
        with self.store.unit_of_work() as tx:
            session = tx.concept2.session
            source = (
                session.query(Concept2ResultSet).filter_by(id=source_set_id).with_for_update().one()
            )
            target = session.query(Sets).filter_by(id=tracker_set_id).with_for_update().one()
            result = session.get(Concept2Result, source.result_id)
            if source.tracker_set_id not in (None, target.id):
                msg = "Source effort already links to a different tracker Set."
                raise Concept2ReviewRequiredError(msg)
            if result is None or result.exercise_id is None or result.equipment_id is None:
                msg = "Map the result to an Exercise and Equipment first."
                raise Concept2ReviewRequiredError(msg)
            if (target.workout_item.exercise_id, target.workout_item.equipment_id) != (
                result.exercise_id,
                result.equipment_id,
            ):
                msg = "Target Set uses a different Exercise or Equipment."
                raise Concept2ReviewRequiredError(msg)
            source.tracker_set_id = target.id

    def replace_item_measurements(self, source_set_ids: list[int], workout_item_id: int) -> None:
        """Replace a reviewed item's measurements, retaining Hevy's other set fields.

        Args:
            source_set_ids (list[int]): Source efforts in execution order.
            workout_item_id (int): Existing performed item with matching distances.

        Raises:
            Concept2ReviewRequiredError: If identity, count, distances or existing links conflict.
        """
        if not source_set_ids or len(source_set_ids) != len(set(source_set_ids)):
            msg = "Supply distinct source Sets."
            raise Concept2ReviewRequiredError(msg)
        with self.store.unit_of_work() as tx:
            session = tx.concept2.session
            item = session.query(WorkoutItem).filter_by(id=workout_item_id).with_for_update().one()
            targets = sorted(item.sets, key=lambda row: row.index)
            if len(targets) != len(source_set_ids):
                msg = "Source and target Set counts differ."
                raise Concept2ReviewRequiredError(msg)
            for source_id, target in zip(source_set_ids, targets, strict=True):
                source = (
                    session.query(Concept2ResultSet).filter_by(id=source_id).with_for_update().one()
                )
                result = session.get(Concept2Result, source.result_id)
                _validate_replacement(source, target, result)
                duration_seconds = source.effective_duration_tenths / 10
                item.equipment_id = result.equipment_id
                source.tracker_set_id = target.id
                source.measurements_authoritative = True
                target.distance_meters = source.distance_meters
                target.duration_seconds = duration_seconds

    def create_workout(self, source_set_ids: list[int], title: str) -> int:
        """Create one explicitly grouped Workout Item from unlinked source efforts.

        Args:
            source_set_ids (list[int]): Source Set IDs in reviewed execution order.
            title (str): User-chosen Workout title.

        Returns:
            int: New canonical Workout ID.

        Raises:
            Concept2ReviewRequiredError: If the proposed mapping or grouping is inconsistent.
        """
        if (
            not source_set_ids
            or len(set(source_set_ids)) != len(source_set_ids)
            or not title.strip()
        ):
            msg = "Supply distinct source Sets and a nonempty title."
            raise Concept2ReviewRequiredError(msg)
        with self.store.unit_of_work() as tx:
            sources = _standalone_sources(tx.concept2, source_set_ids)
            result = (
                tx.concept2.session.query(Concept2Result).filter_by(id=sources[0].result_id).one()
            )
            workout = Workout(
                title=title.strip(), description="Created from reviewed Concept2 source efforts."
            )
            tx.add(workout)
            tx.concept2.session.flush()
            item = WorkoutItem(
                workout_id=workout.id,
                position=0,
                exercise_id=result.exercise_id,
                equipment_id=result.equipment_id,
                rest=0,
            )
            tx.add(item)
            tx.concept2.session.flush()
            _create_sets(tx.concept2, item, sources)
            return workout.id

    def populate_item(self, source_set_ids: list[int], workout_item_id: int) -> None:
        """Populate an explicitly selected empty Workout Item from source efforts.

        Args:
            source_set_ids (list[int]): Ordered source Set IDs.
            workout_item_id (int): Existing empty canonical Workout Item.

        Raises:
            Concept2ReviewRequiredError: If efforts are duplicated or target identity conflicts.
        """
        if not source_set_ids or len(set(source_set_ids)) != len(source_set_ids):
            msg = "Supply distinct source Sets."
            raise Concept2ReviewRequiredError(msg)
        with self.store.unit_of_work() as tx:
            session = tx.concept2.session
            sources = _standalone_sources(tx.concept2, source_set_ids)
            result = session.query(Concept2Result).filter_by(id=sources[0].result_id).one()
            item = session.query(WorkoutItem).filter_by(id=workout_item_id).with_for_update().one()
            if item.sets:
                msg = "Workout Item already has Sets; link existing Sets individually."
                raise Concept2ReviewRequiredError(msg)
            if item.exercise_id != result.exercise_id or item.equipment_id not in (
                None,
                result.equipment_id,
            ):
                msg = "Workout Item has a different Exercise or Equipment."
                raise Concept2ReviewRequiredError(msg)
            item.equipment_id = result.equipment_id
            _create_sets(tx.concept2, item, sources)


def _associate_monitor(
    repository: Concept2Repository, result: Concept2Result, equipment_id: int
) -> None:
    if not result.monitor_serial_number:
        return
    monitor = repository.session.get(Concept2Monitor, result.monitor_serial_number)
    if monitor is not None and monitor.equipment_id not in (None, equipment_id):
        msg = "Monitor already identifies different Equipment; review its association."
        raise Concept2ReviewRequiredError(msg)
    if monitor is not None:
        monitor.equipment_id = equipment_id


def _registered_equipment(
    repository: Concept2Repository, registration: EquipmentRegistration
) -> Equipment:
    equipment = (
        repository.session.query(Equipment)
        .filter_by(name=registration.equipment_name)
        .one_or_none()
    )
    if equipment is None:
        equipment = Equipment(
            name=registration.equipment_name,
            loading_type="air_resistance",
            details={
                "manufacturer": "Concept2",
                "concept2_machine_type": registration.machine_type,
            },
        )
        repository.session.add(equipment)
    elif equipment.details.get("concept2_machine_type") != registration.machine_type:
        msg = "Existing Equipment has a different or unresolved Concept2 machine type."
        raise Concept2ReviewRequiredError(msg)
    return equipment


def _validate_existing_links(repository: Concept2Repository, mapping: ResultMapping) -> None:
    linked = (
        repository.session.query(Concept2ResultSet)
        .filter(
            Concept2ResultSet.result_id == mapping.result_id,
            Concept2ResultSet.tracker_set_id.is_not(None),
        )
        .all()
    )
    for source in linked:
        target = repository.session.get(Sets, source.tracker_set_id)
        if target is None or (
            target.workout_item.exercise_id,
            target.workout_item.equipment_id,
        ) != (mapping.exercise_id, mapping.equipment_id):
            msg = "Mapping conflicts with a linked tracker Set."
            raise Concept2ReviewRequiredError(msg)


def _standalone_sources(repository: Concept2Repository, ids: list[int]) -> list[Concept2ResultSet]:
    sources = [
        repository.session.query(Concept2ResultSet).filter_by(id=source_id).with_for_update().one()
        for source_id in ids
    ]
    results = [
        repository.session.query(Concept2Result).filter_by(id=source.result_id).one()
        for source in sources
    ]
    identities = {
        (result.source_user_id, result.exercise_id, result.equipment_id) for result in results
    }
    if any(source.tracker_set_id is not None for source in sources):
        msg = "A source effort is already linked; refusing to duplicate it."
        raise Concept2ReviewRequiredError(msg)
    if len(identities) != 1 or results[0].exercise_id is None or results[0].equipment_id is None:
        msg = "Source efforts must share one mapped account, Exercise and Equipment."
        raise Concept2ReviewRequiredError(msg)
    return sources


def _create_sets(
    repository: Concept2Repository, item: WorkoutItem, sources: list[Concept2ResultSet]
) -> None:
    for position, source in enumerate(sources):
        target = Sets(
            workout_item_id=item.id,
            index=position,
            type="normal",
            distance_meters=source.distance_meters,
            duration_seconds=Decimal(source.effective_duration_tenths) / 10,
        )
        repository.session.add(target)
        repository.session.flush()
        source.tracker_set_id = target.id


def _validate_replacement(
    source: Concept2ResultSet, target: Sets, result: Concept2Result | None
) -> None:
    item = target.workout_item
    if result is None or result.exercise_id != item.exercise_id or result.equipment_id is None:
        msg = "Map the source to the target Exercise first."
        raise Concept2ReviewRequiredError(msg)
    if item.equipment_id not in (None, result.equipment_id):
        msg = "Target uses different Equipment."
        raise Concept2ReviewRequiredError(msg)
    if source.tracker_set_id not in (None, target.id):
        msg = "Source effort is already linked elsewhere."
        raise Concept2ReviewRequiredError(msg)
    if target.distance_meters != source.distance_meters:
        msg = "Source and target distances differ; review matching."
        raise Concept2ReviewRequiredError(msg)

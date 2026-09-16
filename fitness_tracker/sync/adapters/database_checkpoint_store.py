"""Database-backed checkpoint store for incremental source watermarks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from fitness_tracker.database import Store
from fitness_tracker.database.models.sync import SyncCheckpoint
from fitness_tracker.database.tx import Tx
from fitness_tracker.sync.adapters.file_checkpoint_store import (
    HEVY_CHECKPOINT_KEY,
    HEVY_WORKOUT_EVENTS_CHECKPOINT_KEY,
    FileCheckpointStore,
)

DEFAULT_OVERLAP_SECONDS = 300


@dataclass
class DatabaseCheckpointStore:
    """Persist current source watermarks in the tracker database.

    The file checkpoint store is read only as a legacy seed when the database row
    is missing. Once seeded, writes go only to the database.
    """

    store: Store
    fallback: FileCheckpointStore | None = None
    default_overlap_seconds: int = DEFAULT_OVERLAP_SECONDS

    def read(self, key: str, default: datetime) -> datetime:
        """Return the stored source watermark, seeding from legacy file state if needed.

        Args:
            key (str): Source stream identifier.
            default (datetime): Watermark used when no saved state exists.

        Returns:
            datetime: Stored or seeded watermark in UTC.
        """
        with self.store.unit_of_work() as uow:
            checkpoint = _get_checkpoint(uow, key)
            if checkpoint is not None:
                return _normalize_datetime(checkpoint.source_watermark_at)

            seeded = _normalize_datetime(self._legacy_seed_value(key, default))
            _upsert_checkpoint(
                uow,
                key=key,
                value=seeded,
                overlap_seconds=self.default_overlap_seconds,
            )
            return seeded

    def write(self, key: str, value: datetime) -> None:
        """Persist ``value`` as the current source watermark for ``key``.

        Args:
            key (str): Source stream identifier.
            value (datetime): Latest successfully processed source timestamp.
        """
        with self.store.unit_of_work() as uow:
            advance_checkpoint(
                uow,
                key=key,
                value=value,
                overlap_seconds=self.default_overlap_seconds,
            )

    def _legacy_seed_value(self, key: str, default: datetime) -> datetime:
        if self.fallback is None:
            return default
        if key == HEVY_WORKOUT_EVENTS_CHECKPOINT_KEY:
            return self.fallback.read(HEVY_CHECKPOINT_KEY, default)
        return self.fallback.read(key, default)


def advance_checkpoint(  # noqa: PLR0913
    uow: Tx,
    *,
    key: str,
    value: datetime,
    overlap_seconds: int = DEFAULT_OVERLAP_SECONDS,
) -> None:
    """Advance a checkpoint within an existing unit-of-work transaction.

    Args:
        uow (Tx): Transaction owning the checkpoint update.
        key (str): Source stream identifier.
        value (datetime): Latest successfully processed source timestamp.
        overlap_seconds (int): Replay overlap saved with the watermark.
    """
    checkpoint = _get_checkpoint(uow, key)
    normalized_value = _normalize_datetime(value)
    if (
        checkpoint is not None
        and _normalize_datetime(checkpoint.source_watermark_at) >= normalized_value
    ):
        checkpoint.overlap_seconds = overlap_seconds
        return
    _upsert_checkpoint(uow, key=key, value=normalized_value, overlap_seconds=overlap_seconds)


def _get_checkpoint(uow: Tx, key: str) -> SyncCheckpoint | None:
    row = uow.session.get(SyncCheckpoint, key=key)
    return row if isinstance(row, SyncCheckpoint) else None


def _upsert_checkpoint(  # noqa: PLR0913
    uow: Tx,
    *,
    key: str,
    value: datetime,
    overlap_seconds: int,
) -> None:
    normalized_value = _normalize_datetime(value)
    checkpoint = _get_checkpoint(uow, key)
    if checkpoint is None:
        uow.session.add(
            SyncCheckpoint(
                key=key,
                source_watermark_at=normalized_value,
                overlap_seconds=overlap_seconds,
            )
        )
        return
    checkpoint.source_watermark_at = normalized_value
    checkpoint.overlap_seconds = overlap_seconds
    uow.session.merge(checkpoint)


def _normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)

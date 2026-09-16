"""Sync control-plane persistence models."""

from sqlalchemy import JSON, Column, DateTime, Integer, String
from sqlalchemy.sql import func

from fitness_tracker.database.models.base import BaseModel


class SyncCheckpoint(BaseModel):
    """Current incremental source watermark for one source stream."""

    __tablename__: str = __qualname__

    key = Column(String, primary_key=True)
    source_watermark_at = Column(DateTime(timezone=True), nullable=False)
    overlap_seconds = Column(Integer, nullable=False, default=300)
    updated_at = Column(
        DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        """Return a compact debug representation.

        Returns:
            str: Checkpoint key, watermark, and overlap.
        """
        return (
            f"<SyncCheckpoint key={self.key} "
            f"source_watermark_at={self.source_watermark_at} "
            f"overlap_seconds={self.overlap_seconds}>"
        )


class HevyWorkoutSyncState(BaseModel):
    """Durable downstream progress, independent of the Hevy import watermark."""

    __tablename__ = "HevyWorkoutSyncState"
    workout_id = Column(String, primary_key=True)
    source_version = Column(String, nullable=False)
    status = Column(String, nullable=False, default="pending")
    stage = Column(String, nullable=False, default="import")
    evidence = Column(JSON, nullable=False, default=dict)
    decisions = Column(JSON, nullable=False, default=dict)
    error = Column(String)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now())

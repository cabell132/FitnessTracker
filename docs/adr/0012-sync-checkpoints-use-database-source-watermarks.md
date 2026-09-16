# Sync checkpoints use database source watermarks

Incremental sync checkpoints are stored as source watermarks in the database, keyed by source stream, for example `hevy.workout_events`.

The checkpoint timestamp represents source-system update evidence that was successfully processed, not the local sync run time. Hevy workout event sync advances from Hevy event timestamps when available, otherwise from `Workout.updated_at` for updated workouts and `deleted_at` for deleted workouts.

Reads use a five-minute overlap window from the stored watermark and rely on idempotent reprocessing. If a batch fails part-way through, the checkpoint advances only through the latest successfully processed source timestamp before the failure.

`sync_checkpoints.json` is legacy fallback state only. If the database checkpoint row is missing, the first read may seed from `sync_checkpoints.json["hevy"]` or the older `hevy_last_sync.txt` value, then insert the database checkpoint row. After seeding, sync writes only to the database. The legacy file is left in place as rollback evidence and is not deleted automatically.

The first implementation keeps the existing checkpoint port shape and provides a database-backed implementation behind it. Overlap-window calculation and source timestamp selection stay in the sync workflow rather than expanding the port API immediately.

This keeps sync progress transactional and auditable with the local tracker database, while avoiding file drift between environments. The trade-off is a small schema and migration cost instead of the simpler file-only checkpoint store.

Operational instructions are maintained in the definitive
[Sync Hevy Workouts runbook](../agents/sync-hevy-workouts.md). This ADR records
the design rationale, not a separate agent procedure.

---
description: Sync performed Hevy Workouts using the definitive agent runbook
argument-hint: "[HEVY_WORKOUT_ID]"
---

# Sync Hevy Results To True Coach

Read and follow [Sync Hevy Workouts](../../docs/agents/sync-hevy-workouts.md).
Pass `$ARGUMENTS` as the optional specific Hevy Workout selection; with no
argument, follow the runbook's incremental discovery and pending-retry procedure.
The runbook owns selection, import, Concept2 reconciliation, result formatting,
attachments, completion, verification, and implementation limitations. Do not
use an older copy of this prompt's workflow.

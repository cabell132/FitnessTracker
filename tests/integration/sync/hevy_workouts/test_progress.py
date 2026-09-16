from sqlalchemy import create_engine
from fitness_tracker.database import Store
from fitness_tracker.sync.hevy_workouts.progress import SyncProgress


def test_pending_work_survives_reopening_after_import_checkpoint_advances(tmp_path):
    url = f"sqlite:///{tmp_path}/sync.db"
    store = Store(create_engine(url))
    store.init_db()
    progress = SyncProgress(store)
    progress.save(
        "h", source_version="v1", stage="attachments", status="failed", error="upload failed"
    )
    reopened = SyncProgress(Store(create_engine(url)))
    assert reopened.pending() == ["h"]
    assert reopened.get("h")["stage"] == "attachments"
    reopened.save("h", status="complete", error=None)
    assert reopened.pending() == []

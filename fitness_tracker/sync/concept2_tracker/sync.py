"""Atomic, replayable Concept2 imports; polling does not invent source watermarks."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text

from fitness_tracker.apis.concept2 import Concept2APIError, Concept2Client, ResultDocument
from fitness_tracker.database.models.concept2 import Concept2Result
from fitness_tracker.database import Store
from fitness_tracker.database.uow.concept2 import Concept2Repository


@dataclass
class Concept2ImportReport:
    """Source-change counts, independent of canonical Workout creation."""

    imported: int = 0
    updated: int = 0
    unchanged: int = 0


class Concept2SyncService:
    """Import to the local tracker only; no Hevy or True Coach side effects."""

    def __init__(self, store: Store, client: Concept2Client | None = None) -> None:
        """Wire the concrete source and persistence dependencies.

        Args:
            store (Store): Local database.
            client (Concept2Client | None): Read-only source; optional for saved previews.
        """
        self.store = store
        self.client = client

    def import_documents(self, documents: list[ResultDocument]) -> Concept2ImportReport:
        """Import saved evidence with the same transaction and locking as API sync.

        Args:
            documents (list[ResultDocument]): Validated preview documents.

        Returns:
            Concept2ImportReport: Committed source changes.
        """
        with self.store.unit_of_work() as tx:
            _lock(tx.concept2)
            return _import(tx.concept2, documents)

    def reconcile(self) -> dict[str, list[int]]:
        """Report unavailable known results without deleting local evidence.

        Returns:
            dict[str, list[int]]: Available and missing-or-inaccessible source IDs.

        Raises:
            ValueError: If no source is configured or the account does not match.
            Concept2APIError: If authentication or transport fails.
        """
        if self.client is None:
            msg = "An API client is required for reconciliation."
            raise ValueError(msg)
        report: dict[str, list[int]] = {"available": [], "missing_or_inaccessible": []}
        for row in self.store.query_all(Concept2Result):
            try:
                document = self.client.get_result(row.source_result_id)
            except Concept2APIError as error:
                if error.status_code != 404:
                    raise
                report["missing_or_inaccessible"].append(row.source_result_id)
            else:
                if document.result.user_id != row.source_user_id:
                    msg = "Concept2 account differs from stored result; reconciliation stopped."
                    raise ValueError(msg)
                report["available"].append(row.source_result_id)
        return report

    def sync(
        self,
        *,
        result_id: int | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> Concept2ImportReport:
        """Fetch and commit a complete batch, serializing PostgreSQL import runs.

        Args:
            result_id (int | None): Target one result instead of discovery.
            from_date (date | None): Optional backfill lower bound.
            to_date (date | None): Optional backfill upper bound.

        Returns:
            Concept2ImportReport: Committed changes; failures roll back the batch.

        Raises:
            ValueError: If no API client is configured.
        """
        if self.client is None:
            msg = "An API client is required for Concept2 sync."
            raise ValueError(msg)
        with self.store.unit_of_work() as tx:
            _lock(tx.concept2)
            documents = (
                [self.client.get_result(result_id)]
                if result_id
                else self.client.results(from_date=from_date, to_date=to_date)
            )
            return _import(tx.concept2, documents)


def _lock(repository: Concept2Repository) -> None:
    session = repository.session
    if session.get_bind().dialect.name == "postgresql":
        locked = session.execute(text("SELECT pg_try_advisory_xact_lock(20260910, 2)")).scalar()
        if not locked:
            msg = "Another Concept2 import is running; retry after it finishes."
            raise RuntimeError(msg)


def _import(
    repository: Concept2Repository, documents: list[ResultDocument]
) -> Concept2ImportReport:
    report = Concept2ImportReport()
    for document in documents:
        status = repository.upsert(document)
        setattr(report, status, getattr(report, status) + 1)
    return report

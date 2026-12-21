"""Writer-owned explicit FILE-001 storage verification."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.modules.files.application.errors import FileError
from app.modules.files.application.ports import (
    FileAuditChange,
    FileContentStore,
    FileUnitOfWork,
    FileVerificationConsequences,
)


class FileStorageVerificationService:
    def __init__(
        self,
        unit_of_work: FileUnitOfWork,
        stores: dict[str, FileContentStore],
        consequences: FileVerificationConsequences | None = None,
    ) -> None:
        self.unit_of_work = unit_of_work
        self.stores = stores
        self.consequences = consequences

    def _verify_candidates(self, candidates):
        counts = {"available": 0, "missing": 0, "quarantined": 0}
        for item in candidates:
            current = item.storage_state
            try:
                store = self.stores.get(item.storage_provider)
                if store is None:
                    raise FileError(
                        "The configured content store is unavailable.",
                        "file_provider_unavailable",
                    )
                verifier = getattr(store, "verify_content", None)
                if verifier is not None:
                    verifier(item)
                else:
                    store.path_for(item)
                item_state = "available"
            except FileError as error:
                if error.code in {"file_provider_unavailable", "file_rate_limited"}:
                    # Outages and throttling are not evidence loss and must not change state.
                    raise
                if error.code == "file_content_unavailable":
                    item_state = "missing"
                elif error.code == "file_integrity_failed":
                    item_state = "quarantined"
                else:
                    raise
            if item_state == "available":
                verified_at = datetime.now(UTC).isoformat()
            else:
                verified_at = item.verified_at
            if item_state != current or item_state == "available":
                before = {"storageState": current, "verifiedAt": item.verified_at}
                after = {"storageState": item_state, "verifiedAt": verified_at}
                self.unit_of_work.replace_storage_verification(
                    item,
                    item_state,
                    verified_at,
                    FileAuditChange(
                        "file",
                        item.id,
                        "storage_verified",
                        after,
                        "file_storage_verification",
                        str(uuid4()),
                        before,
                        actor_kind="system",
                    ),
                    self.consequences,
                )
            counts[item_state] += 1
        return counts

    def _reconcile_inventory(self, candidates):
        reconciliation = {}
        # Include every configured store: a failed first publication has
        # no retained row yet, but its object is still an orphan.
        by_provider: dict[str, list[object]] = {provider: [] for provider in self.stores}
        for item in candidates:
            by_provider.setdefault(item.storage_provider, []).append(item)
        for provider, store in sorted(self.stores.items()):
            items = by_provider.get(provider, [])
            if provider == "local" and hasattr(store, "reconcile"):
                result = store.reconcile(
                    {item.local_relative_path for item in items if item.local_relative_path}
                )
                reconciliation[provider] = {key: len(value) for key, value in result.items()}
        return reconciliation

    def verify(
        self, file_id: str | None = None, *, continuation: str | None = None
    ) -> dict[str, object]:
        """Verify retained bytes and reconcile managed local file inventory."""
        if file_id is not None and continuation is not None:
            raise FileError("A single-file verification cannot be resumed.")
        if continuation is not None:
            raise FileError("Storage verification expired or is invalid. Start a new scan.")
        started_at = datetime.now(UTC).isoformat()
        candidates = self.unit_of_work.files_for_verification()
        if file_id is not None:
            candidates = [item for item in candidates if item.id == file_id]
            if not candidates:
                raise FileError("File record was not found.", "file_not_found")
        counts = self._verify_candidates(candidates)
        # A single-file repair verifies only that file.  A full verification is
        # also the explicit storage-inventory pass, including orphan discovery.
        reconciliation = {}
        scan_complete = file_id is None
        next_continuation: str | None = None
        if file_id is None:
            reconciliation = self._reconcile_inventory(candidates)
        reconciliation_problems = any(
            value
            for result in reconciliation.values()
            for key, value in result.items()
            if key != "referenced"
        )
        content_problems = counts["missing"] > 0 or counts["quarantined"] > 0
        # A completed inventory is not necessarily clean.  In particular a
        # corrupt object can remain present at its recorded locator.
        complete = (
            scan_complete
            and bool(self.stores)
            and self.stores.keys() == reconciliation.keys()
            and not reconciliation_problems
            and not content_problems
        )
        if complete and file_id is None:
            resolved = getattr(self.unit_of_work, "record_cleanup_resolved", None)
            if resolved is not None:
                resolved(str(uuid4()), started_at=started_at)
        outstanding = getattr(self.unit_of_work, "outstanding_cleanup_attentions", lambda: [])()
        return {
            "complete": complete,
            "scanComplete": scan_complete,
            "continuation": next_continuation,
            "files": len(candidates),
            "states": counts,
            "reconciliation": reconciliation,
            "cleanupAttention": {"outstanding": len(outstanding)},
        }

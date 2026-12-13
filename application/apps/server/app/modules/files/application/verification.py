"""Writer-owned explicit FILE-001 storage verification."""

from __future__ import annotations

from datetime import UTC, datetime
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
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
        # Workspace-scoped and intentionally ephemeral. Restart an expired scan.
        self._runs = {}
        self._lock = Lock()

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
                path = store.path_for(item)
                if item.storage_provider == "s3":
                    path.unlink(missing_ok=True)
                item_state = "available"
            except FileError as error:
                if error.code == "file_provider_unavailable":
                    # An outage is not evidence loss and must not change state.
                    raise
                item_state = (
                    "missing" if error.code == "file_content_unavailable" else "quarantined"
                )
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

    def _reconcile_inventory(self, candidates, state, continuation, run):
        started_at, inventory, counts = run
        reconciliation = state.get("reconciliation", {})
        scan_complete = True
        next_continuation = None
        # Include every configured store: a failed first publication has
        # no retained row yet, but its object is still an orphan.
        by_provider: dict[str, list[object]] = {provider: [] for provider in self.stores}
        for item in candidates:
            by_provider.setdefault(item.storage_provider, []).append(item)
        for provider, store in sorted(self.stores.items()):
            items = by_provider.get(provider, [])
            if provider == "local" and continuation is None and hasattr(store, "reconcile"):
                result = store.reconcile(
                    {item.local_relative_path for item in items if item.local_relative_path}
                )
                reconciliation[provider] = {key: len(value) for key, value in result.items()}
            elif provider == "s3" and hasattr(store, "reconcile"):
                retained = {
                    (item.s3_bucket, item.s3_object_key, item.s3_version_id)
                    for item in items
                    if item.s3_bucket and item.s3_object_key and item.s3_version_id
                }
                page = store.reconcile(retained, state.get("cursor") if continuation else None)
                seen = state.get("seen", set())
                seen.update(page.referenced)
                orphaned = state.get("orphaned", 0) + len(page.orphaned)
                unverifiable = state.get("unverifiable", 0) + len(page.unverifiable)
                if page.incomplete:
                    if not page.continuation:
                        raise FileError("Storage inventory could not continue.")
                    scan_complete = False
                    next_continuation = self._save(
                        {
                            "started_at": started_at,
                            "inventory": inventory,
                            "cursor": page.continuation,
                            "seen": seen,
                            "orphaned": orphaned,
                            "unverifiable": unverifiable,
                            "counts": counts,
                            "reconciliation": dict(reconciliation),
                        }
                    )
                missing = retained - seen if not page.incomplete else set()
                reconciliation[provider] = {
                    "referenced": len(seen),
                    "orphaned": orphaned,
                    "missing": len(missing),
                    "unverifiable": unverifiable,
                }
        return reconciliation, scan_complete, next_continuation

    def _resume(self, token):
        with self._lock:
            run = self._runs.pop(token, None)
        if run is None or run[0] <= monotonic():
            raise FileError("Storage verification expired or is invalid. Start a new scan.")
        return run[1]

    def _save(self, state):
        token = token_urlsafe(32)
        with self._lock:
            now = monotonic()
            self._runs = {key: value for key, value in self._runs.items() if value[0] > now}
            if len(self._runs) >= 8:
                self._runs.pop(next(iter(self._runs)))
            self._runs[token] = (now + 900, state)
        return token

    def verify(
        self, file_id: str | None = None, *, continuation: str | None = None
    ) -> dict[str, object]:
        """Verify retained bytes and process one bounded S3 inventory page."""
        if file_id is not None and continuation is not None:
            raise FileError("A single-file verification cannot be resumed.")
        state = self._resume(continuation) if continuation is not None else {}
        started_at = state.get("started_at", datetime.now(UTC).isoformat())
        candidates = self.unit_of_work.files_for_verification()
        inventory = frozenset(item.id for item in candidates)
        if state and state["inventory"] != inventory:
            raise FileError("Files changed. Start a new verification.")
        if file_id is not None:
            candidates = [item for item in candidates if item.id == file_id]
            if not candidates:
                raise FileError("File record was not found.", "file_not_found")
        if continuation is None:
            counts = self._verify_candidates(candidates)
        else:
            counts = state["counts"]
        # A single-file repair verifies only that file.  A full verification is
        # also the explicit storage-inventory pass, including orphan discovery.
        reconciliation = state.get("reconciliation", {})
        scan_complete = file_id is None
        next_continuation: str | None = None
        if file_id is None:
            reconciliation, scan_complete, next_continuation = self._reconcile_inventory(
                candidates, state, continuation, (started_at, inventory, counts)
            )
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

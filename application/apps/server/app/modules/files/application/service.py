"""FILE-001 commands. Logical metadata and a validated owning link commit together."""

from __future__ import annotations

import hashlib
import tempfile
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict, Unpack
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from app.modules.files.application.command_specs import FILE_COMMAND_SPECS
from app.modules.files.application.commands import (
    FileCommandReceipt,
    FileRevisionConflict,
    archive_request,
    command_fingerprint,
    command_json,
    command_key,
    upload_request,
)
from app.modules.files.application.commands import (
    link_fields as _link_fields,
)
from app.modules.files.application.errors import (
    LOCAL_MAX_FILE_BYTES,
    FileError,
    PublicationCleanupIncomplete,
    max_upload_bytes_for_provider,
    normalize_filename,
    normalize_media_type,
)
from app.modules.files.application.ports import (
    FileAuditChange,
    FileCommandTransaction,
    FileContentStore,
    FileLink,
    FileLinkPolicyRegistry,
    FileLinkValidator,
    FileUnitOfWork,
)
from app.modules.files.application.upload_verifier import verify_upload_file
from app.modules.files.domain.models import StoredFile
from app.modules.workspace.application.service import WorkspaceService
from app.platform.command_history import EmittedAudit, SpecAuditScope, VariantContext
from app.platform.keyword_inputs import validate_keywords


def _now() -> str:
    return datetime.now(UTC).isoformat()


class FileAttachmentBatch:
    """Transaction-scoped attachments with idempotent reverse-order cleanup."""

    def __init__(self, service: "FileService", connection: Any) -> None:
        self.service = service
        self.connection = connection
        self._leases: list[Any] = []
        self._by_digest: dict[str, Any] = {}
        self._confirmed_digests: set[str] = set()
        self._reserved = False
        self._closed: str | None = None
        self._correlation_id: str | None = None
        self._cleanup_incomplete: PublicationCleanupIncomplete | None = None

    def reserve_prepared(self, digest: str, content: Any) -> None:
        """Attach a pre-validated, pre-published lease prepared outside the writer lock."""
        if digest not in self._by_digest:
            self._by_digest[digest] = content
            self._leases.append(content)
        self._reserved = True

    def reserve(self, sources, correlation):
        self._correlation_id = correlation
        for digest, source in sorted(sources):
            self._publish(digest, source)
        self._reserved = True

    def _publish(self, digest, source):
        content = self._by_digest.get(digest)
        if content is None:
            if self._reserved:
                raise FileError("Attachment changed during preparation.")
            content = self.service.content_store.store(source)
            if content.content_sha256 != digest:
                try:
                    content.rollback()
                finally:
                    raise FileError(
                        "Published file content changed while it was prepared.",
                        "file_integrity_failed",
                    )
            self._by_digest[digest] = content
            self._leases.append(content)
        return content

    def add(
        self,
        source: Path,
        original_name: str,
        media_type: str | None,
        **inputs: Unpack[AttachmentInputs],
    ) -> StoredFile:
        validate_keywords(AttachmentInputs, inputs)
        entity_type = inputs["entity_type"]
        entity_id = inputs["entity_id"]
        purpose = inputs["purpose"]
        correlation_id = inputs["correlation_id"]
        owning_workflow = inputs.get("owning_workflow", False)
        if self._closed is not None:
            raise FileError("The attachment batch is already complete.")
        self._correlation_id = self._correlation_id or correlation_id
        link = self.service._new_link(entity_type, entity_id, purpose)
        self.service._validate_link(self.connection, link, generic_upload=not owning_workflow)
        name, mime = normalize_filename(original_name), normalize_media_type(media_type)
        self.service.validate_upload_content(source, name, mime)
        digest = _source_digest(source, max_bytes=self.service.max_upload_bytes)
        content = self._publish(digest, source)
        if digest not in self._confirmed_digests:
            self.service._confirm_lease_if_supported(content)
            self._confirmed_digests.add(digest)
        item = self.service._stored_item(content, name, mime)
        self.service._write_on_connection(self.connection, item, link, correlation_id)
        # The caller-owned batch needs the stable association ID to create
        # its own immutable aggregate reference without rereading the link.
        return replace(
            item,
            links=(_link_snapshot(_link_for_file(link, item.id)) | {"id": link.id, "revision": 1},),
        )

    def commit(self) -> None:
        if self._closed is not None:
            return
        self._closed = "committed"
        errors: list[tuple[Any, BaseException]] = []
        for content in self._leases:
            try:
                content.commit()
            except BaseException as error:
                errors.append((content, error))
        if errors:
            publication, error = errors[0]
            incomplete = PublicationCleanupIncomplete(
                str(
                    getattr(
                        publication,
                        "publication_id",
                        getattr(publication, "content_sha256", "unknown"),
                    )
                ),
                str(getattr(publication, "storage_provider", "unknown")),
                error,
                error,
            )
            self._cleanup_incomplete = incomplete
            self.service._try_record_cleanup_attention(
                incomplete, self._correlation_id or str(uuid4())
            )
            raise incomplete from error

    def rollback(self, original_failure: BaseException | None = None) -> None:
        if self._closed is not None:
            return
        self._closed = "rolled_back"
        errors: list[tuple[Any, BaseException]] = []
        for content in reversed(self._leases):
            try:
                content.rollback()
            except BaseException as error:
                errors.append((content, error))
        if errors:
            publication, cleanup_error = errors[0]
            failure = original_failure or cleanup_error
            incomplete = PublicationCleanupIncomplete(
                str(
                    getattr(
                        publication,
                        "publication_id",
                        getattr(publication, "content_sha256", "unknown"),
                    )
                ),
                str(getattr(publication, "storage_provider", "unknown")),
                failure,
                cleanup_error,
            )
            # Caller-owned transactions can still hold SQLite's single writer
            # lock here.  Leave attention persistence retryable until their
            # rollback has released it.
            self._cleanup_incomplete = incomplete
            raise incomplete from failure

    def persist_cleanup_attention(self) -> PublicationCleanupIncomplete | None:
        """Persist a deferred cleanup warning after the owning transaction ends."""
        incomplete = self._cleanup_incomplete
        if incomplete is not None:
            self.service._try_record_cleanup_attention(
                incomplete, self._correlation_id or str(uuid4())
            )
        return incomplete


class FileService:
    def __init__(
        self,
        workspace: WorkspaceService,
        content_store: FileContentStore,
        unit_of_work: FileUnitOfWork,
        additional_stores: dict[str, FileContentStore] | None = None,
        link_validators: tuple[FileLinkValidator, ...] = (),
    ) -> None:
        self.workspace = workspace
        self.content_store = content_store
        self.unit_of_work = unit_of_work
        self.upload_scratch_pool: Any = None
        self.verification_consequences: Any = None
        self.content_stores = {
            getattr(content_store, "storage_provider", "local"): content_store,
            **(additional_stores or {}),
        }
        self._archive_handlers = {}
        self.policy_registry = FileLinkPolicyRegistry(link_validators)
        self.link_validators = self.policy_registry.as_mapping()

    @property
    def max_upload_bytes(self) -> int:
        return max_upload_bytes_for_provider(
            getattr(self.content_store, "storage_provider", "local")
        )

    def validate_upload_content(self, source: Path, name: str, mime: str) -> None:
        if getattr(self.content_store, "storage_provider", "local") == "r2":
            verify_upload_file(source, original_name=name, declared_media_type=mime)

    def _cleanup_failed_upload(self, content, committed, error, correlation):
        if content is not None:
            try:
                if not committed:
                    content.rollback()
                else:
                    # Metadata committed: release failures must never cause re-publication.
                    raise error
            except BaseException as cleanup_error:
                incomplete = PublicationCleanupIncomplete(
                    content.publication_id, content.storage_provider, error, cleanup_error
                )
                self._try_record_cleanup_attention(incomplete, correlation)
                raise incomplete from error

    def _discard_replayed_upload(self, staged, correlation):
        try:
            staged.rollback()
        except BaseException as cleanup_error:
            incomplete = PublicationCleanupIncomplete(
                staged.publication_id, staged.storage_provider, cleanup_error, cleanup_error
            )
            self._try_record_cleanup_attention(incomplete, correlation)

    def register_archive_handler(self, entity_type, handler):
        self._archive_handlers[entity_type] = handler

    def _persist_upload(self, tx, item, linked, upload):
        key, request, correlation, validator = upload
        changes = self._audit_changes(item, linked, correlation)
        spec = FILE_COMMAND_SPECS["upload"]
        scope = SpecAuditScope(
            spec=spec,
            correlation_id=correlation,
            record_change=lambda **_kw: None,
        )
        for change in changes:
            scope.observe(EmittedAudit(change.entity_type, change.entity_id, change.action))
        tx.write_file(
            item,
            linked,
            changes,
            validator.validate_create,
        )
        result = replace(
            item, links=(_link_snapshot(linked) | {"id": linked.id, "revision": 1},)
        ).to_dict()
        receipt = self._receipt(
            key,
            "upload",
            request,
            file_id=item.id,
            link_id=linked.id,
            result=result,
            correlation=correlation,
        )
        scope.verify_before_commit(
            effective=True,
            aggregate_entity_id=linked.id,
            ctx=VariantContext(row=asdict(receipt), request=request, response=result),
        )
        tx.record_operation(receipt)
        return receipt.result()

    def _archive_handler(self, link):
        handler = self._archive_handlers.get(link.entity_type)
        if handler is None and getattr(
            self.link_validators.get(link.entity_type), "requires_archive_handler", False
        ):
            raise FileError("Evidence service unavailable.", "file_provider_unavailable")
        return handler

    def attachment_batch(self, connection: Any) -> FileAttachmentBatch:
        return FileAttachmentBatch(self, connection)

    def _validate_upload_preconditions(self, source: Path, name: str, mime: str) -> None:
        if len(name.encode("utf-8")) > 180 or "#" in name or "%" in name:
            raise FileError(
                "Filename must be at most 180 bytes and cannot contain #, %, slashes, or control characters."
            )
        if getattr(self.content_store, "storage_provider", "local") == "r2":
            verify_upload_file(source, original_name=name, declared_media_type=mime)

    @staticmethod
    def _confirm_lease_if_supported(content: Any) -> None:
        confirm = getattr(content, "confirm_for_commit", None)
        if confirm is not None:
            confirm()

    def upload(
        self,
        source: Path,
        original_name: str,
        media_type: str | None,
        **inputs: Unpack[UploadInputs],
    ) -> dict[str, object]:
        """Recoverable public upload; publication stays outside SQLite's writer lock."""
        validate_keywords(UploadInputs, inputs)
        entity_type = inputs["entity_type"]
        entity_id = inputs["entity_id"]
        purpose = inputs["purpose"]
        idempotency_key = inputs["idempotency_key"]
        key = command_key(idempotency_key)
        name, mime = normalize_filename(original_name), normalize_media_type(media_type)
        entity_type, entity_id, purpose = _link_fields(entity_type, entity_id, purpose)
        request = upload_request(
            name,
            mime,
            _source_digest(source, max_bytes=self.max_upload_bytes),
            (entity_type, entity_id, purpose),
        )
        prior = self.unit_of_work.command_receipt(key=key)
        if prior is not None:
            return prior.replay("upload", request)
        self._validate_upload_preconditions(source, name, mime)
        validator = self._validator(entity_type, generic_upload=True)
        link = self._new_link(entity_type, entity_id, purpose)
        correlation = str(uuid4())
        content = None
        committed = False
        replayed = False
        try:
            content = self.content_store.store(source)
            if content.content_sha256 != request["contentSha256"]:
                raise FileError("Upload changed during publication.", "file_integrity_failed")
            item = self._stored_item(content, name, mime)
            linked = _link_for_file(link, item.id)

            def persist(tx: FileCommandTransaction):
                nonlocal replayed
                existing = tx.operation_by_key(key)
                if existing is not None:
                    result = existing.replay("upload", request)
                    replayed = True
                    return result
                self._confirm_lease_if_supported(content)
                return self._persist_upload(
                    tx, item, linked, (key, request, correlation, validator)
                )

            result = self.unit_of_work.command(persist)
            committed = not replayed
            if replayed:
                staged = content
                content = None
                self._discard_replayed_upload(staged, correlation)
            else:
                content.commit()
            return result
        except BaseException as error:
            self._cleanup_failed_upload(content, committed, error, correlation)
            if isinstance(error, PublicationCleanupIncomplete):
                self._try_record_cleanup_attention(error, correlation)
            if isinstance(error, ValueError):
                raise FileError(str(error), "file_lifecycle_conflict") from error
            raise

    def archive_command(
        self,
        link_id: str,
        *,
        confirmed: bool,
        reason: str,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        key = command_key(idempotency_key)
        request = archive_request(link_id, confirmed, reason, expected_revision)
        reason = request["reason"]

        def persist(tx: FileCommandTransaction):
            prior = tx.operation_by_key(key)
            if prior is not None:
                return prior.replay("archive_link", request)
            current = tx.get_link(link_id)
            if current is None:
                raise FileError("File link was not found.", "file_not_found")
            revision = 1 if current.archived_at is None else 2
            if expected_revision != revision:
                raise FileRevisionConflict(
                    _link_snapshot(current) | {"id": current.id, "revision": revision}
                )
            if current.archived_at is not None:
                raise FileError("File link is already archived.", "file_lifecycle_conflict")
            validator = self._validator(current.entity_type, generic_upload=False)
            archived = replace(current, archived_at=_now(), archive_reason=reason)
            correlation = str(uuid4())
            spec = FILE_COMMAND_SPECS["archive_link"]
            link_rule = spec.rule_for("file_link")
            change = FileAuditChange(
                link_rule.entity_type,
                link_id,
                link_rule.action,
                _link_snapshot(archived),
                "file_link_archived",
                correlation,
                _link_snapshot(current),
            )
            scope = SpecAuditScope(
                spec=spec,
                correlation_id=correlation,
                record_change=lambda **_kw: None,
            )
            scope.observe(EmittedAudit(change.entity_type, change.entity_id, change.action))
            tx.archive_link(
                archived, change, validator.validate_archive, self._archive_handler(archived)
            )
            result = _link_snapshot(archived) | {
                "id": link_id,
                "revision": 2,
                "updatedAt": archived.archived_at,
            }
            receipt = self._receipt(
                key,
                "archive_link",
                request,
                file_id=current.file_id,
                link_id=link_id,
                result=result,
                correlation=correlation,
            )
            scope.verify_before_commit(
                effective=True,
                aggregate_entity_id=link_id,
                ctx=VariantContext(row=asdict(receipt), request=request, response=result),
            )
            tx.record_operation(receipt)
            return receipt.result()

        try:
            return self.unit_of_work.command(persist)
        except ValueError as error:
            raise FileError(str(error), "file_lifecycle_conflict") from error

    def recover_command(
        self, *, operation_id: str | None = None, key: str | None = None
    ) -> dict[str, object]:
        if (operation_id is None) == (key is None):
            raise FileError("Supply one command identity.")
        command_key(operation_id if operation_id is not None else key)
        receipt = self.unit_of_work.command_receipt(operation_id=operation_id, key=key)
        if receipt is None:
            raise FileError("File command was not found.", "file_not_found")
        return receipt.result()

    @staticmethod
    def _receipt(key, action, request, **inputs: Unpack[ReceiptInputs]):
        validate_keywords(ReceiptInputs, inputs)
        file_id = inputs["file_id"]
        link_id = inputs["link_id"]
        result = inputs["result"]
        correlation = inputs["correlation"]
        operation_id = str(uuid4())
        now = _now()
        result = result | {"operationId": operation_id}
        return FileCommandReceipt(
            operation_id,
            key,
            action,
            command_fingerprint(action, request),
            command_json(request),
            file_id,
            link_id,
            command_json(result),
            correlation,
            now,
        )

    def add(
        self, source: Path, original_name: str, media_type: str | None, **inputs: Unpack[AddInputs]
    ) -> StoredFile:
        """Create one logical file and one validated association using the primary store."""
        # Runtime opens and validates the workspace before exposing this
        # command.  Do not reopen it here: an in-process caller may be in the
        # middle of constructing a single transaction-scoped attachment batch.
        validate_keywords(AddInputs, inputs)
        entity_type = inputs["entity_type"]
        entity_id = inputs["entity_id"]
        purpose = inputs["purpose"]
        correlation_id = inputs.get("correlation_id", None)
        link = self._new_link(entity_type, entity_id, purpose)
        validator = self._validator(link.entity_type, generic_upload=True)
        content = None
        persisted = False
        correlation = correlation_id or str(uuid4())
        try:
            name, mime = normalize_filename(original_name), normalize_media_type(media_type)
            self.validate_upload_content(source, name, mime)
            content = self.content_store.store(source)
            item = self._stored_item(content, name, mime)

            def _validate_and_confirm(connection, candidate):
                validator.validate_create(connection, candidate)
                self._confirm_lease_if_supported(content)

            self.unit_of_work.write(
                item,
                link,
                self._audit_changes(item, link, correlation),
                _validate_and_confirm,
            )
            persisted = True
            content.commit()
            return item
        except Exception as error:
            if content is not None and not persisted:
                try:
                    content.rollback()
                except BaseException as cleanup_error:
                    publication_id = getattr(content, "publication_id", "unknown")
                    incomplete = PublicationCleanupIncomplete(
                        publication_id,
                        getattr(content, "storage_provider", "unknown"),
                        error,
                        cleanup_error,
                    )
                    self._try_record_cleanup_attention(incomplete, correlation)
                    raise incomplete from error
            if isinstance(error, PublicationCleanupIncomplete):
                self._try_record_cleanup_attention(error, correlation)
                raise
            if isinstance(error, FileError):
                raise
            if isinstance(error, OSError):
                raise FileError(
                    "File storage is unavailable.", "file_provider_unavailable"
                ) from error
            if isinstance(error, ValueError):
                raise FileError(str(error)) from error
            raise

    def link_existing_file(
        self, file_id: str, **inputs: Unpack[LinkExistingFileInputs]
    ) -> FileLink:
        """Internal-only association command; it never creates another file row."""
        validate_keywords(LinkExistingFileInputs, inputs)
        entity_type = inputs["entity_type"]
        entity_id = inputs["entity_id"]
        purpose = inputs["purpose"]
        correlation_id = inputs.get("correlation_id", None)
        validate_source = inputs.get("validate_source", None)
        link = self._new_link(entity_type, entity_id, purpose)
        validator = self._validator(link.entity_type, generic_upload=False)
        correlation = correlation_id or str(uuid4())
        item = self.unit_of_work.get(file_id)
        if item is None:
            raise FileError("File record was not found.", "file_not_found")
        if item.storage_state != "available":
            raise FileError(
                "Only available file content can be associated.", "file_content_unavailable"
            )
        linked = FileLink(
            link.id, link.entity_type, link.entity_id, link.purpose, link.created_at, file_id
        )

        def validate(connection, candidate):
            validator.validate_create(connection, candidate)
            if validate_source is not None:
                validate_source(connection, candidate)

        try:
            self.unit_of_work.link_existing(
                linked,
                FileAuditChange(
                    "file_link",
                    linked.id,
                    "created",
                    _link_snapshot(linked),
                    "file_linked",
                    correlation,
                ),
                validate,
            )
        except (ValueError, IntegrityError) as error:
            raise FileError(str(error), "file_lifecycle_conflict") from error
        return linked

    def get(self, file_id: str) -> StoredFile:
        item = self.unit_of_work.get(file_id)
        if not item:
            raise FileError("File record was not found.", "file_not_found")
        return item

    def get_link(self, link_id: str) -> dict[str, object]:
        link = self.unit_of_work.get_link(link_id)
        if link is None:
            raise FileError("File link was not found.", "file_not_found")
        return _link_snapshot(link) | {
            "id": link.id,
            "revision": 1 if link.archived_at is None else 2,
        }

    def archive_link(
        self, link_id: str, *, confirmed: bool, reason: str, correlation_id: str | None = None
    ) -> dict[str, object]:
        if type(confirmed) is not bool or not confirmed:
            raise FileError("Explicit archive confirmation is required.")
        if not isinstance(reason, str) or not (reason := reason.strip()) or len(reason) > 1000:
            raise FileError("Archive reason must be between 1 and 1,000 characters.")
        current = self.unit_of_work.get_link(link_id)
        if current is None:
            raise FileError("File link was not found.", "file_not_found")
        if current.archived_at is not None:
            raise FileError("File link is already archived.", "file_lifecycle_conflict")
        validator = self._validator(current.entity_type, generic_upload=False)
        archived = FileLink(
            current.id,
            current.entity_type,
            current.entity_id,
            current.purpose,
            current.created_at,
            current.file_id,
            _now(),
            reason,
        )
        audit = FileAuditChange(
            "file_link",
            archived.id,
            "archived",
            _link_snapshot(archived),
            "file_link_archived",
            correlation_id or str(uuid4()),
            _link_snapshot(current),
        )
        try:
            self.unit_of_work.archive_link(
                archived,
                audit,
                validator.validate_archive,
                self._archive_handler(archived),
            )
        except ValueError as error:
            raise FileError(str(error), "file_lifecycle_conflict") from error
        return _link_snapshot(archived) | {"id": archived.id}

    def _quarantine_corrupt_file(self, item: StoredFile) -> None:
        if item.storage_state == "quarantined":
            return
        before = {"storageState": item.storage_state, "verifiedAt": item.verified_at}
        after = {"storageState": "quarantined", "verifiedAt": item.verified_at}
        self.unit_of_work.replace_storage_verification(
            item,
            "quarantined",
            item.verified_at,
            FileAuditChange(
                "file",
                item.id,
                "storage_quarantined",
                after,
                "file_integrity_failed",
                str(uuid4()),
                before,
                actor_kind="system",
            ),
            self.verification_consequences,
        )

    def content_path(self, item: StoredFile, *, download=False) -> Path:
        if item.storage_state != "available":
            raise FileError(
                "Only available file content can be retrieved.", "file_content_unavailable"
            )
        store = self.content_stores.get(item.storage_provider)
        if store is None:
            raise FileError(
                "The configured content store cannot retrieve this file.",
                "file_provider_unavailable",
            )
        try:
            if download:
                return store.download_snapshot(item)
            return store.path_for(item)
        except FileError as error:
            if error.code == "file_integrity_failed":
                self._quarantine_corrupt_file(item)
            raise

    def supports_content_range(self, item: StoredFile) -> bool:
        store = self.content_stores.get(item.storage_provider)
        return store is not None and (
            callable(getattr(store, "download_range_snapshot", None))
            or callable(getattr(store, "read_range", None))
        )

    def content_range_path(self, item: StoredFile, *, start: int, end: int) -> Path:
        if item.storage_state != "available":
            raise FileError(
                "Only available file content can be retrieved.", "file_content_unavailable"
            )
        store = self.content_stores.get(item.storage_provider)
        if store is None:
            raise FileError(
                "The configured content store cannot retrieve this file.",
                "file_provider_unavailable",
            )
        download_range = getattr(store, "download_range_snapshot", None)
        try:
            if callable(download_range):
                return download_range(item, start=start, end=end)
            chunks = self.read_content_range(item, start=start, end=end)
            with tempfile.NamedTemporaryFile(delete=False, prefix="epm-rng-") as output:
                out_path = Path(output.name)
                try:
                    for chunk in chunks:
                        output.write(chunk)
                    output.flush()
                    return out_path
                except BaseException:
                    out_path.unlink(missing_ok=True)
                    raise
        except FileError as error:
            if error.code == "file_integrity_failed":
                self._quarantine_corrupt_file(item)
            raise

    def read_content_range(self, item: StoredFile, *, start: int, end: int):
        if item.storage_state != "available":
            raise FileError(
                "Only available file content can be retrieved.", "file_content_unavailable"
            )
        store = self.content_stores.get(item.storage_provider)
        if store is None:
            raise FileError(
                "The configured content store cannot retrieve this file.",
                "file_provider_unavailable",
            )
        read_range = getattr(store, "read_range", None)
        if not callable(read_range):
            raise FileError(
                "Range streaming is not supported for this content store.",
                "file_provider_unavailable",
            )
        return read_range(item, start=start, end=end)

    def _new_link(self, entity_type: str, entity_id: str, purpose: str) -> FileLink:
        entity_type, entity_id, purpose = _link_fields(entity_type, entity_id, purpose)
        return FileLink(str(uuid4()), entity_type, entity_id, purpose, _now())

    def _validator(self, entity_type: str, *, generic_upload: bool) -> FileLinkValidator:
        validator = self.link_validators.get(entity_type)
        if validator is None:
            raise FileError(f"No owning-domain validator is configured for {entity_type} links.")
        if generic_upload and not validator.allows_generic_upload:
            raise FileError(
                "This evidence type must be attached by its owning workflow.",
                "file_lifecycle_conflict",
            )
        return validator

    def _validate_link(self, connection: Any, link: FileLink, *, generic_upload: bool) -> None:
        self._validator(link.entity_type, generic_upload=generic_upload).validate_create(
            connection, link
        )

    def _stored_item(self, content: Any, original_name: str, media_type: str | None) -> StoredFile:
        now = _now()
        return StoredFile(
            str(uuid4()),
            normalize_filename(original_name),
            normalize_media_type(media_type),
            content.size_bytes,
            content.content_sha256,
            content.storage_provider,
            content.storage_state,
            content.local_relative_path,
            content.provider_etag,
            now,
            now,
            r2_object_key=getattr(content, "r2_object_key", None),
            encryption_format=getattr(content, "encryption_format", None),
            kek_id=getattr(content, "kek_id", None),
            integrity_check_state=getattr(content, "integrity_check_state", "verified"),
        )

    def _audit_changes(
        self, item: StoredFile, link: FileLink, correlation_id: str
    ) -> list[FileAuditChange]:
        linked = _link_for_file(link, item.id)
        spec = FILE_COMMAND_SPECS["upload"]
        file_rule = spec.rule_for("file")
        link_rule = spec.rule_for("file_link")
        return [
            FileAuditChange(
                file_rule.entity_type,
                item.id,
                file_rule.action,
                item.to_dict(),
                "file_stored",
                correlation_id,
            ),
            FileAuditChange(
                link_rule.entity_type,
                linked.id,
                link_rule.action,
                _link_snapshot(linked),
                "file_linked",
                correlation_id,
            ),
        ]

    def _write_on_connection(
        self, connection: Any, item: StoredFile, link: FileLink, correlation_id: str
    ) -> None:
        writer = getattr(self.unit_of_work, "write_in_transaction", None)
        if writer is None:
            raise FileError("The configured file store does not support caller-owned transactions.")
        writer(connection, item, link, self._audit_changes(item, link, correlation_id))

    def _record_cleanup_attention(
        self, error: PublicationCleanupIncomplete, correlation_id: str
    ) -> None:
        recorder = getattr(self.unit_of_work, "record_cleanup_incomplete", None)
        if recorder is not None:
            recorder(error.publication_id, error.provider, correlation_id)

    def _try_record_cleanup_attention(
        self, error: PublicationCleanupIncomplete, correlation_id: str
    ) -> None:
        """Keep cleanup failure primary, but never discard failed attention persistence."""
        try:
            self._record_cleanup_attention(error, correlation_id)
        except BaseException as attention_error:
            # The public error remains privacy-safe and retains the exact
            # cleanup identity; callers can surface this repair-required
            # secondary failure without losing the original business error.
            error.attention_recording_failure = attention_error


def _source_digest(source: Path, *, max_bytes: int = LOCAL_MAX_FILE_BYTES) -> str:
    digest = hashlib.sha256()
    size = 0
    try:
        with source.open("rb") as input_file:
            while chunk := input_file.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise FileError(
                        f"File exceeds the {max_bytes // (1024 * 1024) if max_bytes == LOCAL_MAX_FILE_BYTES else max_bytes // 1_000_000} "
                        f"{'MiB local' if max_bytes == LOCAL_MAX_FILE_BYTES else 'MB'} upload limit.",
                        "file_too_large",
                    )
                digest.update(chunk)
    except OSError as error:
        raise FileError("Unable to read upload content.", "file_provider_unavailable") from error
    return digest.hexdigest()


def _link_snapshot(link: FileLink) -> dict[str, object]:
    return {
        "fileId": link.file_id,
        "entityType": link.entity_type,
        "entityId": link.entity_id,
        "purpose": link.purpose,
        "createdAt": link.created_at,
        "archivedAt": link.archived_at,
        "archiveReason": link.archive_reason,
    }


def _link_for_file(link: FileLink, file_id: str) -> FileLink:
    return FileLink(
        link.id,
        link.entity_type,
        link.entity_id,
        link.purpose,
        link.created_at,
        file_id,
        link.archived_at,
        link.archive_reason,
    )


class LinkTarget(TypedDict):
    entity_type: str
    entity_id: str
    purpose: str


class _AttachmentTarget(LinkTarget):
    correlation_id: str


class AttachmentInputs(_AttachmentTarget, total=False):
    owning_workflow: bool


class UploadInputs(LinkTarget):
    idempotency_key: str


class ReceiptInputs(TypedDict):
    file_id: str
    link_id: str
    result: dict[str, object]
    correlation: str


class AddInputs(LinkTarget, total=False):
    correlation_id: str | None


class LinkExistingFileInputs(AddInputs, total=False):
    validate_source: Any

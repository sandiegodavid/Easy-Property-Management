"""INGEST-001 admission and immutable evidence lifecycle."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TypedDict, Unpack
from uuid import uuid4

from app.modules.intake.application.command_identity import (
    admission_request as _admission_request,
)
from app.modules.intake.application.command_identity import (
    correction_request,
)
from app.modules.intake.application.ports import (
    IntakeAttentionOperations,
    IntakeEvidenceDetailRequest,
    IntakeFileOperations,
    IntakeUnitOfWork,
)
from app.modules.intake.domain.models import (
    IDENTITY_STATES,
    AttentionTransition,
    EvidenceEnvelope,
    IntakeAdmissionContext,
    IntakeConflictError,
    IntakeError,
    IntakeNotFoundError,
    IntakePayloadTooLargeError,
    IntakeRevisionConflictError,
    bounded,
    canonical_json,
    failure_code,
    fingerprint,
    source_revision,
    utc_now,
    uuid,
)
from app.platform.keyword_inputs import validate_keywords

MAX_ATTACHMENT_COUNT = 20
MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024
MAX_ATTACHMENT_AGGREGATE_BYTES = 100 * 1024 * 1024


@dataclass(frozen=True)
class AttachmentInput:
    source: Path
    original_name: str
    media_type: str | None
    role: str = "source_attachment"

    def __post_init__(self):
        if self.role not in {"source_attachment", "raw_source"}:
            raise IntakeError("attachment role is invalid.")


@dataclass(frozen=True)
class IntakeAdmissionCommand:
    envelope: EvidenceEnvelope
    origin_system: str
    idempotency_key: str
    attachments: tuple[AttachmentInput, ...] = ()
    supersedes_source_id: str | None = None
    expected_source_revision: int | None = None
    expected_evidence_revision_id: str | None = None

    def __post_init__(self):
        uuid(self.idempotency_key, "idempotencyKey")
        object.__setattr__(
            self, "origin_system", bounded(self.origin_system, "originSystem", 500, required=True)
        )
        if len(self.attachments) > MAX_ATTACHMENT_COUNT:
            raise IntakePayloadTooLargeError("Attachment count exceeds the 20-file limit.")
        if any(not isinstance(item, AttachmentInput) for item in self.attachments):
            raise IntakeError("attachments are invalid.")
        if self.supersedes_source_id is not None:
            uuid(self.supersedes_source_id, "supersedesSourceId")
            source_revision(self.expected_source_revision)
            uuid(self.expected_evidence_revision_id, "expectedEvidenceRevisionId")
        elif (
            self.expected_source_revision is not None
            or self.expected_evidence_revision_id is not None
        ):
            raise IntakeError("Admission does not accept a predecessor revision.")


@dataclass(frozen=True)
class _Admission:
    command: IntakeAdmissionCommand
    context: IntakeAdmissionContext
    correlation_id: str
    created_at: str


class IntakeService:
    def __init__(
        self,
        unit_of_work: IntakeUnitOfWork,
        files: IntakeFileOperations | None = None,
        *,
        attention_operations: IntakeAttentionOperations,
    ) -> None:
        self.unit_of_work = unit_of_work
        self.files = files
        self.attention_operations = attention_operations

    def _superseded_source(self, tx, command, context):
        previous = None
        if command.supersedes_source_id is not None:
            previous = tx.source(command.supersedes_source_id)
            if (
                previous is None
                or previous["technical_status"] != "ready"
                or previous["superseded_by_source_id"] is not None
            ):
                raise IntakeConflictError(
                    "The source cannot be superseded.", "intake_lifecycle_conflict"
                )
            self._validate_superseding_identity(command, context, previous)
            _check_revision(
                previous,
                command.expected_source_revision,
                command.expected_evidence_revision_id,
            )
        return previous

    def _record_admission(self, tx, source, request, request_fingerprint, admission: _Admission):
        command, context = admission.command, admission.context
        operation_id = str(uuid4())
        result = {**self._view(tx, source["id"]), "operationId": operation_id}
        tx.insert_operation(
            {
                "id": operation_id,
                "operation_type": "supersede" if command.supersedes_source_id else "admit",
                "idempotency_key": command.idempotency_key,
                "request_fingerprint": request_fingerprint,
                "request_payload_json": canonical_json(request),
                "source_id": source["id"],
                "result_revision_id": source["current_revision_id"],
                "result_json": canonical_json(result),
                "outcome": "succeeded",
                "error_code": None,
                "correlation_id": admission.correlation_id,
                "actor_kind": context.submitter_kind,
                "actor_reference": context.submitter_reference,
                "created_at": admission.created_at,
            }
        )
        return result

    def _audit_replay(self, tx, matched, context, correlation_id):
        audit_kind, audit_reference = _audit_actor(context)
        tx.record(
            entity_type="intake_source",
            entity_id=matched["id"],
            action="admission_replayed",
            before=None,
            after={"sourceId": matched["id"], "revision": matched["current_revision_id"]},
            reason="intake_admission_replayed",
            correlation_id=correlation_id,
            actor_kind=audit_kind,
            actor_reference=audit_reference,
        )

    def admit(self, command: IntakeAdmissionCommand) -> dict[str, object]:
        return self._admit(command, IntakeAdmissionContext.local_operator())

    def _audit_admission(self, tx, context, source, revision, correlation_id):
        source_id = source["id"]
        revision_id = revision["id"]
        audit_kind, audit_reference = _audit_actor(context)
        tx.record(
            entity_type="intake_source",
            entity_id=source_id,
            action="admitted",
            before=None,
            after=self._safe_source(source),
            reason="intake_admitted",
            correlation_id=correlation_id,
            actor_kind=audit_kind,
            actor_reference=audit_reference,
        )
        if source["supersedes_source_id"] is not None:
            tx.record(
                entity_type="intake_source",
                entity_id=source["supersedes_source_id"],
                action="superseded",
                before={"technicalStatus": "ready"},
                after={"supersededBySourceId": source_id, "technicalStatus": "superseded"},
                reason="intake_source_superseded",
                correlation_id=correlation_id,
                actor_kind=audit_kind,
                actor_reference=audit_reference,
            )
        tx.record(
            entity_type="intake_evidence_revision",
            entity_id=revision_id,
            action="created",
            before=None,
            after={
                "sourceId": source_id,
                "revisionNumber": 1,
                "contentFingerprint": revision["content_fingerprint"],
            },
            reason="intake_revision_admitted",
            correlation_id=correlation_id,
            actor_kind=audit_kind,
            actor_reference=audit_reference,
        )

    def _admit(
        self, command: IntakeAdmissionCommand, context: IntakeAdmissionContext
    ) -> dict[str, object]:
        preflight_hashes, provisional, provisional_request, request_fingerprint = (
            _preflight_admission(command, context)
        )
        source_id = str(uuid4())
        revision_id = str(uuid4())
        correlation_id = str(uuid4())
        now = utc_now()

        admission = _Admission(command, context, correlation_id, now)

        def replay(tx):
            return _replay_admission(tx, command.idempotency_key, request_fingerprint)

        # An existing receipt needs no publication. The writer rechecks for a racing replay.
        if command.attachments and (original := self.unit_of_work.read(replay)) is not None:
            return original
        prepared = self.files.attachment_batch(None) if command.attachments and self.files else None

        def operation(tx):
            if (original := replay(tx)) is not None:
                return original, None
            previous = self._superseded_source(tx, command, context)
            exact, exact_evidence = _trusted_source_matches(tx, command, context, provisional)
            if exact is not None and command.supersedes_source_id is None:
                matched = _match_admission(tx, exact, provisional, exact_evidence)
                result = self._record_admission(
                    tx, matched, provisional_request, request_fingerprint, admission
                )
                self._audit_replay(tx, matched, context, correlation_id)
                return result, None
            batch = prepared
            if batch is not None:
                batch.connection = tx.file_connection()
            try:
                links, envelope = _stage_attachments(command, batch, source_id, correlation_id)
                final_request = _admission_request(command, context, envelope)
                final_request_fingerprint = fingerprint(final_request)
                source, revision = _admission_records(
                    command, context, envelope, (source_id, revision_id), now
                )
                _persist_source(tx, previous, source, revision, links)
                result = self._record_admission(
                    tx, source, final_request, final_request_fingerprint, admission
                )
                self._audit_admission(tx, context, source, revision, correlation_id)
                self._candidate(tx, source_id, revision["content_fingerprint"], now, correlation_id)
                return result, batch
            except BaseException as error:
                if batch is not None:
                    batch.rollback(error)
                raise

        return _commit_admission(
            self.unit_of_work,
            operation,
            prepared,
            zip(preflight_hashes, (a.source for a in command.attachments)),
            correlation_id,
        )

    def supersede(
        self,
        source_id: str,
        replacement: IntakeAdmissionCommand,
        *,
        expected_source_revision: int,
        expected_evidence_revision_id: str,
    ) -> dict[str, object]:
        """Create a replacement evidence source in the same admission transaction."""
        uuid(source_id, "sourceId")
        return self.admit(
            replace(
                replacement,
                supersedes_source_id=source_id,
                expected_source_revision=expected_source_revision,
                expected_evidence_revision_id=expected_evidence_revision_id,
            )
        )

    def receipt(self, operation_id: str) -> dict[str, object]:
        uuid(operation_id, "operationId")
        return self._receipt(lambda tx: tx.operation_by_id(operation_id))

    def receipt_by_key(self, idempotency_key: str) -> dict[str, object]:
        uuid(idempotency_key, "idempotencyKey")
        return self._receipt(lambda tx: tx.operation(idempotency_key))

    def _receipt(self, lookup) -> dict[str, object]:
        def operation(tx):
            row = lookup(tx)
            if (
                row is None
                or row["actor_kind"] != "local_operator"
                or row["operation_type"] in {"integrity_failed", "integrity_restored"}
            ):
                raise IntakeNotFoundError("Intake command receipt was not found.")
            return self._audited_result(tx, row)

        return self.unit_of_work.write(operation)

    @staticmethod
    def _audited_result(tx, row):
        result = _operation_result(row["result_json"])
        if "evidence" in result:
            tx.record(
                entity_type="intake_source",
                entity_id=row["source_id"],
                action="evidence_read",
                before=None,
                after={"sourceId": row["source_id"], "revision": row["result_revision_id"]},
                reason="intake_receipt_read",
                correlation_id=str(uuid4()),
            )
        return result

    def get(self, source_id: str) -> dict[str, object]:
        # Evidence reads are deliberately writes: the audit event is part of
        # authorization, so a failed audit denies disclosure.
        def operation(tx):
            result = self._view(tx, source_id, detail=True)
            tx.record(
                entity_type="intake_source",
                entity_id=source_id,
                action="evidence_read",
                before=None,
                after={"sourceId": source_id, "revision": result["revision"]},
                reason="intake_evidence_read",
                correlation_id=str(uuid4()),
            )
            return result

        return self.unit_of_work.write(operation)

    def evidence_detail(self, request: IntakeEvidenceDetailRequest) -> dict[str, object]:
        """Durably audit a bounded, exact-revision disclosure before returning it."""

        def operation(tx):
            result = tx.evidence_detail_projection(
                request.source_id,
                request.revision_id,
                max_history=request.max_history,
                max_attachments=request.max_attachments,
            )
            if result is None:
                raise IntakeNotFoundError("Intake source revision was not found.")
            tx.record(
                entity_type="intake_source",
                entity_id=request.source_id,
                action="evidence_read",
                before=None,
                after={"sourceId": request.source_id, "revision": request.revision_id},
                reason=request.reason,
                correlation_id=request.correlation_id,
                actor_kind=request.actor_kind,
                actor_reference=request.actor_reference,
            )
            return result

        return self.unit_of_work.write(operation)

    def list(self, **inputs: Unpack[SourceFilters]) -> tuple[list[dict[str, object]], str | None]:
        validate_keywords(SourceFilters, inputs)
        limit = inputs.get("limit", 50)
        cursor = inputs.get("cursor", None)
        source_kind = inputs.get("source_kind", None)
        technical_status = inputs.get("technical_status", None)
        attention_status = inputs.get("attention_status", None)
        channel = inputs.get("channel", None)
        origin_system = inputs.get("origin_system", None)
        account_identity_state = inputs.get("account_identity_state", None)
        received_from = inputs.get("received_from", None)
        received_to = inputs.get("received_to", None)
        has_duplicate = inputs.get("has_duplicate", None)
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise IntakeError("limit must be between 1 and 200.")
        if account_identity_state is not None and account_identity_state not in IDENTITY_STATES:
            raise IntakeError("account identity state is invalid.")

        def operation(tx):
            rows, next_value = tx.list_projections(
                limit=limit,
                cursor=cursor,
                source_kind=source_kind,
                technical_status=technical_status,
                attention_status=attention_status,
                channel=channel,
                origin_system=origin_system,
                account_identity_state=account_identity_state,
                received_from=received_from,
                received_to=received_to,
                has_duplicate=has_duplicate,
            )
            return rows, None if next_value is None else f"{next_value[0]}|{next_value[1]}"

        return self.unit_of_work.read(operation)

    def correct(
        self,
        source_id: str,
        envelope: EvidenceEnvelope,
        reason: str,
        idempotency_key: str,
        **inputs: Unpack[CorrectInputs],
    ) -> dict[str, object]:
        validate_keywords(CorrectInputs, inputs)
        expected_source_revision = inputs["expected_source_revision"]
        expected_evidence_revision_id = inputs["expected_evidence_revision_id"]
        uuid(source_id, "sourceId")
        uuid(idempotency_key, "idempotencyKey")
        source_revision(expected_source_revision)
        uuid(expected_evidence_revision_id, "expectedEvidenceRevisionId")
        reason = bounded(reason, "correctionReason", 1000, required=True)

        def operation(tx):
            source = tx.source(source_id)
            if source is None:
                raise IntakeNotFoundError("Intake source was not found.")
            old = tx.revision(expected_evidence_revision_id)
            if old is None or old["source_id"] != source_id:
                raise IntakeConflictError(
                    "Evidence revision does not belong to the source.", "intake_revision_conflict"
                )
            old_envelope = json.loads(old["envelope_json"])
            if any(
                getattr(envelope, field) != old_envelope.get(key)
                for field, key in (
                    ("source_kind", "sourceKind"),
                    ("channel", "channel"),
                    ("provider", "provider"),
                    ("conversation_ref", "conversationRef"),
                    ("external_source_id", "externalSourceId"),
                )
            ):
                raise IntakeConflictError(
                    "Source identity or attachment membership requires source supersession.",
                    "intake_supersession_required",
                )
            payload = envelope.canonical(tuple(old_envelope["attachments"]))
            request_payload = correction_request(
                source_id, payload, reason, expected_source_revision, expected_evidence_revision_id
            )
            request = fingerprint(request_payload)
            prior = tx.operation(idempotency_key)
            if prior:
                if prior["request_fingerprint"] != request:
                    raise IntakeConflictError(
                        "Idempotency key was reused with different input.",
                        "intake_idempotency_conflict",
                    )
                if prior["operation_type"] != "correct" or prior["result_json"] is None:
                    raise IntakeConflictError(
                        "Idempotency key is not a correction.", "intake_idempotency_conflict"
                    )
                return self._audited_result(tx, prior)
            _check_revision(source, expected_source_revision, expected_evidence_revision_id)
            if source["technical_status"] == "superseded":
                raise IntakeConflictError("Superseded source cannot be corrected.")
            now = utc_now()
            revision_id = str(uuid4())
            correlation_id = str(uuid4())
            revision = {
                "id": revision_id,
                "source_id": source_id,
                "revision_number": old["revision_number"] + 1,
                "envelope_schema_version": 1,
                "revision_kind": "transcript_revision"
                if source["source_kind"] == "voice_transcript"
                else "operator_correction",
                "envelope_json": canonical_json(payload),
                "content_fingerprint": fingerprint(payload),
                "correction_reason": reason,
                "actor_kind": "local_operator",
                "actor_reference": None,
                "created_at": now,
                "supersedes_revision_id": old["id"],
                "superseded_by_revision_id": None,
            }
            tx.insert_revision(revision)
            tx.update_source(
                source_id,
                {
                    "current_revision_id": revision_id,
                    "updated_at": now,
                    "source_revision": source["source_revision"] + 1,
                },
            )
            tx.replace_revision(old["id"], {"superseded_by_revision_id": revision_id})
            tx.copy_attachments(old["id"], revision_id)
            self._candidate(tx, source_id, revision["content_fingerprint"], now, correlation_id)
            operation = {
                "id": str(uuid4()),
                "operation_type": "correct",
                "idempotency_key": idempotency_key,
                "request_fingerprint": request,
                "request_payload_json": canonical_json(request_payload),
                "source_id": source_id,
                "result_revision_id": revision_id,
                "outcome": "succeeded",
                "error_code": None,
                "correlation_id": correlation_id,
                "actor_kind": "local_operator",
                "actor_reference": None,
                "created_at": now,
            }
            result = tx.detail_projection(source_id, pending_operation=operation)
            if result is None:
                raise IntakeNotFoundError("Intake source was not found.")
            result["operationId"] = operation["id"]
            operation["result_json"] = canonical_json(result)
            tx.insert_operation(operation)
            tx.record(
                entity_type="intake_source",
                entity_id=source_id,
                action="corrected",
                before={"revision": old["id"]},
                after={"revision": revision_id},
                reason="intake_corrected",
                correlation_id=correlation_id,
            )
            tx.record(
                entity_type="intake_evidence_revision",
                entity_id=revision_id,
                action="created",
                before=None,
                after={
                    "sourceId": source_id,
                    "revisionNumber": revision["revision_number"],
                    "contentFingerprint": revision["content_fingerprint"],
                },
                reason="intake_revision_corrected",
                correlation_id=correlation_id,
            )
            return result

        return self.unit_of_work.write(operation)

    def attention(self, source_id: str, **inputs: Unpack[AttentionInputs]) -> dict[str, object]:
        validate_keywords(AttentionInputs, inputs)
        target = inputs["target"]
        reason = inputs["reason"]
        idempotency_key = inputs["idempotency_key"]
        expected_revision = inputs["expected_revision"]
        expected_source_revision = inputs["expected_source_revision"]
        expected_status = inputs["expected_status"]
        transition = AttentionTransition(
            source_id=source_id,
            target=target,
            reason=reason,
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            expected_source_revision=expected_source_revision,
            expected_status=expected_status,
            correlation_id=str(uuid4()),
        )

        def operation(tx):
            return self.attention_operations.transition_attention(tx.file_connection(), transition)

        return self.unit_of_work.write(operation)

    def set_integrity(
        self, source_id: str, *, available: bool, reason: str, idempotency_key: str
    ) -> dict[str, object]:
        """Synchronous FILE-001 consequence: evidence failures never masquerade as attention decisions."""
        uuid(source_id, "sourceId")
        uuid(idempotency_key, "idempotencyKey")
        code = failure_code(reason)

        def operation(tx):
            source = tx.source(source_id)
            if source is None:
                raise IntakeNotFoundError("Intake source was not found.")
            target = "ready" if available else "failed"
            request_payload = {"integrity": source_id, "target": target, "reason": code}
            request = fingerprint(request_payload)
            prior = tx.operation(idempotency_key)
            if prior:
                if prior["request_fingerprint"] != request:
                    raise IntakeConflictError(
                        "Idempotency key was reused with different input.",
                        "intake_idempotency_conflict",
                    )
                return self._view(tx, source_id)
            if source["technical_status"] == "superseded":
                raise IntakeConflictError(
                    "Superseded source cannot change integrity.", "intake_lifecycle_conflict"
                )
            if source["technical_status"] == target:
                raise IntakeConflictError(
                    "Technical status is unchanged.", "intake_lifecycle_conflict"
                )
            now = utc_now()
            correlation_id = str(uuid4())
            tx.update_source(
                source_id,
                {
                    "technical_status": target,
                    "failure_code": None if available else code,
                    "updated_at": now,
                    "source_revision": source["source_revision"] + 1,
                },
            )
            tx.insert_operation(
                {
                    "id": str(uuid4()),
                    "operation_type": "integrity_restored" if available else "integrity_failed",
                    "idempotency_key": idempotency_key,
                    "request_fingerprint": request,
                    "request_payload_json": canonical_json(request_payload),
                    "source_id": source_id,
                    "result_revision_id": source["current_revision_id"],
                    "result_json": None,
                    "outcome": "succeeded",
                    "error_code": None,
                    "correlation_id": correlation_id,
                    "actor_kind": "system",
                    "actor_reference": None,
                    "created_at": now,
                }
            )
            tx.record(
                entity_type="intake_source",
                entity_id=source_id,
                action="integrity_restored" if available else "integrity_failed",
                before={"technicalStatus": source["technical_status"]},
                after={"technicalStatus": target, "failureCode": None if available else code},
                reason="intake_integrity_transition",
                correlation_id=correlation_id,
                actor_kind="system",
            )
            return self._view(tx, source_id)

        return self.unit_of_work.write(operation)

    def _candidate(
        self, tx, source_id: str, content_fingerprint: str, now: str, correlation_id: str
    ) -> None:
        row = tx.duplicate_source(content_fingerprint, source_id)
        if row:
            left, right = sorted((source_id, row))
            if tx.candidate_exists(left, right):
                return
            candidate_id = str(uuid4())
            tx.insert_candidate(
                {
                    "id": candidate_id,
                    "source_id": left,
                    "candidate_source_id": right,
                    "reason": "content_fingerprint",
                    "confidence_label": "high",
                    "confidence_provenance": "exact_canonical_evidence",
                    "disposition": "unreviewed",
                    "decided_at": None,
                    "decision_reason": None,
                    "created_at": now,
                }
            )
            tx.record(
                entity_type="intake_source_duplicate_candidate",
                entity_id=candidate_id,
                action="created",
                before=None,
                after={
                    "sourceId": left,
                    "candidateSourceId": right,
                    "introducedSourceId": source_id,
                    "reason": "content_fingerprint",
                    "disposition": "unreviewed",
                },
                reason="intake_duplicate_candidate_detected",
                correlation_id=correlation_id,
            )

    def _view(self, tx, source_id: str, detail: bool = False) -> dict[str, object]:
        source = tx.source(source_id)
        if source is None:
            raise IntakeNotFoundError("Intake source was not found.")
        projection = tx.source_projection(source_id)
        if not detail:
            return projection
        result = tx.detail_projection(source_id)
        if result is None:
            raise IntakeNotFoundError("Intake source was not found.")
        return result

    @staticmethod
    def _safe_source(source: dict[str, object]) -> dict[str, object]:
        return {
            "id": source["id"],
            "sourceKind": source["source_kind"],
            "technicalStatus": source["technical_status"],
            "attentionStatus": source["attention_status"],
            "receivedAtUtc": source["received_at_utc"],
        }

    @staticmethod
    def _validate_superseding_identity(
        command: IntakeAdmissionCommand,
        context: IntakeAdmissionContext,
        previous: dict[str, object],
    ) -> None:
        """A trusted external identity belongs to its lineage, not one row."""
        trusted = {"transport_verified", "operator_confirmed"}
        prior_trusted = previous["account_identity_state"] in trusted
        next_trusted = context.account_identity_state in trusted
        if prior_trusted != next_trusted:
            raise IntakeConflictError(
                "Trusted source identity must be retained by its replacement.",
                "intake_exact_identity_conflict",
            )
        if prior_trusted and (
            previous["origin_system"] != command.origin_system
            or previous["account_scope_hash"] != context.account_scope_hash
            or previous["source_kind"] != command.envelope.source_kind
            or previous["external_source_id"] != command.envelope.external_source_id
        ):
            raise IntakeConflictError(
                "Trusted source identity must be retained by its replacement.",
                "intake_exact_identity_conflict",
            )


class TrustedIntakeAdmission:
    """Bootstrap-composed internal admission port for authenticated transports."""

    def __init__(self, service: IntakeService) -> None:
        self._service = service

    def admit(
        self, command: IntakeAdmissionCommand, context: IntakeAdmissionContext
    ) -> dict[str, object]:
        if context.submitter_kind == "local_operator":
            raise IntakeError("Trusted admission requires a connected submitter.")
        return self._service._admit(command, context)


def _audit_actor(context: IntakeAdmissionContext) -> tuple[str, str | None]:
    return {
        "local_operator": ("local_operator", None),
        "assistant_connection": ("ai_assistant", context.submitter_reference),
        "voice_workflow": ("connector", context.submitter_reference),
    }[context.submitter_kind]


def _operation_result(value: object) -> dict[str, object]:
    try:
        result = json.loads(str(value))
    except json.JSONDecodeError as error:
        raise IntakeConflictError(
            "Command replay result is unavailable.", "intake_lifecycle_conflict"
        ) from error
    if not isinstance(result, dict):
        raise IntakeConflictError(
            "Correction replay result is unavailable.", "intake_lifecycle_conflict"
        )
    return result


def _digest(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _check_revision(
    source, expected_source_revision: int, expected_evidence_revision_id: str
) -> None:
    if (
        source["source_revision"] != expected_source_revision
        or source["current_revision_id"] != expected_evidence_revision_id
    ):
        raise IntakeRevisionConflictError(source)


def _preflight_admission(command, context):
    # This is only a bounded preflight.  The immutable manifest below is
    # built from FILE-001's verified StoredFile values, never this read.
    attachment_sizes = tuple(item.source.stat().st_size for item in command.attachments)
    if any(size > MAX_ATTACHMENT_BYTES for size in attachment_sizes):
        raise IntakePayloadTooLargeError("An attachment exceeds the 50 MiB limit.")
    if sum(attachment_sizes) > MAX_ATTACHMENT_AGGREGATE_BYTES:
        raise IntakePayloadTooLargeError("Attachment aggregate exceeds the 100 MiB limit.")
    preflight_hashes = tuple(_digest(item.source) for item in command.attachments)
    if len(set(preflight_hashes)) != len(preflight_hashes):
        raise IntakeError("Duplicate attachment content is not allowed.")
    provisional = command.envelope.canonical(
        tuple(
            {"role": item.role, "contentSha256": digest}
            for item, digest in zip(command.attachments, preflight_hashes)
        )
    )
    provisional_request = _admission_request(command, context, provisional)
    request_fingerprint = fingerprint(provisional_request)
    return preflight_hashes, provisional, provisional_request, request_fingerprint


def _trusted_source_matches(tx, command, context, provisional):
    exact = None
    exact_evidence = None
    if (
        context.account_scope_hash
        and context.account_identity_state in {"transport_verified", "operator_confirmed"}
        and command.envelope.external_source_id
    ):
        exact = tx.exact_source(
            command.origin_system,
            context.account_scope_hash,
            command.envelope.source_kind,
            command.envelope.external_source_id,
        )
        if exact is not None:
            exact_evidence = tx.exact_source_for_evidence(
                exact["id"],
                (
                    command.origin_system,
                    context.account_scope_hash,
                    command.envelope.source_kind,
                    command.envelope.external_source_id,
                ),
                fingerprint(provisional),
            )
    return exact, exact_evidence


def _match_admission(tx, exact, provisional, exact_evidence):
    existing = tx.revision(exact["current_revision_id"])
    matched = (
        exact
        if existing is not None and existing["content_fingerprint"] == fingerprint(provisional)
        else exact_evidence
    )
    if matched is None:
        raise IntakeConflictError(
            "Trusted external source identity conflicts with retained evidence.",
            "intake_exact_identity_conflict",
        )
    return matched


def _stage_attachments(command, batch, source_id, correlation_id):
    links = []
    if command.attachments and batch is None:
        raise IntakeError("Attachment store is unavailable.")
    for item in command.attachments:
        stored = batch.add(
            item.source,
            item.original_name,
            item.media_type,
            entity_type="intake_source",
            entity_id=source_id,
            purpose=item.role,
            correlation_id=correlation_id,
            owning_workflow=True,
        )
        links.append((stored, item.role))
    attachment_manifest = tuple(
        {"role": role, "contentSha256": stored.content_sha256} for stored, role in links
    )
    if len({entry["contentSha256"] for entry in attachment_manifest}) != len(attachment_manifest):
        raise IntakeError("Duplicate attachment content is not allowed.")
    envelope = command.envelope.canonical(attachment_manifest)
    return links, envelope


def _admission_records(command, context, envelope, identities, now):
    source_id, revision_id = identities
    source = {
        "id": source_id,
        "source_revision": 1,
        "source_kind": command.envelope.source_kind,
        "channel": command.envelope.channel,
        "origin_system": command.origin_system,
        "external_source_id": command.envelope.external_source_id,
        "conversation_ref": command.envelope.conversation_ref,
        "account_scope_hash": context.account_scope_hash,
        "account_identity_state": context.account_identity_state,
        "account_display_hint": context.account_display_hint,
        "submitter_kind": context.submitter_kind,
        "submitter_reference": context.submitter_reference,
        "occurred_at_utc": command.envelope.occurred_at_utc,
        "received_at_utc": now,
        "technical_status": "ready",
        "attention_status": "unprocessed",
        "current_revision_id": revision_id,
        "supersedes_source_id": command.supersedes_source_id,
        "superseded_by_source_id": None,
        "failure_code": None,
        "created_at": now,
        "updated_at": now,
    }
    revision = {
        "id": revision_id,
        "source_id": source_id,
        "revision_number": 1,
        "envelope_schema_version": 1,
        "revision_kind": "submitted",
        "envelope_json": canonical_json(envelope),
        "content_fingerprint": fingerprint(envelope),
        "correction_reason": None,
        "actor_kind": context.submitter_kind,
        "actor_reference": context.submitter_reference,
        "created_at": now,
        "supersedes_revision_id": None,
        "superseded_by_revision_id": None,
    }
    return source, revision


def _persist_source(tx, previous, source, revision, links):
    source_id = source["id"]
    revision_id = revision["id"]
    now = source["created_at"]
    if source["supersedes_source_id"] is not None:
        tx.update_source(
            source["supersedes_source_id"],
            {
                "technical_status": "superseded",
                "superseded_by_source_id": source_id,
                "updated_at": now,
                "source_revision": previous["source_revision"] + 1,
            },
        )
    tx.insert_source(source)
    tx.insert_revision(revision)
    for order, (stored, role) in enumerate(links):
        link_id = next(link["id"] for link in stored.links if link["entityId"] == source_id)
        tx.insert_attachment(
            {
                "revision_id": revision_id,
                "file_link_id": link_id,
                "attachment_role": role,
                "display_order": order,
            }
        )


def _commit_admission(unit_of_work, operation, prepared, sources, correlation_id):
    try:
        if prepared is not None:
            prepared.reserve(sources, correlation_id)
        result, batch = unit_of_work.write(operation)
        if prepared is not None and batch is None:
            prepared.rollback()
    except BaseException as error:
        batch = prepared
        if batch is not None:
            try:
                batch.rollback(error)
            finally:
                # The immediate transaction has exited, so this
                # independent FILE-001 attention write cannot contend
                # with its writer lock, including when cleanup fails.
                batch.persist_cleanup_attention()
        raise
    if batch is not None:
        batch.commit()
    return result


class SourceFilters(TypedDict, total=False):
    limit: int
    cursor: tuple[str, str] | None
    source_kind: str | None
    technical_status: str | None
    attention_status: str | None
    channel: str | None
    origin_system: str | None
    account_identity_state: str | None
    received_from: str | None
    received_to: str | None
    has_duplicate: bool | None


class CorrectInputs(TypedDict):
    expected_source_revision: int
    expected_evidence_revision_id: str


class AttentionInputs(TypedDict):
    target: str
    reason: str
    idempotency_key: str
    expected_revision: str
    expected_source_revision: int
    expected_status: str


def _replay_admission(tx, key, request_fingerprint):
    prior = tx.operation(key)
    if prior is None:
        return None
    if prior["request_fingerprint"] != request_fingerprint:
        raise IntakeConflictError(
            "Idempotency key was reused with different input.",
            "intake_idempotency_conflict",
        )
    return _operation_result(prior["result_json"])

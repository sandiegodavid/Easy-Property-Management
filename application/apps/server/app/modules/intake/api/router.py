"""Operator-only API for retained Intake evidence."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StrictInt,
    ValidationError,
    model_validator,
)

from app.modules.files.application.errors import PublicationCleanupIncomplete
from app.modules.intake.api.responses import (
    CommandReceiptResponse,
    ConflictResponse,
    CorrectionResponse,
    EvidenceDetailResponse,
    SourceDetailResponse,
    SourceMutationResponse,
    SourcePageResponse,
)
from app.modules.intake.application.ports import IntakeEvidenceDetailRequest
from app.modules.intake.application.service import (
    MAX_ATTACHMENT_AGGREGATE_BYTES,
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENT_COUNT,
    AttachmentInput,
    IntakeAdmissionCommand,
    IntakeService,
)
from app.modules.intake.domain.models import (
    EvidenceEnvelope,
    IntakeConflictError,
    IntakeError,
    IntakeNotFoundError,
    IntakePayloadTooLargeError,
    IntakeRevisionConflictError,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.platform.api_errors import (
    api_problem,
    domain_problem,
    validation_problem,
    workspace_unavailable,
)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Participant(Contract):
    role: str = Field(min_length=1, max_length=500)
    display: str | None = Field(default=None, max_length=500)
    address: str | None = Field(default=None, max_length=500)


class SourceInput(Contract):
    sourceKind: Literal[
        "email_message", "sms_message", "chat_message", "operator_note", "voice_transcript"
    ]
    channel: Literal["email", "sms", "chat", "internal", "voice"]
    body: str = Field(min_length=1)
    occurredAtUtc: AwareDatetime
    subject: str | None = Field(default=None, max_length=500)
    participants: list[Participant] = Field(default_factory=list, max_length=50)
    provider: str | None = Field(default=None, max_length=500)
    conversationRef: str | None = Field(default=None, max_length=500)
    externalSourceId: str | None = Field(default=None, max_length=500)
    originSystem: str = Field(min_length=1, max_length=500)
    idempotencyKey: UUID
    _occurred_at_context: str = PrivateAttr()

    @model_validator(mode="wrap")
    @classmethod
    def preserve_occurrence_context(cls, value, handler):
        result = handler(value)
        if isinstance(value, dict):
            reported = value.get("occurredAtUtc")
            result._occurred_at_context = (
                reported if isinstance(reported, str) else result.occurredAtUtc.isoformat()
            )
        return result


class CorrectInput(SourceInput):
    correctionReason: str = Field(min_length=1, max_length=1000)
    expectedSourceRevision: StrictInt = Field(ge=1)
    expectedEvidenceRevisionId: UUID


class SupersedeInput(SourceInput):
    expectedSourceRevision: StrictInt = Field(ge=1)
    expectedEvidenceRevisionId: UUID


class AttentionInput(Contract):
    reason: str = Field(min_length=1, max_length=1000)
    idempotencyKey: UUID
    expectedRevision: UUID
    expectedSourceRevision: StrictInt = Field(ge=1)
    expectedStatus: Literal["unprocessed", "in_review", "resolved", "dismissed"]


def build_router(service: IntakeService, runtime: WorkspaceRuntime) -> APIRouter:
    router = APIRouter(
        prefix="/api/intake/sources",
        tags=["intake"],
        responses={409: {"model": ConflictResponse}},
    )

    def ready():
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    _register_admission(router, service, ready)
    _register_import(router, service, ready)
    _register_directory(router, service, ready)
    _register_lifecycle(router, service, ready)
    return router


def _intake_http_error(error: PublicationCleanupIncomplete | IntakeError) -> HTTPException:
    if isinstance(error, PublicationCleanupIncomplete):
        # FILE-001 deliberately keeps provider locations and cleanup failures
        # private. If attention persistence also failed, this response is the
        # operator's immediate repair signal.
        return api_problem(
            503,
            error.code,
            str(error),
            repairRequired=True,
            attentionRecorded=error.attention_recording_failure is None,
        )
    if isinstance(error, IntakeRevisionConflictError):
        return domain_problem(
            error,
            status_code=409,
            currentRevision=error.current_revision,
            currentEvidenceRevisionId=error.current_evidence_revision_id,
            currentAttentionStatus=error.current_attention_status,
        )
    status_code = (
        413
        if isinstance(error, IntakePayloadTooLargeError)
        else 404
        if isinstance(error, IntakeNotFoundError)
        else 409
        if isinstance(error, IntakeConflictError)
        else 422
    )
    return domain_problem(error, status_code=status_code)


def _call(op):
    try:
        return op()
    except (PublicationCleanupIncomplete, IntakeError) as error:
        raise _intake_http_error(error) from error


def _command(data: SourceInput):
    envelope = EvidenceEnvelope(
        data.sourceKind,
        data.channel,
        data.body,
        data.occurredAtUtc.isoformat(),
        data.subject,
        tuple(x.model_dump(exclude_none=True) for x in data.participants),
        data.provider,
        data.conversationRef,
        data.externalSourceId,
        occurred_at_context=data._occurred_at_context,
    )
    return IntakeAdmissionCommand(envelope, data.originSystem, str(data.idempotencyKey))


def _register_admission(router, service, ready):
    @router.post(
        "",
        dependencies=[Depends(ready)],
        operation_id="admitIntakeSource",
        response_model=SourceMutationResponse,
    )
    def admit(payload: SourceInput):
        return _call(lambda: service.admit(_command(payload)))


def _register_import(router, service, ready):
    @router.post(
        "/import",
        dependencies=[Depends(ready)],
        operation_id="importIntakeSource",
        response_model=SourceMutationResponse,
    )
    def import_source(
        metadata: str = Form(...),
        attachmentRoles: str | None = Form(default=None),
        files: list[UploadFile] = File(default=[]),
    ):
        try:
            data = SourceInput.model_validate(json.loads(metadata))
        except ValidationError as error:
            raise validation_problem(error) from error
        except Exception as error:
            raise api_problem(422, "intake_validation", "Import metadata is invalid.") from error
        if len(files) > MAX_ATTACHMENT_COUNT:
            raise _intake_http_error(
                IntakePayloadTooLargeError("Attachment count exceeds the 20-file limit.")
            )
        try:
            roles = (
                json.loads(attachmentRoles)
                if attachmentRoles is not None
                else ["source_attachment"] * len(files)
            )
            if (
                not isinstance(roles, list)
                or len(roles) != len(files)
                or any(role not in {"source_attachment", "raw_source"} for role in roles)
            ):
                raise ValueError
        except TypeError, ValueError, json.JSONDecodeError:
            raise api_problem(422, "intake_validation", "Attachment roles are invalid.")
        with TemporaryDirectory(prefix="intake-import-") as temporary:
            attachments = _copy_attachments(files, roles, temporary)

            def admit_import():
                base = _command(data)
                payload = IntakeAdmissionCommand(
                    base.envelope,
                    base.origin_system,
                    base.idempotency_key,
                    tuple(attachments),
                )
                return service.admit(payload)

            return _call(admit_import)


def _register_directory(router, service, ready):
    @router.get(
        "",
        dependencies=[Depends(ready)],
        operation_id="listIntakeSources",
        response_model=SourcePageResponse,
    )
    def list_sources(
        page=Depends(_page_filters),
        origin=Depends(_origin_filters),
        received=Depends(_received_filters),
    ):
        limit, cursor, sourceKind, technicalStatus, attentionStatus = page
        channel, originSystem, accountIdentityState = origin
        receivedFrom, receivedTo, hasDuplicate = received
        parsed = None
        if cursor:
            try:
                parsed = tuple(cursor.split("|", 1))
                assert len(parsed) == 2
            except AssertionError, ValueError:
                raise api_problem(422, "intake_validation", "cursor is invalid.")
        items, next_cursor = _call(
            lambda: service.list(
                limit=limit,
                cursor=parsed,
                source_kind=sourceKind,
                technical_status=technicalStatus,
                attention_status=attentionStatus,
                channel=channel,
                origin_system=originSystem,
                account_identity_state=accountIdentityState,
                received_from=None if receivedFrom is None else receivedFrom.isoformat(),
                received_to=None if receivedTo is None else receivedTo.isoformat(),
                has_duplicate=hasDuplicate,
            )
        )
        return {"items": items, "nextCursor": next_cursor}

    @router.get(
        "/operations/by-key/{idempotency_key}",
        dependencies=[Depends(ready)],
        operation_id="getIntakeCommandReceiptByKey",
        response_model=CommandReceiptResponse,
    )
    def receipt_by_key(idempotency_key: UUID):
        return _call(lambda: service.receipt_by_key(str(idempotency_key)))

    @router.get(
        "/{source_id}",
        dependencies=[Depends(ready)],
        operation_id="getIntakeSource",
        response_model=SourceDetailResponse,
    )
    def get(source_id: UUID):
        return _call(lambda: service.get(str(source_id)))

    @router.get(
        "/{source_id}/revisions/{revision_id}",
        dependencies=[Depends(ready)],
        operation_id="getIntakeEvidenceRevision",
        response_model=EvidenceDetailResponse,
    )
    def evidence_revision(source_id: UUID, revision_id: UUID):
        return _call(
            lambda: service.evidence_detail(
                IntakeEvidenceDetailRequest(
                    source_id=str(source_id),
                    revision_id=str(revision_id),
                    actor_kind="local_operator",
                    actor_reference=None,
                    reason="intake_revision_read",
                    correlation_id=str(uuid4()),
                )
            )
        )


def _register_lifecycle(router, service, ready):
    @router.post(
        "/{source_id}/correct",
        dependencies=[Depends(ready)],
        operation_id="correctIntakeSource",
        response_model=CorrectionResponse,
    )
    def correct(source_id: UUID, payload: CorrectInput):
        return _call(
            lambda: service.correct(
                str(source_id),
                _command(payload).envelope,
                payload.correctionReason,
                str(payload.idempotencyKey),
                expected_source_revision=payload.expectedSourceRevision,
                expected_evidence_revision_id=str(payload.expectedEvidenceRevisionId),
            )
        )

    @router.post(
        "/{source_id}/supersede",
        dependencies=[Depends(ready)],
        operation_id="supersedeIntakeSource",
        response_model=SourceMutationResponse,
    )
    def supersede(source_id: UUID, payload: SupersedeInput):
        return _call(
            lambda: service.supersede(
                str(source_id),
                _command(payload),
                expected_source_revision=payload.expectedSourceRevision,
                expected_evidence_revision_id=str(payload.expectedEvidenceRevisionId),
            )
        )

    @router.post(
        "/{source_id}/resolve",
        dependencies=[Depends(ready)],
        operation_id="resolveIntakeSource",
        response_model=SourceMutationResponse,
    )
    def resolve(source_id: UUID, payload: AttentionInput):
        return _call(
            lambda: service.attention(
                str(source_id),
                target="resolved",
                reason=payload.reason,
                idempotency_key=str(payload.idempotencyKey),
                expected_revision=str(payload.expectedRevision),
                expected_source_revision=payload.expectedSourceRevision,
                expected_status=payload.expectedStatus,
            )
        )

    @router.post(
        "/{source_id}/dismiss",
        dependencies=[Depends(ready)],
        operation_id="dismissIntakeSource",
        response_model=SourceMutationResponse,
    )
    def dismiss(source_id: UUID, payload: AttentionInput):
        return _call(
            lambda: service.attention(
                str(source_id),
                target="dismissed",
                reason=payload.reason,
                idempotency_key=str(payload.idempotencyKey),
                expected_revision=str(payload.expectedRevision),
                expected_source_revision=payload.expectedSourceRevision,
                expected_status=payload.expectedStatus,
            )
        )

    @router.post(
        "/{source_id}/reopen",
        dependencies=[Depends(ready)],
        operation_id="reopenIntakeSource",
        response_model=SourceMutationResponse,
    )
    def reopen(source_id: UUID, payload: AttentionInput):
        return _call(
            lambda: service.attention(
                str(source_id),
                target="unprocessed",
                reason=payload.reason,
                idempotency_key=str(payload.idempotencyKey),
                expected_revision=str(payload.expectedRevision),
                expected_source_revision=payload.expectedSourceRevision,
                expected_status=payload.expectedStatus,
            )
        )


def _page_filters(
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
    sourceKind: str | None = None,
    technicalStatus: str | None = None,
    attentionStatus: str | None = None,
):
    return limit, cursor, sourceKind, technicalStatus, attentionStatus


def _origin_filters(
    channel: str | None = None,
    originSystem: str | None = None,
    accountIdentityState: str | None = None,
):
    return channel, originSystem, accountIdentityState


def _received_filters(
    receivedFrom: datetime | None = None,
    receivedTo: datetime | None = None,
    hasDuplicate: bool | None = None,
):
    return receivedFrom, receivedTo, hasDuplicate


def _copy_attachments(files, roles, temporary):
    attachments = []
    total = 0
    for position, upload in enumerate(files):
        name = upload.filename or "attachment"
        destination = Path(temporary) / str(position)
        size = 0
        with destination.open("wb") as output:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                total += len(chunk)
                if size > MAX_ATTACHMENT_BYTES or total > MAX_ATTACHMENT_AGGREGATE_BYTES:
                    raise _intake_http_error(
                        IntakePayloadTooLargeError("Attachment byte limits were exceeded.")
                    )
                output.write(chunk)
        attachments.append(AttachmentInput(destination, name, upload.content_type, roles[position]))
    return attachments

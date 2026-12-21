"""INSP-001 report, acknowledgement, and comparison workflows."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, TypedDict, Unpack
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from app.modules.inspections.application.attention import inspection_attention
from app.modules.inspections.application.commands import (
    InspectionCommandReceipt,
    InspectionConflictError,
    InspectionError,
    InspectionNotFoundError,
    InspectionRevisionConflict,
    canonical_json,
    fingerprint,
    validate_command,
)
from app.modules.inspections.application.ports import (
    InspectionEvidenceStore,
    InspectionUnitOfWork,
)
from app.modules.inspections.domain.models import (
    ConditionAcknowledgment,
    ConditionArea,
    ConditionChecklistTemplate,
    ConditionChecklistTemplateItem,
    ConditionComparison,
    ConditionObservation,
    ConditionReport,
)
from app.platform.keyword_inputs import validate_keywords

REPORT_KINDS = {"pre_move_in", "post_move_out"}
STATES = {"good", "fair", "poor", "damaged", "missing", "not_tested", "not_applicable"}
CLEAN = {"clean", "needs_cleaning", "not_assessed"}
ACKS = {"acknowledged", "disputed", "declined", "not_requested", "pending"}
COMPARES = {
    "unchanged",
    "improved",
    "normal_wear",
    "possible_tenant_damage",
    "maintenance_needed",
    "not_comparable",
}


def _date(value, label):
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as error:
        raise InspectionError(f"{label} must be an ISO date.") from error


def _text(value, label, maximum=4000, required=False):
    if value is None:
        return None
    if not isinstance(value, str):
        raise InspectionError(f"{label} must be text.")
    value = " ".join(value.split())
    if required and not value:
        raise InspectionError(f"{label} is required.")
    if value and len(value) > maximum:
        raise InspectionError(f"{label} is too long.")
    return value or None


def _normalized(value, label):
    return _text(value, label, 160, True).casefold()


def _now():
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class ObservationInput:
    item_name: str
    condition_state: str
    cleanliness_state: str | None = None
    observed_on: str | None = None
    is_completed: bool = False
    notes: str | None = None
    existing_id: str | None = None
    prior_observation_id: str | None = None
    use_prior_evidence: bool = False

    def __post_init__(self):
        object.__setattr__(self, "item_name", _text(self.item_name, "Item name", 160, True))
        if self.condition_state not in STATES:
            raise InspectionError("Unsupported condition state.")
        if self.cleanliness_state is not None and self.cleanliness_state not in CLEAN:
            raise InspectionError("Unsupported cleanliness state.")
        if type(self.is_completed) is not bool:
            raise InspectionError("Completion must be a boolean.")
        object.__setattr__(self, "notes", _text(self.notes, "Observation notes"))


@dataclass(frozen=True)
class AreaInput:
    display_name: str
    observations: tuple[ObservationInput, ...]
    notes: str | None = None
    existing_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "display_name", _text(self.display_name, "Area name", 160, True))
        object.__setattr__(self, "notes", _text(self.notes, "Area notes"))
        if not isinstance(self.observations, tuple) or any(
            not isinstance(x, ObservationInput) for x in self.observations
        ):
            raise InspectionError("Area observations must be valid.")


def checklist_payload(areas):
    if areas is None:
        return None
    result = [asdict(area) for area in areas]
    for area in result:
        if area["existing_id"] is None:
            del area["existing_id"]
        for observation in area["observations"]:
            if observation["existing_id"] is None:
                del observation["existing_id"]
    return result


@dataclass(frozen=True)
class _ChecklistPlan:
    prior_areas: dict[str, ConditionArea]
    prior_items: dict[str, ConditionObservation]
    retained_areas: set[str]
    retained_items: set[str]
    planned_areas: list[ConditionArea]
    planned_items: list[ConditionObservation]


class InspectionService:
    def __init__(
        self, unit_of_work: InspectionUnitOfWork, files: InspectionEvidenceStore | None = None
    ) -> None:
        self.unit_of_work = unit_of_work
        self.files = files
        if files is not None:
            files.register_archive_handler("condition_observation", self._archive_evidence)

    def _archive_evidence(self, connection, link, correlation):
        tx = self.unit_of_work.transaction(connection)
        context = tx.observation_context(link.entity_id)
        report = tx.report(context["report_id"])

        def reset(tx):
            self._refresh_acknowledgments(tx, report, correlation, reset=True)
            self._audit(
                tx,
                "condition_observation",
                link.entity_id,
                action="evidence_archived",
                before={"linkId": link.id},
                after=None,
                correlation=correlation,
            )
            return tx.report_view(report.id)

        self._command(
            tx,
            action="report.patch",
            target_kind="report",
            target_id=report.id,
            request={"archivedEvidenceLinkId": link.id},
            expected_revision=tx.command_revision("lease", report.lease_id),
            idempotency_key=str(uuid4()),
            correlation=correlation,
            write=reset,
        )

    def recover_command(self, *, operation_id=None, idempotency_key=None):
        from uuid import UUID

        if (operation_id is None) == (idempotency_key is None):
            raise InspectionError("Supply exactly one operation ID or idempotency key.")
        value = operation_id if operation_id is not None else idempotency_key
        try:
            if str(UUID(value)) != value:
                raise ValueError
        except (ValueError, TypeError, AttributeError) as error:
            raise InspectionError("Command lookup requires a canonical UUID.") from error
        receipt = self.unit_of_work.command_lookup(
            operation_id=operation_id, idempotency_key=idempotency_key
        )
        if receipt is None:
            raise InspectionNotFoundError("Inspection command was not found.")
        return receipt.result()

    def _command(self, tx, **inputs: Unpack[CommandInputs]):
        validate_keywords(CommandInputs, inputs)
        action = inputs["action"]
        target_kind = inputs["target_kind"]
        target_id = inputs["target_id"]
        request = inputs["request"]
        expected_revision = inputs["expected_revision"]
        idempotency_key = inputs["idempotency_key"]
        correlation = inputs["correlation"]
        write = inputs["write"]
        request = {
            "targetKind": target_kind,
            "targetId": target_id,
            "expectedRevision": expected_revision,
            "payload": request,
        }
        previous = tx.command_by_key(idempotency_key)
        if previous is not None:
            return previous.replay(action, request)
        scope_kind, scope_id = target_kind, target_id
        if target_kind == "report":
            report = tx.report(target_id)
            if report is None:
                raise InspectionNotFoundError("Condition report was not found.")
            scope_kind, scope_id = "lease", report.lease_id
            self._require_live_lease(tx, scope_id)
        elif target_kind == "observation":
            observation = tx.observation_context(target_id)
            if observation is None:
                raise InspectionNotFoundError("Condition observation was not found.")
            scope_kind, scope_id = "lease", observation["lease_id"]
            self._require_live_lease(tx, scope_id)
        current = 0 if scope_id is None else tx.command_revision(scope_kind, scope_id)
        if expected_revision != current:
            snapshot = {"revision": current, "scopeKind": scope_kind, "scopeId": scope_id}
            if target_kind == "report":
                snapshot["report"] = tx.report_view(target_id)
            elif target_kind == "template" and target_id is not None:
                snapshot["template"] = tx.template_view(target_id)
            raise InspectionRevisionConflict(snapshot)
        value = write(tx)
        if scope_id is None:
            scope_id = value["id"]
        revision, operation_id = current + 1, str(uuid4())
        result = dict(value) if isinstance(value, dict) else {"comparisons": value}
        result.update(revision=revision, operationId=operation_id)
        receipt = InspectionCommandReceipt(
            id=operation_id,
            idempotency_key=idempotency_key,
            action=action,
            request_json=canonical_json(request),
            request_fingerprint=fingerprint(action, request),
            lease_id=scope_id if scope_kind == "lease" else None,
            template_id=scope_id if scope_kind == "template" else None,
            revision=revision,
            result_json=canonical_json(result),
            correlation_id=correlation,
            created_at=_now(),
        )
        tx.insert_command(receipt)
        self._audit(
            tx,
            "inspection_command_operation",
            operation_id,
            action="recorded",
            before=None,
            after=receipt.__dict__,
            correlation=correlation,
        )
        return result

    def _write_command(self, write, **command):
        validate_command(command["expected_revision"], command["idempotency_key"])
        return self.unit_of_work.write(lambda tx: self._command(tx, write=write, **command))

    def get(self, report_id):
        value = self.unit_of_work.report_view(report_id)
        if value is None:
            raise InspectionNotFoundError("Condition report was not found.")
        return value

    def work_page(self, *, property_id, space_id, cursor, limit):
        return self.unit_of_work.work_page(
            property_id=property_id, space_id=space_id, cursor=cursor, limit=limit, as_of=_now()
        )

    def evidence_choices(self, lease_id, kind, *, include_historical, cursor, limit):
        if not self.unit_of_work.lease_exists(lease_id):
            raise InspectionNotFoundError("Lease was not found.")
        key = None
        if cursor:
            try:
                on, record_id = cursor.split("|")
                key = (date.fromisoformat(on).isoformat(), str(UUID(record_id)))
            except ValueError as error:
                raise InspectionError("Evidence continuation is invalid.") from error
        rows = self.unit_of_work.read(
            lambda tx: tx.evidence_choices(lease_id, kind, include_historical, key, limit + 1)
        )
        items = rows[:limit]
        return {
            "items": [dict(row) for row in items],
            "nextCursor": f"{items[-1]['on']}|{items[-1]['id']}" if len(rows) > limit else None,
        }

    def finalization_readiness(self, report_id):
        def read(tx):
            report = tx.report(report_id)
            if report is None:
                raise InspectionNotFoundError("Condition report was not found.")
            return self._finalization_facts(tx, report)

        return self.unit_of_work.read(read)

    def _finalization_facts(self, tx, report):
        lease = tx.lease(report.lease_id)
        move_in = report.report_kind == "pre_move_in"
        boundary = lease["occupancy_starts_on" if move_in else "actual_move_out_on"]
        observations = [item for area in tx.areas(report.id) for item in tx.observations(area.id)]
        zone = tx.space_time_zone(report.space_id)
        today = (
            datetime.fromisoformat(_now())
            .astimezone(ZoneInfo(zone) if zone else UTC)
            .date()
            .isoformat()
        )
        active = {
            participant["id"]
            for participant in tx.participants(report.lease_id)
            if participant["starts_on"] <= report.walkthrough_on
            and (participant["ends_on"] is None or participant["ends_on"] > report.walkthrough_on)
        }
        decisions = {
            item.lease_participant_id
            for item in tx.acknowledgments(report.id)
            if item.status != "pending"
        }
        siblings = tx.reports(report.lease_id)
        conflicting = any(
            item.report_kind == report.report_kind
            and item.status == "finalized"
            and item.id != report.supersedes_report_id
            for item in siblings
        )
        return {
            "boundaryOn": boundary,
            "moveOutMissing": not move_in and boundary is None,
            "timingReasonRequired": bool(
                boundary
                and (
                    report.walkthrough_on > boundary
                    if move_in
                    else report.walkthrough_on < boundary
                )
            ),
            "hasObservations": bool(observations),
            "walkthroughInFuture": report.walkthrough_on > today,
            "futureObservationIds": [item.id for item in observations if item.observed_on > today],
            "incompleteObservationIds": [item.id for item in observations if not item.is_completed],
            "pendingParticipantIds": sorted(active - decisions),
            "activeParticipantIds": sorted(active),
            "recordedParticipantIds": sorted(active & decisions),
            "participantScopeChanged": bool(decisions - active),
            "conflictingFinalizedReport": conflicting,
            "draft": report.status == "draft",
            "leaseVoided": lease["status"] == "void",
        }

    def report_for_observation(self, observation_id):
        value = self.unit_of_work.observation_report_view(observation_id)
        if value is None:
            raise InspectionNotFoundError("Condition observation was not found.")
        return value

    def list_for_lease(self, lease_id):
        lease = self.unit_of_work.lease_summary(lease_id)
        if lease is None:
            raise InspectionNotFoundError("Lease was not found.")
        reports = self.unit_of_work.report_views(lease_id)
        current = {(item["reportKind"], item["status"]) for item in reports}
        tz = ZoneInfo(lease["time_zone"]) if lease.get("time_zone") else UTC
        today = datetime.now(tz).date().isoformat()
        return {
            "reports": reports,
            "revision": self.unit_of_work.command_revision("lease", lease_id),
            "attention": inspection_attention(
                lease_status=lease["status"],
                occupancy_starts_on=lease["occupancy_starts_on"],
                actual_move_out_on=lease["actual_move_out_on"],
                finalized_report_kinds={kind for kind, status in current if status == "finalized"},
                effective_on=today,
            ),
        }

    def attention_for_lease(self, lease_id):
        return self.list_for_lease(lease_id)["attention"]

    def list_templates(self, *, include_archived=False):
        return self.unit_of_work.template_views(include_archived=include_archived)

    def create_template(
        self,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[CreateTemplateInputs],
    ):
        validate_keywords(CreateTemplateInputs, inputs)
        display_name = inputs["display_name"]
        applicability = inputs.get("applicability", "any")
        notes = inputs.get("notes", None)
        areas = inputs.get("areas", ())
        name = _text(display_name, "Template name", 160, True)
        if applicability not in {"residential", "office", "any"}:
            raise InspectionError("Unsupported checklist applicability.")
        if not isinstance(areas, tuple) or any(not isinstance(x, AreaInput) for x in areas):
            raise InspectionError("Areas must be valid.")
        correlation = str(uuid4())

        def write(tx):
            if tx.template_name_exists(name.casefold()):
                raise InspectionConflictError("A checklist template already uses this name.")
            now = _now()
            template = ConditionChecklistTemplate(
                str(uuid4()),
                name,
                name.casefold(),
                applicability,
                _text(notes, "Template notes"),
                None,
                now,
                now,
            )
            tx.insert_template(template)
            self._audit(
                tx,
                "condition_checklist_template",
                template.id,
                action="created",
                before=None,
                after=template.to_dict(),
                correlation=correlation,
            )
            position = 0
            seen = set()
            for area in areas:
                area_name = _normalized(area.display_name, "Area name")
                for observation in area.observations:
                    key = (area_name, _normalized(observation.item_name, "Item name"))
                    if key in seen:
                        raise InspectionError("Template items must be unique.")
                    seen.add(key)
                    item = ConditionChecklistTemplateItem(
                        str(uuid4()),
                        template.id,
                        area.display_name,
                        area_name,
                        observation.item_name,
                        key[1],
                        position,
                        now,
                    )
                    position += 1
                    tx.insert_template_item(item)
                    self._audit(
                        tx,
                        "condition_checklist_template_item",
                        item.id,
                        action="created",
                        before=None,
                        after=item.to_dict(),
                        correlation=correlation,
                    )
            return tx.template_view(template.id)

        return self._write_command(
            write,
            action="template.create",
            target_kind="template",
            target_id=None,
            request={
                "display_name": name,
                "applicability": applicability,
                "notes": notes,
                "areas": checklist_payload(areas),
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def patch_template(
        self,
        template_id,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[PatchTemplateInputs],
    ):
        validate_keywords(PatchTemplateInputs, inputs)
        display_name = inputs.get("display_name", None)
        applicability = inputs.get("applicability", None)
        notes = inputs.get("notes", None)
        notes_provided = inputs.get("notes_provided", False)
        areas = inputs.get("areas", None)
        archived = inputs.get("archived", None)
        correlation = str(uuid4())

        def write(tx):
            template = tx.template(template_id)
            if template is None or (template.archived_at is not None and archived is not False):
                raise InspectionNotFoundError("Checklist template was not found.")
            name = (
                template.display_name
                if display_name is None
                else _text(display_name, "Template name", 160, True)
            )
            kind = template.applicability if applicability is None else applicability
            if kind not in {"residential", "office", "any"}:
                raise InspectionError("Unsupported checklist applicability.")
            now = _now()
            updated = replace(
                template,
                display_name=name,
                normalized_name=name.casefold(),
                applicability=kind,
                notes=template.notes if not notes_provided else _text(notes, "Template notes"),
                archived_at=now
                if archived is True
                else (None if archived is False else template.archived_at),
                updated_at=now,
            )
            if tx.template_name_exists(updated.normalized_name, excluding_id=template.id):
                raise InspectionConflictError("A checklist template already uses this name.")
            tx.replace_template(updated)
            self._audit(
                tx,
                "condition_checklist_template",
                template.id,
                action="updated",
                before=template.to_dict(),
                after=updated.to_dict(),
                correlation=correlation,
            )
            if areas is not None:
                for existing in tx.template_items(template_id):
                    self._audit(
                        tx,
                        "condition_checklist_template_item",
                        existing.id,
                        action="removed",
                        before=existing.to_dict(),
                        after=None,
                        correlation=correlation,
                    )
                tx.delete_template_items(template_id)
                position = 0
                for area in areas:
                    for item in area.observations:
                        entry = ConditionChecklistTemplateItem(
                            str(uuid4()),
                            template_id,
                            area.display_name,
                            _normalized(area.display_name, "Area name"),
                            item.item_name,
                            _normalized(item.item_name, "Item name"),
                            position,
                            _now(),
                        )
                        position += 1
                        tx.insert_template_item(entry)
                        self._audit(
                            tx,
                            "condition_checklist_template_item",
                            entry.id,
                            action="created",
                            before=None,
                            after=entry.to_dict(),
                            correlation=correlation,
                        )
            return tx.template_view(updated.id)

        return self._write_command(
            write,
            action="template.patch",
            target_kind="template",
            target_id=template_id,
            request={
                "display_name": display_name,
                "applicability": applicability,
                "notes": notes,
                "notes_provided": notes_provided,
                "areas": checklist_payload(areas),
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def create(
        self,
        lease_id,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[ReportInputs],
    ):
        validate_keywords(ReportInputs, inputs)
        report_kind = inputs["report_kind"]
        walkthrough_on = inputs["walkthrough_on"]
        conducted_by = inputs["conducted_by"]
        tenant_presence = inputs.get("tenant_presence", "not_recorded")
        general_notes = inputs.get("general_notes", None)
        areas = inputs.get("areas", ())
        template_id = inputs.get("template_id", None)
        correction_of = inputs.get("correction_of", None)
        correction_reason = inputs.get("correction_reason", None)
        timing_exception_reason = inputs.get("timing_exception_reason", None)
        if report_kind not in REPORT_KINDS:
            raise InspectionError("Unsupported report kind.")
        walkthrough = _date(walkthrough_on, "Walkthrough date")
        conducted_by = _text(conducted_by, "Conducted by", 160, True)
        if tenant_presence not in {"present", "not_present", "declined", "not_recorded"}:
            raise InspectionError("Unsupported tenant presence.")
        if not isinstance(areas, tuple) or any(not isinstance(x, AreaInput) for x in areas):
            raise InspectionError("Areas must be valid.")
        correlation = str(uuid4())

        def write(tx):
            lease = _eligible_report_lease(tx, lease_id, correction_of, report_kind)
            _validate_report_lineage(tx, lease_id, correction_of, report_kind, correction_reason)
            copied_areas = _report_areas(tx, lease, template_id, areas)
            now = _now()
            report = ConditionReport(
                str(uuid4()),
                lease_id,
                lease["space_id"],
                report_kind,
                "draft",
                walkthrough,
                conducted_by,
                tenant_presence,
                correction_of,
                _text(correction_reason, "Correction reason", 1000),
                _text(timing_exception_reason, "Timing exception", 1000),
                _text(general_notes, "General notes"),
                None,
                now,
                now,
            )
            tx.insert_report(report)
            self._audit(
                tx,
                "condition_report",
                report.id,
                action="created",
                before=None,
                after=report.to_dict(),
                correlation=correlation,
            )
            self._replace_areas(tx, report, copied_areas, correlation)
            self._ensure_acknowledgments(tx, report, correlation)
            return tx.report_view(report.id)

        return self._write_command(
            write,
            action="report.create",
            target_kind="lease",
            target_id=lease_id,
            request={
                "report_kind": report_kind,
                "walkthrough_on": walkthrough,
                "conducted_by": conducted_by,
                "tenant_presence": tenant_presence,
                "general_notes": general_notes,
                "areas": checklist_payload(areas),
                "template_id": template_id,
                "correction_of": correction_of,
                "correction_reason": correction_reason,
                "timing_exception_reason": timing_exception_reason,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def replace_areas(self, report_id, areas, *, expected_revision, idempotency_key):
        if not isinstance(areas, tuple) or any(not isinstance(x, AreaInput) for x in areas):
            raise InspectionError("Areas must be valid.")
        correlation = str(uuid4())

        def write(tx):
            report = self._draft(tx, report_id)
            if self._replace_areas(tx, report, areas, correlation, edit=True):
                self._refresh_acknowledgments(tx, report, correlation, reset=True)
            return tx.report_view(report.id)

        return self._write_command(
            write,
            action="report.areas",
            target_kind="report",
            target_id=report_id,
            request={"areas": checklist_payload(areas)},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def patch_report(
        self,
        report_id,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[PatchReportInputs],
    ):
        validate_keywords(PatchReportInputs, inputs)
        walkthrough_on = inputs.get("walkthrough_on", None)
        conducted_by = inputs.get("conducted_by", None)
        tenant_presence = inputs.get("tenant_presence", None)
        general_notes = inputs.get("general_notes", None)
        general_notes_provided = inputs.get("general_notes_provided", False)
        correlation = str(uuid4())

        def write(tx):
            report = self._draft(tx, report_id)
            if (
                walkthrough_on is None
                and conducted_by is None
                and tenant_presence is None
                and not general_notes_provided
            ):
                return tx.report_view(report.id)
            updated = replace(
                report,
                walkthrough_on=report.walkthrough_on
                if walkthrough_on is None
                else _date(walkthrough_on, "Walkthrough date"),
                conducted_by=report.conducted_by
                if conducted_by is None
                else _text(conducted_by, "Conducted by", 160, True),
                tenant_presence=report.tenant_presence
                if tenant_presence is None
                else tenant_presence,
                general_notes=report.general_notes
                if not general_notes_provided
                else _text(general_notes, "General notes"),
                updated_at=_now(),
            )
            if updated.tenant_presence not in {
                "present",
                "not_present",
                "declined",
                "not_recorded",
            }:
                raise InspectionError("Unsupported tenant presence.")
            tx.replace_report(updated)
            self._audit(
                tx,
                "condition_report",
                report.id,
                action="updated",
                before=report.to_dict(),
                after=updated.to_dict(),
                correlation=correlation,
            )
            if replace(updated, updated_at=report.updated_at) != report:
                self._refresh_acknowledgments(tx, updated, correlation, reset=True)
            return tx.report_view(report.id)

        return self._write_command(
            write,
            action="report.patch",
            target_kind="report",
            target_id=report_id,
            request={
                "walkthrough_on": walkthrough_on,
                "conducted_by": conducted_by,
                "tenant_presence": tenant_presence,
                "general_notes": general_notes,
                "general_notes_provided": general_notes_provided,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def patch_observation(
        self,
        observation_id: str,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[PatchObservationInputs],
    ):
        validate_keywords(PatchObservationInputs, inputs)
        condition_state = inputs.get("condition_state", None)
        cleanliness_state = inputs.get("cleanliness_state", None)
        cleanliness_state_provided = inputs.get("cleanliness_state_provided", False)
        observed_on = inputs.get("observed_on", None)
        is_completed = inputs.get("is_completed", None)
        notes = inputs.get("notes", None)
        notes_provided = inputs.get("notes_provided", False)
        report_view = self.unit_of_work.observation_report_view(observation_id)
        if report_view is None:
            raise InspectionNotFoundError("Condition observation was not found.")
        report_id = str(report_view["id"])
        correlation = str(uuid4())

        def write(tx):
            report = self._draft(tx, report_id)
            observation = tx.observation(observation_id)
            if observation is None:
                raise InspectionNotFoundError("Condition observation was not found.")
            if (
                condition_state is None
                and not cleanliness_state_provided
                and observed_on is None
                and is_completed is None
                and not notes_provided
            ):
                return tx.report_view(report.id)
            next_condition = (
                observation.condition_state if condition_state is None else condition_state
            )
            if next_condition not in STATES:
                raise InspectionError("Unsupported condition state.")
            next_cleanliness = (
                observation.cleanliness_state
                if not cleanliness_state_provided
                else cleanliness_state
            )
            if next_cleanliness is not None and next_cleanliness not in CLEAN:
                raise InspectionError("Unsupported cleanliness state.")
            next_observed = (
                observation.observed_on
                if observed_on is None
                else _date(observed_on, "Observed date")
            )
            if is_completed is not None and not isinstance(is_completed, bool):
                raise InspectionError("Observation completion must be a boolean.")
            next_completed = observation.is_completed if is_completed is None else is_completed
            now = _now()
            if next_completed:
                next_completed_at = observation.completed_at or now
            else:
                next_completed_at = None
            next_notes = observation.notes if not notes_provided else _text(notes, "Notes")
            updated = replace(
                observation,
                condition_state=next_condition,
                cleanliness_state=next_cleanliness,
                observed_on=next_observed,
                is_completed=next_completed,
                completed_at=next_completed_at,
                notes=next_notes,
            )
            tx.replace_observation(updated)
            tx.replace_report(replace(report, updated_at=now))
            self._audit(
                tx,
                "condition_observation",
                observation.id,
                action="updated",
                before=observation.to_dict(),
                after=updated.to_dict(),
                correlation=correlation,
            )
            if observation != updated:
                self._refresh_acknowledgments(tx, report, correlation, reset=True)
            return tx.report_view(report.id)

        return self._write_command(
            write,
            action="report.areas",
            target_kind="report",
            target_id=report_id,
            request={
                "observation_id": observation_id,
                "condition_state": condition_state,
                "cleanliness_state": cleanliness_state,
                "cleanliness_state_provided": cleanliness_state_provided,
                "observed_on": observed_on,
                "is_completed": is_completed,
                "notes": notes,
                "notes_provided": notes_provided,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def acknowledge(self, report_id, acknowledgments, *, expected_revision, idempotency_key):
        correlation = str(uuid4())

        def write(tx):
            report = self._draft(tx, report_id)
            participants = {
                x["id"]
                for x in tx.participants(report.lease_id)
                if x["starts_on"] <= report.walkthrough_on
                and (x["ends_on"] is None or x["ends_on"] > report.walkthrough_on)
            }
            if set(acknowledgments) != participants:
                raise InspectionError(
                    "Acknowledgments must include every active lease participant."
                )
            for existing in tx.acknowledgments(report.id):
                tx.delete_acknowledgment(existing.id)
                self._audit(
                    tx,
                    "condition_report_acknowledgment",
                    existing.id,
                    action="replaced",
                    before=existing.to_dict(),
                    after=None,
                    correlation=correlation,
                )
            for participant_id, value in acknowledgments.items():
                status = value.get("status")
                notes = _text(value.get("notes"), "Acknowledgment notes")
                if status not in ACKS:
                    raise InspectionError("Unsupported acknowledgment status.")
                item = ConditionAcknowledgment(
                    str(uuid4()),
                    report.id,
                    participant_id,
                    status,
                    _now() if status != "pending" else None,
                    notes,
                )
                tx.insert_acknowledgment(item)
                self._audit(
                    tx,
                    "condition_report_acknowledgment",
                    item.id,
                    action="recorded",
                    before=None,
                    after=item.to_dict(),
                    correlation=correlation,
                )
            return tx.report_view(report.id)

        return self._write_command(
            write,
            action="report.acknowledge",
            target_kind="report",
            target_id=report_id,
            request={"acknowledgments": acknowledgments},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def finalize(
        self,
        report_id,
        *,
        expected_revision,
        idempotency_key,
        confirmed,
        timing_exception_reason=None,
    ):
        if confirmed is not True:
            raise InspectionError("Finalization requires explicit confirmation.")
        correlation = str(uuid4())

        def write(tx):
            report = self._draft(tx, report_id)
            facts = self._finalization_facts(tx, report)
            reason = _validate_finalization(facts, timing_exception_reason)
            now = _now()
            final = replace(
                report,
                status="finalized",
                finalized_at=now,
                timing_exception_reason=reason,
                updated_at=now,
            )
            if report.supersedes_report_id:
                source = tx.report(report.supersedes_report_id)
                if source is None or source.status != "finalized":
                    raise InspectionConflictError("The corrected source is no longer current.")
                superseded = replace(source, status="superseded", updated_at=now)
                tx.replace_report(superseded)
                self._audit(
                    tx,
                    "condition_report",
                    source.id,
                    action="superseded",
                    before=source.to_dict(),
                    after=superseded.to_dict(),
                    correlation=correlation,
                )
            tx.replace_report(final)
            self._audit(
                tx,
                "condition_report",
                report.id,
                action="finalized",
                before=report.to_dict(),
                after=final.to_dict(),
                correlation=correlation,
            )
            return tx.report_view(report.id)

        return self._write_command(
            write,
            action="report.finalize",
            target_kind="report",
            target_id=report_id,
            request={"confirmed": confirmed, "timing_exception_reason": timing_exception_reason},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def abandon_correction(self, report_id, *, reason, expected_revision, idempotency_key):
        reason = _text(reason, "Reason for abandoning the correction", 1000, True)
        if not reason:
            raise InspectionError("Enter a reason for abandoning this correction.")
        correlation = str(uuid4())

        def write(tx):
            report = self._draft(tx, report_id)
            if report.supersedes_report_id is None:
                raise InspectionConflictError("Only a pending correction can be abandoned here.")
            archived = replace(
                report, status="abandoned", abandoned_reason=reason, updated_at=_now()
            )
            tx.replace_report(archived)
            self._audit(
                tx,
                "condition_report",
                report.id,
                action="abandoned",
                before=report.to_dict(),
                after=archived.to_dict(),
                correlation=correlation,
            )
            return tx.report_view(report.id)

        return self._write_command(
            write,
            action="report.abandon",
            target_kind="report",
            target_id=report_id,
            request={"reason": reason},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def comparison(self, lease_id):
        if not self.unit_of_work.lease_exists(lease_id):
            raise InspectionNotFoundError("Lease was not found.")
        reports = self.unit_of_work.report_views(lease_id)
        current = {item["reportKind"]: item for item in reports if item["status"] == "finalized"}
        stored, last_pair = self.unit_of_work.read(
            lambda tx: (tx.comparisons(lease_id), tx.last_comparison_pair(lease_id))
        )
        pre = current.get("pre_move_in")
        post = current.get("post_move_out")
        comparisons = [
            item.to_dict()
            for item in stored
            if pre
            and post
            and item.superseded_at is None
            and item.pre_report_id == pre["id"]
            and item.post_report_id == post["id"]
        ]
        reviewed = bool(pre and post and last_pair == [pre["id"], post["id"]])
        out_of_date = bool(pre and post and last_pair and not reviewed)
        history = {item.id: item.to_dict() for item in reversed(stored)}
        for current_item in comparisons:
            history.pop(current_item["id"], None)
        return {
            "preReport": pre,
            "postReport": post,
            "comparisons": comparisons,
            "previousComparisons": list(history.values()),
            "requiresFreshReview": out_of_date,
            "reviewed": reviewed,
            "historicalReports": [
                report
                for report in reports
                if any(
                    report["id"] in (row["preReportId"], row["postReportId"])
                    for row in history.values()
                )
            ],
            "revision": self.unit_of_work.command_revision("lease", lease_id),
        }

    def save_comparisons(self, lease_id, values, *, expected_revision, idempotency_key):
        correlation = str(uuid4())

        def write(tx):
            pair = _comparison_reports(tx, lease_id)
            _validate_comparison_observations(tx, lease_id, values)
            now = _now()
            current = {
                (row.pre_observation_id, row.post_observation_id): row
                for row in tx.comparisons(lease_id)
                if row.superseded_at is None
                and row.pre_report_id == pair["pre_move_in"]
                and row.post_report_id == pair["post_move_out"]
            }
            planned, retained = _plan_comparisons(values, current, lease_id, pair, now)
            for existing in current.values():
                if existing.id not in retained:
                    historical = replace(existing, superseded_at=now)
                    tx.replace_comparison(historical)
                    self._audit(
                        tx,
                        "condition_comparison",
                        existing.id,
                        action="replaced",
                        before=existing.to_dict(),
                        after=historical.to_dict(),
                        correlation=correlation,
                    )
            result = []
            for item, retained_item in planned:
                if not retained_item:
                    tx.insert_comparison(item)
                self._audit(
                    tx,
                    "condition_comparison",
                    item.id,
                    action="classified",
                    before=item.to_dict() if retained_item else None,
                    after=item.to_dict(),
                    correlation=correlation,
                )
                result.append(item.to_dict())
            return {
                "comparisons": result,
                "reportPair": [pair["pre_move_in"], pair["post_move_out"]],
            }

        return self._write_command(
            write,
            action="comparison.review",
            target_kind="lease",
            target_id=lease_id,
            request={"values": values},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation=correlation,
        )

    def attach_evidence(
        self,
        observation_id: str,
        source: Path,
        original_name: str,
        media_type: str,
        purpose: str,
        **inputs: Unpack[AttachEvidenceInputs],
    ):
        validate_keywords(AttachEvidenceInputs, inputs)
        expected_revision = inputs["expected_revision"]
        idempotency_key = inputs["idempotency_key"]
        if self.files is None:
            raise InspectionError("Inspection evidence storage is not configured.")
        if purpose not in {"condition_photo", "supporting_document"}:
            raise InspectionError("Unsupported evidence purpose.")
        validate_command(expected_revision, idempotency_key)
        original_name, media_type, content_hash, size = _evidence_content(
            source, original_name, media_type, max_bytes=self.files.max_upload_bytes
        )
        command_payload = {
            "original_name": original_name,
            "media_type": media_type,
            "purpose": purpose,
            "content_sha256": content_hash,
            "size_bytes": size,
        }
        prior = self.unit_of_work.command_lookup(idempotency_key=idempotency_key)
        if prior is not None:
            return prior.replay(
                "evidence.attach",
                {
                    "targetKind": "observation",
                    "targetId": observation_id,
                    "expectedRevision": expected_revision,
                    "payload": command_payload,
                },
            )
        # Validate and publish outside SQLite's writer lock (STORAGE-001 Decision 5 & 10.2).
        self.files.validate_upload_content(source, original_name, media_type)
        prepared_content = self.files.content_store.store(source)
        correlation = str(uuid4())
        batch = None

        def attach(tx):
            nonlocal batch
            context = _require_draft_observation(tx, observation_id)
            batch = self.files.attachment_batch(tx.file_transaction())
            batch.reserve_prepared(content_hash, prepared_content)
            item = batch.add(
                source,
                original_name,
                media_type,
                entity_type="condition_observation",
                entity_id=observation_id,
                purpose=purpose,
                correlation_id=correlation,
                owning_workflow=True,
            )
            if item.content_sha256 != content_hash or item.size_bytes != size:
                raise InspectionConflictError("Evidence changed during publication.")
            self._audit(
                tx,
                "condition_observation",
                observation_id,
                action="evidence_attached",
                before=None,
                after={"fileId": item.id, "purpose": purpose},
                correlation=correlation,
            )
            report = tx.report(context["report_id"])
            if report is not None:
                self._refresh_acknowledgments(tx, report, correlation, reset=True)
            return item.to_dict() | {"available": item.storage_state == "available"}

        try:
            result = self._write_command(
                attach,
                action="evidence.attach",
                target_kind="observation",
                target_id=observation_id,
                request={
                    "original_name": original_name,
                    "media_type": media_type,
                    "purpose": purpose,
                    "content_sha256": content_hash,
                    "size_bytes": size,
                },
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                correlation=correlation,
            )
        except Exception as error:
            if batch is not None:
                try:
                    batch.rollback(error)
                finally:
                    batch.persist_cleanup_attention()
            else:
                prepared_content.rollback()
            raise
        if batch is not None:
            try:
                batch.commit()
            finally:
                batch.persist_cleanup_attention()
        else:
            prepared_content.rollback()
        return result

    def _require_live_lease(self, tx, lease_id):
        lease = tx.lease(lease_id)
        if lease is None:
            raise InspectionNotFoundError("Lease was not found.")
        if lease["status"] == "void":
            raise InspectionConflictError("This lease was voided. Its inspection is read-only.")
        return lease

    def _draft(self, tx, report_id):
        report = tx.report(report_id)
        if report is None:
            raise InspectionNotFoundError("Condition report was not found.")
        if report.status != "draft":
            raise InspectionConflictError("Finalized or superseded reports are immutable.")
        return report

    def _replace_areas(self, tx, report, areas, correlation, *, edit=False):
        plan = _plan_checklist(tx, report, areas, edit)
        if not edit:
            for items, insert, kind in (
                (plan.planned_areas, tx.insert_area, "condition_area"),
                (plan.planned_items, tx.insert_observation, "condition_observation"),
            ):
                for item in items:
                    insert(item)
                    self._audit(
                        tx,
                        kind,
                        item.id,
                        action="created",
                        before=None,
                        after=item.to_dict(),
                        correlation=correlation,
                    )
            return bool(plan.planned_areas)
        removed_items = plan.prior_items.keys() - plan.retained_items
        removed_areas = plan.prior_areas.keys() - plan.retained_areas
        if tx.observations_have_evidence(removed_items):
            raise InspectionConflictError(
                "Keep observations with attached or archived evidence. Update the observation instead."
            )
        tx.delete_observations(removed_items)
        for item_id in removed_items:
            self._audit(
                tx,
                "condition_observation",
                item_id,
                action="removed",
                before=plan.prior_items[item_id].to_dict(),
                after=None,
                correlation=correlation,
            )
        # Temporarily free names so renames and moves can swap unique values in one transaction.
        tx.stage_checklist_names(
            [
                area.id
                for area in plan.planned_areas
                if area.id in plan.prior_areas
                and area.normalized_name != plan.prior_areas[area.id].normalized_name
            ]
            + list(removed_areas),
            [
                item.id
                for item in plan.planned_items
                if item.id in plan.prior_items
                and (
                    item.normalized_name != plan.prior_items[item.id].normalized_name
                    or item.condition_area_id != plan.prior_items[item.id].condition_area_id
                )
            ],
            str(uuid4()),
        )
        changed = self._save_checklist_items(tx, plan, correlation)
        tx.delete_areas(removed_areas)
        for area_id in removed_areas:
            self._audit(
                tx,
                "condition_area",
                area_id,
                action="removed",
                before=plan.prior_areas[area_id].to_dict(),
                after=None,
                correlation=correlation,
            )
        return changed or bool(removed_items or removed_areas)

    def _save_checklist_items(self, tx, plan: _ChecklistPlan, correlation):
        changed = False
        for items, prior, insert, update, kind in (
            (
                plan.planned_areas,
                plan.prior_areas,
                tx.insert_area,
                tx.replace_area,
                "condition_area",
            ),
            (
                plan.planned_items,
                plan.prior_items,
                tx.insert_observation,
                tx.replace_observation,
                "condition_observation",
            ),
        ):
            for item in items:
                before = prior.get(item.id)
                if before == item:
                    continue
                changed = True
                if before is None:
                    insert(item)
                else:
                    update(item)
                self._audit(
                    tx,
                    kind,
                    item.id,
                    action="updated" if before else "created",
                    before=before.to_dict() if before else None,
                    after=item.to_dict(),
                    correlation=correlation,
                )
        return changed

    def _ensure_acknowledgments(self, tx, report, correlation):
        self._refresh_acknowledgments(tx, report, correlation)

    def _refresh_acknowledgments(self, tx, report, correlation, *, reset=False):
        active = {
            participant["id"]
            for participant in tx.participants(report.lease_id)
            if participant["starts_on"] <= report.walkthrough_on
            and (participant["ends_on"] is None or participant["ends_on"] > report.walkthrough_on)
        }
        for previous in tx.acknowledgments(report.id):
            if previous.lease_participant_id not in active or (
                reset and previous.status != "pending"
            ):
                tx.delete_acknowledgment(previous.id)
                self._audit(
                    tx,
                    "condition_report_acknowledgment",
                    previous.id,
                    action="replaced",
                    before=previous.to_dict(),
                    after=None,
                    correlation=correlation,
                )
            else:
                active.remove(previous.lease_participant_id)
        for participant_id in sorted(active):
            item = ConditionAcknowledgment(
                str(uuid4()), report.id, participant_id, "pending", None, None
            )
            tx.insert_acknowledgment(item)
            self._audit(
                tx,
                "condition_report_acknowledgment",
                item.id,
                action="requested",
                before=None,
                after=item.to_dict(),
                correlation=correlation,
            )

    def _audit(self, tx, entity_type, entity_id, **inputs: Unpack[AuditInputs]):
        validate_keywords(AuditInputs, inputs)
        action = inputs["action"]
        before = inputs["before"]
        after = inputs["after"]
        correlation = inputs["correlation"]
        tx.record_change(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            before=before,
            after=after,
            reason="inspection_workflow",
            correlation_id=correlation,
        )


def _eligible_report_lease(tx, lease_id, correction_of, report_kind):
    lease = tx.lease(lease_id)
    if not lease:
        raise InspectionNotFoundError("Lease was not found.")
    if lease["status"] == "void" or (
        correction_of is None
        and (
            (report_kind == "pre_move_in" and lease["status"] != "executed")
            or (
                report_kind == "post_move_out"
                and lease["status"] not in {"executed", "ended", "terminated"}
            )
        )
    ):
        raise InspectionConflictError("The lease lifecycle does not permit this report.")
    return lease


def _validate_report_lineage(tx, lease_id, correction_of, report_kind, correction_reason):
    source = None if correction_of is None else tx.report(correction_of)
    if correction_of is not None and source is None:
        raise InspectionNotFoundError("The corrected report was not found.")
    if source is not None and (
        source.status != "finalized"
        or source.lease_id != lease_id
        or source.report_kind != report_kind
    ):
        raise InspectionConflictError("A correction must supersede its matching finalized report.")
    if correction_of is not None and not _text(correction_reason, "Correction reason", 1000, True):
        raise InspectionError("A correction reason is required.")
    siblings = tx.reports(lease_id)
    if any(
        sibling.report_kind == report_kind
        and (sibling.status == "draft" or (sibling.status == "finalized" and correction_of is None))
        for sibling in siblings
    ):
        raise InspectionConflictError(
            "An inspection of this kind already exists. Continue the draft or review the finalized report."
        )


def _report_areas(tx, lease, template_id, areas):
    copied_areas = areas
    if template_id is not None:
        template = tx.template(template_id)
        if template is None or template.archived_at is not None:
            raise InspectionError(
                "This template is no longer available. Choose another template or start blank."
            )
        applicability = "office" if lease["lease_kind"] == "commercial" else "residential"
        if template.applicability not in {"any", applicability}:
            raise InspectionError("This template does not apply to the selected lease type.")
        grouped = {}
        for item in tx.template_items(template_id):
            key = _normalized(item.area_display_name, "Area name")
            if key not in grouped:
                grouped[key] = AreaInput(item.area_display_name, ())
            area = grouped[key]
            grouped[key] = replace(
                area,
                observations=(
                    *area.observations,
                    ObservationInput(item.item_name, "not_tested"),
                ),
            )
        custom_names = set()
        for area in areas:
            key = _normalized(area.display_name, "Area name")
            if key in custom_names:
                raise InspectionError("Custom area names must be unique.")
            custom_names.add(key)
            base = grouped.get(key)
            grouped[key] = (
                replace(area, observations=(*base.observations, *area.observations))
                if base
                else area
            )
        copied_areas = tuple(grouped.values())
    return copied_areas


def _validate_finalization(facts, timing_exception_reason):
    if facts["moveOutMissing"]:
        raise InspectionConflictError("Post-move-out finalization requires confirmed move-out.")
    reason = _text(timing_exception_reason, "Timing exception", 1000)
    if facts["timingReasonRequired"] and not reason:
        raise InspectionError("An out-of-window walkthrough requires a timing exception reason.")
    if facts["walkthroughInFuture"] or facts["futureObservationIds"]:
        raise InspectionError(
            "Walkthrough and observation dates must be today or earlier to finalize."
        )
    if not facts["hasObservations"] or facts["incompleteObservationIds"]:
        raise InspectionError("Every observation must be completed before finalization.")
    if facts["pendingParticipantIds"] or facts["participantScopeChanged"]:
        raise InspectionError("Every active participant must acknowledge or decline the report.")
    if facts["conflictingFinalizedReport"]:
        raise InspectionConflictError("A current finalized report of this kind already exists.")
    return reason


def _comparison_reports(tx, lease_id):
    if not tx.lease(lease_id):
        raise InspectionNotFoundError("Lease was not found.")
    reports = [item for item in tx.reports(lease_id) if item.status == "finalized"]
    if {item.report_kind for item in reports} != REPORT_KINDS:
        raise InspectionConflictError("Finalized pre- and post-move-out reports are required.")
    pair = {item.report_kind: item.id for item in reports}
    return pair


def _validate_comparison_observations(tx, lease_id, values):
    seen_pre, seen_post = set(), set()
    for position, value in enumerate(values, 1):
        if not (value.get("pre_observation_id") or value.get("post_observation_id")):
            raise InspectionError(
                f"Comparison {position}: select a move-in or move-out observation."
            )
        for key, kind, seen in (
            ("pre_observation_id", "pre_move_in", seen_pre),
            ("post_observation_id", "post_move_out", seen_post),
        ):
            observation_id = value.get(key)
            if observation_id is None:
                continue
            if observation_id in seen:
                raise InspectionError("An observation can appear only once in a comparison.")
            seen.add(observation_id)
            context = tx.observation_context(observation_id)
            if (
                context is None
                or context["lease_id"] != lease_id
                or context["report_kind"] != kind
                or context["status"] != "finalized"
            ):
                raise InspectionConflictError(
                    "Comparisons must use current finalized observations of the matching kind."
                )


def _plan_comparisons(values, current, lease_id, pair, now):
    planned = []
    retained = set()
    for value in values:
        state = value["comparison_state"]
        notes = _text(value.get("operator_notes"), "Comparison notes")
        if state not in COMPARES:
            raise InspectionError("Unsupported comparison state.")
        if state in {"possible_tenant_damage", "not_comparable"} and not notes:
            raise InspectionError("This comparison requires notes.")
        before, after = value.get("pre_observation_id"), value.get("post_observation_id")
        existing = current.get((before, after))
        unchanged = existing and (existing.comparison_state, existing.operator_notes) == (
            state,
            notes,
        )
        if unchanged:
            retained.add(existing.id)
            planned.append((existing, True))
        else:
            planned.append(
                (
                    ConditionComparison(
                        str(uuid4()),
                        lease_id,
                        pair["pre_move_in"],
                        pair["post_move_out"],
                        before,
                        after,
                        state,
                        notes,
                        now,
                        now,
                    ),
                    False,
                )
            )
    return planned, retained


def _evidence_content(source, original_name, media_type, *, max_bytes: int | None = None):
    from app.modules.files.application.errors import (
        LOCAL_MAX_FILE_BYTES,
        normalize_filename,
        normalize_media_type,
    )

    limit = LOCAL_MAX_FILE_BYTES if max_bytes is None else max_bytes
    original_name = normalize_filename(original_name)
    media_type = normalize_media_type(media_type)
    digest, size = hashlib.sha256(), 0
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise InspectionError("Evidence exceeds the upload size limit.")
            digest.update(chunk)
    content_hash = digest.hexdigest()
    return original_name, media_type, content_hash, size


def _require_draft_observation(tx, observation_id):
    context = tx.observation_context(observation_id)
    if context is None:
        raise InspectionNotFoundError("Condition observation was not found.")
    if context["status"] != "draft":
        raise InspectionConflictError("Evidence can be attached only to a draft report.")
    return context


def _observation_predecessor(prior, source_item, predecessors, referenced_predecessors):
    predecessor_id = prior.prior_observation_id if prior else source_item.prior_observation_id
    if source_item.prior_observation_id and source_item.prior_observation_id != predecessor_id:
        raise InspectionError("An observation's original source cannot be reassigned.")
    if predecessor_id:
        if predecessor_id not in predecessors or predecessor_id in referenced_predecessors:
            raise InspectionError("Select a unique observation from the corrected report.")
        referenced_predecessors.add(predecessor_id)
    if source_item.use_prior_evidence and not predecessor_id:
        raise InspectionError("Prior evidence requires an original observation.")
    return predecessor_id


def _plan_area_items(source, area_id, report, history):
    prior_items, retained_items, predecessors, referenced_predecessors = history
    planned_items = []
    item_names = set()
    for item_index, source_item in enumerate(source.observations):
        name = _normalized(source_item.item_name, "Item name")
        if name in item_names:
            raise InspectionError(
                "Item names must be unique within an area, including template items."
            )
        item_names.add(name)
        prior = prior_items.get(source_item.existing_id)
        if source_item.existing_id and (prior is None or prior.id in retained_items):
            raise InspectionError("Select unique observations from this inspection.")
        predecessor_id = _observation_predecessor(
            prior, source_item, predecessors, referenced_predecessors
        )
        observation_id = source_item.existing_id or str(uuid4())
        retained_items.add(observation_id)
        observed = _date(source_item.observed_on or report.walkthrough_on, "Observed date")
        completed_at = (prior.completed_at if prior else None) or _now()
        planned_items.append(
            ConditionObservation(
                observation_id,
                area_id,
                source_item.item_name,
                name,
                source_item.condition_state,
                source_item.cleanliness_state,
                observed,
                source_item.is_completed,
                completed_at if source_item.is_completed else None,
                source_item.notes,
                item_index,
                predecessor_id,
                source_item.use_prior_evidence,
            )
        )
    return planned_items


def _plan_checklist(tx, report, areas, edit):
    prior_areas = {area.id: area for area in tx.areas(report.id)} if edit else {}
    prior_items = {
        item.id: item for area in prior_areas.values() for item in tx.observations(area.id)
    }
    predecessors = (
        {
            item.id
            for area in tx.areas(report.supersedes_report_id)
            for item in tx.observations(area.id)
        }
        if report.supersedes_report_id
        else set()
    )
    referenced_predecessors = set()
    retained_areas, retained_items = set(), set()
    area_names = set()
    planned_areas, planned_items = [], []
    for area_index, source in enumerate(areas):
        normalized = _normalized(source.display_name, "Area name")
        if normalized in area_names:
            raise InspectionError("Area names must be unique.")
        area_names.add(normalized)
        if source.existing_id and (
            source.existing_id not in prior_areas or source.existing_id in retained_areas
        ):
            raise InspectionError("Select unique areas from this inspection.")
        area_id = source.existing_id or str(uuid4())
        retained_areas.add(area_id)
        planned_areas.append(
            ConditionArea(
                area_id, report.id, source.display_name, normalized, area_index, source.notes
            )
        )
        planned_items.extend(
            _plan_area_items(
                source,
                area_id,
                report,
                (prior_items, retained_items, predecessors, referenced_predecessors),
            )
        )
    return _ChecklistPlan(
        prior_areas, prior_items, retained_areas, retained_items, planned_areas, planned_items
    )


class CommandInputs(TypedDict):
    action: str
    target_kind: str
    target_id: str | None
    request: dict[str, object]
    expected_revision: int
    idempotency_key: str
    correlation: str
    write: Any


class _RequiredCreateTemplateInputs(TypedDict):
    display_name: str


class CreateTemplateInputs(_RequiredCreateTemplateInputs, total=False):
    applicability: str
    notes: str | None
    areas: tuple[AreaInput, ...] | None


class PatchTemplateInputs(TypedDict, total=False):
    display_name: str | None
    applicability: str | None
    notes: str | None
    notes_provided: bool
    areas: tuple[AreaInput, ...] | None
    archived: bool | None


class _RequiredReportInputs(TypedDict):
    report_kind: str
    walkthrough_on: str | None
    conducted_by: str | None


class ReportInputs(_RequiredReportInputs, total=False):
    tenant_presence: str | None
    general_notes: str | None
    areas: tuple[AreaInput, ...] | None
    template_id: str | None
    correction_of: str | None
    correction_reason: str | None
    timing_exception_reason: str | None


class PatchReportInputs(TypedDict, total=False):
    walkthrough_on: str | None
    conducted_by: str | None
    tenant_presence: str | None
    general_notes: str | None
    general_notes_provided: bool


class PatchObservationInputs(TypedDict, total=False):
    condition_state: str | None
    cleanliness_state: str | None
    cleanliness_state_provided: bool
    observed_on: str | None
    is_completed: bool | None
    notes: str | None
    notes_provided: bool


class AttachEvidenceInputs(TypedDict):
    expected_revision: int
    idempotency_key: str


class AuditInputs(TypedDict):
    action: str
    before: Any
    after: Any
    correlation: str

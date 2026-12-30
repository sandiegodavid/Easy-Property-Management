"""OPS-owned persistence on a caller-owned source snapshot."""

from dataclasses import dataclass
from datetime import timedelta
import hashlib
import json
import re
from uuid import uuid4

from sqlalchemy import column, func, literal_column, select, table, text, update
from sqlalchemy.exc import DBAPIError

from app.modules.finance.application.money_ports import MoneyContextReader
from app.modules.portfolio.application.directory_ports import PortfolioDirectoryReader
from app.modules.tasks.application.ports import TaskContextReader
from app.modules.operator.infrastructure.overview_sources import OverviewSources
from app.modules.operator.infrastructure.coverage_attention_reader import (
    SQLiteCoverageAttentionReader,
)
from app.modules.finance.application.money_models import MoneyBusy, MoneyUnavailable
from app.modules.operator.application.search_ports import MetadataSearchRegistry
from app.modules.operator.application.coverage_sources import CoverageSources
from app.modules.operator.infrastructure.sqlalchemy_models import OperatorCoverageReviewModel

from app.modules.operator.application.recovery_results import receipt_projection
from app.modules.operator.application.recovery_schemas import validate_payload
from app.modules.operator.domain.models import (
    OperatorConflict,
    OperatorError,
    OperatorSectionUnavailable,
    OperatorStorageFailure,
    OperatorUnavailable,
    Preferences,
    canonical,
    identifier,
    source_identifier,
    utc,
)
from app.modules.operator.infrastructure.schema_validation import (
    RECOVERY_FIELDS,
    _validate_command_identity,
    portable_json,
)
from app.modules.operator.infrastructure.sqlalchemy_models import (
    OperatorOperationModel,
    OperatorPreferenceModel,
    OperatorRecoveryModel,
)
from app.platform.attempt_fences import CommandAttemptFenceModel
from app.platform.sqlalchemy_models import LocalBase
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.coverage import CoverageSubject
from app.platform.context_reads import ReadPage
from app.modules.operator.application.coverage_models import coverage_view


@dataclass(frozen=True)
class OperatorReadSources:
    directory: PortfolioDirectoryReader | None = None
    money: MoneyContextReader | None = None
    tasks: TaskContextReader | None = None
    overview: OverviewSources | None = None
    search: MetadataSearchRegistry | None = None
    coverage: CoverageSources | None = None


class SQLiteOperatorUnitOfWork:
    def __init__(
        self,
        database,
        recorder,
        references,
        marker,
        *,
        sources: OperatorReadSources = OperatorReadSources(),
    ):
        self.engine = create_sqlite_engine(database)
        self.recorder, self.references = recorder, references
        self.marker = marker
        self.sources = sources

    def read(self, operation):
        try:
            with self.engine.connect() as connection, connection.begin():
                return operation(
                    SQLiteOperatorTransaction(
                        connection,
                        self.recorder,
                        self.references,
                        self.marker,
                        self.sources,
                    )
                )
        except DBAPIError as error:
            if "locked" in str(error.orig).lower() or "busy" in str(error.orig).lower():
                raise OperatorUnavailable("Workspace storage is busy. Retry shortly.") from error
            raise OperatorStorageFailure(
                "Operator information could not be read safely."
            ) from error

    def write(self, operation):
        try:
            with immediate_transaction(self.engine) as connection:
                return operation(
                    SQLiteOperatorTransaction(
                        connection,
                        self.recorder,
                        self.references,
                        self.marker,
                        self.sources,
                    )
                )
        except DBAPIError as error:
            if "locked" in str(error.orig).lower() or "busy" in str(error.orig).lower():
                raise OperatorUnavailable("Workspace storage is busy. Retry shortly.") from error
            raise OperatorStorageFailure(
                "Operator information could not be saved safely."
            ) from error


class SQLiteOperatorTransaction:
    def __init__(
        self,
        connection,
        recorder,
        references,
        marker,
        sources: OperatorReadSources = OperatorReadSources(),
    ):
        self.connection, self.recorder, self.references = connection, recorder, references
        self.marker = marker
        self.directory_reader = sources.directory
        self.money_reader, self.task_reader = sources.money, sources.tasks
        self.overview = sources.overview
        self.search = sources.search
        self.coverage = sources.coverage

    def _coverage_items(self, rows, as_of):
        references = tuple(
            dict.fromkeys(
                (CoverageSubject(row["subject_kind"], row["id"]), row["area"]) for row in rows
            )
        )
        facts = self.coverage.facts_for_subjects(self.connection, references, as_of=as_of)
        table = OperatorCoverageReviewModel.__table__
        reviews = {}
        if references:
            subjects = {subject.id for subject, _ in references}
            ranked = (
                select(
                    table.c.subject_kind,
                    table.c.subject_id,
                    table.c.area,
                    table.c.evidence_revision,
                    table.c.next_review_on,
                    table.c.created_at,
                    func.row_number()
                    .over(
                        partition_by=(table.c.subject_kind, table.c.subject_id, table.c.area),
                        order_by=literal_column("rowid").desc(),
                    )
                    .label("position"),
                )
                .where(table.c.subject_id.in_(subjects))
                .subquery()
            )
            reviews = {
                (CoverageSubject(row["subject_kind"], row["subject_id"]), row["area"]): row
                for row in self.connection.execute(
                    select(ranked).where(ranked.c.position == 1)
                ).mappings()
            }
        if any(reference not in facts for reference in references):
            raise OperatorSectionUnavailable("Coverage subject could not be read safely.")
        return {
            reference: coverage_view(reference[0], facts[reference], reviews.get(reference), as_of)
            for reference in references
        }

    def coverage_page(self, subject, window):
        if self.coverage is None or self.overview is None:
            raise OperatorSectionUnavailable("Coverage sources are not configured.")
        try:
            properties = self.overview.portfolio.property_scope(
                self.connection, subject, as_of=window.as_of
            )
            page = self.coverage.portfolio.page_for_properties(self.connection, properties, window)
            items = self._coverage_items(page.items, window.as_of)
            return ReadPage(
                page.total,
                [
                    {
                        **items[CoverageSubject(row["subject_kind"], row["id"]), row["area"]],
                        "subjectName": row.get("subject_name"),
                        "propertyId": row.get("property_id"),
                        "propertyName": row.get("property_name"),
                    }
                    for row in page.items
                ],
                page.next_key,
            )
        except DBAPIError as error:
            raise OperatorSectionUnavailable("Coverage source could not be read safely.") from error

    def coverage_previews(self, kind, ids, query, *, as_of):
        if self.coverage is None or self.overview is None:
            raise OperatorSectionUnavailable("Coverage sources are not configured.")
        if not ids:
            return {}
        try:
            groups = self.overview.portfolio.coverage_preview_groups(
                self.connection, kind, ids, query, as_of=as_of
            )
            return SQLiteCoverageAttentionReader(self.coverage).previews_for_groups(
                self.connection,
                groups,
                as_of=as_of,
                include_history=(
                    query.status != "active"
                    if kind == "property"
                    else query.relationship_scope != "current"
                ),
            )
        except DBAPIError as error:
            raise OperatorSectionUnavailable("Coverage source could not be read safely.") from error

    def coverage_facts(self, subject, area, *, as_of):
        if self.coverage is None:
            raise OperatorSectionUnavailable("Coverage sources are not configured.")
        try:
            return self.coverage.facts(self.connection, subject, area, as_of=as_of)
        except DBAPIError as error:
            raise OperatorSectionUnavailable("Coverage source could not be read safely.") from error

    def coverage_review(self, subject, area):
        table = OperatorCoverageReviewModel.__table__
        return (
            self.connection.execute(
                select(table)
                .where(
                    table.c.subject_kind == subject.kind,
                    table.c.subject_id == subject.id,
                    table.c.area == area,
                )
                .order_by(literal_column("rowid").desc())
                .limit(1)
            )
            .mappings()
            .first()
        )

    def coverage_reviews(self, subject, area, *, limit=20):
        table = OperatorCoverageReviewModel.__table__
        return list(
            self.connection.execute(
                select(table)
                .where(
                    table.c.subject_kind == subject.kind,
                    table.c.subject_id == subject.id,
                    table.c.area == area,
                )
                .order_by(literal_column("rowid").desc())
                .limit(limit)
            )
            .mappings()
            .all()
        )

    def coverage_operation(self, key):
        table = OperatorCoverageReviewModel.__table__
        return (
            self.connection.execute(select(table).where(table.c.idempotency_key == key))
            .mappings()
            .first()
        )

    def insert_coverage_review(self, value):
        self.connection.execute(OperatorCoverageReviewModel.__table__.insert().values(**value))

    def search_sources(self):
        if self.search is None:
            raise OperatorUnavailable("Metadata search is not configured.")
        return self.search.definitions

    def search_group(self, kind, term, window):
        if self.search is None:
            raise OperatorSectionUnavailable("Metadata search is not configured.")
        try:
            return self.search.reader(kind).search(self.connection, term, window)
        except DBAPIError as error:
            raise OperatorSectionUnavailable("Metadata source could not be read safely.") from error

    def owner_directory(self, query, *, as_of, after):
        if self.overview is None:
            raise OperatorUnavailable("Owner directory source is unavailable.")
        return self.overview.portfolio.owners(self.connection, query, as_of=as_of, after=after)

    def context_identity(self, subject, *, as_of):
        if self.overview is None:
            raise OperatorUnavailable("Portfolio context source is unavailable.")
        return self.overview.portfolio.identity(self.connection, subject, as_of=as_of)

    def context_collection(self, section, subject, window, *, property_links_only=False):
        if self.overview is None:
            raise OperatorSectionUnavailable("Context sources are not configured.")
        try:
            return self.overview.page(
                self.connection, section, subject, window, property_links_only=property_links_only
            )
        except DBAPIError as error:
            raise OperatorSectionUnavailable("Context source could not be read safely.") from error

    def context_money(self, subject, query, *, as_of, identity):
        if self.overview is None or self.money_reader is None:
            raise OperatorSectionUnavailable("Money context is not configured.")
        try:
            properties = self.overview.portfolio.property_scope(
                self.connection, subject, as_of=as_of
            )
            return self.money_reader.summary(
                self.connection, query, as_of=as_of, identity=identity, property_scope=properties
            )
        except (DBAPIError, MoneyBusy, MoneyUnavailable) as error:
            raise OperatorSectionUnavailable("Recorded money could not be read safely.") from error

    def money_summary(self, query, *, as_of, identity):
        if self.money_reader is None:
            raise OperatorUnavailable("Recorded money source is unavailable.")
        return self.money_reader.summary(self.connection, query, as_of=as_of, identity=identity)

    def task_previews(self, entity_type, entity_ids, *, as_of, limit=10):
        if self.task_reader is None:
            raise OperatorUnavailable("Task preview source is unavailable.")
        return self.task_reader.previews_for_related_entities(
            self.connection, entity_type, entity_ids, now=as_of, limit_per_parent=limit
        )

    def property_directory(self, query, *, as_of, after):
        if self.directory_reader is None:
            raise OperatorUnavailable("Property directory source is unavailable.")
        return self.directory_reader.properties(self.connection, query, as_of=as_of, after=after)

    def property_calendar_signature(self, as_of):
        if self.directory_reader is None:
            raise OperatorUnavailable("Property directory source is unavailable.")
        return self.directory_reader.calendar_signature(self.connection, as_of)

    def source_marker(self):
        return self.marker.marker(self.connection)

    def preferences(self, scope_id: str = "workspace"):
        t = OperatorPreferenceModel.__table__
        row = self.connection.execute(select(t).where(t.c.id == scope_id)).mappings().first()
        if row is None:
            return Preferences()
        return Preferences(
            appearance=row["appearance"],
            destination_order=json.loads(row["destination_order"]),
            hidden_destination_ids=json.loads(row["hidden_destination_ids"]),
            revision=row["revision"],
            updated_at=row["updated_at"],
        )

    def save_preferences(self, value, scope_id: str = "workspace"):
        values = {
            **value.model_dump(),
            "id": scope_id,
            "destination_order": canonical(value.destination_order),
            "hidden_destination_ids": canonical(value.hidden_destination_ids),
        }
        table = OperatorPreferenceModel.__table__
        if value.revision == 1:
            self.connection.execute(table.insert().values(**values))
        else:
            self.connection.execute(update(table).where(table.c.id == scope_id).values(**values))

    def operation(self, key):
        return (
            self.connection.execute(
                select(OperatorOperationModel.__table__).where(
                    OperatorOperationModel.idempotency_key == key
                )
            )
            .mappings()
            .first()
        )

    def insert_operation(self, value):
        self.connection.execute(OperatorOperationModel.__table__.insert().values(**value))

    def recovery(self, record_id):
        return (
            self.connection.execute(
                select(OperatorRecoveryModel.__table__).where(OperatorRecoveryModel.id == record_id)
            )
            .mappings()
            .first()
        )

    def save_recovery(self, value):
        table = OperatorRecoveryModel.__table__
        if value["revision"] == 1:
            self.connection.execute(table.insert().values(**value))
        else:
            self.connection.execute(update(table).where(table.c.id == value["id"]).values(**value))

    def active_recovery_count(self, *, owner_member_id: str | None = None):
        predicates = [OperatorRecoveryModel.status.in_(("active", "outcome_unknown"))]
        if owner_member_id is not None:
            predicates.append(OperatorRecoveryModel.owner_member_id == owner_member_id)
        return self.connection.execute(
            select(func.count()).select_from(OperatorRecoveryModel).where(*predicates)
        ).scalar_one()

    def recovery_page(
        self,
        *,
        limit,
        after,
        owner_member_id: str | None = None,
        orphaned_owner_ids: tuple[str, ...] | None = None,
    ):
        t = OperatorRecoveryModel.__table__
        if orphaned_owner_ids is not None:
            if not orphaned_owner_ids:
                return 0, []
            predicates = [
                t.c.status == "outcome_unknown",
                t.c.owner_member_id.in_(orphaned_owner_ids),
            ]
        else:
            predicates = [t.c.status.in_(("active", "outcome_unknown"))]
            if owner_member_id is not None:
                predicates.append(t.c.owner_member_id == owner_member_id)
        total = self.connection.execute(
            select(func.count()).select_from(t).where(*predicates)
        ).scalar_one()
        if after:
            predicates.append(
                (t.c.saved_at < after[0]) | ((t.c.saved_at == after[0]) & (t.c.id < after[1]))
            )
        rows = (
            self.connection.execute(
                select(
                    t.c.id,
                    t.c.form_key,
                    t.c.schema_version,
                    t.c.revision,
                    t.c.status,
                    t.c.saved_at,
                    t.c.expires_at,
                    t.c.source_kind,
                    t.c.source_id,
                    t.c.base_source_revision,
                    t.c.owner_member_id,
                    func.substr(
                        func.coalesce(
                            func.json_extract(t.c.payload_json, "$.displayName"),
                            func.json_extract(t.c.payload_json, "$.title"),
                        ),
                        1,
                        160,
                    ).label("label"),
                )
                .where(*predicates)
                .order_by(t.c.saved_at.desc(), t.c.id.desc())
                .limit(limit + 1)
            )
            .mappings()
            .all()
        )
        return total, rows

    def active_recoveries_for_owner(self, owner_member_id: str) -> list[dict]:
        t = OperatorRecoveryModel.__table__
        rows = (
            self.connection.execute(
                select(t)
                .where(t.c.owner_member_id == owner_member_id, t.c.status == "active")
                .order_by(t.c.saved_at.asc(), t.c.id.asc())
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    def upsert_member_profile(
        self,
        member_id: str,
        display_name: str,
        status_label: str,
        *,
        timestamp: str,
    ) -> None:
        archived_at = timestamp if status_label == "former" else None
        self.connection.execute(
            text(
                "INSERT INTO workspace_member_profiles ("
                "member_id, display_name, status_label, created_at, updated_at, archived_at"
                ") VALUES (:mid, :name, :label, :ts, :ts, :archived) "
                "ON CONFLICT(member_id) DO UPDATE SET "
                "display_name=excluded.display_name, "
                "status_label=excluded.status_label, "
                "updated_at=excluded.updated_at, "
                "archived_at=CASE "
                "WHEN excluded.status_label='former' THEN coalesce(workspace_member_profiles.archived_at, excluded.archived_at) "
                "ELSE NULL END"
            ),
            {
                "mid": member_id,
                "name": display_name,
                "label": status_label,
                "ts": timestamp,
                "archived": archived_at,
            },
        )

    def validate_recovery(self, value):
        return self.references.validate(self.connection, value)

    def attempt_fingerprint(self, value, key):
        return self.references.attempt_fingerprint(value, key, connection=self.connection)

    def attempt_closed(self, value, key):
        from app.platform.attempt_fences import CommandAttemptFenceModel as Fence

        return (
            self.connection.scalar(
                select(Fence.id).where(
                    Fence.receipt_table == self.references.attempt_namespace(value["form_key"]),
                    Fence.attempt_key == key,
                )
            )
            is not None
        )

    def close_attempt(self, value, instant):
        from app.platform.attempt_fences import CommandAttemptFenceModel
        from app.modules.operator.domain.models import OperatorConflict
        from uuid import uuid4

        binding = self.references.commands.get(value["form_key"])
        if binding and binding.family == "ai_external":
            raise OperatorConflict(
                "This submission may have external effects. Check its result before discarding or editing."
            )
        if value["form_key"] in {"file.upload", "inspection.evidence.attach"}:
            raise OperatorConflict("Check this file submission before discarding or editing.")
        self.connection.execute(
            CommandAttemptFenceModel.__table__.insert().values(
                id=str(uuid4()),
                attempt_key=value["attempt_key"],
                receipt_table=self.references.attempt_namespace(value["form_key"]),
                recovery_id=value["id"],
                form_key=value["form_key"],
                request_fingerprint=value["request_fingerprint"],
                created_at=instant.isoformat(),
            )
        )

    def resolve_attempt(self, value):
        from app.modules.operator.application.command_forms import COMMAND_SCHEMAS

        if value["form_key"] in COMMAND_SCHEMAS:
            return self.references.resolve_attempt(
                self.connection,
                value["form_key"],
                value["attempt_key"],
                value["request_fingerprint"],
                source_id=value["source_id"],
            )
        return self.references.resolve_attempt(
            self.connection, value["form_key"], value["attempt_key"], value["request_fingerprint"]
        )

    def _latest_recovery_operation(self, record_id: str):
        op_table = OperatorOperationModel.__table__
        return (
            self.connection.execute(
                select(op_table)
                .where(
                    op_table.c.entity_type == "operator_recovery",
                    op_table.c.entity_id == record_id,
                )
                .order_by(op_table.c.resulting_revision.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )

    def _preserved_fields_match_latest(self, value, payload) -> bool:
        latest = self._latest_recovery_operation(value["id"])
        if latest is None or latest["resulting_revision"] != value["revision"]:
            return False
        prior = json.loads(latest["result_json"])
        preserved = {
            api: stored
            for api, stored in RECOVERY_FIELDS.items()
            if api not in {"requestFingerprint"}
        }
        return (
            all(prior.get(api) == value[stored] for api, stored in preserved.items())
            and prior.get("payload") == payload
        )

    def resolve_remediation_outcome(self, value):
        """Return (receipt_dict, authoritative_fingerprint) if a matching committed outcome exists."""
        if value.get("status") not in {"outcome_unknown", "reconciled"}:
            return None
        attempt_key = value.get("attempt_key")
        if attempt_key is None:
            return None
        try:
            identifier(attempt_key)
            payload = portable_json(value["payload_json"])
            if validate_payload(value["form_key"], value["schema_version"], payload) != payload:
                return None
            if value["source_id"] is not None:
                source_identifier(value["source_kind"], value["source_id"])
            if utc(value["expires_at"]) != utc(value["saved_at"]) + timedelta(days=30):
                return None
            if self.attempt_closed(value, attempt_key):
                return None
            if not self._preserved_fields_match_latest(value, payload):
                return None
        except ValueError, TypeError, KeyError, AttributeError:
            return None

        binding = self.references.commands.get(value["form_key"])
        if binding is not None:
            return self._resolve_bound_remediation_outcome(value, payload, binding)
        return self._resolve_legacy_remediation_outcome(value, payload)

    def _resolve_bound_remediation_outcome(self, value, payload, binding):
        try:
            _validate_command_identity(value, binding)
            outcome = binding.reader.outcome(
                self.connection, value["attempt_key"], family=binding.family
            )
            if outcome is None or outcome.action != binding.receipt_action:
                return None
            if binding.source_kind is not None and outcome.source_id != value["source_id"]:
                return None
            fp_payload = (
                binding.fingerprint_payload(self.connection, value["source_id"], payload)
                if binding.fingerprint_payload is not None
                else payload
            )
            calculated = binding.fingerprint(value["source_id"], fp_payload, value["attempt_key"])
            if outcome.request_fingerprint != calculated:
                return None
            receipt = receipt_projection(outcome, binding.result_kind, value["attempt_key"])
            return receipt, outcome.request_fingerprint
        except ValueError, TypeError, KeyError, AttributeError:
            return None

    def _resolve_legacy_remediation_outcome(self, value, payload):
        form_key = value["form_key"]
        attempt_key = value["attempt_key"]
        recomputed = None
        if hasattr(self.references, "_standalone_fingerprint"):
            try:
                recomputed = self.references._standalone_fingerprint(form_key, payload, attempt_key)
            except OperatorError, ValueError, TypeError, KeyError:
                return None
        req_fp = recomputed if recomputed is not None else value.get("request_fingerprint")
        if not isinstance(req_fp, str) or not re.fullmatch("[0-9a-f]{64}", req_fp):
            return None
        try:
            receipt = self.references.resolve_attempt(
                self.connection, form_key, attempt_key, req_fp
            )
        except OperatorConflict, ValueError, TypeError, KeyError:
            return None
        return (receipt, req_fp) if receipt is not None else None

    def close_attempt_for_quarantine(self, value, instant):
        """Close an uncommitted open attempt fence when quarantining a recovery record."""
        attempt_key = value.get("attempt_key")
        if not isinstance(attempt_key, str):
            return None
        try:
            identifier(attempt_key)
        except ValueError:
            return None
        raw_fp = value.get("request_fingerprint")
        req_fp = (
            raw_fp
            if isinstance(raw_fp, str) and re.fullmatch("[0-9a-f]{64}", raw_fp)
            else hashlib.sha256(
                f"quarantined:{value['id']}:{attempt_key}:{raw_fp or ''}".encode()
            ).hexdigest()
        )
        try:
            receipt_table = self.references.attempt_namespace(value["form_key"])
        except KeyError:
            return None
        if self.attempt_closed(value, attempt_key):
            return None
        owner = LocalBase.metadata.tables.get(receipt_table)
        if owner is None:
            owner = table(receipt_table, column("idempotency_key"))
        committed = self.connection.execute(
            select(owner.c.idempotency_key).where(owner.c.idempotency_key == attempt_key).limit(1)
        ).first()
        if committed is not None:
            return None
        self.connection.execute(
            CommandAttemptFenceModel.__table__.insert().values(
                id=str(uuid4()),
                attempt_key=attempt_key,
                receipt_table=receipt_table,
                recovery_id=value["id"],
                form_key=value["form_key"],
                request_fingerprint=req_fp,
                created_at=instant.isoformat(),
            )
        )
        return attempt_key, req_fp

    def record_change(self, **change):
        reason = change.pop("reason", "Operator support record changed.")
        self.recorder.record_change(
            self.connection.connection.driver_connection,
            reason=reason,
            **change,
        )

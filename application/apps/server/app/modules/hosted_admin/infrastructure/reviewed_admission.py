"""Serialized Admin review, authorization and lost-response recovery."""

from hashlib import sha256
import json
from typing import Literal
from uuid import UUID, uuid4, uuid5

from app.modules.hosted_admin.infrastructure.provision_progress import progress
from sqlalchemy import text
from pydantic import field_validator

from app.modules.hosted_admin.application.errors import (
    AdminConflictError,
    AdminControlError,
    AdminUnavailableError,
)
from app.modules.hosted_admin.application.pilot_contracts import (
    AdminCommand,
    AdmissionCommitment,
    CreateAssignment,
    ResourceCeiling,
)
from app.modules.hosted_admin.infrastructure.admin_control import (
    AssignmentContext,
    AuditEntry,
    record_audit,
)
from app.modules.hosted_admin.infrastructure.automation import Profile, inventory_checks
from app.modules.hosted_admin.infrastructure.capacity_store import (
    load_capacity_state,
    evaluate_admission,
)
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import (
    CanonicalId,
    Contract,
    DeploymentScope,
    DisplayName,
    EmailAddress,
    PublicSlug,
)
from app.platform.sqlite_engine import immediate_transaction

REVIEW_MS = 900_000
REFRESH_MS = 50_000
MAX_REVIEWS = 30


class Pair(Contract):
    operationId: CanonicalId
    idempotencyKey: CanonicalId


class Draft(Pair):
    displayName: DisplayName
    slug: PublicSlug
    email: EmailAddress
    supportContact: EmailAddress
    initialData: Literal["empty", "synthetic"]
    releaseId: CanonicalId

    @field_validator("displayName", "email", "supportContact", "slug", mode="before")
    @classmethod
    def normalize(cls, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("A value is required.")
        return value.strip()


class Authorization(Draft):
    reviewRef: CanonicalId
    automaticInvite: Literal[True]
    localConfirmation: bool = False

    @field_validator("automaticInvite", mode="before")
    @classmethod
    def authorize(cls, value):
        if value is not True:
            raise ValueError("Explicit authorization is required.")
        return value


def _hash(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _conflict():
    return AdminConflictError(
        "review_conflict", "The assignment or eligibility changed. Review again."
    )


def _blocked():
    return AdminUnavailableError(
        "setup_unavailable", "Verify provisioning prerequisites before creating."
    )


def free_commitment(budget):
    def tree(value):
        return ResourceCeiling(bytes=value.byte_ceiling, inodes=value.inode_ceiling)

    return AdmissionCommitment(
        warm_memory_bytes=budget.memory_bytes,
        cpu_millis=budget.cpu_millicores,
        workspace=tree(budget.trees.workspace),
        control=tree(budget.trees.control),
        scratch=tree(budget.trees.scratch),
    )


def _result(db, op):
    row = db.execute(
        text("SELECT operator_id,revision,state FROM operations WHERE operation_id=:op"), {"op": op}
    ).one()
    return dict(
        progress=progress(db, op),
        operationId=op,
        operatorId=row.operator_id,
        revision=row.revision,
        state=row.state,
        statusLocation=f"/api/admin/operations/{op}",
    )


def _reviewed_release(db, scope, qualification, draft):
    inventory = inventory_checks(db, scope)
    meta = db.execute(text("SELECT public_base_domain,login_origin FROM control_meta")).one()
    if any(inventory.values()) or tuple(meta) != (scope.domain, f"https://login.{scope.domain}"):
        raise _blocked()
    if draft.slug == "demo":
        raise AdminControlError("reserved_slug", "Choose another workspace slug.", status=422)
    email_lower = draft.email.strip().lower()
    if scope.profile is Profile.LOCAL and not email_lower.endswith("@example.invalid"):
        raise AdminControlError("local_email", "Use an example.invalid test address.", status=422)
    eligible_emails = {e.strip().lower() for e in qualification.eligible_emails}
    if email_lower not in eligible_emails:
        raise AdminControlError(
            "ineligible", "Confirm this address is an eligible sign-in account.", status=422
        )
    release = next(
        (item for item in qualification.releases if item.release_id == draft.releaseId), None
    )
    row = db.execute(
        text(
            "SELECT artifact_digest,artifact_ref,revision FROM qualified_releases "
            "WHERE release_id=:id AND component='operator' AND state='qualified'"
        ),
        {"id": draft.releaseId},
    ).first()
    if not release or not row or row.artifact_digest != release.digest:
        raise _conflict()
    if draft.initialData == "synthetic" and not (release.seed_digest and release.seed_bytes):
        raise AdminControlError(
            "sample_unavailable", "Sample portfolio unavailable for this release.", status=422
        )
    return release, row


def _check_changes(row, decision):
    previous = json.loads(row.decision_hashes)
    if previous != decision:
        changes = ", ".join(k for k, v in decision.items() if previous.get(k) != v)
        raise AdminConflictError(
            "review_changed", f"Changed since review: {changes}. Review again."
        )


class Admission:
    def __init__(self, control, actor):
        self.control = control
        self.actor = actor
        self.scope = control.provisioning
        self.qualification = control.qualification
        if not self.scope or self.scope.deployment_id != actor.deployment_id:
            raise _blocked()

    def _start(self, db):
        self.now = self.control.clock()
        self.meta = self.control.verify_actor(db, self.actor, now=self.now, sensitive=True)

    def _audit(self, db, action, **facts):
        record_audit(
            db,
            AuditEntry(
                actor_ref=f"admin:{self.actor.principal_id}",
                action=action,
                operator_id=None,
                operation_id=None,
                recorded_at=self.now,
                safe_facts=facts,
            ),
        )

    def _find(self, db, pair):
        rows = (
            db.execute(
                text(
                    "SELECT * FROM admission_attempts WHERE operation_id=:op OR idempotency_key=:key"
                ),
                {"op": pair.operationId, "key": pair.idempotencyKey},
            )
            .mappings()
            .all()
        )
        if not rows:
            return None
        row = rows[0]
        if (
            len(rows) != 1
            or row.operation_id != pair.operationId
            or row.idempotency_key != pair.idempotencyKey
            or row.deployment_id != self.scope.deployment_id
            or row.profile != self.scope.profile
            or row.principal_id != self.actor.principal_id
        ):
            raise _conflict()
        return row

    def _prepare(self, db, draft):
        q = self.qualification
        if not q or not q.available(self.scope, self.now, db):
            raise _blocked()
        release, record = _reviewed_release(db, self.scope, q, draft)
        state = load_capacity_state(db)
        if (
            state
            and self.now - state.snapshot.observed_at >= state.profile.maximum_observation_age_ms
        ):
            raise AdminUnavailableError(
                "stale_capacity", "Refresh the expired host capacity measurement."
            )
        policy = (
            db.execute(
                text(
                    "SELECT * FROM workspace_policies "
                    "WHERE plan_code='pilot' AND policy_version=1 AND is_test_only=0"
                )
            )
            .mappings()
            .first()
        )
        if not state or not policy:
            raise _blocked()
        if len(state.snapshot.commitments) >= q.route_slots:
            raise AdminConflictError("routes_full", "No workspace route is available.")
        seed = release.seed_digest if draft.initialData == "synthetic" else None
        namespace = UUID(draft.operationId)
        payload = CreateAssignment(
            operator_id=str(uuid5(namespace, "operator")),
            workspace_id=str(uuid5(namespace, "workspace")),
            display_name=draft.displayName,
            slug=draft.slug,
            email=draft.email,
            support_contact=draft.supportContact,
            release_id=draft.releaseId,
            policy_id=policy.policy_id,
            admission_commitment=free_commitment(state.free_budget),
            initial_data=draft.initialData,
            seed_bundle=f"synthetic-demo-v1:{seed}" if seed else None,
        )
        key = self.control.validate_create_inputs(db, payload)
        context = self._context(db, draft, payload, key)
        ledger = db.execute(
            text("SELECT operator_id,revision FROM capacity_commitments ORDER BY operator_id")
        ).all()
        decision = {
            "registry": _hash(self.meta.registry_generation),
            "host qualification": _hash([q.host_id, q.revision, q.route_slots]),
            "release": _hash(list(record)),
            "sample bundle": _hash([seed, release.seed_bytes if seed else None]),
            "Free terms": _hash(dict(policy)),
            "capacity profile": _hash(state.profile.model_dump()),
            "reservation requirements": _hash(state.free_budget.model_dump()),
            "commitments": _hash([tuple(item) for item in ledger]),
        }
        return context, decision, record.artifact_ref, policy.backup_interval_seconds

    def _context(self, db, draft, payload, key):
        decision, reserved = evaluate_admission(
            db,
            operator_id=payload.operator_id,
            requested_commitment=payload.admission_commitment,
            now=self.now,
        )
        if decision.status == "insufficient":
            raise AdminConflictError(
                "capacity_insufficient",
                "Insufficient capacity for another workspace.",
                limiting_resources=decision.limiting_resources,
            )
        if decision.status != "within_candidate_envelope":
            raise _blocked()
        intent = CommandIntent[CreateAssignment](
            deployment_id=self.actor.deployment_id,
            scope=DeploymentScope(),
            kind="create_assignment",
            expected_revision=self.meta.registry_generation,
            access_epoch=1,
            payload=payload,
        )
        command = AdminCommand(
            operation_id=draft.operationId,
            idempotency_key=draft.idempotencyKey,
            intent=intent,
            request_hash=semantic_hash(intent),
        )
        return AssignmentContext(
            self.actor,
            command,
            self.scope.deployment_id,
            key,
            reserved,
            decision.expected_snapshot_revision,
            self.now,
            automatic=True,
        )

    def _reserve_review(self, db, draft, decision):
        params = dict(
            op=draft.operationId,
            key=draft.idempotencyKey,
            actor=self.actor.principal_id,
            deployment=self.scope.deployment_id,
            profile=self.scope.profile.value,
            ref=str(uuid4()),
            draft=_hash(draft.model_dump()),
            decision=json.dumps(decision),
            now=self.now,
            expires=self.now + REVIEW_MS,
        )
        if db.scalar(
            text("SELECT 1 FROM operations WHERE operation_id=:op OR idempotency_key=:key"), params
        ):
            raise _conflict()
        count = db.scalar(
            text(
                "SELECT count(*) FROM admission_attempts WHERE principal_id=:actor "
                "AND created_at > :now-60000"
            ),
            params,
        )
        if count >= MAX_REVIEWS:
            raise AdminControlError(
                "review_limit", "Wait a minute before reviewing again.", status=429
            )
        db.execute(
            text(
                "INSERT INTO admission_attempts (operation_id,idempotency_key,principal_id,"
                "deployment_id,profile,review_ref,draft_hash,decision_hashes,created_at,expires_at,state) "
                "VALUES (:op,:key,:actor,:deployment,:profile,:ref,:draft,:decision,:now,:expires,'open')"
            ),
            params,
        )
        self._audit(db, "review_assignment", attempt=draft.operationId)
        return params["ref"]

    def preview(self, data):
        draft = Draft.model_validate(data)
        with immediate_transaction(self.control.engine) as db:
            self._start(db)
            row = self._find(db, draft)
            _, decision, release, backup = self._prepare(db, draft)
            if row and (
                row.state != "open"
                or row.expires_at <= self.now
                or json.loads(row.decision_hashes) != decision
                or row.draft_hash != _hash(draft.model_dump())
            ):
                raise _conflict()
            ref = row.review_ref if row else self._reserve_review(db, draft, decision)
            local = self.scope.profile is Profile.LOCAL
            url = (
                f"http://{draft.slug}.localhost:18803"
                if local
                else f"https://{draft.slug}.{self.scope.domain}"
            )
            return dict(
                reviewRef=ref,
                workspaceUrl=url,
                release=release,
                backupSeconds=backup,
                environment=self.scope.profile.value,
                **draft.model_dump(),
            )

    def create(self, data):
        request = Authorization.model_validate(data)
        if request.localConfirmation != (self.scope.profile is Profile.LOCAL):
            raise AdminControlError(
                "confirmation_required", "Confirm the assignment for this environment.", status=422
            )
        draft = Draft.model_validate(
            request.model_dump(exclude={"automaticInvite", "reviewRef", "localConfirmation"})
        )
        with immediate_transaction(self.control.engine) as db:
            self._start(db)
            row = self._find(db, draft)
            if (
                not row
                or row.draft_hash != _hash(draft.model_dump())
                or row.review_ref != request.reviewRef
            ):
                raise _conflict()
            if row.state == "committed":
                return _result(db, draft.operationId)
            if row.state != "open" or row.expires_at <= self.now:
                raise _conflict()
            context, decision, _, _ = self._prepare(db, draft)
            _check_changes(row, decision)
            self.control.persist_assignment(db, context)
            self._queue(db, row, context)
            return _result(db, draft.operationId)

    def _queue(self, db, row, context):
        payload = context.command.intent.payload
        db.execute(
            text("UPDATE admission_attempts SET state='committed' WHERE operation_id=:id"),
            {"id": row.operation_id},
        )
        db.execute(
            text("""INSERT INTO provisioning_jobs
            (operation_id,deployment_id,profile,operator_id,workspace_id,host_id,mode,
            assignment_revision,access_epoch,release_id,seed_digest,authorization_ref,
            stage,state,attempt,next_due_at,fence,revision)
            VALUES (:op,:deployment,:profile,:operator,:workspace,:host,'automatic',1,1,
            :release,:seed,:ref,'reserve','pending',0,:now,0,1)"""),
            dict(
                op=row.operation_id,
                deployment=row.deployment_id,
                profile=row.profile,
                operator=payload.operator_id,
                workspace=payload.workspace_id,
                host=self.qualification.host_id,
                release=payload.release_id,
                seed=payload.seed_bundle.split(":")[1] if payload.seed_bundle else None,
                ref=row.review_ref,
                now=self.now,
            ),
        )
        self._audit(db, "authorize_automatic_invite", attempt=row.operation_id)

    def resolve(self, data):
        pair = Pair.model_validate(data)
        with immediate_transaction(self.control.engine) as db:
            self._start(db)
            row = self._find(db, pair)
            if not row:
                raise _conflict()
            if row.state == "committed":
                return _result(db, pair.operationId)
            if row.state == "open":
                db.execute(
                    text("UPDATE admission_attempts SET state='closed' WHERE operation_id=:op"),
                    {"op": pair.operationId},
                )
                self._audit(db, "close_assignment_attempt", attempt=pair.operationId)
            return {"state": "closed"}

    def refresh(self, data):
        if data:
            raise AdminControlError("invalid_request", "No capacity overrides allowed.", status=422)
        with immediate_transaction(self.control.engine) as db:
            self._start(db)
            result = db.execute(
                text("""INSERT INTO capacity_refresh_requests
                (deployment_id,requested_at,snapshot_revision)
                VALUES (:deployment,:now,COALESCE((SELECT snapshot_revision FROM capacity_snapshots),0))
                ON CONFLICT(deployment_id) DO UPDATE SET requested_at=:now,
                snapshot_revision=excluded.snapshot_revision WHERE requested_at<=:before"""),
                dict(
                    deployment=self.scope.deployment_id, now=self.now, before=self.now - REFRESH_MS
                ),
            )
            if result.rowcount:
                self._audit(db, "request_capacity_refresh")
            return {"state": "pending"}


def qualification_summary(control, status, releases, capacity):
    q = control.qualification
    if q is None:
        return
    pins = {item.release_id: item for item in q.releases}
    compatible = [
        r
        for r in releases
        if r.release_id in pins and pins[r.release_id].digest == r.artifact_digest
    ]
    compatible.sort(key=lambda r: list(pins).index(r.release_id))
    releases[:] = compatible
    status.update(
        automationMode="review",
        workerHealth="verified" if q.worker_verified else "unverified",
        samples={
            r.release_id: pins[r.release_id].seed_bytes
            for r in releases
            if pins[r.release_id].seed_digest and pins[r.release_id].seed_bytes
        },
    )
    if not releases:
        status["blockers"].append("Install a compatible qualified Operator release.")
    if capacity and len(capacity.snapshot.commitments) >= q.route_slots:
        status["blockers"].append("No workspace route is available.")
    if status["samples"]:
        status["seedOptions"].append("synthetic")


def reviewed_result(control, actor, op):
    with control.engine.connect() as db:
        row = db.execute(
            text(
                "SELECT principal_id,deployment_id,profile,state FROM admission_attempts "
                "WHERE operation_id=:op"
            ),
            {"op": op},
        ).first()
        if row is None:
            return None
        if (
            row.deployment_id != actor.deployment_id
            or not control.provisioning
            or row.profile != control.provisioning.profile
            or (row.state != "committed" and row.principal_id != actor.principal_id)
        ):
            raise AdminControlError("operation_not_found", "Operation not found.", status=404)
        if row.state == "committed":
            result = _result(db, op)
            from app.modules.hosted_admin.infrastructure.invitation_delivery import latest, summary

            mail = latest(db, op, control.provisioning)
            if mail:
                delivery = summary(mail, control.clock())
                delivery["reissue"] = delivery["reissue"] and control.sender_key is not None
                delivery["inbox"] = delivery["inbox"] and control.inbox is not None
                result["progress"]["delivery"] = delivery
            return result
        return {"state": row.state}

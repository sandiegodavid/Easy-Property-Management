"""Stable source lifecycle requests for an initially disabled, revision-one workspace."""

from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import text

from app.modules.hosted_access.application.central_login import ClaimSourceReceipt
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.application.source_contracts import Claim, Enable, SourceCommand
from app.modules.hosted_access.infrastructure.automatic_claim import Receipt
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope


def command(row, enable):
    payload = (
        Enable(readiness_proof_ref=row.claim_hash)
        if enable
        else Claim(
            invitation_id=row.invitation,
            verified_identity_ref=row.claim_id,
            readiness_proof_ref=row.claim_hash,
        )
    )
    intent = SourceCommand.model_fields["intent"].annotation.model_validate(
        dict(
            deployment_id=row.deployment,
            scope=WorkspaceScope(operator_id=row.operator, workspace_id=row.workspace_id),
            kind=payload.action,
            expected_revision=2 if enable else 1,
            access_epoch=row.epoch,
            payload=payload,
        )
    )
    identifier = str(uuid5(UUID(row.claim_id), "enable")) if enable else row.claim_id
    return SourceCommand(
        operation_id=identifier,
        idempotency_key=identifier,
        intent=intent,
        request_hash=semantic_hash(intent),
    )


def checked(row, request, outcome):
    if outcome is None:
        return None
    result = outcome.result
    if (
        outcome.operation != request.reference()
        or result is None
        or result.access_epoch != row.epoch
        or result.effective_enabled != (request.intent.kind == "enable")
        or outcome.revision != request.intent.expected_revision + 1
    ):
        raise ProviderDenied()
    return Receipt(
        row.claim_id, row.claim_hash, result.effective_enabled, outcome.revision, result.receipt_ref
    )


class ManagedSource:
    def __init__(self, directory, signer, clock):
        self.signer, self.clock = signer, clock
        self.directory = directory

    def _projection(self, row, revision):
        binding = self.directory.registry.by_operator(row.operator)
        if (
            (row.subject is not None and binding.subject != row.claim_subject)
            or binding.issuer != row.issuer
            or binding.scope.workspace_id != row.workspace_id
            or binding.target_origin != row.origin
            or binding.deployment_id != row.deployment
            or binding.assignment_revision != revision
            or binding.access_epoch != row.epoch
        ):
            raise ProviderUnavailable()
        return binding

    def _execute(self, row, req):
        from app.modules.hosted_access.infrastructure.claim_grant import sign

        return self.directory.execute_control(req, sign(self.signer, row, req, self.clock()))

    def bind(self, row):
        self._projection(row, row.rev)
        req = command(row, False)
        return checked(row, req, self._execute(row, req))

    def lookup(self, row):
        req = command(row, False)
        return checked(row, req, self.directory.original_control(req))

    def original(self, row):
        outcome = self.lookup(row)
        if outcome is None:
            # Only a successful absent lookup reaches here. SourceLifecycle.execute
            # rechecks the receipt, disabled subject and revision under the writer fence.
            return self.bind(row)
        return outcome

    def activate(self, row):
        self._projection(row, row.rev + 1)
        req = command(row, True)
        result = self.directory.original_control(req) or self._execute(row, req)
        receipt = checked(row, req, result)
        binding = self._projection(row, row.rev + 1)
        observed = self.directory.inspect_projection(
            binding.model_copy(update=dict(assignment_revision=row.rev + 2))
        )
        if not observed.effective_enabled or observed.source_revision < receipt.revision:
            raise ProviderUnavailable()
        return receipt


@dataclass(frozen=True)
class _BreakGlassClaimRow:
    deployment: str
    operator: str
    workspace_id: str
    invitation: str
    claim_id: str
    claim_hash: str
    claim_subject: str
    email: str
    epoch: int
    rev: int
    desired_policy_id: str
    origin: str
    issuer: str
    expires: int


class BreakGlassSourceClaim:
    """SourceClaim adapter executing signed claim + enable on an Operator after break-glass rebind."""

    def __init__(self, engine, directory, signer, clock) -> None:
        self.engine = engine
        self.directory = directory
        self.signer = signer
        self.clock = clock

    def _load_row(
        self, operation_id: str, *, issuer: str | None = None, subject: str | None = None
    ) -> _BreakGlassClaimRow:
        with self.engine.connect() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT ic.operation_id, ic.idempotency_key, ic.request_hash, "
                        "ic.access_epoch, o.operator_id, o.workspace_id, o.email_key, "
                        "o.issuer, o.revision, o.desired_policy_id, o.workspace_slug, "
                        "c.deployment_id, c.public_base_domain, "
                        "i.invitation_id, i.expires_at, i.claimed_issuer, i.claimed_subject "
                        "FROM main.identity_commands ic "
                        "JOIN main.operators o ON o.operator_id = ic.operator_id "
                        "JOIN main.control_meta c ON c.id = 1 "
                        "JOIN main.invitations i ON i.operator_id = o.operator_id "
                        "  AND i.access_epoch = ic.access_epoch "
                        "  AND i.invitation_id = substr(ic.idempotency_key, length(ic.idempotency_key) - 35) "
                        "WHERE ic.operation_id = :op_id"
                    ),
                    {"op_id": operation_id},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ProviderDenied()
        resolved_subject = subject or row["claimed_subject"]
        resolved_issuer = issuer or row["claimed_issuer"] or row["issuer"]
        if not resolved_subject:
            raise ProviderDenied()
        return _BreakGlassClaimRow(
            deployment=str(row["deployment_id"]),
            operator=str(row["operator_id"]),
            workspace_id=str(row["workspace_id"]),
            invitation=str(row["invitation_id"]),
            claim_id=str(row["operation_id"]),
            claim_hash=str(row["request_hash"]),
            claim_subject=str(resolved_subject),
            email=str(row["email_key"]),
            epoch=int(row["access_epoch"]),
            rev=int(row["revision"]),
            desired_policy_id=str(row["desired_policy_id"]),
            origin=f"https://{row['workspace_slug']}.{row['public_base_domain']}",
            issuer=str(resolved_issuer),
            expires=int(row["expires_at"]),
        )

    def _execute(self, row: _BreakGlassClaimRow, req: SourceCommand):
        from app.modules.hosted_access.infrastructure.claim_grant import sign

        return self.directory.execute_control(req, sign(self.signer, row, req, self.clock()))

    def claim(
        self,
        *,
        operation_id: str,
        operator_id: str,
        issuer: str,
        subject: str,
        access_epoch: int,
    ) -> ClaimSourceReceipt:
        row = self._load_row(operation_id, issuer=issuer, subject=subject)
        if row.operator != operator_id or row.epoch != access_epoch or row.issuer != issuer:
            raise ProviderDenied()
        claim_req = command(row, False)
        claim_out = self._execute(row, claim_req)
        if (
            claim_out is None
            or claim_out.result is None
            or claim_out.result.access_epoch != access_epoch
        ):
            raise ProviderDenied()
        enable_req = command(row, True)
        enable_out = self._execute(row, enable_req)
        if (
            enable_out is None
            or enable_out.result is None
            or not enable_out.result.effective_enabled
            or enable_out.result.access_epoch != access_epoch
        ):
            raise ProviderDenied()
        return ClaimSourceReceipt(
            operation_id=operation_id,
            operator_id=operator_id,
            access_epoch=access_epoch,
            receipt_ref=enable_out.result.receipt_ref,
            member_id=str(uuid5(NAMESPACE_URL, f"primary-claim:{operation_id}")),
        )

    def original(self, operation_id: str) -> ClaimSourceReceipt | None:
        row = self._load_row(operation_id)
        enable_req = command(row, True)
        enable_out = self.directory.original_control(enable_req)
        if (
            enable_out is None
            or enable_out.result is None
            or not enable_out.result.effective_enabled
        ):
            return None
        return ClaimSourceReceipt(
            operation_id=operation_id,
            operator_id=row.operator,
            access_epoch=row.epoch,
            receipt_ref=enable_out.result.receipt_ref,
            member_id=str(uuid5(NAMESPACE_URL, f"primary-claim:{operation_id}")),
        )

"""Stable source lifecycle requests for an initially disabled, revision-one workspace."""

from uuid import UUID, uuid5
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

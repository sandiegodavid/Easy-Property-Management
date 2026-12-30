"""Compose peer-authenticated handoff dispatch with its owning process."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Event
from time import monotonic
from typing import TypedDict, Unpack

from app.modules.host_agent.application.dispatch import HostAgentDenied, HostAgentUnavailable
from app.modules.host_agent.infrastructure.identity_relay import (
    IdentityRelayCall,
    invoke_identity,
    serve_identity,
)
from app.modules.hosted_access.application.central_login import SourceLoginContext
from app.modules.hosted_access.application.handoff_channel import (
    AcknowledgeIssuance,
    ActivateMemberRouting,
    DestinationObservation,
    ExecuteExportsIncidentAction,
    ExecuteIntegrityRemediation,
    HandoffAccepted,
    InspectExports,
    InspectIntegrity,
    InspectSource,
    LookupIssuance,
    ObserveDestination,
    ObserveRecent,
    ReadContinuation,
    RecheckIntegrity,
    ReconcileRevocation,
    RefreshStatus,
    RequestUnitRefresh,
    ReserveHandoff,
    ReserveMemberRouting,
    SignedStatus,
    SyncMemberRouting,
)
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.platform.keyword_inputs import validate_keywords


class DestinationHandlers(TypedDict, total=False):
    lifecycle: object
    sessions: object
    inspector: object
    integrity_inspector: object
    integrity_rechecker: object
    integrity_remediator: object
    exports_inspector: object
    exports_incident_executor: object


def _check_deadline(deadline):
    if monotonic() >= deadline:
        raise ProviderUnavailable()


class DestinationDispatch:
    def __init__(self, owner, *, runtime, **options: Unpack[DestinationHandlers]):
        validate_keywords(DestinationHandlers, options)
        self.owner, self.runtime, self.lifecycle = owner, runtime, options.get("lifecycle")
        self.sessions = options.get("sessions")
        self.inspector = options.get("inspector")
        self.integrity_inspector = options.get("integrity_inspector")
        self.integrity_rechecker = options.get("integrity_rechecker")
        self.integrity_remediator = options.get("integrity_remediator")
        self.exports_inspector = options.get("exports_inspector")
        self.exports_incident_executor = options.get("exports_incident_executor")

    def __call__(self, request, *, deadline):
        _check_deadline(deadline)
        if not self.runtime.ready or not self.runtime.can_write:
            raise ProviderUnavailable()
        if isinstance(request, IdentityRelayCall) and self.lifecycle is not None:
            return self.lifecycle(request, deadline=deadline)
        handler = self._control_handler(request)
        if handler is not None:
            return handler(request)
        if not isinstance(request, (ObserveDestination, LookupIssuance, ObserveRecent)):
            raise ProviderDenied()
        if self.runtime.workspace_id != request.binding.scope.workspace_id:
            raise ProviderDenied()
        return self._dispatch_session(request)

    def _control_handler(self, request):
        table = {
            InspectSource: self._inspect_source,
            InspectIntegrity: self._inspect_integrity,
            RecheckIntegrity: self._recheck_integrity,
            ExecuteIntegrityRemediation: self._remediate_integrity,
            InspectExports: self._inspect_exports,
            ExecuteExportsIncidentAction: self._execute_exports_incident,
        }
        return table.get(type(request))

    def _inspect_source(self, request):
        if (
            self.inspector is None
            or self.runtime.workspace_id != request.binding.scope.workspace_id
        ):
            raise ProviderUnavailable()
        return self.inspector(request)

    def _inspect_integrity(self, request):
        if (
            self.integrity_inspector is None
            or self.runtime.workspace_id != request.binding.scope.workspace_id
        ):
            raise ProviderUnavailable()
        return self.integrity_inspector(request.binding)

    def _recheck_integrity(self, request):
        if (
            self.integrity_rechecker is None
            or self.runtime.workspace_id != request.binding.scope.workspace_id
        ):
            raise ProviderUnavailable()
        return self.integrity_rechecker(request.binding, request.modules)

    def _remediate_integrity(self, request):
        if (
            self.integrity_remediator is None
            or self.runtime.workspace_id != request.binding.scope.workspace_id
        ):
            raise ProviderUnavailable()
        return self.integrity_remediator(request)

    def _inspect_exports(self, request):
        if (
            self.exports_inspector is None
            or self.runtime.workspace_id != request.binding.scope.workspace_id
        ):
            raise ProviderUnavailable()
        return self.exports_inspector(request)

    def _execute_exports_incident(self, request):
        if (
            self.exports_incident_executor is None
            or self.runtime.workspace_id != request.binding.scope.workspace_id
        ):
            raise ProviderUnavailable()
        return self.exports_incident_executor(request)

    def _dispatch_session(self, request):
        if isinstance(request, ObserveDestination):
            binding, attempt, renewal = self.owner.observe(request.attempt_id)
            if binding != request.binding:
                raise ProviderDenied()
            return DestinationObservation(binding=binding, attempt=attempt, renewal=renewal)
        if isinstance(request, ObserveRecent):
            if self.sessions is None:
                raise ProviderUnavailable()
            result = self.sessions.observe_recent(request.challenge_id)
            if result.binding != request.binding:
                raise ProviderDenied()
            return result
        return self.owner.observe_receipt(request.receipt)


_CENTRAL_RETURN_REQUESTS = (
    ReadContinuation,
    ReserveHandoff,
    AcknowledgeIssuance,
    RequestUnitRefresh,
    RefreshStatus,
    ReconcileRevocation,
    ReserveMemberRouting,
    ActivateMemberRouting,
    SyncMemberRouting,
)


class CentralHandoffDispatch:
    """Use a single protected source binding per authenticated relay channel."""

    def __init__(
        self,
        owner,
        binding,
        *,
        session_authority=None,
        request_units=None,
        member_routing=None,
    ):
        self.request_units = request_units
        self.owner, self.binding = owner, binding
        self.session_authority = session_authority
        self.member_routing = member_routing

    def _request_units(self, request):
        if self.request_units is None:
            raise ProviderUnavailable()
        self.request_units(request.binding.scope.operator_id)
        return HandoffAccepted()

    def _dispatch_member_routing(self, request):
        if self.member_routing is None:
            raise ProviderUnavailable()
        if isinstance(request, ReserveMemberRouting):
            return self.member_routing.reserve(request)
        if isinstance(request, ActivateMemberRouting):
            return self.member_routing.activate(request)
        return self.member_routing.sync(request)

    def _dispatch_session_authority(self, request):
        if self.session_authority is None:
            raise ProviderUnavailable()
        if isinstance(request, ReconcileRevocation):
            self.session_authority.reconcile_revocation(request.binding, request.command)
            return HandoffAccepted()
        return SignedStatus(
            signed=self.session_authority.observe(
                request.binding,
                request.session_id,
                request.managed_session_id,
            )
        )

    def __call__(self, request, *, deadline):
        _check_deadline(deadline)
        if not isinstance(request, _CENTRAL_RETURN_REQUESTS):
            raise ProviderDenied()
        current = self.binding()
        binding_matches = request.binding == current or (
            isinstance(request, SyncMemberRouting)
            and request.primary_subject is not None
            and request.binding == current.model_copy(update={"subject": request.primary_subject})
        )
        if not binding_matches:
            raise ProviderDenied()
        if isinstance(request, (ReserveMemberRouting, ActivateMemberRouting, SyncMemberRouting)):
            return self._dispatch_member_routing(request)
        if isinstance(request, RequestUnitRefresh):
            return self._request_units(request)
        if isinstance(request, ReadContinuation):
            return self.owner.continuation_target(request.continuation_id, request.binding)
        if isinstance(request, (ReconcileRevocation, RefreshStatus)):
            return self._dispatch_session_authority(request)
        if isinstance(request, ReserveHandoff):
            self.owner.reserve(request.token, request.grant)
        else:
            self.owner.acknowledge(request.receipt)
        return HandoffAccepted()


def _private_call(path, uid, request, *, deadline=None):
    try:
        return invoke_identity(path, request, expected_uid=uid, deadline=deadline)
    except HostAgentDenied:
        raise ProviderDenied() from None
    except HostAgentUnavailable:
        raise ProviderUnavailable() from None


class SourceBrowserDirectory:
    """Central lookup through protected registration and the Host Agent source relay."""

    def __init__(self, registry, relay_path, *, relay_uid):
        self.registry, self.path, self.uid = registry, relay_path, relay_uid

    def _observe(self, binding, attempt_id):
        result = _private_call(
            self.path,
            self.uid,
            ObserveDestination(binding=binding, attempt_id=attempt_id),
        )
        return result.binding, result.attempt, result.renewal

    def observe(self, operator_id, attempt_id):
        return self._observe(self.registry.by_operator(operator_id), attempt_id)

    def observe_pairing(self, scope, attempt_id):
        binding = self.registry.by_operator(scope.operator_id)
        if binding.scope != scope:
            raise ProviderDenied()
        observed, attempt, _ = self._observe(binding, attempt_id)
        return observed, attempt

    @staticmethod
    def _context(binding, attempt, renewal):
        return SourceLoginContext(
            operator_id=binding.scope.operator_id,
            assignment_revision=binding.assignment_revision,
            access_epoch=binding.access_epoch,
            target_origin=binding.target_origin,
            source_attempt_id=attempt.attempt_id,
            source_browser_hash=attempt.browser_challenge_hash,
            return_path=attempt.return_path,
            expires_at=attempt.expires_at,
            renewal=renewal,
        )

    def resolve_start(self, flow_id, *, origin_id=None):
        if origin_id is None:
            raise ProviderDenied()
        binding = self.registry.by_origin(origin_id)
        if binding.registered_origin_id != origin_id:
            raise ProviderDenied()
        return self._context(*self._observe(binding, flow_id))

    def inspect_start(self, operator_id, source_attempt_id):
        return self._context(*self.observe(operator_id, source_attempt_id))

    def current(self, context):
        if self.inspect_start(context.operator_id, context.source_attempt_id) != context:
            raise ProviderDenied()

    def inspect_policy(self, scope):
        binding = self.registry.policy_binding(scope.operator_id)
        if binding.scope != scope:
            raise ProviderDenied()
        return _private_call(
            self.path, self.uid, InspectSource(binding=binding, policy_control=True)
        )

    def inspect_source(self, operator_id, workspace_id, access_epoch):
        binding = self.registry.by_operator(operator_id)
        if binding.scope.workspace_id != workspace_id or binding.access_epoch != access_epoch:
            raise ProviderDenied()
        result = _private_call(self.path, self.uid, InspectSource(binding=binding))
        if self.registry.by_operator(operator_id) != binding:
            raise ProviderDenied()
        return result

    def inspect_integrity(self, operator_id, workspace_id, access_epoch):
        binding = self.registry.by_operator(operator_id)
        if binding.scope.workspace_id != workspace_id or binding.access_epoch != access_epoch:
            raise ProviderDenied()
        return _private_call(self.path, self.uid, InspectIntegrity(binding=binding))

    def recheck_integrity(self, operator_id, workspace_id, access_epoch, *, modules=None):
        binding = self.registry.by_operator(operator_id)
        if binding.scope.workspace_id != workspace_id or binding.access_epoch != access_epoch:
            raise ProviderDenied()
        return _private_call(
            self.path, self.uid, RecheckIntegrity(binding=binding, modules=modules)
        )

    def execute_integrity_remediation(
        self, operator_id, workspace_id, access_epoch, **command_fields
    ):
        binding = self.registry.by_operator(operator_id)
        if binding.scope.workspace_id != workspace_id or binding.access_epoch != access_epoch:
            raise ProviderDenied()
        return _private_call(
            self.path,
            self.uid,
            ExecuteIntegrityRemediation(binding=binding, **command_fields),
        )

    def inspect_exports(self, operator_id, workspace_id, access_epoch, *, support_reference=None):
        binding = self.registry.by_operator(operator_id)
        if binding.scope.workspace_id != workspace_id or binding.access_epoch != access_epoch:
            raise ProviderDenied()
        return _private_call(
            self.path,
            self.uid,
            InspectExports(binding=binding, support_reference=support_reference),
        )

    def execute_exports_incident_action(
        self, operator_id, workspace_id, access_epoch, **command_fields
    ):
        binding = self.registry.by_operator(operator_id)
        if binding.scope.workspace_id != workspace_id or binding.access_epoch != access_epoch:
            raise ProviderDenied()
        return _private_call(
            self.path,
            self.uid,
            ExecuteExportsIncidentAction(binding=binding, **command_fields),
        )

    def observe_recent(self, binding, challenge_id):
        return _private_call(
            self.path,
            self.uid,
            ObserveRecent(binding=binding, challenge_id=challenge_id),
        )

    def inspect_projection(self, binding):
        return _private_call(self.path, self.uid, InspectSource(binding=binding))

    def execute_control(self, command, proof=None):
        return _private_call(
            self.path,
            self.uid,
            IdentityRelayCall(method="execute", command=command, claim_proof=proof),
        )

    def original_control(self, command):
        return _private_call(
            self.path,
            self.uid,
            IdentityRelayCall(method="original", command=command),
        )

    def original(self, receipt):
        return _private_call(self.path, self.uid, LookupIssuance(receipt=receipt))


class BoundCentralRelay:
    """Forward a protected source-specific listener to its configured central peer."""

    def __init__(self, path, uid, binding):
        self.path, self.uid, self.binding = path, uid, binding

    def __call__(self, request, *, deadline):
        if not isinstance(request, _CENTRAL_RETURN_REQUESTS):
            raise ProviderDenied()
        current = self.binding()
        binding_matches = request.binding == current or (
            isinstance(request, SyncMemberRouting)
            and request.primary_subject is not None
            and request.binding == current.model_copy(update={"subject": request.primary_subject})
        )
        if not binding_matches:
            raise ProviderDenied()
        return _private_call(self.path, self.uid, request, deadline=deadline)


class CentralHandoffClient:
    def __init__(self, path, uid, binding):
        self.path, self.uid, self.binding = path, uid, binding

    def _call(self, request):
        return _private_call(self.path, self.uid, request)

    def request_unit_refresh(self):
        self._call(RequestUnitRefresh(binding=self.binding()))

    def continuation_target(self, continuation_id):
        return self._call(ReadContinuation(binding=self.binding(), continuation_id=continuation_id))

    def reconcile_revocation(self, command):
        self._call(ReconcileRevocation(binding=self.binding(), command=command))

    def refresh_status(self, binding, session_id, managed_id):
        if binding != self.binding():
            raise ProviderDenied()
        return self._call(
            RefreshStatus(
                binding=binding,
                session_id=session_id,
                managed_session_id=managed_id,
            )
        ).signed

    def reserve(self, token, grant):
        self._call(ReserveHandoff(grant=grant, token=token))

    def acknowledge(self, receipt):
        self._call(AcknowledgeIssuance(receipt=receipt))

    def reserve_member_routing(self, **fields):
        return self._call(ReserveMemberRouting(binding=self.binding(), **fields))

    def activate_member_routing(self, **fields):
        return self._call(ActivateMemberRouting(binding=self.binding(), **fields))

    def sync_member_routing(self, **fields):
        return self._call(SyncMemberRouting(binding=self.binding(), **fields))


@asynccontextmanager
async def own_identity_listener(listener, dispatch, *, peer_uid, workers=4):
    """Listener lifetime nests inside the Operator process's writer ownership."""
    stopping = Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(
            serve_identity,
            listener,
            dispatch,
            allowed_uid=peer_uid,
            stopping=stopping,
            workers=workers,
        )
        try:
            yield future
        finally:
            stopping.set()
            await asyncio.wrap_future(future)

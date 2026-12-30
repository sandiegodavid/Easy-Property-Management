"""Manual provisioning and idempotent retry orchestrator for H04.6 (D7/D10)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from app.modules.host_agent.application.dispatch import HostAgentDenied
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    InitializeDisabled,
    initialization_id,
    initial_policy,
    SourceCommand,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.modules.hosted_admin.infrastructure.provisioning_admission import (
    AdminEffectAdmission,
    ProvisioningIntent,
)
from app.modules.hosted_access.infrastructure.entitlement_policy import SeedAuthority
from app.modules.hosted_admin.infrastructure.synthetic_seed import (
    SeedBundleError,
    seed_synthetic_workspace,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import InitializationResult, initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


@dataclass(frozen=True)
class ProvisionOutcome:
    operation_id: str
    operator_id: str
    state: str
    observation_ref: str | None = None
    observed_usage_bytes: int | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class ProvisionPaths:
    workspace_root: Path
    control_root: Path
    scratch_root: Path


HostEffectHook = Callable[[str, ProvisioningIntent, ProvisionPaths], str]


@dataclass(frozen=True)
class ManualProvisionConfig:
    paths_for: Callable[[ProvisioningIntent], ProvisionPaths]
    application_directory: Path
    clock: Callable[[], int]
    dataset_path: Path
    host_effect_hook: HostEffectHook | None = None


class ManualProvisioner:
    """Idempotent manual operator workspace provisioner driven by AdminEffectAdmission."""

    def __init__(
        self,
        admission: AdminEffectAdmission,
        config: ManualProvisionConfig,
    ) -> None:
        self.admission = admission
        self.paths_for = config.paths_for
        self.application_directory = config.application_directory
        self.clock = config.clock
        self.dataset_path = config.dataset_path
        self.host_effect_hook = config.host_effect_hook

    def _start_or_return_succeeded(self, operation_id: str) -> ProvisionOutcome | None:
        try:
            self.admission.mark_running(operation_id)
        except HostAgentDenied:
            refreshed = self.admission.load_provision_intent(operation_id)
            if refreshed.operation_state == "succeeded":
                return ProvisionOutcome(
                    operation_id=operation_id,
                    operator_id=refreshed.operator_id,
                    state="succeeded",
                )
            raise
        return None

    def _prepare_and_seed(self, intent: ProvisioningIntent, paths: ProvisionPaths):
        for directory in (paths.workspace_root, paths.control_root, paths.scratch_root):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.host_effect_hook is not None:
            self.host_effect_hook("prepare_resources", intent, paths)

        config_path = paths.control_root / "workspace.json"
        ws_service = WorkspaceService(
            LocalConfig(config_path=config_path, workspace_path=paths.workspace_root),
            application_directory=self.application_directory,
        )
        ws_service.initialize(in_place=True, assigned_id=UUID(intent.workspace_id))

        access_path = paths.control_root / "access.sqlite"
        init_result = initialize_store(
            HostedStore.HOSTED_ACCESS,
            access_path,
            application_directory=self.application_directory,
        )
        if init_result not in {
            InitializationResult.INITIALIZED,
            InitializationResult.ALREADY_INITIALIZED,
        }:
            raise RuntimeError("Access store initialization failed.")

        access_engine = create_sqlite_engine(access_path)
        business_engine = create_sqlite_engine(ws_service.paths.database)
        try:
            initialize_disabled(access_engine, intent, self.clock)
            if intent.initial_data == "synthetic":
                seed_synthetic_workspace(
                    paths.workspace_root,
                    access=SeedAuthority(access_engine, intent.workspace_id),
                    scratch_dir=paths.scratch_root,
                    seed_bundle=intent.seed_bundle,
                    dataset_path=self.dataset_path,
                )
            usage_store = UsageAccountingStore(access_engine, business_engine, clock=self.clock)
            usage_snap = usage_store.refresh_usage_state()
            return usage_snap
        finally:
            business_engine.dispose()
            access_engine.dispose()

    def _finalize_succeeded(
        self,
        operation_id: str,
        intent: ProvisioningIntent,
        observation_ref: str,
        usage_snap,
    ) -> ProvisionOutcome:
        try:
            access = create_sqlite_engine(self.paths_for(intent).control_root / "access.sqlite")
            try:
                initialization = initialize_disabled(access, intent, self.clock, inspect_only=True)
            finally:
                access.dispose()
            self.admission.mark_succeeded(
                initialization=initialization,
                operation_id=operation_id,
                observation_ref=observation_ref,
                observed_usage_bytes=usage_snap.used_bytes,
                observed_at=usage_snap.observed_at,
            )
        except Exception as error:
            refreshed = self.admission.load_provision_intent(operation_id)
            if refreshed.operation_state == "succeeded":
                return ProvisionOutcome(
                    operation_id=operation_id,
                    operator_id=refreshed.operator_id,
                    state="succeeded",
                    observation_ref=observation_ref,
                    observed_usage_bytes=usage_snap.used_bytes,
                )
            if isinstance(error, HostAgentDenied):
                raise
            self.admission.mark_needs_attention(
                operation_id,
                error_code="provision_receipt_uncertain",
                summary="Provisioning completion receipt was uncertain; inspect before retry.",
                unknown=True,
            )
            return ProvisionOutcome(
                operation_id=operation_id,
                operator_id=intent.operator_id,
                state="unknown",
                error_code="provision_receipt_uncertain",
            )
        return ProvisionOutcome(
            operation_id=operation_id,
            operator_id=intent.operator_id,
            state="succeeded",
            observation_ref=observation_ref,
            observed_usage_bytes=usage_snap.used_bytes,
        )

    def prepare(self, operation_id: str):
        intent = self.admission.load_provision_intent(operation_id)
        paths = self.paths_for(intent)
        usage_snap = self._prepare_and_seed(intent, paths)
        return intent, paths, usage_snap

    def finalize(
        self, operation_id: str, intent: ProvisioningIntent, observation_ref: str, usage_snap
    ) -> ProvisionOutcome:
        if not isinstance(observation_ref, str) or not observation_ref.strip():
            raise ValueError("External observation receipt is required to publish readiness.")
        return self._finalize_succeeded(operation_id, intent, observation_ref, usage_snap)

    def provision(self, operation_id: str) -> ProvisionOutcome:
        intent = self.admission.load_provision_intent(operation_id)
        if intent.operation_state == "succeeded":
            return ProvisionOutcome(
                operation_id=operation_id,
                operator_id=intent.operator_id,
                state="succeeded",
            )
        already_done = self._start_or_return_succeeded(operation_id)
        if already_done is not None:
            return already_done
        paths = self.paths_for(intent)
        external_effects_started = False
        try:
            usage_snap = self._prepare_and_seed(intent, paths)
            if self.host_effect_hook is None:
                self.admission.mark_needs_attention(
                    operation_id,
                    error_code="missing_host_effect_hook",
                    summary="External host verification hook is required before publishing readiness.",
                )
                return ProvisionOutcome(
                    operation_id=operation_id,
                    operator_id=intent.operator_id,
                    state="needs_attention",
                    error_code="missing_host_effect_hook",
                )
            external_effects_started = True
            self.host_effect_hook("apply_auth_routes", intent, paths)
            observation_ref = self.host_effect_hook("start_container", intent, paths)
            if not isinstance(observation_ref, str) or not observation_ref.strip():
                raise ValueError("Missing external host observation receipt.")
        except SeedBundleError as error:
            self.admission.mark_needs_attention(
                operation_id, error_code=error.code, summary=str(error)
            )
            return ProvisionOutcome(
                operation_id=operation_id,
                operator_id=intent.operator_id,
                state="needs_attention",
                error_code=error.code,
            )
        except Exception:
            self.admission.mark_needs_attention(
                operation_id,
                error_code="provision_failed",
                summary="Provisioning interrupted; inspect receipts and retry.",
                unknown=external_effects_started,
            )
            return ProvisionOutcome(
                operation_id=operation_id,
                operator_id=intent.operator_id,
                state="unknown" if external_effects_started else "needs_attention",
                error_code="provision_failed",
            )
        return self.finalize(operation_id, intent, observation_ref, usage_snap)


def initial_binding_id(operator_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"binding:{operator_id}:1"))


def initial_binding(intent) -> IdentityBinding:
    binding_id = initial_binding_id(intent.operator_id)
    origin_id = str(uuid5(NAMESPACE_URL, f"origin:{intent.operator_id}:1"))
    scope = WorkspaceScope(operator_id=intent.operator_id, workspace_id=intent.workspace_id)
    return IdentityBinding(
        deployment_id=intent.deployment_id,
        scope=scope,
        binding_id=binding_id,
        resource_generation=1,
        assignment_revision=1,
        access_epoch=intent.access_epoch,
        registered_origin_id=origin_id,
        issuer=intent.issuer,
        subject="unbound-initial",
        target_origin=intent.public_origin,
    )


def initialize_disabled(access_engine, intent, clock, *, inspect_only=False):
    binding = initial_binding(intent)
    binding_id = binding.binding_id
    scope = binding.scope

    @contextmanager
    def mutation():
        with immediate_transaction(access_engine) as conn:
            yield conn

    lifecycle = SourceLifecycle(
        access_engine, mutation=mutation, binding=lambda: binding, clock=clock
    )
    admission_hash = sha256(
        f"{intent.deployment_id}:{intent.policy_id}:{intent.plan_code}:{intent.policy_version}:{intent.storage_mode}".encode()
    ).hexdigest()
    cmd_intent = CommandIntent[InitializeDisabled](
        deployment_id=intent.deployment_id,
        scope=scope,
        kind="initialize_disabled",
        expected_revision=1,
        access_epoch=intent.access_epoch,
        payload=InitializeDisabled(
            binding_id=binding_id,
            policy=AdmittedWorkspacePolicy(
                policy_id=intent.policy_id,
                plan_code=intent.plan_code,
                policy_version=intent.policy_version,
                max_units=intent.max_units,
                max_members=intent.max_members,
                storage_mode=intent.storage_mode,
                usable_bytes=None,
                subscription_lifecycle=intent.subscription_lifecycle,
                subscription_effective_at=intent.subscription_effective_at,
                subscription_expires_at=intent.subscription_expires_at,
                policy_revision=1,
                admission_hash=admission_hash,
            ),
            assignment_id=intent.component_deployment_id,
        ),
    )
    init_op_id = initialization_id(intent.operation_id)
    command = SourceCommand(
        operation_id=init_op_id,
        idempotency_key=f"provision-init:{intent.operation_id}",
        intent=cmd_intent,
        request_hash=semantic_hash(cmd_intent),
    )
    actor = ServiceAuthority(
        deployment_id=intent.deployment_id,
        scope=scope,
        service="admin",
        authenticated_channel_ref="host-agent:provision",
    )
    outcome = (
        lifecycle.original(actor, command.reference())
        if inspect_only
        else lifecycle.execute(actor, command, email_key=intent.email_key)
    )
    if (
        not outcome
        or outcome.operation != command.reference()
        or outcome.revision != 1
        or outcome.state != "succeeded"
        or not outcome.result
        or outcome.result.effective_enabled
        or outcome.result.access_epoch != intent.access_epoch
        or outcome.result.receipt_ref != "source-receipt:" + init_op_id
        or outcome.result.applied_policy != initial_policy(intent)
    ):
        raise HostAgentDenied()
    return outcome.result

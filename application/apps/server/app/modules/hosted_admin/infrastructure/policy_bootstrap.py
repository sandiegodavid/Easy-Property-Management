"""Idempotent workspace policy catalog bootstrap and legacy Free transition for Admin."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid5

from pydantic import TypeAdapter, model_validator
from sqlalchemy import Connection, text

from app.modules.hosted_access.application.source_contracts import (
    PlanCode,
    Positive,
    StorageMode,
)
from app.platform.hosted_contracts.semantic import SemanticRequest
from app.platform.hosted_contracts.values import CanonicalId, EpochMillis, Reference
from app.platform.hosted_schema import HostedSchemaError, validate_schema
from app.platform.schema_resources import HostedStore

POLICY_CATALOG_NAMESPACE = UUID("d4c68f27-6a4b-5e32-9b19-2f48e1a0c5d3")
FREE_POLICY_NAMESPACE = POLICY_CATALOG_NAMESPACE

PILOT_V1_PLAN_CODE: PlanCode = "pilot"
PILOT_V1_POLICY_VERSION = 1
UNMETERED_STORAGE_MODE: StorageMode = "unmetered_fair_use"
PILOT_V1_USABLE_BYTES = None
PILOT_V1_BACKUP_INTERVAL_SECONDS = 86_400
PILOT_V1_RETAINED_NIGHTLY_POINTS = 7
PILOT_V1_KEEP_WARM = 1

LEGACY_FREE_PLAN_CODE = "free"
FREE_V1_PLAN_CODE = PILOT_V1_PLAN_CODE
FREE_V1_POLICY_VERSION = PILOT_V1_POLICY_VERSION
FREE_UNMETERED_QUOTA_MODE = UNMETERED_STORAGE_MODE
FREE_V1_USABLE_BYTES = PILOT_V1_USABLE_BYTES
FREE_V1_BACKUP_INTERVAL_SECONDS = PILOT_V1_BACKUP_INTERVAL_SECONDS
FREE_V1_RETAINED_NIGHTLY_POINTS = PILOT_V1_RETAINED_NIGHTLY_POINTS
FREE_V1_KEEP_WARM = PILOT_V1_KEEP_WARM

_CANONICAL_ID = TypeAdapter(CanonicalId)
_EPOCH_MILLIS = TypeAdapter(EpochMillis)
_REFERENCE = TypeAdapter(Reference)


@dataclass(frozen=True)
class ReviewedCatalogSpec:
    """Reviewed release policy specification; prices stay outside enforcement."""

    plan_code: PlanCode
    policy_version: int
    max_units: int | None
    storage_mode: StorageMode = UNMETERED_STORAGE_MODE
    usable_bytes: None = None
    backup_interval_seconds: int = PILOT_V1_BACKUP_INTERVAL_SECONDS
    retained_nightly_points: int = PILOT_V1_RETAINED_NIGHTLY_POINTS
    keep_warm: Literal[0, 1] = PILOT_V1_KEEP_WARM
    is_test_only: Literal[0, 1] = 1


PILOT_V1_SPEC = ReviewedCatalogSpec(
    plan_code="pilot",
    policy_version=1,
    max_units=None,
    is_test_only=0,
)

TEST_COMMERCIAL_SPECS: tuple[ReviewedCatalogSpec, ...] = (
    ReviewedCatalogSpec(plan_code="trial", policy_version=1, max_units=100, is_test_only=1),
    ReviewedCatalogSpec(plan_code="starter", policy_version=1, max_units=10, is_test_only=1),
    ReviewedCatalogSpec(plan_code="growth", policy_version=1, max_units=25, is_test_only=1),
    ReviewedCatalogSpec(plan_code="professional", policy_version=1, max_units=50, is_test_only=1),
    ReviewedCatalogSpec(plan_code="business", policy_version=1, max_units=100, is_test_only=1),
)

REVIEWED_CATALOG_SPECS: tuple[ReviewedCatalogSpec, ...] = (
    PILOT_V1_SPEC,
    *TEST_COMMERCIAL_SPECS,
)


class WorkspacePolicy(SemanticRequest):
    """Immutable workspace policy definition stored in main.workspace_policies."""

    policy_id: CanonicalId
    plan_code: PlanCode
    policy_version: Positive
    max_units: Positive | None
    storage_mode: StorageMode
    usable_bytes: Positive | None = None
    backup_interval_seconds: Positive
    retained_nightly_points: Positive
    keep_warm: Literal[0, 1]
    is_test_only: Literal[0, 1]
    created_at: EpochMillis

    @model_validator(mode="after")
    def validate_policy_invariants(self):
        if self.usable_bytes is not None:
            raise ValueError(f"{self.storage_mode} policy must have usable_bytes = None.")
        if self.plan_code == "pilot" and self.max_units is not None:
            raise ValueError("Unlimited Pilot policy must have max_units = None.")
        if self.plan_code != "pilot" and self.max_units is None:
            raise ValueError(f"Finite plan '{self.plan_code}' requires a positive max_units.")
        return self


FreeUnmeteredPolicy = WorkspacePolicy
FreeV1Policy = WorkspacePolicy


def policy_id_for(deployment_id: str, plan_code: str, policy_version: int) -> str:
    """Derive a deterministic immutable policy ID for one deployment and plan/version."""
    canonical = _CANONICAL_ID.validate_python(deployment_id)
    return str(uuid5(POLICY_CATALOG_NAMESPACE, f"{canonical}:{plan_code}:{policy_version}"))


def pilot_v1_policy_id(deployment_id: str) -> str:
    """Derive the deterministic Pilot v1 policy ID for one deployment."""
    return policy_id_for(deployment_id, PILOT_V1_PLAN_CODE, PILOT_V1_POLICY_VERSION)


free_v1_policy_id = pilot_v1_policy_id


def bind_legacy_free_to_pilot(
    *,
    legacy_plan_code: str,
    legacy_policy_version: int,
    verified_transition_ref: str | None,
    pilot_policy: WorkspacePolicy,
) -> WorkspacePolicy:
    """Bind a legacy free v1 assignment to unlimited Pilot v1 only via a verified transition."""
    if legacy_plan_code != LEGACY_FREE_PLAN_CODE or legacy_policy_version != 1:
        raise ValueError("Only legacy free v1 assignments may transition to Pilot v1.")
    if not verified_transition_ref:
        raise ValueError(
            "A verified transition reference is required to bind legacy free to Pilot."
        )
    _REFERENCE.validate_python(verified_transition_ref)
    if (
        pilot_policy.plan_code != PILOT_V1_PLAN_CODE
        or pilot_policy.policy_version != PILOT_V1_POLICY_VERSION
        or pilot_policy.max_units is not None
        or pilot_policy.storage_mode != UNMETERED_STORAGE_MODE
        or pilot_policy.usable_bytes is not None
        or pilot_policy.is_test_only != 0
    ):
        raise ValueError("Target policy must be the production unlimited Pilot v1 policy.")
    return pilot_policy


def _deployment_id(connection: Connection) -> str:
    deployment_id = connection.execute(
        text("SELECT deployment_id FROM main.control_meta WHERE id = 1")
    ).scalar_one_or_none()
    if deployment_id is None:
        raise HostedSchemaError()
    return deployment_id


def _seed_policy_row(
    connection: Connection,
    seed: WorkspacePolicy,
) -> tuple[WorkspacePolicy, bool]:
    existing_by_pair = (
        connection.execute(
            text(
                "SELECT policy_id, plan_code, policy_version, max_units, storage_mode, "
                "usable_bytes, backup_interval_seconds, retained_nightly_points, "
                "keep_warm, is_test_only, created_at "
                "FROM main.workspace_policies "
                "WHERE plan_code = :plan_code AND policy_version = :policy_version"
            ),
            {"plan_code": seed.plan_code, "policy_version": seed.policy_version},
        )
        .mappings()
        .one_or_none()
    )
    if existing_by_pair is not None:
        comparable = (
            "policy_id",
            "plan_code",
            "policy_version",
            "max_units",
            "storage_mode",
            "usable_bytes",
            "backup_interval_seconds",
            "retained_nightly_points",
            "keep_warm",
            "is_test_only",
        )
        seed_values = seed.model_dump()
        if any(existing_by_pair[col] != seed_values[col] for col in comparable):
            raise HostedSchemaError()
        return WorkspacePolicy(**dict(existing_by_pair)), False

    existing_by_id = connection.execute(
        text("SELECT 1 FROM main.workspace_policies WHERE policy_id = :policy_id"),
        {"policy_id": seed.policy_id},
    ).scalar_one_or_none()
    if existing_by_id is not None:
        raise HostedSchemaError()

    connection.execute(
        text(
            "INSERT INTO main.workspace_policies ("
            "policy_id, plan_code, policy_version, max_units, storage_mode, usable_bytes, "
            "backup_interval_seconds, retained_nightly_points, keep_warm, is_test_only, created_at"
            ") VALUES ("
            ":policy_id, :plan_code, :policy_version, :max_units, :storage_mode, :usable_bytes, "
            ":backup_interval_seconds, :retained_nightly_points, :keep_warm, :is_test_only, :created_at"
            ")"
        ),
        seed.model_dump(),
    )
    return seed, True


def seed_workspace_policy(
    connection: Connection,
    policy: WorkspacePolicy,
    *,
    application_directory: Path,
) -> tuple[WorkspacePolicy, bool]:
    """Idempotently seed one validated workspace policy, rejecting conflicting reseeds."""
    validate_schema(connection, HostedStore.ADMIN, application_directory=application_directory)
    if not connection.connection.driver_connection.in_transaction:
        raise HostedSchemaError()
    return _seed_policy_row(connection, policy)


def bootstrap_workspace_policies(
    connection: Connection,
    *,
    created_at: int,
    application_directory: Path,
    include_test_commercial: bool = True,
) -> dict[str, tuple[WorkspacePolicy, bool]]:
    """Idempotently seed Pilot v1 and optional test-only commercial catalog definitions."""
    validate_schema(connection, HostedStore.ADMIN, application_directory=application_directory)
    if not connection.connection.driver_connection.in_transaction:
        raise HostedSchemaError()
    validated_created_at = _EPOCH_MILLIS.validate_python(created_at)
    deployment_id = _deployment_id(connection)
    specs = REVIEWED_CATALOG_SPECS if include_test_commercial else (PILOT_V1_SPEC,)
    results: dict[str, tuple[WorkspacePolicy, bool]] = {}
    for spec in specs:
        seed = WorkspacePolicy(
            policy_id=policy_id_for(deployment_id, spec.plan_code, spec.policy_version),
            plan_code=spec.plan_code,
            policy_version=spec.policy_version,
            max_units=spec.max_units,
            storage_mode=spec.storage_mode,
            usable_bytes=spec.usable_bytes,
            backup_interval_seconds=spec.backup_interval_seconds,
            retained_nightly_points=spec.retained_nightly_points,
            keep_warm=spec.keep_warm,
            is_test_only=spec.is_test_only,
            created_at=validated_created_at,
        )
        results[f"{spec.plan_code}:v{spec.policy_version}"] = _seed_policy_row(connection, seed)
    return results


def bootstrap_pilot_v1_policy(
    connection: Connection,
    *,
    created_at: int,
    application_directory: Path,
    policy_id: str | None = None,
) -> tuple[WorkspacePolicy, bool]:
    """Ensure the pinned unlimited Pilot v1 row exists in main.workspace_policies.

    Caller owns the SQLite write transaction; this function never commits or closes.
    Returns ``(policy, inserted)`` where ``inserted`` is True only when newly inserted.
    Raises ``HostedSchemaError`` if schema/binding is invalid or an existing Pilot
    row has drifted from the pinned values or expected policy_id.
    """
    validate_schema(connection, HostedStore.ADMIN, application_directory=application_directory)
    if not connection.connection.driver_connection.in_transaction:
        raise HostedSchemaError()
    validated_created_at = _EPOCH_MILLIS.validate_python(created_at)
    resolved_policy_id = (
        pilot_v1_policy_id(_deployment_id(connection))
        if policy_id is None
        else _CANONICAL_ID.validate_python(policy_id)
    )
    seed = WorkspacePolicy(
        policy_id=resolved_policy_id,
        plan_code=PILOT_V1_SPEC.plan_code,
        policy_version=PILOT_V1_SPEC.policy_version,
        max_units=PILOT_V1_SPEC.max_units,
        storage_mode=PILOT_V1_SPEC.storage_mode,
        usable_bytes=PILOT_V1_SPEC.usable_bytes,
        backup_interval_seconds=PILOT_V1_SPEC.backup_interval_seconds,
        retained_nightly_points=PILOT_V1_SPEC.retained_nightly_points,
        keep_warm=PILOT_V1_SPEC.keep_warm,
        is_test_only=PILOT_V1_SPEC.is_test_only,
        created_at=validated_created_at,
    )
    return _seed_policy_row(connection, seed)


bootstrap_free_unmetered_policy = bootstrap_pilot_v1_policy
bootstrap_free_v1_policy = bootstrap_pilot_v1_policy

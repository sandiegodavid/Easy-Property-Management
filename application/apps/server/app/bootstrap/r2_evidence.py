"""Explicit gated composition for hosted R2 evidence storage (STORAGE-001.2).

Keeps hosted R2 activation disabled by default until live qualification. When explicitly
enabled, fails closed with HostedConfigurationError on any missing or invalid R2
configuration — never silently falling back to local filesystem storage.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.modules.files.application.ports import FileContentStore
from app.modules.files.infrastructure.content_store import FilesystemContentStore
from app.modules.files.infrastructure.cse_crypto import CseContext
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.r2_content_store import (
    BlobProxyClientPort,
    R2ProxyContentStore,
)
from app.modules.host_agent.infrastructure.blob_contracts import validate_canonical_uuid
from app.modules.host_agent.infrastructure.blob_proxy import UnixBlobProxyClient
from app.modules.hosted_access.application.configuration import HostedConfigurationError
from app.modules.hosted_recovery.domain.models import validate_kms_key_ref
from app.modules.workspace.infrastructure.portable_export import (
    DEFAULT_EXPORT_SPOOL_BUDGET_BYTES,
    DEFAULT_HOST_EXPORT_SPOOL_DIR,
    PortableExportConfig,
    StreamedPortableExporter,
)


@dataclass(frozen=True)
class HostedR2EvidenceConfig:
    """Explicit opt-in configuration for hosted R2 evidence storage composition."""

    enabled: bool = False
    deployment_id: str | None = None
    operator_id: str | None = None
    workspace_id: str | None = None
    recovery_db_path: Path | None = None
    kms_key_ref: str | None = None
    owner_container_instance_id: str | None = None
    blob_proxy_socket: Path | None = None
    expected_proxy_uid: int | None = None
    blob_proxy_client: BlobProxyClientPort | None = None
    scratch_dir: Path | None = None
    export_spool_dir: Path | None = None
    export_spool_budget_bytes: int | None = None


def build_content_stores(
    local_files_root: Path,
    r2_config: HostedR2EvidenceConfig | None = None,
) -> tuple[FileContentStore, dict[str, FileContentStore]]:
    """Return `(primary_store, additional_stores)` with fail-closed R2 validation."""
    local_store = FilesystemContentStore(local_files_root)
    if r2_config is None or not r2_config.enabled:
        return local_store, {}
    try:
        dep_id = validate_canonical_uuid(r2_config.deployment_id, label="deployment_id")
        op_id = validate_canonical_uuid(r2_config.operator_id, label="operator_id")
        ws_id = validate_canonical_uuid(r2_config.workspace_id, label="workspace_id")
        kms_ref = validate_kms_key_ref(r2_config.kms_key_ref or "")
    except Exception as error:
        raise HostedConfigurationError("Invalid hosted R2 evidence identity or KMS key.") from error
    if (
        r2_config.recovery_db_path is None
        or not r2_config.recovery_db_path.is_file()
        or not r2_config.owner_container_instance_id
    ):
        raise HostedConfigurationError(
            "Hosted R2 evidence storage requires an initialized recovery.sqlite and container ID."
        )
    proxy_client = r2_config.blob_proxy_client
    if proxy_client is None:
        if r2_config.blob_proxy_socket is None or r2_config.expected_proxy_uid is None:
            raise HostedConfigurationError(
                "Hosted R2 evidence storage requires blob_proxy_socket and expected_proxy_uid."
            )
        try:
            proxy_client = UnixBlobProxyClient(
                r2_config.blob_proxy_socket,
                expected_proxy_uid=r2_config.expected_proxy_uid,
            )
        except Exception as error:
            raise HostedConfigurationError("Invalid hosted R2 blob proxy socket config.") from error
    key_store = EvidenceKeyStore(
        r2_config.recovery_db_path,
        kms_proxy=proxy_client,
        kms_key_ref=kms_ref,
    )
    r2_store = R2ProxyContentStore(
        context=CseContext(deployment_id=dep_id, operator_id=op_id, workspace_id=ws_id),
        blob_proxy=proxy_client,
        key_store=key_store,
        owner_container_instance_id=r2_config.owner_container_instance_id,
    )
    r2_store.scratch_dir = r2_config.scratch_dir
    return r2_store, {"local": local_store}


def build_portable_exporter(
    workspace_root: Path,
    primary_store: FileContentStore,
    r2_config: HostedR2EvidenceConfig | None = None,
) -> StreamedPortableExporter | None:
    """Build a StreamedPortableExporter for R2 workspaces; return None for local mode."""
    if not isinstance(primary_store, R2ProxyContentStore) or r2_config is None:
        return None
    if r2_config.scratch_dir is None:
        raise HostedConfigurationError(
            "Hosted R2 portable export requires an explicit scratch_dir outside workspace."
        )
    export_spool_dir = r2_config.export_spool_dir or DEFAULT_HOST_EXPORT_SPOOL_DIR
    spool_budget = (
        r2_config.export_spool_budget_bytes
        if r2_config.export_spool_budget_bytes is not None
        else DEFAULT_EXPORT_SPOOL_BUDGET_BYTES
    )
    return StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=workspace_root,
            scratch_dir=r2_config.scratch_dir,
            export_spool_dir=export_spool_dir,
            blob_proxy=primary_store.blob_proxy,
            key_store=primary_store.key_store,
            cse_context=primary_store.context,
            spool_budget_bytes=spool_budget,
        )
    )

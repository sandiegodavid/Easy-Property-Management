"""Protected, installed Admin and central login composition on one TLS listener."""

import argparse
import asyncio
import logging
import os
import socket
import stat
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass
from functools import partial
from ipaddress import IPv4Address, ip_address, ip_network
from pathlib import Path
from time import time_ns
from typing import Annotated, Literal

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi import FastAPI
from pydantic import Field, model_validator
from sqlalchemy import Engine, text
from starlette.responses import Response

from app.hosted_candidates.runtime import inspect
from app.modules.hosted_access.api.central_identity import build_central_identity_app
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.identity_setup import IdentitySetup
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.modules.hosted_access.infrastructure.admin_bootstrap import private_file
from app.modules.hosted_access.infrastructure.admin_entry import (
    AdminDeployment,
    AdminRuntimeBundle,
    build_admin_runtime,
    load_deployment,
)
from app.modules.hosted_access.infrastructure.central_attempts import CentralAttempts
from app.modules.hosted_access.infrastructure.central_handoffs import CentralHandoffs, PairingSource
from app.modules.hosted_access.infrastructure.central_invitations import CentralInvitations
from app.modules.hosted_access.infrastructure.central_login import CentralLogin
from app.modules.hosted_access.infrastructure.central_pairing import CentralPairing
from app.modules.hosted_access.infrastructure.central_session_authority import (
    CentralSessionAuthority,
)
from app.modules.hosted_access.infrastructure.firebase_helpers import HELPER_PATHS, FirebaseHelpers
from app.modules.hosted_access.infrastructure.firebase_rest import connect_proxy
from app.modules.hosted_access.infrastructure.handoff_channel import (
    CentralHandoffDispatch,
    SourceBrowserDirectory,
    own_identity_listener,
)
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.health_probes import internal_health_server
from app.modules.hosted_access.infrastructure.tls_candidate import run_identity_tls
from app.modules.hosted_admin.infrastructure.member_routing import MemberRoutingService
from app.modules.hosted_admin.infrastructure.recovery_status_ingest import (
    RecoveryStatusIngestService,
    RecoveryStatusRelayServer,
)
from app.modules.hosted_recovery.infrastructure.scheduler import AdminControlBackupScheduler
from app.platform.config import application_root
from app.platform.hosted_artifacts import load_manifest
from app.platform.hosted_contracts.values import Contract, Reference
from app.platform.hosted_logging import configure_hosted_logging, emit_structured_event
from app.platform.hosted_writer_lock import HostedWriterLock

MAX_PRIVATE_INPUT = 256 * 1024
Uid = Annotated[int, Field(strict=True, ge=0)]


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _CentralRuntime:
    bundle: AdminRuntimeBundle
    clock: Callable[[], int]
    configuration: "SharedDeployment"
    deployment: AdminDeployment
    engine: Engine
    registry: "SourceRegistry"
    setup: IdentitySetup
    signer: IdentitySigner
    source: SourceBrowserDirectory
    ui: dict[str, Path]


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _BackgroundServices:
    admin_scheduler: AdminControlBackupScheduler | None
    configuration: "SharedDeployment"
    recovery_ingest: RecoveryStatusIngestService
    registry: "SourceRegistry"


class SourcePeer(Contract):
    binding: IdentityBinding
    key_id: Reference
    public_key: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class SharedDeployment(Contract):
    version: Literal[1] = 1
    admin_configuration: Path
    signing_key: Path
    signing_key_id: Reference
    source_registry: Path
    host_relay_socket: Path
    host_relay_uid: Uid
    socket_directory: Path
    gateway_address: IPv4Address
    listen_address: IPv4Address
    provider_proxy: str
    operator_email_link_enabled: bool = False

    @model_validator(mode="after")
    def private_addresses(self):
        addresses = (self.gateway_address, self.listen_address)
        if any(not address.is_private or address.is_unspecified for address in addresses):
            raise ValueError("Use private identity and gateway peers.")
        connect_proxy(self.provider_proxy)
        return self


def read_private(path, limit=MAX_PRIVATE_INPUT):
    private_file(path)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Protected identity input is too large.")
    return raw


class SourceRegistry(Contract):
    sources: Annotated[tuple[SourcePeer, ...], Field(max_length=128)]

    @model_validator(mode="after")
    def unique_sources(self):
        bindings = [peer.binding for peer in self.sources]
        for key in (
            lambda binding: binding.scope.operator_id,
            lambda binding: binding.registered_origin_id,
            lambda binding: binding.target_origin,
        ):
            if len(set(map(key, bindings))) != len(bindings):
                raise ValueError("Source identity registrations must be unique.")
        return self

    def by_operator(self, identifier):
        return self._find(lambda binding: binding.scope.operator_id == identifier).binding

    def by_origin(self, identifier):
        return self._find(lambda binding: binding.registered_origin_id == identifier).binding

    def _find(self, matches):
        for source in self.sources:
            if matches(source.binding):
                return source
        raise ProviderDenied()

    def resolve_key(self, binding, issuer, key_id):
        peer = self._find(lambda candidate: candidate == binding)
        if issuer != "owning_source" or key_id != peer.key_id:
            raise ProviderDenied()
        return Ed25519PublicKey.from_public_bytes(bytes.fromhex(peer.public_key))


class CurrentRegistry:
    """Refresh registered peers from protected input and committed control state."""

    def __init__(self, load, engine):
        self.load, self.engine = load, engine

    @property
    def sources(self):
        return self.load().sources

    def by_operator(self, identifier):
        return self._current(self.load().by_operator(identifier))

    def by_origin(self, identifier):
        return self._current(self.load().by_origin(identifier))

    def policy_binding(self, identifier):
        # Private control reads must still work when browser access is disabled.
        return self._current(self.load().by_operator(identifier), policy_control=True)

    def _current(self, binding, *, policy_control=False):
        with self.engine.connect() as db:
            row = (
                db.execute(
                    text("""SELECT p.subject,p.revision,p.access_epoch,p.desired_access,
            p.workspace_id,p.issuer,'https://'||p.workspace_slug||'.'||m.public_base_domain AS origin
            FROM operators p JOIN provisioning_jobs j USING(operator_id)
            JOIN control_meta m ON m.deployment_id=j.deployment_id
            WHERE p.operator_id=:id AND j.state='succeeded' AND j.profile='hosted'"""),
                    dict(id=binding.scope.operator_id),
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return binding
        if (
            (not policy_control and row.desired_access != "enabled")
            or row.workspace_id != binding.scope.workspace_id
            or row.access_epoch != binding.access_epoch
            or row.origin != binding.target_origin
            or row.issuer != binding.issuer
        ):
            raise ProviderDenied()
        return binding.model_copy(
            update=dict(subject=row.subject or binding.subject, assignment_revision=row.revision)
        )

    def resolve_key(self, binding, issuer, key_id):
        registry = self.load()
        original = registry.by_operator(binding.scope.operator_id)
        if self._current(original) != binding:
            raise ProviderDenied()
        return registry.resolve_key(original, issuer, key_id)


class AdminWorkspaceReadiness:
    """Live H04/H05 workspace readiness backed by admin.sqlite and verified protection state."""

    def __init__(self, engine):
        self.engine = engine

    def ready(self, operator_id: str, access_epoch: int) -> bool:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT o.setup_state, o.desired_access, o.access_epoch, "
                        "       rec.protection_state, rec.source_epoch, rec.verified_at "
                        "FROM main.operators o "
                        "LEFT JOIN main.workspace_recovery_status rec "
                        "  ON rec.operator_id = o.operator_id "
                        "WHERE o.operator_id = :operator_id"
                    ),
                    {"operator_id": operator_id},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return False
        return (
            row["desired_access"] == "enabled"
            and int(row["access_epoch"]) == int(access_epoch)
            and row["setup_state"] in {"ready_for_claim", "active"}
            and row["protection_state"] in {"healthy", "unchanged"}
            and row["source_epoch"] is not None
            and int(row["source_epoch"]) == int(row["access_epoch"])
            and row["verified_at"] is not None
        )


async def _recovery_mode_central_unavailable(scope, receive, send):
    from app.platform.hosted_security_headers import API_SECURITY_HEADERS

    await Response(
        content='{"code":"admin_recovery_mode_active","message":"Sign-in is unavailable during Admin recovery."}',
        status_code=503,
        media_type="application/json",
        headers=API_SECURITY_HEADERS,
    )(scope, receive, send)


@contextmanager
def owned_identity_socket(directory, scope_id):
    info = directory.stat()
    if (
        not directory.is_absolute()
        or directory.resolve(strict=True) != directory
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or not stat.S_ISDIR(info.st_mode)
    ):
        raise ValueError("Use the private owned identity socket directory.")
    path = directory / (scope_id + ".sock")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        inode = path.lstat().st_ino
        try:
            path.chmod(0o600)
            listener.listen(8)
            yield listener
        finally:
            try:
                if path.lstat().st_ino == inode:
                    path.unlink()
            except FileNotFoundError:
                pass


@contextmanager
def owned_relay_status_socket(directory: Path):
    """Bind recovery-status.sock for Ed25519 + SO_PEERCRED authenticated protection summaries."""
    info = directory.stat()
    if (
        not directory.is_absolute()
        or directory.resolve(strict=True) != directory
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) & 0o022
        or not stat.S_ISDIR(info.st_mode)
    ):
        raise ValueError("Use a private owned socket directory for recovery-status.sock.")
    path = directory / "recovery-status.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        inode = path.lstat().st_ino
        try:
            path.chmod(0o660)
            listener.listen(8)
            yield listener
        finally:
            try:
                if path.lstat().st_ino == inode:
                    path.unlink()
            except FileNotFoundError:
                pass


def network_source(request):
    values = request.headers.getlist("x-epm-client-network")
    try:
        if len(values) != 1:
            return None
        address = ip_address(values[0])
        if str(address) != values[0] or not address.is_global:
            return None
        return str(ip_network((address, 24 if address.version == 4 else 64), strict=False))
    except ValueError:
        return None


class SharedIdentityHTTP:
    def __init__(self, admin, central, helpers, *, configuration, setup):
        self.admin, self.central, self.helpers = admin, central, helpers
        self.gateway = str(configuration.gateway_address)
        self.admin_host = setup.origins.admin.removeprefix("https://").encode("ascii")
        self.central_host = setup.origins.central.removeprefix("https://").encode("ascii")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return
        headers = scope["headers"]
        hosts = [value for key, value in headers if key == b"host"]
        if (
            scope["scheme"] != "https"
            or (scope.get("client") or ("",))[0] != self.gateway
            or [value for key, value in headers if key == b"x-forwarded-proto"] != [b"https"]
            or any(
                key in {b"forwarded", b"x-forwarded-host", b"x-forwarded-for"} for key, _ in headers
            )
        ):
            from app.platform.hosted_security_headers import API_SECURITY_HEADERS

            await Response(status_code=421, headers=API_SECURITY_HEADERS)(scope, receive, send)
            return
        if hosts == [self.admin_host]:
            await self.admin(scope, receive, send)
        elif hosts == [self.central_host]:
            handler = self.helpers if scope["path"] in HELPER_PATHS else self.central
            await handler(scope, receive, send)
        else:
            from app.platform.hosted_security_headers import API_SECURITY_HEADERS

            await Response(status_code=421, headers=API_SECURITY_HEADERS)(scope, receive, send)


def create_app(config_path):
    configuration = SharedDeployment.model_validate_json(read_private(config_path))
    deployment, setup = load_deployment(configuration.admin_configuration)
    registry, signer, ui = _deployment_resources(configuration, deployment, setup)

    def clock():
        return time_ns() // 1_000_000

    source = SourceBrowserDirectory(
        registry, configuration.host_relay_socket, relay_uid=configuration.host_relay_uid
    )
    bundle = build_admin_runtime(
        deployment,
        setup,
        ui_directory=ui["admin"],
        proxy=configuration.provider_proxy,
        clock=clock,
        source_inspector=source.inspect_source,
        integrity_relay=source,
    )
    engine = bundle.engine
    try:
        if bundle.recovery_mode:
            return _recovery_application(bundle, configuration, deployment, setup)

        assert engine is not None
        with engine.connect() as connection:
            if connection.execute(
                text("SELECT deployment_id, login_origin FROM control_meta")
            ).all() != [(deployment.deployment_id, setup.origins.central)]:
                raise ValueError("Current Admin registration differs from the deployed origin.")

        registry = _refreshable_registry(configuration, engine, source, deployment, setup)
        central, helper, handoffs, authority, claims = _central_services(
            _CentralRuntime(
                bundle=bundle,
                clock=clock,
                configuration=configuration,
                deployment=deployment,
                engine=engine,
                registry=registry,
                setup=setup,
                signer=signer,
                source=source,
                ui=ui,
            )
        )

        recovery_ingest, admin_scheduler = _recovery_services(
            bundle, clock, deployment, engine, registry
        )

        @asynccontextmanager
        async def lifespan(lifespan_app):
            stop_scheduler = asyncio.Event()
            scheduler_task = None
            relay_server = None
            lifespan_app.state.epm_ready = False
            try:
                with HostedWriterLock(deployment.writer_lock):
                    async with AsyncExitStack() as stack:
                        await _register_listeners(
                            configuration,
                            registry,
                            stack,
                            partial(
                                CentralHandoffDispatch,
                                handoffs,
                                session_authority=authority,
                                request_units=_start_unit_refresh(
                                    engine, source, clock, stack
                                ).request,
                                member_routing=MemberRoutingService(engine, clock=clock),
                            ),
                        )
                        relay_server, scheduler_task = _start_background(
                            stack,
                            stop_scheduler,
                            _BackgroundServices(
                                admin_scheduler=admin_scheduler,
                                configuration=configuration,
                                recovery_ingest=recovery_ingest,
                                registry=registry,
                            ),
                        )
                        await asyncio.to_thread(claims.reconcile, "hosted")
                        _start_claim_reconciler(claims, stack)
                        _start_policy_worker(
                            engine, source, clock, stack, recovery=bundle.recovery_mode
                        )
                        lifespan_app.state.epm_ready = not bundle.recovery_mode
                        try:
                            yield
                        finally:
                            lifespan_app.state.epm_ready = False
                            await _shutdown_services(relay_server, scheduler_task, stop_scheduler)
            finally:
                if bundle.admin_recovery_engine is not None:
                    bundle.admin_recovery_engine.dispose()
                engine.dispose()

        app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=lifespan)
        app.state.epm_ready = False
        app.mount(
            "/",
            SharedIdentityHTTP(
                bundle.app, central, helper, configuration=configuration, setup=setup
            ),
        )
        return app, configuration
    except BaseException:
        if bundle.admin_recovery_engine is not None:
            bundle.admin_recovery_engine.dispose()
        if engine is not None:
            engine.dispose()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configuration", type=Path, required=True)
    parser.add_argument("--tls-key", type=Path, required=True)
    parser.add_argument("--tls-certificate", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--health-port", type=int, default=8081)
    args = parser.parse_args()
    configure_hosted_logging("shared_identity")
    try:
        inspect("admin")
        if load_manifest(application_root() / "hosted-candidate.json").ui != "compiled_identity":
            raise ValueError("Install the shared identity package.")
        app, configuration = create_app(args.configuration)
        with internal_health_server(
            lambda: bool(getattr(app.state, "epm_ready", False)), port=args.health_port
        ):
            run_identity_tls(app, configuration.listen_address, args)
    except Exception as error:
        emit_structured_event(
            logging.getLogger(__name__),
            "shared_identity",
            "startup_failed",
            severity="ERROR",
            error_type=type(error).__name__,
        )
        parser.exit(3, "The protected shared identity candidate is unavailable.\n")


def _load_source_registry(configuration, deployment, setup, *, error_cls=ValueError):
    registry = SourceRegistry.model_validate_json(read_private(configuration.source_registry))
    if any(
        source.binding.deployment_id != deployment.deployment_id
        or source.binding.issuer != setup.realm.alias
        for source in registry.sources
    ):
        raise error_cls("Sources must belong to the registered deployment and realm.")
    return registry


def _deployment_resources(configuration, deployment, setup):
    if configuration.signing_key_id != setup.central_signing_key_ref:
        raise ValueError("Central signing identity differs from the protected setup.")
    registry = _load_source_registry(configuration, deployment, setup)
    key = Ed25519PrivateKey.from_private_bytes(read_private(configuration.signing_key, 32))
    signer = IdentitySigner(configuration.signing_key_id, key)
    root = Path(__file__).resolve().parents[3]
    ui = {component: root / f"{component}_build/dist" for component in ("admin", "central")}
    if not all((directory / "index.html").is_file() for directory in ui.values()):
        raise ValueError("Both identity builds are required.")
    return registry, signer, ui


def _recovery_application(bundle, configuration, deployment, setup):
    @asynccontextmanager
    async def recovery_lifespan(_app):
        try:
            with HostedWriterLock(deployment.writer_lock):
                yield
        finally:
            if bundle.admin_recovery_engine is not None:
                bundle.admin_recovery_engine.dispose()

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=recovery_lifespan)
    app.mount(
        "/",
        SharedIdentityHTTP(
            bundle.app,
            _recovery_mode_central_unavailable,
            _recovery_mode_central_unavailable,
            configuration=configuration,
            setup=setup,
        ),
    )
    return app, configuration


def _central_services(context: _CentralRuntime):

    attempts = CentralAttempts(context.engine, context.setup, context.source, clock=context.clock)
    readiness = AdminWorkspaceReadiness(context.engine)
    from app.modules.hosted_access.infrastructure.claim_source import (
        BreakGlassSourceClaim,
        ManagedSource,
    )
    from app.modules.hosted_access.infrastructure.automatic_claim import Claims

    invitations = CentralInvitations(
        context.engine,
        None,
        clock=context.clock,
        readiness=readiness,
        source_claim=BreakGlassSourceClaim(
            context.engine, context.source, context.signer, context.clock
        ),
    )

    invitations.automatic = Claims(
        context.engine,
        context.clock,
        ManagedSource(context.source, context.signer, context.clock),
        hosted_domain=context.setup.origins.central.removeprefix("https://login."),
    )
    login = CentralLogin(
        attempts,
        context.bundle.provider,
        deployment_id=context.deployment.deployment_id,
        readiness=readiness,
        invitations=invitations,
    )
    handoffs = CentralHandoffs(
        attempts,
        context.signer,
        context.source,
        readiness,
        deployment_id=context.deployment.deployment_id,
    )
    authority = CentralSessionAuthority(handoffs, context.bundle.provider)
    pairing = CentralPairing(
        attempts,
        PairingSource(
            context.registry.resolve_key, context.source.observe_pairing, clock=context.clock
        ),
        deployment_id=context.deployment.deployment_id,
    )
    central = build_central_identity_app(
        login,
        web_config=context.bundle.web_config,
        ui_directory=context.ui["central"],
        network_source=network_source,
        pairing=pairing,
        handoffs=handoffs,
        session_authority=authority,
        resolve_origin=context.registry.by_origin,
        email_link_enabled=context.configuration.operator_email_link_enabled
        and "email_link" in context.setup.realm.operator_methods,
    )
    helper = FirebaseHelpers(
        context.setup,
        context.configuration.provider_proxy,
        public_config=context.bundle.web_config["firebase"],
    )
    return central, helper, handoffs, authority, invitations.automatic


def _recovery_services(bundle, clock, deployment, engine, registry):
    def _resolve_summary_key(
        operator_id: str, workspace_id: str, key_id: str
    ) -> Ed25519PublicKey | None:
        for peer in registry.sources:
            if (
                peer.binding.scope.operator_id == operator_id
                and peer.binding.scope.workspace_id == workspace_id
                and peer.key_id == key_id
            ):
                return Ed25519PublicKey.from_public_bytes(bytes.fromhex(peer.public_key))
        return None

    recovery_ingest = RecoveryStatusIngestService(
        engine,
        resolve_public_key=_resolve_summary_key,
        clock=clock,
    )
    admin_scheduler = (
        AdminControlBackupScheduler(
            bundle.admin_recovery,
            deployment_id=deployment.deployment_id,
            clock=clock,
        )
        if bundle.admin_recovery is not None
        else None
    )
    return recovery_ingest, admin_scheduler


def _start_unit_refresh(engine, source, clock, stack):
    from app.modules.hosted_admin.infrastructure.unit_refresh import UnitRefreshWorker

    worker = UnitRefreshWorker(engine, source.inspect_source, clock)
    stop = asyncio.Event()

    async def run():
        while not stop.is_set():
            try:
                await asyncio.to_thread(worker.run_once)
            except Exception as error:
                logging.warning("Usage refresh unavailable (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(stop.wait(), 3)
            except TimeoutError:
                pass

    async def shutdown():
        stop.set()
        await task

    task = asyncio.create_task(run())
    stack.push_async_callback(shutdown)
    return worker


async def _register_listeners(configuration, registry, stack, dispatch):
    listeners = {}

    async def refresh():
        operators = {peer.binding.scope.operator_id for peer in registry.sources}
        for identifier in listeners.keys() - operators:
            await listeners.pop(identifier).aclose()
        for identifier in operators - listeners.keys():
            async with AsyncExitStack() as pending:
                listener = pending.enter_context(
                    owned_identity_socket(configuration.socket_directory, identifier)
                )
                await pending.enter_async_context(
                    own_identity_listener(
                        listener,
                        dispatch(lambda operator=identifier: registry.by_operator(operator)),
                        peer_uid=configuration.host_relay_uid,
                    )
                )
                listeners[identifier] = pending.pop_all()

    async def watch():
        while True:
            await asyncio.sleep(2)
            try:
                await refresh()
            except ValueError, OSError, ProviderDenied:
                logging.warning("Identity listener refresh unavailable")

    async def shutdown():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        for owner in listeners.values():
            await owner.aclose()

    task = asyncio.create_task(watch())
    stack.push_async_callback(shutdown)
    await refresh()


def _start_background(stack, stop_scheduler, context: _BackgroundServices):

    scheduler_task = None
    summary_listener = stack.enter_context(
        owned_relay_status_socket(context.configuration.socket_directory)
    )
    relay_server = RecoveryStatusRelayServer(
        summary_listener,
        context.recovery_ingest,
        allowed_uid=context.configuration.host_relay_uid,
    )
    relay_server.start()
    if context.admin_scheduler is not None:
        scheduler_task = asyncio.create_task(context.admin_scheduler.run_forever(stop_scheduler))
    return relay_server, scheduler_task


async def _shutdown_services(relay_server, scheduler_task, stop_scheduler):
    stop_scheduler.set()
    if scheduler_task is not None:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
    if relay_server is not None:
        await asyncio.to_thread(relay_server.stop)


def _start_policy_worker(engine, source, clock, stack, *, recovery):
    if recovery:
        return
    from app.modules.hosted_admin.infrastructure.policy_worker import PolicyWorker

    worker = PolicyWorker(engine, source, clock)
    stop = asyncio.Event()

    async def run():
        cursor = ""
        while not stop.is_set():
            try:
                cursor = await asyncio.to_thread(worker.run_once, cursor)
            except Exception as error:
                logging.warning("Policy worker unavailable (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(stop.wait(), 3)
            except TimeoutError:
                pass

    async def shutdown():
        stop.set()
        await task

    task = asyncio.create_task(run())
    stack.push_async_callback(shutdown)


def _start_claim_reconciler(claims, stack, *, interval_seconds: float = 3.0):
    async def reconcile_loop():
        cursor = ""
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                cursor = await asyncio.to_thread(claims.reconcile, "hosted", after=cursor, limit=6)
            except Exception as error:
                logging.warning("Hosted claim reconciliation unavailable: %s", type(error).__name__)

    async def shutdown():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    task = asyncio.create_task(reconcile_loop())
    stack.push_async_callback(shutdown)


def _refreshable_registry(configuration, engine, source, deployment, setup):
    def reload_registry():
        return _load_source_registry(configuration, deployment, setup, error_cls=ProviderDenied)

    registry = CurrentRegistry(reload_registry, engine)
    source.registry = registry
    return registry


if __name__ == "__main__":
    main()

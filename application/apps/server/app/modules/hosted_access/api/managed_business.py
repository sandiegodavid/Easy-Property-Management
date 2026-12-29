"""Admission for business routes on a managed Operator source."""

import re
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Callable
from uuid import UUID

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import compile_path

from app.modules.files.infrastructure.upload_scratch import (
    UploadScratchPool,
    UploadScratchPoolExhausted,
)
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.unit_capacity import capacity_reservation
from app.modules.hosted_access.api.middleware import (
    BUSINESS_ROOTS,
    FORBIDDEN_PREFIXES,
    SAFE_METHODS,
    SENSITIVE_HEADERS,
)
from app.modules.hosted_access.api.request_body import (
    HOSTED_UPLOAD_MAX_BODY_BYTES,
    MAX_BODY_BYTES,
    bounded_body,
)
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.domain.capabilities import (
    capabilities_for_role,
    has_capability,
)
from app.modules.hosted_access.domain.models import HostedAccessError
from app.modules.hosted_access.infrastructure.draft_leases import conflict
from app.modules.hosted_access.infrastructure.source_sessions import (
    AuthorizedMember,
    InsufficientRoleError,
    SourceSessions,
)
from app.platform.actor_context import (
    InsufficientCapabilityError,
    OperatorActor,
    current_required_capabilities,
    operator_actor_scope,
    required_capabilities_scope,
)
from app.platform.attempt_fences import PreparedEditRequired
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_security_headers import (
    API_SECURITY_HEADER_NAMES_LOWER,
    API_SECURITY_HEADERS,
    API_SECURITY_HEADERS_ASGI,
)
from app.platform.sqlite_engine import workspace_mutation_scope

DRAFT_LEASE = re.compile(r"/api/hosted/drafts/[0-9a-f-]{36}/lease")
EVIDENCE_UPLOAD_ROUTE = re.compile(r"^/api/condition-observations/[0-9a-f-]{36}/evidence$")
EDIT_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
COOKIE = IdentityCookiePolicy().operator
SMALL_BODY = 1024 * 1024


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _AdmittedSession:
    identity: WorkspaceScope
    restore: int
    session: object
    member: AuthorizedMember
    write: bool


@dataclass(frozen=True)
class ManagedBusinessInputs:
    readiness: Callable[[], bool]
    storage: object
    files: bool = False
    maintenance_active: Callable[[], bool] | None = None
    upload_scratch_pool: UploadScratchPool = field(default_factory=UploadScratchPool)


class ManagedSessionLost(RuntimeError):
    """The source withdrew authority before the workspace commit."""


def business_error(error):
    extra_headers: dict[str, str] = {}
    if isinstance(error, UploadScratchPoolExhausted):
        extra_headers["Retry-After"] = str(error.retry_after_seconds)
        error = HostedAccessError(error.code, str(error), 429)
    elif isinstance(error, PreparedEditRequired):
        error = conflict()
    elif isinstance(error, (InsufficientRoleError, InsufficientCapabilityError)):
        error = HostedAccessError(
            "insufficient_role",
            "Your workspace role changed; this action is no longer permitted.",
            403,
        )
    elif isinstance(error, (ProviderDenied, ManagedSessionLost)):
        error = HostedAccessError("hosted_session_expired", "Sign in again to this workspace.")
    elif isinstance(error, ProviderUnavailable):
        error = HostedAccessError(
            "hosted_session_unavailable", "Workspace access is unavailable.", 503
        )
    return JSONResponse(
        {"detail": {"code": error.code, "message": str(error)}},
        status_code=error.status,
        headers={**API_SECURITY_HEADERS, **extra_headers},
    )


@dataclass(frozen=True)
class BusinessAccess:
    sessions: SourceSessions
    central: object
    lock: object
    leases: object


class ManagedBusiness:
    def __init__(self, app, access: BusinessAccess, inputs, database, namespaces):
        sessions, central, lock, leases = (
            access.sessions,
            access.central,
            access.lock,
            access.leases,
        )
        self.sessions, self.lock, self.inputs, self.database = sessions, lock, inputs, database
        self.central = central
        self.leases = leases
        self.namespaces = {}
        for form, table in namespaces.items():
            self.namespaces.setdefault(table, []).append(form)
        self.routes = tuple(
            (method.upper(), compile_path(path)[0])
            for path, operations in app.openapi()["paths"].items()
            for method in operations
            if method in {"get", "head", "post", "put", "patch", "delete"}
        )

    def capabilities(self):
        if not self.inputs.readiness():
            return []
        return (
            ["records.read", "records.write", "files.read", "files.write"]
            if self.inputs.files
            else ["records.read", "records.write"]
        )

    def _request(self, scope, origin):
        path, method = scope["path"], scope["method"]
        root = path.split("/")[2]
        lease = method == "POST" and DRAFT_LEASE.fullmatch(path)
        if not lease and (
            root not in BUSINESS_ROOTS
            or any(path == prefix or path.startswith(prefix + "/") for prefix in FORBIDDEN_PREFIXES)
            or not any(method == verb and pattern.fullmatch(path) for verb, pattern in self.routes)
        ):
            raise HostedAccessError("hosted_route_forbidden", "Route is unavailable.", 403)
        if not path.isascii() or scope.get("raw_path", path.encode()) != path.encode():
            raise HostedAccessError("hosted_route_forbidden", "Route is unavailable.", 403)
        headers = _request_headers(scope)
        write = method not in SAFE_METHODS
        if headers.get("origin", origin) != origin or (write and "origin" not in headers):
            raise HostedAccessError("hosted_csrf_rejected", "Request verification failed.", 403)
        cookies = [item.strip().partition("=") for item in headers.get("cookie", "").split(";")]
        matches = [value for name, _, value in cookies if name == COOKIE]
        if len(matches) != 1:
            raise HostedAccessError("hosted_session_required", "Sign in to this workspace.")
        edit = headers.get("x-epm-draft-lease")
        if edit is not None and not EDIT_TOKEN.fullmatch(edit):
            raise HostedAccessError("hosted_headers_rejected", "Invalid edit authority.", 403)
        prepared = headers.get("x-epm-prepared-form")
        if prepared is not None:
            try:
                if not write or str(UUID(prepared)) != prepared:
                    raise ValueError()
            except ValueError as error:
                raise HostedAccessError(
                    "hosted_headers_rejected", "Invalid prepared form.", 403
                ) from error
        multipart = headers.get("content-type", "").lower().startswith("multipart/")
        uses_files = root in {"files", "file-links"} or multipart
        is_evidence_upload = (
            method == "POST"
            and multipart
            and (path == "/api/files" or bool(EVIDENCE_UPLOAD_ROUTE.fullmatch(path)))
        )
        limit = (
            HOSTED_UPLOAD_MAX_BODY_BYTES
            if is_evidence_upload
            else (MAX_BODY_BYTES if multipart else SMALL_BODY)
        )
        size = _body_size(headers, limit, write)
        return (
            matches[0],
            headers.get("x-epm-csrf"),
            write,
            uses_files,
            is_evidence_upload,
            size,
            edit,
            prepared,
        )

    async def dispatch(self, app, scope, receive, send, origin):
        response_started = False
        try:
            cookie, csrf, write, files, is_evidence_upload, size, edit, prepared = self._request(
                scope, origin
            )

            admit = self._admission(cookie, csrf, files, write)

            session, restore, identity, member = await run_in_threadpool(admit)
            actor = OperatorActor(
                reference=member.member_id,
                workspace_id=identity.workspace_id,
                session_reference=session.session_hash,
                edit_lease=edit,
                restore_generation=restore,
                member_id=member.member_id,
                display_name=member.display_name,
                role=member.role,
                capabilities=frozenset(cap.value for cap in capabilities_for_role(member.role)),
            )

            commit_guard = self._commit_guards(
                actor,
                admit,
                prepared,
                _AdmittedSession(
                    identity=identity,
                    restore=restore,
                    session=session,
                    member=member,
                    write=write,
                ),
            )
            reservation_outcome = None

            async def private_send(message):
                nonlocal response_started
                if message["type"] == "http.response.start":
                    response_started = True
                    if reservation_outcome is not None:
                        reservation_outcome.status_code = message["status"]
                    headers = [
                        (name, value)
                        for name, value in message["headers"]
                        if name.lower() not in API_SECURITY_HEADER_NAMES_LOWER
                    ]
                    message["headers"] = [*headers, *API_SECURITY_HEADERS_ASGI]
                await send(message)

            if hasattr(self.inputs.storage, "reserve_request"):
                storage_context = self.inputs.storage.reserve_request(
                    size,
                    write=write,
                    source_epoch=session.access_epoch,
                    purpose="file_upload" if files else "business_write",
                )
            else:
                storage_context = self.inputs.storage.reserve(size, write=write)

            with ExitStack() as stack:
                if is_evidence_upload:
                    stack.enter_context(self.inputs.upload_scratch_pool.reserve(size))
                outcome_handle = stack.enter_context(storage_context)
                reservation_outcome = outcome_handle
                async with bounded_body(
                    receive, max_bytes=size, is_upload=is_evidence_upload
                ) as replay:
                    with (
                        capacity_reservation(outcome_handle),
                        required_capabilities_scope(),
                        operator_actor_scope(actor),
                        workspace_mutation_scope(
                            self.database,
                            commit_guard,
                            namespaces=self.namespaces,
                            prepared_form=prepared,
                        ),
                    ):
                        await app(scope, replay, private_send)
        except (
            ProviderDenied,
            ProviderUnavailable,
            HostedAccessError,
            InsufficientCapabilityError,
            UploadScratchPoolExhausted,
        ) as error:
            if response_started:
                raise
            await business_error(error)(scope, receive, send)

    def _admission(self, cookie, csrf, files, write):
        def admit():
            if self.inputs.maintenance_active is not None and self.inputs.maintenance_active():
                raise HostedAccessError("maintenance_in_progress", "Updating your workspace.", 503)
            capabilities = self.capabilities()
            if not capabilities:
                raise ProviderUnavailable()
            if files and ("files.write" if write else "files.read") not in capabilities:
                raise HostedAccessError(
                    "hosted_capability_forbidden", "File action unavailable.", 403
                )
            if write:
                session, restore, member = self.sessions.authorize_member_with_restore(
                    cookie, csrf=csrf, write=True
                )
            else:
                session, restore, member = (
                    self.sessions.authorize_member_read_with_restore_and_refresh(
                        cookie, self.central
                    )
                )
            return session, restore, self.sessions.destination.binding().scope, member

        return admit

    def _commit_guards(self, actor, admit, prepared, context: _AdmittedSession):
        def validate_commit():
            _verify_commit_session(self.leases, actor, admit, prepared, context)

        @contextmanager
        def commit_guard():
            with self.lock:
                validate_commit()
                yield validate_commit

        return commit_guard


def _verify_commit_session(leases, actor, admit, prepared, context: _AdmittedSession) -> None:
    try:
        current, current_restore, current_identity, current_member = admit()
        if (
            current.session_id != context.session.session_id
            or current.access_epoch != context.session.access_epoch
            or current_restore != context.restore
            or current_identity != context.identity
            or current_member.member_id != context.member.member_id
        ):
            raise ProviderDenied()
        for capability in current_required_capabilities():
            if not has_capability(current_member.role, capability):
                raise InsufficientCapabilityError(capability)
        recovery = leases.current_recovery.get()
        if recovery and prepared and recovery != prepared:
            raise PreparedEditRequired()
        edit_form = recovery or prepared
        if edit_form:
            leases.verify(edit_form, actor)
    except InsufficientCapabilityError, InsufficientRoleError:
        raise
    except ProviderDenied as error:
        raise ManagedSessionLost() from error
    except HostedAccessError as error:
        if error.code != "hosted_draft_lease_conflict":
            raise
        raise PreparedEditRequired() from error


def _request_headers(scope):
    headers = {}
    for label, value in scope["headers"]:
        name = label.decode("latin1")
        if name in headers and name in SENSITIVE_HEADERS | {
            "content-type",
            "transfer-encoding",
            "x-epm-prepared-form",
        }:
            raise HostedAccessError("hosted_headers_rejected", "Ambiguous request headers.", 403)
        headers[name] = value.decode("latin1")
    return headers


def _body_size(headers, limit, write):
    declared = headers.get("content-length")
    if declared is not None and (not declared.isdecimal() or len(declared) > 10):
        raise HostedAccessError("hosted_body_rejected", "Invalid request size.", 400)
    if declared is not None and "transfer-encoding" in headers:
        raise HostedAccessError("hosted_body_rejected", "Ambiguous request size.", 400)
    size = int(declared) if declared is not None else limit if write else 0
    if size > (limit if write else 0):
        raise HostedAccessError("request_payload_too_large", "Request exceeds its limit.", 413)
    return size

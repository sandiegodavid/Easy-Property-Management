"""Provider-neutral trusted invocation identity; never populated from business payloads."""

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

from fastapi import Request

SAFE_HTTP_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class InsufficientCapabilityError(PermissionError):
    """Raised when the authenticated workspace member lacks the required capability."""

    code = "insufficient_role"
    status_code = 403

    def __init__(
        self,
        capability: str,
        message: str = "Your workspace role does not permit this action.",
    ) -> None:
        super().__init__(message)
        self.capability = capability


@dataclass(frozen=True)
class OperatorActor:
    reference: str
    workspace_id: str
    session_reference: str | None = None
    edit_lease: str | None = None
    restore_generation: int | None = None
    member_id: str | None = None
    display_name: str | None = None
    role: str | None = None
    capabilities: frozenset[str] | None = None

    def __post_init__(self):
        for value in (self.reference, self.workspace_id):
            if str(UUID(value)) != value:
                raise ValueError("Operator identity must use canonical UUIDs.")
        if self.member_id is not None and str(UUID(self.member_id)) != self.member_id:
            raise ValueError("Member identity must use a canonical UUID.")

    def has_capability(self, capability: str) -> bool:
        if self.capabilities is None:
            return True
        return str(capability) in self.capabilities


@dataclass(frozen=True)
class SupportActor:
    principal_id: str
    admin_operation_id: str | None = None

    def __post_init__(self):
        if not self.principal_id or not self.principal_id.strip():
            raise ValueError("Support actor requires a non-empty principal_id.")


_operator_actor: ContextVar[OperatorActor | None] = ContextVar("operator_actor", default=None)
_support_actor: ContextVar[SupportActor | None] = ContextVar("support_actor", default=None)
_required_capabilities: ContextVar[list[str] | None] = ContextVar(
    "required_capabilities", default=None
)


def current_operator_actor() -> OperatorActor | None:
    return _operator_actor.get()


def current_support_actor() -> SupportActor | None:
    return _support_actor.get()


def current_required_capabilities() -> frozenset[str]:
    recorded = _required_capabilities.get()
    return frozenset(recorded) if recorded else frozenset()


def record_required_capability(capability: str) -> None:
    recorded = _required_capabilities.get()
    if recorded is not None and str(capability) not in recorded:
        recorded.append(str(capability))


def assert_actor_capability(capability: str) -> None:
    """Record required capability for commit-time recheck and enforce on current actor."""
    cap = str(capability)
    record_required_capability(cap)
    actor = _operator_actor.get()
    if actor is not None and not actor.has_capability(cap):
        raise InsufficientCapabilityError(cap)


def require_capability(capability: str) -> Callable[[], None]:
    """FastAPI endpoint dependency enforcing a single named capability."""
    cap = str(capability)

    def _guard() -> None:
        assert_actor_capability(cap)

    return _guard


def route_capability_dependency(read: str, write: str) -> Callable[[Request], None]:
    """FastAPI router dependency mapping safe methods to `read` and mutations to `write`."""
    read_cap, write_cap = str(read), str(write)

    def _guard(request: Request) -> None:
        cap = read_cap if request.method.upper() in SAFE_HTTP_METHODS else write_cap
        assert_actor_capability(cap)

    return _guard


@contextmanager
def required_capabilities_scope():
    """Per-request mutable list shared across ASGI dependencies and commit guards."""
    token = _required_capabilities.set([])
    try:
        yield
    finally:
        _required_capabilities.reset(token)


@contextmanager
def operator_actor_scope(actor: OperatorActor):
    """Task-local scope also copied by the standard threadpool invocation boundary."""
    token = _operator_actor.set(actor)
    try:
        yield
    finally:
        _operator_actor.reset(token)


@contextmanager
def support_actor_scope(actor: SupportActor):
    """Task-local scope attributing hosted Support break-glass mutations to system/admin."""
    if _operator_actor.get() is not None:
        raise RuntimeError("Support actor scope cannot be nested inside operator actor scope.")
    token = _support_actor.set(actor)
    try:
        yield
    finally:
        _support_actor.reset(token)

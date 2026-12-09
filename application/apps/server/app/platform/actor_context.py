"""Provider-neutral trusted invocation identity; never populated from business payloads."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class OperatorActor:
    reference: str
    workspace_id: str
    session_reference: str | None = None
    edit_lease: str | None = None
    restore_generation: int | None = None

    def __post_init__(self):
        for value in (self.reference, self.workspace_id):
            if str(UUID(value)) != value:
                raise ValueError("Operator identity must use canonical UUIDs.")


@dataclass(frozen=True)
class SupportActor:
    principal_id: str
    admin_operation_id: str | None = None

    def __post_init__(self):
        if not self.principal_id or not self.principal_id.strip():
            raise ValueError("Support actor requires a non-empty principal_id.")


_operator_actor: ContextVar[OperatorActor | None] = ContextVar("operator_actor", default=None)
_support_actor: ContextVar[SupportActor | None] = ContextVar("support_actor", default=None)


def current_operator_actor() -> OperatorActor | None:
    return _operator_actor.get()


def current_support_actor() -> SupportActor | None:
    return _support_actor.get()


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

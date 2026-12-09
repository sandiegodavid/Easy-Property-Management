"""Lease-owned immutable command identities and receipts."""

from dataclasses import dataclass
from typing import Literal, TypedDict

from app.modules.leases.application.command_specs import (
    LEASE_COMMAND_SPECS,
    lease_receipt_marker,
)
from app.platform.command_history import canonical_json, fingerprint

__all__ = [
    "COMMAND_ACTIONS",
    "LeaseCommandAction",
    "LeaseCommandIdentity",
    "LeaseCommandReceipt",
    "TIMELINE_ACTIONS",
    "canonical_json",
    "fingerprint",
    "receipt_audit",
]

LeaseCommandAction = Literal[
    "create",
    "patch",
    "replace_initial_term",
    "record_operating_note",
    "add_participant",
    "update_participant",
    "remove_participant",
    "execute",
    "ended",
    "early_move_out",
    "correct_move_out",
    "correct_start_date",
    "terminated",
    "void",
    "add_renewal_option",
    "decide_renewal_option",
    "update_renewal_option",
    "create_termination_case",
    "add_termination_proposal",
    "accept_termination_proposal",
    "transition_termination_case",
    "complete_termination_case",
]
COMMAND_ACTIONS = frozenset(LEASE_COMMAND_SPECS)
TIMELINE_ACTIONS = frozenset(
    {
        "execute",
        "early_move_out",
        "correct_move_out",
        "ended",
        "terminated",
        "void",
        "complete_termination_case",
    }
)


@dataclass(frozen=True)
class LeaseCommandIdentity:
    action: LeaseCommandAction
    target_kind: Literal["lease", "termination_case", "space"]
    target_id: str
    expected_revision: int
    idempotency_key: str
    payload: dict[str, object]

    def request_json(self) -> str:
        return canonical_json(
            {
                "action": self.action,
                "targetKind": self.target_kind,
                "targetId": self.target_id,
                "expectedLeaseRevision": self.expected_revision,
                "payload": self.payload,
            }
        )


class LeaseCommandReceipt(TypedDict):
    id: str
    lease_id: str
    idempotency_key: str
    action: str
    expected_revision: int
    result_revision: int
    effective: int
    request_json: str
    request_fingerprint: str
    response_json: str
    response_fingerprint: str
    correlation_id: str
    created_at: str


def receipt_audit(receipt: LeaseCommandReceipt) -> dict[str, object]:
    """Bind both payloads without putting private lease context in general activity."""
    return lease_receipt_marker(receipt)

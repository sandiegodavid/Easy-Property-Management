"""Portfolio-owned inventory command identities and immutable receipts."""

from dataclasses import dataclass
from typing import Literal

from app.modules.portfolio.application.inventory_command_specs import (
    INVENTORY_COMMAND_SPECS,
    inventory_receipt_marker,
)
from app.modules.portfolio.application.ports import PropertyView
from app.platform.command_history import canonical_json, fingerprint

__all__ = [
    "INVENTORY_ACTIONS",
    "InventoryAction",
    "InventoryCommand",
    "address_time_zone_changed",
    "canonical_json",
    "fingerprint",
    "inventory_state",
    "receipt_audit",
]

InventoryAction = Literal[
    "create_property",
    "patch_property",
    "archive_property",
    "restore_property",
    "replace_ownerships",
    "add_space",
    "patch_space",
    "archive_space",
    "restore_space",
]
INVENTORY_ACTIONS = frozenset(INVENTORY_COMMAND_SPECS)


def address_time_zone_changed(current, proposed):
    """Compare normalized lookup inputs; address line 2 does not select a zone."""
    return any(
        current[field] != proposed[field]
        for field in ("address_line_1", "city", "region", "postal_code", "country_code")
    )


@dataclass(frozen=True)
class InventoryCommand:
    action: InventoryAction
    target_id: str | None
    expected_revision: int
    idempotency_key: str
    payload: dict[str, object]

    def request_json(self) -> str:
        return canonical_json(
            {
                "action": self.action,
                "targetId": self.target_id,
                "expectedPropertyRevision": self.expected_revision,
                "payload": self.payload,
            }
        )


def receipt_audit(receipt: dict[str, object]) -> dict[str, object]:
    return inventory_receipt_marker(receipt)


def inventory_state(raw: PropertyView) -> dict[str, object]:
    """Inventory facts only; independent status writers own Space revision/time."""
    property, ownerships, _, spaces = raw
    return {
        "property": property.to_dict(),
        "ownerships": sorted((item.to_dict() for item in ownerships), key=lambda item: item["id"]),
        "spaces": sorted(
            (
                {
                    "normalizedName": item.normalized_name,
                    "archivedByPropertyOperationId": item.archived_by_property_operation_id,
                    **{
                        key: value
                        for key, value in item.to_dict().items()
                        if key not in {"revision", "updatedAt"}
                    },
                }
                for item in spaces
            ),
            key=lambda item: item["id"],
        ),
    }

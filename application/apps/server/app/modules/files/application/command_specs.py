"""Declarative command specs and brownfield receipt adapter for Files commands."""

from __future__ import annotations

from app.modules.files.application.commands import command_fingerprint
from app.platform.command_history import CommandSpec, EventRule, ReceiptAdapter

FILE_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="file_command_operation",
    aggregate_id_field="link_id",
    revision_field=None,
    response_json_field="result_json",
    response_fingerprint_field=None,
    expected_revision_field=None,
    result_revision_field=None,
    effective_field=None,
    ensure_ascii=False,
    request_fingerprint_fn=lambda row, _raw, req: command_fingerprint(str(row["action"]), req),
    marker_snapshot_fn=dict,
    timestamp_canonical_strict=False,
    revisioned=False,
    allowed_actor_kinds=frozenset({"local_operator", "hosted_operator"}),
)

FILE_COMMAND_SPECS: dict[str, CommandSpec] = {
    "upload": CommandSpec(
        action="upload",
        is_create=True,
        noop_policy="never",
        event_rules=(
            EventRule("file", "created", role="business", match_scope="correlated", owned=False),
            EventRule(
                "file_link", "created", role="business", match_scope="aggregate", owned=False
            ),
        ),
    ),
    "archive_link": CommandSpec(
        action="archive_link",
        is_create=False,
        noop_policy="never",
        event_rules=(
            EventRule(
                "file_link", "archived", role="business", match_scope="aggregate", owned=False
            ),
        ),
    ),
}

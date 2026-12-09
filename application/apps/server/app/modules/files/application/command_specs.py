"""Declarative command specs for Files commands."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, EventRule

FILE_COMMAND_SPECS: dict[str, CommandSpec] = {
    "upload": CommandSpec(
        action="upload",
        scope_kind="file",
        target_kind="file",
        is_create=True,
        noop_policy="never",
        event_rules=(
            EventRule("file", "created"),
            EventRule("file_link", "created", role="child"),
        ),
    ),
    "archive_link": CommandSpec(
        action="archive_link",
        scope_kind="file_link",
        target_kind="file_link",
        is_create=False,
        noop_policy="never",
        event_rules=(EventRule("file_link", "archived"),),
    ),
}

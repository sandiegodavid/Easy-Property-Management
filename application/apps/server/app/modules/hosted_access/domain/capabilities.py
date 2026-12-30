"""Centralized SEC-002 workspace role taxonomy and capability registry.

All hosted business routers, DestinationHTTP routers, and commit-time guards
authorize against this single capability registry rather than ad-hoc role checks.
Standalone local mode binds ``StandaloneFullCapabilityActor``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

WorkspaceRole = Literal["primary", "administrator", "editor", "reader"]
WORKSPACE_ROLES: tuple[WorkspaceRole, ...] = (
    "primary",
    "administrator",
    "editor",
    "reader",
)


class Capability(StrEnum):
    """Explicit SEC-002 capability vocabulary."""

    # Business reads
    PORTFOLIO_READ = "portfolio.read"
    LEASES_READ = "leases.read"
    FINANCE_READ = "finance.read"
    MAINTENANCE_READ = "maintenance.read"
    INSPECTIONS_READ = "inspections.read"
    TASKS_READ = "tasks.read"
    COMMUNICATIONS_READ = "communications.read"
    OWNERS_READ = "owners.read"
    PROVIDERS_READ = "providers.read"
    REPORTS_READ = "reports.read"
    HOME_READ = "home.read"
    SEARCH_READ = "search.read"
    AUDIT_READ = "audit.read"

    # Individual evidence
    FILES_READ = "files.read"

    # Business writes
    PORTFOLIO_WRITE = "portfolio.write"
    LEASES_WRITE = "leases.write"
    FINANCE_WRITE = "finance.write"
    MAINTENANCE_WRITE = "maintenance.write"
    INSPECTIONS_WRITE = "inspections.write"
    TASKS_WRITE = "tasks.write"
    COMMUNICATIONS_WRITE = "communications.write"
    OWNERS_WRITE = "owners.write"
    PROVIDERS_WRITE = "providers.write"
    COVERAGE_WRITE = "coverage.write"

    # Evidence writes
    FILES_WRITE = "files.write"

    # AI & intake draft review
    AI_REVIEW = "ai.review"

    # Personal state
    PREFERENCES_SELF_WRITE = "preferences.self.write"
    SESSIONS_SELF_MANAGE = "sessions.self.manage"
    PROFILE_SELF_WRITE = "profile.self.write"
    TEAM_SELF_LEAVE = "team.self.leave"

    # Unfinished drafts & leases
    RECOVERY_SELF_WRITE = "recovery.self.write"
    RECOVERY_ORPHANED_RECONCILE = "recovery.orphaned.reconcile"

    # Operational settings
    SETTINGS_PROVIDER_CATEGORIES_WRITE = "settings.provider_categories.write"
    SETTINGS_AI_CONFIG_WRITE = "settings.ai_config.write"
    SETTINGS_INTEGRATIONS_WRITE = "settings.integrations.write"
    PORTALS_GRANTS_MANAGE = "portals.grants.manage"

    # Team roster & management
    TEAM_READ_SUMMARY = "team.read_summary"
    TEAM_READ_DETAILS = "team.read_details"
    TEAM_MANAGE_STANDARD = "team.manage_standard"
    TEAM_MANAGE_ADMIN = "team.manage_admin"

    # Primary custody
    WORKSPACE_PRIMARY_TRANSFER = "workspace.primary.transfer"
    WORKSPACE_PRIMARY_ACCEPT = "workspace.primary.accept"

    # Workspace protection & billing
    WORKSPACE_SUBSCRIPTION_MANAGE = "workspace.subscription.manage"
    WORKSPACE_RECOVERY_RESTORE = "workspace.recovery.restore"
    WORKSPACE_EXPORT_FULL = "workspace.export.full"
    WORKSPACE_EXPORT_CSV = "workspace.export.csv"
    WORKSPACE_ERASURE_REQUEST = "workspace.erasure.request"


BUSINESS_READ_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.PORTFOLIO_READ,
        Capability.LEASES_READ,
        Capability.FINANCE_READ,
        Capability.MAINTENANCE_READ,
        Capability.INSPECTIONS_READ,
        Capability.TASKS_READ,
        Capability.COMMUNICATIONS_READ,
        Capability.OWNERS_READ,
        Capability.PROVIDERS_READ,
        Capability.REPORTS_READ,
        Capability.HOME_READ,
        Capability.SEARCH_READ,
        Capability.AUDIT_READ,
    }
)

BUSINESS_WRITE_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.PORTFOLIO_WRITE,
        Capability.LEASES_WRITE,
        Capability.FINANCE_WRITE,
        Capability.MAINTENANCE_WRITE,
        Capability.INSPECTIONS_WRITE,
        Capability.TASKS_WRITE,
        Capability.COMMUNICATIONS_WRITE,
        Capability.OWNERS_WRITE,
        Capability.PROVIDERS_WRITE,
        Capability.COVERAGE_WRITE,
    }
)

_READER_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        *BUSINESS_READ_CAPABILITIES,
        Capability.FILES_READ,
        Capability.PREFERENCES_SELF_WRITE,
        Capability.SESSIONS_SELF_MANAGE,
        Capability.PROFILE_SELF_WRITE,
        Capability.TEAM_SELF_LEAVE,
        Capability.TEAM_READ_SUMMARY,
        Capability.WORKSPACE_PRIMARY_ACCEPT,
    }
)

_EDITOR_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        *_READER_CAPABILITIES,
        *BUSINESS_WRITE_CAPABILITIES,
        Capability.FILES_WRITE,
        Capability.AI_REVIEW,
        Capability.RECOVERY_SELF_WRITE,
    }
)

_ADMINISTRATOR_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        *_EDITOR_CAPABILITIES,
        Capability.RECOVERY_ORPHANED_RECONCILE,
        Capability.SETTINGS_PROVIDER_CATEGORIES_WRITE,
        Capability.SETTINGS_AI_CONFIG_WRITE,
        Capability.SETTINGS_INTEGRATIONS_WRITE,
        Capability.PORTALS_GRANTS_MANAGE,
        Capability.TEAM_READ_DETAILS,
        Capability.TEAM_MANAGE_STANDARD,
    }
)

_PRIMARY_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        *(
            _ADMINISTRATOR_CAPABILITIES
            - {Capability.TEAM_SELF_LEAVE, Capability.WORKSPACE_PRIMARY_ACCEPT}
        ),
        Capability.TEAM_MANAGE_ADMIN,
        Capability.WORKSPACE_PRIMARY_TRANSFER,
        Capability.WORKSPACE_SUBSCRIPTION_MANAGE,
        Capability.WORKSPACE_RECOVERY_RESTORE,
        Capability.WORKSPACE_EXPORT_FULL,
        Capability.WORKSPACE_EXPORT_CSV,
        Capability.WORKSPACE_ERASURE_REQUEST,
    }
)

ROLE_CAPABILITIES: Mapping[WorkspaceRole, frozenset[Capability]] = {
    "primary": _PRIMARY_CAPABILITIES,
    "administrator": _ADMINISTRATOR_CAPABILITIES,
    "editor": _EDITOR_CAPABILITIES,
    "reader": _READER_CAPABILITIES,
}

LOCAL_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        *BUSINESS_READ_CAPABILITIES,
        Capability.FILES_READ,
        *BUSINESS_WRITE_CAPABILITIES,
        Capability.FILES_WRITE,
        Capability.AI_REVIEW,
        Capability.PREFERENCES_SELF_WRITE,
        Capability.RECOVERY_SELF_WRITE,
        Capability.SETTINGS_PROVIDER_CATEGORIES_WRITE,
        Capability.SETTINGS_AI_CONFIG_WRITE,
        Capability.SETTINGS_INTEGRATIONS_WRITE,
        Capability.PORTALS_GRANTS_MANAGE,
        Capability.WORKSPACE_EXPORT_FULL,
        Capability.WORKSPACE_EXPORT_CSV,
    }
)


def capabilities_for_role(role: str) -> frozenset[Capability]:
    """Return the exact immutable capability set for a workspace role."""
    if role not in ROLE_CAPABILITIES:
        raise ValueError(f"Unsupported workspace role: {role!r}")
    return ROLE_CAPABILITIES[role]


def has_capability(role: str, capability: Capability | str) -> bool:
    """Return True when ``role`` holds ``capability``."""
    try:
        cap = capability if isinstance(capability, Capability) else Capability(capability)
    except ValueError:
        return False
    return cap in capabilities_for_role(role)


def can_manage_target_role(actor_role: str, target_role: str) -> bool:
    """Return True when ``actor_role`` can invite, change, or remove ``target_role``."""
    if target_role == "primary" or target_role not in ROLE_CAPABILITIES:
        return False
    if target_role == "administrator":
        return has_capability(actor_role, Capability.TEAM_MANAGE_ADMIN)
    return has_capability(actor_role, Capability.TEAM_MANAGE_STANDARD)


def capability_names_for_role(role: str) -> tuple[str, ...]:
    """Return deterministically sorted string capability identifiers for UI bootstrap."""
    return tuple(sorted(cap.value for cap in capabilities_for_role(role)))


@dataclass(frozen=True)
class StandaloneFullCapabilityActor:
    """Standalone local actor granting all local capabilities without sign-in."""

    mode: Literal["standalone"] = "standalone"
    role: None = None
    capabilities: frozenset[Capability] = LOCAL_CAPABILITIES

    def has(self, capability: Capability | str) -> bool:
        try:
            cap = capability if isinstance(capability, Capability) else Capability(capability)
        except ValueError:
            return False
        return cap in self.capabilities

"""Effective concerns with optional names and eligible message origins."""

from app.modules.exports.application.export_targets import communication_statuses
from app.modules.exports.application.operational_reader import OperationalReader


def _concerns(ctx):
    blocked = ctx.read_blocked_modules
    owner, location, origin = "NULL", "NULL property_name,NULL space_name", "NULL"
    joins = []
    if "parties" not in blocked:
        owner = "a.display_name"
        joins.append("LEFT JOIN parties a ON a.id=x.owner_party_id")
    if "portfolio" not in blocked:
        location = "p.display_name property_name,s.display_name space_name"
        joins.append(
            "LEFT JOIN properties p ON p.id=x.property_id LEFT JOIN spaces s ON s.id=x.space_id"
        )
    if "communications" not in blocked:
        origin = "c.id"
        joins.append(
            f"LEFT JOIN communications c ON c.id=x.originating_communication_id AND c.status IN {communication_statuses(ctx)}"
        )
    return f"""SELECT x.id concern_id,x.owner_party_id,{owner} owner_name,x.property_id,{location},x.space_id,x.lease_id,x.tenant_party_id,{origin} originating_communication_id,
    x.concern_type,x.summary,x.description,x.priority,x.status,x.raised_at_utc,x.property_timezone_snapshot time_zone,
    x.resolved_at_utc,x.resolution_summary,x.dismissed_at_utc,x.dismissal_reason
    FROM owner_concerns x {" ".join(joins)} WHERE NOT EXISTS(SELECT 1 FROM owner_concerns n WHERE n.replaces_concern_id=x.id)"""


def build_concern_export_readers():
    return {
        "owners/concerns": OperationalReader(
            "owners/concerns", _concerns, (("raised_local", "raised_at_utc", "time_zone"),)
        )
    }

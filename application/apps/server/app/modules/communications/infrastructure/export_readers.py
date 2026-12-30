"""Only eligible current communications and their selected edges."""

from app.modules.exports.application.export_targets import communication_statuses, permitted_target
from app.modules.exports.application.operational_reader import OperationalReader


def _messages(ctx):
    return f"""SELECT id communication_id,direction,channel,status,occurred_at_utc,occurred_timezone time_zone,recorded_at recorded_at_utc,subject,body
    FROM communications WHERE status IN {communication_statuses(ctx)}"""


def _participants(ctx):
    return f"""SELECT p.id participant_id,p.communication_id,p.party_id,a.display_name party_name,p.party_contact_method_id contact_id,p.role
    FROM communication_participants p LEFT JOIN communications c ON c.id=p.communication_id
    LEFT JOIN parties a ON a.id=p.party_id WHERE c.id IS NULL OR c.status IN {communication_statuses(ctx)}"""


def _links(ctx):
    allowed = permitted_target(ctx, "l.entity_type", "l.entity_id")
    return f"""SELECT l.id link_id,l.communication_id,l.entity_type,l.entity_id,l.property_timezone_snapshot property_time_zone
    FROM communication_links l LEFT JOIN communications c ON c.id=l.communication_id
    WHERE (c.id IS NULL OR c.status IN {communication_statuses(ctx)}) AND ({allowed})"""


def build_communication_export_readers():
    return {
        "communications/communications": OperationalReader(
            "communications/communications",
            _messages,
            (("occurred_local", "occurred_at_utc", "time_zone"),),
        ),
        "communications/participants": OperationalReader(
            "communications/participants", _participants
        ),
        "communications/links": OperationalReader("communications/links", _links),
    }

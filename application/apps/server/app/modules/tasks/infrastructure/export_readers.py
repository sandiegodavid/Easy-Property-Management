"""Task and reminder projections with recorded local calendar days."""

from app.modules.exports.application.export_targets import permitted_target
from app.modules.exports.application.operational_reader import OperationalReader, local


def _tasks(ctx):
    allowed = permitted_target(ctx, "x.related_entity_type", "x.related_entity_id")
    return f"""SELECT id task_id,title,status,priority,is_all_day,
    export_due_day(due_at_utc,due_timezone) due_on,due_at_utc,due_timezone due_time_zone,
    completed_at_utc,cancelled_at_utc,
    CASE WHEN visible THEN related_entity_type END related_type,
    CASE WHEN visible THEN related_entity_id END related_id,
    CASE WHEN visible AND related_entity_type NOT IN ('communication','prepaid_check') THEN related_label END related_label,
    waiting_for_kind,CASE WHEN waiting_for_kind IS NOT NULL THEN waiting_for_label END waiting_for_label,
    CASE WHEN waiting_for_kind IS NOT NULL THEN follow_up_at_utc END follow_up_at_utc,
    CASE WHEN waiting_for_kind IS NOT NULL THEN follow_up_timezone END follow_up_time_zone,
    notes,outcome_note FROM (SELECT x.*,{allowed} visible FROM tasks x WHERE x.deleted_at_utc IS NULL)"""


def _day(instant, zone):
    value = local(instant, zone)
    return value[:10] if value else None


class TaskReader(OperationalReader):
    def read_batches(self, connection, context, scope):
        db = connection.connection.driver_connection
        db.create_function("export_due_day", 2, _day)
        try:
            yield from super().read_batches(connection, context, scope)
        finally:
            db.create_function("export_due_day", 2, None)


def _reminders(ctx):
    return """SELECT r.id reminder_id,r.task_id,r.remind_at_utc,t.due_timezone time_zone,r.status,r.acknowledged_at_utc,r.dismissed_at_utc
    FROM task_reminders r LEFT JOIN tasks t ON t.id=r.task_id WHERE t.deleted_at_utc IS NULL"""


def build_task_export_readers():
    return {
        "tasks/tasks": TaskReader(
            "tasks/tasks",
            _tasks,
            (
                ("due_local", "due_at_utc", "due_time_zone"),
                ("follow_up_local", "follow_up_at_utc", "follow_up_time_zone"),
            ),
        ),
        "tasks/reminders": OperationalReader(
            "tasks/reminders", _reminders, (("remind_local", "remind_at_utc", "time_zone"),)
        ),
    }

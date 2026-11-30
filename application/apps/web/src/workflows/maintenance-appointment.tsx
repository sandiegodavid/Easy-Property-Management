import type { ReactNode } from "react";
import { scalar } from "@epm/contracts/workflows";
import { formatScheduledTime } from "../shared/home-time";

export function MaintenanceAppointment({
  item,
  actions,
}: {
  item: Record<string, unknown>;
  actions?: ReactNode;
}) {
  const status = scalar(item.status)
    .replaceAll("_", " ")
    .replace(/^./, (letter) => letter.toUpperCase());
  return (
    <div className="maintenance-appointment">
      <header className="child-record-heading">
        <div className="child-record-title-group">
          <h4>{scalar(item.purpose, "Appointment")}</h4>
          <span className="record-pill">{status}</span>
        </div>
        {actions && <div className="child-record-actions">{actions}</div>}
      </header>
      <dl className="maintenance-appointment-times">
        {[
          ["Starts", "startsAtUtc"],
          ["Ends", "endsAtUtc"],
        ].map(([title, field]) => (
          <div key={field}>
            <dt>{title}</dt>
            <dd>
              {item[field] ? (
                <time dateTime={scalar(item[field])}>
                  {formatScheduledTime(scalar(item[field]), scalar(item.scheduledTimezone, ""))}
                </time>
              ) : (
                "Not specified"
              )}
            </dd>
          </div>
        ))}
      </dl>
      {!!item.instructions && (
        <p>
          <strong>Instructions:</strong> {scalar(item.instructions)}
        </p>
      )}
      {!!item.outcomeNote && (
        <p>
          <strong>Outcome:</strong> {scalar(item.outcomeNote)}
        </p>
      )}
      {!!item.cancellationReason && (
        <p>
          <strong>Cancellation reason:</strong> {scalar(item.cancellationReason)}
        </p>
      )}
    </div>
  );
}

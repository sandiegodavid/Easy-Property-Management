import type { ReactNode } from "react";
import { scalar } from "@epm/contracts/workflows";
import { formatScheduledTime } from "../shared/home-time";

export function formatAppointmentRange(
  startsAtUtc: string,
  endsAtUtc: string,
  timeZone: string,
): string {
  if (!startsAtUtc) return "Not scheduled";
  const startText = formatScheduledTime(startsAtUtc, timeZone);
  if (!endsAtUtc) return startText;
  const startDate = new Date(startsAtUtc);
  const endDate = new Date(endsAtUtc);
  if (Number.isNaN(startDate.getTime()) || Number.isNaN(endDate.getTime())) {
    return `${startText} – ${formatScheduledTime(endsAtUtc, timeZone)}`;
  }
  const zone = timeZone || undefined;
  try {
    const dayFmt = new Intl.DateTimeFormat("en-CA", {
      timeZone: zone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    });
    if (dayFmt.format(startDate) === dayFmt.format(endDate)) {
      const dateStr = new Intl.DateTimeFormat("en-US", {
        timeZone: zone,
        dateStyle: "medium",
      }).format(startDate);
      const timeFmt = new Intl.DateTimeFormat("en-US", {
        timeZone: zone,
        timeStyle: "short",
      });
      const zoneSuffix = timeZone ? ` · ${timeZone}` : "";
      return `${dateStr}, ${timeFmt.format(startDate)} – ${timeFmt.format(endDate)}${zoneSuffix}`;
    }
  } catch {
    // Fall back to separate start/end formatting if time zone is invalid.
  }
  return `${startText} – ${formatScheduledTime(endsAtUtc, timeZone)}`;
}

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
  const startsAt = scalar(item.startsAtUtc);
  const endsAt = scalar(item.endsAtUtc);
  const zone = scalar(item.scheduledTimezone, "");
  return (
    <div className="maintenance-appointment">
      <header className="child-record-heading">
        <div className="child-record-title-group">
          <h4>{scalar(item.purpose, "Appointment")}</h4>
          <span className="record-pill">{status}</span>
        </div>
        {actions && <div className="child-record-actions">{actions}</div>}
      </header>
      <p className="maintenance-appointment-when">
        <time dateTime={startsAt}>{formatAppointmentRange(startsAt, endsAt, zone)}</time>
      </p>
      {!!item.instructions && (
        <p>
          <strong>Instructions:</strong> {scalar(item.instructions)}
        </p>
      )}
      {!!item.entryNoticeSentAt && (
        <p>
          <strong>Tenant entry notice:</strong>{" "}
          {formatScheduledTime(scalar(item.entryNoticeSentAt), zone)}
          {item.entryNoticeMethod
            ? ` · ${scalar(item.entryNoticeMethod).replaceAll("_", " ")}`
            : ""}
          {item.entryNoticeNotes ? ` — ${scalar(item.entryNoticeNotes)}` : ""}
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

import { scalar } from "@epm/contracts/workflows";
import { formatHomeTime, formatTaskDeadline } from "../shared/home-time";
import { CommandLinks } from "./command";

export function TaskCompletion({ value }: { value: Record<string, unknown> }) {
  const status = scalar(value.status);
  if (!["open", "in_progress"].includes(status)) return null;
  return (
    <CommandLinks
      target={scalar(value.id)}
      asButtons
      collapsible={false}
      title="Task actions"
      labels={{ "task.start": "Start", "task.complete": "Complete" }}
      keys={status === "open" ? ["task.start", "task.complete"] : ["task.complete"]}
    />
  );
}

export function taskDeadlineLabel(value: Record<string, unknown>) {
  const due = scalar(value.dueAtUtc);
  if (!due) return "No due date";
  const timeZone = scalar(value.dueTimezone) || undefined;
  return formatTaskDeadline(due, timeZone, value.isAllDay === true);
}

export function TaskOutcome({ value }: { value: Record<string, unknown> }) {
  if (!["completed", "cancelled"].includes(scalar(value.status))) return null;
  return (
    <section aria-label="Task outcome history">
      <p>
        {value.status === "completed" ? "Completed at" : "Cancelled at"}:{" "}
        {value.completedAtUtc || value.cancelledAtUtc
          ? formatHomeTime(scalar(value.completedAtUtc ?? value.cancelledAtUtc))
          : "Not recorded"}
      </p>
      <p>Outcome note: {scalar(value.outcomeNote) || "No outcome note recorded"}</p>
    </section>
  );
}

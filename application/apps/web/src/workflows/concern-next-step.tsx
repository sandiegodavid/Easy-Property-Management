import { record, scalar } from "@epm/contracts/workflows";
import { formatScheduledTime } from "../shared/home-time";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { reviewConcernLabel, viewConcernFollowUpLabel } from "../shared/home-source-actions";
import { workUrl } from "./work-links";

export function ConcernNextStep({ value }: { value: Record<string, unknown> }) {
  if (value.status === "resolved" || value.status === "dismissed") return null;
  const task = record(value.nextFollowUp);
  if (!task.title) return <>{reviewConcernLabel}</>;
  const followUp = scalar(task.followUpAtUtc);
  const due = scalar(task.dueAtUtc);
  const date = followUp
    ? `Follow up ${formatScheduledTime(followUp, scalar(task.followUpTimezone))}`
    : due
      ? `Due ${formatScheduledTime(due, scalar(task.dueTimezone))}`
      : "No due date";
  return (
    <>
      {scalar(task.title)} · {date}
      {!!task.waitingForLabel && ` · Waiting for ${scalar(task.waitingForLabel)}`}
      {" · "}
      <Link to={workUrl("task", scalar(task.id))}>{viewConcernFollowUpLabel}</Link>
    </>
  );
}

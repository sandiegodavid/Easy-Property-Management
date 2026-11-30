import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { formatHomeTime } from "../shared/home-time";

export function TaskCompletion({
  value,
  onMutated,
}: {
  value: Record<string, unknown>;
  onMutated?: () => void;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const status = scalar(value.status);
  const id = scalar(value.id);
  const revision = Number(value.revision ?? 0);

  const action = useMutation({
    mutationFn: async (kind: "start" | "complete") => {
      if (kind === "start") {
        return readResult(
          await api.POST("/api/tasks/{task_id}/start", {
            params: { path: { task_id: id } },
            body: {
              expectedRevision: revision,
              idempotencyKey: crypto.randomUUID(),
            },
          }),
        );
      }
      return readResult(
        await api.POST("/api/tasks/{task_id}/complete", {
          params: { path: { task_id: id } },
          body: {
            expectedRevision: revision,
            idempotencyKey: crypto.randomUUID(),
            confirmed: true,
          },
        }),
      );
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: scope.key("task-work-summary") });
      onMutated?.();
    },
  });

  if (!["open", "in_progress"].includes(status)) return null;
  return (
    <div className="task-card-actions">
      {status === "open" && (
        <button
          type="button"
          className="action-button"
          disabled={!scope.canWrite || action.isPending}
          onClick={() => action.mutate("start")}
        >
          {action.isPending && action.variables === "start" ? "Starting…" : "Start"}
        </button>
      )}
      <button
        type="button"
        className="action-button"
        disabled={!scope.canWrite || action.isPending}
        onClick={() => action.mutate("complete")}
      >
        {action.isPending && action.variables === "complete" ? "Completing…" : "Complete"}
      </button>
      {action.error && <p role="alert">{action.error.message}</p>}
    </div>
  );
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

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";

export function ReplacementExpenseEvidence({ expense }: { expense: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const [opened, setOpened] = useState(false);
  const [selection, setSelection] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const expenseId = scalar(expense.id);
  const originalId = scalar(expense.replacesExpenseId);
  const original = useQuery({
    queryKey: scope.key("replacement-expense-original", originalId),
    enabled: opened,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/expenses/{expense_id}", {
          signal,
          params: { path: { expense_id: originalId } },
        }),
      ),
  });
  const link = useMutation({
    mutationFn: async () => {
      scope.requireWrite();
      return readResult(
        await api.POST("/api/expenses/{expense_id}/retained-evidence", {
          params: { path: { expense_id: expenseId } },
          body: { sourceLinkId: selection, confirmed },
        }),
      );
    },
    onSuccess: async () => {
      setSelection("");
      setConfirmed(false);
      await scope.client.invalidateQueries({
        queryKey: scope.key("money-record", "expense", expenseId),
      });
    },
  });
  const existing = Array.isArray(expense.activeEvidence) ? expense.activeEvidence.map(record) : [];
  const available =
    original.data?.activeEvidence.filter(
      (file) =>
        file.available &&
        !existing.some((item) => item.fileId === file.fileId && item.purpose === file.purpose),
    ) ?? [];
  return (
    <details
      className="record-detail-section"
      onToggle={(event) => setOpened(event.currentTarget.open)}
    >
      <summary>Link evidence from the original expense</summary>
      {opened && original.isPending && <p role="status">Loading original files…</p>}
      {original.isError && (
        <p role="alert">
          Original files are unavailable.{" "}
          <button type="button" onClick={() => void original.refetch()}>
            Retry original files
          </button>
        </p>
      )}
      {original.isSuccess && !available.length && <p>No available files remain to link.</p>}
      {available.length > 0 && (
        <div className="tidy-form-section">
          <label>
            Supporting file
            <select
              value={selection}
              disabled={link.isPending}
              onChange={(event) => {
                setSelection(event.target.value);
                setConfirmed(false);
                link.reset();
              }}
            >
              <option value="">Choose a file</option>
              {available.map((file) => (
                <option key={file.linkId} value={file.linkId}>
                  {file.originalName}
                </option>
              ))}
            </select>
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              disabled={link.isPending || !selection}
              onChange={(event) => setConfirmed(event.target.checked)}
            />{" "}
            I confirm this file supports the replacement expense
          </label>
          <button
            type="button"
            disabled={
              link.isPending || !confirmed || !available.some((file) => file.linkId === selection)
            }
            onClick={() => link.mutate()}
          >
            Link supporting file
          </button>
        </div>
      )}
      {link.isError && <p role="alert">{link.error.message} You can retry linking the file.</p>}
      {link.isSuccess && <p role="status">File linked to the replacement expense.</p>}
    </details>
  );
}

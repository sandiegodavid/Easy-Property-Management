import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useCapability } from "./capabilities";
import {
  CSV_EXPORT_SYNC_CHANNEL,
  fetchRecentExports,
  type ExportOperationResponse,
} from "./csv-export-api";
import {
  exportStageLabel,
  isDeliverableExportState,
  isPendingExportState,
} from "./csv-export-panels";
import { hostedMode, managedHostedMode } from "./hosted-session-state";
import { useWorkspace } from "./workspace-gate";

/**
 * Quiet, accessible shell status link shown only to the initiating Primary (or standalone owner)
 * while an export is actively preparing or ready to download outside /settings/data/export.
 */
export function CsvExportShellStatus() {
  const location = useLocation();
  const { bootstrap } = useWorkspace();
  const canExportCsv = useCapability("workspace.export.csv");
  const permitted = !hostedMode() || (managedHostedMode() && canExportCsv);
  const onExportPage = location.pathname === "/settings/data/export";
  const workspaceId = bootstrap.workspaceId ?? "standalone";

  const [highlightOp, setHighlightOp] = useState<ExportOperationResponse | null>(null);

  useEffect(() => {
    if (!permitted || onExportPage) return;
    let active = true;
    let timer: number | null = null;

    const pickNotice = (items: ExportOperationResponse[]): ExportOperationResponse | null => {
      const pending = items.find((item) => isPendingExportState(item.lifecycleState));
      if (pending) return pending;
      const now = Date.now();
      const ready = items.find(
        (item) =>
          isDeliverableExportState(item.lifecycleState) &&
          item.artifactState === "available" &&
          (typeof item.expiresAt !== "number" || item.expiresAt > now),
      );
      return ready ?? null;
    };

    const scheduleNext = (delayMs: number) => {
      if (!active) return;
      if (timer !== null) window.clearTimeout(timer);
      timer = window.setTimeout(() => void poll(), delayMs);
    };

    const poll = async () => {
      try {
        const res = await fetchRecentExports();
        if (!active) return;
        const picked = pickNotice(res.items);
        setHighlightOp(picked);
        scheduleNext(picked && isPendingExportState(picked.lifecycleState) ? 5_000 : 30_000);
      } catch {
        if (!active) return;
        scheduleNext(30_000);
      }
    };

    void poll();

    let channel: BroadcastChannel | null = null;
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(CSV_EXPORT_SYNC_CHANNEL);
      channel.addEventListener("message", (event: MessageEvent) => {
        const data = event.data as { type?: unknown; workspaceId?: unknown } | null;
        if (data?.type === "csv-export-changed" && data.workspaceId === workspaceId) {
          void poll();
        }
      });
    }

    return () => {
      active = false;
      if (timer !== null) window.clearTimeout(timer);
      channel?.close();
    };
  }, [onExportPage, permitted, workspaceId]);

  if (!permitted || onExportPage || !highlightOp) return null;

  const isPending = isPendingExportState(highlightOp.lifecycleState);
  const label = isPending
    ? `CSV export: ${exportStageLabel(highlightOp.lifecycleState, highlightOp.stage)}`
    : highlightOp.lifecycleState === "partial"
      ? "CSV export ready (partial)"
      : "CSV export ready to download";

  return (
    <aside
      role="status"
      aria-live="polite"
      className="csv-export-shell-link"
      data-testid="csv-export-shell-status"
    >
      <span>{label}</span>{" "}
      <Link to="/settings/data/export">
        {isPending ? "View export progress" : "Open CSV export"}
      </Link>
    </aside>
  );
}

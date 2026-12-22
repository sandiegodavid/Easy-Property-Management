import type { ReactNode } from "react";

const STATE_LABELS: Record<string, string> = {
  verification_pending: "Verification pending",
  missing: "Evidence missing",
  quarantined: "Integrity check failed — quarantined",
  temporarily_unavailable: "Evidence temporarily unavailable — retry later",
};

function formatEvidenceState(state: string): string {
  const normalized = state.trim().toLowerCase();
  return (
    STATE_LABELS[normalized] ??
    state.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase())
  );
}

export function EvidenceItem({
  name,
  state,
  integrityState,
  children,
}: {
  name: string;
  state?: string;
  integrityState?: string;
  children: ReactNode;
}) {
  const normalizedState = state?.trim().toLowerCase();
  const effectiveState =
    normalizedState === "missing" ||
    normalizedState === "quarantined" ||
    normalizedState === "temporarily_unavailable"
      ? normalizedState
      : integrityState === "verification_pending"
        ? "verification_pending"
        : state;
  return (
    <div className="evidence-item">
      <div className="evidence-item-heading">
        <strong>{name}</strong>
        {effectiveState && (
          <span
            className="evidence-item-state"
            role={
              effectiveState === "missing" || effectiveState === "quarantined" ? "alert" : "status"
            }
            data-evidence-state={effectiveState}
          >
            {formatEvidenceState(effectiveState)}
          </span>
        )}
      </div>
      <div className="evidence-item-actions">{children}</div>
    </div>
  );
}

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

export function evidenceStates(item: Record<string, unknown>): {
  storageState: string | undefined;
  integrityState: string | undefined;
  isAvailable: boolean;
} {
  const rawStorage = item.storageState ?? item.storage_state;
  const storageState =
    typeof rawStorage === "string" && rawStorage.trim()
      ? rawStorage.trim().toLowerCase()
      : item.available === true
        ? "available"
        : item.available === false
          ? "missing"
          : undefined;
  const rawIntegrity = item.integrityCheckState ?? item.integrity_check_state;
  const integrityState =
    typeof rawIntegrity === "string" && rawIntegrity.trim()
      ? rawIntegrity.trim().toLowerCase()
      : undefined;
  return {
    storageState,
    integrityState,
    isAvailable: storageState === "available",
  };
}

export function EvidenceItem({
  name,
  state,
  integrityState,
  archivedAssociation = false,
  children,
}: {
  name: string;
  state?: string;
  integrityState?: string;
  archivedAssociation?: boolean;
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
        {archivedAssociation && (
          <span className="evidence-item-state" role="status" data-evidence-association="archived">
            Archived association
          </span>
        )}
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

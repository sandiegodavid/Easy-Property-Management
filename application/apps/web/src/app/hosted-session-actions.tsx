import { createContext, useContext, type ReactNode } from "react";

export interface HostedSessionActions {
  mode: "managed" | "demo";
  workspaceHost: string;
  readOnly: boolean;
  expiresAtIso?: string;
  supportContact: string | null;
  busy: boolean;
  pendingSignOut: boolean;
  requestSignOut: (scope: "current" | "all") => void;
  openSecurityPanel?: () => void;
  renewSignIn?: () => void;
  renewalActive?: boolean;
}

const HostedSessionActionsContext = createContext<HostedSessionActions | null>(null);

export function HostedSessionActionsProvider({
  value,
  children,
}: {
  value: HostedSessionActions;
  children: ReactNode;
}) {
  return (
    <HostedSessionActionsContext.Provider value={value}>
      {children}
    </HostedSessionActionsContext.Provider>
  );
}

export function useHostedSessionActions() {
  return useContext(HostedSessionActionsContext);
}

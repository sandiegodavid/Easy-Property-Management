import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { WorkspaceGate } from "./app/workspace-gate";
import { HostedSessionGate } from "./app/hosted-session";
import { ApplicationShell } from "./app/shell";
import { applyAppearance, preferredAppearance } from "./app/theme";
import "./style.css";

const root = document.getElementById("root");
if (!root) throw new Error("The application root is missing.");
applyAppearance(preferredAppearance());
createRoot(root).render(
  <StrictMode>
    <HostedSessionGate>
      <WorkspaceGate>
        <ApplicationShell />
      </WorkspaceGate>
    </HostedSessionGate>
  </StrictMode>,
);

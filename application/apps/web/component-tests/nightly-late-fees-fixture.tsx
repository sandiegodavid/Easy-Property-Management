import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { admitHostedSession } from "../src/app/hosted-session-state";
import { WorkspaceGate } from "../src/app/workspace-gate";
import { MoneyLateFeesQueue } from "../src/workflows/late-fees";
import "../src/style.css";

if (new URLSearchParams(location.search).get("mode") !== "local") {
  const meta = document.createElement("meta");
  meta.name = "epm-deployment";
  meta.content = "hosted_managed";
  document.head.appendChild(meta);
  admitHostedSession("fixture");
}

createRoot(document.getElementById("root")!).render(
  <MemoryRouter>
    <WorkspaceGate>
      <MoneyLateFeesQueue />
    </WorkspaceGate>
  </MemoryRouter>,
);

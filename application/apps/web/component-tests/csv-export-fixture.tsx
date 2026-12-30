import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { CsvExportSettings } from "../src/app/csv-export";
import { CsvExportShellStatus } from "../src/app/csv-export-shell-link";
import { admitHostedSession } from "../src/app/hosted-session-state";
import { WorkspaceGate } from "../src/app/workspace-gate";
import "../src/style.css";

const params = new URLSearchParams(window.location.search);
if (params.get("mode") === "hosted") {
  const meta = document.createElement("meta");
  meta.name = "epm-deployment";
  meta.content = "hosted_managed";
  document.head.appendChild(meta);
  admitHostedSession("operator-csrf-token");
}
const targetRoute = params.get("route") ?? "/settings/data/export";
const preservedHash = window.location.hash;
history.replaceState(null, "", `${targetRoute}${preservedHash}`);

createRoot(document.getElementById("root")!).render(
  <BrowserRouter>
    <WorkspaceGate>
      <CsvExportShellStatus />
      <Routes>
        <Route path="/settings/data/export" element={<CsvExportSettings />} />
        <Route path="*" element={<p data-testid="other-page">Other workspace page</p>} />
      </Routes>
    </WorkspaceGate>
  </BrowserRouter>,
);

import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { AsyncRegion, DisclosureList, DisclosureRow, type AsyncState } from "@epm/ui";
import "../src/style.css";

function Fixture() {
  const [open, setOpen] = useState(false);
  const [actionOpen, setActionOpen] = useState(false);
  const [state, setState] = useState<AsyncState>({ kind: "success", asOf: "2026-10-10T12:00:00Z" });
  return (
    <main>
      <h1>Shared components</h1>
      <button
        onClick={() => {
          document.documentElement.dataset.theme =
            document.documentElement.dataset.theme === "dark" ? "light" : "dark";
        }}
      >
        Switch theme
      </button>
      <DisclosureList>
        <DisclosureRow
          title="Example record"
          summary="Display-only summary"
          status="Review needed"
          open={open}
          onOpenChange={setOpen}
        >
          {(visible) => (
            <>
              <p>Detail polling: {visible ? "active" : "paused"}</p>
              <label htmlFor="note">
                Note
                <input id="note" />
              </label>
              <button onClick={() => setOpen(false)}>Close details</button>
            </>
          )}
        </DisclosureRow>
        <DisclosureRow title="Example record" open={false} onOpenChange={() => {}}>
          {() => <p>Other list instance</p>}
        </DisclosureRow>
      </DisclosureList>
      <div data-testid="action-disclosure-container">
        <DisclosureRow
          title="Responsive action example"
          actionLabel="View"
          open={actionOpen}
          onOpenChange={setActionOpen}
        >
          {() => <p>Responsive action details</p>}
        </DisclosureRow>
      </div>
      <div className="ui-actions">
        {(
          ["loading", "empty", "error", "unavailable", "stale", "partial", "refreshing"] as const
        ).map((kind) => (
          <button
            key={kind}
            onClick={() =>
              setState({ kind, message: `${kind} result`, asOf: "2026-10-10T12:00:00Z" })
            }
          >
            {kind}
          </button>
        ))}
      </div>
      <AsyncRegion title="Independent section" state={{ kind: "success" }}>
        <p>Healthy section data</p>
      </AsyncRegion>
      <AsyncRegion title="Records" state={state}>
        <p>Retained region data</p>
      </AsyncRegion>
    </main>
  );
}
const root = document.getElementById("root");
if (!root) throw new Error("Fixture root missing");
createRoot(root).render(
  <StrictMode>
    <Fixture />
  </StrictMode>,
);

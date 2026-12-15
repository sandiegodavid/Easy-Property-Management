import { createRoot } from "react-dom/client";
import { useState } from "react";
import { AttentionQueue, type AttentionItem } from "@epm/ui";
import "../src/style.css";

const asOf = "2026-10-12T12:00:00Z";
const item: AttentionItem = {
  sourceKey: "task:fixture",
  title: "Review repair appointment",
  summary: "Urgent · Original deadline overdue",
  status: "Waiting for contractor · Follow-up not scheduled",
  renderDetails: () => (
    <label>
      Follow-up note
      <input defaultValue="" />
    </label>
  ),
};
function Fixture() {
  const [dark, setDark] = useState(false);
  return (
    <main>
      <button
        onClick={() => {
          setDark(!dark);
          document.documentElement.dataset.theme = dark ? "light" : "dark";
        }}
      >
        Switch theme
      </button>
      {(["needs_action", "waiting", "upcoming", "information_review"] as const).map((kind) => (
        <AttentionQueue
          key={kind}
          kind={kind}
          items={[item]}
          total={3}
          asOf={asOf}
          emptyMessage="No source items"
        />
      ))}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Fixture />);

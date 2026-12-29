import { StrictMode, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BottomSheet,
  DisclosureList,
  DisclosureRow,
  FilterBarSheet,
  MobileFormChromeProvider,
  ResponsiveTable,
  ScrollStrip,
  StickyActionBar,
  useFormFactor,
  useMobileFormChrome,
} from "@epm/ui";
import "../src/style.css";

function ChromeStatus() {
  const { fullPageFormCount, hasFullPageForm } = useMobileFormChrome();
  return (
    <p data-testid="chrome-status">
      {hasFullPageForm ? `full-page-active:${fullPageFormCount}` : "bottom-bar-visible"}
    </p>
  );
}

function Fixture() {
  const formFactor = useFormFactor();
  const [sheetOpen, setSheetOpen] = useState(false);
  const sheetTriggerRef = useRef<HTMLButtonElement>(null);

  const [submittedData, setSubmittedData] = useState("");
  const [filterResetKey, setFilterResetKey] = useState(0);
  const [activeSecondary, setActiveSecondary] = useState(1);
  const [staleFilterError, setStaleFilterError] = useState("");

  const [showPageForm, setShowPageForm] = useState(true);
  const [pageFormDisabled, setPageFormDisabled] = useState(false);
  const [barMode, setBarMode] = useState<"normal" | "deadband" | "tall">("normal");

  const [disclosureOpen, setDisclosureOpen] = useState(false);
  const [showDelayedTable, setShowDelayedTable] = useState(false);
  const [activeStripTab, setActiveStripTab] = useState("overview");

  return (
    <MobileFormChromeProvider>
      <main id="main-content" style={{ padding: "1rem" }}>
        <h1>Responsive primitives</h1>
        <p data-testid="form-factor">{formFactor}</p>
        <ChromeStatus />

        <section aria-label="Bottom sheet demo">
          <button
            ref={sheetTriggerRef}
            type="button"
            data-testid="open-sheet"
            onClick={() => setSheetOpen(true)}
          >
            Open sheet
          </button>
          <BottomSheet
            open={sheetOpen}
            onClose={() => setSheetOpen(false)}
            title="More navigation"
            triggerRef={sheetTriggerRef}
            footer={
              <button type="button" onClick={() => setSheetOpen(false)}>
                Done sheet
              </button>
            }
          >
            <a href="#settings">Settings link</a>
            <details>
              <summary>Hidden destinations</summary>
              <a href="#providers">Providers</a>
            </details>
            <fieldset disabled>
              <button type="button">Disabled inside fieldset</button>
            </fieldset>
            <button type="button">Second action</button>
          </BottomSheet>
        </section>

        <section aria-label="Filter sheet demo">
          <form
            key={filterResetKey}
            data-testid="filter-form"
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              const entries = Array.from(data.entries())
                .map(([key, value]) => `${key}=${typeof value === "string" ? value : ""}`)
                .sort();
              setSubmittedData(entries.join("&"));
            }}
            onReset={() => {
              setSubmittedData("reset");
              setActiveSecondary(0);
              setFilterResetKey((k) => k + 1);
            }}
          >
            <FilterBarSheet
              title="Filters"
              activeCount={activeSecondary}
              error={staleFilterError}
              primarySlot={
                <label>
                  Search
                  <input name="q" defaultValue="oak" data-testid="primary-search-input" />
                </label>
              }
              onBeforeClose={(form) => {
                const data = new FormData(form);
                const rawFrom = data.get("fromOn");
                const rawThrough = data.get("throughOn");
                const from = typeof rawFrom === "string" ? rawFrom : "";
                const through = typeof rawThrough === "string" ? rawThrough : "";
                if (from && through && from > through) {
                  setStaleFilterError("The start date must be on or before the end date.");
                  return "The start date must be on or before the end date.";
                }
                return "";
              }}
              onClear={() => {
                setSubmittedData("cleared");
                setStaleFilterError("");
                setActiveSecondary(0);
                setFilterResetKey((k) => k + 1);
              }}
            >
              <label>
                Status
                <select name="status" defaultValue="open">
                  <option value="all">All</option>
                  <option value="open">Open</option>
                  <option value="closed">Closed</option>
                </select>
              </label>
              <label>
                From date
                <input name="fromOn" type="date" defaultValue="2026-01-01" />
              </label>
              <label>
                Through date
                <input name="throughOn" type="date" defaultValue="2026-01-31" />
              </label>
            </FilterBarSheet>
            <button type="submit" data-testid="submit-filter-form">
              Apply
            </button>
          </form>
          <p data-testid="submitted-filter">{submittedData}</p>
        </section>

        <section aria-label="Disclosure and resize persistence demo">
          <DisclosureList>
            <DisclosureRow
              title="120 Oak Street"
              summary="Unit 2B · Monthly rent $1,850.00"
              status="Overdue"
              badges={[{ label: "Late fee $50.00", attention: true }]}
              open={disclosureOpen}
              onOpenChange={setDisclosureOpen}
            >
              {() => (
                <label>
                  Draft note
                  <input data-testid="draft-note" defaultValue="" />
                </label>
              )}
            </DisclosureRow>
          </DisclosureList>
        </section>

        <section aria-label="Responsive table demo">
          <ResponsiveTable
            label="Monthly rent breakdown"
            stickyFirstColumn
            scrollHint="Swipe horizontally to view all columns"
          >
            <table className="reporting-table">
              <thead>
                <tr>
                  <th scope="col" className="ui-col-primary">
                    Property
                  </th>
                  <th scope="col" className="ui-col-primary">
                    Received
                  </th>
                  <th scope="col" className="ui-col-secondary">
                    Expenses
                  </th>
                  <th scope="col" className="ui-col-desktop">
                    Notes
                  </th>
                  <th scope="col">Jan</th>
                  <th scope="col">Feb</th>
                  <th scope="col">Mar</th>
                  <th scope="col">Apr</th>
                  <th scope="col">May</th>
                  <th scope="col">Jun</th>
                  <th scope="col">Jul</th>
                  <th scope="col">Aug</th>
                  <th scope="col">Sep</th>
                  <th scope="col">Oct</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row" className="ui-col-primary">
                    120 Oak Street Very Long Property Display Name
                  </th>
                  <td className="ui-col-primary">$2,400.00</td>
                  <td className="ui-col-secondary">$320.00</td>
                  <td className="ui-col-desktop">Includes late fee</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                </tr>
              </tbody>
            </table>
          </ResponsiveTable>
          <ResponsiveTable
            label="Stacked allocations demo"
            stickyFirstColumn
            stackOnMobile
            className="receipt-allocation-scroll"
          >
            <table className="receipt-allocation-table">
              <caption className="ui-sr-only">Stacked allocations demo</caption>
              <thead>
                <tr>
                  <th scope="col">Rental period</th>
                  <th scope="col">Due date</th>
                  <th scope="col">Amount applied</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">Jan 1, 2026 – Jan 31, 2026</th>
                  <td data-label="Due date">Jan 1, 2026</td>
                  <td data-label="Amount applied" className="ui-stacked-amount">
                    $1,500.00
                  </td>
                </tr>
                <tr>
                  <th scope="row">Feb 1, 2026 – Feb 28, 2026</th>
                  <td data-label="Due date">Feb 1, 2026</td>
                  <td data-label="Notes">
                    Voided refund note with a very long multi-word explanation that must wrap
                    cleanly inside the 320px mobile card without overflowing horizontally.
                  </td>
                </tr>
              </tbody>
            </table>
          </ResponsiveTable>
          <ResponsiveTable
            label="Stacked all-td comparison demo"
            stackOnMobile
            className="receipt-allocation-scroll"
          >
            <table className="receipt-allocation-table">
              <caption className="ui-sr-only">Stacked all-td comparison demo</caption>
              <thead>
                <tr>
                  <th scope="col">Move-in</th>
                  <th scope="col">Move-out</th>
                  <th scope="col">Result</th>
                  <th scope="col">Follow-up</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td data-label="Move-in">Kitchen sink: clean</td>
                  <td data-label="Move-out">Kitchen sink: minor scratch</td>
                  <td data-label="Result">Wear and tear</td>
                  <td data-label="Follow-up">
                    Schedule cabinet touch-up before next tenant move-in inspection completes
                  </td>
                </tr>
              </tbody>
            </table>
          </ResponsiveTable>
          <button
            type="button"
            data-testid="mount-delayed-table"
            onClick={() => setShowDelayedTable(true)}
          >
            Mount delayed table
          </button>
          <ResponsiveTable label="Delayed wide table" stickyFirstColumn>
            {showDelayedTable ? (
              <table>
                <thead>
                  <tr>
                    <th scope="col">Property</th>
                    <th scope="col">Col 1</th>
                    <th scope="col">Col 2</th>
                    <th scope="col">Col 3</th>
                    <th scope="col">Col 4</th>
                    <th scope="col">Col 5</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <th scope="row">240 Maple Ave</th>
                    <td>$1,000.00</td>
                    <td>$1,000.00</td>
                    <td>$1,000.00</td>
                    <td>$1,000.00</td>
                    <td>$1,000.00</td>
                  </tr>
                </tbody>
              </table>
            ) : (
              <p>Loading table…</p>
            )}
          </ResponsiveTable>
        </section>

        <section aria-label="Scroll strip demo">
          <ScrollStrip
            className="page-tabs"
            aria-label="Workspace sections"
            activeKey={activeStripTab}
            style={{ maxWidth: "280px", flexWrap: "nowrap", overflowX: "auto" }}
          >
            {["overview", "units", "leases", "money", "maintenance", "reports"].map((tab) => (
              <button
                key={tab}
                type="button"
                aria-current={activeStripTab === tab ? "page" : undefined}
                onClick={() => setActiveStripTab(tab)}
              >
                {tab.charAt(0).toUpperCase() + tab.slice(1)}
              </button>
            ))}
          </ScrollStrip>
          <button
            type="button"
            data-testid="activate-reports-tab"
            onClick={() => setActiveStripTab("reports")}
          >
            Jump to Reports tab
          </button>
        </section>

        <section aria-label="Sticky action bar demo">
          <div className="ui-actions">
            <button
              type="button"
              data-testid="toggle-page-form"
              onClick={() => setShowPageForm((v) => !v)}
            >
              Toggle page form
            </button>
            <button
              type="button"
              data-testid="toggle-disabled"
              onClick={() => setPageFormDisabled((v) => !v)}
            >
              Toggle disabled
            </button>
            <button
              type="button"
              data-testid="toggle-deadband"
              onClick={() => setBarMode((m) => (m === "deadband" ? "normal" : "deadband"))}
            >
              Toggle deadband bar
            </button>
            <button
              type="button"
              data-testid="toggle-tall"
              onClick={() => setBarMode((m) => (m === "tall" ? "normal" : "tall"))}
            >
              Toggle tall bar
            </button>
          </div>

          <StickyActionBar scope="inline" ariaLabel="Inline actions">
            <button type="button">Inline save</button>
          </StickyActionBar>

          {showPageForm && (
            <StickyActionBar scope="page" disabled={pageFormDisabled} ariaLabel="Page form actions">
              <button
                type="button"
                style={
                  barMode === "tall"
                    ? { height: "260px" }
                    : barMode === "deadband"
                      ? { height: "130px" }
                      : undefined
                }
              >
                Save changes
              </button>
              <button type="button">Save and close</button>
            </StickyActionBar>
          )}
        </section>
      </main>
    </MobileFormChromeProvider>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Fixture root missing");
createRoot(root).render(
  <StrictMode>
    <Fixture />
  </StrictMode>,
);

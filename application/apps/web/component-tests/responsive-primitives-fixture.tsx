import { StrictMode, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BottomSheet,
  DisclosureList,
  DisclosureRow,
  FilterBarSheet,
  MobileFormChromeProvider,
  ResponsiveTable,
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

  const [showPageForm, setShowPageForm] = useState(true);
  const [pageFormDisabled, setPageFormDisabled] = useState(false);
  const [tallBar, setTallBar] = useState(false);

  const [disclosureOpen, setDisclosureOpen] = useState(false);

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
              primarySlot={
                <label>
                  Search
                  <input name="q" defaultValue="oak" />
                </label>
              }
              onBeforeClose={(form) => {
                const data = new FormData(form);
                const rawFrom = data.get("fromOn");
                const rawThrough = data.get("throughOn");
                const from = typeof rawFrom === "string" ? rawFrom : "";
                const through = typeof rawThrough === "string" ? rawThrough : "";
                if (from && through && from > through) {
                  return "The start date must be on or before the end date.";
                }
                return "";
              }}
              onClear={() => {
                setSubmittedData("cleared");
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
          <ResponsiveTable label="Monthly rent breakdown" stickyFirstColumn>
            <table>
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
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row" className="ui-col-primary">
                    120 Oak Street
                  </th>
                  <td className="ui-col-primary">$2,400.00</td>
                  <td className="ui-col-secondary">$320.00</td>
                  <td className="ui-col-desktop">Includes late fee</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                  <td>$1,200.00</td>
                </tr>
              </tbody>
            </table>
          </ResponsiveTable>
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
            <button type="button" data-testid="toggle-tall" onClick={() => setTallBar((v) => !v)}>
              Toggle tall bar
            </button>
          </div>

          <StickyActionBar scope="inline" ariaLabel="Inline actions">
            <button type="button">Inline save</button>
          </StickyActionBar>

          {showPageForm && (
            <StickyActionBar scope="page" disabled={pageFormDisabled} ariaLabel="Page form actions">
              <button type="button" style={tallBar ? { height: "260px" } : undefined}>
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

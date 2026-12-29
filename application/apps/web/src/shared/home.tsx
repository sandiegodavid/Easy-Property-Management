import { DynamicFilterForm } from "./dynamic-filter-form";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AsyncRegion, ScrollStrip, useFormFactor } from "@epm/ui";
import { useWorkspace } from "../app/workspace-gate";
import { homeFilters, homeParams, useHomeReads } from "./home-transport";
import {
  HomeCollection,
  HomeSummaries,
  LiveAttention,
  useLiveAttentionHold,
} from "./home-sections";
import { HomePropertyFilter } from "./home-property-filter";
import { useHomeScroll } from "./home-navigation";
import type { components } from "@epm/contracts/generated";

function DayHeading({
  attention,
  unavailable = false,
  updating = false,
}: {
  attention?:
    components["schemas"]["AvailableCollection"] | components["schemas"]["UnavailableCollection"];
  unavailable?: boolean;
  updating?: boolean;
}) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  let summary = unavailable ? "Action summary unavailable." : "Checking what needs action…";
  if (attention?.status === "available") {
    const total = attention.matchingTotal;
    const properties = new Set(
      attention.items.flatMap((item) => (item.propertyId ? [item.propertyId] : [])),
    ).size;
    const completePreview = total === attention.items.length;
    summary =
      total === 0
        ? "No items need action in recorded information."
        : `${total} ${total === 1 ? "item needs" : "items need"} action${completePreview && properties > 0 ? ` across ${properties} ${properties === 1 ? "property" : "properties"}` : ""}.`;
    if (updating || attention.capture.freshness === "stale")
      summary += " Showing the previous capture.";
  } else if (attention?.status === "unavailable") summary = "Action summary unavailable.";
  return (
    <div className="home-heading">
      <p className="home-eyebrow">
        <time dateTime={now.toISOString()}>
          {new Intl.DateTimeFormat("en-US", {
            weekday: "long",
            month: "long",
            day: "numeric",
          }).format(now)}
        </time>
      </p>
      <h2>Your day, in view</h2>
      <p className="ui-muted">{summary}</p>
    </div>
  );
}

const MOBILE_PREVIEW_LIMIT = 6;

function HomeTransport() {
  const { bootstrap } = useWorkspace();
  const formFactor = useFormFactor();
  const isMobile = formFactor === "mobile";
  const isTablet = formFactor === "tablet";
  const [params, setParams] = useSearchParams();
  const defaults = homeFilters(new URLSearchParams(), bootstrap.serverTimeUtc);
  const filters = homeFilters(params, bootstrap.serverTimeUtc);
  const activeFilterCount =
    (filters.propertyId ? 1 : 0) +
    (filters.horizonDays !== defaults.horizonDays ? 1 : 0) +
    (filters.fromOn !== defaults.fromOn || filters.throughOn !== defaults.throughOn ? 1 : 0);
  const normalized = homeParams(filters).toString();
  const reads = useHomeReads(filters);
  const liveHold = useLiveAttentionHold(reads.live.value, filters.propertyId ?? "portfolio");
  const refreshing = reads.full.updating || reads.live.updating;
  const [showFilters, setShowFilters] = useState(false);
  const tabs = ["Needs action", "Waiting", "Upcoming"] as const;
  const [tab, setTab] = useState<(typeof tabs)[number]>("Needs action");
  useHomeScroll(!!reads.full.value && !!reads.live.value);
  useEffect(() => {
    if (params.toString() !== normalized) setParams(normalized, { replace: true });
  }, [params, normalized, setParams]);
  return (
    <>
      <div className="home-heading-bar">
        <DayHeading
          attention={liveHold.shown?.needsAction ?? reads.full.value?.needsAction}
          unavailable={reads.live.kind === "failed" && !reads.live.value && !reads.full.value}
          updating={reads.live.updating || reads.live.stale || reads.live.kind === "failed"}
        />
        <div className="home-heading-actions">
          <button
            type="button"
            aria-disabled={refreshing}
            onClick={() => {
              if (!refreshing) {
                reads.refresh();
              }
            }}
          >
            Refresh
          </button>
          <button
            type="button"
            className={activeFilterCount > 0 ? "home-filters-active" : undefined}
            aria-expanded={showFilters}
            aria-controls="home-filters"
            onClick={() => setShowFilters(!showFilters)}
          >
            {activeFilterCount > 0 ? `Filters (${activeFilterCount})` : "Filters"}
          </button>
        </div>
      </div>
      {reads.full.kind === "failed" && (
        <p role="alert" className="ui-muted">
          Home summary unavailable: {reads.full.message}
        </p>
      )}
      <div id="home-filters" hidden={!showFilters}>
        <DynamicFilterForm
          aria-label="Home filters"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const selected = new URLSearchParams();
            for (const name of ["propertyId", "horizonDays", "fromOn", "throughOn"]) {
              const value = data.get(name);
              selected.set(name, typeof value === "string" ? value : "");
            }
            setParams(homeParams(homeFilters(selected, bootstrap.serverTimeUtc)), {
              replace: true,
              preventScrollReset: true,
            });
          }}
        >
          <div className="home-filter-fields">
            <HomePropertyFilter
              propertyId={filters.propertyId}
              horizonDays={filters.horizonDays}
              enabled={showFilters}
            />
            <label>
              Upcoming horizon
              <select name="horizonDays" defaultValue={filters.horizonDays}>
                <option value="7">7 days</option>
                <option value="30">30 days</option>
                <option value="90">90 days</option>
              </select>
            </label>
            <label>
              Money period from
              <input
                type="date"
                name="fromOn"
                defaultValue={filters.fromOn}
                aria-describedby="home-money-filter-hint"
              />
            </label>
            <label>
              Money period through
              <input
                type="date"
                name="throughOn"
                defaultValue={filters.throughOn}
                aria-describedby="home-money-filter-hint"
              />
            </label>
            <button
              type="button"
              onClick={(event) => {
                const defaults = homeParams(
                  homeFilters(new URLSearchParams(), bootstrap.serverTimeUtc),
                );
                const form = event.currentTarget.form!;
                form.reset();
                for (const name of ["horizonDays", "fromOn", "throughOn"]) {
                  const control = form.elements.namedItem(name);
                  if (control instanceof HTMLInputElement || control instanceof HTMLSelectElement)
                    control.value = defaults.get(name) ?? "";
                }
                setParams(defaults, {
                  replace: true,
                  preventScrollReset: true,
                });
              }}
            >
              Clear filters
            </button>
          </div>
          <p id="home-money-filter-hint" className="ui-muted home-filter-explanation">
            Money dates filter operating receipts and net expenses. Deposit obligations and work
            queues use current records.
          </p>
        </DynamicFilterForm>
      </div>
      {(isMobile || isTablet) && (
        <ScrollStrip className="home-jump-strip" aria-label="Jump to Home section">
          <a href="#home-section-work">Work queue</a>
          <a href="#home-section-money">Money</a>
          <a href="#home-section-calendar">Calendar</a>
          <a href="#home-section-review">Review</a>
          <a href="#home-section-inventory">Inventory</a>
        </ScrollStrip>
      )}
      <div className="home-grid">
        <div id="home-section-work" className="home-work">
          <div className="home-queue-header">
            <div role="tablist" aria-label="Work queue" className="page-tabs home-tabs">
              {tabs.map((title, index) => (
                <button
                  key={title}
                  type="button"
                  role="tab"
                  id={`home-tab-${index}`}
                  aria-selected={tab === title}
                  aria-controls={`home-panel-${index}`}
                  tabIndex={tab === title ? 0 : -1}
                  onClick={() => setTab(title)}
                  onKeyDown={(event) => {
                    const next =
                      event.key === "ArrowRight"
                        ? (index + 1) % tabs.length
                        : event.key === "ArrowLeft"
                          ? (index + tabs.length - 1) % tabs.length
                          : event.key === "Home"
                            ? 0
                            : event.key === "End"
                              ? tabs.length - 1
                              : null;
                    if (next !== null) {
                      event.preventDefault();
                      setTab(tabs[next]);
                      document.getElementById(`home-tab-${next}`)?.focus();
                    }
                  }}
                >
                  {title}
                </button>
              ))}
            </div>
            <div className="home-queue-links">
              <Link className="home-tasks-link" to="/conversations">
                Conversations
              </Link>
              <Link className="home-tasks-link home-tasks-desktop-only" to="/tasks">
                Tasks
              </Link>
            </div>
          </div>
          <div
            role="tabpanel"
            id="home-panel-0"
            aria-labelledby="home-tab-0"
            hidden={tab !== "Needs action"}
          >
            <section aria-label="Home action list" className="home-live">
              <LiveAttention
                allItems={!isMobile && tab === "Needs action" && reads.full.kind !== "loading"}
                maxPreviewItems={isMobile ? MOBILE_PREVIEW_LIMIT : undefined}
                key={filters.propertyId ?? "portfolio"}
                read={reads.live}
                fallback={reads.full.value?.needsAction}
                filters={filters}
                hold={liveHold}
              />
            </section>
          </div>
          <div
            role="tabpanel"
            id="home-panel-1"
            aria-labelledby="home-tab-1"
            hidden={tab !== "Waiting"}
          >
            <HomeCollection
              allItems={!isMobile && tab === "Waiting"}
              maxPreviewItems={isMobile ? MOBILE_PREVIEW_LIMIT : undefined}
              title="Waiting"
              showHeading={false}
              filters={filters}
              collection={reads.full.value?.waiting}
              read={reads.full}
            />
          </div>
          <div
            role="tabpanel"
            id="home-panel-2"
            aria-labelledby="home-tab-2"
            hidden={tab !== "Upcoming"}
          >
            <HomeCollection
              allItems={!isMobile && tab === "Upcoming"}
              maxPreviewItems={isMobile ? MOBILE_PREVIEW_LIMIT : undefined}
              title="Upcoming"
              showHeading={false}
              filters={filters}
              collection={reads.full.value?.upcoming}
              read={reads.full}
            />
          </div>
        </div>
        <div className="home-side">
          <HomeCollection
            id="home-section-calendar"
            allItems
            title="Calendar and appointments"
            directCollection="appointments"
            filters={filters}
            collection={reads.full.value?.appointments}
            read={reads.full}
          />
          <HomeCollection
            id="home-section-review"
            allItems
            title="Information review"
            directCollection="information_review"
            filters={filters}
            collection={reads.full.value?.informationReview}
            read={reads.full}
          />
        </div>
        <HomeSummaries value={reads.full.value} read={reads.full} filters={filters} />
      </div>
    </>
  );
}

export function Home() {
  const { bootstrap } = useWorkspace();
  const ready = bootstrap.capabilities.includes("operator.home");
  return (
    <section aria-label="Home">
      {ready ? (
        <HomeTransport />
      ) : (
        <>
          <DayHeading unavailable />
          <AsyncRegion
            title="Home action list and calendar"
            state={{
              kind: "unavailable",
              message:
                "The combined Home work queue and calendar are not available yet. Open a source workflow to review its current records.",
            }}
          />
          <nav aria-label="Task deadlines and follow-ups">
            <Link to="/tasks">Task deadlines and reminders</Link>{" "}
            <Link to="/tasks?followUps=true">Waiting and follow-ups</Link>
          </nav>
        </>
      )}
    </section>
  );
}

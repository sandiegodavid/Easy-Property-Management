import { leaseLastCoveredOn } from "../shared/lease-dates";
import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { FilterBarSheet, FilterChip, ResponsiveTable } from "@epm/ui";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { formatHomeTime } from "../shared/home-time";
import { useLocation, useSearchParams } from "react-router-dom";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { MoneyFacts, moneyRecordUrl } from "./money-records";

import { OutstandingBalances } from "./money-outstanding-balances";
import { MoneyPropertySelect } from "./money-named-filters";
import { MoneyResultsPager } from "./money-property-pages";
import { ReadableFacts } from "./readable-facts";
import { formatDate, formatUsd, moneyPeriod } from "../shared/presentation";

type Metric = components["schemas"]["Metric"];
const metricNames: Record<string, string> = {
  operatingReceipts: "Operating receipts",
  rentReceived: "Rent received",
  lateFeesReceived: "Late fees received",
  expensesPaid: "Expenses paid",
  expenseRefundsReceived: "Expense refunds received",
  operatingReceiptsLessNetExpenses: "Operating receipts less net expenses",
  netRecordedExpenses: "Net expenses",
  operatingRemainder: "Rent less net expenses",
  recordedDepositObligation: "Current recorded deposit obligation",
};
const metricName = (value: string) =>
  metricNames[value] ??
  value
    .replaceAll("_", " ")
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^./, (letter) => letter.toUpperCase());
const snapshotReports = {
  operatingReceipts: {
    label: "Operating receipts",
    parent: "income",
    description: "Rent and late-fee payments received.",
  },
  netRecordedExpenses: {
    label: "Net expenses",
    parent: "income",
    description: "Expenses paid less refunds received during the selected period.",
  },
  recordedDepositObligation: {
    label: "Security deposit obligations",
    parent: "deposits",
    description: "Current obligations across all recorded dates for the selected properties.",
  },
} as const;

function snapshotReport(value: string | null) {
  return value && Object.hasOwn(snapshotReports, value)
    ? snapshotReports[value as keyof typeof snapshotReports]
    : undefined;
}

const incomeGroups = [
  {
    label: "Receipts",
    total: "operatingReceipts",
    breakdown: ["rentReceived", "lateFeesReceived"],
  },
  {
    label: "Expenses",
    total: "netRecordedExpenses",
    breakdown: ["expensesPaid", "expenseRefundsReceived"],
  },
  { label: "Receipts less net expenses", total: "operatingReceiptsLessNetExpenses", breakdown: [] },
] as const;
const propertyFields = incomeGroups.map(({ total }) => total);

function reportRead<T>(response: Parameters<typeof readResult<T>>[0]): T {
  try {
    return readResult(response);
  } catch (error) {
    if (error instanceof Error) throw new Error(error.message, { cause: response.response.status });
    throw error;
  }
}

export function MoneyReporting() {
  const { scope, bootstrap } = useWorkspace();
  const location = useLocation();
  const fromInput = useRef<HTMLInputElement>(null);
  const moreFilters = useRef<HTMLDetailsElement>(null);
  const [presetVersion, setPresetVersion] = useState(0);
  const reportSelectId = useId();
  const navigationState: unknown = location.state;
  const [params, setParams] = useSearchParams();
  const returnFocus = scalar(record(navigationState).reportFocus);
  const restoredFocus = useRef("");
  const today = new Date(bootstrap.serverTimeUtc);
  const defaults = moneyPeriod(today);
  const fromOn = params.get("fromOn") ?? defaults.fromOn,
    throughOn = params.get("throughOn") ?? defaults.throughOn;
  const metric = params.get("metric") as Metric | null;
  const snapshot = snapshotReport(metric);
  const report =
    snapshot?.parent ??
    params.get("report") ??
    ([
      "recordedDepositObligation",
      "depositReceipts",
      "depositRefunds",
      "settlementCredits",
      "settlementDeductions",
      "currentDepositReceipts",
      "currentDepositRefunds",
      "currentDepositCredits",
      "currentDepositDeductions",
    ].includes(params.get("metric") ?? "")
      ? "deposits"
      : "income");
  const outstanding = report === "outstanding";
  const accountView =
    (["all", "held", "refund_due", "negative", "unresolved"] as const).find(
      (view) => view === params.get("accountView"),
    ) ?? "all";
  const currentOnly = outstanding || metric === "recordedDepositObligation";
  const selectedPreset = params.get("periodPreset");
  const period =
    (selectedPreset && ["month", "last", "year", "custom"].includes(selectedPreset)
      ? selectedPreset
      : undefined) ??
    ["month", "last", "year"].find((preset) => {
      const dates = moneyPeriod(today, preset);
      return dates.fromOn === fromOn && dates.throughOn === throughOn;
    }) ??
    "custom";
  const propertyId = params.get("propertyId") ?? undefined,
    ownerId = params.get("ownerId");
  const leaseId = params.get("leaseId");
  const leaseProperty = useQuery({
    queryKey: scope.key("lease-reporting-property", leaseId),
    enabled: !!leaseId && !propertyId,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId! } },
        }),
      );
      return readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: lease.spaceId } },
        }),
      ).propertyId;
    },
  });
  const reportProperty = propertyId || leaseProperty.data;
  const propertyReportParams = new URLSearchParams({
    tab: "reporting",
    report,
    propertyState: params.get("propertyState") ?? "all",
  });
  if (metric) propertyReportParams.set("metric", metric);
  if (accountView !== "all") propertyReportParams.set("accountView", accountView);
  if (selectedPreset) propertyReportParams.set("periodPreset", selectedPreset);
  if (reportProperty) propertyReportParams.set("propertyId", reportProperty);
  if (fromOn) propertyReportParams.set("fromOn", fromOn);
  if (throughOn) propertyReportParams.set("throughOn", throughOn);
  const cursor = params.get("cursor") ?? undefined;
  const sourceRevision = params.get("sourceRevision") ?? undefined;
  const propertyState =
    (["active", "archived", "all"] as const).find((item) => item === params.get("propertyState")) ??
    "all";
  const query = {
    fromOn,
    throughOn,
    propertyState,
    propertyIds: propertyId ? [propertyId] : [],
    ownerId: ownerId ?? undefined,
    pageSize: 20,
    cursor,
    sourceRevision,
  };
  const enabled = !outstanding && !!fromOn && !!throughOn && !params.has("leaseId");
  const properties = useQuery({
    queryKey: scope.key("money-reporting", query),
    enabled: enabled && !metric,
    retry: false,
    queryFn: async ({ signal }) =>
      reportRead(await api.GET("/api/money/properties", { signal, params: { query } })),
  });
  const sources = useQuery({
    queryKey: scope.key("money-contributions", query, metric),
    enabled: enabled && !!metric && metric !== "recordedDepositObligation",
    retry: false,
    queryFn: async ({ signal }) =>
      reportRead(
        await api.GET("/api/money/sources", {
          signal,
          params: { query: { ...query, metric: metric! } },
        }),
      ),
  });
  const accounts = useQuery({
    queryKey: scope.key("money-obligations", query, accountView),
    enabled: enabled && metric === "recordedDepositObligation",
    retry: false,
    queryFn: async ({ signal }) =>
      reportRead(
        await api.GET("/api/money/deposit-accounts", {
          signal,
          params: { query: { ...query, view: accountView } },
        }),
      ),
  });
  const result = metric
    ? metric === "recordedDepositObligation"
      ? accounts
      : sources
    : properties;
  useEffect(() => {
    if (metric || !returnFocus || !properties.data || properties.isFetching) return;
    if (restoredFocus.current === location.key) return;
    const target = document.getElementById(returnFocus);
    if (!target) return;
    restoredFocus.current = location.key;
    target.focus();
  }, [location.key, metric, properties.data, properties.isFetching, returnFocus]);
  const expired = result.error?.cause === 409 && Boolean(cursor || sourceRevision);
  const summaryTarget = new URLSearchParams(params);
  for (const key of ["metric", "cursor", "sourceRevision", "accountView"])
    summaryTarget.delete(key);
  summaryTarget.set("report", report);
  const drillOrigin = record(record(navigationState).reportOrigin);
  const exactReturn =
    drillOrigin.view === summaryTarget.toString() && typeof drillOrigin.query === "string";
  function metricNavigation(value: Metric, property?: string, view?: string) {
    const origin = new URLSearchParams(metricTarget(value, property, view).split("?")[1]);
    for (const key of ["metric", "cursor", "sourceRevision", "accountView"]) origin.delete(key);
    origin.set("report", report);
    return {
      ...record(navigationState),
      reportOrigin: {
        view: origin.toString(),
        query: params.toString(),
        focus: `report-metric-${value}-${property ?? "summary"}`,
      },
    };
  }
  function resetPage(next: URLSearchParams) {
    for (const key of ["cursor", "sourceRevision", "rentCursor", "feeCursor"]) next.delete(key);
  }
  function nextPage(value?: string) {
    const next = new URLSearchParams(params);
    if (value) next.set("cursor", value);
    else next.delete("cursor");
    const revision =
      sources.data?.sourceRevision ??
      accounts.data?.sourceRevision ??
      properties.data?.summary.sourceRevision;
    if (revision) next.set("sourceRevision", revision);
    setParams(next, { state: navigationState });
  }
  function changeReport(selected: string) {
    const next = new URLSearchParams(params);
    const selectedSnapshot = snapshotReport(selected);
    next.set("report", selectedSnapshot?.parent ?? selected);
    next.set("fromOn", fromOn);
    next.set("throughOn", throughOn);
    for (const key of [
      "metric",
      "accountView",
      "cursor",
      "sourceRevision",
      "rentCursor",
      "feeCursor",
    ])
      next.delete(key);
    if (selectedSnapshot) next.set("metric", selected);
    setParams(next, { state: navigationState });
  }
  function metricTarget(value: Metric, property?: string, accountFilter?: string) {
    const next = new URLSearchParams(params);
    next.set("tab", "reporting");
    next.set("report", report);
    next.set("metric", value);
    if (accountFilter) next.set("accountView", accountFilter);
    else next.delete("accountView");
    next.set("fromOn", fromOn);
    next.set("throughOn", throughOn);
    if (property) next.set("propertyId", property);
    next.set("sourceRevision", properties.data!.summary.sourceRevision);
    next.delete("cursor");
    return `/money?${next}`;
  }
  return (
    <section aria-label="Money reporting" className="money-reporting">
      <h3>
        {snapshot?.label ??
          (metric
            ? `${metricName(metric)} records`
            : outstanding
              ? "Outstanding balances"
              : report === "deposits"
                ? "Security deposits"
                : "Income & expenses")}
      </h3>
      {snapshot && <p className="record-detail-note">{snapshot.description}</p>}
      <p>
        {propertyId
          ? "All activity for the selected property"
          : leaseId || ownerId
            ? "Whole-property reports"
            : "Portfolio-wide property activity"}
        {" · "}
        {outstanding || propertyState === "all"
          ? "Includes archived properties"
          : propertyState === "active"
            ? "Active properties only"
            : "Archived properties only"}
      </p>
      {ownerId && propertyId && (
        <p>
          This whole-property report includes activity for all owners.{" "}
          <Link to={`/money?${propertyReportParams}`}>Change property scope</Link>
        </p>
      )}
      {leaseId && (
        <div>
          <p>Reports total all activity for the selected property.</p>
          {reportProperty && (
            <Link className="button-link" to={`/money?${propertyReportParams}`}>
              View property reporting
            </Link>
          )}
          {leaseProperty.isError && (
            <p role="alert">
              The lease’s property is unavailable.{" "}
              <button type="button" onClick={() => void leaseProperty.refetch()}>
                Retry
              </button>
            </p>
          )}
          {leaseProperty.isPending && !propertyId && (
            <p role="status">Finding the lease’s property…</p>
          )}
        </div>
      )}
      {ownerId && (
        <p>
          Whole-property activity for this owner’s current properties.{" "}
          <Link
            to={`/owners/${ownerId}/money?${new URLSearchParams({ fromOn: fromOn ?? "", throughOn: throughOn ?? "" })}`}
          >
            Back to owner money
          </Link>
        </p>
      )}
      {(() => {
        const hasSecondaryControls = !currentOnly || (!ownerId && !leaseId) || !outstanding;
        const periodLabels: Record<string, string> = {
          month: "This month to date",
          last: "Last month",
          year: "Year to date",
          custom: `Custom (${fromOn} to ${throughOn})`,
        };
        const reportChips: { key: string; label: string }[] = [];
        if (!currentOnly && period !== "month")
          reportChips.push({ key: "period", label: `Period: ${periodLabels[period] ?? period}` });
        if (!ownerId && !leaseId && propertyId)
          reportChips.push({ key: "propertyId", label: "Property" });
        if (!outstanding && propertyState !== "all")
          reportChips.push({
            key: "propertyState",
            label: `Properties: ${propertyState === "active" ? "Active" : "Archived"}`,
          });
        const removeReportFilter = (key: string) => {
          const next = new URLSearchParams(params);
          if (key === "period") {
            const dates = moneyPeriod(today, "month");
            next.set("fromOn", dates.fromOn);
            next.set("throughOn", dates.throughOn);
            next.set("periodPreset", "month");
            setPresetVersion((version) => version + 1);
          } else if (key === "propertyId") {
            next.delete("propertyId");
          } else if (key === "propertyState") {
            next.delete("propertyState");
          }
          resetPage(next);
          setParams(next, {
            state: navigationState,
            replace: true,
            preventScrollReset: true,
            flushSync: true,
          });
        };
        const clearReportFilters = () => {
          const next = new URLSearchParams(params);
          if (!currentOnly) {
            const dates = moneyPeriod(today, "month");
            next.set("fromOn", dates.fromOn);
            next.set("throughOn", dates.throughOn);
            next.set("periodPreset", "month");
            setPresetVersion((version) => version + 1);
          }
          if (!ownerId && !leaseId) next.delete("propertyId");
          if (!outstanding) next.delete("propertyState");
          resetPage(next);
          setParams(next, {
            state: navigationState,
            replace: true,
            preventScrollReset: true,
            flushSync: true,
          });
        };
        const reportSelect = (
          <div className="report-control">
            <label htmlFor={reportSelectId}>Report</label>
            <select
              id={reportSelectId}
              value={snapshot && metric ? metric : report}
              onChange={(event) => {
                changeReport(event.target.value);
                event.stopPropagation();
              }}
            >
              <optgroup label="Reports">
                <option value="income">Income &amp; expenses</option>
                <option value="deposits">Security deposits</option>
                <option value="outstanding">Outstanding balances</option>
              </optgroup>
              <optgroup label="Money snapshot shortcuts">
                {Object.entries(snapshotReports).map(([value, option]) => (
                  <option key={value} value={value}>
                    {option.label}
                  </option>
                ))}
              </optgroup>
            </select>
          </div>
        );
        return (
          <DynamicFilterForm
            className="money-directory-filters report-filters"
            aria-label="Report filters"
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              const next = new URLSearchParams(params);
              for (const key of ["fromOn", "throughOn", "propertyState", "propertyId"]) {
                if (!data.has(key)) continue;
                const value = scalar(data.get(key));
                if (value) next.set(key, value);
                else next.delete(key);
              }
              if (
                (data.has("fromOn") && data.get("fromOn") !== fromOn) ||
                (data.has("throughOn") && data.get("throughOn") !== throughOn)
              )
                next.set("periodPreset", "custom");
              resetPage(next);
              setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
            }}
          >
            {hasSecondaryControls ? (
              <FilterBarSheet
                title="Report filters"
                activeCount={reportChips.length}
                onBeforeClose={filterError}
                onClear={clearReportFilters}
                showClear={reportChips.length > 0}
                primarySlot={reportSelect}
                activeChips={
                  reportChips.length > 0 ? (
                    <>
                      {reportChips.map((chip) => (
                        <FilterChip
                          key={chip.key}
                          label={chip.label}
                          onRemove={() => removeReportFilter(chip.key)}
                        />
                      ))}
                    </>
                  ) : undefined
                }
              >
                {!currentOnly && (
                  <label>
                    Period
                    <select
                      key={`${period}:${fromOn}:${throughOn}`}
                      defaultValue={period}
                      onChange={(event) => {
                        event.stopPropagation();
                        if (event.target.value === "custom") {
                          if (moreFilters.current) moreFilters.current.open = true;
                          fromInput.current?.focus();
                          return;
                        }
                        const dates = moneyPeriod(today, event.target.value);
                        const next = new URLSearchParams(params);
                        next.set("fromOn", dates.fromOn);
                        next.set("throughOn", dates.throughOn);
                        next.set("periodPreset", event.target.value);
                        resetPage(next);
                        setPresetVersion((version) => version + 1);
                        setParams(next, { state: navigationState, flushSync: true });
                      }}
                    >
                      <option value="month">This month to date</option>
                      <option value="last">Last month</option>
                      <option value="year">Year to date</option>
                      <option value="custom">Custom</option>
                    </select>
                  </label>
                )}
                {!ownerId && !leaseId && (
                  <MoneyPropertySelect
                    key={propertyId ?? "all"}
                    value={propertyId ?? ""}
                    onSelect={(value) => {
                      const next = new URLSearchParams(params);
                      if (value) next.set("propertyId", value);
                      else next.delete("propertyId");
                      resetPage(next);
                      setParams(next, { state: navigationState, preventScrollReset: true });
                    }}
                  />
                )}
                {!outstanding && (
                  <details
                    ref={moreFilters}
                    className="money-more-filters"
                    open={period === "custom" || undefined}
                  >
                    <summary>More filters</summary>
                    <div className="report-filter-details">
                      {!currentOnly && (
                        <>
                          <label>
                            Reporting from (required)
                            <input
                              key={`${presetVersion}:${fromOn}`}
                              ref={fromInput}
                              name="fromOn"
                              type="date"
                              required
                              defaultValue={fromOn}
                            />
                          </label>
                          <label>
                            Reporting through (required)
                            <input
                              key={`${presetVersion}:${throughOn}`}
                              name="throughOn"
                              type="date"
                              required
                              defaultValue={throughOn}
                            />
                          </label>
                        </>
                      )}
                      <label>
                        Reporting property state
                        <select
                          key={propertyState}
                          name="propertyState"
                          defaultValue={propertyState}
                        >
                          <option value="all">All retained properties</option>
                          <option value="active">Active</option>
                          <option value="archived">Archived</option>
                        </select>
                      </label>
                    </div>
                  </details>
                )}
              </FilterBarSheet>
            ) : (
              reportSelect
            )}
          </DynamicFilterForm>
        );
      })()}
      {!currentOnly && (
        <p>
          Applied period: {formatDate(fromOn)} through {formatDate(throughOn)}. Presets use your
          device’s calendar. Transactions use property-local dates.
        </p>
      )}

      {outstanding && (!ownerId || propertyId) && !leaseId && (
        <OutstandingBalances propertyId={propertyId} />
      )}
      {outstanding && ownerId && !propertyId && !leaseId && (
        <p>
          Outstanding balances require one property.{" "}
          <Link to={`/owners/${ownerId}/properties`}>Choose an owner property</Link> and open its
          Money tab.
        </p>
      )}
      {enabled && (
        <>
          {result.isFetching && <p role="status">Loading money reporting…</p>}
          {result.error && (
            <div role="alert">
              <p>
                {expired
                  ? "The underlying records changed. Reload this view to see current amounts. The amounts have not been replaced with zero."
                  : result.data
                    ? "Refresh failed. The results below are from the earlier read."
                    : `Reporting is unavailable. ${result.error.message}`}
              </p>
              <button
                onClick={() => {
                  const next = new URLSearchParams(params);
                  if (!expired) {
                    void result.refetch();
                    return;
                  }
                  resetPage(next);
                  setParams(next, { state: navigationState, replace: true });
                }}
              >
                {expired ? "Restart reporting with these filters" : "Retry this report"}
              </button>
            </div>
          )}
          {metric && (
            <button
              type="button"
              onClick={() => {
                if (exactReturn) {
                  setParams(drillOrigin.query as string, {
                    state: {
                      ...record(navigationState),
                      reportOrigin: undefined,
                      reportFocus: drillOrigin.focus,
                    },
                  });
                } else changeReport(report);
              }}
            >
              {snapshot
                ? `Back to ${report === "deposits" ? "Security deposits" : "Income & expenses"}`
                : "Return to reporting totals"}
            </button>
          )}
          {properties.data && !metric && !outstanding && (
            <>
              <p role="status">
                {properties.data.matchingTotal} matching properties · Property-local dates{" "}
                {formatDate(fromOn)} through {formatDate(throughOn)}
              </p>
              {report !== "deposits" ? (
                <>
                  {properties.data.summary.operating.available ? (
                    <section aria-label="Income & expenses totals">
                      <p>
                        Receipts and expenses use recorded payments and refunds, including
                        corrections.
                      </p>
                      <div className="report-summary">
                        {incomeGroups.map(({ label, total, breakdown }) => (
                          <section className="report-summary-card" key={total}>
                            <h4>{label}</h4>
                            <dl>
                              <div className="report-summary-primary">
                                <dt>{metricName(total)}</dt>
                                <dd>
                                  <Link
                                    id={`report-metric-${total}-summary`}
                                    to={metricTarget(total)}
                                    state={metricNavigation(total)}
                                    aria-label={`View ${metricName(total).toLowerCase()} records, ${formatUsd(properties.data.summary.operating[total])}`}
                                  >
                                    {formatUsd(properties.data.summary.operating[total])}
                                  </Link>
                                </dd>
                              </div>
                              {breakdown.map((field) => (
                                <div className="report-summary-line" key={field}>
                                  <dt>{metricName(field)}</dt>
                                  <dd>
                                    <Link
                                      id={`report-metric-${field}-summary`}
                                      to={metricTarget(field)}
                                      state={metricNavigation(field)}
                                      aria-label={`View ${metricName(field).toLowerCase()} records, ${formatUsd(properties.data.summary.operating[field])}`}
                                    >
                                      {formatUsd(properties.data.summary.operating[field])}
                                    </Link>
                                  </dd>
                                </div>
                              ))}
                            </dl>
                          </section>
                        ))}
                      </div>
                    </section>
                  ) : (
                    <p role="alert">Income and expenses are unavailable.</p>
                  )}
                  {properties.data.summary.operating.available &&
                    properties.data.matchingTotal > 0 &&
                    !properties.data.summary.operating.rentReceiptCount &&
                    !properties.data.summary.operating.lateFeeReceiptCount &&
                    !properties.data.summary.operating.expenseCount &&
                    !properties.data.summary.operating.expenseRefundCount && (
                      <p>No recorded operating activity in this period.</p>
                    )}
                  <h4 id="report-by-property" className="report-section-heading">
                    By property
                  </h4>
                  <ResponsiveTable
                    label="By property operating report"
                    stickyFirstColumn
                    scrollHint="Swipe horizontally to view all columns"
                    className="reporting-table-scroll report-property-table"
                  >
                    <table className="reporting-table">
                      <thead>
                        <tr>
                          <th scope="col">Property</th>
                          {propertyFields.map((field) => (
                            <th scope="col" key={field}>
                              {metricName(field)}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {properties.data.items.map((item) => {
                          const target = new URLSearchParams(params);
                          target.set("fromOn", fromOn);
                          target.set("throughOn", throughOn);
                          target.set("propertyId", item.propertyId);
                          target.set("sourceRevision", properties.data.summary.sourceRevision);
                          target.delete("cursor");
                          return (
                            <tr key={item.propertyId}>
                              <th scope="row">
                                <Link to={`/money?${target}`}>{item.propertyName}</Link>
                                {item.propertyState === "archived" && <small> · Archived</small>}
                              </th>
                              {propertyFields.map((field) => (
                                <td key={field}>
                                  {item.operating.available ? (
                                    <Link
                                      id={`report-metric-${field}-${item.propertyId}`}
                                      to={metricTarget(field, item.propertyId)}
                                      state={metricNavigation(field, item.propertyId)}
                                      aria-label={`View ${metricName(field).toLowerCase()} records for ${item.propertyName}, ${formatUsd(item.operating[field])}`}
                                    >
                                      {formatUsd(item.operating[field])}
                                    </Link>
                                  ) : (
                                    "Unavailable"
                                  )}
                                </td>
                              ))}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </ResponsiveTable>
                </>
              ) : (
                <div className="money-reporting-totals">
                  <section className="record-detail-panel">
                    <h4>Deposit activity during this period</h4>
                    {properties.data.summary.depositActivity.available ? (
                      <dl>
                        {(
                          [
                            "depositReceipts",
                            "depositRefunds",
                            "settlementCredits",
                            "settlementDeductions",
                          ] as const
                        ).map((field) => (
                          <div key={field}>
                            <dt>{metricName(field)}</dt>
                            <dd>
                              <Link
                                id={`report-metric-${field}-summary`}
                                to={metricTarget(field)}
                                state={metricNavigation(field)}
                              >
                                {formatUsd(properties.data.summary.depositActivity[field])}
                              </Link>
                            </dd>
                          </div>
                        ))}
                      </dl>
                    ) : (
                      <p role="alert">Deposit activity is unavailable.</p>
                    )}
                  </section>
                  <section className="record-detail-panel">
                    <h4>Current deposit obligations</h4>
                    <p>All recorded dates · As of {formatHomeTime(properties.data.summary.asOf)}</p>
                    {properties.data.summary.depositObligations.available ? (
                      <>
                        <MoneyFacts
                          value={properties.data.summary.depositObligations}
                          fields={[
                            "positiveObligations",
                            "negativeReconciliationAmount",
                            "netRecordedObligation",
                            "unresolvedAccountCount",
                          ]}
                        />
                        <Link
                          id="report-metric-recordedDepositObligation-summary"
                          to={metricTarget("recordedDepositObligation")}
                          state={metricNavigation("recordedDepositObligation")}
                        >
                          View security deposits
                        </Link>
                        <ul className="deposit-summary-links">
                          <li>
                            <Link
                              to={metricTarget("recordedDepositObligation", undefined, "held")}
                              state={metricNavigation(
                                "recordedDepositObligation",
                                undefined,
                                "held",
                              )}
                            >
                              View deposits held
                            </Link>
                          </li>
                          <li>
                            <Link
                              to={metricTarget(
                                "recordedDepositObligation",
                                undefined,
                                "refund_due",
                              )}
                              state={metricNavigation(
                                "recordedDepositObligation",
                                undefined,
                                "refund_due",
                              )}
                            >
                              View approved refunds awaiting payment
                            </Link>
                          </li>
                          <li>
                            <Link
                              to={metricTarget("recordedDepositObligation", undefined, "negative")}
                              state={metricNavigation(
                                "recordedDepositObligation",
                                undefined,
                                "negative",
                              )}
                            >
                              View negative balances (
                              {properties.data.summary.depositObligations.negativeAccountCount})
                            </Link>
                          </li>
                          <li>
                            <Link
                              to={metricTarget(
                                "recordedDepositObligation",
                                undefined,
                                "unresolved",
                              )}
                              state={metricNavigation(
                                "recordedDepositObligation",
                                undefined,
                                "unresolved",
                              )}
                            >
                              View unresolved accounts (
                              {properties.data.summary.depositObligations.unresolvedAccountCount})
                            </Link>
                          </li>
                        </ul>
                      </>
                    ) : (
                      <p role="alert">Deposit obligations are unavailable.</p>
                    )}
                  </section>
                  {properties.data.items.length > 0 && !propertyId && (
                    <section aria-label="Deposit obligations by property">
                      <h4>Deposit obligations by property</h4>
                      <ul>
                        {properties.data.items.map((item) => (
                          <li key={item.propertyId}>
                            {item.propertyName}
                            {item.propertyState === "archived" ? " · Archived" : ""}
                            {" · "}
                            {item.depositObligations.available ? (
                              <Link to={metricTarget("recordedDepositObligation", item.propertyId)}>
                                {formatUsd(item.depositObligations.netRecordedObligation)}
                              </Link>
                            ) : (
                              "Unavailable"
                            )}
                          </li>
                        ))}
                      </ul>
                    </section>
                  )}
                </div>
              )}
            </>
          )}
          {sources.data && metric && (
            <>
              <p role="status">
                {sources.data.matchingTotal}{" "}
                {sources.data.matchingTotal === 1 ? "source record" : "source records"} · Total{" "}
                {formatUsd(sources.data.total)}
              </p>
              <div className="money-record-list">
                {sources.data.items.map((item) => {
                  const url =
                    item.sourceKind === "rent_receipt"
                      ? moneyRecordUrl("receipt", item.sourceId)
                      : item.sourceKind === "late_fee_receipt"
                        ? moneyRecordUrl("late_fee_receipt", item.sourceId)
                        : item.sourceKind === "expense_refund" && item.parentId
                          ? `${moneyRecordUrl("expense", item.parentId)}#expense-refund-${item.sourceId}`
                          : item.sourceKind === "expense"
                            ? moneyRecordUrl("expense", item.sourceId)
                            : item.sourceKind === "settlement_credit" ||
                                item.sourceKind === "settlement_deduction"
                              ? moneyRecordUrl("settlement", item.sourceId)
                              : item.accountId
                                ? `${moneyRecordUrl("deposit", item.accountId)}#${item.sourceKind.startsWith("deposit_transfer_") ? "deposit-transfer" : "deposit-payment"}-${item.sourceId}`
                                : undefined;
                  return (
                    <article
                      className="money-record-card reporting-source-row"
                      key={`${item.sourceKind}:${item.sourceId}`}
                    >
                      <header className="child-record-heading">
                        <h4>{metricName(item.sourceKind.replaceAll("_", " "))}</h4>
                        <strong className="reporting-contribution">
                          {formatUsd(item.contribution)}
                        </strong>
                      </header>
                      <ReadableFacts
                        value={{
                          businessOn: item.businessOn,
                          status: item.lifecycle,
                          reason: metricName(item.reason),
                        }}
                        fields={["businessOn", "status", "reason"]}
                      />
                      {item.propertyName && (
                        <p>
                          {[...new Set([item.propertyName, item.rentalName].filter(Boolean))].join(
                            " · ",
                          )}
                        </p>
                      )}
                      {(item.leaseId || url) && (
                        <div className="money-record-links">
                          {item.leaseId && (
                            <Link to={`/leases/${item.leaseId}`}>View related lease</Link>
                          )}
                          {item.leaseId && url && " "}
                          {url && (
                            <Link
                              to={url}
                              id={`report-source-${item.sourceKind}-${item.sourceId}`}
                              data-restore-record-focus
                            >
                              View source record
                            </Link>
                          )}
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            </>
          )}
          {accounts.data && metric === "recordedDepositObligation" && (
            <>
              <p>
                {accounts.data.matchingTotal} security deposits ·{" "}
                {
                  {
                    all: "All deposits",
                    held: "Funds held",
                    refund_due: "Approved refunds awaiting payment",
                    negative: "Negative balances",
                    unresolved: "Unresolved deposits",
                  }[accountView]
                }{" "}
                · Current balances across all recorded dates
              </p>
              <MoneyFacts value={accounts.data.totals} fields={Object.keys(accounts.data.totals)} />
              <div className="money-record-list">
                {accounts.data.items.map((item) => (
                  <article
                    className="child-record-card deposit-obligation-card"
                    key={item.accountId}
                  >
                    <h4>
                      <Link
                        to={moneyRecordUrl("deposit", item.accountId)}
                        id={`report-account-${item.accountId}`}
                        data-restore-record-focus
                      >
                        {item.rentalName || item.propertyName || "Security deposit"}
                      </Link>
                    </h4>
                    {item.propertyName && item.propertyName !== item.rentalName && (
                      <p>{item.propertyName}</p>
                    )}
                    <p className="money-record-date">
                      Lease {formatDate(item.leaseStartsOn)} –{" "}
                      {item.leaseEndsOn
                        ? formatDate(leaseLastCoveredOn(item.leaseEndsOn)!)
                        : "Month-to-month"}
                    </p>
                    {item.approvedRefundRemaining != null &&
                      item.approvedRefundRemaining !== "0.00" && (
                        <p>
                          Approved refund still due: {formatUsd(item.approvedRefundRemaining)}.{" "}
                          {item.settlementId && (
                            <Link to={moneyRecordUrl("settlement", item.settlementId)}>
                              View settlement
                            </Link>
                          )}
                        </p>
                      )}
                    {item.requiresReview && (
                      <p>
                        {Number(item.unsettledReceiptAmount) > 0 &&
                        item.settlementStatus !== "draft"
                          ? "Receipts need settlement review."
                          : Number(item.recordedDepositObligation) < 0
                            ? "Recorded activity needs balance reconciliation."
                            : item.settlementId
                              ? "Settlement remains open."
                              : "Deposit held without a settlement."}
                      </p>
                    )}
                    <MoneyFacts
                      value={item}
                      fields={[
                        "recordedDepositObligation",
                        "agreedAmount",
                        "varianceAmount",
                        "unsettledReceiptAmount",
                      ]}
                    />
                  </article>
                ))}
              </div>
            </>
          )}
          {result.data &&
            Array.isArray(record(result.data).items) &&
            (record(result.data).items as unknown[]).length === 0 && (
              <p>
                {accounts.data
                  ? "No security deposits match this scope."
                  : sources.data
                    ? "No source records contribute to this metric for the selected filters."
                    : "No properties match these filters."}
              </p>
            )}
          {!outstanding && result.data && (
            <MoneyResultsPager
              cursor={cursor}
              nextCursor={
                metric
                  ? (sources.data?.nextCursor ?? accounts.data?.nextCursor)
                  : properties.data?.nextCursor
              }
              onPage={nextPage}
            />
          )}
        </>
      )}
      {enabled && (
        <p className="record-detail-note reporting-disclaimer">
          These totals describe recorded activity, not profit, bank balance or amounts due to
          owners.
        </p>
      )}
    </section>
  );
}

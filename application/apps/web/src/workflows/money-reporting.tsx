import { leaseLastCoveredOn } from "../shared/lease-dates";
import { DynamicFilterForm } from "../shared/dynamic-filter-form";
import { useQuery } from "@tanstack/react-query";
import { useId, useRef } from "react";
import { formatHomeTime } from "../shared/home-time";
import { PageAsOf } from "../shared/page-as-of";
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
import { MoneyScope } from "./money";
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
  value.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/^./, (letter) => letter.toUpperCase());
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
  { label: "Balance for period", total: "operatingReceiptsLessNetExpenses", breakdown: [] },
] as const;
const propertyFields = incomeGroups.map(({ total }) => total);

export function MoneyReporting() {
  const { scope, bootstrap } = useWorkspace();
  const location = useLocation();
  const fromInput = useRef<HTMLInputElement>(null);
  const moreFilters = useRef<HTMLDetailsElement>(null);
  const reportSelectId = useId();
  const navigationState: unknown = location.state;
  const [params, setParams] = useSearchParams();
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
  const period =
    ["month", "last", "year"].find((preset) => {
      const dates = moneyPeriod(today, preset);
      return dates.fromOn === fromOn && dates.throughOn === throughOn;
    }) ?? "custom";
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
    propertyState: params.get("propertyState") ?? "all",
  });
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
    pageSize: 20,
    cursor,
    sourceRevision,
  };
  const enabled =
    !outstanding && !!fromOn && !!throughOn && (!ownerId || !!propertyId) && !params.has("leaseId");
  const properties = useQuery({
    queryKey: scope.key("money-reporting", params.toString()),
    enabled: enabled && !metric,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(await api.GET("/api/money/properties", { signal, params: { query } })),
  });
  const sources = useQuery({
    queryKey: scope.key("money-contributions", params.toString()),
    enabled: enabled && !!metric && metric !== "recordedDepositObligation",
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/money/sources", {
          signal,
          params: { query: { ...query, metric: metric! } },
        }),
      ),
  });
  const accounts = useQuery({
    queryKey: scope.key("money-obligations", params.toString()),
    enabled: enabled && metric === "recordedDepositObligation",
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(await api.GET("/api/money/deposit-accounts", { signal, params: { query } })),
  });
  const result = metric
    ? metric === "recordedDepositObligation"
      ? accounts
      : sources
    : properties;
  function nextPage(value: string) {
    const next = new URLSearchParams(params);
    next.set("cursor", value);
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
    for (const key of ["metric", "cursor", "sourceRevision", "rentCursor", "feeCursor"])
      next.delete(key);
    if (selectedSnapshot) next.set("metric", selected);
    setParams(next, { state: navigationState });
  }
  function metricTarget(value: Metric, property?: string) {
    const next = new URLSearchParams(params);
    next.set("metric", value);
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
      <MoneyScope />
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
      {ownerId && !propertyId && (
        <p>
          Select a related Property from{" "}
          <Link to={`/owners/${ownerId}/money`}>Owner money context</Link> before requesting
          whole-property reporting.
        </p>
      )}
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
          next.delete("cursor");
          next.delete("sourceRevision");
          if (!snapshot) next.delete("metric");
          next.delete("rentCursor");
          next.delete("feeCursor");
          setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
        }}
      >
        <div className="report-control">
          <label htmlFor={reportSelectId}>Report</label>{" "}
          <select
            id={reportSelectId}
            value={snapshot && metric ? metric : report}
            onChange={(event) => {
              event.stopPropagation();
              changeReport(event.target.value);
            }}
          >
            <option value="income">Income &amp; expenses</option>
            {Object.entries(snapshotReports).map(([value, option]) => (
              <option key={value} value={value}>
                {option.label}
              </option>
            ))}
            <option value="deposits">Security deposits</option>
            <option value="outstanding">Outstanding balances</option>
          </select>
        </div>
        {!outstanding && (
          <label>
            Period
            <select
              key={period}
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
                for (const key of ["cursor", "sourceRevision"]) next.delete(key);
                if (!snapshot) next.delete("metric");
                setParams(next, { state: navigationState });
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
          <MoneyPropertySelect key={propertyId ?? "all"} value={propertyId ?? ""} />
        )}
        {!outstanding && (
          <details
            ref={moreFilters}
            className="money-more-filters"
            open={period === "custom" || undefined}
          >
            <summary>More filters</summary>
            <div className="report-filter-details">
              <label>
                Reporting from (required)
                <input
                  key={fromOn}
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
                  key={throughOn}
                  name="throughOn"
                  type="date"
                  required
                  defaultValue={throughOn}
                />
              </label>
              <label>
                Reporting property state
                <select key={propertyState} name="propertyState" defaultValue={propertyState}>
                  <option value="all">All retained properties</option>
                  <option value="active">Active</option>
                  <option value="archived">Archived</option>
                </select>
              </label>
            </div>
          </details>
        )}
      </DynamicFilterForm>

      {outstanding && (!ownerId || propertyId) && !leaseId && (
        <OutstandingBalances propertyId={propertyId} />
      )}
      {result.isFetching && <p role="status">Loading money reporting…</p>}
      {result.error && (
        <div role="alert">
          <p>
            {result.error.message} Reporting is unavailable; amounts have not been replaced with
            zero.
          </p>
          <button
            onClick={() => {
              const next = new URLSearchParams(params);
              next.delete("cursor");
              next.delete("sourceRevision");
              if (!snapshot) next.delete("metric");
              setParams(next, { state: navigationState });
              if (!cursor && !sourceRevision && (!metric || snapshot)) void result.refetch();
            }}
          >
            Restart reporting with these filters
          </button>
        </div>
      )}
      {properties.data && !metric && (
        <>
          <PageAsOf asOf={properties.data.summary.asOf} />
          <p>
            {properties.data.matchingTotal} matching properties · Property-local dates{" "}
            {formatDate(fromOn)} through {formatDate(throughOn)}
          </p>
          {report !== "deposits" ? (
            <>
              {properties.data.summary.operating.available ? (
                <section aria-label="Income & expenses totals">
                  <div className="report-summary">
                    {incomeGroups.map(({ label, total, breakdown }) => (
                      <section className="report-summary-card" key={total}>
                        <h4>{label}</h4>
                        <dl>
                          <div className="report-summary-primary">
                            <dt>{metricName(total)}</dt>
                            <dd>
                              <Link
                                to={metricTarget(total)}
                                aria-label={`View ${metricName(total).toLowerCase()} records`}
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
                                  to={metricTarget(field)}
                                  aria-label={`View ${metricName(field).toLowerCase()} records`}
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
              <h4 id="report-by-property" className="report-section-heading">
                By property
              </h4>
              <div
                className="reporting-table-scroll report-property-table"
                role="region"
                aria-labelledby="report-by-property"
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
                                  to={metricTarget(field, item.propertyId)}
                                  aria-label={`View ${metricName(field).toLowerCase()} records for ${item.propertyName}`}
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
              </div>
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
                          <Link to={metricTarget(field)}>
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
                    <Link to={metricTarget("recordedDepositObligation")}>
                      View deposit accounts
                    </Link>
                  </>
                ) : (
                  <p role="alert">Deposit obligations are unavailable.</p>
                )}
              </section>
            </div>
          )}
        </>
      )}
      {sources.data && metric && (
        <>
          <PageAsOf asOf={sources.data.asOf} />
          <p>
            {sources.data.matchingTotal} source records · Total {formatUsd(sources.data.total)}
          </p>
          <div className="money-record-list">
            {sources.data.items.map((item) => {
              const url =
                item.sourceKind === "rent_receipt"
                  ? moneyRecordUrl("receipt", item.sourceId)
                  : item.sourceKind === "late_fee_receipt"
                    ? moneyRecordUrl("late_fee_receipt", item.sourceId)
                    : item.sourceKind === "expense" || item.sourceKind === "expense_refund"
                      ? moneyRecordUrl("expense", item.parentId ?? item.sourceId)
                      : item.sourceKind === "settlement_credit" ||
                          item.sourceKind === "settlement_deduction"
                        ? moneyRecordUrl("settlement", item.sourceId)
                        : item.accountId
                          ? moneyRecordUrl("deposit", item.accountId)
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
                      reason: item.reason,
                    }}
                    fields={["businessOn", "status", "reason"]}
                  />
                  {url && <Link to={url}>View source record</Link>}
                </article>
              );
            })}
          </div>
        </>
      )}
      {accounts.data && metric === "recordedDepositObligation" && (
        <>
          <PageAsOf asOf={accounts.data.asOf} />
          <p>
            {accounts.data.matchingTotal} deposit accounts · Current balances across all recorded
            dates
          </p>
          <MoneyFacts value={accounts.data.totals} fields={Object.keys(accounts.data.totals)} />
          <div className="money-record-list">
            {accounts.data.items.map((item) => (
              <article className="child-record-card deposit-obligation-card" key={item.accountId}>
                <h4>
                  <Link to={moneyRecordUrl("deposit", item.accountId)}>
                    {item.rentalName || item.propertyName || "Deposit account"}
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
                {item.requiresReview && (
                  <p>
                    {Number(item.unsettledReceiptAmount) > 0 && item.settlementStatus !== "draft"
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
          <p>No records in this reporting view.</p>
        )}
      {(metric
        ? (sources.data?.nextCursor ?? accounts.data?.nextCursor)
        : report === "income" && properties.data?.nextCursor) && (
        <button
          onClick={() =>
            nextPage(
              (metric
                ? (sources.data?.nextCursor ?? accounts.data?.nextCursor)
                : properties.data?.nextCursor)!,
            )
          }
        >
          Next reporting page
        </button>
      )}
      {snapshot ? (
        <button type="button" onClick={() => changeReport(snapshot.parent)}>
          Back to {snapshot.parent === "deposits" ? "Security deposits" : "Income & expenses"}
        </button>
      ) : (
        metric && (
          <button
            type="button"
            onClick={() => {
              const next = new URLSearchParams(params);
              next.delete("metric");
              next.delete("cursor");
              next.delete("sourceRevision");
              setParams(next, { state: navigationState });
            }}
          >
            Return to reporting totals
          </button>
        )
      )}
      {!outstanding && (
        <p className="record-detail-note reporting-disclaimer">
          These totals describe recorded activity, not profit, bank balance or amounts due to
          owners.
        </p>
      )}
    </section>
  );
}

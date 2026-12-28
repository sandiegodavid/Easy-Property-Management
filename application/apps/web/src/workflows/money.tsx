import { LeaseRentCredit, RentScheduleCheck } from "./rent-readiness";
import { useState } from "react";
import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { FilterBarSheet, FilterChip, ScrollStrip } from "@epm/ui";
import { FileDownload } from "../shared/file-download";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks } from "./command";
import { readResult } from "./reads";
import { MoneyCommand } from "./money-command";
import { MoneyRecord, MoneyFacts, moneyRecordUrl, type MoneyKind } from "./money-records";
import {
  cents,
  comparePropertyNames,
  PrepaidCheckStatus,
  rentPeriodLabel,
  type RentPrepaidCheckSummary,
} from "./money-presentation";
import {
  MONEY_DIRECTORY_PAGE_SIZE,
  MoneyPropertyPages,
  readMoneyPropertyContexts,
  MoneyResultsPager,
} from "./money-property-pages";
import { MoneyReporting } from "./money-reporting";
import { LateFeeAssessmentRecord, MoneyLateFeesQueue } from "./late-fees";
import { ExpenseEvidenceArchive, ExpenseFilters } from "./expense-context";
import { DepositEvidenceArchive } from "./deposit-context";
import { DepositLeasePicker } from "./deposit-lease-picker";
import { DepositQueue } from "./deposit-queue";
import { CheckFilters, ScheduledCheckQueue } from "./check-context";
import { MoneyPropertySelect, MoneySpaceFilter } from "./money-named-filters";
import { MoneyMoreFilters } from "./money-more-filters";
import { OwnerReportFilters } from "./owner-report-context";
import { partyNames } from "../shared/party-names";
import { formatDate, formatUsd } from "../shared/presentation";
import { label } from "./fields";
import { RentPaymentLookup } from "./rent-payment-lookup";

const tabs = [
  "rent",
  "late_fees",
  "expenses",
  "deposits",
  "checks",
  "reports",
  "categories",
  "reporting",
] as const;
const tabLabels: Record<(typeof tabs)[number], string> = {
  rent: "Rent",
  late_fees: "Late fees",
  expenses: "Expenses",
  deposits: "Deposits",
  checks: "Scheduled checks",
  reports: "Owner reports",
  categories: "Expense categories",
  reporting: "Reports",
};
const rentPaymentStatuses = [
  { value: "unpaid", label: "Unpaid" },
  { value: "partial", label: "Partially paid" },
  { value: "paid", label: "Paid" },
  { value: "voided", label: "Voided" },
] as const;

const rentGroups = ["Overdue", "Due today", "Upcoming", "Paid", "Voided"] as const;

function rentGroup(item: Record<string, unknown>) {
  if (item.lifecycleStatus === "voided") return "Voided";
  if (item.settlementStatus === "paid") return "Paid";
  if (item.timelinessStatus === "late" || item.timelinessStatus === "missed") return "Overdue";
  if (item.timelinessStatus === "due") return "Due today";
  return "Upcoming";
}

const rentPaymentTimings = [
  "upcoming",
  "due",
  "late",
  "missed",
  "paid_on_time",
  "paid_late",
] as const;

const primaryTabs = [
  { id: "rent", label: "Rent", members: ["rent", "late_fees", "checks", "reports"] },
  { id: "expenses", label: "Expenses", members: ["expenses", "categories"] },
  { id: "deposits", label: "Deposits", members: ["deposits"] },
  { id: "reporting", label: "Reports", members: ["reporting"] },
] as const;
const rentSubTabs = [
  { id: "rent", label: "Rent periods" },
  { id: "late_fees", label: "Late fees" },
  { id: "checks", label: "Scheduled checks" },
  { id: "reports", label: "Owner-reported rent" },
] as const;
const expenseSubTabs = [
  { id: "expenses", label: "Expenses" },
  { id: "categories", label: "Categories" },
] as const;

export function MoneyWorkspace() {
  const [params] = useSearchParams();
  const location = useLocation();
  if (params.get("workflow") === "file.link.archive")
    return params.has("accountId") ? (
      <DepositEvidenceArchive key={params.toString()} />
    ) : (
      <ExpenseEvidenceArchive key={params.toString()} />
    );
  if (
    params.get("workflow") === "finance.deposit_account.create" &&
    !params.has("leaseId") &&
    !params.has("resume")
  )
    return <DepositLeasePicker />;
  if (params.has("workflow"))
    return (
      <MoneyCommand
        key={
          params.get("workflow") === "finance.rent_receipt.create"
            ? location.key
            : params.toString()
        }
      />
    );
  const kind = params.get("record") as MoneyKind | null;
  if (kind && params.get("id")) {
    if (
      ![
        "expectation",
        "receipt",
        "late_fee_receipt",
        "late_fee_assessment",
        "expense",
        "check",
        "report",
        "deposit",
        "settlement",
        "category",
      ].includes(kind)
    )
      return <p role="alert">Unknown money record kind.</p>;
    return kind === "late_fee_assessment" ? (
      <LateFeeAssessmentRecord id={params.get("id")!} />
    ) : (
      <MoneyRecord kind={kind} id={params.get("id")!} />
    );
  }
  if (params.get("file")) return <FileMetadata id={params.get("file")!} />;
  const tab = tabs.find((item) => item === params.get("tab")) ?? "rent";
  const activePrimary =
    primaryTabs.find((group) => (group.members as readonly string[]).includes(tab)) ??
    primaryTabs[0];
  function tabUrl(targetTab: string) {
    const next = new URLSearchParams();
    for (const shared of ["propertyId", "ownerId", "leaseId"]) {
      const value = params.get(shared);
      if (value) next.set(shared, value);
    }
    next.set("tab", targetTab);
    return `/money?${next}`;
  }
  if (params.get("tab") === "receipts") return <Navigate replace to={tabUrl("rent")} />;
  return (
    <section aria-label="Money workspace">
      <h2>Money</h2>
      {params.get("propertyId") ? (
        <MoneyPropertyContext id={params.get("propertyId")!} />
      ) : params.get("leaseId") ? (
        <MoneyLeasePropertyContext leaseId={params.get("leaseId")!} />
      ) : null}
      <ScrollStrip className="page-tabs" aria-label="Money views" activeKey={activePrimary.id}>
        {primaryTabs.map((group) => (
          <Link
            key={group.id}
            to={tabUrl(group.id)}
            aria-current={activePrimary.id === group.id ? "page" : undefined}
          >
            {group.label}
          </Link>
        ))}
      </ScrollStrip>
      {activePrimary.id === "rent" && (
        <ScrollStrip className="money-subtabs" aria-label="Rent views" activeKey={tab}>
          {rentSubTabs.map((sub) => (
            <Link
              key={sub.id}
              to={tabUrl(sub.id)}
              aria-current={tab === sub.id ? "page" : undefined}
            >
              {sub.label}
            </Link>
          ))}
        </ScrollStrip>
      )}
      {activePrimary.id === "expenses" && (
        <ScrollStrip className="money-subtabs" aria-label="Expense views" activeKey={tab}>
          {expenseSubTabs.map((sub) => (
            <Link
              key={sub.id}
              to={tabUrl(sub.id)}
              aria-current={tab === sub.id ? "page" : undefined}
            >
              {sub.label}
            </Link>
          ))}
        </ScrollStrip>
      )}
      {tab === "reporting" ? (
        <MoneyReporting />
      ) : tab === "late_fees" ? (
        <MoneyLateFeesQueue />
      ) : tab === "deposits" ? (
        <section aria-label="Deposits records">
          <DepositQueue />
        </section>
      ) : (
        <MoneyDirectory key={tab} tab={tab} />
      )}
    </section>
  );
}

function MoneyLeasePropertyContext({ leaseId }: { leaseId: string }) {
  const { scope } = useWorkspace();
  const context = useQuery({
    queryKey: scope.key("money-property-contexts", [], [leaseId]),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/money/property-contexts", {
          signal,
          params: { query: { leaseIds: [leaseId] } },
        }),
      ),
  });
  const propertyId = context.data?.leaseProperties[leaseId];
  if (propertyId) return <MoneyPropertyContext id={propertyId} />;
  return (
    <section className="money-property-context" aria-label="Property context">
      <p className="money-property-label">Property</p>
      {context.isPending ? (
        <p role="status">Loading property…</p>
      ) : (
        <p role="alert">
          The property for this lease could not be loaded.{" "}
          <button type="button" onClick={() => void context.refetch()}>
            Retry
          </button>
        </p>
      )}
    </section>
  );
}

function MoneyPropertyContext({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const property = useQuery({
    queryKey: scope.key("portfolio-record", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: id } },
        }),
      ),
  });
  return (
    <section className="money-property-context" aria-label="Property context">
      <p className="money-property-label">Property</p>
      {property.isPending && <p role="status">Loading property…</p>}
      {property.error && (
        <p role="alert">
          Property details are unavailable.{" "}
          <button type="button" onClick={() => void property.refetch()}>
            Retry
          </button>
        </p>
      )}
      {property.data && (
        <>
          <h3>
            <Link to={`/properties/${id}/overview`}>{property.data.displayName}</Link>
          </h3>
          <p>
            {property.data.addressLine1}, {property.data.city}
          </p>
        </>
      )}
    </section>
  );
}

function FileMetadata({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const file = useQuery({
    queryKey: scope.key("money-file", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/files/{file_id}", { signal, params: { path: { file_id: id } } }),
      ),
  });
  return (
    <section aria-label="Evidence metadata">
      <ParentBackLink to="/money">← Back to Money</ParentBackLink>
      <h2>Evidence metadata and history</h2>
      {file.isPending && <p role="status">Loading retained evidence…</p>}
      {file.error && <p role="alert">{file.error.message}</p>}
      {file.data && (
        <>
          <MoneyFacts
            value={file.data}
            fields={[
              "originalName",
              "mediaType",
              "sizeBytes",
              "storageState",
              "verifiedAt",
              "createdAt",
            ]}
          />
          {file.data.storageState === "available" ? (
            <FileDownload fileId={id} name={file.data.originalName}>
              Download {file.data.originalName}
            </FileDownload>
          ) : (
            <p>Content unavailable; opening disabled.</p>
          )}
          {file.data.links.map((link) => (
            <MoneyFacts
              key={link.id}
              value={link}
              fields={[
                "entityType",
                "entityId",
                "purpose",
                "archivedAt",
                "archiveReason",
                "createdAt",
              ]}
            />
          ))}
        </>
      )}
    </section>
  );
}

const RENT_PROPERTIES_PAGE_SIZE = 5;

function RentCard({ item }: { item: Record<string, unknown> }) {
  const rentPeriodTitle =
    typeof item.periodStartsOn === "string" && typeof item.periodEndsOn === "string"
      ? rentPeriodLabel({
          periodStartsOn: item.periodStartsOn,
          periodEndsOn: item.periodEndsOn,
        })
      : undefined;
  const id = scalar(item.id);
  const status = scalar(
    item.lifecycleStatus === "voided" ? "voided" : item.settlementStatus,
    "recorded",
  );
  const date = scalar(item.dueOn, "");
  const prepaidCheck = item.prepaidCheck as RentPrepaidCheckSummary | null | undefined;
  const suiteName = ["whole_home", "whole_office"].includes(scalar(item.rentalKind))
    ? ""
    : scalar(item.rentalName);
  return (
    <article className="money-record-card">
      <header className="money-record-header">
        <h4>
          <Link
            to={moneyRecordUrl("expectation", id)}
            id={`rent-period-${id}`}
            data-restore-record-focus=""
            aria-label={
              suiteName && rentPeriodTitle ? `${rentPeriodTitle}, ${suiteName}` : undefined
            }
          >
            {scalar(rentPeriodTitle, "Rent due")}
          </Link>
        </h4>
        <span className="money-record-status" data-status={status}>
          {item.settledByCredit === true
            ? "Covered by credits"
            : (rentPaymentStatuses.find(({ value }) => value === status)?.label ??
              status.replaceAll("_", " ").replace(/^./, (character) => character.toUpperCase()))}
        </span>
      </header>
      {suiteName && <p className="money-record-date">{suiteName}</p>}
      {Number(item.outstandingAmountMinor) > 0 && (
        <p className="rent-card-amount">
          <span>Still due</span>{" "}
          <strong>{formatUsd(cents(scalar(item.outstandingAmountMinor)))}</strong>
          {Number(item.daysOverdue) > 0 && (
            <span>
              {" "}
              · {Number(item.daysOverdue)} {Number(item.daysOverdue) === 1 ? "day" : "days"} overdue
            </span>
          )}
        </p>
      )}
      {date && (
        <p className="money-record-date">
          Due <time dateTime={date}>{formatDate(date)}</time>
        </p>
      )}
      {prepaidCheck && (
        <div className="record-title-line money-record-date">
          <span>Prepaid check</span>
          <PrepaidCheckStatus check={prepaidCheck} rentPaid={status === "paid"} />
        </div>
      )}
      {(Number(item.creditsMinor ?? 0) > 0 || Number(item.chargesMinor ?? 0) > 0) && (
        <div className="record-title-line money-record-date">
          {Number(item.creditsMinor ?? 0) > 0 && (
            <span className="record-pill">
              Credit -{formatUsd(cents(scalar(item.creditsMinor)))}
            </span>
          )}
          {Number(item.chargesMinor ?? 0) > 0 && (
            <span className="record-pill">
              Charge +{formatUsd(cents(scalar(item.chargesMinor)))}
            </span>
          )}
        </div>
      )}
      <MoneyFacts
        value={item}
        labels={{
          expectedAmountMinor:
            Number(item.creditsMinor ?? 0) > 0 || Number(item.chargesMinor ?? 0) > 0
              ? "Original expected"
              : "Expected",
          netExpectedAmountMinor: "Net rent due",
          receivedAmountMinor: "Money received",
          outstandingAmountMinor: "Still due",
          timelinessStatus: "Payment timing",
        }}
        fields={[
          "expectedAmountMinor",
          ...(Number(item.creditsMinor ?? 0) > 0 || Number(item.chargesMinor ?? 0) > 0
            ? ["netExpectedAmountMinor"]
            : []),
          "receivedAmountMinor",
          "timelinessStatus",
          "receiptLifecycleStatus",
          "financiallyEffective",
        ]}
      />
    </article>
  );
}

function RentGroupedLists({
  records,
  groupId,
  partial,
}: {
  records: Record<string, unknown>[];
  groupId: string;
  partial: boolean;
}) {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const pages = new URLSearchParams(params.get("rentPage") ?? "");
  const outstanding = records.reduce(
    (total, record) => total + BigInt(scalar(record.outstandingAmountMinor, "0")),
    0n,
  );
  return (
    <>
      <p>
        {partial ? "Loaded periods" : "Periods"} {records.length} · {formatUsd(cents(outstanding))}{" "}
        still due
      </p>
      <div className="rent-period-groups">
        {rentGroups.map((group) => {
          const dateOrder = group === "Paid" || group === "Voided" ? -1 : 1;
          const items = records
            .filter((item) => rentGroup(item) === group)
            .sort(
              (left, right) =>
                dateOrder * scalar(left.dueOn).localeCompare(scalar(right.dueOn)) ||
                comparePropertyNames(scalar(left.rentalName), scalar(right.rentalName)) ||
                scalar(left.id).localeCompare(scalar(right.id)),
            );
          if (!items.length) return null;
          const pageKey = `${groupId}:${group}`;
          const page = Number(pages.get(pageKey));
          return (
            <section className="rent-period-group" key={group} aria-label={group}>
              <h4 className="rent-period-group-heading">{group}</h4>
              <MoneyPropertyPages
                items={items}
                name={`${group} rent periods`}
                page={Number.isSafeInteger(page) && page > 0 ? page : 0}
                onPage={(page) => {
                  const next = new URLSearchParams(params);
                  pages.delete(groupId);
                  if (page) pages.set(pageKey, String(page));
                  else pages.delete(pageKey);
                  if (pages.size) next.set("rentPage", pages.toString());
                  else next.delete("rentPage");
                  setParams(next, {
                    replace: true,
                    preventScrollReset: true,
                    state: location.state as unknown,
                  });
                }}
              >
                {(visible) => (
                  <div className="money-record-list">
                    {visible.map((item) => (
                      <RentCard key={scalar(item.id)} item={item} />
                    ))}
                  </div>
                )}
              </MoneyPropertyPages>
            </section>
          );
        })}
      </div>
    </>
  );
}

function PropertyRentGroup({
  property,
}: {
  property: { id: string; displayName: string; archived: boolean };
}) {
  const { scope } = useWorkspace();
  const query = useInfiniteQuery({
    queryKey: scope.key("money-property-rent", property.id),
    initialPageParam: undefined as string | undefined,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: {
            query: { propertyId: property.id, newestFirst: true, pageSize: 100, cursor: pageParam },
          },
        }),
      ),
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
  const due = useInfiniteQuery({
    queryKey: scope.key("money-property-overdue-rent", property.id),
    initialPageParam: undefined as string | undefined,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: {
            query: {
              propertyId: property.id,
              dueBand: "overdue",
              pageSize: 100,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });
  const items = [...(query.data?.pages ?? []), ...(due.data?.pages ?? [])].flatMap(
    (page) => page.items,
  );
  const records = [...new Map(items.map((item) => [item.id, record(item)])).values()];
  if (query.isSuccess && due.isSuccess && !records.length) return null;
  return (
    <section className="money-property-group" aria-label={property.displayName}>
      <header className="money-property-group-heading">
        <h3>
          <Link to={`/properties/${property.id}/overview`}>{property.displayName}</Link>
          {property.archived && <span className="record-pill">Archived</span>}
        </h3>
      </header>
      {(query.isPending || due.isPending) && <p role="status">Loading rent periods…</p>}
      {(query.error || due.error) && (
        <div role="alert">
          <p>Some rent periods for this property are unavailable.</p>
          <button
            type="button"
            onClick={() => {
              void query.refetch();
              void due.refetch();
            }}
          >
            Retry
          </button>
        </div>
      )}
      {records.length > 0 && (
        <RentGroupedLists
          records={records}
          groupId={property.id}
          partial={
            !query.isSuccess || !due.isSuccess || Boolean(query.hasNextPage || due.hasNextPage)
          }
        />
      )}
      {due.hasNextPage && (
        <button
          type="button"
          disabled={due.isFetchingNextPage}
          onClick={() => void due.fetchNextPage()}
        >
          Load more overdue periods
        </button>
      )}
      {query.hasNextPage && (
        <button
          type="button"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          Load more rent periods
        </button>
      )}
    </section>
  );
}

function MoneyDirectory({
  tab,
}: {
  tab: Exclude<(typeof tabs)[number], "reporting" | "late_fees" | "deposits">;
}) {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const [filterReset, setFilterReset] = useState(0);
  const [statusReset, setStatusReset] = useState(0);
  const [timelinessReset, setTimelinessReset] = useState(0);
  const [rentMoreFiltersOpen, setRentMoreFiltersOpen] = useState(() =>
    ["timeliness", "dueFrom", "dueTo"].some((key) => Boolean(params.get(key))),
  );
  const readParams = new URLSearchParams(params);
  readParams.delete("rentPage");
  readParams.delete("checkPages");
  const leaseId = params.get("leaseId") ?? undefined,
    propertyId = params.get("propertyId") ?? undefined;
  const ownerId = params.get("ownerId") ?? undefined;
  const cursor = params.get("cursor") ?? undefined;
  const rentPaymentStatus = rentPaymentStatuses.find(
    ({ value }) => value === params.get("status"),
  )?.value;
  const showingVoidedRent = rentPaymentStatus === "voided";
  const dueBand = params.get("dueBand");
  const rentSpaceId = params.get("spaceId") ?? undefined;
  const hasNarrowRentFilter = Boolean(
    rentPaymentStatus ||
    dueBand ||
    rentSpaceId ||
    params.get("timeliness") ||
    params.get("dueFrom") ||
    params.get("dueTo"),
  );
  const rentByProperty =
    tab === "rent" && !leaseId && !propertyId && !ownerId && !hasNarrowRentFilter;
  const rentPropertyPage = useQuery({
    queryKey: scope.key("money-rent-properties", cursor ?? ""),
    enabled: rentByProperty,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/rent-expectation-properties", {
          signal,
          params: {
            query: {
              pageSize: RENT_PROPERTIES_PAGE_SIZE,
              cursor,
            },
          },
        }),
      ),
  });
  const result = useQuery({
    queryKey: scope.key("money-directory", tab, readParams.toString()),
    retry: false,
    refetchInterval: tab === "checks" && !cursor ? 60_000 : false,
    queryFn: async ({
      signal,
    }): Promise<{
      items: readonly unknown[];
      nextCursor?: string | null;
      unappliedCreditMinor?: number;
    }> => {
      const query = { leaseId, propertyId, cursor, pageSize: MONEY_DIRECTORY_PAGE_SIZE };
      switch (tab) {
        case "rent":
          return readResult(
            await api.GET("/api/rent-expectations", {
              signal,
              params: {
                query: {
                  newestFirst: rentPaymentStatus === "paid" || showingVoidedRent,
                  ...query,
                  spaceId: rentSpaceId,
                  dueBand:
                    !showingVoidedRent && (dueBand === "overdue" || dueBand === "today")
                      ? dueBand
                      : undefined,
                  pageSize: 100,
                  status: rentPaymentStatus,
                  timelinessStatus: showingVoidedRent
                    ? undefined
                    : rentPaymentTimings.find((status) => status === params.get("timeliness")),
                  dueFrom: params.get("dueFrom") ?? undefined,
                  dueTo: params.get("dueTo") ?? undefined,
                },
              },
            }),
          );
        case "expenses":
          return readResult(
            await api.GET("/api/expenses", {
              signal,
              params: {
                query: {
                  newestFirst: true,
                  search: params.get("search") ?? undefined,
                  propertyId,
                  spaceId: params.get("spaceId") ?? undefined,
                  categoryId: params.get("categoryId") ?? undefined,
                  providerPartyId: params.get("providerPartyId") ?? undefined,
                  paidByKind:
                    params.get("paidByKind") === "party"
                      ? "party"
                      : params.get("paidByKind") === "local_operator"
                        ? "local_operator"
                        : undefined,
                  paidByPartyId: params.get("paidByPartyId") ?? undefined,
                  paidFrom: params.get("paidFrom") ?? undefined,
                  paidTo: params.get("paidTo") ?? undefined,
                  hasEvidence:
                    params.get("hasEvidence") === "true"
                      ? true
                      : params.get("hasEvidence") === "false"
                        ? false
                        : undefined,
                  cursor,
                  pageSize: MONEY_DIRECTORY_PAGE_SIZE,
                  voidedOnly: params.get("status") === "voided" || undefined,
                },
              },
            }),
          );
        case "checks":
          return readResult(
            await api.GET("/api/prepaid-checks", {
              signal,
              params: {
                query: {
                  includeActionContext: true,
                  workQueue: true,
                  ...query,
                  spaceId: params.get("spaceId") ?? undefined,
                  payerPartyId: params.get("payerPartyId") ?? undefined,
                  expectationId: params.get("expectationId") ?? undefined,
                  status: ["scheduled", "deposited", "returned", "voided", "replaced"].includes(
                    params.get("status") ?? "",
                  )
                    ? (params.get("status") as
                        "scheduled" | "deposited" | "returned" | "voided" | "replaced")
                    : undefined,
                  eligibility: ["eligible", "not_yet_eligible", "not_applicable"].includes(
                    params.get("eligibility") ?? "",
                  )
                    ? (params.get("eligibility") as
                        "eligible" | "not_yet_eligible" | "not_applicable")
                    : undefined,
                },
              },
            }),
          );
        case "reports": {
          const evidence = params.get("hasEvidence");
          const receiptLifecycle = params.get("receiptLifecycle");
          return readResult(
            await api.GET("/api/owner-rent-reports", {
              signal,
              params: {
                query: {
                  newestFirst: true,
                  ...query,
                  ownerPartyId: ownerId,
                  hasEvidence:
                    evidence === "true" ? true : evidence === "false" ? false : undefined,
                  receiptLifecycle:
                    receiptLifecycle === "active" || receiptLifecycle === "voided"
                      ? receiptLifecycle
                      : undefined,
                  status: ["pending", "verified", "rejected"].includes(params.get("status") ?? "")
                    ? (params.get("status") as "pending" | "verified" | "rejected")
                    : undefined,
                  receivedFrom: params.get("receivedFrom") ?? undefined,
                  receivedTo: params.get("receivedTo") ?? undefined,
                },
              },
            }),
          );
        }
        case "categories": {
          const categories = readResult(
            await api.GET("/api/expense-categories", {
              signal,
              params: { query: { includeArchived: true } },
            }),
          );
          return { items: categories, nextCursor: null };
        }
      }
    },
    enabled:
      !rentByProperty &&
      (!ownerId || tab === "reports" || !!propertyId) &&
      !(tab === "expenses" && leaseId),
  });
  const leaseRecord = useQuery({
    queryKey: scope.key("lease-record", leaseId ?? ""),
    enabled: tab === "rent" && Boolean(leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId! } },
        }),
      ),
  });
  const leaseRentTermIds = leaseRecord.data?.terms.map((term) => term.id) ?? [];
  const leaseCanSyncRent =
    Boolean(leaseRecord.data) &&
    ["executed", "ended", "terminated"].includes(leaseRecord.data!.status) &&
    leaseRentTermIds.length > 0;
  const leaseRentCoverage = useQuery({
    queryKey: scope.key("lease-rent-coverage", leaseId ?? "", leaseRentTermIds.join(",")),
    enabled: tab === "rent" && Boolean(leaseId) && leaseCanSyncRent,
    retry: false,
    queryFn: async ({ signal }) =>
      Promise.all(
        leaseRentTermIds.map(async (termId) => ({
          termId,
          ...readResult(
            await api.GET("/api/leases/{lease_id}/rent-coverage", {
              signal,
              params: { path: { lease_id: leaseId! }, query: { leaseTermId: termId } },
            }),
          ),
        })),
      ),
  });
  const showSynchronizeRent =
    Boolean(leaseId) &&
    (leaseRecord.isError ||
      leaseRentCoverage.isError ||
      (leaseCanSyncRent &&
        Boolean(
          leaseRentCoverage.data?.some(
            (term) => !term.hasPeriods || Boolean(term.firstUncoveredOn) || term.hasGaps,
          ),
        )));
  const kinds: Record<typeof tab, MoneyKind> = {
    rent: "expectation",
    expenses: "expense",
    checks: "check",
    reports: "report",
    categories: "category",
  };
  const actions: Record<typeof tab, string[]> = {
    rent: leaseId
      ? [
          ...(showSynchronizeRent ? ["finance.rent_expectation.synchronize"] : []),
          "finance.rent_receipt.create",
        ]
      : [],
    expenses: ["finance.expense.create"],
    checks: leaseId ? ["finance.prepaid_check.create"] : [],
    reports: ["owner_rent_report.create"],
    categories: ["finance.expense_category.create"],
  };
  const items = rentByProperty ? [] : (result.data?.items ?? []).map(record);

  const propertyIds = [
    ...new Set(
      items.flatMap((item) => {
        const id = item.propertyId ?? record(item.property).id ?? propertyId;
        return typeof id === "string" ? [id] : [];
      }),
    ),
  ].sort();
  const leaseIds = [
    ...new Set(
      items.flatMap((item) =>
        !item.propertyId &&
        !record(item.property).id &&
        !propertyId &&
        typeof item.leaseId === "string"
          ? [item.leaseId]
          : [],
      ),
    ),
  ].sort();
  const contexts = useQuery({
    queryKey: scope.key("money-property-contexts", propertyIds, leaseIds),
    enabled: tab !== "categories" && propertyIds.length + leaseIds.length > 0,
    queryFn: ({ signal }) => readMoneyPropertyContexts(propertyIds, leaseIds, signal),
  });
  const groups = new Map<string, Record<string, unknown>[]>();
  const payerIds = [
    ...new Set(
      items.flatMap((item) => {
        const payerId = tab === "checks" ? item.payerPartyId : item.paidByPartyId;
        return typeof payerId === "string" ? [payerId] : [];
      }),
    ),
  ].sort();
  const payers = useQuery({
    queryKey: scope.key("money-payer-names", payerIds),
    enabled: (tab === "expenses" || tab === "checks") && payerIds.length > 0,
    queryFn: ({ signal }) => partyNames(payerIds, signal),
  });
  for (const item of items) {
    const group =
      tab === "categories"
        ? "categories"
        : scalar(
            item.propertyId ??
              record(item.property).id ??
              propertyId ??
              contexts.data?.leaseProperties[scalar(item.leaseId)],
            "unassigned",
          );
    groups.set(group, [...(groups.get(group) ?? []), item]);
  }
  const groupName = ([id, records]: [string, Record<string, unknown>[]]) =>
    contexts.data?.propertyNames[id] ?? scalar(record(records[0]?.property).displayName);
  const orderedGroups =
    tab === "checks"
      ? []
      : [...groups].sort((left, right) => comparePropertyNames(groupName(left), groupName(right)));
  return (
    <section aria-label={`${tabLabels[tab]} records`}>
      <MoneyScope
        propertyScopeInFilters={
          tab === "expenses" || ((tab === "rent" || tab === "checks") && !leaseId)
        }
      />
      {tab === "expenses" && (
        <>
          <ExpenseFilters />
          <p className="record-detail-note">
            Each net expense includes all its recorded refunds. Reports subtract refunds received in
            the selected reporting period.
          </p>
        </>
      )}
      {tab === "checks" && <CheckFilters />}
      {tab === "reports" && <OwnerReportFilters />}
      {tab === "rent" &&
        (() => {
          const rentHasFilters = Boolean(
            dueBand ||
            rentSpaceId ||
            (!leaseId && propertyId) ||
            params.get("status") ||
            params.get("timeliness") ||
            params.get("dueFrom") ||
            params.get("dueTo"),
          );
          const clearRentFilters = () => {
            const next = new URLSearchParams(params);
            for (const key of [
              ...(!leaseId ? ["propertyId"] : []),
              "status",
              "timeliness",
              "dueFrom",
              "dueTo",
              "spaceId",
              "dueBand",
              "rentPage",
              "cursor",
            ])
              next.delete(key);
            setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
            setFilterReset((count) => count + 1);
          };
          const removeRentFilter = (key: string) => {
            const next = new URLSearchParams(params);
            next.delete(key);
            next.delete("rentPage");
            next.delete("cursor");
            setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
            setFilterReset((count) => count + 1);
          };
          const dueStatusControl = (
            <label>
              Due status
              <select
                name="dueBand"
                value={dueBand ?? ""}
                onChange={(event) => {
                  event.stopPropagation();
                  const next = new URLSearchParams(params);
                  if (event.target.value) {
                    next.set("dueBand", event.target.value);
                    if (next.has("timeliness")) {
                      next.delete("timeliness");
                      setTimelinessReset((count) => count + 1);
                    }
                    if (rentPaymentStatus === "paid" || showingVoidedRent) {
                      next.delete("status");
                      setStatusReset((count) => count + 1);
                    }
                  } else next.delete("dueBand");
                  next.delete("cursor");
                  next.delete("rentPage");
                  setParams(next, { replace: true, preventScrollReset: true });
                }}
              >
                <option value="">All rent periods</option>
                <option value="overdue">Overdue</option>
                <option value="today">Due today</option>
              </select>
            </label>
          );
          const rentChips: { key: string; label: string }[] = [];
          if (!leaseId && rentSpaceId) rentChips.push({ key: "spaceId", label: "Unit" });
          if (!leaseId && dueBand)
            rentChips.push({
              key: "dueBand",
              label: dueBand === "overdue" ? "Due: Overdue" : "Due: Today",
            });
          const statusParam = params.get("status");
          if (statusParam)
            rentChips.push({
              key: "status",
              label: `Status: ${rentPaymentStatuses.find((s) => s.value === statusParam)?.label ?? statusParam}`,
            });
          const timingParam = params.get("timeliness");
          if (timingParam)
            rentChips.push({
              key: "timeliness",
              label: `Timing: ${label(timingParam.replaceAll("_", " "))}`,
            });
          const dueFromParam = params.get("dueFrom");
          if (dueFromParam) rentChips.push({ key: "dueFrom", label: `Due from: ${dueFromParam}` });
          const dueToParam = params.get("dueTo");
          if (dueToParam) rentChips.push({ key: "dueTo", label: `Due to: ${dueToParam}` });
          return (
            <DynamicFilterForm
              className="money-directory-filters"
              onSubmit={(event) => {
                event.preventDefault();
                const data = new FormData(event.currentTarget);
                const next = new URLSearchParams(params);
                if (!leaseId) {
                  const nextProperty = data.get("propertyId");
                  const nextPropertyId = typeof nextProperty === "string" ? nextProperty : "";
                  if (nextPropertyId !== (propertyId ?? "")) next.delete("leaseId");
                }
                for (const key of [
                  ...(!leaseId ? ["propertyId"] : []),
                  "status",
                  "timeliness",
                  "dueBand",
                  "spaceId",
                  "dueFrom",
                  "dueTo",
                ]) {
                  const value = data.get(key);
                  if (typeof value === "string" && value) next.set(key, value);
                  else next.delete(key);
                }
                if (next.get("propertyId") !== params.get("propertyId")) next.delete("spaceId");
                if (["voided", "paid"].includes(next.get("status") ?? "")) next.delete("dueBand");
                if (data.get("status") === "voided") next.delete("timeliness");
                if (next.has("timeliness")) next.delete("dueBand");
                next.delete("rentPage");
                next.delete("cursor");
                setParams(next, { replace: true, preventScrollReset: true });
              }}
            >
              <FilterBarSheet
                title="Rent filters"
                activeCount={rentChips.length}
                onBeforeClose={filterError}
                onClear={clearRentFilters}
                showClear={rentHasFilters}
                primarySlot={
                  !leaseId ? (
                    <div className="ui-filter-reset-group" key={`rent-prop:${filterReset}`}>
                      <MoneyPropertySelect value={propertyId ?? ""} />
                    </div>
                  ) : (
                    dueStatusControl
                  )
                }
                activeChips={
                  rentChips.length > 0 ? (
                    <>
                      {rentChips.map((chip) => (
                        <FilterChip
                          key={chip.key}
                          label={chip.label}
                          onRemove={() => removeRentFilter(chip.key)}
                        />
                      ))}
                    </>
                  ) : undefined
                }
              >
                <div className="ui-filter-reset-group" key={`rent-filters:${filterReset}`}>
                  {!leaseId && (
                    <MoneySpaceFilter key={propertyId ?? "all"} enabled={Boolean(propertyId)} />
                  )}
                  {!leaseId && dueStatusControl}
                  <label>
                    Payment status
                    <select
                      key={statusReset}
                      name="status"
                      defaultValue={params.get("status") ?? ""}
                    >
                      <option value="">Any</option>
                      {rentPaymentStatuses.map(({ value, label }) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <MoneyMoreFilters
                    fields={["timeliness", "dueFrom", "dueTo"]}
                    open={rentMoreFiltersOpen}
                    onOpenChange={setRentMoreFiltersOpen}
                  >
                    <label>
                      Payment timing
                      <select
                        key={`${String(showingVoidedRent)}:${timelinessReset}`}
                        name="timeliness"
                        defaultValue={showingVoidedRent ? "" : (params.get("timeliness") ?? "")}
                        disabled={showingVoidedRent}
                      >
                        <option value="">Any</option>
                        {rentPaymentTimings.map((status) => (
                          <option key={status} value={status}>
                            {label(status.replaceAll("_", " "))}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Due from
                      <input
                        type="date"
                        name="dueFrom"
                        defaultValue={params.get("dueFrom") ?? ""}
                      />
                    </label>
                    <label>
                      Due to
                      <input type="date" name="dueTo" defaultValue={params.get("dueTo") ?? ""} />
                    </label>
                  </MoneyMoreFilters>
                </div>
              </FilterBarSheet>
              {rentHasFilters && (
                <div className="money-filter-actions ui-filter-inline-clear">
                  <button type="button" className="secondary-button" onClick={clearRentFilters}>
                    Clear filters
                  </button>
                </div>
              )}
            </DynamicFilterForm>
          );
        })()}
      {tab === "rent" && (
        <RentPaymentLookup
          key={`${propertyId ?? ""}:${leaseId ?? ""}`}
          propertyId={propertyId}
          leaseId={leaseId}
        />
      )}
      {tab === "expenses" && leaseId && (
        <p>
          Expenses belong to Properties. Remove the Lease filter and select the owning Property to
          read paid spending.
        </p>
      )}
      {tab === "categories" && <p>The Expense category catalog is shared across the workspace.</p>}
      {ownerId && tab !== "reports" && !propertyId && (
        <p>
          Select a related Property to view its whole-property records. Ownership does not establish
          amounts due to this owner.{" "}
          <Link to={`/owners/${ownerId}/money`}>Owner money context</Link>
        </p>
      )}
      {leaseId && <Link to={`/leases/${leaseId}`}>Lease and rent terms</Link>}
      <CommandLinks
        keys={actions[tab]}
        target={tab === "rent" || tab === "checks" ? leaseId : undefined}
        title="Money actions"
        asButtons
        collapsible={false}
      />
      {rentByProperty ? (
        <>
          {rentPropertyPage.isFetching && <p role="status">Loading properties…</p>}
          {rentPropertyPage.error && (
            <div role="alert">
              <p>{rentPropertyPage.error.message} Properties are unavailable.</p>
              <button
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.delete("cursor");
                  setParams(next);
                  void rentPropertyPage.refetch();
                }}
              >
                Restart
              </button>
            </div>
          )}
          {rentPropertyPage.data?.items.length === 0 && <p>No rent periods recorded.</p>}
          {(rentPropertyPage.data?.items ?? []).map((property) => (
            <PropertyRentGroup key={property.id} property={property} />
          ))}
        </>
      ) : (
        <>
          {result.isFetching && <p role="status">Loading money records…</p>}
          {result.error && (
            <div role="alert">
              <p>{result.error.message} Money information is unavailable.</p>
              <button
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.delete("cursor");
                  next.delete("checkPages");
                  if (cursor) setParams(next);
                  else void result.refetch();
                }}
              >
                Restart with these filters
              </button>
            </div>
          )}
          {result.data?.items.length === 0 && <p>No records match these filters.</p>}
        </>
      )}
      {tab === "checks" && (
        <>
          {contexts.error && (
            <p role="alert">
              Property names are unavailable.{" "}
              <button type="button" onClick={() => void contexts.refetch()}>
                Retry property names
              </button>
            </p>
          )}
          {payers.error && (
            <p role="alert">
              Payer names are unavailable.{" "}
              <button type="button" onClick={() => void payers.refetch()}>
                Retry payer names
              </button>
            </p>
          )}
          <ScheduledCheckQueue
            checks={items}
            propertyNames={contexts.data?.propertyNames}
            payerNames={payers.data}
            loadingProperty={contexts.isFetching && !contexts.data}
            loadingPayer={payers.isFetching && !payers.data}
          />
          {result.data?.nextCursor && <p>More scheduled check results are available.</p>}
        </>
      )}
      {tab === "rent" && leaseId && (
        <>
          <RentScheduleCheck leaseId={leaseId} />
          <LeaseRentCredit leaseId={leaseId} />
        </>
      )}
      {orderedGroups.map(([groupId, records]) => (
        <section
          key={groupId}
          className="money-property-group"
          aria-label={
            groupId === "categories"
              ? "Shared expense categories"
              : (contexts.data?.propertyNames[groupId] ??
                scalar(record(records[0]?.property).displayName, "Property records"))
          }
        >
          {!(tab === "rent" && leaseId) && (
            <header className="money-property-group-heading">
              <h3>
                {groupId === "categories" ? (
                  "Shared expense categories"
                ) : groupId === "unassigned" ? (
                  contexts.isFetching ? (
                    "Loading property…"
                  ) : (
                    "Property unavailable"
                  )
                ) : (
                  <Link to={`/properties/${groupId}/overview`}>
                    {contexts.data?.propertyNames[groupId] ??
                      scalar(
                        record(records[0]?.property).displayName,
                        contexts.isFetching ? "Loading property…" : "Property name unavailable",
                      )}
                  </Link>
                )}
              </h3>
              <span>
                {records.length} {records.length === 1 ? "record" : "records"}
              </span>
            </header>
          )}
          {contexts.error && tab !== "categories" && (
            <p role="status">
              Property names could not be loaded.{" "}
              <button type="button" onClick={() => void contexts.refetch()}>
                Retry property names
              </button>
            </p>
          )}
          {tab === "rent" ? (
            <RentGroupedLists
              records={records}
              groupId={groupId}
              partial={Boolean(cursor || result.data?.nextCursor)}
            />
          ) : (
            <MoneyPropertyPages
              key={`${tab}:${readParams.toString()}`}
              items={records}
              name={
                groupName([groupId, records]) ||
                (tab === "categories" ? "Expense categories" : "Property records")
              }
            >
              {(visibleRecords) => (
                <div className="money-record-list">
                  {visibleRecords.map((item) => {
                    const titleDate = scalar(
                      tab === "expenses" ? item.paidOn : tab === "reports" ? item.receivedOn : null,
                    );
                    const id = scalar(item.id),
                      status = scalar(
                        item.status ?? item.lifecycleStatus ?? item.settlementStatus,
                        tab === "categories"
                          ? item.archivedAt
                            ? "archived"
                            : "active"
                          : "recorded",
                      ),
                      date = scalar(item.dueOn ?? item.paidOn ?? item.receivedOn, "");
                    return (
                      <article key={id} className="money-record-card">
                        <header className="money-record-header">
                          <h4>
                            <Link to={moneyRecordUrl(kinds[tab], id)}>
                              {titleDate ? (
                                <>
                                  {tab === "reports" &&
                                    `${scalar(item.ownerDisplayNameSnapshot) || "Owner rent report"} · `}
                                  {tab === "expenses" &&
                                    `${scalar(item.payeeName) || "Expense"} · `}
                                  <time dateTime={titleDate}>{formatDate(titleDate)}</time>
                                </>
                              ) : (
                                scalar(
                                  item.displayName ??
                                    item.payeeName ??
                                    item.ownerDisplayNameSnapshot,
                                  {
                                    expenses: "Expense",
                                    checks: "Scheduled check",
                                    reports: "Owner rent report",
                                    categories: "Expense category",
                                  }[tab],
                                )
                              )}
                            </Link>
                          </h4>
                          <span className="money-record-status" data-status={status}>
                            {status
                              .replaceAll("_", " ")
                              .replace(/^./, (character) => character.toUpperCase())}
                          </span>
                        </header>
                        {date && !titleDate && (
                          <p className="money-record-date">
                            {tab === "expenses" ? "Paid" : "Received"}{" "}
                            <time dateTime={date}>{formatDate(date)}</time>
                          </p>
                        )}
                        {tab === "expenses" && Boolean(item.description) && (
                          <p className="record-narrative">{scalar(item.description)}</p>
                        )}
                        <MoneyFacts
                          value={
                            tab === "expenses"
                              ? {
                                  ...item,
                                  space: record(item.space).displayName ?? "Whole Property",
                                  category: record(item.category).displayName,
                                  paidBy:
                                    item.paidByKind === "party"
                                      ? (payers.data?.get(scalar(item.paidByPartyId)) ??
                                        (payers.error
                                          ? "Payer name unavailable"
                                          : "Loading payer…"))
                                      : "You",
                                  evidence:
                                    Array.isArray(item.activeEvidence) && item.activeEvidence.length
                                      ? `${item.activeEvidence.filter((entry) => record(entry).available === true).length} of ${item.activeEvidence.length} available`
                                      : "None attached",
                                }
                              : item
                          }
                          fields={[
                            ...(tab === "expenses"
                              ? ["space", "category", "paidBy", "evidence"]
                              : []),
                            "expectedAmountMinor",
                            "receivedAmountMinor",
                            "outstandingAmountMinor",
                            "amountMinor",
                            "amount",
                            "activeReceivedAmount",
                            "activeRefundedAmount",
                            "settlementStatus",
                            "timelinessStatus",
                            "receiptLifecycleStatus",
                            "financiallyEffective",
                            ...(tab === "expenses" ? ["netAmount"] : []),
                          ]}
                          labels={
                            tab === "expenses"
                              ? {
                                  amount: "Paid",
                                  activeRefundedAmount: "Refunded",
                                  netAmount: "Net expense",
                                }
                              : undefined
                          }
                        />
                      </article>
                    );
                  })}
                </div>
              )}
            </MoneyPropertyPages>
          )}
        </section>
      ))}
      <MoneyResultsPager
        cursor={cursor}
        nextCursor={rentByProperty ? rentPropertyPage.data?.nextCursor : result.data?.nextCursor}
        firstLabel={rentByProperty ? "First properties" : undefined}
        nextLabel={rentByProperty ? "Next properties" : undefined}
        onPage={(value) => {
          const next = new URLSearchParams(params);
          if (value) next.set("cursor", value);
          else next.delete("cursor");
          next.delete("rentPage");
          next.delete("checkPages");
          setParams(next);
        }}
      />
    </section>
  );
}

function MoneyScope({ propertyScopeInFilters }: { propertyScopeInFilters: boolean }) {
  const [params, setParams] = useSearchParams();
  const { scope } = useWorkspace();
  const ownerId = params.get("ownerId");
  const owner = useQuery({
    queryKey: scope.key("money-owner-name", ownerId),
    enabled: !!ownerId,
    queryFn: ({ signal }) => partyNames([ownerId!], signal),
  });
  return (
    <>
      {["propertyId", "leaseId", "ownerId"].map(
        (key) =>
          (key !== "propertyId" || !propertyScopeInFilters) &&
          params.get(key) && (
            <p key={key}>
              {key === "propertyId"
                ? "Showing this property’s records."
                : key === "leaseId"
                  ? "Showing this lease’s records."
                  : `Showing ${owner.data?.get(ownerId!) ?? "this owner"}’s records.`}{" "}
              <button
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.delete(key);
                  next.delete("cursor");
                  next.delete("depositPages");
                  next.delete("checkPages");
                  next.delete("sourceRevision");
                  next.delete("rentCursor");
                  next.delete("feeCursor");
                  setParams(next);
                }}
              >
                Remove {key.replace("Id", "")} filter
              </button>
            </p>
          ),
      )}
    </>
  );
}

import { DynamicFilterForm } from "../shared/dynamic-filter-form";
import { FileDownload } from "../shared/file-download";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks } from "./command";
import { readResult } from "./reads";
import { MoneyCommand } from "./money-command";
import { MoneyRecord, MoneyFacts, moneyRecordUrl, type MoneyKind } from "./money-records";
import { comparePropertyNames, rentPeriodLabel } from "./money-presentation";
import {
  MONEY_DIRECTORY_PAGE_SIZE,
  MoneyPropertyPages,
  readMoneyPropertyContexts,
  MoneyResultsPager,
} from "./money-property-pages";
import { MoneyReporting } from "./money-reporting";
import { MoneyLateFeesQueue } from "./late-fees";
import { ExpenseEvidenceArchive, ExpenseFilters } from "./expense-context";
import { DepositFilters, DepositEvidenceArchive } from "./deposit-context";
import { CheckFilters } from "./check-context";
import { MoneyPropertySelect } from "./money-named-filters";
import { OwnerReportFilters } from "./owner-report-context";
import { partyNames } from "../shared/party-names";
import { formatDate, formatUsd } from "../shared/presentation";
import { label } from "./fields";

const tabs = [
  "rent",
  "receipts",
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
  receipts: "Received rent",
  late_fees: "Late fees",
  expenses: "Expenses",
  deposits: "Deposits",
  checks: "Scheduled checks",
  reports: "Owner reports",
  categories: "Expense categories",
  reporting: "Reporting",
};
const rentPaymentStatuses = [
  { value: "paid", label: "Paid" },
  { value: "partial", label: "Partially paid" },
  { value: "unpaid", label: "Unpaid" },
  { value: "voided", label: "Voided" },
] as const;
const rentPaymentTimings = [
  "upcoming",
  "due",
  "late",
  "missed",
  "paid_on_time",
  "paid_late",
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
    return <MoneyRecord kind={kind} id={params.get("id")!} />;
  }
  if (params.get("file")) return <FileMetadata id={params.get("file")!} />;
  const tab = tabs.find((item) => item === params.get("tab")) ?? "rent";
  return (
    <section aria-label="Money workspace">
      <h2>Money</h2>
      {params.get("propertyId") ? (
        <MoneyPropertyContext id={params.get("propertyId")!} />
      ) : params.get("leaseId") ? (
        <MoneyLeasePropertyContext leaseId={params.get("leaseId")!} />
      ) : null}
      <p>
        Recorded payments, paid expenses and held deposits are separate records. Scheduled checks
        and pending owner reports are not received income.
      </p>
      <nav className="page-tabs" aria-label="Money views">
        {tabs.map((item) => {
          const next = new URLSearchParams();
          for (const shared of ["propertyId", "ownerId", "leaseId"]) {
            const value = params.get(shared);
            if (value) next.set(shared, value);
          }
          next.set("tab", item);
          return (
            <Link key={item} to={`/money?${next}`} aria-current={tab === item ? "page" : undefined}>
              {tabLabels[item]}
            </Link>
          );
        })}
      </nav>
      {tab === "reporting" ? (
        <MoneyReporting />
      ) : tab === "late_fees" ? (
        <MoneyLateFeesQueue />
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

function MoneyDirectory({
  tab,
}: {
  tab: Exclude<(typeof tabs)[number], "reporting" | "late_fees">;
}) {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const leaseId = params.get("leaseId") ?? undefined,
    propertyId = params.get("propertyId") ?? undefined;
  const ownerId = params.get("ownerId") ?? undefined;
  const cursor = params.get("cursor") ?? undefined;
  const rentPaymentStatus = rentPaymentStatuses.find(
    ({ value }) => value === params.get("status"),
  )?.value;
  const showingVoidedRent = rentPaymentStatus === "voided";
  const result = useQuery({
    queryKey: scope.key("money-directory", tab, params.toString()),
    retry: false,
    queryFn: async ({
      signal,
    }): Promise<{ items: readonly unknown[]; nextCursor?: string | null }> => {
      const query = { leaseId, propertyId, cursor, pageSize: MONEY_DIRECTORY_PAGE_SIZE };
      switch (tab) {
        case "rent":
          return readResult(
            await api.GET("/api/rent-expectations", {
              signal,
              params: {
                query: {
                  newestFirst: true,
                  ...query,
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
        case "receipts":
          return readResult(
            await api.GET("/api/rent-receipts", {
              signal,
              params: {
                query: {
                  newestFirst: true,
                  ...query,
                  voidedOnly: params.get("status") === "voided" || undefined,
                  receivedFrom: params.get("receivedFrom") ?? undefined,
                  receivedTo: params.get("receivedTo") ?? undefined,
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
                  newestFirst: true,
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
        case "reports":
          return readResult(
            await api.GET("/api/owner-rent-reports", {
              signal,
              params: {
                query: {
                  newestFirst: true,
                  ...query,
                  ownerPartyId: ownerId,
                  status: ["pending", "verified", "rejected"].includes(params.get("status") ?? "")
                    ? (params.get("status") as "pending" | "verified" | "rejected")
                    : undefined,
                  receivedFrom: params.get("receivedFrom") ?? undefined,
                  receivedTo: params.get("receivedTo") ?? undefined,
                },
              },
            }),
          );
        case "deposits":
          return readResult(
            await api.GET("/api/security-deposits", {
              signal,
              params: {
                query: {
                  ...query,
                  spaceId: params.get("spaceId") ?? undefined,
                  settlementStatus:
                    (params.get("settlementStatus") as
                      "draft" | "approved" | "completed" | undefined) ?? undefined,
                  deadlineState:
                    (params.get("deadlineState") as
                      "due" | "due_today" | "overdue" | "complete" | undefined) ?? undefined,
                  unresolvedBalance: params.has("unresolvedBalance")
                    ? params.get("unresolvedBalance") === "true"
                    : undefined,
                },
              },
            }),
          );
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
      (!ownerId || tab === "reports" || !!propertyId) &&
      !(tab === "receipts" && propertyId && !leaseId) &&
      !(tab === "expenses" && leaseId),
  });
  const kinds: Record<typeof tab, MoneyKind> = {
    rent: "expectation",
    receipts: "receipt",
    expenses: "expense",
    checks: "check",
    reports: "report",
    deposits: "deposit",
    categories: "category",
  };
  const actions: Record<typeof tab, string[]> = {
    rent: leaseId
      ? [
          "finance.rent_expectation.synchronize",
          "finance.rent_receipt.create",
          "finance.prepaid_check.create",
        ]
      : [],
    receipts: leaseId ? ["finance.rent_receipt.create"] : [],
    expenses: ["finance.expense.create"],
    checks: leaseId ? ["finance.prepaid_check.create"] : [],
    reports: ["owner_rent_report.create"],
    deposits: ["finance.deposit_account.create"],
    categories: ["finance.expense_category.create"],
  };
  const items = (result.data?.items ?? []).map(record);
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
      items.flatMap((item) => (typeof item.paidByPartyId === "string" ? [item.paidByPartyId] : [])),
    ),
  ].sort();
  const payers = useQuery({
    queryKey: scope.key("expense-payer-names", payerIds),
    enabled: tab === "expenses" && payerIds.length > 0,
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
  const orderedGroups = [...groups].sort((left, right) =>
    comparePropertyNames(groupName(left), groupName(right)),
  );
  return (
    <section aria-label={`${tabLabels[tab]} records`}>
      <MoneyScope />
      {tab === "expenses" && <ExpenseFilters />}
      {tab === "deposits" && <DepositFilters />}
      {tab === "checks" && <CheckFilters />}
      {tab === "reports" && <OwnerReportFilters />}
      {tab === "receipts" && (
        <DynamicFilterForm
          className="money-directory-filters"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const next = new URLSearchParams(params);
            for (const key of ["status", "receivedFrom", "receivedTo"]) {
              const value = data.get(key);
              if (typeof value === "string" && value) next.set(key, value);
              else next.delete(key);
            }
            next.delete("cursor");
            setParams(next, { replace: true, preventScrollReset: true });
          }}
        >
          <label>
            Payment status
            <select name="status" defaultValue={params.get("status") === "voided" ? "voided" : ""}>
              <option value="">Recorded</option>
              <option value="voided">Voided</option>
            </select>
          </label>
          <label>
            Received from
            <input
              type="date"
              name="receivedFrom"
              defaultValue={params.get("receivedFrom") ?? ""}
            />
          </label>
          <label>
            Received to
            <input type="date" name="receivedTo" defaultValue={params.get("receivedTo") ?? ""} />
          </label>
        </DynamicFilterForm>
      )}
      {tab === "rent" && (
        <DynamicFilterForm
          key={`rent-filters:${propertyId ?? ""}`}
          className="money-directory-filters"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const next = new URLSearchParams(params);
            const nextProperty = data.get("propertyId");
            const nextPropertyId = typeof nextProperty === "string" ? nextProperty : "";
            if (nextPropertyId !== (propertyId ?? "")) next.delete("leaseId");
            for (const key of ["propertyId", "status", "timeliness", "dueFrom", "dueTo"]) {
              const value = data.get(key);
              if (typeof value === "string" && value) next.set(key, value);
              else next.delete(key);
            }
            if (data.get("status") === "voided") next.delete("timeliness");
            next.delete("cursor");
            setParams(next, { replace: true, preventScrollReset: true });
          }}
        >
          <MoneyPropertySelect value={propertyId ?? ""} />
          <label>
            Payment status
            <select name="status" defaultValue={params.get("status") ?? ""}>
              <option value="">Any</option>
              {rentPaymentStatuses.map(({ value, label }) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Payment timing
            <select
              key={String(showingVoidedRent)}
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
            <input type="date" name="dueFrom" defaultValue={params.get("dueFrom") ?? ""} />
          </label>
          <label>
            Due to
            <input type="date" name="dueTo" defaultValue={params.get("dueTo") ?? ""} />
          </label>
        </DynamicFilterForm>
      )}
      {tab === "receipts" && propertyId && !leaseId && (
        <p>
          Select a Lease for its receipt ledger, or use Reporting with an explicit period for
          Property receipt sources.
        </p>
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
      {(tab === "rent" || tab === "checks") && !leaseId && (
        <p>
          Open a Lease from <Link to="/leasing">Leasing</Link> to review its schedule and record
          payments or checks.
        </p>
      )}
      <CommandLinks
        keys={actions[tab]}
        target={tab === "rent" || tab === "receipts" || tab === "checks" ? leaseId : undefined}
        title="Money actions"
        asButtons
        collapsible={false}
      />
      {result.isFetching && <p role="status">Loading money records…</p>}
      {result.error && (
        <div role="alert">
          <p>{result.error.message} Money information is unavailable.</p>
          <button
            onClick={() => {
              const next = new URLSearchParams(params);
              next.delete("cursor");
              setParams(next);
              void result.refetch();
            }}
          >
            Restart with these filters
          </button>
        </div>
      )}
      {result.data?.items.length === 0 && <p>No records match these filters.</p>}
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
          {contexts.error && tab !== "categories" && (
            <p role="status">
              Property names could not be loaded.{" "}
              <button type="button" onClick={() => void contexts.refetch()}>
                Retry property names
              </button>
            </p>
          )}
          <MoneyPropertyPages
            key={`${tab}:${params.toString()}`}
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
                    tab === "checks"
                      ? item.checkDatedOn
                      : tab === "expenses"
                        ? item.paidOn
                        : tab === "receipts" || tab === "reports"
                          ? item.receivedOn
                          : null,
                  );
                  const depositTitle =
                    tab === "deposits" && typeof item.agreedAmount === "string"
                      ? `${formatUsd(item.agreedAmount)} agreed deposit`
                      : undefined;
                  const rentPeriodTitle =
                    tab === "rent" &&
                    typeof item.periodStartsOn === "string" &&
                    typeof item.periodEndsOn === "string"
                      ? rentPeriodLabel({
                          periodStartsOn: item.periodStartsOn,
                          periodEndsOn: item.periodEndsOn,
                        })
                      : undefined;
                  const id = scalar(item.id),
                    status = scalar(
                      tab === "rent"
                        ? item.lifecycleStatus === "voided"
                          ? "voided"
                          : item.settlementStatus
                        : (item.status ??
                            item.lifecycleStatus ??
                            item.settlementStatus ??
                            (tab === "receipts" && item.voidedAt ? "voided" : undefined)),
                      tab === "categories" ? (item.archivedAt ? "archived" : "active") : "recorded",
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
                                {tab === "expenses" && `${scalar(item.payeeName) || "Expense"} · `}
                                <time dateTime={titleDate}>{formatDate(titleDate)}</time>
                              </>
                            ) : (
                              scalar(
                                rentPeriodTitle ??
                                  depositTitle ??
                                  item.displayName ??
                                  item.payeeName ??
                                  item.ownerDisplayNameSnapshot,
                                {
                                  rent: "Rent due",
                                  receipts: "Rent received",
                                  expenses: "Expense",
                                  checks: "Scheduled check",
                                  reports: "Owner rent report",
                                  deposits: "Security deposit",
                                  categories: "Expense category",
                                }[tab],
                              )
                            )}
                          </Link>
                        </h4>
                        <span className="money-record-status" data-status={status}>
                          {(tab === "rent"
                            ? rentPaymentStatuses.find(({ value }) => value === status)?.label
                            : undefined) ??
                            status
                              .replaceAll("_", " ")
                              .replace(/^./, (character) => character.toUpperCase())}
                        </span>
                      </header>
                      {date && !titleDate && (
                        <p className="money-record-date">
                          {tab === "rent" ? "Due" : tab === "expenses" ? "Paid" : "Received"}{" "}
                          <time dateTime={date}>{formatDate(date)}</time>
                        </p>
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
                                      (payers.error ? "Payer name unavailable" : "Loading payer…"))
                                    : "You",
                                evidence: Array.isArray(item.activeEvidence)
                                  ? item.activeEvidence.length
                                  : 0,
                              }
                            : item
                        }
                        labels={
                          tab === "rent"
                            ? {
                                expectedAmountMinor: "Expected",
                                receivedAmountMinor: "Money received",
                                outstandingAmountMinor: "Still due",
                                timelinessStatus: "Payment timing",
                              }
                            : undefined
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
                          ...(tab === "rent" ? [] : ["settlementStatus"]),
                          "timelinessStatus",
                          "receiptLifecycleStatus",
                          "financiallyEffective",
                          ...(tab === "checks" ? ["depositEligibility", "reminderStatus"] : []),
                          ...(tab === "expenses" ? ["activeRefundedAmount", "netAmount"] : []),
                        ]}
                      />
                    </article>
                  );
                })}
              </div>
            )}
          </MoneyPropertyPages>
        </section>
      ))}
      <MoneyResultsPager
        cursor={cursor}
        nextCursor={result.data?.nextCursor}
        onPage={(value) => {
          const next = new URLSearchParams(params);
          if (value) next.set("cursor", value);
          else next.delete("cursor");
          setParams(next);
        }}
      />
    </section>
  );
}

export function MoneyScope() {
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
                  next.delete("sourceRevision");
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

import { leaseLastCoveredOn } from "../shared/lease-dates";
import { choicePages } from "./choice-pages";
import { useEffect, useId, useState } from "react";
import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { cents, MoneyFacts } from "./money-presentation";
import { ReceiptAllocationContext, receiptBalance } from "./rent-context";
import { formatDate, formatUsd } from "../shared/presentation";
import { leaseStatusLabel } from "../shared/leasing-status";
import { label } from "./fields";
import { MoneyMoreFilters } from "./money-more-filters";
import { MoneyPropertySelect } from "./money-named-filters";

export function ownerVerificationProblem(
  values: Record<string, unknown>,
  report: Record<string, unknown>,
  mode?: string,
  eligibleReceiptIds?: string[],
) {
  if (report.status !== "pending") return "Only a pending report can be verified.";
  if (Number(report.evidenceCount) < 1) return "Attach evidence to verify this report.";
  if (mode === "existing") {
    if (eligibleReceiptIds && eligibleReceiptIds.length === 0)
      return "No eligible existing receipt matches this report's lease, date, USD amount, owner, payment method, and reference.";
    const selectedId = scalar(values.existingReceiptId);
    if (!selectedId || (eligibleReceiptIds && !eligibleReceiptIds.includes(selectedId)))
      return "Select an eligible existing receipt to link.";
  }
  if (
    mode === "create" &&
    receiptBalance({ ...values, amountMinor: report.amountMinor }).remaining !== 0n
  )
    return "Allocate exactly the reported USD amount before creating its receipt.";
  return undefined;
}

export function OwnerReportContext({
  values,
  report,
  locked,
  onChange,
  mode,
  editableOwner,
}: {
  values: Record<string, unknown>;
  report: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
  mode?: string;
  editableOwner: boolean;
}) {
  const { scope } = useWorkspace();
  const leaseId = scalar(values.leaseId ?? report.leaseId, "");
  const context = useQuery({
    queryKey: scope.key("owner-report-property", leaseId),
    enabled: editableOwner && !!leaseId,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      );
      const space = readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: lease.spaceId } },
        }),
      );
      return readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: space.propertyId } },
        }),
      );
    },
  });
  const received = scalar(values.receivedOn ?? report.receivedOn, "");
  const ownerId = scalar(values.ownerPartyId ?? report.ownerPartyId, "");
  const party = useQuery({
    queryKey: scope.key("owner-report-selected-party", ownerId),
    enabled: editableOwner && !!ownerId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: ownerId } },
        }),
      ),
  });
  const eligible =
    context.data?.ownerships.filter(
      (owner) =>
        owner.ownerKind === "client_owner" &&
        owner.startsOn <= received &&
        (!owner.endsOn || received < owner.endsOn),
    ) ?? [];
  const soleEligiblePartyId =
    editableOwner && !ownerId && eligible.length === 1 ? eligible[0].partyId : null;
  useEffect(() => {
    if (soleEligiblePartyId && !locked) {
      onChange({ ...values, ownerPartyId: soleEligiblePartyId });
    }
  }, [soleEligiblePartyId, locked, values, onChange]);
  const problem =
    mode && Number(report.evidenceCount) >= 1
      ? ownerVerificationProblem(values, report, mode)
      : undefined;
  return (
    <section aria-label="Owner report review">
      {context.isLoading && <p role="status">Loading ownership details…</p>}
      {editableOwner && context.error && <p role="alert">Ownership details are unavailable.</p>}
      {editableOwner && context.data && (
        <>
          <p>
            {context.data.displayName}
            {received && ` · Payment received ${formatDate(received)}`}
          </p>
          {eligible.map((owner) => {
            const isSelected = owner.partyId === ownerId;
            return (
              <p key={owner.id}>
                {owner.party?.displayName ?? "Owner name unavailable"} ·{" "}
                {formatDate(owner.startsOn)} to{" "}
                {owner.endsOn ? formatDate(owner.endsOn) : "current"}
                {owner.party?.archivedAt && " · Archived identity — historical selection only"}{" "}
                {editableOwner && (
                  <button
                    type="button"
                    disabled={locked || isSelected}
                    onClick={() => onChange({ ...values, ownerPartyId: owner.partyId })}
                  >
                    {isSelected
                      ? "Selected"
                      : `Use owner ${owner.party?.displayName ?? owner.partyId}`}
                  </button>
                )}
              </p>
            );
          })}
          {received && (
            <p>Choose the person or business that owned the property on the payment date.</p>
          )}
        </>
      )}
      {editableOwner && party.data && (
        <p>
          Selected owner: {party.data.displayName}
          {party.data.archivedAt && " · Archived"}
        </p>
      )}
      {editableOwner && party.error && <p role="alert">Selected owner details are unavailable.</p>}
      {Object.keys(report).length > 0 && (
        <MoneyFacts
          value={report}
          fields={[
            "ownerDisplayNameSnapshot",
            "currentOwnerState",
            "receivedOn",
            "reportedAtUtc",
            "amountMinor",
            "paymentMethodKind",
            "paymentMethodLabel",
            "maskedReference",
            "evidenceCount",
            "receiptLifecycleStatus",
            "financiallyEffective",
          ]}
          labels={{ reportedAtUtc: "Recorded" }}
        />
      )}
      {mode === "create" && (
        <ReceiptAllocationContext values={{ ...values, amountMinor: report.amountMinor }} />
      )}
      {problem && <p role="alert">{problem}</p>}
      {!!report.replacesReportId && (
        <p>
          Replacement of{" "}
          <Link to={`/money?record=report&id=${scalar(report.replacesReportId)}`}>
            prior report
          </Link>
          . If the prior report had a verified receipt, link the replacement receipt when verifying
          this report.
        </p>
      )}
      {report.priorReceiptLifecycleStatus === "active" && (
        <p role="alert">
          The prior verified receipt is still active. Void it through Finance before verifying this
          replacement report.
        </p>
      )}
      {!!report.id && (
        <Link to={`/money?record=report&id=${scalar(report.id)}`}>
          Review report and retained evidence
        </Link>
      )}
    </section>
  );
}

export function OwnerReportFilters() {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const [resetCount, setResetCount] = useState(0);
  const evidenceId = useId();
  const receiptId = useId();
  const ownerFieldId = useId();
  const propertyId = params.get("propertyId") ?? "";
  const selectedOwnerId = params.get("ownerId") ?? "";
  const owners = useInfiniteQuery({
    queryKey: scope.key("owner-report-filter-owners"),
    retry: false,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/operator/owners", {
          signal,
          params: {
            query: { archiveState: "all", relationshipScope: "all", limit: 50, cursor: pageParam },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const ownerOptions = owners.data?.pages.flatMap((page) => page.items) ?? [];
  const filterKeys = [
    "propertyId",
    "ownerId",
    "status",
    "receivedFrom",
    "receivedTo",
    "hasEvidence",
    "receiptLifecycle",
  ];
  const hasActiveFilters = filterKeys.some((key) => Boolean(params.get(key)));
  const clearFilters = () => {
    const next = new URLSearchParams(params);
    for (const key of [...filterKeys, "cursor"]) next.delete(key);
    setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
    setResetCount((count) => count + 1);
  };
  const removeFilter = (key: string) => {
    const next = new URLSearchParams(params);
    next.delete(key);
    next.delete("cursor");
    setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
    setResetCount((count) => count + 1);
  };
  const chips: { key: string; label: string }[] = [];
  if (selectedOwnerId) {
    const matched = ownerOptions.find((item) => item.partyId === selectedOwnerId);
    chips.push({ key: "ownerId", label: `Owner: ${matched?.displayName ?? "Selected"}` });
  }
  const statusParam = params.get("status");
  if (statusParam) chips.push({ key: "status", label: `Status: ${label(statusParam)}` });
  const receivedFrom = params.get("receivedFrom");
  if (receivedFrom) chips.push({ key: "receivedFrom", label: `Received from: ${receivedFrom}` });
  const receivedTo = params.get("receivedTo");
  if (receivedTo) chips.push({ key: "receivedTo", label: `Received to: ${receivedTo}` });
  const hasEvidence = params.get("hasEvidence");
  if (hasEvidence)
    chips.push({
      key: "hasEvidence",
      label: hasEvidence === "true" ? "Has evidence" : "No evidence",
    });
  const receiptLifecycle = params.get("receiptLifecycle");
  if (receiptLifecycle)
    chips.push({
      key: "receiptLifecycle",
      label: receiptLifecycle === "active" ? "Active receipt" : "Voided receipt",
    });
  return (
    <DynamicFilterForm
      className="money-directory-filters"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget),
          next = new URLSearchParams(params);
        for (const key of filterKeys) {
          const value = data.get(key);
          if (typeof value === "string" && value) next.set(key, value);
          else next.delete(key);
        }
        next.delete("cursor");
        setParams(next, { replace: true, preventScrollReset: true });
      }}
    >
      <FilterBarSheet
        title="Owner report filters"
        activeCount={chips.length}
        onBeforeClose={filterError}
        onClear={clearFilters}
        showClear={hasActiveFilters}
        primarySlot={
          <MoneyPropertySelect
            value={propertyId}
            loadAll
            onSelect={(value) => {
              const next = new URLSearchParams(params);
              next.delete("cursor");
              if (value) next.set("propertyId", value);
              else next.delete("propertyId");
              setParams(next, { replace: true, preventScrollReset: true });
            }}
          />
        }
        activeChips={
          chips.length > 0 ? (
            <>
              {chips.map((chip) => (
                <FilterChip
                  key={chip.key}
                  label={chip.label}
                  onRemove={() => removeFilter(chip.key)}
                />
              ))}
            </>
          ) : undefined
        }
      >
        <div className="ui-filter-reset-group" key={`owner-report-filters:${resetCount}`}>
          <div>
            <label htmlFor={ownerFieldId}>
              Owner
              <select
                id={ownerFieldId}
                name="ownerId"
                aria-busy={owners.isFetching}
                value={selectedOwnerId}
                onChange={(event) => {
                  event.stopPropagation();
                  const next = new URLSearchParams(params);
                  next.delete("cursor");
                  if (event.target.value) next.set("ownerId", event.target.value);
                  else next.delete("ownerId");
                  setParams(next, { replace: true, preventScrollReset: true });
                }}
              >
                <option value="">All owners</option>
                {selectedOwnerId &&
                  !ownerOptions.some((item) => item.partyId === selectedOwnerId) && (
                    <option value={selectedOwnerId}>Selected owner</option>
                  )}
                {ownerOptions.map((item) => (
                  <option key={item.partyId} value={item.partyId}>
                    {item.displayName}
                    {item.archived ? " · Archived" : ""}
                  </option>
                ))}
              </select>
            </label>
            {owners.hasNextPage && (
              <button
                type="button"
                disabled={owners.isFetchingNextPage}
                onClick={() => void owners.fetchNextPage()}
              >
                Load more owners
              </button>
            )}
            {owners.isError && (
              <p role="alert">
                {owners.isFetchNextPageError
                  ? "Some owner choices could not be loaded."
                  : "Owner choices are unavailable."}{" "}
                <button
                  type="button"
                  onClick={() =>
                    void (owners.isFetchNextPageError ? owners.fetchNextPage() : owners.refetch())
                  }
                >
                  Retry loading owners
                </button>
              </p>
            )}
          </div>
          <label>
            Report status
            <select name="status" defaultValue={params.get("status") ?? ""}>
              <option value="">Any</option>
              {[
                { value: "pending", label: "Pending" },
                { value: "verified", label: "Verified" },
                { value: "rejected", label: "Rejected" },
              ].map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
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
          <MoneyMoreFilters fields={["hasEvidence", "receiptLifecycle"]}>
            <div>
              <label htmlFor={evidenceId}>Supporting evidence</label>
              <select
                id={evidenceId}
                name="hasEvidence"
                defaultValue={params.get("hasEvidence") ?? ""}
              >
                <option value="">Any</option>
                <option value="true">Has evidence</option>
                <option value="false">No evidence</option>
              </select>
            </div>
            <div>
              <label htmlFor={receiptId}>Linked receipt</label>
              <select
                id={receiptId}
                name="receiptLifecycle"
                defaultValue={params.get("receiptLifecycle") ?? ""}
              >
                <option value="">Any</option>
                <option value="active">Active receipt</option>
                <option value="voided">Voided receipt</option>
              </select>
            </div>
          </MoneyMoreFilters>
        </div>
      </FilterBarSheet>
      {hasActiveFilters && (
        <button
          type="button"
          className="secondary-button ui-filter-inline-clear"
          onClick={clearFilters}
        >
          Clear filters
        </button>
      )}
    </DynamicFilterForm>
  );
}

export function OwnerReportDetailContext({ report }: { report: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const propertyId = scalar(report.propertyId, "");
  const spaceId = scalar(report.spaceId, "");
  const leaseId = scalar(report.leaseId, "");
  const receivedOn = scalar(report.receivedOn, "");
  const allocations = Array.isArray(report.receiptAllocations)
    ? report.receiptAllocations.map(record)
    : [];

  const property = useQuery({
    queryKey: scope.key("owner-report-detail-property", propertyId),
    enabled: !!propertyId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });

  const lease = useQuery({
    queryKey: scope.key("owner-report-detail-lease", leaseId),
    enabled: !!leaseId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });

  const expectations = useQuery({
    queryKey: scope.key("owner-report-detail-expectations", leaseId),
    enabled: !!leaseId && allocations.length === 0,
    retry: false,
    queryFn: async ({ signal }) =>
      choicePages(async (cursor) =>
        readResult(
          await api.GET("/api/rent-expectations", {
            signal,
            params: { query: { cursor, leaseId, pageSize: 50 } },
          }),
        ),
      ),
  });

  const matchedSpace = property.data?.spaces.find((space) => space.id === spaceId);
  const terms = lease.data?.terms ?? [];
  const activeTerm = receivedOn
    ? terms.find(
        (term) => term.effectiveOn <= receivedOn && (!term.endsOn || receivedOn < term.endsOn),
      )
    : terms[terms.length - 1];

  const expectationItems = expectations.data?.items ?? [];
  const matchingExpectation = receivedOn
    ? expectationItems.find(
        (exp) =>
          exp.lifecycleStatus === "active" &&
          exp.periodStartsOn <= receivedOn &&
          receivedOn <= exp.periodEndsOn,
      )
    : undefined;

  if (!propertyId && !leaseId) return null;

  return (
    <section className="record-detail-panel" aria-label="Property, lease, and rent">
      <dl className="ui-facts">
        {propertyId && (
          <div>
            <dt>Property</dt>
            <dd>
              {property.data ? (
                <>
                  <Link to={`/properties/${propertyId}/overview`}>{property.data.displayName}</Link>
                  {matchedSpace &&
                    (property.data.spaces.length > 1 ||
                      matchedSpace.displayName !== property.data.displayName) && (
                      <> · {matchedSpace.displayName}</>
                    )}
                </>
              ) : property.error ? (
                <Link to={`/properties/${propertyId}/overview`}>View property</Link>
              ) : (
                "Loading property…"
              )}
            </dd>
          </div>
        )}
        {leaseId && (
          <div>
            <dt>Lease</dt>
            <dd>
              {lease.data ? (
                <>
                  <Link to={`/leases/${leaseId}`}>
                    {formatDate(lease.data.contractStartsOn)} –{" "}
                    {lease.data.contractEndsOn
                      ? formatDate(leaseLastCoveredOn(lease.data.contractEndsOn)!)
                      : "Month-to-month"}
                  </Link>{" "}
                  <span className="record-pill">{leaseStatusLabel(lease.data.status)}</span>
                </>
              ) : lease.error ? (
                <Link to={`/leases/${leaseId}`}>View lease</Link>
              ) : (
                "Loading lease…"
              )}
            </dd>
          </div>
        )}
        {leaseId && (
          <div>
            <dt>Rent</dt>
            <dd>
              {activeTerm ? (
                <>
                  <strong>
                    {formatUsd(cents(activeTerm.baseRentMinor))} /{" "}
                    {activeTerm.paymentFrequency === "weekly" ? "week" : "month"}
                  </strong>
                  {" · "}
                </>
              ) : null}
              {allocations.length > 0 ? (
                allocations.map((allocation, index) => (
                  <span key={scalar(allocation.expectationId) || index}>
                    {index > 0 && ", "}
                    <Link to={`/money?record=expectation&id=${scalar(allocation.expectationId)}`}>
                      {formatDate(scalar(allocation.expectationPeriodStartsOn))} –{" "}
                      {formatDate(scalar(allocation.expectationPeriodEndsOn))}
                    </Link>
                    {typeof allocation.allocatedAmountMinor === "number" &&
                      ` (${formatUsd(cents(allocation.allocatedAmountMinor))} applied)`}
                  </span>
                ))
              ) : matchingExpectation ? (
                <>
                  <Link to={`/money?record=expectation&id=${matchingExpectation.id}`}>
                    {formatDate(matchingExpectation.periodStartsOn)} –{" "}
                    {formatDate(matchingExpectation.periodEndsOn)}
                  </Link>{" "}
                  (Due {formatDate(matchingExpectation.dueOn)} ·{" "}
                  {formatUsd(cents(matchingExpectation.expectedAmountMinor))}
                  {matchingExpectation.settlementStatus
                    ? ` · ${label(matchingExpectation.settlementStatus)}`
                    : ""}
                  )
                </>
              ) : expectations.isPending ? (
                "Loading rent schedule…"
              ) : (
                <>
                  {" "}
                  {expectations.error
                    ? "Schedule unavailable."
                    : "No rent period matches this date."}{" "}
                  <Link to={`/money?tab=rent&leaseId=${leaseId}`}>View rent ledger</Link>
                </>
              )}
              {(allocations.length > 0 || matchingExpectation) && (
                <>
                  {" · "}
                  <Link to={`/money?tab=rent&leaseId=${leaseId}`}>View rent ledger</Link>
                </>
              )}
            </dd>
          </div>
        )}
      </dl>
    </section>
  );
}

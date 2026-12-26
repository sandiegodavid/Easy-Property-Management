import { choicePages } from "./choice-pages";
import { LeaseRentCredit, RentScheduleCheck } from "./rent-readiness";
import { LeaseRentStatement } from "./rent-print";
import { useCallback, useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { RenewalDepositCarryOver } from "./deposit-fin013-panels";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { formatUsd } from "../shared/presentation";
import { Fields, label } from "./fields";
import { formatHomeTime } from "../shared/home-time";
import { leaseStatusLabel } from "../shared/leasing-status";
import { partyNames } from "../shared/party-names";
import { participantRoleLabel, sortLeaseParticipants } from "../shared/lease-participants";
import { useLocation, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { workflows, record, scalar } from "@epm/contracts/workflows";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, CommandLoader, workflowUrl } from "./command";
import { useSaveCompletion } from "./saved-command";
import { fetchOptionalLeaseDeposit, History, readResult } from "./reads";
import { InspectionWork } from "./inspection-work";
import { InspectionList, useLeaseInspectionReports } from "./inspections";
import { ReadableFacts } from "./readable-facts";
import { LeaseDocuments } from "./lease-documents";
import { LeaseLateFeesSection } from "./late-fees";
import { cents, MoneyFacts } from "./money-presentation";
import { useWorkflowRecovery } from "./use-workflow-recovery";
import {
  LeaseFields,
  endOfTermLabels,
  leasePolicyKeys,
  leasePolicyFacts,
  leaseTermClauseKeys,
  prorationLabels,
  LeaseLifecycleFields,
  LeaseNamePicker,
  LeaseParticipantFields,
} from "./lease-fields";
import { LeaseRenewalDecisionFields, LeaseRenewalFields } from "./lease-renewal-fields";
import {
  LeaseTerminationAcceptFields,
  LeaseTerminationCompleteFields,
  LeaseTerminationCreateFields,
  LeaseTerminationProposalFields,
  LeaseTerminationTransitionFields,
} from "./lease-termination-fields";
import { usePropertyRecord } from "../shared/use-property-record";

type Lease = components["schemas"]["LeaseResponse"];
export function LeasingWorkspace() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"));
  if (definition) return <LeaseCommand key={params.toString()} />;
  if (!id && params.get("inspectionWork") === "yes") {
    return (
      <InspectionWork
        expanded
        propertyId={params.get("propertyId") ?? undefined}
        spaceId={params.get("spaceId") ?? undefined}
      />
    );
  }
  return id ? <LeaseRecord id={id} /> : <LeaseDirectory />;
}

function LeaseDirectory() {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") || undefined) as Lease["status"] | undefined;
  const propertyId = params.get("propertyId") || undefined;
  const tenantPartyId = params.get("tenantPartyId") || undefined;
  const spaceId = params.get("spaceId") || undefined;
  const cursor = params.get("cursor") || undefined;
  const trail = params.getAll("previousCursor");
  const pageOffset = trail.length * 25;
  const upcomingOnly = params.get("due") === "yes";
  const property = usePropertyRecord(propertyId ?? "");
  const directoryProperties = useInfiniteQuery({
    queryKey: scope.key("lease-directory-properties"),
    staleTime: 30_000,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { status: "all", limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const propertyChoices = directoryProperties.data?.pages.flatMap((page) => page.items) ?? [];
  const hasActiveFilters = Boolean(
    status || propertyId || spaceId || tenantPartyId || upcomingOnly,
  );
  function setFilter(key: string, value: string) {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value) next.set(key, value);
        else next.delete(key);
        if (key === "propertyId") next.delete("spaceId");
        next.delete("cursor");
        next.delete("previousCursor");
        return next;
      },
      { replace: true, preventScrollReset: true, flushSync: true },
    );
  }
  const leases = useQuery({
    queryKey: scope.key(
      "lease-directory",
      status,
      propertyId,
      spaceId,
      tenantPartyId,
      upcomingOnly,
      cursor,
    ),
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await api.GET("/api/leases/directory", {
        signal,
        params: {
          query: {
            status,
            propertyId,
            spaceId,
            tenantPartyId,
            cursor,
            reviewDue: upcomingOnly || undefined,
            limit: 25,
          },
        },
      });
      if (response.response.status === 409)
        throw new DirectoryContinuationConflict(
          "This Lease directory continuation changed or expired. Restart with the selected filters.",
        );
      return readResult(response);
    },
  });
  const partyIds = (leases.data?.items ?? []).flatMap((item) =>
    item.primaryPartyId ? [item.primaryPartyId] : [],
  );
  const names = useQuery({
    queryKey: scope.key("lease-directory-participant-names", partyIds.join(",")),
    enabled: !!partyIds.length,
    retry: false,
    queryFn: ({ signal }) => partyNames(partyIds, signal),
  });
  return (
    <section aria-label="Leasing" className="lease-directory">
      <header className="lease-directory-heading">
        <h2>Leasing</h2>
        <div className="lease-detail-actions">
          <CommandLinks
            keys={["lease.create"]}
            title="Lease actions"
            asButtons
            collapsible={false}
          />
        </div>
      </header>
      {(() => {
        const clearLeaseFilters = () => {
          setParams(
            (current) => {
              const next = new URLSearchParams(current);
              for (const key of [
                "status",
                "propertyId",
                "spaceId",
                "tenantPartyId",
                "cursor",
                "previousCursor",
                "due",
              ])
                next.delete(key);
              return next;
            },
            { replace: true, preventScrollReset: true, flushSync: true },
          );
        };
        const leaseChips: { key: string; label: string }[] = [];
        if (propertyId) {
          const matchedProperty =
            propertyChoices.find((item) => item.id === propertyId)?.displayName ??
            property.data?.displayName;
          leaseChips.push({
            key: "propertyId",
            label: matchedProperty ? `Property: ${matchedProperty}` : "Property",
          });
        }
        if (spaceId) {
          const matchedSpace = property.data?.spaces.find(
            (rental) => rental.id === spaceId,
          )?.displayName;
          leaseChips.push({
            key: "spaceId",
            label: matchedSpace ? `Rental: ${matchedSpace}` : "Rental",
          });
        }
        if (tenantPartyId) leaseChips.push({ key: "tenantPartyId", label: "Tenant" });
        if (upcomingOnly) leaseChips.push({ key: "due", label: "Lease reviews due" });
        return (
          <div className="lease-directory-filters">
            <FilterBarSheet
              title="Lease filters"
              activeCount={leaseChips.length}
              onClear={clearLeaseFilters}
              showClear={hasActiveFilters}
              primarySlot={
                <div className="lease-directory-status-filter">
                  <label htmlFor="lease-status-filter">Lease status</label>
                  <select
                    id="lease-status-filter"
                    value={status ?? ""}
                    onChange={(event) => {
                      setFilter("status", event.target.value);
                    }}
                  >
                    <option value="">All statuses</option>
                    {["draft", "executed", "ended", "terminated", "void"].map((value) => (
                      <option key={value} value={value}>
                        {leaseStatusLabel(value)}
                      </option>
                    ))}
                  </select>
                </div>
              }
              activeChips={
                leaseChips.length > 0 ? (
                  <>
                    {leaseChips.map((chip) => (
                      <FilterChip
                        key={chip.key}
                        label={chip.label}
                        onRemove={() => setFilter(chip.key, "")}
                      />
                    ))}
                  </>
                ) : undefined
              }
            >
              <div className="lease-directory-status-filter">
                <label htmlFor="lease-property-filter">Property</label>
                <select
                  id="lease-property-filter"
                  value={propertyId ?? ""}
                  aria-busy={directoryProperties.isFetching}
                  onChange={(event) => setFilter("propertyId", event.target.value)}
                >
                  <option value="">All properties</option>
                  {propertyId && !propertyChoices.some((item) => item.id === propertyId) && (
                    <option value={propertyId}>
                      {property.data?.displayName ?? "Selected property"}
                      {property.data?.status === "archived" ? " · Archived" : ""}
                    </option>
                  )}
                  {propertyChoices.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.displayName}
                      {item.status === "archived" ? " · Archived" : ""}
                    </option>
                  ))}
                </select>
                {directoryProperties.isError && (
                  <p role="alert">
                    Properties could not be loaded.{" "}
                    <button type="button" onClick={() => void directoryProperties.refetch()}>
                      Retry properties
                    </button>
                  </p>
                )}
                {directoryProperties.hasNextPage && (
                  <button
                    type="button"
                    disabled={directoryProperties.isFetchingNextPage}
                    onClick={() => void directoryProperties.fetchNextPage()}
                  >
                    More properties
                  </button>
                )}
              </div>
              {(spaceId || (propertyId && property.data && property.data.spaces.length > 1)) && (
                <label>
                  Rental
                  <select
                    value={spaceId ?? ""}
                    onChange={(event) => setFilter("spaceId", event.target.value)}
                  >
                    <option value="">All rentals</option>
                    {spaceId && !property.data?.spaces.some((rental) => rental.id === spaceId) && (
                      <option value={spaceId}>Selected rental</option>
                    )}
                    {property.data?.spaces.map((rental) => (
                      <option key={rental.id} value={rental.id}>
                        {rental.displayName}
                        {rental.archivedAt ? " · Archived" : ""}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <LeaseNamePicker
                group="tenants"
                id={tenantPartyId ?? ""}
                onSelect={(id) => setFilter("tenantPartyId", id)}
                disabled={false}
                includeArchived
              />
              {tenantPartyId && (
                <button type="button" onClick={() => setFilter("tenantPartyId", "")}>
                  Remove tenant filter
                </button>
              )}
              <label>
                <input
                  type="checkbox"
                  checked={upcomingOnly}
                  onChange={(event) => setFilter("due", event.target.checked ? "yes" : "")}
                />
                Lease reviews due
              </label>
            </FilterBarSheet>
            {hasActiveFilters && (
              <button
                type="button"
                className="secondary-button ui-filter-inline-clear"
                onClick={clearLeaseFilters}
              >
                Clear filters
              </button>
            )}
          </div>
        );
      })()}
      {leases.isPending && <p role="status">Loading leases…</p>}
      {leases.error && <p role="alert">{leases.error.message}</p>}
      {leases.error instanceof DirectoryContinuationConflict && (
        <button
          onClick={() => {
            const next = new URLSearchParams(params);
            next.delete("cursor");
            next.delete("previousCursor");
            setParams(next, { preventScrollReset: true });
            if (!cursor) void leases.refetch();
          }}
        >
          Restart Lease directory with these filters
        </button>
      )}
      {leases.error && !(leases.error instanceof DirectoryContinuationConflict) && (
        <button type="button" onClick={() => void leases.refetch()}>
          Retry loading leases
        </button>
      )}
      {leases.data && (
        <p className="lease-directory-count">
          {leases.data.matchingTotal} matching{" "}
          {leases.data.matchingTotal === 1 ? "lease" : "leases"}
        </p>
      )}
      {leases.data &&
        leases.data.matchingTotal > leases.data.items.length &&
        leases.data.items.length > 0 && (
          <p>
            Showing {pageOffset + 1}–{pageOffset + leases.data.items.length}
          </p>
        )}
      {leases.data?.items.length === 0 && (
        <div className="lease-directory-empty">
          {hasActiveFilters ? (
            <>
              <h3>No leases match these filters</h3>
              <p>Change or clear a filter to find other leases.</p>
            </>
          ) : (
            <>
              <h3>No leases yet</h3>
              {scope.canWrite ? (
                <p>
                  <Link to="/leasing?workflow=lease.create">Create a lease draft</Link> to get
                  started.
                </p>
              ) : (
                <p>No lease records have been created yet.</p>
              )}
            </>
          )}
        </div>
      )}
      {(() => {
        const items = leases.data?.items ?? [];
        if (!items.length) return null;
        const sortByProperty = (list: typeof items) =>
          [...list].sort((left, right) => {
            const leftProp = left.propertyName ?? "";
            const rightProp = right.propertyName ?? "";
            if (leftProp !== rightProp) {
              if (!leftProp) return 1;
              if (!rightProp) return -1;
              const byProp = leftProp.localeCompare(rightProp, undefined, { sensitivity: "base" });
              if (byProp !== 0) return byProp;
            }
            const byRental = (left.rentalName ?? "").localeCompare(
              right.rentalName ?? "",
              undefined,
              {
                sensitivity: "base",
              },
            );
            if (byRental !== 0) return byRental;
            const byStart = right.contractStartsOn.localeCompare(left.contractStartsOn);
            if (byStart !== 0) return byStart;
            return left.id.localeCompare(right.id);
          });
        const renderGrid = (list: typeof items) => (
          <ul className="lease-directory-grid">
            {sortByProperty(list).map((lease) => (
              <li key={lease.id}>
                <Link
                  className="lease-directory-card"
                  id={`lease-card-${lease.id}`}
                  data-restore-record-focus
                  to={`/leases/${lease.id}`}
                >
                  <div className="lease-directory-card-heading">
                    <h3>{lease.propertyName ?? "Property unavailable"}</h3>
                    <span className={`lease-directory-status lease-status-${lease.status}`}>
                      {leaseStatusLabel(lease.status)}
                    </span>
                  </div>
                  <p className="lease-directory-rental">
                    {lease.rentalName ?? "Rental details unavailable"} ·{" "}
                    {lease.leaseKind === "commercial" ? "Commercial" : "Residential"}
                  </p>
                  {!!lease.primaryPartyId && names.data?.get(lease.primaryPartyId) && (
                    <p>{names.data.get(lease.primaryPartyId)}</p>
                  )}
                  {lease.occupancyState === "scheduled" && (
                    <p>Move-in scheduled for {leaseDate(lease.occupancyStartsOn)}</p>
                  )}
                  {lease.reviewOn && (
                    <p>
                      {lease.reviewLabel} {leaseDate(lease.reviewOn)}
                    </p>
                  )}
                  <dl>
                    <div>
                      <dt>Starts</dt>
                      <dd>{leaseDate(lease.contractStartsOn)}</dd>
                    </div>
                    <div>
                      <dt>Lease ends on</dt>
                      <dd>
                        {lease.contractEndsOn
                          ? leaseDate(leaseLastCoveredOn(lease.contractEndsOn)!)
                          : "No fixed end date"}
                      </dd>
                    </div>
                  </dl>
                </Link>
              </li>
            ))}
          </ul>
        );
        if (status) return renderGrid(items);
        const drafts = items.filter((item) => item.status === "draft");
        const signed = items.filter((item) => item.status === "executed");
        const pastAndVoid = items.filter(
          (item) => item.status !== "draft" && item.status !== "executed",
        );
        return (
          <div className="lease-directory-groups">
            {drafts.length > 0 && (
              <section className="lease-directory-group" aria-label="Draft leases">
                <h2>Drafts ({drafts.length})</h2>
                {renderGrid(drafts)}
              </section>
            )}
            {signed.length > 0 && (
              <section className="lease-directory-group" aria-label="Signed leases">
                <h2>Signed ({signed.length})</h2>
                {renderGrid(signed)}
              </section>
            )}
            {pastAndVoid.length > 0 && (
              <details
                className="lease-directory-group lease-directory-archive"
                open={drafts.length === 0 && signed.length === 0 ? true : undefined}
              >
                <summary>Past &amp; void ({pastAndVoid.length})</summary>
                {renderGrid(pastAndVoid)}
              </details>
            )}
          </div>
        );
      })()}
      <nav className="lease-directory-pagination" aria-label="Lease pages">
        {cursor && (
          <button
            type="button"
            onClick={() => {
              const next = new URLSearchParams(params);
              const previous = trail.at(-1);
              next.delete("previousCursor");
              for (const checkpoint of trail.slice(0, -1))
                next.append("previousCursor", checkpoint);
              if (previous) next.set("cursor", previous);
              else next.delete("cursor");
              setParams(next, { preventScrollReset: true });
            }}
          >
            Previous lease page
          </button>
        )}
        {leases.data?.nextCursor && (
          <button
            type="button"
            onClick={() => {
              const next = new URLSearchParams(params);
              next.append("previousCursor", cursor ?? "");
              next.set("cursor", leases.data.nextCursor!);
              setParams(next, { preventScrollReset: true });
            }}
          >
            Next lease page
          </button>
        )}
      </nav>
      <footer className="lease-directory-footer">
        <Link to="/leasing?templates=true">Manage inspection templates</Link>{" "}
        <Link
          to={`/leasing?${new URLSearchParams({ inspectionWork: "yes", ...(propertyId ? { propertyId } : {}), ...(spaceId ? { spaceId } : {}) })}`}
        >
          Inspection work
        </Link>
      </footer>
    </section>
  );
}

class DirectoryContinuationConflict extends Error {}

function leaseDate(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" }).format(
    new Date(`${value}T00:00:00Z`),
  );
}

function useLeaseSpaceContext(spaceId: string | undefined) {
  const { scope } = useWorkspace();
  const space = useQuery({
    queryKey: scope.key("lease-space-context", spaceId),
    enabled: !!spaceId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: spaceId! } },
        }),
      ),
  });
  const propertyId = space.data?.propertyId;
  const property = useQuery({
    queryKey: scope.key("portfolio-record", propertyId),
    enabled: !!propertyId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId! } },
        }),
      ),
  });
  return { space, property };
}

function useLeaseActionReadiness(id: string | undefined) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("lease-action-readiness", id),
    enabled: !!id,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/action-readiness", {
          signal,
          params: { path: { lease_id: id! } },
        }),
      ),
  });
}

function useLeaseRentCoverage(id: string, lease: Lease | undefined) {
  const { scope } = useWorkspace();
  const rentTermIds = lease?.terms.map((term) => term.id) ?? [];
  return useQuery({
    queryKey: scope.key("lease-rent-coverage", id, rentTermIds.join(",")),
    enabled:
      !!rentTermIds.length &&
      !!lease &&
      ["executed", "ended", "terminated", "void"].includes(lease.status),
    retry: false,
    queryFn: async ({ signal }) =>
      Promise.all(
        rentTermIds.map(async (termId) => ({
          termId,
          ...readResult(
            await api.GET("/api/leases/{lease_id}/rent-coverage", {
              signal,
              params: { path: { lease_id: id }, query: { leaseTermId: termId } },
            }),
          ),
        })),
      ),
  });
}
function useLeaseExitReview(
  id: string,
  lease: Lease | undefined,
  enabled: boolean,
  proposedRentThrough?: string,
) {
  const { scope } = useWorkspace();
  const termIds = lease?.terms.map((term) => term.id) ?? [];
  return useQuery({
    queryKey: scope.key(
      "lease-exit-review",
      id,
      lease?.leaseRevision,
      termIds.join(","),
      proposedRentThrough,
    ),
    enabled: enabled && termIds.length > 0,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/exit-review", {
          signal,
          params: { path: { lease_id: id }, query: { leaseTermIds: termIds, proposedRentThrough } },
        }),
      ),
  });
}

function LeaseExitRentReview({
  id,
  review,
}: {
  id: string;
  review: ReturnType<typeof useLeaseExitReview>;
}) {
  const summary = review.data;
  return (
    <>
      <p>
        <Link to={`/money?tab=rent&leaseId=${id}`}>Review final rent</Link>
      </p>
      {review.isError ? (
        <div role="alert">
          <p>The move-out Finance review is unavailable.</p>
          <button type="button" onClick={() => void review.refetch()}>
            Retry Finance review
          </button>
        </div>
      ) : review.isPending ? (
        <p role="status">Checking final rent and scheduled checks…</p>
      ) : (
        summary && (
          <>
            {summary.terms.map((term, index) => (
              <p key={term.termId}>
                {summary.terms.length > 1 && `Term ${index + 1}. `}
                {term.responsibilityThrough &&
                  `Rent responsibility through ${leaseDate(term.responsibilityThrough)}. `}
                {term.coveredThrough
                  ? `Rent recorded through ${leaseDate(term.coveredThrough)}. `
                  : "No active rent periods recorded. "}
                {term.firstUncoveredOn &&
                  `First uncovered day ${leaseDate(term.firstUncoveredOn)}.`}
              </p>
            ))}
            {summary.chargesBeyondEnd > 0 && (
              <>
                <p>
                  {summary.chargesBeyondEnd} rent{" "}
                  {summary.chargesBeyondEnd === 1 ? "period extends" : "periods extend"} beyond the
                  responsibility date.
                </p>
                <ul>
                  {summary.affectedPeriodIds.map((periodId, index) => (
                    <li key={periodId}>
                      <Link to={`/money?record=expectation&id=${periodId}`}>
                        Review affected rent period {index + 1}
                      </Link>
                    </li>
                  ))}
                </ul>
                {summary.chargesBeyondEnd > summary.affectedPeriodIds.length && (
                  <p>
                    <Link to={`/money?tab=rent&leaseId=${id}`}>View all rent periods</Link>
                  </p>
                )}
              </>
            )}
            {summary.scheduledChecks > 0 && (
              <>
                <p>
                  <Link to={`/money?tab=checks&leaseId=${id}`}>
                    Review remaining scheduled checks ({summary.scheduledChecks})
                  </Link>
                </p>
                <ul>
                  {summary.scheduledCheckIds.map((checkId, index) => (
                    <li key={checkId}>
                      <Link to={`/money?record=check&id=${checkId}`}>
                        Review scheduled check {index + 1}
                      </Link>
                    </li>
                  ))}
                </ul>
                {summary.scheduledChecks > summary.scheduledCheckIds.length && (
                  <p>
                    Showing {summary.scheduledCheckIds.length} of {summary.scheduledChecks}{" "}
                    scheduled checks.
                  </p>
                )}
              </>
            )}
          </>
        )
      )}
    </>
  );
}

function useLeaseDepositAccount(id: string, lease: Lease | undefined) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("lease-deposit-account", id),
    enabled: !!lease && ["executed", "ended", "terminated", "void"].includes(lease.status),
    retry: false,
    queryFn: ({ signal }) => fetchOptionalLeaseDeposit(id, signal),
  });
}

function canCarryDeposit(prior: Lease, renewal: Lease) {
  const roles = ["primary_tenant", "co_tenant", "business_signatory"];
  const start = renewal.occupancyStartsOn;
  const boundary = prior.actualMoveOutOn ?? start;
  const responsible = new Set(
    prior.participants
      .filter(
        (p) =>
          roles.includes(p.participantRole) &&
          p.startsOn < boundary &&
          (!p.endsOn || p.endsOn >= boundary),
      )
      .map((p) => p.tenantPartyId),
  );
  return renewal.participants.some(
    (p) =>
      responsible.has(p.tenantPartyId) &&
      roles.includes(p.participantRole) &&
      p.startsOn <= start &&
      (!p.endsOn || p.endsOn > start),
  );
}

function RenewalMoneyReview({
  lease,
  predecessorId,
  rentSetup,
}: {
  lease: Lease;
  predecessorId: string;
  rentSetup?: string;
}) {
  const { scope } = useWorkspace();
  const prior = useQuery({
    queryKey: scope.key("lease-record", predecessorId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: predecessorId } },
        }),
      ),
  });
  const rent = useLeaseRentCoverage(predecessorId, prior.data);
  const deposit = useLeaseDepositAccount(predecessorId, prior.data);
  const firstTerm = lease.terms[0];
  const checks = new Set(rent.data?.flatMap((term) => term.scheduledCheckIds ?? []));
  return (
    <section className="lease-detail-panel" aria-label="Renewal money review">
      <h3>Renewal money review</h3>
      {prior.isError ? (
        <button type="button" onClick={() => void prior.refetch()}>
          Retry prior lease
        </button>
      ) : (
        <>
          <p>
            <Link to={`/money?tab=rent&leaseId=${predecessorId}`}>Review prior lease rent</Link> ·{" "}
            <Link to={`/money?tab=late_fees&leaseId=${predecessorId}`}>Review prior late fees</Link>
          </p>
          {rent.isError ? (
            <button type="button" onClick={() => void rent.refetch()}>
              Retry prior rent coverage
            </button>
          ) : (
            rent.data?.map((term) => (
              <p key={term.termId}>
                {term.coveredThrough
                  ? `Prior rent recorded through ${leaseDate(term.coveredThrough)}.`
                  : "No prior rent periods recorded."}
                {term.firstUncoveredOn &&
                  ` First uncovered date ${leaseDate(term.firstUncoveredOn)}.`}
                {term.chargesBeyondEnd > 0 && " Review charges beyond the prior lease end."}
              </p>
            ))
          )}
          {checks.size > 0 && (
            <p>
              <Link to={`/money?tab=checks&leaseId=${predecessorId}`}>
                Review prior scheduled checks ({checks.size})
              </Link>
            </p>
          )}
          {deposit.isError ? (
            <button type="button" onClick={() => void deposit.refetch()}>
              Retry prior deposit check
            </button>
          ) : deposit.data ? (
            <>
              {(() => {
                const held =
                  Number(deposit.data.activeReceivedAmount) +
                  Number(deposit.data.transferredInAmount ?? 0) -
                  Number(deposit.data.transferredOutAmount ?? 0) -
                  Number(deposit.data.activeRefundedAmount);
                return (
                  <>
                    <p>
                      Prior deposit received {formatUsd(deposit.data.activeReceivedAmount)}.
                      Refunded {formatUsd(deposit.data.activeRefundedAmount)}.{" "}
                      {deposit.data.transferredOutAmount &&
                        deposit.data.transferredOutAmount !== "0.00" &&
                        `Transferred out ${formatUsd(deposit.data.transferredOutAmount)}. `}
                      {deposit.data.unresolvedBalance && held > 0 && "Prior deposit needs review. "}
                      <Link to={`/money?record=deposit&id=${deposit.data.id}`}>
                        Review prior deposit balance
                      </Link>
                    </p>
                    {held > 0 && prior.data && !canCarryDeposit(prior.data, lease) ? (
                      <p>
                        Settle the prior deposit separately. No responsible tenant continued into
                        this renewal.
                      </p>
                    ) : held > 0 && prior.data ? (
                      <RenewalDepositCarryOver
                        fromLeaseId={predecessorId}
                        fromRevision={deposit.data.depositAccountRevision}
                        toLeaseId={lease.id}
                        availableAmount={held.toFixed(2)}
                        defaultDate={lease.contractStartsOn}
                      />
                    ) : null}
                  </>
                );
              })()}
            </>
          ) : deposit.data === null ? (
            <p>No prior security deposit recorded.</p>
          ) : null}
        </>
      )}
      {firstTerm && (
        <p>
          Renewal deposit agreed {formatUsd(firstTerm.agreedSecurityDepositMinor / 100)}. Review any
          deposit already held before recording a receipt.
        </p>
      )}
      <p>
        {rentSetup ? (
          <Link to={rentSetup}>Set up renewal rent</Link>
        ) : (
          <Link to={`/money?tab=rent&leaseId=${lease.id}`}>Review renewal rent</Link>
        )}{" "}
        · <Link to={`/money?tab=deposits&leaseId=${lease.id}`}>Review renewal deposit</Link>
      </p>
    </section>
  );
}

function LeaseRecord({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const location = useLocation();
  const lease = useQuery({
    queryKey: scope.key("lease-record", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", { signal, params: { path: { lease_id: id } } }),
      ),
  });
  useEffect(() => {
    if (!lease.data || !location.hash) return;
    let anchor;
    try {
      anchor = decodeURIComponent(location.hash.slice(1));
    } catch {
      return;
    }
    if (!anchor) return;
    const target = document.getElementById(anchor);
    if (!target) return;
    const disclosure =
      target instanceof HTMLDetailsElement
        ? target
        : (target.closest("details") ?? target.querySelector(":scope > details"));
    if (disclosure) disclosure.open = true;
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [location.hash, location.key, lease.data]);
  const { space, property } = useLeaseSpaceContext(lease.data?.spaceId);
  const closedLease = lease.data?.status === "ended" || lease.data?.status === "terminated";
  const rentCoverage = useLeaseRentCoverage(id, closedLease ? undefined : lease.data);
  const depositAccount = useLeaseDepositAccount(id, closedLease ? undefined : lease.data);
  const tenantNames = useLeaseParticipantNames(lease.data);
  const readiness = useLeaseActionReadiness(lease.data ? id : undefined);
  const terminations = useLeaseTerminationCases(id);
  const reviewAgreement =
    terminations.data?.some(
      (entry) =>
        entry.status === "accepted" || (entry.status === "withdrawn" && !!entry.acceptedOn),
    ) ?? false;
  const exitReview = useLeaseExitReview(id, lease.data, closedLease || reviewAgreement);
  const inspections = useLeaseInspectionReports(closedLease ? id : undefined);
  const moveOutReports = inspections.data?.reports.filter(
    (report) => report.reportKind === "post_move_out" && report.status !== "superseded",
  );
  const moveOutInspection =
    moveOutReports?.find((report) => report.status === "finalized") ??
    moveOutReports?.find((report) => report.status === "draft");
  if (lease.isPending || lease.error)
    return (
      <>
        <ParentBackLink to="/leasing">← Back to Leasing</ParentBackLink>
        {lease.error ? (
          <div role="alert">
            <p>{lease.error.message}</p>
            <button type="button" onClick={() => void lease.refetch()}>
              Retry lease
            </button>
          </div>
        ) : (
          <p role="status">Loading lease…</p>
        )}
      </>
    );
  const item = lease.data;
  const actionReadiness =
    readiness.data?.leaseRevision === item.leaseRevision ? readiness.data : undefined;
  const signingIssues = actionReadiness?.signingIssues ?? [];
  const historical = actionReadiness && item.occupancyStartsOn < actionReadiness.effectiveLocalDate;
  const successor = actionReadiness?.successor;
  const eligibleRenewal = ["executed", "ended"].includes(item.status);
  const signedSuccessor = !!successor && successor.status !== "draft";
  const nextDecision = [
    ...(eligibleRenewal && !signedSuccessor
      ? item.renewalOptions.flatMap((option) =>
          option.status === "open"
            ? [
                { on: option.noticeDueOn, label: "Renewal notice due" },
                { on: option.responseDueOn, label: "Renewal response due" },
              ].flatMap(({ on, label }) =>
                on ? [{ on, label, anchor: `lease-renewal-${option.id}` }] : [],
              )
            : option.status === "exercised" &&
                (!successor || successor.renewalOptionId === option.id)
              ? [
                  {
                    on: [successor?.startsOn ?? option.proposedStartsOn, item.contractEndsOn]
                      .filter((on) => on !== null)
                      .sort()[0],
                    label: successor ? "Review renewal draft" : "Create renewal draft",
                    anchor: successor ? "lease-successor" : `lease-renewal-${option.id}`,
                  },
                ]
              : [],
        )
      : []),
    ...(item.status === "executed" && !signedSuccessor && item.contractEndsOn
      ? [
          {
            on: item.contractEndsOn,
            label: "Lease ending",
            anchor: "move-out",
          },
        ]
      : []),
    ...(terminations.data ?? []).flatMap((entry) =>
      ["proposed", "accepted"].includes(entry.status)
        ? entry.proposals.flatMap((proposal) =>
            proposal.status === "open" && proposal.responseDueOn
              ? [
                  {
                    on: proposal.responseDueOn,
                    label: "Termination response due",
                    anchor: "lease-termination",
                  },
                ]
              : [],
          )
        : [],
    ),
  ].sort((a, b) => a.on.localeCompare(b.on))[0];
  const continued = successor?.continuous === true;
  const correctionKeys =
    item.status === "draft"
      ? ["lease.void"]
      : item.status === "executed" && actionReadiness
        ? [
            ...(actionReadiness.correctionBlocker === null ? ["lease.correct_start_date"] : []),
            ...(actionReadiness.voidBlocker === null ? ["lease.void"] : []),
          ]
        : [];
  const acceptedCase = terminations.data?.find(({ status }) => status === "accepted");
  const recordedVacancyOn = actionReadiness?.earlyMoveOutOn;
  const agreementMoveOutOn =
    recordedVacancyOn ?? acceptedCase?.expectedMoveOutOn ?? acceptedCase?.agreedTerminationOn;
  const acceptedAction =
    item.status === "executed" && acceptedCase && agreementMoveOutOn
      ? {
          on: agreementMoveOutOn,
          label: recordedVacancyOn ? "Complete accepted termination" : "Review scheduled move-out",
          anchor: `lease-termination-${acceptedCase.id}`,
          completionUrl:
            recordedVacancyOn && scope.canWrite && !actionReadiness?.moveOutBlocker
              ? workflowUrl("lease.termination.complete", id, acceptedCase.id)
              : undefined,
        }
      : undefined;
  const reviewingReplacement = acceptedCase?.proposals.some(
    (proposal) => proposal.status === "open",
  );
  const nextAction =
    closedLease && item.actualMoveOutOn
      ? {
          on: item.actualMoveOutOn,
          label: "Review move-out follow-up",
          anchor: "move-out",
          completionUrl: undefined,
        }
      : reviewingReplacement && nextDecision?.anchor === "lease-termination"
        ? { ...nextDecision, completionUrl: undefined }
        : (acceptedAction ?? (nextDecision && { ...nextDecision, completionUrl: undefined }));
  const hasDepositAgreement = item.terms.some((term) => term.agreedSecurityDepositMinor > 0);
  const lastDay = leaseLastCoveredOn(item.contractEndsOn);
  const signedPolicies = leasePolicyFacts(item);
  const rentRows = rentCoverage.data ?? [];
  const exitDeposit = exitReview.data?.deposit;
  const moveOutDependencies = {
    rent_charges: { label: "Rent charges", to: `/money?tab=rent&leaseId=${id}` },
    rent_receipts: { label: "Recorded rent payments", to: `/money?tab=rent&leaseId=${id}` },
    scheduled_checks: { label: "Scheduled checks", to: `/money?tab=checks&leaseId=${id}` },
    deposit_receipts: {
      label: "Recorded deposit receipts",
      to: exitDeposit?.accountId
        ? `/money?record=deposit&id=${exitDeposit.accountId}`
        : `/money?tab=deposits&leaseId=${id}`,
    },
    deposit_settlements: {
      label: "Deposit settlement",
      to: exitDeposit?.settlementId
        ? `/money?record=settlement&id=${exitDeposit.settlementId}`
        : `/money?tab=deposits&leaseId=${id}`,
    },
  };
  const financialDependencies = actionReadiness?.moveOutFinancialDependencies ?? [];
  const moveOutCorrectionHelp = actionReadiness?.moveOutCorrectionBlocker ? (
    <div>
      <p>{actionReadiness.moveOutCorrectionBlocker}</p>
      {financialDependencies.length > 0 && (
        <>
          <ul>
            {financialDependencies.map((kind) => (
              <li key={kind}>
                <Link to={moveOutDependencies[kind].to}>{moveOutDependencies[kind].label}</Link>
              </li>
            ))}
          </ul>
          <p>
            Correct any records entered in error from the links above. If these records are
            accurate, this form cannot change the move-out date while they remain active.
          </p>
        </>
      )}
    </div>
  ) : null;
  const hasRentPeriods = (closedLease ? (exitReview.data?.terms ?? []) : rentRows).some(
    (term) => term.hasPeriods,
  );
  const hasVoidedRentPeriods = rentRows.some((term) => term.hasVoidedPeriods);
  const currentRentTerm = rentRows.find((term) => term.firstUncoveredOn);
  const canViewRent =
    item.status === "void"
      ? hasRentPeriods || hasVoidedRentPeriods
      : item.status !== "executed" || hasRentPeriods;
  const canSetUpDeposit =
    item.status === "executed" &&
    depositAccount.data === null &&
    hasDepositAgreement &&
    scope.canWrite;
  const showVoidFinance = item.status === "void" && (canViewRent || Boolean(depositAccount.data));
  const rentalUrl = space.data
    ? `/properties/${space.data.propertyId}/units#rental-${item.spaceId}`
    : undefined;
  const blockerSources = {
    occupancy: rentalUrl && [rentalUrl, "Review rental occupancy"],
    move_out: [`/leases/${id}#move-out`, "Review lease ending"],
    rent: [`/money?tab=rent&leaseId=${id}`, "View rent"],
    deposit: [
      depositAccount.data
        ? `/money?record=deposit&id=${depositAccount.data.id}`
        : `/money?tab=deposits&leaseId=${id}`,
      "Review deposit",
    ],
    inspections: [`/leases/${id}#condition-reports`, "View inspections"],
    termination: [
      `/leases/${id}#lease-termination${acceptedCase ? `-${acceptedCase.id}` : ""}`,
      "Review accepted termination",
    ],
    renewal: [`/leases/${id}#lease-successor`, "Review successor lease"],
  };
  const renderBlockerSources = (keys: (keyof typeof blockerSources)[] = []) =>
    keys.map((key) => {
      const destination = blockerSources[key];
      return destination ? (
        <Link key={key} to={destination[0]}>
          {destination[1]}
        </Link>
      ) : null;
    });
  const rentSetupUrl = (termId: string) =>
    `/money?workflow=finance.rent_expectation.synchronize&target=${id}&leaseId=${id}&leaseTermId=${termId}`;
  return (
    <section aria-label="Lease workspace" className="lease-detail">
      <p>
        <ParentBackLink to="/leasing">← Back to Leasing</ParentBackLink>
      </p>
      <header className="lease-detail-heading">
        <div className="lease-detail-heading-main">
          <h2>{item.leaseKind === "commercial" ? "Commercial" : "Residential"} lease</h2>
          <span className={`lease-directory-status lease-status-${item.status}`}>
            {leaseStatusLabel(item.status)}
          </span>
        </div>
        {scope.canWrite && (item.status === "draft" || item.status === "executed") && (
          <div className="lease-detail-heading-actions">
            <Link
              className="button-link"
              to={`/conversations?workflow=communication.create&entityType=lease&entityId=${id}`}
            >
              Record conversation
            </Link>
            <Link
              className="button-link"
              to={`/tasks?workflow=task.create&relatedEntityType=lease&relatedEntityId=${id}`}
            >
              Add task
            </Link>
          </div>
        )}
      </header>
      <LeaseSpaceContext spaceId={item.spaceId} />
      {nextAction ? (
        <section
          id="lease-next-action"
          className="lease-detail-panel lease-next-action"
          aria-labelledby="lease-next-action-heading"
        >
          <h3 id="lease-next-action-heading">Next action</h3>
          <p>
            <strong>{nextAction.label}</strong>
            <time dateTime={nextAction.on}>{leaseDate(nextAction.on)}</time>
            <Link to={nextAction.completionUrl ?? `/leases/${id}#${nextAction.anchor}`}>
              {nextAction.completionUrl
                ? "Open completion form"
                : nextAction.anchor === "move-out"
                  ? "Go to move-out"
                  : nextAction.anchor.startsWith("lease-termination")
                    ? "Go to termination"
                    : nextAction.anchor === "lease-successor"
                      ? "Go to successor lease"
                      : "Go to renewal option"}
            </Link>
          </p>
          {acceptedAction === nextAction && acceptedCase?.agreedTerminationOn && (
            <p>Agreed termination date {leaseDate(acceptedCase.agreedTerminationOn)}.</p>
          )}
        </section>
      ) : (
        <div id="lease-next-action" />
      )}

      {item.status === "draft" && (
        <section className="lease-detail-panel" aria-labelledby="lease-signing-heading">
          <h3 id="lease-signing-heading">Signing</h3>
          {readiness.isError ? (
            <div role="alert">
              <p>Signing readiness is unavailable.</p>
              <button type="button" onClick={() => void readiness.refetch()}>
                Retry signing checks
              </button>
            </div>
          ) : !actionReadiness ? (
            <p role="status">Checking signing requirements…</p>
          ) : (
            <>
              {signingIssues.length > 0 && (
                <ul>
                  {signingIssues.map((issue) => (
                    <li key={issue.code}>
                      {issue.message}{" "}
                      {issue.partyIds.map((partyId) => (
                        <Link key={partyId} to={`/tenants?identity=${partyId}`}>
                          {tenantNames.data?.get(partyId) ?? "View tenant"}
                        </Link>
                      ))}
                      {issue.code === "participant_role" && scope.canWrite && (
                        <Link to={workflowUrl("lease.participant.add", id)}>
                          Review participants
                        </Link>
                      )}
                      {issue.code === "terms" && scope.canWrite && (
                        <Link to={workflowUrl("lease.term.replace", id)}>
                          Edit rent &amp; deposit terms
                        </Link>
                      )}
                      {issue.code === "archived_rental" && property.data && (
                        <Link to={`/properties/${property.data.id}/overview`}>Open property</Link>
                      )}
                      {issue.code === "occupancy" && property.data && (
                        <Link to={`/properties/${property.data.id}/units`}>
                          Review rental occupancy
                        </Link>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {signingIssues.length === 0 ? (
                <>
                  <p>
                    {actionReadiness.continuityStartsOn
                      ? `Review the renewal occupancy handoff on ${leaseDate(actionReadiness.continuityStartsOn)}.`
                      : historical
                        ? "Review occupancy before recording this lease’s past move-in."
                        : `Recording the signed lease will ${item.occupancyStartsOn > actionReadiness.effectiveLocalDate ? "schedule" : "record"} occupancy from ${leaseDate(item.occupancyStartsOn)}.`}
                  </p>
                  <CommandLinks
                    target={id}
                    keys={["lease.execute"]}
                    title="Lease actions"
                    labels={{ "lease.execute": "Record signed lease" }}
                    asButtons
                    collapsible={false}
                  />
                </>
              ) : null}
            </>
          )}
        </section>
      )}
      {actionReadiness?.predecessorId && (
        <p>
          <Link to={`/leases/${actionReadiness.predecessorId}`}>
            {actionReadiness.renewalOptionId
              ? item.status === "void"
                ? "Return to the original lease"
                : "View prior lease"
              : "View replaced lease"}
          </Link>
        </p>
      )}
      {successor && (
        <p id="lease-successor">
          {continued
            ? successor.startsOn > actionReadiness.effectiveLocalDate
              ? `Renewal signed. Occupancy continues on the renewal from ${leaseDate(successor.startsOn)}. `
              : `Occupancy continued on the renewal from ${leaseDate(successor.startsOn)}. `
            : signedSuccessor
              ? `Linked successor from ${leaseDate(successor.startsOn)}. `
              : null}
          <Link to={`/leases/${successor.id}`}>
            {successor.status === "draft" ? "Open successor draft" : "View successor lease"}
          </Link>
        </p>
      )}
      {!!actionReadiness?.voidedSuccessors?.length && (
        <details>
          <summary>Voided successors</summary>
          <ul>
            {actionReadiness.voidedSuccessors.map((attempt) => (
              <li key={attempt.id}>
                <Link to={`/leases/${attempt.id}`}>
                  Voided successor from {leaseDate(attempt.startsOn)}
                </Link>
              </li>
            ))}
          </ul>
        </details>
      )}
      {item.status === "void" &&
        actionReadiness &&
        !actionReadiness.renewalOptionId &&
        !successor &&
        scope.canWrite && (
          <Link className="button-link" to={`${workflowUrl("lease.create")}&replacesLeaseId=${id}`}>
            Create replacement lease
          </Link>
        )}
      <LeaseLateFeesSection
        leaseId={id}
        leaseStatus={item.status}
        localDate={space.data?.effectiveLocalDate}
        defaultEffectiveOn={item.contractStartsOn}
        defaultEndsOn={item.contractEndsOn ?? ""}
      >
        {(policyCard) => (
          <div className="lease-detail-grid">
            <section aria-label="Lease milestones" className="lease-detail-panel">
              <div className="lease-detail-section-heading">
                <h3>Dates and occupancy</h3>
                {item.status === "draft" && (
                  <CommandLinks
                    target={id}
                    keys={["lease.patch"]}
                    title="Lease dates actions"
                    labels={{ "lease.patch": "Edit dates & notes" }}
                    buttonLinks
                    collapsible={false}
                  />
                )}
              </div>
              <dl className="lease-detail-facts">
                {[
                  ["Lease starts", leaseDate(item.contractStartsOn)],
                  ["Lease ends on", lastDay ? leaseDate(lastDay) : "No fixed end date"],
                  ["Occupancy starts", leaseDate(item.occupancyStartsOn)],
                  ...(item.executedOn ? [["Signed on", leaseDate(item.executedOn)]] : []),
                  ...(actionReadiness?.existingRecordedAt
                    ? [["Entered in the app", formatHomeTime(actionReadiness.existingRecordedAt)]]
                    : []),
                  ...(item.occupancyState === "scheduled" ? [["Occupancy", "Scheduled"]] : []),
                  ...(item.actualMoveOutOn ? [["Moved out", leaseDate(item.actualMoveOutOn)]] : []),
                  ...(item.endReason
                    ? [
                        [
                          "End reason",
                          item.endReason
                            .replaceAll("_", " ")
                            .replace(/^\w/, (letter) => letter.toUpperCase()),
                        ],
                      ]
                    : []),
                ].map(([name, value]) => (
                  <div key={name}>
                    <dt>{name}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
              </dl>
            </section>
            <LeaseParticipants lease={item} />
            <section aria-label="Lease terms" className="lease-detail-panel">
              <div className="lease-detail-section-heading">
                <h3>Lease terms</h3>
                {item.status === "draft" && (
                  <CommandLinks
                    target={id}
                    keys={["lease.term.replace"]}
                    title="Rent terms actions"
                    labels={{ "lease.term.replace": "Edit rent & deposit terms" }}
                    buttonLinks
                    collapsible={false}
                  />
                )}
              </div>
              {!item.terms.length && <p>No rent terms recorded.</p>}
              {item.terms.map((term, index) => (
                <article className="child-record-card lease-rent-term" key={term.id}>
                  {item.terms.length > 1 && <h4>Period {index + 1}</h4>}
                  <MoneyFacts
                    value={{
                      ...term,
                      effectiveOn: leaseDate(term.effectiveOn),
                      paymentDueDay:
                        term.paymentFrequency === "monthly" && term.paymentDueDay !== null
                          ? `Day ${term.paymentDueDay} of each month`
                          : term.paymentDueDay,
                      lastCoveredOn: term.endsOn
                        ? leaseDate(leaseLastCoveredOn(term.endsOn)!)
                        : "Ongoing",
                    }}
                    labels={{
                      effectiveOn: "From",
                      lastCoveredOn: "Through",
                      baseRentMinor: "Rent",
                      paymentFrequency: "Frequency",
                      paymentDueDay: "Due day",
                      agreedSecurityDepositMinor: "Agreed security deposit",
                    }}
                    fields={[
                      "baseRentMinor",
                      "paymentFrequency",
                      "paymentDueDay",
                      "agreedSecurityDepositMinor",
                      "effectiveOn",
                      "lastCoveredOn",
                    ]}
                  />
                  {term.recurringCharges && term.recurringCharges.length > 0 && (
                    <p className="record-detail-note">
                      <strong>Recurring charges:</strong>{" "}
                      {term.recurringCharges
                        .map(
                          (rc) =>
                            `${rc.label} ${formatUsd(cents(rc.amountMinor))}${rc.prorate ? "" : " (flat)"}`,
                        )
                        .join(" · ")}{" "}
                      ·{" "}
                      <strong>
                        Total billed{" "}
                        {formatUsd(
                          cents(
                            term.baseRentMinor +
                              term.recurringCharges.reduce((sum, rc) => sum + rc.amountMinor, 0),
                          ),
                        )}
                      </strong>
                    </p>
                  )}
                  <div className="lease-term-clauses">
                    {item.terms.length > 1 ? (
                      <h5>Proration, notice and deposit rules</h5>
                    ) : (
                      <h4>Proration, notice and deposit rules</h4>
                    )}
                    <MoneyFacts
                      value={{
                        ...term,
                        prorationMethod: prorationLabels[term.prorationMethod ?? "actual_days"],
                        endOfTermBehavior: term.endOfTermBehavior
                          ? (endOfTermLabels[term.endOfTermBehavior] ??
                            label(term.endOfTermBehavior.replaceAll("_", " ")))
                          : undefined,
                        depositReturnWindowDays:
                          term.depositReturnWindowDays != null
                            ? `${term.depositReturnWindowDays} ${term.depositReturnWindowDays === 1 ? "day" : "days"}`
                            : undefined,
                        depositInterestRate:
                          term.depositInterestRateBasisPoints != null
                            ? `${term.depositInterestRateBasisPoints / 100}% (starting rate; subject to change at settlement)`
                            : undefined,
                      }}
                      fields={[
                        "prorationMethod",
                        "noticeClause",
                        "endOfTermBehavior",
                        "depositReturnWindowDays",
                        "depositInterestRate",
                        "depositRuleReference",
                      ]}
                      labels={{
                        endOfTermBehavior: "At term end",
                        depositReturnWindowDays: "Deposit return window",
                      }}
                    />
                  </div>
                </article>
              ))}
              {(signedPolicies.length > 0 || item.status === "draft") && (
                <section
                  className="child-record-card lease-late-fee-terms"
                  aria-label="Utilities and property policies"
                >
                  <div className="child-record-heading">
                    <h4>Utilities and property policies</h4>
                    {item.status === "draft" && scope.canWrite ? (
                      <Link
                        className="button-link"
                        to={`${workflowUrl("lease.patch", id)}&section=policies`}
                      >
                        Edit utilities &amp; policies
                      </Link>
                    ) : item.status === "executed" && scope.canWrite ? (
                      <Link
                        className="button-link"
                        to={workflowUrl("lease.operating_note.record", id)}
                      >
                        Record utility or policy note
                      </Link>
                    ) : null}
                  </div>
                  {signedPolicies.length > 0 ? (
                    <dl className="workflow-facts">
                      {signedPolicies.map(([name, value]) => (
                        <div key={name}>
                          <dt>{name}</dt>
                          <dd className="lease-detail-text">{value}</dd>
                        </div>
                      ))}
                    </dl>
                  ) : (
                    <p className="lease-detail-note">
                      No utilities or property policies recorded yet.
                    </p>
                  )}
                </section>
              )}
              {policyCard}
            </section>
            {(["executed", "ended", "terminated"].includes(item.status) || showVoidFinance) && (
              <section
                className="lease-detail-panel lease-finance-panel"
                aria-labelledby="lease-finance-heading"
              >
                <h3 id="lease-finance-heading">Rent and deposit</h3>
                {item.status === "executed" && (
                  <section aria-labelledby="lease-rent-heading">
                    <h4 id="lease-rent-heading">Rent schedule</h4>
                    {rentCoverage.isError ? (
                      <p role="alert">
                        The rent schedule is unavailable.{" "}
                        <button type="button" onClick={() => void rentCoverage.refetch()}>
                          Retry rent schedule
                        </button>
                      </p>
                    ) : !item.terms.length ? (
                      <p>No lease terms are available for rent setup.</p>
                    ) : rentCoverage.isPending ? (
                      <p role="status">Checking the rent schedule…</p>
                    ) : (
                      <>
                        {rentRows.map((term, index) => (
                          <p key={term.termId}>
                            {rentRows.length > 1 && `Period ${index + 1}. `}
                            {term.trackedFrom &&
                              term.trackedFrom > item.contractStartsOn &&
                              rentRows.length === 1 &&
                              `Rent tracking starts ${leaseDate(term.trackedFrom)}. Earlier dates are outside the recorded schedule. `}
                            {term.coveredThrough
                              ? `Rent recorded through ${leaseDate(term.coveredThrough)}. `
                              : term.hasPeriods
                                ? "Rent coverage starts later in this term. "
                                : "No active rent periods recorded. "}
                            {term.firstUncoveredOn &&
                              `${term.hasGaps ? "First missing date" : "Next date to cover"} ${leaseDate(term.firstUncoveredOn)}. `}
                            {term.hasGaps && "Review the gap in the recorded schedule. "}
                            {term.hasVoidedPeriods && (
                              <Link to={`/money?tab=rent&leaseId=${id}&status=voided`}>
                                Review voided periods
                              </Link>
                            )}
                            {!term.firstUncoveredOn && term.hasPeriods && " Schedule complete."}
                            {term.hasGaps && term.firstUncoveredOn && scope.canWrite && (
                              <>
                                {" "}
                                <Link to={rentSetupUrl(term.termId)}>Review missing periods</Link>
                              </>
                            )}
                          </p>
                        ))}
                        {!hasRentPeriods && currentRentTerm && scope.canWrite && (
                          <Link className="button-link" to={rentSetupUrl(currentRentTerm.termId)}>
                            Set up rent schedule
                          </Link>
                        )}
                      </>
                    )}
                  </section>
                )}
                {(item.status === "executed" ||
                  (item.status === "void" && Boolean(depositAccount.data))) && (
                  <section aria-labelledby="lease-deposit-heading">
                    <h4 id="lease-deposit-heading">Security deposit</h4>
                    {depositAccount.isError ? (
                      <p role="alert">Security deposit details are unavailable.</p>
                    ) : depositAccount.isPending ? (
                      <p role="status">Checking the security deposit…</p>
                    ) : depositAccount.data ? (
                      <p>
                        Agreed {formatUsd(depositAccount.data.agreedAmount)} · Received{" "}
                        {formatUsd(depositAccount.data.activeReceivedAmount)}
                        {depositAccount.data.transferredInAmount &&
                          depositAccount.data.transferredInAmount !== "0.00" &&
                          ` · Transferred in ${formatUsd(depositAccount.data.transferredInAmount)}`}
                        {depositAccount.data.transferredOutAmount &&
                          depositAccount.data.transferredOutAmount !== "0.00" &&
                          ` · Transferred out ${formatUsd(depositAccount.data.transferredOutAmount)}`}
                        {depositAccount.data.activeRefundedAmount !== "0.00" &&
                          ` · Refunded ${formatUsd(depositAccount.data.activeRefundedAmount)}`}
                        {depositAccount.data.settlementStatus &&
                          ` · Settlement ${depositAccount.data.settlementStatus}`}
                        .
                      </p>
                    ) : hasDepositAgreement ? (
                      <p>
                        Agreed{" "}
                        {formatUsd(
                          ((item.terms.at(-1)?.agreedSecurityDepositMinor ?? 0) / 100).toFixed(2),
                        )}{" "}
                        · Received {formatUsd("0.00")}.
                      </p>
                    ) : (
                      <p>No security deposit agreed.</p>
                    )}
                  </section>
                )}
                {item.status !== "draft" && <LeaseRentCredit leaseId={id} />}
                {item.status === "executed" && !rentCoverage.isPending && (
                  <RentScheduleCheck
                    leaseId={id}
                    showManual={false}
                    upToDate={
                      rentCoverage.isSuccess &&
                      rentRows.length > 0 &&
                      rentRows.every(
                        (term) =>
                          term.hasPeriods &&
                          !term.hasGaps &&
                          (!term.firstUncoveredOn ||
                            term.firstUncoveredOn >
                              (actionReadiness?.effectiveLocalDate ??
                                new Date().toISOString().slice(0, 10))),
                      )
                    }
                  />
                )}
                {(canViewRent ||
                  depositAccount.isError ||
                  depositAccount.data ||
                  canSetUpDeposit) && (
                  <nav
                    className="lease-detail-actions lease-money-links"
                    aria-label="Lease transactions"
                  >
                    {canViewRent && (
                      <Link className="button-link" to={`/money?tab=rent&leaseId=${id}`}>
                        View rent
                      </Link>
                    )}
                    {item.status === "executed" &&
                      hasRentPeriods &&
                      currentRentTerm &&
                      scope.canWrite && (
                        <Link className="button-link" to={rentSetupUrl(currentRentTerm.termId)}>
                          Extend rent schedule
                        </Link>
                      )}
                    {(item.status === "executed" ||
                      (item.status === "void" && Boolean(depositAccount.data))) &&
                      (depositAccount.isError ? (
                        <button type="button" onClick={() => void depositAccount.refetch()}>
                          Retry security deposit
                        </button>
                      ) : depositAccount.data ? (
                        <Link
                          className="button-link"
                          to={
                            depositAccount.data.settlementId
                              ? `/money?record=settlement&id=${depositAccount.data.settlementId}`
                              : `/money?record=deposit&id=${depositAccount.data.id}`
                          }
                        >
                          {depositAccount.data.settlementId
                            ? "Review deposit settlement"
                            : "View security deposit"}
                        </Link>
                      ) : canSetUpDeposit ? (
                        <Link
                          className="button-link"
                          to={`/money?workflow=finance.deposit_receipt.create_for_lease&leaseId=${id}`}
                        >
                          Record deposit payment
                        </Link>
                      ) : null)}
                  </nav>
                )}
                {hasRentPeriods && (
                  <LeaseRentStatement
                    leaseId={id}
                    property={property.data?.displayName}
                    rental={space.data?.displayName}
                  />
                )}
              </section>
            )}
            {actionReadiness?.renewalOptionId &&
              actionReadiness.predecessorId &&
              ["executed", "ended", "terminated"].includes(item.status) && (
                <RenewalMoneyReview
                  lease={item}
                  predecessorId={actionReadiness.predecessorId}
                  rentSetup={
                    scope.canWrite &&
                    item.status === "executed" &&
                    !hasRentPeriods &&
                    currentRentTerm
                      ? rentSetupUrl(currentRentTerm.termId)
                      : undefined
                  }
                />
              )}
          </div>
        )}
      </LeaseLateFeesSection>
      {(eligibleRenewal || item.renewalOptions.length > 0) && (
        <details
          id="lease-renewals"
          className="lease-detail-section"
          open={item.renewalOptions.length > 0 ? true : undefined}
        >
          <summary>
            Renewal options{item.renewalOptions.length ? ` (${item.renewalOptions.length})` : ""}
          </summary>
          {eligibleRenewal && (
            <CommandLinks
              target={id}
              keys={["lease.renewal.add"]}
              title="Renewal actions"
              buttonLinks
              collapsible={false}
            />
          )}
          {!item.renewalOptions.length && <p>No renewal options recorded.</p>}
          {item.renewalOptions.map((option) => (
            <article
              className="child-record-card"
              key={option.id}
              id={`lease-renewal-${option.id}`}
            >
              <header className="child-record-heading">
                <h4>Renewal from {leaseDate(option.proposedStartsOn)}</h4>
                <span className="record-pill">
                  {option.status.replace(/^\w/, (letter) => letter.toUpperCase())}
                </span>
              </header>
              <ReadableFacts
                value={{
                  ...option,
                  proposedStartsOn: leaseDate(option.proposedStartsOn),
                  proposedLastCoveredOn: option.proposedEndsOn
                    ? leaseDate(leaseLastCoveredOn(option.proposedEndsOn)!)
                    : "No fixed end date",
                  noticeDueOn: option.noticeDueOn ? leaseDate(option.noticeDueOn) : null,
                  responseDueOn: option.responseDueOn ? leaseDate(option.responseDueOn) : null,
                  decidedOn: option.decidedOn ? leaseDate(option.decidedOn) : null,
                  decisionNotes: actionReadiness?.renewalDecisionNotes?.[option.id],
                }}
                fields={[
                  "proposedStartsOn",
                  "proposedLastCoveredOn",
                  "noticeDueOn",
                  "responseDueOn",
                  "decidedOn",
                  "notes",
                  "decisionNotes",
                ]}
              />
              {eligibleRenewal &&
                option.status === "exercised" &&
                actionReadiness &&
                !successor &&
                scope.canWrite && (
                  <Link
                    className="button-link"
                    to={`${workflowUrl("lease.create")}&renewalLeaseId=${id}&renewalOptionId=${option.id}`}
                  >
                    Create renewal draft
                  </Link>
                )}
              {eligibleRenewal && option.status === "open" && (
                <CommandLinks
                  target={id}
                  child={option.id}
                  keys={["lease.renewal.update", "lease.renewal.decide"]}
                  title={`Renewal ${option.proposedStartsOn}`}
                  asButtons
                  collapsible={false}
                />
              )}
              {eligibleRenewal &&
                option.status !== "open" &&
                actionReadiness &&
                successor?.renewalOptionId !== option.id && (
                  <CommandLinks
                    target={id}
                    child={option.id}
                    keys={["lease.renewal.decide"]}
                    labels={{ "lease.renewal.decide": "Correct renewal decision" }}
                    title="Renewal decision history"
                    asButtons
                    collapsible={false}
                  />
                )}
            </article>
          ))}
        </details>
      )}
      {(["executed", "ended", "terminated"].includes(item.status) ||
        Boolean(item.actualMoveOutOn) ||
        Boolean(terminations.data?.length)) && (
        <section
          id="move-out"
          className="lease-detail-section"
          aria-label="Move-out and lease ending"
        >
          <h3>
            {item.status === "ended" || item.status === "terminated"
              ? "Move-out recorded"
              : "Move-out and lease ending"}
          </h3>
          {item.status === "executed" && acceptedCase && !actionReadiness?.earlyMoveOutOn && (
            <p>
              An early termination agreement is already accepted.{" "}
              <Link to={`/leases/${id}#lease-termination-${acceptedCase.id}`}>
                Finish the accepted termination
              </Link>{" "}
              in Early termination requests below.
            </p>
          )}
          {item.status === "executed" && actionReadiness?.moveOutBlocker && (
            <p>
              {actionReadiness.moveOutBlocker}{" "}
              {successor ? (
                <Link to={`/leases/${successor.id}`}>View successor lease</Link>
              ) : (
                space.data && (
                  <Link to={`/properties/${space.data.propertyId}/units`}>
                    Review rental occupancy
                  </Link>
                )
              )}
            </p>
          )}
          {!closedLease && reviewAgreement && (
            <section aria-label="Termination money review">
              <h4>Termination money review</h4>
              <LeaseExitRentReview id={id} review={exitReview} />
            </section>
          )}
          {actionReadiness?.earlyMoveOutOn && (
            <p>
              First vacant day was {leaseDate(actionReadiness.earlyMoveOutOn)}.{" "}
              {acceptedCase ? (
                scope.canWrite ? (
                  <Link to={workflowUrl("lease.termination.complete", id, acceptedCase.id)}>
                    Complete the accepted termination using the recorded date
                  </Link>
                ) : (
                  <>
                    Accepted termination is ready to complete using the recorded date.{" "}
                    <Link to={`/leases/${id}#lease-termination-${acceptedCase.id}`}>
                      View accepted termination
                    </Link>
                  </>
                )
              ) : (
                <>
                  Termination is unresolved. The lease is still signed and rent follows the existing
                  terms. <Link to={`/leases/${id}#lease-termination`}>Review termination</Link>
                </>
              )}
            </p>
          )}
          {item.status === "executed" &&
            actionReadiness?.earlyMoveOutOn &&
            (moveOutCorrectionHelp ?? (
              <CommandLinks
                target={id}
                keys={["lease.correct_move_out"]}
                title="Early vacancy correction"
                asButtons
                collapsible={false}
              />
            ))}
          {(() => {
            const canStartTermination =
              item.status === "executed" &&
              terminations.isSuccess &&
              !terminations.data?.some(
                ({ status }) => !["withdrawn", "declined", "completed"].includes(status),
              ) &&
              !signedSuccessor;
            const canRecordEarlyMoveOut = Boolean(actionReadiness?.canRecordEarlyMoveOut);
            const canRecordLeaseEnd =
              item.status === "executed" &&
              terminations.isSuccess &&
              !acceptedCase &&
              !actionReadiness?.moveOutBlocker &&
              !continued &&
              (!actionReadiness?.earlyMoveOutOn ||
                (item.contractEndsOn && item.contractEndsOn <= actionReadiness.effectiveLocalDate));
            if (!canStartTermination && !canRecordEarlyMoveOut && !canRecordLeaseEnd) return null;
            const endDateNote =
              item.contractEndsOn &&
              actionReadiness &&
              item.contractEndsOn > actionReadiness.effectiveLocalDate
                ? `Tenant moved out at the end of the lease term (for move-out on or after ${leaseDate(item.contractEndsOn)}).`
                : "Tenant moved out at the end of the lease term.";
            return (
              <ul className="lease-ending-options">
                {canStartTermination && (
                  <li className="lease-ending-option">
                    <CommandLinks
                      target={id}
                      keys={["lease.termination.create"]}
                      title="Early termination actions"
                      labels={{ "lease.termination.create": "Start early termination" }}
                      buttonLinks
                      collapsible={false}
                    />
                    <p className="field-hint">
                      End the lease early by agreement (with optional fee or agreed exit date).
                    </p>
                  </li>
                )}
                {canRecordEarlyMoveOut && (
                  <li className="lease-ending-option">
                    <CommandLinks
                      target={id}
                      keys={["lease.early_move_out"]}
                      title="Early move-out actions"
                      buttonLinks
                      collapsible={false}
                    />
                    <p className="field-hint">
                      Tenant vacated early without an accepted termination agreement (marks unit
                      vacant while lease stays active).
                    </p>
                  </li>
                )}
                {canRecordLeaseEnd && (
                  <li className="lease-ending-option">
                    <CommandLinks
                      target={id}
                      keys={["lease.end"]}
                      title="Lease end actions"
                      labels={{ "lease.end": "Record lease end" }}
                      buttonLinks
                      collapsible={false}
                    />
                    <p className="field-hint">{endDateNote}</p>
                  </li>
                )}
              </ul>
            );
          })()}
          <TerminationCases
            lease={item}
            cases={terminations}
            signedSuccessor={signedSuccessor ? successor : undefined}
            earlyMoveOutRecorded={!!actionReadiness?.earlyMoveOutOn}
          />
          {closedLease && (
            <>
              {item.actualMoveOutOn && (
                <p>First vacant day was {leaseDate(item.actualMoveOutOn)}.</p>
              )}
              {moveOutCorrectionHelp ??
                (actionReadiness && (
                  <CommandLinks
                    target={id}
                    keys={["lease.correct_move_out"]}
                    title="Move-out correction"
                    asButtons
                    collapsible={false}
                  />
                ))}
              <p>
                {moveOutInspection?.status === "finalized" ||
                item.inspectionAttention.postMoveOut === "complete"
                  ? "Move-out inspection finalized. "
                  : moveOutInspection?.status === "draft"
                    ? "Move-out inspection in progress. "
                    : inspections.data
                      ? "Move-out inspection due. "
                      : ""}
                <Link to={`/leases/${id}#condition-reports`}>View inspections</Link>
              </p>
              <LeaseExitRentReview id={id} review={exitReview} />
              {exitReview.data &&
                (exitDeposit ? (
                  <p>
                    {exitDeposit.settlementStatus &&
                      `Deposit settlement ${exitDeposit.settlementStatus}. `}
                    <Link
                      id="move-out-deposit-record"
                      data-restore-record-focus
                      className="button-link"
                      to={
                        exitDeposit.settlementId
                          ? `/money?record=settlement&id=${exitDeposit.settlementId}`
                          : `/money?record=deposit&id=${exitDeposit.accountId}`
                      }
                    >
                      {exitDeposit.settlementId
                        ? "Review deposit settlement"
                        : "View security deposit"}
                    </Link>
                  </p>
                ) : !hasDepositAgreement ? (
                  <p>No security deposit was agreed.</p>
                ) : (
                  <p>
                    No security deposit payment recorded yet.{" "}
                    {scope.canWrite && (
                      <>
                        <Link
                          to={`/money?workflow=finance.deposit_receipt.create_for_lease&leaseId=${id}`}
                        >
                          Record deposit payment
                        </Link>
                        {" · "}
                        <Link
                          to={`/money?workflow=finance.deposit_settlement.create_for_lease&leaseId=${id}`}
                        >
                          Prepare deposit settlement
                        </Link>
                      </>
                    )}
                  </p>
                ))}
            </>
          )}
        </section>
      )}
      {item.notes && (
        <section className="lease-detail-section" aria-label="Lease notes">
          <h3>Notes</h3>
          <p className="lease-detail-text">{item.notes}</p>
        </section>
      )}
      {item.executedOn && <LeaseOperatingNotes lease={item} />}
      <InspectionList lease={item} />
      <LeaseDocuments leaseId={id} entityId={id} entityType="lease" files={item.files} />
      {(correctionKeys.length > 0 || item.status === "executed") && (
        <details className="lease-detail-section">
          <summary>Corrections and voiding</summary>
          {item.status === "executed" &&
            (readiness.isError ? (
              <button type="button" onClick={() => void readiness.refetch()}>
                Retry correction and void checks
              </button>
            ) : !actionReadiness ? (
              <p role="status">Checking available actions…</p>
            ) : (
              <>
                {actionReadiness.correctionBlocker && (
                  <div>
                    <p>Start date correction is unavailable. {actionReadiness.correctionBlocker}</p>
                    <div className="lease-detail-actions">
                      {renderBlockerSources(actionReadiness.correctionBlockerSources)}
                    </div>
                  </div>
                )}
                {actionReadiness.voidBlocker && (
                  <div>
                    <p>Voiding is unavailable. {actionReadiness.voidBlocker}</p>
                    <div className="lease-detail-actions">
                      {renderBlockerSources(actionReadiness.voidBlockerSources)}
                    </div>
                  </div>
                )}
              </>
            ))}
          <CommandLinks
            target={id}
            keys={correctionKeys}
            title="Corrections and voiding"
            labels={{ "lease.correct_start_date": "Correct start date" }}
            collapsible={false}
          />
        </details>
      )}
    </section>
  );
}

function LeaseOperatingNotes({ lease }: { lease: Lease }) {
  const { scope } = useWorkspace();
  const [open, setOpen] = useState(false);
  const notes = useInfiniteQuery({
    queryKey: scope.key("lease-operating-notes", lease.id, lease.leaseRevision),
    enabled: open,
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page: components["schemas"]["OperatingNotesPage"]) =>
      page.nextBefore ?? undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/operating-notes", {
          signal,
          params: { path: { lease_id: lease.id }, query: { before: pageParam } },
        }),
      ),
  });
  const writable = scope.canWrite && lease.status === "executed";
  const to = workflowUrl("lease.operating_note.record", lease.id);
  return (
    <section className="lease-detail-section" aria-label="Operating notes">
      <div className="lease-detail-section-heading">
        <h3>Operating notes</h3>
        {writable && (
          <Link to={to} className="button-link">
            Record operating note
          </Link>
        )}
      </div>
      <details onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary>Operating note history</summary>
        {notes.isPending && open && <p role="status">Loading operating notes…</p>}
        {notes.isError && (
          <p role="alert">
            Operating notes are unavailable.{" "}
            <button type="button" onClick={() => void notes.refetch()}>
              Retry
            </button>
          </p>
        )}
        {notes.isSuccess && notes.data.pages[0].items.length === 0 && (
          <p>No operating notes recorded.</p>
        )}
        {notes.data?.pages
          .flatMap((page) => page.items)
          .map((note) => (
            <article key={note.id} id={`operating-note-${note.id}`} className="child-record-card">
              <h4>
                {label(note.category)} · {leaseDate(note.effectiveOn)}
              </h4>
              {note.superseded && <p>Superseded</p>}
              <p>{note.note}</p>
              {note.supersedesId &&
                (notes.data?.pages.some((page) =>
                  page.items.some((row) => row.id === note.supersedesId),
                ) ? (
                  <Link to={`/leases/${lease.id}#operating-note-${note.supersedesId}`}>
                    View original note
                  </Link>
                ) : (
                  <p>Corrects an earlier note. Load older notes to see the original.</p>
                ))}
              <MoneyFacts
                value={{ ...note, recordedAt: formatHomeTime(note.recordedAt) }}
                fields={["sourceReference", "recordedAt", "correctionReason"]}
              />
              {writable && !note.superseded && (
                <Link to={`${to}&supersedesId=${note.id}`}>Correct operating note</Link>
              )}
            </article>
          ))}
        {notes.hasNextPage && (
          <button
            type="button"
            disabled={notes.isFetchingNextPage}
            onClick={() => void notes.fetchNextPage()}
          >
            Load older notes
          </button>
        )}
      </details>
    </section>
  );
}

function useLeaseParticipantNames(lease: Lease | undefined) {
  const { scope } = useWorkspace();
  const ids = [...new Set(lease?.participants.map((item) => item.tenantPartyId))].sort();
  return useQuery({
    queryKey: scope.key("lease-participant-names", ids.join(",")),
    enabled: ids.length > 0,
    retry: false,
    queryFn: ({ signal }) => partyNames(ids, signal),
  });
}

function LeaseRenewalContextBanner({ lease }: { lease: Lease }) {
  const { space, property } = useLeaseSpaceContext(lease.spaceId);
  const names = useLeaseParticipantNames(lease);
  const orderedParticipants = sortLeaseParticipants(lease.participants, names.data);
  const participantSummaries = orderedParticipants
    .map((p) => {
      const name = names.data?.get(p.tenantPartyId);
      return name ? `${name} (${participantRoleLabel(p.participantRole)})` : null;
    })
    .filter((entry): entry is string => Boolean(entry));
  const lastDay = leaseLastCoveredOn(lease.contractEndsOn);
  const termText = lastDay
    ? `${leaseDate(lease.contractStartsOn)} – ${leaseDate(lastDay)}`
    : `${leaseDate(lease.contractStartsOn)} · Month-to-month`;

  return (
    <section className="record-detail-panel lease-renewal-context" aria-label="Lease summary">
      <dl className="money-facts">
        <div>
          <dt>Rental</dt>
          <dd>
            {property.data?.displayName && space.data?.displayName
              ? `${property.data.displayName} · ${space.data.displayName}`
              : (space.data?.displayName ?? property.data?.displayName ?? "Loading…")}
          </dd>
        </div>
        <div>
          <dt>{orderedParticipants.length > 1 ? "Participants" : "Tenant"}</dt>
          <dd>
            {participantSummaries.length > 0
              ? participantSummaries.join(", ")
              : names.isPending
                ? "Loading…"
                : "No tenant recorded"}
          </dd>
        </div>
        <div>
          <dt>Current term</dt>
          <dd>{termText}</dd>
        </div>
      </dl>
    </section>
  );
}

function LeaseParticipants({ lease }: { lease: Lease }) {
  const names = useLeaseParticipantNames(lease);
  const { hash } = useLocation();
  const focusParticipant = useCallback((row: HTMLLIElement | null) => {
    row?.focus({ preventScroll: true });
    row?.scrollIntoView({ block: "nearest" });
  }, []);
  return (
    <section className="lease-detail-panel" aria-label="Lease participants">
      <div className="lease-detail-section-heading">
        <h3>Tenants and other participants</h3>
        {lease.status === "draft" && (
          <CommandLinks
            target={lease.id}
            keys={["lease.participant.add"]}
            title="Participant actions"
            labels={{ "lease.participant.add": "Add participant" }}
            buttonLinks
            collapsible={false}
          />
        )}
      </div>
      {names.error && (
        <p role="alert">Participant names are unavailable. You can still open tenant details.</p>
      )}
      {!lease.participants.length && <p>No participants added yet.</p>}
      <ul className="lease-participants">
        {sortLeaseParticipants(lease.participants, names.data).map((item) => (
          <li
            key={item.id}
            id={`lease-participant-${item.id}`}
            tabIndex={-1}
            ref={hash === `#lease-participant-${item.id}` ? focusParticipant : undefined}
          >
            <div className="lease-detail-section-heading">
              <div>
                <Link to={`/tenants?identity=${item.tenantPartyId}`}>
                  {names.data?.get(item.tenantPartyId) ??
                    (names.isPending ? "Loading name…" : "View tenant details")}
                </Link>
                <p>{participantRoleLabel(item.participantRole)}</p>
              </div>
              {lease.status === "draft" && (
                <CommandLinks
                  target={lease.id}
                  child={item.id}
                  keys={["lease.participant.update", "lease.participant.remove"]}
                  labels={{
                    "lease.participant.update": "Edit participant",
                    "lease.participant.remove": "Remove participant",
                  }}
                  title={`Participant actions for ${names.data?.get(item.tenantPartyId) ?? "tenant"}`}
                  buttonLinks
                  collapsible={false}
                />
              )}
            </div>
            <p className="lease-detail-note">
              From {leaseDate(item.startsOn)}
              {item.endsOn
                ? ` through ${leaseDate(leaseLastCoveredOn(item.endsOn)!)}`
                : " · Ongoing"}
            </p>
            {item.notes && <p className="lease-detail-text">{item.notes}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function LeaseSpaceContext({ spaceId }: { spaceId: string }) {
  const { space, property } = useLeaseSpaceContext(spaceId);
  return (
    <section aria-label="Lease property" className="lease-detail-context">
      {space.isPending && <p role="status">Loading property…</p>}
      {space.error && (
        <p role="alert">Property information is unavailable. Lease records remain available.</p>
      )}
      {space.data && (
        <p>
          <Link to={`/properties/${space.data.propertyId}/overview`}>
            {property.data?.displayName ?? "View property"}
          </Link>{" "}
          ·{" "}
          <Link
            id={`lease-rental-link-${spaceId}`}
            data-restore-record-focus
            to={`/properties/${space.data.propertyId}/units#rental-${spaceId}`}
          >
            {space.data.displayName}
          </Link>
        </p>
      )}
    </section>
  );
}

function useLeaseTerminationCases(leaseId: string) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("lease-termination", leaseId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/termination-cases", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
}

function TerminationCases({
  lease,
  cases,
  signedSuccessor,
  earlyMoveOutRecorded,
}: {
  lease: Lease;
  cases: ReturnType<typeof useLeaseTerminationCases>;
  signedSuccessor?: components["schemas"]["LeaseSuccessor"];
  earlyMoveOutRecorded: boolean;
}) {
  const { scope } = useWorkspace();
  const location = useLocation();
  const closed = (status: string) => ["withdrawn", "declined", "completed"].includes(status);
  const orderedCases = cases.data
    ?.slice()
    .sort((left, right) => Number(closed(left.status)) - Number(closed(right.status)));
  return (
    <section id="lease-termination" aria-label="Termination requests" className="lease-termination">
      <details
        open={
          location.hash.startsWith("#lease-termination") ||
          earlyMoveOutRecorded ||
          cases.isPending ||
          !!cases.error ||
          !!cases.data?.length ||
          undefined
        }
      >
        <summary>
          Early termination requests{cases.data?.length ? ` (${cases.data.length})` : ""}
        </summary>
        {cases.isPending && <p role="status">Loading termination requests…</p>}
        {cases.error && (
          <div role="alert">
            <p>Termination requests are unavailable. {cases.error.message}</p>
            <button type="button" onClick={() => void cases.refetch()}>
              Retry termination requests
            </button>
          </div>
        )}
        {cases.data?.length === 0 && <p>No early termination requests recorded.</p>}
        {orderedCases?.map((item) => {
          const content = (
            <article
              id={`lease-termination-${item.id}`}
              className="child-record-card termination-case"
            >
              <header className="child-record-heading">
                <h4>Requested end: {leaseDate(item.requestedTerminationOn)}</h4>
                <span className="record-pill">
                  {item.status
                    .replaceAll("_", " ")
                    .replace(/^\w/, (letter) => letter.toUpperCase())}
                </span>
              </header>
              <ReadableFacts
                value={{
                  ...item,
                  reason: item.reason
                    .replaceAll("_", " ")
                    .replace(/^\w/, (letter) => letter.toUpperCase()),
                  noticeReceivedOn: item.noticeReceivedOn ? leaseDate(item.noticeReceivedOn) : null,
                  requestedTerminationOn: leaseDate(item.requestedTerminationOn),
                  expectedMoveOutOn: leaseDate(item.expectedMoveOutOn),
                  agreedTerminationOn: item.agreedTerminationOn
                    ? leaseDate(item.agreedTerminationOn)
                    : null,
                  acceptedOn: item.acceptedOn ? leaseDate(item.acceptedOn) : null,
                  firstVacantDay: item.completedOn ? leaseDate(item.completedOn) : null,
                }}
                fields={[
                  "reason",
                  "noticeReceivedOn",
                  "requestedTerminationOn",
                  "expectedMoveOutOn",
                  "agreedTerminationOn",
                  "acceptedOn",
                  "firstVacantDay",
                  "tenantExplanation",
                  "contractClauseReference",
                  "operatorNotes",
                ]}
              />
              {lease.status === "executed" &&
                item.status === "proposed" &&
                signedSuccessor &&
                item.proposals.some((proposal) => proposal.status === "open") && (
                  <p>
                    A signed successor follows this lease. If the successor was scheduled in error,
                    review its void action before accepting termination. If it has started, use the
                    lease that owns occupancy on the move-out date.{" "}
                    <Link to={`/leases/${signedSuccessor.id}`}>Review signed successor</Link>
                  </p>
                )}
              {lease.status === "executed" && (
                <CommandLinks
                  target={lease.id}
                  child={item.id}
                  keys={
                    item.status === "accepted"
                      ? [
                          "lease.termination.complete",
                          "lease.termination.proposal.add",
                          ...(!signedSuccessor &&
                          item.proposals.some((proposal) => proposal.status === "open")
                            ? ["lease.termination.proposal.accept"]
                            : []),
                          "lease.termination.transition",
                        ]
                      : ["requested", "under_review", "proposed"].includes(item.status)
                        ? [
                            "lease.termination.proposal.add",
                            ...(!signedSuccessor &&
                            item.proposals.some((proposal) => proposal.status === "open")
                              ? ["lease.termination.proposal.accept"]
                              : []),
                            "lease.termination.transition",
                          ]
                        : []
                  }
                  labels={
                    item.status === "accepted"
                      ? {
                          "lease.termination.proposal.add": "Propose replacement agreement",
                          "lease.termination.proposal.accept": "Accept replacement agreement",
                          "lease.termination.transition": "Record rescission",
                        }
                      : {}
                  }
                  title={`Termination actions ${item.requestedTerminationOn}`}
                  asButtons
                  collapsible={false}
                />
              )}
              {scope.canWrite &&
                lease.status === "executed" &&
                ["requested", "under_review", "proposed"].includes(item.status) && (
                  <nav className="workflow-actions-inline" aria-label="Request decisions">
                    {(item.status === "requested"
                      ? ["under_review", "declined", "withdrawn"]
                      : ["declined", "withdrawn"]
                    ).map((decision) => (
                      <Link
                        key={decision}
                        to={`${workflowUrl("lease.termination.transition", lease.id, item.id)}&decision=${decision}`}
                      >
                        {decision === "under_review"
                          ? "Mark under review"
                          : decision === "declined"
                            ? "Decline request"
                            : "Withdraw request"}
                      </Link>
                    ))}
                  </nav>
                )}
              {scope.canWrite &&
                lease.status === "executed" &&
                item.status === "accepted" &&
                item.proposals.some((proposal) => proposal.status === "open") && (
                  <Link
                    to={`${workflowUrl("lease.termination.transition", lease.id, item.id)}&decision=withdraw-replacement`}
                  >
                    Withdraw replacement proposal
                  </Link>
                )}
              {item.proposals
                .slice()
                .reverse()
                .map((p) => {
                  const details = (
                    <section className="termination-proposal" key={p.id}>
                      <header className="child-record-heading">
                        <h5>Proposal {p.proposalVersion}</h5>
                        <span className="record-pill">
                          {p.status
                            .replaceAll("_", " ")
                            .replace(/^\w/, (letter) => letter.toUpperCase())}
                        </span>
                      </header>
                      <MoneyFacts
                        value={{
                          ...p,
                          proposedTerminationOn: leaseDate(p.proposedTerminationOn),
                          expectedMoveOutOn: leaseDate(p.expectedMoveOutOn),
                          rentResponsibilityEndsOn: p.rentResponsibilityEndsOn
                            ? leaseDate(p.rentResponsibilityEndsOn)
                            : leaseDate(p.proposedTerminationOn),
                          responseDueOn: p.responseDueOn ? leaseDate(p.responseDueOn) : null,
                          decidedOn: p.decidedOn ? leaseDate(p.decidedOn) : null,
                          ...(p.feeWaived ? { feeStatus: "Waived" } : {}),
                        }}
                        labels={{
                          terminationFeeMinor: "Termination fee",
                          feeStatus: "Termination fee",
                          proposedTerminationOn: "Proposed lease end",
                          rentResponsibilityEndsOn: "Rent responsibility through",
                        }}
                        fields={[
                          "proposedTerminationOn",
                          "expectedMoveOutOn",
                          "rentResponsibilityEndsOn",
                          p.feeWaived ? "feeStatus" : "terminationFeeMinor",
                          "replacementTenantCondition",
                          "accessArrangement",
                          "otherTerms",
                          "responseDueOn",
                          "decidedOn",
                        ]}
                      />
                    </section>
                  );
                  return ["open", "accepted"].includes(p.status) ? (
                    <div key={p.id}>{details}</div>
                  ) : (
                    <details key={p.id}>
                      <summary>Proposal {p.proposalVersion} history</summary>
                      {details}
                    </details>
                  );
                })}
              <LeaseDocuments
                leaseId={lease.id}
                entityId={item.id}
                entityType="lease_termination_case"
                files={item.files}
              />
              <History
                kind="lease_termination_case"
                id={item.id}
                snapshotFields={[
                  "status",
                  "agreedTerminationOn",
                  "expectedMoveOutOn",
                  "acceptedOn",
                ]}
              />
            </article>
          );
          return closed(item.status) ? (
            <details key={item.id}>
              <summary>
                {item.status === "withdrawn" && item.acceptedOn ? "Rescinded" : label(item.status)}{" "}
                request · {leaseDate(item.requestedTerminationOn)}
              </summary>
              {content}
            </details>
          ) : (
            <div key={item.id}>{content}</div>
          );
        })}
      </details>
    </section>
  );
}

function DraftRentalReview({ values }: { values: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const rental = typeof values.spaceId === "string" ? values.spaceId : undefined;
  const predecessor = values.predecessorLeaseId;
  const leases = useQuery({
    queryKey: scope.key("lease-draft-rental-review", rental),
    enabled: !!rental,
    retry: false,
    queryFn: async ({ signal }) =>
      choicePages(async (cursor) =>
        readResult(
          await api.GET("/api/leases/directory", {
            signal,
            params: { query: { cursor, spaceId: rental, limit: 25 } },
          }),
        ),
      ),
  });
  const start = typeof values.occupancyStartsOn === "string" ? values.occupancyStartsOn : "";
  const end = typeof values.contractEndsOn === "string" ? values.contractEndsOn : "";
  const candidates = leases.data?.items.filter(
    (item) =>
      item.id !== predecessor &&
      (item.status === "draft" ||
        (item.status === "executed" &&
          !!start &&
          (!item.contractEndsOn || start < item.contractEndsOn) &&
          (!end || item.occupancyStartsOn < end))),
  );
  if (leases.isError) return <p>Other leases on this rental could not be checked.</p>;
  if (!candidates?.length) return null;
  return (
    <section className="space-archive-notice" aria-label="Other leases for this rental" role="note">
      <h3>Review existing leases for this rental</h3>
      <ul>
        {candidates.map((item) => (
          <li key={item.id}>
            <Link to={`/leases/${item.id}`}>
              {item.status === "draft" ? "Draft lease" : "Signed lease"} from{" "}
              {leaseDate(item.contractStartsOn)}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function LeaseCommand() {
  const { completed, onSaved } = useSaveCompletion();
  const validFee = useRef(true);
  const focusOccupancyReview = useCallback((heading: HTMLHeadingElement | null) => {
    heading?.focus();
  }, []);
  const [params] = useSearchParams();
  const location = useLocation();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"))!;
  const target = params.get("target") ?? undefined;
  const { scope } = useWorkspace();
  const [session] = useState(() => crypto.randomUUID());
  const [browserToday] = useState(() => {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  });
  const { resume, recovery, child } = useWorkflowRecovery(definition);
  const prefillTenantId =
    definition.formKey === "lease.create" && !resume
      ? (params.get("tenantPartyId") ?? undefined)
      : undefined;
  const prefillTenant = useQuery({
    queryKey: scope.key("lease-draft-origin-tenant", prefillTenantId),
    enabled: !!prefillTenantId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/tenants/{party_id}", {
          params: { path: { party_id: prefillTenantId! } },
          signal,
        }),
      ),
  });
  const correctNoteId =
    definition.formKey === "lease.operating_note.record"
      ? scalar(recovery.data?.payload.supersedesId) || params.get("supersedesId")
      : null;
  const checkingNoteReceipt = !!(
    recovery.data?.receipt || recovery.data?.status === "outcome_unknown"
  );
  const originalNote = useQuery({
    queryKey: scope.key("lease-operating-note", target, correctNoteId),
    enabled: !!target && !!correctNoteId && (!resume || recovery.isSuccess),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/operating-notes/{note_id}", {
          signal,
          params: { path: { lease_id: target!, note_id: correctNoteId! } },
        }),
      ),
  });
  const recoveredOrigin = recovery.data?.payload.predecessorLeaseId;
  const recoveredOption = recovery.data?.payload.renewalOptionId;
  const renewalOptionId =
    typeof recoveredOption === "string" ? recoveredOption : params.get("renewalOptionId");
  const renewalLeaseId = params.get("renewalLeaseId");
  const priorId =
    typeof recoveredOrigin === "string"
      ? recoveredOrigin
      : (renewalLeaseId ?? params.get("replacesLeaseId") ?? undefined);

  const editingExistingDates =
    definition.formKey === "lease.patch" &&
    !!target &&
    record(location.state).returnTo === workflowUrl("lease.execute", target);
  const savedPatchPayload = recovery.data?.payload;
  const savedPolicyOnly =
    !!savedPatchPayload &&
    leasePolicyKeys.some((key) => key in savedPatchPayload) &&
    !["contractStartsOn", "contractEndsOn", "occupancyStartsOn", "notes"].some(
      (key) => key in savedPatchPayload,
    );
  const editingPolicies =
    definition.formKey === "lease.patch" &&
    (params.get("section") === "policies" || savedPolicyOnly);
  const signing = definition.formKey === "lease.execute";
  const closing = [
    "lease.end",
    "lease.terminate",
    "lease.early_move_out",
    "lease.termination.complete",
    "lease.correct_move_out",
  ].includes(definition.formKey);
  const reviewingAcceptance = definition.formKey === "lease.termination.proposal.accept";
  const terminationWorkflow = definition.formKey.startsWith("lease.termination.");
  const completingTermination = definition.formKey === "lease.termination.complete";
  const priorLease = useQuery({
    queryKey: scope.key("lease-prior-source", session, priorId),
    enabled: definition.formKey === "lease.create" && !!priorId,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: priorId! } },
        }),
      ),
  });
  const source = useQuery({
    queryKey: scope.key("lease-command-source", session, target),
    enabled: !!target,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: target! } },
        }),
      );
      const spaceResponse = await api.GET("/api/spaces/{space_id}/status", {
        signal,
        params: { path: { space_id: lease.spaceId } },
      });
      const requiresSpace = "expectedRevision" in (definition.schema.properties ?? {});
      const space = requiresSpace ? readResult(spaceResponse) : (spaceResponse.data ?? null);
      const cases =
        definition.childKey === "caseId"
          ? readResult(
              await api.GET("/api/leases/{lease_id}/termination-cases", {
                signal,
                params: { path: { lease_id: target! } },
              }),
            )
          : [];
      const readiness =
        signing || closing || terminationWorkflow
          ? readResult(
              await api.GET("/api/leases/{lease_id}/action-readiness", {
                signal,
                params: { path: { lease_id: target! } },
              }),
            )
          : null;
      return { lease, space, cases, readiness };
    },
  });
  const proposedForReview = reviewingAcceptance
    ? source.data?.cases
        .find((item) => item.id === child)
        ?.proposals.find((item) => item.status === "open")
    : undefined;
  const draftParticipantNames = useLeaseParticipantNames(
    definition.formKey === "lease.patch" ? source.data?.lease : undefined,
  );
  const terminationMoney = useLeaseExitReview(
    target ?? "",
    source.data?.lease,
    (!!proposedForReview || completingTermination) && !completed,
    proposedForReview?.rentResponsibilityEndsOn ?? proposedForReview?.proposedTerminationOn,
  );
  if (!definition.formKey.startsWith("lease."))
    return <p role="alert">Unsupported Leasing workflow.</p>;
  if (definition.sourceKind && !target) return <p role="alert">Open a lease to use this action.</p>;
  if (
    (target && source.isPending) ||
    (resume && recovery.isPending) ||
    (definition.formKey === "lease.create" && !!priorId && priorLease.isPending) ||
    (!!correctNoteId && !checkingNoteReceipt && originalNote.isPending && !recovery.error)
  )
    return <p role="status">Loading lease…</p>;
  if (
    source.error ||
    recovery.error ||
    priorLease.error ||
    (originalNote.error && !checkingNoteReceipt)
  ) {
    const failed = [source, recovery, priorLease, originalNote].filter((query) => query.isError);
    const retry = () => {
      void Promise.all(failed.map((query) => query.refetch()));
    };
    return (
      <section className="record-detail-panel">
        <p role="alert">
          {priorLease.error
            ? "The prior lease is unavailable. "
            : "Lease information is unavailable. "}
          {source.error?.message ??
            recovery.error?.message ??
            priorLease.error?.message ??
            originalNote.error?.message}
        </p>
        <div className="lease-detail-actions">
          <button type="button" onClick={retry}>
            Retry loading lease information
          </button>
          {target || priorId ? (
            <Link to={`/leases/${target ?? priorId}`}>Back to lease</Link>
          ) : (
            <Link to="/leasing">Back to Leasing</Link>
          )}
          {resume && <Link to="/settings/recovery">Unfinished forms</Link>}
        </div>
      </section>
    );
  }
  if (originalNote.data?.superseded && !checkingNoteReceipt && !completed)
    return (
      <section>
        <p role="alert">This operating note already has a correction.</p>
        <Link to={`/leases/${target}`}>Back to lease</Link>
      </section>
    );
  const renewal = priorLease.data?.renewalOptions.find(
    (option) => option.id === renewalOptionId && option.status === "exercised",
  );
  if (renewalOptionId && !renewal)
    return <p role="alert">Choose an exercised renewal option from the original lease.</p>;
  const lease = source.data?.lease;
  const readiness = source.data?.readiness;
  const localToday =
    readiness?.effectiveLocalDate ?? source.data?.space?.effectiveLocalDate ?? browserToday;
  const historicalSigning =
    signing && !!lease && !!readiness && lease.occupancyStartsOn < readiness.effectiveLocalDate;
  const currentOccupancy = source.data?.space?.currentOccupancy;
  const manualVacancy =
    currentOccupancy?.sourceKind === "manual" && currentOccupancy.occupancyStatus === "vacant"
      ? currentOccupancy
      : undefined;
  const selected =
    definition.childKey === "participantId"
      ? lease?.participants.find((p) => p.id === child)
      : definition.childKey === "optionId"
        ? lease?.renewalOptions.find((o) => o.id === child)
        : source.data?.cases.find((c) => c.id === child);
  const savedAttempt = recovery.data;
  const canRecoverMissingChild = !!(
    savedAttempt &&
    savedAttempt.formKey === definition.formKey &&
    savedAttempt.sourceId === target &&
    definition.childKey &&
    savedAttempt.payload[definition.childKey] === child &&
    ((savedAttempt.status === "outcome_unknown" && savedAttempt.attemptKey) || savedAttempt.receipt)
  );
  if (definition.childKey && !selected && !canRecoverMissingChild)
    return <p role="alert">This record does not belong to the selected lease.</p>;
  const initial: Record<string, unknown> = {
    ...(source.data?.space && "expectedRevision" in (definition.schema.properties ?? {})
      ? { expectedRevision: source.data.space.revision }
      : {}),
  };
  const facts = definition.formKey === "lease.term.replace" ? lease?.terms[0] : (selected ?? lease);
  if (/patch|update|replace/.test(definition.formKey))
    for (const key of Object.keys(definition.schema.properties ?? {}))
      if (key in record(facts) && !key.startsWith("expected") && record(facts)[key] !== null)
        initial[key] = record(facts)[key];
  if (definition.formKey === "lease.operating_note.record") {
    initial.effectiveOn = originalNote.data?.effectiveOn ?? localToday;
    initial.supersedesId = correctNoteId || undefined;
    if (originalNote.data) {
      initial.category = originalNote.data.category;
      initial.note = originalNote.data.note;
      initial.sourceReference = originalNote.data.sourceReference ?? undefined;
    }
  }
  if (signing && !historicalSigning) {
    initial.executedOn = localToday;
  }
  if (definition.formKey === "lease.end" && readiness?.earlyMoveOutOn) {
    initial.actualMoveOutOn = readiness.earlyMoveOutOn;
  }
  if (definition.formKey === "lease.correct_start_date" && lease) {
    initial.contractStartsOn = lease.contractStartsOn;
    initial.occupancyStartsOn = lease.occupancyStartsOn;
  }
  if (definition.formKey === "lease.renewal.add" && lease?.contractEndsOn) {
    initial.proposedStartsOn = lease.contractEndsOn;
  }
  const selectedOption =
    definition.childKey === "optionId"
      ? lease?.renewalOptions.find((option) => option.id === child)
      : undefined;
  const correctingDecision = !!selectedOption && selectedOption.status !== "open";
  if (definition.formKey === "lease.renewal.decide") {
    initial.decidedOn = selectedOption?.decidedOn ?? localToday;
    if (correctingDecision) initial.status = selectedOption.status;
  }
  const selectedCase =
    definition.childKey === "caseId" ? source.data?.cases.find((c) => c.id === child) : undefined;
  const openProposals = selectedCase?.proposals.filter((p) => p.status === "open") ?? [];
  const proposalChoices = openProposals.map((p) => ({
    id: p.id,
    label: `Proposal ${p.proposalVersion} · ends ${leaseDate(p.proposedTerminationOn)}${p.otherTerms ? ` · ${p.otherTerms}` : ""}`,
  }));
  if (definition.formKey === "lease.termination.create") {
    initial.noticeReceivedOn = localToday;
  }
  if (definition.formKey === "lease.termination.proposal.add" && selectedCase) {
    const effective = selectedCase.proposals.find((proposal) => proposal.status === "accepted");
    if (effective)
      for (const key of Object.keys(definition.schema.properties ?? {}))
        if (record(effective)[key] != null) initial[key] = record(effective)[key];
    initial.proposedTerminationOn =
      effective?.proposedTerminationOn ?? selectedCase.requestedTerminationOn;
    initial.expectedMoveOutOn = effective?.expectedMoveOutOn ?? selectedCase.expectedMoveOutOn;
    initial.rentResponsibilityEndsOn =
      effective?.rentResponsibilityEndsOn ?? initial.proposedTerminationOn;
  }
  if (definition.formKey === "lease.termination.proposal.accept") {
    initial.acceptedOn = localToday;
    const latestProposal = openProposals.at(-1);
    if (latestProposal) initial.proposalId = latestProposal.id;
  }
  if (
    (definition.formKey === "lease.termination.complete" || definition.formKey === "lease.end") &&
    readiness?.earlyMoveOutOn
  ) {
    initial.actualMoveOutOn = readiness.earlyMoveOutOn;
  }
  const withdrawingReplacement =
    definition.formKey === "lease.termination.transition" &&
    (params.get("decision") === "withdraw-replacement" ||
      recovery.data?.payload.status === "withdraw_replacement");
  const rescinding =
    !withdrawingReplacement &&
    definition.formKey === "lease.termination.transition" &&
    selectedCase?.status === "accepted";
  const statusDecision = params.get("decision") ?? recovery.data?.payload.status;
  const directedDecision =
    definition.formKey === "lease.termination.transition" &&
    !rescinding &&
    !withdrawingReplacement &&
    (statusDecision === "under_review" ||
      statusDecision === "declined" ||
      statusDecision === "withdrawn")
      ? statusDecision
      : undefined;
  if (directedDecision) initial.status = directedDecision;
  if (withdrawingReplacement) initial.status = "withdraw_replacement";
  if (rescinding) initial.status = "withdrawn";
  const moveOutCorrection = definition.formKey === "lease.correct_move_out";
  const recordedVacancy = readiness?.earlyMoveOutOn ?? lease?.actualMoveOutOn;
  if (moveOutCorrection && recordedVacancy) initial.actualMoveOutOn = recordedVacancy;
  const exitBlocker = moveOutCorrection
    ? readiness?.moveOutCorrectionBlocker
    : reviewingAcceptance && readiness?.successor && readiness.successor.status !== "draft"
      ? "Review the signed successor before accepting termination."
      : closing
        ? readiness?.moveOutBlocker
        : undefined;
  const prior = priorLease.data;
  const handoffDay = renewal
    ? prior?.contractEndsOn === renewal.proposedStartsOn
      ? leaseLastCoveredOn(renewal.proposedStartsOn)
      : renewal.proposedStartsOn
    : null;
  const priorTerm = renewal
    ? prior?.terms.find(
        (term) =>
          handoffDay &&
          term.effectiveOn <= handoffDay &&
          (!term.endsOn || handoffDay < term.endsOn),
      )
    : prior?.terms[0];
  if (prefillTenantId && prefillTenant.isPending) {
    return (
      <>
        <ParentBackLink to={`/tenants?identity=${prefillTenantId}`} />
        <p role="status">Loading tenant for this lease draft…</p>
      </>
    );
  }
  if (definition.formKey === "lease.create") {
    Object.assign(initial, {
      spaceId: prior?.spaceId ?? params.get("spaceId") ?? undefined,
      ...(prior ? { predecessorLeaseId: prior.id } : {}),
      ...(renewal ? { renewalOptionId: renewal.id } : {}),
      leaseKind: prior?.leaseKind,
      contractStartsOn: renewal?.proposedStartsOn ?? prior?.contractStartsOn,
      contractEndsOn: renewal ? renewal.proposedEndsOn : prior?.contractEndsOn,
      occupancyStartsOn: renewal?.proposedStartsOn ?? prior?.occupancyStartsOn,
      ...(prior?.notes && !renewal ? { notes: prior.notes } : {}),
      ...(prior && priorTerm && (renewal || prior.status === "void")
        ? Object.fromEntries(
            leasePolicyKeys
              .filter((key) => !["policyNotes", "earlyTerminationTerms"].includes(key))
              .map((key) => [key, record(prior)[key]]),
          )
        : {}),
      initialTerm: priorTerm
        ? {
            baseRentMinor: priorTerm.baseRentMinor,
            currencyCode: priorTerm.currencyCode,
            paymentFrequency: priorTerm.paymentFrequency,
            ...(priorTerm.paymentDueDay != null ? { paymentDueDay: priorTerm.paymentDueDay } : {}),
            agreedSecurityDepositMinor: priorTerm.agreedSecurityDepositMinor,
            ...(priorTerm.recurringCharges?.length
              ? {
                  recurringCharges: priorTerm.recurringCharges.map((rc) => ({
                    chargeKind: rc.chargeKind,
                    label: rc.label,
                    amountMinor: rc.amountMinor,
                    prorate: rc.prorate,
                  })),
                }
              : {}),
            ...(renewal || prior?.status === "void"
              ? Object.fromEntries(
                  leaseTermClauseKeys
                    .filter(
                      (key) =>
                        key !== "endOfTermBehavior" ||
                        !!(renewal ? renewal.proposedEndsOn : prior?.contractEndsOn),
                    )
                    .map((key) => [key, record(priorTerm)[key] ?? undefined]),
                )
              : {}),
          }
        : {
            currencyCode: "USD",
            paymentFrequency: "monthly",
            paymentDueDay: 1,
            agreedSecurityDepositMinor: 0,
          },
      participants: prior?.participants.length
        ? prior.participants
            .filter(
              (p) =>
                !renewal ||
                (p.startsOn <= renewal.proposedStartsOn &&
                  (!p.endsOn || p.endsOn >= renewal.proposedStartsOn)),
            )
            .map((p) => ({
              tenantPartyId: p.tenantPartyId,
              participantRole: p.participantRole,
              startsOn: renewal?.proposedStartsOn ?? p.startsOn,
              ...(!renewal && p.endsOn ? { endsOn: p.endsOn } : {}),
              ...(p.notes ? { notes: p.notes } : {}),
            }))
        : [
            {
              tenantPartyId: prefillTenant.data?.profile.archivedAt
                ? undefined
                : prefillTenant.data?.id,
            },
          ],
    });
  }
  return (
    <>
      {prefillTenantId &&
        !completed &&
        (prefillTenant.isError || prefillTenant.data?.profile.archivedAt) && (
          <p role="status">
            The starting tenant is unavailable for a new lease. Choose an active tenant below.
          </p>
        )}
      {originalNote.data && !completed && (
        <section className="record-detail-panel" aria-label="Original operating note">
          <h3>Original operating note</h3>
          <p>{originalNote.data.note}</p>
          <MoneyFacts
            value={originalNote.data}
            fields={["category", "effectiveOn", "sourceReference"]}
          />
        </section>
      )}
      {lease && !completed && <LeaseRenewalContextBanner lease={lease} />}
      {definition.formKey === "lease.create" && renewal && !completed && (
        <section className="record-detail-panel" aria-label="Renewal terms">
          {priorTerm ? (
            <>
              <p>
                Review the suggested clauses from the prior lease term dated{" "}
                {leaseDate(priorTerm.effectiveOn)}.
              </p>
              {priorTerm.depositRuleReference && (
                <p>Deposit clause: {priorTerm.depositRuleReference}</p>
              )}
              {!renewal.proposedEndsOn && priorTerm.endOfTermBehavior && (
                <p>
                  The prior lease’s fixed-end clause was omitted because this draft has no end date.
                </p>
              )}
            </>
          ) : (
            <p>
              No prior lease term covers the handoff date. Enter the renewal terms from the
              agreement.
            </p>
          )}
        </section>
      )}
      {readiness?.continuityStartsOn && readiness.predecessorId && !completed && (
        <section className="record-detail-panel" aria-label="Renewal occupancy handoff">
          <p>
            Occupancy moves from the{" "}
            <Link to={`/leases/${readiness.predecessorId}`}>prior lease</Link> to this lease on{" "}
            {leaseDate(readiness.continuityStartsOn)}. No move-out or vacancy will be recorded.
          </p>
        </section>
      )}
      {signing &&
        !completed &&
        source.data?.space?.currentOccupancy.occupancyStatus === "vacant" &&
        source.data.space.currentOccupancy.sourceId &&
        (readiness?.existingBlocker ||
          readiness?.signingIssues.some((issue) => issue.code === "occupancy")) && (
          <p>
            <Link to={`/leases/${source.data.space.currentOccupancy.sourceId}#move-out`}>
              Review the lease that recorded move-out
            </Link>
          </p>
        )}
      {lease && !completed && historicalSigning && readiness && (
        <section aria-label="Occupancy review" className="record-detail-panel">
          <h2 ref={focusOccupancyReview} tabIndex={-1}>
            Review occupancy
          </h2>
          <dl className="lease-detail-facts">
            <div>
              <dt>Actual move-in</dt>
              <dd>
                <time dateTime={lease.occupancyStartsOn}>{leaseDate(lease.occupancyStartsOn)}</time>
              </dd>
            </div>
            {currentOccupancy && (
              <div>
                <dt>Current rental occupancy</dt>
                <dd>
                  {currentOccupancy.occupancyStatus === "unknown"
                    ? "Unrecorded"
                    : `${leaseStatusLabel(currentOccupancy.occupancyStatus)} since ${leaseDate(currentOccupancy.startsOn)}`}
                </dd>
              </div>
            )}
          </dl>
          {lease.contractEndsOn && lease.contractEndsOn <= readiness.effectiveLocalDate && (
            <p>The contract end date has passed. Record any actual move-out separately.</p>
          )}
          {readiness.existingOccupancy && !readiness.continuityStartsOn && (
            <p>
              {readiness.existingOccupancy.status === "occupied"
                ? `The rental is already recorded as occupied. Confirm it is the same tenancy below — recording the signed lease will update occupancy to start on ${leaseDate(lease.occupancyStartsOn)}.`
                : readiness.existingOccupancy.status === "vacant"
                  ? `The rental was recorded as vacant before this tenancy. Occupancy will start on ${leaseDate(lease.occupancyStartsOn)}.`
                  : `Occupancy at move-in was unrecorded. Confirm this tenancy below — recording the signed lease will set occupancy to start on ${leaseDate(lease.occupancyStartsOn)}.`}
            </p>
          )}
          {readiness.existingBlocker && (
            <div role="alert">
              <p>{readiness.existingBlocker}</p>
              {manualVacancy && (
                <p>
                  If the tenant has lived here continuously and the vacancy was entered in error,
                  correct the vacancy before signing.
                </p>
              )}
            </div>
          )}
          {readiness.signingIssues.map((issue) => (
            <p key={issue.code}>{issue.message}</p>
          ))}
          <div className="lease-detail-actions">
            {scope.canWrite &&
              manualVacancy &&
              readiness.existingBlocker &&
              lease.occupancyStartsOn < localToday && (
                <Link
                  className="button-link"
                  to={workflowUrl("portfolio.occupancy.correct", lease.spaceId, manualVacancy.id)}
                  state={{ returnTo: workflowUrl("lease.execute", lease.id) }}
                >
                  Correct recorded vacancy
                </Link>
              )}
            {scope.canWrite && (
              <Link
                to={workflowUrl("lease.patch", lease.id)}
                state={{ returnTo: workflowUrl("lease.execute", lease.id) }}
              >
                Edit lease dates
              </Link>
            )}
            {source.data?.space && readiness.existingBlocker && (
              <Link
                to={`/properties/${source.data.space.propertyId}/units#rental-${lease.spaceId}`}
              >
                Review rental occupancy
              </Link>
            )}
          </div>
        </section>
      )}
      {priorLease.data && (
        <p>
          {renewal ? "Renewing " : "Replacing "}
          <Link to={`/leases/${priorLease.data.id}`}>
            lease starting {leaseDate(priorLease.data.contractStartsOn)}
          </Link>
          . Review the dates, participants and terms before saving.
        </p>
      )}
      {(closing || reviewingAcceptance) && lease && !completed && (
        <section aria-label="Dates and occupancy review" className="record-detail-panel">
          <p>Rental date today is {leaseDate(localToday)}.</p>
          {lease.contractEndsOn && (
            <p>Last contractual day {leaseDate(leaseLastCoveredOn(lease.contractEndsOn)!)}.</p>
          )}
          {(readiness?.earlyMoveOutOn || lease.actualMoveOutOn) && (
            <p>
              Recorded first vacant day{" "}
              {leaseDate(readiness?.earlyMoveOutOn ?? lease.actualMoveOutOn!)}.
            </p>
          )}
          {exitBlocker && (
            <p role="alert">
              {exitBlocker}{" "}
              <Link
                to={
                  readiness?.successor
                    ? `/leases/${readiness.successor.id}`
                    : `/leases/${lease.id}#move-out`
                }
              >
                Review related lease records
              </Link>
            </p>
          )}
        </section>
      )}
      {(proposedForReview || completingTermination) && target && !completed && !exitBlocker && (
        <section className="record-detail-panel" aria-label="Current rent and scheduled checks">
          <h3>
            {reviewingAcceptance
              ? "Rent and checks under the proposed agreement"
              : "Final rent and scheduled checks"}
          </h3>
          {reviewingAcceptance && (
            <p>
              Review rent periods beyond the proposed responsibility date and scheduled checks
              before accepting. Existing payments and charges stay on record.
            </p>
          )}
          <LeaseExitRentReview id={target} review={terminationMoney} />
        </section>
      )}
      {(!exitBlocker || resume || completed) && (
        <CommandLoader
          onSaved={onSaved}
          definition={
            editingPolicies
              ? { ...definition, title: "Edit utilities and property policies" }
              : definition.formKey === "lease.operating_note.record" && correctNoteId
                ? { ...definition, title: "Correct operating note" }
                : definition
          }
          submitLabel={
            editingPolicies
              ? "Save utilities and policies"
              : definition.formKey === "lease.operating_note.record" && correctNoteId
                ? "Save correction"
                : signing
                  ? "Record signed lease"
                  : (
                      {
                        "lease.end": "End lease",
                        "lease.early_move_out": "Record early move-out",
                        "lease.correct_move_out": "Save move-out correction",
                        "lease.void": "Void lease",
                        "lease.participant.remove": "Remove participant",
                        "lease.renewal.decide": correctingDecision
                          ? "Save correction"
                          : "Record decision",
                        "lease.termination.proposal.accept":
                          selectedCase?.status === "accepted"
                            ? "Accept replacement agreement"
                            : "Accept proposal",
                        "lease.termination.complete": "Complete termination",
                        "lease.termination.transition": withdrawingReplacement
                          ? "Withdraw replacement proposal"
                          : rescinding
                            ? "Record rescission"
                            : directedDecision === "under_review"
                              ? "Mark under review"
                              : directedDecision === "declined"
                                ? "Decline request"
                                : directedDecision === "withdrawn"
                                  ? "Withdraw request"
                                  : "Update status",
                      } as Record<string, string>
                    )[definition.formKey]
          }
          sourceId={target}
          childId={child}
          revision={lease?.leaseRevision ?? 0}
          initial={initial}
          reviewSource={
            historicalSigning && target && source.data
              ? async () => {
                  const displayed = source.data;
                  const [currentLease, currentSpace, currentReadiness] = await Promise.all([
                    api.GET("/api/leases/{lease_id}", { params: { path: { lease_id: target } } }),
                    api.GET("/api/spaces/{space_id}/status", {
                      params: { path: { space_id: displayed.lease.spaceId } },
                    }),
                    api.GET("/api/leases/{lease_id}/action-readiness", {
                      params: { path: { lease_id: target } },
                    }),
                  ]);
                  const latest = {
                    lease: readResult(currentLease),
                    space: readResult(currentSpace),
                    readiness: readResult(currentReadiness),
                    cases: displayed.cases,
                  };
                  if (
                    latest.readiness.leaseRevision !== latest.lease.leaseRevision ||
                    latest.readiness.spaceRevision !== latest.space.revision
                  ) {
                    throw new Error(
                      "The lease or occupancy changed during review. Check it again.",
                    );
                  }
                  return {
                    revision: latest.lease.leaseRevision,
                    spaceRevision: latest.space.revision,
                    value: {
                      occupancyStartsOn: latest.lease.occupancyStartsOn,
                      occupancyStatus: latest.readiness.existingOccupancy?.status,
                      reviewMessage: latest.readiness.existingBlocker,
                    },
                    previousValue: {
                      occupancyStartsOn: displayed.lease.occupancyStartsOn,
                      occupancyStatus: displayed.readiness?.existingOccupancy?.status,
                      reviewMessage: displayed.readiness?.existingBlocker,
                    },
                    accept: () => {
                      scope.client.setQueryData(
                        scope.key("lease-command-source", session, target),
                        latest,
                      );
                    },
                  };
                }
              : undefined
          }
          checkSource={
            terminationWorkflow
              ? async (values) => {
                  if (definition.formKey === "lease.termination.proposal.add" && !validFee.current)
                    throw new Error("Enter a valid termination fee in USD or leave it blank.");
                  const end = values.proposedTerminationOn ?? values.requestedTerminationOn;
                  if (typeof end === "string" && lease) {
                    if (end < lease.contractStartsOn)
                      throw new Error("Termination cannot precede the lease start.");
                    if (lease.contractEndsOn && end > lease.contractEndsOn)
                      throw new Error("For a date after the contract ends, use Record lease end.");
                  }
                  if (
                    typeof values.noticeReceivedOn === "string" &&
                    values.noticeReceivedOn > localToday
                  )
                    throw new Error("Notice received cannot be in the future.");
                  if (typeof values.acceptedOn === "string" && values.acceptedOn > localToday)
                    throw new Error("The agreement acceptance date cannot be in the future.");
                  if (
                    typeof values.actualMoveOutOn === "string" &&
                    (values.actualMoveOutOn > localToday ||
                      (lease && values.actualMoveOutOn <= lease.occupancyStartsOn))
                  )
                    throw new Error(
                      "The first vacant day must follow occupancy start and cannot be in the future.",
                    );
                  if (closing && source.data?.space) {
                    const latest = readResult(
                      await api.GET("/api/spaces/{space_id}/status", {
                        params: { path: { space_id: source.data.lease.spaceId } },
                      }),
                    );
                    if (latest.revision !== values.expectedRevision)
                      throw new Error(
                        "The rental’s occupancy timeline changed. Review the current record before saving again.",
                      );
                  }
                }
              : ["lease.create", "lease.patch"].includes(definition.formKey)
                ? (values) => {
                    const start =
                      typeof values.contractStartsOn === "string" ? values.contractStartsOn : "";
                    const end =
                      typeof values.contractEndsOn === "string" && values.contractEndsOn
                        ? leaseLastCoveredOn(values.contractEndsOn)
                        : null;
                    if (start && end && end < start)
                      return Promise.reject(
                        new Error("Contract end date must follow its start date."),
                      );
                    return Promise.resolve();
                  }
                : source.data?.space && "expectedRevision" in (definition.schema.properties ?? {})
                  ? async (values) => {
                      const current = readResult(
                        await api.GET("/api/spaces/{space_id}/status", {
                          params: { path: { space_id: source.data.lease.spaceId } },
                        }),
                      );
                      if (current.revision !== values.expectedRevision)
                        throw new Error(
                          "The rental’s occupancy timeline changed. Review the current record before saving again.",
                        );
                    }
                  : undefined
          }
          renderFields={
            definition.formKey === "lease.operating_note.record"
              ? (values, disabled, onChange) => (
                  <Fields
                    schema={
                      correctNoteId
                        ? {
                            ...definition.schema,
                            required: [...(definition.schema.required ?? []), "correctionReason"],
                          }
                        : definition.schema
                    }
                    value={values}
                    disabled={disabled}
                    onChange={(next) => onChange(record(next))}
                    showChangeControls={false}
                    renderField={({ key }) =>
                      key === "supersedesId" || (key === "correctionReason" && !values.supersedesId)
                        ? null
                        : undefined
                    }
                  />
                )
              : ["lease.create", "lease.patch", "lease.term.replace"].includes(definition.formKey)
                ? (values, disabled, onChange) => (
                    <LeaseFields
                      schema={definition.schema}
                      lease={lease}
                      participantNames={draftParticipantNames.data}
                      signingDateEdit={editingExistingDates}
                      policiesOnly={editingPolicies}
                      values={values}
                      disabled={disabled}
                      onChange={onChange}
                    />
                  )
                : ["lease.participant.add", "lease.participant.update"].includes(definition.formKey)
                  ? (values, disabled, onChange) => (
                      <LeaseParticipantFields
                        schema={definition.schema}
                        values={values}
                        disabled={disabled}
                        onChange={onChange}
                        editing={definition.formKey === "lease.participant.update"}
                      />
                    )
                  : ["lease.renewal.add", "lease.renewal.update"].includes(definition.formKey)
                    ? (values, disabled, onChange) => (
                        <LeaseRenewalFields
                          schema={definition.schema}
                          values={values}
                          disabled={disabled}
                          onChange={onChange}
                        />
                      )
                    : definition.formKey === "lease.renewal.decide"
                      ? (values, disabled, onChange) => (
                          <LeaseRenewalDecisionFields
                            correcting={correctingDecision}
                            schema={definition.schema}
                            values={values}
                            disabled={disabled}
                            onChange={onChange}
                          />
                        )
                      : definition.formKey === "lease.termination.create"
                        ? (values, disabled, onChange) => (
                            <LeaseTerminationCreateFields
                              schema={definition.schema}
                              values={values}
                              disabled={disabled}
                              onChange={onChange}
                            />
                          )
                        : definition.formKey === "lease.termination.proposal.add"
                          ? (values, disabled, onChange) => (
                              <LeaseTerminationProposalFields
                                onFeeValidity={(valid) => {
                                  validFee.current = valid;
                                }}
                                schema={definition.schema}
                                values={values}
                                disabled={disabled}
                                onChange={onChange}
                              />
                            )
                          : definition.formKey === "lease.termination.proposal.accept"
                            ? (values, disabled, onChange) => (
                                <LeaseTerminationAcceptFields
                                  schema={definition.schema}
                                  values={values}
                                  disabled={disabled}
                                  onChange={onChange}
                                  choices={{ proposalId: proposalChoices }}
                                  terminationCase={selectedCase}
                                />
                              )
                            : definition.formKey === "lease.termination.transition"
                              ? (values, disabled, onChange) => (
                                  <LeaseTerminationTransitionFields
                                    rescinding={rescinding}
                                    withdrawingReplacement={withdrawingReplacement}
                                    caseStatus={selectedCase?.status}
                                    directedDecision={directedDecision}
                                    schema={definition.schema}
                                    values={values}
                                    disabled={disabled}
                                    onChange={onChange}
                                  />
                                )
                              : definition.formKey === "lease.termination.complete"
                                ? (values, disabled, onChange) => (
                                    <LeaseTerminationCompleteFields
                                      schema={definition.schema}
                                      values={values}
                                      disabled={disabled}
                                      onChange={onChange}
                                      terminationCase={selectedCase}
                                      recordedMoveOutOn={readiness?.earlyMoveOutOn}
                                    />
                                  )
                                : [
                                      "lease.execute",
                                      "lease.void",
                                      "lease.end",
                                      "lease.early_move_out",
                                      "lease.correct_move_out",
                                      "lease.correct_start_date",
                                      "lease.participant.remove",
                                    ].includes(definition.formKey)
                                  ? (values, disabled, onChange) => (
                                      <LeaseLifecycleFields
                                        formKey={definition.formKey}
                                        historicalSigning={historicalSigning}
                                        contractEndsOn={lease?.contractEndsOn}
                                        recordedMoveOutOn={readiness?.earlyMoveOutOn}
                                        schema={definition.schema}
                                        values={values}
                                        disabled={disabled}
                                        onChange={onChange}
                                      />
                                    )
                                  : undefined
          }
          renderContext={(values) => {
            if (definition.formKey === "lease.create") {
              const prior = priorLease.data;
              const occupancy = values.occupancyStartsOn;
              const start = values.contractStartsOn;
              const participants = Array.isArray(values.participants)
                ? values.participants.map(record)
                : [];
              const continuingRoles = ["primary_tenant", "co_tenant", "business_signatory"];
              const currentTenants = participants.filter((p) =>
                continuingRoles.includes(String(p.participantRole)),
              );
              const matchingTenant = prior?.participants.some(
                (p) =>
                  continuingRoles.includes(p.participantRole) &&
                  currentTenants.some((current) => current.tenantPartyId === p.tenantPartyId) &&
                  typeof start === "string" &&
                  p.startsOn < start &&
                  (!p.endsOn || p.endsOn >= start),
              );
              return (
                <>
                  {renewal && prior && (
                    <section aria-label="Renewal occupancy review">
                      {prior.actualMoveOutOn ? (
                        <p>
                          The prior move-out is on record. Signing checks this lease against the
                          rental’s vacancy history.
                        </p>
                      ) : !prior.contractEndsOn ? (
                        <p>
                          The prior lease has no fixed end date. Review the agreement and recorded
                          occupancy before signing a successor.
                        </p>
                      ) : start !== prior.contractEndsOn || occupancy !== prior.contractEndsOn ? (
                        <p>
                          For continuous occupancy, both dates must start on{" "}
                          {leaseDate(prior.contractEndsOn)}. For a new tenancy after a vacancy,
                          first record the actual move-out on the prior lease.
                        </p>
                      ) : !matchingTenant ? (
                        <p>
                          Continuous renewal requires at least one continuing tenant or business
                          signatory. Review the carried participants before signing.
                        </p>
                      ) : (
                        <p>
                          Confirm the carried participants, rent terms, and agreed deposit. Signing
                          rechecks the rental’s occupancy and the prior lease.
                        </p>
                      )}
                    </section>
                  )}
                  <DraftRentalReview values={values} />
                </>
              );
            }
            if (!lease) return null;
            if (
              moveOutCorrection &&
              recordedVacancy &&
              typeof values.actualMoveOutOn === "string" &&
              /^\d{4}-\d{2}-\d{2}$/.test(values.actualMoveOutOn)
            ) {
              return (
                <p>
                  First vacant day changes from {leaseDate(recordedVacancy)} to{" "}
                  {leaseDate(values.actualMoveOutOn)}.
                </p>
              );
            }

            if (definition.formKey === "lease.correct_start_date") {
              const nextStart =
                typeof values.contractStartsOn === "string" &&
                /^\d{4}-\d{2}-\d{2}$/.test(values.contractStartsOn)
                  ? values.contractStartsOn
                  : null;
              const nextOccupancy =
                typeof values.occupancyStartsOn === "string" &&
                /^\d{4}-\d{2}-\d{2}$/.test(values.occupancyStartsOn)
                  ? values.occupancyStartsOn
                  : null;
              return (
                <section aria-label="Start date changes">
                  <p>
                    Lease starts {leaseDate(lease.contractStartsOn)}
                    {nextStart &&
                      nextStart !== lease.contractStartsOn &&
                      ` → ${leaseDate(nextStart)}`}
                    .
                  </p>
                  <p>
                    Occupancy starts {leaseDate(lease.occupancyStartsOn)}
                    {nextOccupancy &&
                      nextOccupancy !== lease.occupancyStartsOn &&
                      ` → ${leaseDate(nextOccupancy)}`}
                    .
                  </p>
                </section>
              );
            }
            if (
              definition.formKey === "lease.patch" &&
              (values.contractStartsOn !== lease.contractStartsOn ||
                (values.contractEndsOn ?? null) !== lease.contractEndsOn)
            ) {
              return (
                <p>
                  Review rent terms and participant dates after changing the lease dates. The
                  signing checks will identify any gaps.
                </p>
              );
            }
            return null;
          }}
          submitBlockedReason={
            signing
              ? () =>
                  lease?.status !== "draft"
                    ? "Only a draft lease can be recorded."
                    : !readiness
                      ? "The rental’s occupancy review is unavailable."
                      : historicalSigning &&
                          (readiness.existingBlocker || readiness.signingIssues.length)
                        ? "Resolve the issues in Review occupancy before recording the lease."
                        : readiness.signingIssues[0]?.message
              : undefined
          }
          choices={{
            proposalId: proposalChoices,
          }}
          returnTo={
            target || priorId
              ? `/leases/${target ?? priorId}${completingTermination || moveOutCorrection ? "#move-out" : terminationWorkflow ? "#lease-termination" : ""}`
              : prefillTenantId
                ? `/tenants?identity=${prefillTenantId}`
                : "/leasing"
          }
        />
      )}
    </>
  );
}

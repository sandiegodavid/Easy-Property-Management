import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { workflows, record } from "@epm/contracts/workflows";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, CommandLoader, workflowUrl } from "./command";
import { useSaveCompletion } from "./saved-command";
import { readResult } from "./reads";
import { InspectionList } from "./inspections";
import { ReadableFacts } from "./readable-facts";
import { LeaseDocuments } from "./lease-documents";
import { LeaseLateFeesSection } from "./late-fees";
import { MoneyFacts } from "./money-presentation";
import { PageAsOf } from "../shared/page-as-of";
import { useWorkflowRecovery } from "./use-workflow-recovery";
import { LeaseFields, LeaseNamePicker, LeaseParticipantFields } from "./lease-fields";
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
  const property = usePropertyRecord(propertyId ?? "");
  function setFilter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key === "propertyId") next.delete("spaceId");
    next.delete("cursor");
    setParams(next, { replace: true, preventScrollReset: true });
  }
  const leases = useQuery({
    queryKey: scope.key("lease-directory", status, propertyId, spaceId, tenantPartyId, cursor),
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
  return (
    <section aria-label="Leasing" className="lease-directory">
      <header className="lease-directory-heading">
        <h2>Leasing</h2>
        <CommandLinks keys={["lease.create"]} title="Lease actions" asButtons collapsible={false} />
      </header>
      <div className="lease-directory-filters">
        <div className="lease-directory-status-filter">
          <label htmlFor="lease-status-filter">Lease status</label>
          <select
            id="lease-status-filter"
            value={status ?? ""}
            onChange={(event) => {
              const next = new URLSearchParams(params);
              next.delete("cursor");
              if (event.target.value) next.set("status", event.target.value);
              else next.delete("status");
              setParams(next, { replace: true, preventScrollReset: true });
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
        <LeaseNamePicker
          group="properties"
          id={propertyId ?? ""}
          name={property.data?.displayName}
          onSelect={(id) => setFilter("propertyId", id)}
          disabled={false}
          includeArchived
        />
        {propertyId && (
          <>
            <button type="button" onClick={() => setFilter("propertyId", "")}>
              Remove property filter
            </button>
            {property.data && (
              <label>
                Rental
                <select
                  value={spaceId ?? ""}
                  onChange={(event) => setFilter("spaceId", event.target.value)}
                >
                  <option value="">All rentals</option>
                  {property.data.spaces.map((rental) => (
                    <option key={rental.id} value={rental.id}>
                      {rental.displayName}
                      {rental.archivedAt ? " · Archived" : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </>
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
      </div>
      {leases.isPending && <p role="status">Loading leases…</p>}
      {leases.error && <p role="alert">{leases.error.message}</p>}
      {leases.error instanceof DirectoryContinuationConflict && (
        <button
          onClick={() => {
            const next = new URLSearchParams(params);
            next.delete("cursor");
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
        <>
          <PageAsOf asOf={leases.data.asOf} />
          <p className="lease-directory-count">
            {leases.data.matchingTotal} matching{" "}
            {leases.data.matchingTotal === 1 ? "lease" : "leases"}
          </p>
        </>
      )}
      {leases.data?.items.length === 0 && (
        <div className="lease-directory-empty">
          <h3>No leases match these filters</h3>
          <p>
            {status || propertyId || tenantPartyId || spaceId
              ? "Change or clear a filter to find other leases."
              : "Create a lease draft to get started."}
          </p>
        </div>
      )}
      <ul className="lease-directory-grid">
        {leases.data?.items.map((lease) => (
          <li key={lease.id}>
            <Link className="lease-directory-card" to={`/leases/${lease.id}`}>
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
              <dl>
                <div>
                  <dt>Starts</dt>
                  <dd>{leaseDate(lease.contractStartsOn)}</dd>
                </div>
                <div>
                  <dt>Last covered day</dt>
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
      <nav className="lease-directory-pagination" aria-label="Lease pages">
        {leases.data?.nextCursor && (
          <button
            onClick={() => {
              const next = new URLSearchParams(params);
              next.set("cursor", leases.data.nextCursor!);
              setParams(next, { preventScrollReset: true });
            }}
          >
            Next lease page
          </button>
        )}
        {cursor && (
          <button
            onClick={() => {
              const next = new URLSearchParams(params);
              next.delete("cursor");
              setParams(next, { preventScrollReset: true });
            }}
          >
            First lease page
          </button>
        )}
      </nav>
      <footer className="lease-directory-footer">
        <Link to="/leasing?templates=true">Manage inspection templates</Link>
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

function LeaseRecord({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const lease = useQuery({
    queryKey: scope.key("lease-record", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", { signal, params: { path: { lease_id: id } } }),
      ),
  });
  const { space, property } = useLeaseSpaceContext(lease.data?.spaceId);
  const expectations = useQuery({
    queryKey: scope.key("lease-has-expectations", id),
    enabled: lease.data?.status === "executed",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId: id, pageSize: 1, newestFirst: true } },
        }),
      ),
  });
  const depositAccount = useQuery({
    queryKey: scope.key("lease-deposit-account", id),
    enabled: !!lease.data && ["executed", "ended", "terminated"].includes(lease.data.status),
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await api.GET("/api/leases/{lease_id}/security-deposit", {
        signal,
        params: { path: { lease_id: id } },
      });
      if (response.response.status === 404) return null;
      return readResult(response);
    },
  });
  const draftParticipantIds =
    lease.data?.status === "draft"
      ? [...new Set(lease.data.participants.map((person) => person.tenantPartyId))].sort()
      : [];
  const missingOfficialIds = useQuery({
    queryKey: scope.key("lease-draft-participant-official-ids", id, ...draftParticipantIds),
    enabled: draftParticipantIds.length > 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const results = await Promise.all(
        draftParticipantIds.map(async (partyId) => {
          const tenant = readResult(
            await api.GET("/api/tenants/{party_id}", {
              signal,
              params: { path: { party_id: partyId } },
            }),
          );
          return tenant.profile.officialIds.length === 0
            ? { partyId, displayName: tenant.displayName }
            : null;
        }),
      );
      return results.filter((entry): entry is { partyId: string; displayName: string } => !!entry);
    },
  });
  if (lease.isPending || lease.error)
    return (
      <>
        <ParentBackLink to="/leasing">← Back to Leasing</ParentBackLink>
        {lease.error ? (
          <p role="alert">{lease.error.message}</p>
        ) : (
          <p role="status">Loading lease…</p>
        )}
      </>
    );
  const item = lease.data;
  const requiredRole = item.leaseKind === "commercial" ? "business_signatory" : "primary_tenant";
  const draftGaps = [
    ...(item.participants.filter(
      (person) =>
        person.participantRole === requiredRole &&
        (!person.startsOn || person.startsOn <= item.occupancyStartsOn) &&
        (!person.endsOn || person.endsOn > item.occupancyStartsOn),
    ).length !== 1
      ? [
          item.leaseKind === "commercial"
            ? "Add one business signatory who participates on the occupancy start date."
            : "Add one primary tenant who participates on the occupancy start date.",
        ]
      : []),
    ...(item.terms.length !== 1 ||
    item.terms[0]?.effectiveOn !== item.contractStartsOn ||
    item.terms[0]?.endsOn !== item.contractEndsOn
      ? ["Record initial rent terms covering the lease dates."]
      : []),
    ...(space.data && item.occupancyStartsOn < space.data.effectiveLocalDate
      ? ["Update the occupancy start to today or a future date."]
      : []),
    ...(space.data?.archivedAt || property.data?.archivedAt
      ? ["Restore the property and rental before signing."]
      : []),
  ];
  const canVoidSigned =
    item.occupancyState === "scheduled" ||
    (!!space.data && item.occupancyStartsOn >= space.data.effectiveLocalDate);
  const correctionKeys =
    item.status === "draft"
      ? ["lease.void"]
      : item.status === "executed"
        ? [
            ...(expectations.data?.items.length === 0 ? ["lease.correct_start_date"] : []),
            ...(canVoidSigned ? ["lease.void"] : []),
          ]
        : [];
  const lastDay = leaseLastCoveredOn(item.contractEndsOn);
  const latestRentPeriod = expectations.data?.items[0];
  const extendRentSchedule =
    item.status === "executed" &&
    scope.canWrite &&
    latestRentPeriod &&
    (!lastDay || latestRentPeriod.periodEndsOn < lastDay);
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
        {(item.status === "draft" || item.status === "executed") && (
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
      {item.status === "draft" && (
        <section className="lease-detail-panel" aria-labelledby="lease-signing-heading">
          <h3 id="lease-signing-heading">Signing</h3>
          {draftGaps.length ? (
            <ul>
              {draftGaps.map((gap) => (
                <li key={gap}>{gap}</li>
              ))}
            </ul>
          ) : (
            <>
              <p>
                Recording the signed lease will{" "}
                {space.data && item.occupancyStartsOn > space.data.effectiveLocalDate
                  ? "schedule"
                  : "record"}{" "}
                occupancy from {leaseDate(item.occupancyStartsOn)}.
              </p>
              {!!missingOfficialIds.data?.length && (
                <p className="field-hint">
                  Before signing, record an official ID (such as a driver’s license, state ID, or
                  passport) on the Tenant profile for{" "}
                  {missingOfficialIds.data.map((person, index) => (
                    <span key={person.partyId}>
                      {index > 0 && ", "}
                      <Link to={`/tenants?identity=${person.partyId}`}>{person.displayName}</Link>
                    </span>
                  ))}
                  .
                </p>
              )}
              <CommandLinks
                target={id}
                keys={["lease.execute"]}
                title="Lease actions"
                labels={{ "lease.execute": "Record signed lease" }}
                asButtons
                collapsible={false}
              />
            </>
          )}
        </section>
      )}
      {item.status === "void" && (
        <Link className="button-link" to={`${workflowUrl("lease.create")}&replacesLeaseId=${id}`}>
          Create replacement lease
        </Link>
      )}
      {correctionKeys.length > 0 && (
        <details className="lease-detail-section">
          <summary>Corrections and voiding</summary>
          <CommandLinks
            target={id}
            keys={correctionKeys}
            title="Corrections and voiding"
            labels={{ "lease.correct_start_date": "Correct start date" }}
            collapsible={false}
          />
        </details>
      )}
      {["executed", "ended", "terminated"].includes(item.status) && (
        <>
          {item.status === "executed" &&
            (expectations.isPending ||
              expectations.isError ||
              expectations.data.items.length === 0) && (
              <section className="lease-detail-panel" aria-labelledby="lease-rent-heading">
                <h3 id="lease-rent-heading">Rent schedule</h3>
                {expectations.isPending ? (
                  <p role="status">Checking the rent schedule…</p>
                ) : expectations.isError ? (
                  <p role="alert">
                    The rent schedule is unavailable.{" "}
                    <button type="button" onClick={() => void expectations.refetch()}>
                      Retry rent schedule
                    </button>
                  </p>
                ) : (
                  <Link
                    className="button-link"
                    to={`/money?workflow=finance.rent_expectation.synchronize&target=${id}&leaseId=${id}`}
                  >
                    Set up rent schedule
                  </Link>
                )}
              </section>
            )}
          <nav className="lease-detail-actions lease-money-links" aria-label="Lease transactions">
            {(item.status !== "executed" || latestRentPeriod) && (
              <Link className="button-link" to={`/money?tab=rent&leaseId=${id}`}>
                View rent
              </Link>
            )}
            {extendRentSchedule && (
              <Link
                to={`/money?workflow=finance.rent_expectation.synchronize&target=${id}&leaseId=${id}`}
              >
                Extend rent schedule
              </Link>
            )}
            {item.status === "executed" &&
              (depositAccount.isError ? (
                <button type="button" onClick={() => void depositAccount.refetch()}>
                  Retry deposit account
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
                    : "Deposit account"}
                </Link>
              ) : depositAccount.data === null && scope.canWrite ? (
                <Link
                  className="button-link"
                  to={`/money?workflow=finance.deposit_account.create&leaseId=${id}`}
                >
                  Set up deposit account
                </Link>
              ) : null)}
            {[
              ["receipts", "Received rent"],
              ["checks", "Scheduled checks"],
              ["late_fees", "Late fees"],
            ].map(([tab, label]) => (
              <Link key={tab} to={`/money?tab=${tab}&leaseId=${id}`}>
                {label}
              </Link>
            ))}
            {property.data && (
              <Link to={`/money?tab=reporting&propertyId=${property.data.id}`}>
                View property reporting
              </Link>
            )}
          </nav>
        </>
      )}
      <LeaseLateFeesSection
        leaseId={id}
        leaseStatus={item.status}
        localDate={space.data?.effectiveLocalDate}
        defaultEffectiveOn={item.contractStartsOn}
        defaultEndsOn={item.contractEndsOn ?? ""}
      >
        {(policyCard) => (
          <>
            <div className="lease-detail-grid">
              <section aria-label="Lease milestones" className="lease-detail-panel">
                <div className="lease-detail-section-heading">
                  <h3>Dates and occupancy</h3>
                  {item.status === "draft" && (
                    <CommandLinks
                      target={id}
                      keys={["lease.patch"]}
                      title="Lease dates actions"
                      labels={{ "lease.patch": "Edit lease" }}
                      collapsible={false}
                    />
                  )}
                </div>
                <dl className="lease-detail-facts">
                  {[
                    ["Lease starts", leaseDate(item.contractStartsOn)],
                    [
                      "Lease ends (last covered day)",
                      lastDay ? leaseDate(lastDay) : "No fixed end date",
                    ],
                    ["Occupancy starts", leaseDate(item.occupancyStartsOn)],
                    ...(item.executedOn ? [["Signed on", leaseDate(item.executedOn)]] : []),
                    ...(item.occupancyState === "scheduled" ? [["Occupancy", "Scheduled"]] : []),
                    ...(item.actualMoveOutOn
                      ? [["Moved out", leaseDate(item.actualMoveOutOn)]]
                      : []),
                    ...(item.endReason
                      ? [["End reason", item.endReason.replaceAll("_", " ")]]
                      : []),
                  ].map(([name, value]) => (
                    <div key={name}>
                      <dt>{name}</dt>
                      <dd>{value}</dd>
                    </div>
                  ))}
                </dl>
              </section>
              <section aria-label="Lease terms" className="lease-detail-panel">
                <div className="lease-detail-section-heading">
                  <h3>Lease terms</h3>
                  {item.status === "draft" && (
                    <CommandLinks
                      target={id}
                      keys={["lease.term.replace"]}
                      title="Rent terms actions"
                      labels={{ "lease.term.replace": "Change rent terms" }}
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
                        "effectiveOn",
                        "lastCoveredOn",
                        "baseRentMinor",
                        "paymentFrequency",
                        "paymentDueDay",
                        "agreedSecurityDepositMinor",
                      ]}
                    />
                  </article>
                ))}
                {policyCard}
              </section>
            </div>
            <LeaseParticipants lease={item} />
          </>
        )}
      </LeaseLateFeesSection>
      {item.notes && (
        <section className="lease-detail-section" aria-label="Lease notes">
          <h3>Notes</h3>
          <p className="lease-detail-text">{item.notes}</p>
        </section>
      )}
      <details className="lease-detail-section" open={item.renewalOptions.length > 0}>
        <summary>
          Renewal options{item.renewalOptions.length ? ` (${item.renewalOptions.length})` : ""}
        </summary>
        {item.status === "executed" && (
          <CommandLinks
            target={id}
            keys={["lease.renewal.add"]}
            title="Renewal actions"
            collapsible={false}
          />
        )}
        {!item.renewalOptions.length && <p>No renewal options recorded.</p>}
        {item.renewalOptions.map((option) => (
          <article className="child-record-card" key={option.id}>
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
              }}
              fields={[
                "proposedStartsOn",
                "proposedLastCoveredOn",
                "noticeDueOn",
                "responseDueOn",
                "notes",
              ]}
            />
            {option.status === "exercised" && (
              <Link
                className="button-link"
                to={`${workflowUrl("lease.create")}&renewalLeaseId=${id}&renewalOptionId=${option.id}`}
              >
                Create renewal draft
              </Link>
            )}
            {item.status === "executed" && option.status === "open" && (
              <CommandLinks
                target={id}
                child={option.id}
                keys={["lease.renewal.update", "lease.renewal.decide"]}
                title={`Renewal ${option.proposedStartsOn}`}
                asButtons
                collapsible={false}
              />
            )}
          </article>
        ))}
      </details>
      <TerminationCases lease={item} />
      <section className="lease-detail-section" aria-label="Move-out and lease ending">
        <h3>
          {item.status === "ended" || item.status === "terminated"
            ? "Move-out recorded"
            : "Lease ending"}
        </h3>
        {item.status === "executed" && (
          <CommandLinks
            target={id}
            keys={["lease.end"]}
            title="Lease end actions"
            labels={{ "lease.end": "Record lease end" }}
            collapsible={false}
          />
        )}
        {(item.status === "ended" || item.status === "terminated") && (
          <>
            {item.actualMoveOutOn && <p>Moved out {leaseDate(item.actualMoveOutOn)}.</p>}
            {depositAccount.isError ? (
              <div role="alert">
                <p>The deposit account is unavailable.</p>
                <button type="button" onClick={() => void depositAccount.refetch()}>
                  Retry deposit account
                </button>
              </div>
            ) : depositAccount.isPending ? (
              <p role="status">Checking the deposit account…</p>
            ) : depositAccount.data ? (
              <Link
                id="move-out-deposit-record"
                data-restore-record-focus
                className="button-link"
                to={
                  depositAccount.data.settlementId
                    ? `/money?record=settlement&id=${depositAccount.data.settlementId}`
                    : `/money?record=deposit&id=${depositAccount.data.id}`
                }
              >
                {depositAccount.data.settlementId
                  ? "Review deposit settlement"
                  : "View deposit account"}
              </Link>
            ) : (
              <p>
                No deposit account has been set up for this lease.{" "}
                {scope.canWrite && (
                  <Link to={`/money?workflow=finance.deposit_account.create&leaseId=${id}`}>
                    Set up deposit account
                  </Link>
                )}
              </p>
            )}
          </>
        )}
      </section>
      <InspectionList lease={item} />
      <LeaseDocuments leaseId={id} entityId={id} entityType="lease" files={item.files} />
    </section>
  );
}

function useLeaseParticipantNames(lease: Lease) {
  const { scope } = useWorkspace();
  const ids = [...new Set(lease.participants.map((item) => item.tenantPartyId))].sort();
  return useQuery({
    queryKey: scope.key("lease-participant-names", ids.join(",")),
    enabled: ids.length > 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const rows: components["schemas"]["PartyNameResponse"][] = [];
      for (let offset = 0; offset < ids.length; offset += 100) {
        rows.push(
          ...readResult(
            await api.GET("/api/parties/names", {
              signal,
              params: { query: { ids: ids.slice(offset, offset + 100) } },
            }),
          ),
        );
      }
      return new Map(rows.map((item) => [item.id, item.displayName]));
    },
  });
}

function LeaseRenewalContextBanner({ lease }: { lease: Lease }) {
  const { space, property } = useLeaseSpaceContext(lease.spaceId);
  const names = useLeaseParticipantNames(lease);
  const primaryRoles = new Set(["primary_tenant", "business_signatory"]);
  const primaryParticipants = lease.participants.filter((p) => primaryRoles.has(p.participantRole));
  const shownParticipants = primaryParticipants.length ? primaryParticipants : lease.participants;
  const tenantNames = shownParticipants
    .map((p) => names.data?.get(p.tenantPartyId))
    .filter((name): name is string => Boolean(name));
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
          <dt>{tenantNames.length > 1 ? "Tenants" : "Tenant"}</dt>
          <dd>
            {tenantNames.length > 0
              ? tenantNames.join(", ")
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
  return (
    <section className="lease-detail-section" aria-label="Lease participants">
      <div className="lease-detail-section-heading">
        <h3>Tenants and other participants</h3>
        {lease.status === "draft" && (
          <CommandLinks
            target={lease.id}
            keys={["lease.participant.add"]}
            title="Participant actions"
            labels={{ "lease.participant.add": "Add participant" }}
            collapsible={false}
          />
        )}
      </div>
      {names.error && (
        <p role="alert">Participant names are unavailable. You can still open tenant details.</p>
      )}
      {!lease.participants.length && <p>No participants added yet.</p>}
      <ul className="lease-participants">
        {lease.participants.map((item) => (
          <li key={item.id}>
            <div className="lease-detail-section-heading">
              <div>
                <Link to={`/tenants?identity=${item.tenantPartyId}`}>
                  {names.data?.get(item.tenantPartyId) ??
                    (names.isPending ? "Loading name…" : "View tenant details")}
                </Link>
                <p>{item.participantRole.replaceAll("_", " ")}</p>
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
          · <Link to={`/properties/${space.data.propertyId}/units`}>{space.data.displayName}</Link>
        </p>
      )}
    </section>
  );
}

function TerminationCases({ lease }: { lease: Lease }) {
  const { scope } = useWorkspace();
  const cases = useQuery({
    queryKey: scope.key("lease-termination", lease.id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/termination-cases", {
          signal,
          params: { path: { lease_id: lease.id } },
        }),
      ),
  });
  return (
    <section aria-label="Termination requests" className="lease-detail-section">
      <details open={cases.isPending || !!cases.error || !!cases.data?.length || undefined}>
        <summary>
          Early termination requests{cases.data?.length ? ` (${cases.data.length})` : ""}
        </summary>
        {lease.status === "executed" && (
          <CommandLinks
            target={lease.id}
            keys={["lease.termination.create"]}
            title="Early termination actions"
            collapsible={false}
          />
        )}
        {cases.isPending && <p role="status">Loading termination requests…</p>}
        {cases.error && <p role="alert">{cases.error.message}</p>}
        {cases.data?.length === 0 && <p>No early termination requests recorded.</p>}
        {cases.data?.map((item) => (
          <article className="child-record-card termination-case" key={item.id}>
            <header className="child-record-heading">
              <h4>Requested end: {leaseDate(item.requestedTerminationOn)}</h4>
              <span className="record-pill">
                {item.status.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase())}
              </span>
            </header>
            <ReadableFacts
              value={item}
              fields={[
                "reason",
                "noticeReceivedOn",
                "requestedTerminationOn",
                "expectedMoveOutOn",
                "agreedTerminationOn",
                "acceptedOn",
                "completedOn",
                "tenantExplanation",
                "contractClauseReference",
                "operatorNotes",
              ]}
            />
            {lease.status === "executed" && (
              <CommandLinks
                target={lease.id}
                child={item.id}
                keys={
                  item.status === "accepted"
                    ? ["lease.termination.complete"]
                    : ["requested", "under_review", "proposed"].includes(item.status)
                      ? [
                          "lease.termination.proposal.add",
                          ...(item.proposals.some((proposal) => proposal.status === "open")
                            ? ["lease.termination.proposal.accept"]
                            : []),
                          "lease.termination.transition",
                        ]
                      : []
                }
                title={`Termination actions ${item.requestedTerminationOn}`}
                asButtons
                collapsible={false}
              />
            )}
            {item.proposals.map((p) => (
              <section className="termination-proposal" key={p.id}>
                <header className="child-record-heading">
                  <h5>Proposal {p.proposalVersion}</h5>
                  <span className="record-pill">
                    {p.status.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase())}
                  </span>
                </header>
                <MoneyFacts
                  value={p}
                  labels={{
                    terminationFeeMinor: "Termination fee",
                    proposedTerminationOn: "Proposed lease end",
                    rentResponsibilityEndsOn: "Rent responsibility through",
                  }}
                  fields={[
                    "proposedTerminationOn",
                    "expectedMoveOutOn",
                    "rentResponsibilityEndsOn",
                    "terminationFeeMinor",
                    "currencyCode",
                    "feeWaived",
                    "replacementTenantCondition",
                    "accessArrangement",
                    "otherTerms",
                    "responseDueOn",
                    "decidedOn",
                  ]}
                />
              </section>
            ))}
            <LeaseDocuments
              leaseId={lease.id}
              entityId={item.id}
              entityType="lease_termination_case"
              files={item.files}
            />
          </article>
        ))}
      </details>
    </section>
  );
}

function LeaseCommand() {
  const { onSaved } = useSaveCompletion();
  const [params] = useSearchParams();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"))!;
  const target = params.get("target") ?? undefined;
  const replacesLeaseId = params.get("replacesLeaseId") ?? undefined;
  const renewalLeaseId = params.get("renewalLeaseId") ?? undefined;
  const renewalOptionId = params.get("renewalOptionId");
  const priorId = renewalLeaseId ?? replacesLeaseId;
  const { scope } = useWorkspace();
  const [session] = useState(() => crypto.randomUUID());
  const [localToday] = useState(() => {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  });
  const { resume, recovery, child } = useWorkflowRecovery(definition);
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
      const space =
        "expectedRevision" in (definition.schema.properties ?? {})
          ? readResult(
              await api.GET("/api/spaces/{space_id}/status", {
                signal,
                params: { path: { space_id: lease.spaceId } },
              }),
            )
          : null;
      const cases =
        definition.childKey === "caseId"
          ? readResult(
              await api.GET("/api/leases/{lease_id}/termination-cases", {
                signal,
                params: { path: { lease_id: target! } },
              }),
            )
          : [];
      return { lease, space, cases };
    },
  });
  if (!definition.formKey.startsWith("lease."))
    return <p role="alert">Unsupported Leasing workflow.</p>;
  if (definition.sourceKind && !target) return <p role="alert">Open a lease to use this action.</p>;
  if (
    (target && source.isPending) ||
    (resume && recovery.isPending) ||
    (definition.formKey === "lease.create" && !!priorId && priorLease.isPending)
  )
    return <p role="status">Loading lease…</p>;
  if (source.error || recovery.error || priorLease.error)
    return (
      <p role="alert">
        {source.error?.message ?? recovery.error?.message ?? priorLease.error?.message}
      </p>
    );
  const renewal = priorLease.data?.renewalOptions.find(
    (option) => option.id === renewalOptionId && option.status === "exercised",
  );
  if (renewalLeaseId && !renewal)
    return <p role="alert">Choose an exercised renewal option from the original lease.</p>;
  const lease = source.data?.lease;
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
    ...(source.data?.space ? { expectedRevision: source.data.space.revision } : {}),
  };
  const facts = definition.formKey === "lease.term.replace" ? lease?.terms[0] : (selected ?? lease);
  if (/patch|update|replace/.test(definition.formKey))
    for (const key of Object.keys(definition.schema.properties ?? {}))
      if (key in record(facts) && !key.startsWith("expected") && record(facts)[key] !== null)
        initial[key] = record(facts)[key];
  if (definition.formKey === "lease.correct_start_date" && lease) {
    initial.contractStartsOn = lease.contractStartsOn;
    initial.occupancyStartsOn = lease.occupancyStartsOn;
  }
  if (definition.formKey === "lease.renewal.add" && lease?.contractEndsOn) {
    initial.proposedStartsOn = lease.contractEndsOn;
  }
  if (definition.formKey === "lease.renewal.decide") {
    initial.decidedOn = localToday;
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
    initial.proposedTerminationOn = selectedCase.requestedTerminationOn;
    initial.expectedMoveOutOn = selectedCase.expectedMoveOutOn;
    initial.rentResponsibilityEndsOn = selectedCase.requestedTerminationOn;
  }
  if (definition.formKey === "lease.termination.proposal.accept") {
    initial.acceptedOn = localToday;
    const latestProposal = openProposals.at(-1);
    if (latestProposal) initial.proposalId = latestProposal.id;
  }
  if (definition.formKey === "lease.termination.complete" && selectedCase) {
    initial.actualMoveOutOn =
      selectedCase.expectedMoveOutOn ?? selectedCase.agreedTerminationOn ?? localToday;
  }
  if (definition.formKey === "lease.create") {
    const prior = priorLease.data;
    const priorTerm = renewal
      ? prior?.terms.filter((term) => term.effectiveOn <= renewal.proposedStartsOn).at(-1)
      : prior?.terms[0];
    Object.assign(initial, {
      spaceId: prior?.spaceId ?? params.get("spaceId") ?? undefined,
      leaseKind: prior?.leaseKind,
      contractStartsOn: renewal?.proposedStartsOn ?? prior?.contractStartsOn,
      contractEndsOn: renewal ? renewal.proposedEndsOn : prior?.contractEndsOn,
      occupancyStartsOn: renewal?.proposedStartsOn ?? prior?.occupancyStartsOn,
      ...(prior?.notes ? { notes: prior.notes } : {}),
      initialTerm: priorTerm
        ? {
            baseRentMinor: priorTerm.baseRentMinor,
            currencyCode: priorTerm.currencyCode,
            paymentFrequency: priorTerm.paymentFrequency,
            ...(priorTerm.paymentDueDay != null ? { paymentDueDay: priorTerm.paymentDueDay } : {}),
            agreedSecurityDepositMinor: priorTerm.agreedSecurityDepositMinor,
          }
        : {
            currencyCode: "USD",
            paymentFrequency: "monthly",
            paymentDueDay: 1,
            agreedSecurityDepositMinor: 0,
          },
      participants: prior?.participants.length
        ? prior.participants
            .filter((p) => !renewal || !p.endsOn || p.endsOn >= renewal.proposedStartsOn)
            .map((p) => ({
              tenantPartyId: p.tenantPartyId,
              participantRole: p.participantRole,
              startsOn: renewal?.proposedStartsOn ?? p.startsOn,
              ...(!renewal && p.endsOn ? { endsOn: p.endsOn } : {}),
              ...(p.notes ? { notes: p.notes } : {}),
            }))
        : [{}],
    });
  }
  return (
    <>
      {(definition.formKey.startsWith("lease.renewal.") ||
        definition.formKey.startsWith("lease.termination.")) &&
        lease && <LeaseRenewalContextBanner lease={lease} />}
      {priorLease.data && (
        <p>
          {renewal ? "Renewing " : "Replacing "}
          <Link to={`/leases/${priorLease.data.id}`}>
            lease starting {leaseDate(priorLease.data.contractStartsOn)}
          </Link>
          . Review the dates, participants and terms before saving.
        </p>
      )}
      <CommandLoader
        onSaved={onSaved}
        definition={definition}
        sourceId={target}
        childId={child}
        revision={lease?.leaseRevision ?? 0}
        initial={initial}
        checkSource={
          definition.formKey === "lease.create"
            ? (values) => {
                const start =
                  typeof values.contractStartsOn === "string" ? values.contractStartsOn : "";
                const end = typeof values.contractEndsOn === "string" ? values.contractEndsOn : "";
                if (start && end && end <= start)
                  return Promise.reject(new Error("Contract end date must follow its start date."));
                return Promise.resolve();
              }
            : source.data?.space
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
          ["lease.create", "lease.patch", "lease.term.replace"].includes(definition.formKey)
            ? (values, disabled, onChange) => (
                <LeaseFields
                  schema={definition.schema}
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
                                />
                              )
                            : undefined
        }
        choices={{
          proposalId: proposalChoices,
        }}
        returnTo={target || priorId ? `/leases/${target ?? priorId}` : "/leasing"}
      />
    </>
  );
}

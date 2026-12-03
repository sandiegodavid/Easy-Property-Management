import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import {
  ParentBackLink,
  SourceWorkflowLink as Link,
  useSourceNavigationState,
} from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { workflows } from "@epm/contracts/workflows";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, CommandLoader, workflowUrl } from "./command";
import { useSaveCompletion } from "./saved-command";
import { useEffect, useState } from "react";
import { PortfolioStatusSummary, statusLabel } from "./portfolio-status";
import { propertyUnitsLabel, rentableUnitLabel } from "../shared/property-labels";
import {
  availabilityText,
  hasCurrentLeaseOccupancy,
  leaseStatusLabel,
} from "../shared/leasing-status";
import { formatDate } from "../shared/presentation";
import { useWorkflowRecovery } from "./use-workflow-recovery";
import { usePropertyRecord } from "../shared/use-property-record";
import { History, readResult } from "./reads";

const editableAvailability = ["available_now", "available_on", "not_available"];

type Space = components["schemas"]["SpaceStatusResponse"];
export function PortfolioEntry() {
  return (
    <section aria-label="Property setup">
      <PortfolioStatusSummary />
    </section>
  );
}
export function PropertyCreateButton() {
  const navigationState = useSourceNavigationState();
  const { scope } = useWorkspace();
  const navigate = useNavigate();
  const location = useLocation();
  return (
    <button
      type="button"
      disabled={!scope.canWrite}
      onClick={() => {
        void navigate(workflowUrl("portfolio.property.create"), {
          state: navigationState(
            { returnTo: location.pathname + location.search },
            workflowUrl("portfolio.property.create"),
          ),
        });
      }}
    >
      Create property
    </button>
  );
}
export function PortfolioRecord({ id }: { id: string; view?: "setup" | "spaces" }) {
  const { scope } = useWorkspace();
  const result = usePropertyRecord(id);
  const { hash } = useLocation();
  const loaded = !!result.data;
  useEffect(() => {
    if (!loaded || !hash.startsWith("#rental-")) return;
    const frame = requestAnimationFrame(() => {
      const rental = document.getElementById(hash.slice(1));
      const heading = rental?.querySelector("h4");
      rental?.scrollIntoView({ block: "start" });
      heading?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [hash, loaded]);
  const canManageLeases =
    scope.canWrite &&
    result.data?.status === "active" &&
    result.data.spaces.some((space) => space.status === "active");
  const leaseDrafts = useQuery({
    queryKey: scope.key("property-rental-lease-drafts", id),
    enabled:
      canManageLeases ||
      !!result.data?.spaces.some((space) => space.currentOccupancy.sourceKind === "lease"),
    queryFn: async ({ signal }) => {
      const data = readResult(
        await api.GET("/api/operator/properties/{subject_id}/overview", {
          signal,
          params: { path: { subject_id: id }, query: { section: "leases", sectionLimit: 1 } },
        }),
      );
      const section = data.sections.leases;
      if (section?.kind !== "leases" || section.availability !== "available") {
        throw new Error("Lease actions are temporarily unavailable.");
      }
      return section;
    },
  });
  if (result.isPending) return <p role="status">Loading property units…</p>;
  if (result.error) return <p role="alert">{result.error.message}</p>;
  const item = result.data;
  const summary = item.statusSummary;
  const unitLabel = propertyUnitsLabel(item.inventoryLayout);
  const isOfficeSuites = item.inventoryLayout === "office_suites";
  return (
    <section aria-label={`Property ${unitLabel.toLowerCase()}`} className="property-spaces">
      {isOfficeSuites && item.status === "active" && (
        <div className="property-setup-actions" data-status={item.status}>
          <CommandLinks
            target={id}
            keys={["portfolio.space.create"]}
            title="Suite actions"
            labels={{ "portfolio.space.create": "Add suite" }}
            collapsible={false}
            asButtons
          />
        </div>
      )}
      {item.spaces.length > 1 && (
        <dl className="property-space-summary">
          {[
            [
              unitLabel === "Suites" ? "Active suites" : `Active ${unitLabel.toLowerCase()}`,
              summary.activeSpaceCount,
            ],
            ["Occupied", summary.occupiedCount],
            ["Vacant", summary.vacantCount],
            [
              "Needs review",
              item.spaces.filter((space) => space.attentionReasons.length > 0).length,
            ],
            ["Available now", summary.availableNowCount],
            ["Available later", summary.availableLaterCount],
          ].map(([name, count]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{count}</dd>
            </div>
          ))}
        </dl>
      )}
      {canManageLeases && leaseDrafts.isError && (
        <p role="status">
          Lease actions are unavailable.{" "}
          <button type="button" onClick={() => void leaseDrafts.refetch()}>
            Retry
          </button>
        </p>
      )}
      <div className="property-space-grid">
        {item.spaces.map((space) => (
          <SpaceRecord
            key={space.id}
            space={space}
            propertyId={id}
            isOfficeSuites={isOfficeSuites}
            draftId={
              (space.currentOccupancy.occupancyStatus === "vacant"
                ? leaseDrafts.data?.latestDrafts?.[space.id]
                : undefined) ?? leaseDrafts.data?.pastStartDrafts?.[space.id]
            }
            vacancyLeaseStatus={
              leaseDrafts.data?.vacancyLeases?.[space.currentOccupancy.sourceId ?? ""]
            }
          />
        ))}
      </div>
      {!item.spaces.length && <p>No {unitLabel.toLowerCase()} recorded.</p>}
    </section>
  );
}
function SpaceRecord({
  space,
  propertyId,
  isOfficeSuites = false,
  draftId,
  vacancyLeaseStatus,
}: {
  space: Space;
  propertyId: string;
  isOfficeSuites?: boolean;
  draftId?: string;
  vacancyLeaseStatus?: string;
}) {
  const { scope } = useWorkspace();
  const navigate = useNavigate();
  const location = useLocation();
  const attentionLabels = {
    availability_unknown: "Availability hasn’t been set.",
    occupancy_unknown: "Occupancy hasn’t been set.",
    source_conflict: "Status records conflict and need review.",
    missing_status_record: "A required status record is missing.",
  };
  const unknownOccupancy = space.currentOccupancy.occupancyStatus === "unknown";
  const manualOccupancy = space.currentOccupancy.sourceKind === "manual";
  const manualLeasing = space.availability.sourceKind === "manual";
  const occupancyNeedsReview = space.attentionReasons.some(
    (reason) => reason.code === "occupancy_unknown",
  );
  const leasingNeedsReview = space.attentionReasons.some(
    (reason) => reason.code === "availability_unknown",
  );
  const canContinueDraft = draftId && !hasCurrentLeaseOccupancy(space.currentOccupancy);
  const readyForLeasing =
    space.status === "active" &&
    space.currentOccupancy.occupancyStatus === "vacant" &&
    space.availability.effectiveStatus === "available_now" &&
    (manualOccupancy || vacancyLeaseStatus === "ended" || vacancyLeaseStatus === "terminated");
  const otherAttentionReasons = space.attentionReasons.filter(
    (reason) => reason.code !== "occupancy_unknown" && reason.code !== "availability_unknown",
  );
  const editableStatus = space.status === "active" && otherAttentionReasons.length === 0;
  return (
    <article
      className="property-space-card"
      id={`rental-${space.id}`}
      aria-label={space.displayName}
    >
      <header className="property-space-header">
        <div>
          <div className="property-space-title-row">
            <h4 tabIndex={-1}>{space.displayName}</h4>
            {isOfficeSuites && space.status === "active" && (
              <>
                <button
                  type="button"
                  disabled={!scope.canWrite}
                  onClick={() => {
                    void navigate(workflowUrl("portfolio.space.patch", propertyId, space.id), {
                      state: { returnTo: location.pathname + location.search },
                    });
                  }}
                >
                  Edit suite
                </button>
                <CommandLinks
                  collapsible={false}
                  asButtons
                  target={propertyId}
                  child={space.id}
                  keys={["portfolio.space.archive"]}
                  title={`Actions for ${space.displayName}`}
                  labels={{ "portfolio.space.archive": "Archive suite" }}
                />
              </>
            )}
            {isOfficeSuites && space.status === "archived" && (
              <CommandLinks
                collapsible={false}
                asButtons
                target={propertyId}
                child={space.id}
                keys={["portfolio.space.restore"]}
                title="Restore suite"
                labels={{ "portfolio.space.restore": "Restore suite" }}
              />
            )}
          </div>
          {(statusLabel(space.spaceKind).toLowerCase() !== space.displayName.toLowerCase() ||
            space.suiteOrFloor) && (
            <p>
              {statusLabel(space.spaceKind)}
              {space.suiteOrFloor && ` · ${space.suiteOrFloor}`}
            </p>
          )}
        </div>
        <span className="property-space-lifecycle">{statusLabel(space.status)}</span>
      </header>
      {otherAttentionReasons.length > 0 && (
        <div className="property-space-attention">
          <div>
            <strong>Needs review</strong>
            <ul>
              {otherAttentionReasons.map((reason, index) => (
                <li key={index}>{attentionLabels[reason.code]}</li>
              ))}
            </ul>
          </div>
          <Link
            to={
              space.currentOccupancy.sourceKind === "lease" && space.currentOccupancy.sourceId
                ? `/leases/${space.currentOccupancy.sourceId}`
                : `/coverage/space/${space.id}/occupancy`
            }
          >
            Review status for {space.displayName}
          </Link>
        </div>
      )}
      <dl className="property-space-status">
        <div
          className="property-space-status-item"
          data-needs-review={occupancyNeedsReview ? "true" : undefined}
        >
          <dt>Occupancy</dt>
          <dd>
            <div className="property-space-value-row">
              <span>
                {unknownOccupancy ? "Not set" : statusLabel(space.currentOccupancy.occupancyStatus)}
              </span>
              {editableStatus && manualOccupancy && !occupancyNeedsReview && (
                <div className="property-space-value-actions">
                  <div className="property-space-occupancy-update">
                    <CommandLinks
                      collapsible={false}
                      asButtons
                      target={space.id}
                      keys={["portfolio.occupancy.change"]}
                      title="Update occupancy"
                      labels={{ "portfolio.occupancy.change": "Update occupancy" }}
                    />
                  </div>
                  {!unknownOccupancy && (
                    <div className="property-space-occupancy-correction">
                      <CommandLinks
                        collapsible={false}
                        asButtons
                        target={space.id}
                        child={space.currentOccupancy.id}
                        keys={["portfolio.occupancy.correct"]}
                        title="Correct an occupancy error"
                        labels={{ "portfolio.occupancy.correct": "Correct an error" }}
                      />
                    </div>
                  )}
                </div>
              )}
            </div>
            {occupancyNeedsReview && (
              <>
                <span className="property-space-note">{attentionLabels.occupancy_unknown}</span>
                {editableStatus && manualOccupancy && (
                  <div className="property-space-callout-action">
                    <button
                      type="button"
                      disabled={!scope.canWrite}
                      className="property-space-primary"
                      onClick={() => {
                        void navigate(
                          `${workflowUrl("portfolio.space.classify", space.id)}&axis=occupancy`,
                          {
                            state: { returnTo: location.pathname + location.search },
                          },
                        );
                      }}
                    >
                      Set occupancy
                    </button>
                  </div>
                )}
              </>
            )}
            {space.currentOccupancy.sourceKind === "lease" && (
              <p className="property-space-note">
                {vacancyLeaseStatus
                  ? `${leaseStatusLabel(vacancyLeaseStatus)} lease recorded this vacancy`
                  : "Occupancy recorded by lease"}
                {space.currentOccupancy.sourceId && (
                  <>
                    {" · "}
                    <Link
                      className="property-space-lease"
                      to={`/leases/${space.currentOccupancy.sourceId}${space.currentOccupancy.occupancyStatus === "vacant" ? "#move-out" : ""}`}
                    >
                      {space.currentOccupancy.occupancyStatus === "vacant"
                        ? "Review recorded move-out"
                        : "View lease"}
                    </Link>
                  </>
                )}
              </p>
            )}
            <span className="property-space-note">
              Since {formatDate(space.currentOccupancy.startsOn)}
              {manualOccupancy && " · Recorded manually"}
            </span>
            {vacancyLeaseStatus === "executed" && (
              <p className="property-space-note">
                Move-out is recorded. End the prior lease or complete its termination before signing
                a new lease for this rental.
              </p>
            )}
          </dd>
        </div>
        <div
          className="property-space-status-item"
          data-needs-review={leasingNeedsReview ? "true" : undefined}
        >
          <dt>Availability</dt>
          <dd>
            <div className="property-space-value-row">
              <span>
                {space.availability.availableOn &&
                space.availability.effectiveStatus === "available_now"
                  ? "Available since "
                  : availabilityText(space.availability.effectiveStatus)}
                {space.availability.availableOn && (
                  <>
                    {space.availability.effectiveStatus === "available_on" ? " · From " : ""}
                    <time dateTime={space.availability.availableOn}>
                      {formatDate(space.availability.availableOn)}
                    </time>
                  </>
                )}
              </span>
              {editableStatus && manualLeasing && !leasingNeedsReview && (
                <button
                  type="button"
                  disabled={!scope.canWrite}
                  className="property-space-primary"
                  onClick={() => {
                    void navigate(workflowUrl("portfolio.availability.change", space.id), {
                      state: { returnTo: location.pathname + location.search },
                    });
                  }}
                >
                  {space.availability.effectiveStatus === "available_on"
                    ? "Change opening date"
                    : "Change availability"}
                </button>
              )}
            </div>
            {leasingNeedsReview && (
              <>
                <span className="property-space-note">{attentionLabels.availability_unknown}</span>
                {editableStatus && manualLeasing && (
                  <div className="property-space-callout-action">
                    <button
                      type="button"
                      disabled={!scope.canWrite}
                      className="property-space-primary"
                      onClick={() => {
                        void navigate(workflowUrl("portfolio.availability.change", space.id), {
                          state: { returnTo: location.pathname + location.search },
                        });
                      }}
                    >
                      Set availability
                    </button>
                  </div>
                )}
              </>
            )}
            {!manualLeasing && (
              <p className="property-space-note">
                {space.availability.sourceKind === "lease" && space.availability.sourceId ? (
                  <Link to={`/leases/${space.availability.sourceId}`}>
                    Review the lease that manages availability
                  </Link>
                ) : (
                  "Availability is managed by the listing source."
                )}
              </p>
            )}
            {space.availability.note && (
              <span className="property-space-note">{space.availability.note}</span>
            )}
            <History
              kind="space_availability"
              id={space.id}
              summary="Availability history"
              snapshotFields={["availabilityStatus", "availableOn", "note", "sourceKind"]}
            />
          </dd>
        </div>
      </dl>
      {space.notes && <p className="property-space-note">{space.notes}</p>}
      {scope.canWrite && space.status === "active" && canContinueDraft && (
        <div className="property-space-callout-action">
          <Link
            className="button-link"
            to={`/leases/${draftId}`}
            state={{ returnTo: location.pathname + location.search }}
          >
            Continue draft
          </Link>
        </div>
      )}
      {scope.canWrite && readyForLeasing && !draftId && (
        <Link to={`/properties/${propertyId}/leases`}>Go to Leases to start a draft</Link>
      )}
      <details>
        <summary>Occupancy history</summary>
        <History
          kind="space_occupancy"
          id={space.currentOccupancy.id}
          summary="Current occupancy changes and reasons"
        />
        {!!space.occupancyHistory?.length && (
          <ul>
            {space.occupancyHistory.map((period) => (
              <li key={period.id}>
                <strong>{statusLabel(period.occupancyStatus)}</strong> from{" "}
                {formatDate(period.startsOn)}
                {period.endsOn && ` until ${formatDate(period.endsOn)}`}
                {" · "}
                {period.sourceKind === "lease" && period.sourceId ? (
                  <Link to={`/leases/${period.sourceId}`}>Recorded by lease</Link>
                ) : (
                  "Recorded manually"
                )}
                {period.recordState !== "valid" && ` · ${statusLabel(period.recordState)}`}
                {period.note && <p>{period.note}</p>}
                <History
                  kind="space_occupancy"
                  id={period.id}
                  summary="Recorded changes and reasons"
                />
              </li>
            ))}
          </ul>
        )}
      </details>
      {space.scheduledOccupancyTimeline.length > 0 && (
        <section className="property-space-scheduled" aria-label="Scheduled occupancy">
          <h5>Scheduled occupancy</h5>
          {space.scheduledOccupancyTimeline.map((period) => (
            <article key={period.id}>
              <p>
                <strong>{statusLabel(period.occupancyStatus)}</strong> from{" "}
                <time dateTime={period.startsOn}>{formatDate(period.startsOn)}</time>
                {period.endsOn && (
                  <>
                    {" "}
                    until <time dateTime={period.endsOn}>{formatDate(period.endsOn)}</time>
                  </>
                )}
              </p>
              {period.note && <p className="property-space-note">{period.note}</p>}
              {period.sourceKind === "manual" &&
                period !== space.scheduledOccupancyTimeline.at(-1) && (
                  <p className="property-space-note">
                    Review the later transition on{" "}
                    {formatDate(space.scheduledOccupancyTimeline.at(-1)!.startsOn)} before changing
                    this entry.
                  </p>
                )}
              {period.sourceKind === "lease" && (
                <p className="property-space-note">
                  Occupancy scheduled by lease
                  {period.sourceId && (
                    <>
                      {" · "}
                      <Link className="property-space-lease" to={`/leases/${period.sourceId}`}>
                        View lease
                      </Link>
                    </>
                  )}
                </p>
              )}
              {editableStatus &&
                period.sourceKind === "manual" &&
                period === space.scheduledOccupancyTimeline.at(-1) && (
                  <CommandLinks
                    collapsible={false}
                    asButtons
                    target={space.id}
                    child={period.id}
                    keys={["portfolio.occupancy.reschedule", "portfolio.occupancy.cancel"]}
                    title={`Scheduled transition ${period.startsOn}`}
                    labels={{ "portfolio.occupancy.reschedule": "Edit scheduled occupancy" }}
                  />
                )}
            </article>
          ))}
        </section>
      )}
    </article>
  );
}

export function PortfolioCommand() {
  const { completed, onSaved } = useSaveCompletion();
  const [params] = useSearchParams();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"));
  const target = params.get("target") ?? undefined;
  const { scope } = useWorkspace();
  const { resume, recovery, child } = useWorkflowRecovery(definition);
  const [session] = useState(() => crypto.randomUUID());
  const source = useQuery({
    queryKey: scope.key("portfolio-command-source", session, definition?.sourceKind, target),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    enabled: !!target && !!definition?.sourceKind && (!resume || !!recovery.data),
    queryFn: async ({ signal }) => {
      if (definition?.sourceKind === "space") {
        const space = readResult(
          await api.GET("/api/spaces/{space_id}/status", {
            signal,
            params: { path: { space_id: target! } },
          }),
        );
        const property = [
          "portfolio.space.classify",
          "portfolio.availability.change",
          "portfolio.occupancy.change",
        ].includes(definition.formKey)
          ? readResult(
              await api.GET("/api/properties/{property_id}", {
                signal,
                params: { path: { property_id: space.propertyId } },
              }),
            )
          : null;
        return { revision: space.revision, initial: {}, space, property };
      }
      const property = readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: target! } },
        }),
      );
      if (child && !property.spaces.some((item) => item.id === child))
        throw new Error("This rental does not belong to the selected property.");
      const rental = property.spaces.find((item) => item.id === child);
      return {
        revision: property.propertyRevision,
        initial:
          definition?.formKey === "portfolio.property.patch"
            ? {
                displayName: property.displayName,
                addressLine1: property.addressLine1,
                addressLine2: property.addressLine2,
                city: property.city,
                region: property.region,
                postalCode: property.postalCode,
                countryCode: property.countryCode,
                timeZone: property.timeZone,
                notes: property.notes,
              }
            : definition?.formKey === "portfolio.space.patch" && rental
              ? {
                  displayName: rental.displayName,
                  suiteOrFloor: rental.suiteOrFloor,
                  notes: rental.notes,
                }
              : definition?.formKey === "portfolio.ownerships.replace"
                ? {
                    effectiveOn: property.effectiveLocalDate,
                    ownerships: property.ownerships
                      .filter(
                        (item) =>
                          item.startsOn <= property.effectiveLocalDate &&
                          (!item.endsOn || item.endsOn > property.effectiveLocalDate),
                      )
                      .map((item) => ({
                        ownerKind: item.ownerKind,
                        sharePercent: item.sharePercent,
                        ...(item.partyId ? { partyId: item.partyId } : {}),
                      })),
                  }
                : {},
        property,
        space: null,
      };
    },
  });
  if (!definition || !definition.formKey.startsWith("portfolio."))
    return <p role="alert">This property action is unavailable.</p>;
  if (resume && recovery.isPending) return <p role="status">Loading unfinished form…</p>;
  if (recovery.error) return <p role="alert">{recovery.error.message}</p>;
  if (definition.sourceKind && !target)
    return <p role="alert">Open a property or rental to use this action.</p>;
  if (target && source.isPending) return <p role="status">Loading property details…</p>;
  if (source.error) return <p role="alert">{source.error.message}</p>;
  const initial: Record<string, unknown> =
    definition.formKey === "portfolio.property.create"
      ? {
          countryCode: "US",
          propertyType: "single_family_home",
          ownerships: [{ ownerKind: "local_operator" }],
        }
      : { ...source.data?.initial };
  const space = source.data?.space;
  const changingLeasing = definition.formKey === "portfolio.availability.change";
  const savedAvailability = space?.availability;
  const retainedOpeningDate =
    changingLeasing && savedAvailability?.recordedStatus === "available_on"
      ? (savedAvailability.availableOn ?? undefined)
      : undefined;
  if (changingLeasing && space && savedAvailability) {
    // A resumed form takes precedence over these new-editor defaults.
    if (
      (!resume || recovery.data?.status === "active") &&
      !completed &&
      (space.status !== "active" || savedAvailability.sourceKind !== "manual")
    ) {
      return (
        <>
          <ParentBackLink to={`/properties/${space.propertyId}/units#rental-${space.id}`} />
          <p role="status">
            {space.status !== "active" ? (
              "Restore this rental before changing its availability."
            ) : savedAvailability.sourceKind === "lease" && savedAvailability.sourceId ? (
              <Link to={`/leases/${savedAvailability.sourceId}`}>
                Review availability on the owning lease
              </Link>
            ) : (
              "The listing source manages this rental’s availability."
            )}
          </p>
        </>
      );
    }
    if (savedAvailability.recordedStatus !== "unknown")
      initial.availabilityStatus = savedAvailability.recordedStatus;
    if (retainedOpeningDate) initial.availableOn = retainedOpeningDate;
    if (savedAvailability.note) initial.note = savedAvailability.note;
  }
  if (
    definition.formKey === "portfolio.space.classify" &&
    space &&
    params.get("axis") === "occupancy"
  ) {
    initial.occupancy = { effectiveOn: space.effectiveLocalDate };
  }
  if (definition.formKey === "portfolio.occupancy.reschedule" && space) {
    const period = space.scheduledOccupancyTimeline.at(-1);
    if (
      !resume &&
      !completed &&
      (!period ||
        period.id !== child ||
        period.sourceKind !== "manual" ||
        space.status !== "active")
    ) {
      return (
        <>
          <ParentBackLink to={`/properties/${space.propertyId}/units#rental-${space.id}`} />
          <p role="alert">
            Only the latest scheduled manual occupancy can be edited. Review the rental’s scheduled
            occupancy to continue.
          </p>
        </>
      );
    }
    if (period?.id === child && period)
      Object.assign(initial, {
        occupancyStatus: period.occupancyStatus,
        effectiveOn: period.startsOn,
        note: period.note ?? "",
      });
  }
  if (definition.formKey === "portfolio.occupancy.correct") {
    const period = space?.currentOccupancy.id === child ? space?.currentOccupancy : undefined;
    if (
      !completed &&
      !resume &&
      (!period || period.sourceKind !== "manual" || space?.status !== "active")
    )
      return (
        <>
          <ParentBackLink
            to={space ? `/properties/${space.propertyId}/units#rental-${space.id}` : "/properties"}
          />
          <p role="alert">
            Only the current manual occupancy record can be corrected. Open the rental to review its
            current status and occupancy history.
          </p>
        </>
      );
    if (period)
      initial.occupancy = { occupancyStatus: period.occupancyStatus, effectiveOn: period.startsOn };
  }
  const owners =
    source.data?.property?.ownerships.flatMap((item) =>
      item.partyId && item.party ? [{ id: item.partyId, label: item.party.displayName }] : [],
    ) ?? [];
  const classifying = definition.formKey === "portfolio.space.classify";
  const changingOccupancy = definition.formKey === "portfolio.occupancy.change";
  const otherOccupancyCommand = [
    "portfolio.occupancy.cancel",
    "portfolio.occupancy.replace",
    "portfolio.occupancy.reschedule",
    "portfolio.occupancy.correct",
  ].includes(definition.formKey);
  const statusCommand = classifying || changingLeasing || changingOccupancy;
  const creatingRental = definition.formKey === "portfolio.space.create";
  const editingRental = definition.formKey === "portfolio.space.patch";
  const archivingRental = definition.formKey === "portfolio.space.archive";
  const restoringRental = definition.formKey === "portfolio.space.restore";
  const editingProperty = definition.formKey === "portfolio.property.patch";
  const creatingProperty = definition.formKey === "portfolio.property.create";
  const archivingProperty = definition.formKey === "portfolio.property.archive";
  const restoringProperty = definition.formKey === "portfolio.property.restore";
  const changingOwners = definition.formKey === "portfolio.ownerships.replace";
  const selectedUnit =
    source.data?.space ?? source.data?.property?.spaces.find((item) => item.id === child);
  const unit = selectedUnit ? rentableUnitLabel(selectedUnit.spaceKind) : "suite";
  const unitCommandTitles: Record<string, string> = {
    "portfolio.space.create": "Add suite",
    "portfolio.space.patch": `Edit ${unit}`,
    "portfolio.space.archive": `Archive ${unit}`,
    "portfolio.space.restore": `Restore ${unit}`,
    "portfolio.space.classify": `Classify ${unit}`,
    "portfolio.occupancy.reschedule": "Edit scheduled occupancy",
  };
  const formDefinition =
    changingLeasing || changingOccupancy
      ? {
          ...definition,
          title: changingLeasing
            ? source.data?.space?.availability.effectiveStatus === "unknown"
              ? "Set availability"
              : "Change availability"
            : source.data?.space?.currentOccupancy.occupancyStatus === "unknown"
              ? "Set occupancy"
              : definition.title,
          schema: {
            ...definition.schema,
            properties: {
              ...(changingLeasing
                ? {
                    availabilityStatus: definition.schema.properties!.availabilityStatus,
                    availableOn: definition.schema.properties!.availableOn,
                  }
                : {
                    occupancyStatus: definition.schema.properties!.occupancyStatus,
                    effectiveOn: definition.schema.properties!.effectiveOn,
                  }),
              note: definition.schema.properties!.note,
              ...definition.schema.properties,
              ...(changingLeasing && {
                availabilityStatus: {
                  ...definition.schema.properties?.availabilityStatus,
                  enum: editableAvailability,
                },
              }),
            },
          },
        }
      : classifying
        ? {
            ...definition,
            title: unitCommandTitles[definition.formKey],
            schema: {
              ...definition.schema,
              properties: {
                ...definition.schema.properties,
                availability: {
                  ...definition.schema.properties?.availability,
                  anyOf: definition.schema.properties?.availability.anyOf?.map((option) =>
                    option.properties?.availabilityStatus
                      ? {
                          ...option,
                          properties: {
                            ...option.properties,
                            availabilityStatus: {
                              ...option.properties.availabilityStatus,
                              enum: editableAvailability,
                            },
                          },
                        }
                      : option,
                  ),
                },
              },
            },
          }
        : unitCommandTitles[definition.formKey]
          ? { ...definition, title: unitCommandTitles[definition.formKey] }
          : definition;
  return (
    <div
      className={
        changingOwners
          ? "space-status-command ownership-command"
          : editingProperty || creatingProperty
            ? `space-status-command property-edit-command${creatingProperty ? " property-create-command" : ""}`
            : statusCommand ||
                otherOccupancyCommand ||
                creatingRental ||
                editingRental ||
                archivingRental ||
                restoringRental ||
                archivingProperty ||
                restoringProperty
              ? `space-status-command${archivingRental || archivingProperty ? " space-archive-command space-status-single-form" : creatingRental || editingRental || restoringRental || restoringProperty ? " space-edit-command space-status-single-form" : changingLeasing ? " space-leasing-command space-status-single-form" : changingOccupancy || otherOccupancyCommand ? " space-occupancy-command space-status-single-form" : ""}`
              : undefined
      }
    >
      {!completed && (
        <>
          {changingOwners && source.data?.property && (
            <>
              <ParentBackLink to={`/properties/${source.data.property.id}/overview`}>
                ← Back to {source.data.property.displayName}
              </ParentBackLink>
              <section className="property-edit-context" aria-label="Selected property">
                <h2>{source.data.property.displayName}</h2>
                <p>
                  {[
                    source.data.property.addressLine1,
                    source.data.property.city,
                    source.data.property.region,
                  ]
                    .filter(Boolean)
                    .join(", ")}
                </p>
              </section>
            </>
          )}
          {(editingProperty || archivingProperty || restoringProperty) && source.data?.property && (
            <>
              <ParentBackLink to={`/properties/${source.data.property.id}/overview`}>
                ← Back to {source.data.property.displayName}
              </ParentBackLink>
              <section className="property-edit-context" aria-label="Selected property">
                <h2>{source.data.property.displayName}</h2>
                {archivingProperty && (
                  <div className="space-archive-notice">
                    <p>
                      Archiving hides this property from active views while preserving all leases,
                      rent, expense, and maintenance history.
                    </p>
                    <p>End active leases and clear scheduled occupancy changes before archiving.</p>
                  </div>
                )}
                {restoringProperty && (
                  <div className="space-archive-notice">
                    <p>
                      Restoring returns this property to active views with its existing history
                      intact.
                    </p>
                  </div>
                )}
              </section>
            </>
          )}
          {creatingRental && source.data?.property && (
            <>
              <ParentBackLink to={`/properties/${source.data.property.id}/units`}>
                ← Back to {source.data.property.displayName}
              </ParentBackLink>
              <section className="property-edit-context" aria-label="Selected property">
                <h2>{source.data.property.displayName}</h2>
              </section>
            </>
          )}
          {(editingRental || archivingRental || restoringRental) &&
            source.data?.property &&
            selectedUnit && (
              <>
                <ParentBackLink to={`/properties/${source.data.property.id}/units`}>
                  ← Back to {source.data.property.displayName}
                </ParentBackLink>
                <section
                  className="space-classification-context"
                  aria-label="Selected property and rental"
                >
                  <p className="space-classification-property">
                    {source.data.property.displayName}
                  </p>
                  <h2>{selectedUnit.displayName}</h2>
                  {archivingRental && (
                    <div className="space-archive-notice">
                      <p>
                        The property and its other suites remain active. This suite’s history stays
                        available.
                      </p>
                      <p>
                        Wait until any occupant moves out and cancel scheduled occupancy changes
                        before archiving. To retire the last active suite, archive the property.
                      </p>
                    </div>
                  )}
                </section>
              </>
            )}
          {(statusCommand || otherOccupancyCommand) && source.data?.space && (
            <>
              <ParentBackLink to={`/properties/${source.data.space.propertyId}/units`}>
                ← Back to {source.data.property?.displayName ?? "property"}
              </ParentBackLink>
              <section
                className="space-classification-context"
                aria-label="Selected property and rental"
              >
                <p className="space-classification-property">{source.data.property?.displayName}</p>
                <h2>{source.data.space.displayName}</h2>
                {statusCommand && (
                  <dl>
                    <div>
                      <dt>Current occupancy</dt>
                      <dd>{statusLabel(source.data.space.currentOccupancy.occupancyStatus)}</dd>
                    </div>
                    <div>
                      <dt>Current availability</dt>
                      <dd>
                        {availabilityText(
                          source.data.space.availability.effectiveStatus,
                          source.data.space.availability.availableOn,
                        )}
                      </dd>
                    </div>
                  </dl>
                )}
                {changingOccupancy && source.data.space.currentOccupancy.sourceKind === "lease" && (
                  <p>Use Leasing to change occupancy recorded by a lease.</p>
                )}
                {changingOccupancy && source.data.space.currentOccupancy.sourceKind !== "lease" && (
                  <p className="field-hint">
                    Each rental can have one occupancy transition per day. Choose a future date to
                    schedule a change.
                    {source.data.space.currentOccupancy.startsOn ===
                      source.data.space.effectiveLocalDate &&
                      " Today already has an occupancy record."}
                    {source.data.space.currentOccupancy.startsOn ===
                      source.data.space.effectiveLocalDate &&
                      source.data.space.currentOccupancy.occupancyStatus !== "unknown" && (
                        <>
                          {" "}
                          <Link
                            to={workflowUrl(
                              "portfolio.occupancy.correct",
                              source.data.space.id,
                              source.data.space.currentOccupancy.id,
                            )}
                          >
                            Correct today’s recorded occupancy
                          </Link>{" "}
                          if the entry was wrong.
                        </>
                      )}
                  </p>
                )}
              </section>
            </>
          )}
          {definition.formKey === "portfolio.property.create" && (
            <ParentBackLink to="/properties">← Back to Properties</ParentBackLink>
          )}
          {!statusCommand &&
            !otherOccupancyCommand &&
            !creatingRental &&
            !editingRental &&
            !archivingRental &&
            !restoringRental &&
            !editingProperty &&
            !archivingProperty &&
            !restoringProperty &&
            !changingOwners &&
            !creatingProperty &&
            (source.data?.property || selectedUnit) && (
              <section
                className="property-edit-context"
                aria-label={selectedUnit ? "Selected rental" : "Selected property"}
              >
                {selectedUnit && source.data?.property && <p>{source.data.property.displayName}</p>}
                <h2>{selectedUnit?.displayName ?? source.data?.property?.displayName}</h2>
              </section>
            )}
          {source.data?.space && statusCommand && (
            <p className="space-classification-date">
              {classifying ? "Classification takes effect today" : "Property-local date"}:{" "}
              {formatDate(source.data.space.effectiveLocalDate)} · {source.data.property?.timeZone}.
            </p>
          )}
        </>
      )}
      <CommandLoader
        onSaved={onSaved}
        definition={formDefinition}
        retainedOpeningDate={retainedOpeningDate}
        renderContext={
          changingLeasing && space
            ? (values) => {
                const choice =
                  typeof values.availabilityStatus === "string" ? values.availabilityStatus : "";
                const date = typeof values.availableOn === "string" ? values.availableOn : null;
                if (!choice || (choice === "available_on" && !date)) return null;
                if (
                  choice === "available_on" &&
                  date &&
                  date < space.effectiveLocalDate &&
                  date !== retainedOpeningDate
                )
                  return null;
                const result =
                  choice === "available_on" && date && date <= space.effectiveLocalDate
                    ? "available_now"
                    : choice;
                return (
                  <p>
                    After saving:{" "}
                    {availabilityText(
                      result,
                      choice === "available_on" && date !== space.effectiveLocalDate ? date : null,
                    )}
                    .
                  </p>
                );
              }
            : undefined
        }
        propertyTimeZone={source.data?.property?.timeZone}
        portfolioLocalDate={statusCommand ? space?.effectiveLocalDate : undefined}
        rentalKind={unit}
        submitLabel={
          definition.formKey === "portfolio.occupancy.reschedule"
            ? "Save scheduled occupancy"
            : undefined
        }
        sourceId={target}
        childId={child}
        revision={source.data?.revision ?? 0}
        initial={initial}
        choices={{ partyId: owners }}
        returnTo={
          source.data?.space
            ? `/properties/${source.data.space.propertyId}/units${changingLeasing ? `#rental-${source.data.space.id}` : ""}`
            : (editingProperty || archivingProperty || restoringProperty || changingOwners) &&
                source.data?.property
              ? `/properties/${source.data.property.id}/overview`
              : (creatingRental || editingRental || archivingRental || restoringRental) &&
                  source.data?.property
                ? `/properties/${source.data.property.id}/units`
                : undefined
        }
      />
    </div>
  );
}

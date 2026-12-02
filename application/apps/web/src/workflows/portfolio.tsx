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
import { Facts, readResult } from "./reads";
import { useState } from "react";
import { PortfolioStatusSummary, statusLabel } from "./portfolio-status";
import { PageAsOf } from "../shared/page-as-of";
import { propertyUnitsLabel, rentableUnitLabel } from "../shared/property-labels";
import { formatDate } from "../shared/presentation";
import { useWorkflowRecovery } from "./use-workflow-recovery";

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
export function PortfolioRecord({ id, view = "setup" }: { id: string; view?: "setup" | "spaces" }) {
  const { scope } = useWorkspace();
  const result = useQuery({
    queryKey: scope.key("portfolio-record", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: id } },
        }),
      ),
  });
  const navigate = useNavigate();
  const location = useLocation();
  if (result.isPending) return <p role="status">Loading property setup…</p>;
  if (result.error) return <p role="alert">{result.error.message}</p>;
  const item = result.data;
  if (view === "spaces") {
    const summary = item.statusSummary;
    const unitLabel = propertyUnitsLabel(item.inventoryLayout);
    const isOfficeSuites = item.inventoryLayout === "office_suites";
    return (
      <section aria-label={`Property ${unitLabel.toLowerCase()}`} className="property-spaces">
        <PageAsOf asOf={item.asOf} priority={1} />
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
        <div className="property-space-grid">
          {item.spaces.map((space) => (
            <SpaceRecord
              key={space.id}
              space={space}
              propertyId={id}
              isOfficeSuites={isOfficeSuites}
            />
          ))}
        </div>
        {!item.spaces.length && <p>No {unitLabel.toLowerCase()} recorded.</p>}
      </section>
    );
  }
  return (
    <section aria-label="Property setup" className="context-section property-details">
      <PageAsOf asOf={item.asOf} priority={1} />
      <section className="property-details-panel" aria-label="Property information">
        <div className="property-setup-actions" data-status={item.status}>
          <CommandLinks
            target={id}
            keys={
              item.status === "archived"
                ? ["portfolio.property.restore"]
                : [
                    "portfolio.property.patch",
                    ...(item.inventoryLayout === "office_suites" ? ["portfolio.space.create"] : []),
                    "portfolio.property.archive",
                  ]
            }
            title="Property actions"
            labels={{
              "portfolio.property.patch": "Edit property",
              "portfolio.space.create": "Add suite",
            }}
            collapsible={false}
            asButtons
          />
        </div>
        <Facts
          value={{
            propertyType: statusLabel(item.propertyType),
            inventoryLayout: statusLabel(item.inventoryLayout),
            timeZone: item.timeZone,
            status: statusLabel(item.status),
          }}
          fields={["propertyType", "inventoryLayout", "timeZone", "status"]}
        />
        {item.notes && <p className="property-details-notes">{item.notes}</p>}
      </section>
      {item.inventoryLayout === "office_suites" && (
        <section className="property-details-panel" aria-label="Suites">
          <h3>Suites</h3>
          {item.spaces.length > 0 ? (
            <div className="property-space-grid">
              {item.spaces.map((space) => (
                <article
                  key={space.id}
                  className="property-space-card"
                  aria-label={space.displayName}
                >
                  <header className="property-space-header">
                    <div>
                      <div className="property-space-title-row">
                        <h4>{space.displayName}</h4>
                        {space.status === "active" && (
                          <>
                            <button
                              type="button"
                              disabled={!scope.canWrite}
                              onClick={() => {
                                void navigate(workflowUrl("portfolio.space.patch", id, space.id), {
                                  state: { returnTo: location.pathname + location.search },
                                });
                              }}
                            >
                              Edit suite
                            </button>
                            <CommandLinks
                              collapsible={false}
                              asButtons
                              target={id}
                              child={space.id}
                              keys={["portfolio.space.archive"]}
                              title={`Actions for ${space.displayName}`}
                              labels={{ "portfolio.space.archive": "Archive suite" }}
                            />
                          </>
                        )}
                        {space.status === "archived" && (
                          <CommandLinks
                            collapsible={false}
                            asButtons
                            target={id}
                            child={space.id}
                            keys={["portfolio.space.restore"]}
                            title="Restore suite"
                            labels={{ "portfolio.space.restore": "Restore suite" }}
                          />
                        )}
                      </div>
                      {space.suiteOrFloor && <p>{space.suiteOrFloor}</p>}
                    </div>
                    <span className="property-space-lifecycle">{statusLabel(space.status)}</span>
                  </header>
                  {space.notes && <p className="property-space-note">{space.notes}</p>}
                </article>
              ))}
            </div>
          ) : (
            <p>No suites recorded.</p>
          )}
        </section>
      )}
    </section>
  );
}
function SpaceRecord({
  space,
  propertyId,
  isOfficeSuites = false,
}: {
  space: Space;
  propertyId: string;
  isOfficeSuites?: boolean;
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
  const unknownLeasing = space.availability.effectiveStatus === "unknown";
  const manualOccupancy = space.currentOccupancy.sourceKind === "manual";
  const manualLeasing = space.availability.sourceKind === "manual";
  const occupancyNeedsReview = space.attentionReasons.some(
    (reason) => reason.code === "occupancy_unknown",
  );
  const leasingNeedsReview = space.attentionReasons.some(
    (reason) => reason.code === "availability_unknown",
  );
  const otherAttentionReasons = space.attentionReasons.filter(
    (reason) => reason.code !== "occupancy_unknown" && reason.code !== "availability_unknown",
  );
  return (
    <article className="property-space-card" aria-label={space.displayName}>
      <header className="property-space-header">
        <div>
          <div className="property-space-title-row">
            <h4>{space.displayName}</h4>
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
      {isOfficeSuites && space.notes && <p className="property-space-note">{space.notes}</p>}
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
          {space.status === "active" && (
            <button
              type="button"
              disabled={!scope.canWrite}
              className="property-space-primary"
              onClick={() => {
                void navigate(workflowUrl("portfolio.space.classify", space.id), {
                  state: { returnTo: location.pathname + location.search },
                });
              }}
            >
              Review status for {space.displayName}
            </button>
          )}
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
              {space.status === "active" && manualOccupancy && !occupancyNeedsReview && (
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
                {space.status === "active" && manualOccupancy && (
                  <div className="property-space-callout-action">
                    <button
                      type="button"
                      disabled={!scope.canWrite}
                      className="property-space-primary"
                      onClick={() => {
                        void navigate(workflowUrl("portfolio.occupancy.change", space.id), {
                          state: { returnTo: location.pathname + location.search },
                        });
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
                From active lease
                {space.currentOccupancy.sourceId && (
                  <>
                    {" · "}
                    <Link
                      className="property-space-lease"
                      to={`/leases/${space.currentOccupancy.sourceId}`}
                    >
                      View lease
                    </Link>
                  </>
                )}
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
                {unknownLeasing ? "Not set" : statusLabel(space.availability.effectiveStatus)}
              </span>
              {space.status === "active" && manualLeasing && !leasingNeedsReview && (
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
                  Change availability
                </button>
              )}
            </div>
            {leasingNeedsReview && (
              <>
                <span className="property-space-note">{attentionLabels.availability_unknown}</span>
                {space.status === "active" && manualLeasing && (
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
            {space.availability.effectiveStatus === "available_on" &&
              space.availability.availableOn && (
                <time className="property-space-date" dateTime={space.availability.availableOn}>
                  {formatDate(space.availability.availableOn)}
                </time>
              )}
            {space.availability.note && (
              <span className="property-space-note">{space.availability.note}</span>
            )}
            {space.availability.recordedStatus !== space.availability.effectiveStatus && (
              <span className="property-space-note">
                Saved availability: {statusLabel(space.availability.recordedStatus)}
              </span>
            )}
          </dd>
        </div>
      </dl>
      {space.notes && <p className="property-space-note">{space.notes}</p>}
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
              {period.sourceKind === "lease" && (
                <p className="property-space-note">
                  From active lease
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
              {space.status === "active" && period.sourceKind === "manual" && (
                <CommandLinks
                  collapsible={false}
                  asButtons
                  target={space.id}
                  child={period.id}
                  keys={[
                    "portfolio.occupancy.cancel",
                    "portfolio.occupancy.replace",
                    "portfolio.occupancy.reschedule",
                    "portfolio.occupancy.correct",
                  ]}
                  title={`Scheduled transition ${period.startsOn}`}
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
  if (definition.formKey === "portfolio.occupancy.correct") {
    const space = source.data?.space;
    const period =
      space && space.currentOccupancy.id === child
        ? space.currentOccupancy
        : space?.scheduledOccupancyTimeline.find((item) => item.id === child);
    if (!completed && !period)
      return (
        <>
          <ParentBackLink to={space ? `/properties/${space.propertyId}/units` : "/properties"} />
          <p role="alert">
            This occupancy period is no longer available. Choose a period from the rental’s
            occupancy history.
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
  const changingLeasing = definition.formKey === "portfolio.availability.change";
  const changingOccupancy = definition.formKey === "portfolio.occupancy.change";
  const statusCommand = classifying || changingLeasing || changingOccupancy;
  const editingRental = definition.formKey === "portfolio.space.patch";
  const editingProperty = definition.formKey === "portfolio.property.patch";
  const creatingProperty = definition.formKey === "portfolio.property.create";
  const changingOwners = definition.formKey === "portfolio.ownerships.replace";
  const archivingRental = definition.formKey === "portfolio.space.archive";
  const selectedUnit =
    source.data?.space ?? source.data?.property?.spaces.find((item) => item.id === child);
  const unit = selectedUnit ? rentableUnitLabel(selectedUnit.spaceKind) : "suite";
  const unitCommandTitles: Record<string, string> = {
    "portfolio.space.create": "Add suite",
    "portfolio.space.patch": `Edit ${unit}`,
    "portfolio.space.archive": `Archive ${unit}`,
    "portfolio.space.restore": `Restore ${unit}`,
    "portfolio.space.classify": `Classify ${unit}`,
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
            : statusCommand || editingRental || archivingRental
              ? `space-status-command${archivingRental ? " space-archive-command space-status-single-form" : editingRental ? " space-edit-command space-status-single-form" : changingLeasing ? " space-leasing-command space-status-single-form" : changingOccupancy ? " space-occupancy-command space-status-single-form" : ""}`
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
          {editingProperty && source.data?.property && (
            <>
              <ParentBackLink to={`/properties/${source.data.property.id}/overview`}>
                ← Back to {source.data.property.displayName}
              </ParentBackLink>
              <section className="property-edit-context" aria-label="Selected property">
                <h2>{source.data.property.displayName}</h2>
              </section>
            </>
          )}
          {(editingRental || archivingRental) && source.data?.property && selectedUnit && (
            <>
              <ParentBackLink to={`/properties/${source.data.property.id}/units`}>
                ← Back to {source.data.property.displayName}
              </ParentBackLink>
              <section
                className="space-classification-context"
                aria-label="Selected property and rental"
              >
                <p className="space-classification-property">{source.data.property.displayName}</p>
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
          {statusCommand && source.data?.space && (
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
                <dl>
                  <div>
                    <dt>Current occupancy</dt>
                    <dd>{statusLabel(source.data.space.currentOccupancy.occupancyStatus)}</dd>
                  </div>
                  <div>
                    <dt>Current availability</dt>
                    <dd>{statusLabel(source.data.space.availability.effectiveStatus)}</dd>
                    {source.data.space.availability.effectiveStatus === "available_on" &&
                      source.data.space.availability.availableOn && (
                        <dd>
                          <time dateTime={source.data.space.availability.availableOn}>
                            {formatDate(source.data.space.availability.availableOn)}
                          </time>
                        </dd>
                      )}
                  </div>
                </dl>
                {changingOccupancy && source.data.space.currentOccupancy.sourceKind === "lease" && (
                  <p>Use Leasing to change occupancy recorded by a lease.</p>
                )}
              </section>
            </>
          )}
          {definition.formKey === "portfolio.property.create" && (
            <ParentBackLink to="/properties">← Back to Properties</ParentBackLink>
          )}
          {!statusCommand &&
            !editingRental &&
            !archivingRental &&
            !editingProperty &&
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
          {source.data?.space && (
            <>
              <PageAsOf asOf={source.data.space.asOf} />
              {statusCommand && (
                <p className="space-classification-date">
                  {classifying ? "Classification takes effect today" : "Property-local date"}:{" "}
                  {formatDate(source.data.space.effectiveLocalDate)} ·{" "}
                  {source.data.property?.timeZone}.
                </p>
              )}
            </>
          )}
        </>
      )}
      <CommandLoader
        onSaved={onSaved}
        definition={formDefinition}
        propertyTimeZone={source.data?.property?.timeZone}
        sourceId={target}
        childId={child}
        revision={source.data?.revision ?? 0}
        initial={initial}
        choices={{ partyId: owners }}
        returnTo={
          source.data?.space
            ? `/properties/${source.data.space.propertyId}/units`
            : (editingProperty || changingOwners) && source.data?.property
              ? `/properties/${source.data.property.id}/overview`
              : (editingRental || archivingRental) && source.data?.property
                ? `/properties/${source.data.property.id}/units`
                : undefined
        }
      />
    </div>
  );
}

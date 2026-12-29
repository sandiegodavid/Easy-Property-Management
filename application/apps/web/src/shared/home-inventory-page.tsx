import { useLocation, useSearchParams } from "react-router-dom";
import { useWorkspace } from "../app/workspace-gate";
import {
  HomeBackLink,
  HomeSourceLink,
  ParentBackLink,
  SourceWorkflowLink,
  useHomeScroll,
} from "./home-navigation";
import { useHomeInventory } from "./home-transport";
import { formatHomeTime } from "./home-time";
import { formatDate } from "./presentation";
import { availabilityText } from "./leasing-status";
import { statusLabel } from "../workflows/portfolio-status";
import type { components } from "@epm/contracts/generated";

type InventoryKind = components["schemas"]["HomeInventoryResponse"]["occupancy"];
const titles: Record<InventoryKind, string> = {
  vacant: "Vacant rental units",
  unknown: "Unknown occupancy",
  scheduled: "Upcoming vacancies",
  opening: "Upcoming leasing openings",
};

function InventoryPage({ occupancy }: { occupancy: InventoryKind }) {
  const [params, setParams] = useSearchParams(),
    location = useLocation();
  const navigationState: unknown = location.state;
  const fromProperties =
    navigationState &&
    typeof navigationState === "object" &&
    "returnTo" in navigationState &&
    typeof navigationState.returnTo === "string" &&
    /^\/properties(?:\?|$)/.test(navigationState.returnTo);
  const propertyId = params.get("propertyId") ?? undefined,
    cursor = params.get("cursor") ?? undefined;
  const requested = Number(params.get("limit") ?? 50);
  const limit = Number.isInteger(requested) && requested >= 1 && requested <= 100 ? requested : 50;
  const read = useHomeInventory(occupancy, propertyId, limit, cursor);
  useHomeScroll(!!read.value);
  function restart() {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    if (cursor) setParams(next, { state: navigationState });
    else read.retry();
  }
  const next = new URLSearchParams(params);
  if (read.value?.nextCursor) next.set("cursor", read.value.nextCursor);
  return (
    <section aria-label="Home rental-unit inventory">
      {fromProperties ? (
        <ParentBackLink to="/properties">← Back to Properties</ParentBackLink>
      ) : (
        <HomeBackLink fallback="/home">Return Home</HomeBackLink>
      )}
      <h2>{titles[occupancy]}</h2>
      {occupancy === "opening" ? (
        <>
          <p>Active rentals with planned leasing openings, earliest property-local date first.</p>
          {propertyId && (
            <SourceWorkflowLink to="/home/inventory?occupancy=opening">
              Show all properties
            </SourceWorkflowLink>
          )}
        </>
      ) : (
        <p>
          Active properties and rental units only. Counts describe recorded occupancy, not leasing
          status or verified physical condition. Unknown occupancy never counts as vacant.
        </p>
      )}
      <button disabled={read.updating} onClick={restart}>
        Restart inventory with current filters
      </button>
      {read.kind === "loading" && (
        <p role="status">{read.elapsed >= 2 ? "Still loading inventory…" : "Loading inventory…"}</p>
      )}
      {read.kind === "failed" ? (
        <p role="alert">
          {read.status === 409
            ? "Inventory changed or its continuation expired. Restart with the same filters."
            : `Inventory unavailable: ${read.message}. No count can be inferred.`}
        </p>
      ) : (
        read.value && (
          <>
            <p>
              {read.value.matchingTotal} matching{" "}
              {occupancy === "opening"
                ? read.value.matchingTotal === 1
                  ? "leasing opening"
                  : "leasing openings"
                : occupancy === "scheduled"
                  ? read.value.matchingTotal === 1
                    ? "scheduled vacancy"
                    : "scheduled vacancies"
                  : `${occupancy} rental ${read.value.matchingTotal === 1 ? "unit" : "units"}`}{" "}
              · As of <time dateTime={read.value.asOf}>{formatHomeTime(read.value.asOf)}</time>
            </p>
            {read.value.items.length === 0 && <p>No matching rental units at this capture.</p>}
            <ul className="result-card-list">
              {read.value.items.map((item) => (
                <li className="child-record-card inventory-result-card" key={item.spaceId}>
                  <header className="child-record-heading">
                    <h3>{item.propertyName}</h3>
                    <span className="record-pill">
                      {item.scheduledVacancyOn
                        ? `Vacant from ${formatDate(item.scheduledVacancyOn)}`
                        : item.occupancy === "unknown"
                          ? "Needs occupancy classification"
                          : statusLabel(item.occupancy)}
                    </span>
                  </header>
                  <p className="inventory-unit-name">{item.spaceName}</p>
                  <dl className="context-row-facts">
                    {item.scheduledVacancyOn && (
                      <div>
                        <dt>Current occupancy</dt>
                        <dd>{statusLabel(item.occupancy)}</dd>
                      </div>
                    )}
                    <div>
                      <dt>Leasing status</dt>
                      <dd>
                        {item.availability === "unknown"
                          ? "Availability not set"
                          : item.availability === "available_on" && item.availableOn
                            ? availabilityText(item.availability, item.availableOn)
                            : item.availability
                              ? statusLabel(item.availability)
                              : "Unavailable"}
                      </dd>
                    </div>
                    <div>
                      <dt>Property-local date</dt>
                      <dd>{formatDate(item.effectiveLocalDate)}</dd>
                    </div>
                    <div>
                      <dt>Time zone</dt>
                      <dd>{item.timeZone}</dd>
                    </div>
                  </dl>
                  <HomeSourceLink
                    id={`inventory-rental-${item.spaceId}`}
                    to={`/properties/${item.propertyId}/units#rental-${item.spaceId}`}
                  >
                    {occupancy === "opening"
                      ? "Review leasing opening"
                      : "Review occupancy and availability"}
                  </HomeSourceLink>
                </li>
              ))}
            </ul>
            {read.value.nextCursor && (
              <div className="home-collection-pagination">
                <SourceWorkflowLink className="button-link" state={navigationState} to={`?${next}`}>
                  Next inventory page
                </SourceWorkflowLink>
              </div>
            )}
          </>
        )
      )}
    </section>
  );
}

export function HomeInventoryPage() {
  const { bootstrap } = useWorkspace();
  const [params] = useSearchParams();
  if (!bootstrap.capabilities.includes("operator.home"))
    return <p role="alert">Home inventory is unavailable. No records have been loaded.</p>;
  const occupancy = params.get("occupancy");
  return occupancy === "vacant" ||
    occupancy === "unknown" ||
    occupancy === "scheduled" ||
    occupancy === "opening" ? (
    <InventoryPage key={occupancy} occupancy={occupancy} />
  ) : (
    <p role="alert">
      Choose vacant or unknown occupancy, upcoming vacancies, or upcoming leasing openings.
    </p>
  );
}

import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { leasingStatusLabels } from "../shared/leasing-status";
import { formatDate } from "../shared/presentation";
import { formatHomeTime } from "../shared/home-time";
import { SourceWorkflowLink } from "../shared/home-navigation";

export const propertyStatusRefreshMs = 60_000;

export function statusLabel(value: string) {
  return (
    (
      {
        unknown: "Needs classification",
        ...leasingStatusLabels,
        occupied: "Occupied",
        vacant: "Vacant",
        manual: "Recorded manually",
        lease: "Lease-owned",
        listing: "Listing-owned",
        single_family_home: "Single-family home",
        condo: "Condo",
        townhome: "Townhome",
        office: "Office",
        whole_home: "Whole home",
        whole_office: "Whole office",
        office_suites: "Office suites",
        active: "Active",
        archived: "Archived",
      } as Record<string, string>
    )[value] ?? value.replaceAll("_", " ")
  );
}

export function usePortfolioStatusSummary() {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const location = useLocation();
  const propertyId = params.get("propertyId") || undefined;
  const result = useQuery({
    queryKey: scope.key("portfolio-status-summary", propertyId),
    retry: false,
    refetchInterval: params.has("cursor") ? false : propertyStatusRefreshMs,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/portfolio/status-summary", {
          signal,
          params: { query: { propertyId } },
        }),
      ),
  });
  return { result, propertyId, returnTo: location.pathname + location.search };
}

type PortfolioSummary = ReturnType<typeof usePortfolioStatusSummary>;

export function PortfolioOpening({ result, propertyId, returnTo }: PortfolioSummary) {
  if (!result.data || result.error) return null;
  const date = result.data.nearestAvailableOn;
  return (
    <div className="property-directory-opening ui-muted">
      {date ? (
        <>
          <span>
            Next opening:{" "}
            <strong>
              <time dateTime={date}>{formatDate(date)}</time>
            </strong>
          </span>
          <SourceWorkflowLink
            state={{ returnTo }}
            to={`/home/inventory?occupancy=opening${propertyId ? `&propertyId=${encodeURIComponent(propertyId)}` : ""}`}
          >
            View all openings
          </SourceWorkflowLink>
        </>
      ) : (
        <span>No upcoming leasing openings</span>
      )}
    </div>
  );
}

export function PortfolioStatusSummary({ result, propertyId }: PortfolioSummary) {
  const [params] = useSearchParams();
  return (
    <section aria-label="Portfolio occupancy and availability">
      {result.isPending && <p role="status">Loading inventory status…</p>}
      {result.error && <p role="alert">Inventory status unavailable: {result.error.message}</p>}
      {result.data && !result.error && (
        <>
          <p>
            {result.data.activePropertyCount} active properties · {result.data.activeSpaceCount}{" "}
            active rental units {propertyId ? "at the selected property" : "across the portfolio"}.
            Counts are before other directory filters. As of{" "}
            <time dateTime={result.data.asOf}>{formatHomeTime(result.data.asOf)}</time>.
          </p>
          <nav className="property-status-tabs" aria-label="Property status filters">
            {[
              { label: "Occupied", count: result.data.occupiedCount, query: "occupancy=occupied" },
              { label: "Vacant", count: result.data.vacantCount, query: "occupancy=vacant" },
              {
                label: "Occupancy not set",
                count: result.data.unknownOccupancyCount,
                query: "occupancy=unknown",
              },
              {
                label: "Available now",
                count: result.data.availableNowCount,
                query: "availability=available_now",
              },
              {
                label: "Available later",
                count: result.data.availableLaterCount,
                query: "availability=available_on",
              },
              {
                label: "Not available",
                count: result.data.notAvailableCount,
                query: "availability=not_available",
              },
              {
                label: "Availability not set",
                count: result.data.unknownAvailabilityCount,
                query: "availability=unknown",
              },
              {
                label: "Needs review",
                count: result.data.needsAttentionSpaceCount,
                query: "needsAttention=true",
              },
            ].map((item) => {
              const [key, value] = item.query.split("=");
              const selected = params.get(key) === value;
              const next = new URLSearchParams(params);
              next.delete("occupancy");
              next.delete("availability");
              next.delete("needsAttention");
              next.delete("cursor");
              next.set("state", "active");
              if (!selected) next.set(key, value);
              return (
                <Link
                  key={item.query}
                  to={`/properties?${next.toString()}`}
                  aria-current={selected ? "page" : undefined}
                >
                  {item.label}: <span>{item.count}</span>
                </Link>
              );
            })}
          </nav>
        </>
      )}
    </section>
  );
}

export function LocalPlan() {
  const { scope } = useWorkspace();
  const summary = useQuery({
    queryKey: scope.key("portfolio-status-summary", undefined),
    queryFn: async ({ signal }) =>
      readResult(await api.GET("/api/portfolio/status-summary", { signal })),
  });
  return (
    <section className="settings-card" aria-label="Local workspace">
      <h3>Local edition · Unlimited units</h3>
      <Link to="/properties?units=all">
        {summary.isPending
          ? "Checking units…"
          : summary.isError
            ? "Count unavailable"
            : `${summary.data.activeSpaceCount} active units`}{" "}
        · View unit breakdown
      </Link>
      <p>You manage storage and backups on this device. There is no automatic cloud sync.</p>
    </section>
  );
}

export function UnitBreakdown() {
  const state = useLocation().state as { returnTo?: string } | null;
  const resume =
    typeof state?.returnTo === "string" &&
    state.returnTo.startsWith("/properties?") &&
    state.returnTo.includes("resume=")
      ? state.returnTo
      : null;
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const offset = Number(params.get("offset")) || 0;
  const revision = params.get("revision") ?? undefined;
  const result = useQuery({
    queryKey: scope.key("unit-breakdown", String(offset), revision),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/portfolio/unit-breakdown", {
          signal,
          params: { query: { offset, revision } },
        }),
      ),
  });
  const data = result.data;
  function go(next: number) {
    if (data) setParams({ units: "all", offset: String(next), revision: data.revision }, { state });
  }
  return (
    <section className="settings-card unit-breakdown" aria-labelledby="unit-heading">
      {resume ? (
        <Link to={resume}>← Return to saved draft</Link>
      ) : (
        <Link to="/settings">← Back to Settings</Link>
      )}
      <h2 id="unit-heading">Properties · Unit breakdown</h2>
      <p>
        Each active home, whole office or suite counts once, even when vacant or managed for another
        owner. Archived rentals and all rentals at archived properties are excluded.
      </p>
      {result.isPending ? (
        <p role="status">Loading units…</p>
      ) : result.isError ? (
        <p role="alert">
          Unit breakdown unavailable.{" "}
          <button type="button" onClick={() => void result.refetch()}>
            Retry
          </button>
        </p>
      ) : (
        data && (
          <>
            <h3>
              {data.active} active · {data.excluded} excluded
            </h3>
            {data.restarted && (
              <p role="status">
                Properties or rentals changed. The breakdown restarted on the first page.
              </p>
            )}
            {!data.properties.length && <p>No properties on this page.</p>}
            {data.properties.map((property) => {
              const count = property.archived
                ? 0
                : property.spaces.filter((space) => !space.archived).length;
              return (
                <details key={property.id}>
                  <summary>
                    <strong>{property.name}</strong>
                    {property.archived ? " · Archived" : ""} · {count} active ·{" "}
                    {property.spaces.length - count} excluded
                  </summary>
                  <ul>
                    {property.spaces.map((space, index) => (
                      <li key={index}>
                        {space.name} ·{" "}
                        {property.archived
                          ? "Excluded (property archived)"
                          : space.archived
                            ? "Excluded (archived)"
                            : "Active"}
                      </li>
                    ))}
                  </ul>
                  <Link to={`/properties/${property.id}/units`}>
                    View rentals at {property.name}
                  </Link>
                </details>
              );
            })}
            {offset > 0 && !data.restarted && (
              <button type="button" onClick={() => go(Math.max(0, offset - 25))}>
                Previous properties
              </button>
            )}
            {data.nextOffset !== null && (
              <button type="button" onClick={() => go(data.nextOffset!)}>
                Next properties
              </button>
            )}
          </>
        )
      )}
      <p>
        <Link to="/properties">View property directory</Link>
      </p>
    </section>
  );
}

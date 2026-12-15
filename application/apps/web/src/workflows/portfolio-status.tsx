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

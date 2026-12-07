import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { ParentBackLink } from "../shared/home-navigation";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { formatDate } from "../shared/presentation";
import { usePropertyRecord } from "../shared/use-property-record";
import { LeaseNamePicker } from "./lease-fields";
import { MoneyResultsPager } from "./money-property-pages";
import { readResult } from "./reads";

export function DepositLeasePicker() {
  const { scope } = useWorkspace();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const [propertyId, setPropertyId] = useState(params.get("propertyId") ?? "");
  const [spaceId, setSpaceId] = useState("");
  const [tenantPartyId, setTenant] = useState("");
  const [cursor, setCursor] = useState<string>();
  const property = usePropertyRecord(propertyId);
  const leases = useQuery({
    queryKey: scope.key("deposit-setup-leases", propertyId, spaceId, tenantPartyId, cursor),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/directory", {
          signal,
          params: {
            query: {
              propertyId: propertyId || undefined,
              spaceId: spaceId || undefined,
              tenantPartyId: tenantPartyId || undefined,
              cursor,
              limit: 15,
            },
          },
        }),
      ),
  });
  return (
    <>
      <ParentBackLink to="/money?tab=deposits">← Back to deposits</ParentBackLink>
      <section className="tidy-form-section" aria-label="Choose lease for deposit">
        <h2>Select lease for security deposit</h2>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div>
            <LeaseNamePicker
              group="properties"
              id={propertyId}
              name={property.data?.displayName}
              disabled={false}
              onSelect={(id) => {
                setPropertyId(id);
                setSpaceId("");
                setCursor(undefined);
              }}
            />
            {property.data && (
              <label>
                Rental
                <select
                  value={spaceId}
                  onChange={(event) => {
                    setSpaceId(event.target.value);
                    setCursor(undefined);
                  }}
                >
                  <option value="">All rentals</option>
                  {property.data.spaces.map((space) => (
                    <option key={space.id} value={space.id}>
                      {space.displayName}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <LeaseNamePicker
            group="tenants"
            id={tenantPartyId}
            disabled={false}
            onSelect={(id) => {
              setTenant(id);
              setCursor(undefined);
            }}
          />
        </div>
        {leases.isFetching && <p role="status">Loading leases…</p>}
        {leases.isError && (
          <div role="alert">
            <p>Leases could not be loaded.</p>
            <button
              type="button"
              onClick={() => (cursor ? setCursor(undefined) : void leases.refetch())}
            >
              Retry leases
            </button>
          </div>
        )}
        {leases.data &&
          leases.data.items.filter((lease) =>
            ["executed", "ended", "terminated"].includes(lease.status),
          ).length === 0 && <p>No eligible signed leases match these selections.</p>}
        <label>
          Lease (required)
          <select
            value=""
            disabled={leases.isFetching}
            onChange={(event) => {
              const next = new URLSearchParams(params);
              next.set("leaseId", event.target.value);
              setParams(next, { replace: true, state: location.state as unknown });
            }}
          >
            <option value="">Choose by rental and lease dates</option>
            {leases.data?.items
              .filter((lease) => ["executed", "ended", "terminated"].includes(lease.status))
              .map((lease) => {
                const end = leaseLastCoveredOn(lease.contractEndsOn);
                return (
                  <option key={lease.id} value={lease.id}>
                    {[
                      lease.propertyName,
                      lease.rentalName,
                      `${formatDate(lease.contractStartsOn)} – ${end ? formatDate(end) : "Month-to-month"}`,
                      leaseStatusLabel(lease.status),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </option>
                );
              })}
          </select>
        </label>
        <MoneyResultsPager
          cursor={cursor}
          nextCursor={leases.data?.nextCursor}
          onPage={setCursor}
        />
      </section>
    </>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { Facts, readResult } from "./reads";

export function ConcernOwnerSearch({
  disabled,
  onSelect,
}: {
  disabled: boolean;
  onSelect: (id: string, name: string) => void;
}) {
  const { scope } = useWorkspace();
  const searchHint = useId();
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSearch(input.trim()), 250);
    return () => clearTimeout(timer);
  }, [input]);
  const owners = useQuery({
    queryKey: scope.key("concern-owner-search", search),
    enabled: search.length >= 2,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { search, includeArchived: true, limit: 25 } },
        }),
      ),
  });
  return (
    <details className="maintenance-create-section">
      <summary>Find another owner</summary>
      <label>
        Find owner by name
        <input
          aria-describedby={searchHint}
          value={input}
          maxLength={200}
          disabled={disabled}
          onChange={(event) => setInput(event.target.value)}
        />
      </label>
      <p id={searchHint}>Enter at least two characters.</p>
      {owners.isFetching && <p role="status">Finding owners…</p>}
      {owners.error && <p role="alert">Owner search is unavailable. Try again.</p>}
      {search === input.trim() && owners.data && (
        <>
          <ul>
            {owners.data.items.map((owner) => (
              <li key={owner.id}>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onSelect(owner.id, owner.displayName)}
                >
                  Use {owner.displayName}
                  {owner.archivedAt ? " (archived)" : ""}
                </button>
              </li>
            ))}
          </ul>
          {!owners.data.items.length && <p>No matching owners.</p>}
        </>
      )}
    </details>
  );
}

export function concernProblem(values: Record<string, unknown>) {
  if (["lease", "tenant", "vacancy"].includes(scalar(values.concernType)) && !values.spaceId)
    return "Select the home, unit or suite for this concern type.";
  if (["lease", "tenant"].includes(scalar(values.concernType)) && !values.leaseId)
    return "Lease and tenant concerns require a lease for the selected rental.";
  if (values.concernType === "tenant" && !values.tenantPartyId)
    return "Choose the tenant named on the selected lease.";
  if (
    values.historicalSelectionConfirmed === true &&
    !scalar(values.historicalSelectionReason, "").trim()
  )
    return "Give a reason for selecting a past relationship.";
  if (values.duplicateConfirmed === true && !scalar(values.duplicateReason, "").trim())
    return "Explain why this is a separate concern.";
  const follow = record(values.followUp);
  if (!!follow.dueAtUtc !== !!follow.dueTimezone)
    return "Enter both a follow-up deadline and its time zone.";
  return undefined;
}

export function ConcernContext({ values }: { values: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const ownerId = scalar(values.ownerPartyId);
  const leaseId = scalar(values.leaseId);
  const owner = useQuery({
    queryKey: scope.key("concern-owner-context", ownerId),
    enabled: !!ownerId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: ownerId } },
        }),
      ),
  });
  const lease = useQuery({
    queryKey: scope.key("concern-lease-context", leaseId),
    enabled: !!leaseId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const problem = concernProblem(values);
  if (!ownerId && !leaseId && !values.replacesConcernId && !problem) return null;
  return (
    <section aria-label="Owner concern review" className="maintenance-create-section">
      <h3>Check the selected context</h3>
      {owner.data && (
        <p>
          Owner: {owner.data.displayName}
          {owner.data.archivedAt && " (archived). Choose a current owner to record this concern."}
        </p>
      )}
      {lease.data && (
        <Facts value={lease.data} fields={["status", "occupancyStartsOn", "actualMoveOutOn"]} />
      )}
      {owner.error && <p role="alert">Owner details are unavailable.</p>}
      {lease.error && <p role="alert">Lease details are unavailable.</p>}
      {!!values.replacesConcernId && (
        <p>
          Check the owner and property for the replacement. The dismissed concern stays in history.
        </p>
      )}
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

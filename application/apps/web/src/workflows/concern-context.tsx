import { record, scalar } from "@epm/contracts/workflows";
import { api } from "@epm/contracts";
import { ResponsiveTable } from "@epm/ui";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../app/workspace-gate";
import { usePropertyRecord } from "../shared/use-property-record";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { formatDate } from "../shared/presentation";
import { label } from "./fields";
import { readResult } from "./reads";
import { SourceWorkflowLink } from "../shared/home-navigation";
import { workUrl } from "./work-links";

export function concernProblem(values: Record<string, unknown>) {
  if (!values.propertyId) return "Choose a property.";
  if (!values.ownerPartyId) return "Choose the property’s current owner.";
  if (!values.concernType) return "Choose a concern type.";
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
  if (values.duplicateConfirmed !== undefined && !scalar(values.duplicateReason).trim())
    return "Explain why this is a separate concern.";
  if (values.duplicateConfirmed === false) return "Confirm this is a separate concern.";
  if (!scalar(values.summary).trim()) return "Enter a summary.";
  if (!scalar(values.description).trim()) return "Describe what the owner reported.";
  const follow = record(values.followUp);
  if (!!follow.dueAtUtc !== !!follow.dueTimezone)
    return "Enter both a follow-up deadline and its time zone.";
  return undefined;
}

export function ConcernContext({
  values,
  prior,
}: {
  values: Record<string, unknown>;
  prior?: Record<string, unknown>;
}) {
  const { scope } = useWorkspace();
  const correcting = !!values.replacesConcernId;
  const propertyId = scalar(values.propertyId);
  const leaseId = scalar(values.leaseId);
  const originId = scalar(values.originatingCommunicationId);
  const ids = [
    ...new Set([scalar(values.ownerPartyId), scalar(values.tenantPartyId)].filter(Boolean)),
  ];
  const property = usePropertyRecord(correcting ? propertyId : "");
  const people = useQuery({
    queryKey: scope.key("concern-correction-people", ids),
    enabled: correcting && ids.length > 0,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/names", {
          signal,
          params: { query: { ids } },
        }),
      ),
  });
  const lease = useQuery({
    queryKey: scope.key("concern-correction-lease", leaseId),
    enabled: correcting && !!leaseId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const origin = useQuery({
    queryKey: scope.key("concern-correction-origin", originId),
    enabled: correcting && !!originId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/communications/{communication_id}", {
          signal,
          params: { path: { communication_id: originId } },
        }),
      ),
  });
  if (!correcting) return null;

  const personName = (key: string) =>
    people.data?.find((item) => item.id === values[key])?.displayName;
  const leaseEnd = leaseLastCoveredOn(lease.data?.contractEndsOn ?? null);
  const rows = [
    ["Owner", "ownerPartyId", prior?.ownerDisplayNameSnapshot, personName("ownerPartyId")],
    ["Property", "propertyId", prior?.propertyDisplayNameSnapshot, property.data?.displayName],
    [
      "Rental",
      "spaceId",
      prior?.spaceDisplayNameSnapshot,
      property.data?.spaces.find((item) => item.id === values.spaceId)?.displayName,
    ],
    [
      "Lease period",
      "leaseId",
      prior?.leaseDisplaySnapshot,
      lease.data &&
        `${formatDate(lease.data.contractStartsOn)} – ${leaseEnd ? formatDate(leaseEnd) : "Open-ended"}`,
    ],
    ["Tenant", "tenantPartyId", prior?.tenantDisplayNameSnapshot, personName("tenantPartyId")],
    [
      "Concern type",
      "concernType",
      prior?.concernType && label(scalar(prior.concernType).replaceAll("_", " ")),
      values.concernType && label(scalar(values.concernType).replaceAll("_", " ")),
    ],
    [
      "Original conversation",
      "originatingCommunicationId",
      prior?.originatingCommunicationId && "Recorded conversation",
      origin.data?.subject,
    ],
  ] satisfies [string, string, unknown, unknown][];
  const changed = prior && rows.some(([, key]) => scalar(values[key]) !== scalar(prior[key]));
  return (
    <section aria-label="Owner concern review" className="maintenance-create-section">
      <h3>Replacing a dismissed concern</h3>
      <p>The dismissed concern stays in history with its tasks and conversations.</p>
      <SourceWorkflowLink to={workUrl("concern", scalar(values.replacesConcernId))}>
        {scalar(prior?.summary, "View dismissed concern")}
      </SourceWorkflowLink>
      {!!record(prior?.successor).id && (
        <p>
          This concern already has a replacement.{" "}
          <SourceWorkflowLink to={workUrl("concern", scalar(record(prior?.successor).id))}>
            View replacement concern
          </SourceWorkflowLink>
        </p>
      )}
      {prior && prior.status !== "dismissed" && (
        <p>Review the current concern before correcting its context.</p>
      )}
      {!prior && <p>The original concern information is unavailable.</p>}
      {prior && (
        <>
          <p>
            Record a replacement when the owner, property, or other context was wrong. The original
            evidence stays with the dismissed concern.
          </p>
          <ResponsiveTable label="Owner concern context comparison" stackOnMobile>
            <table>
              <thead>
                <tr>
                  <th scope="col">Context</th>
                  <th scope="col">Original</th>
                  <th scope="col">Replacement</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(([title, key, before, after]) => (
                  <tr key={key}>
                    <th scope="row">{title}</th>
                    <td data-label="Original">
                      {key === "originatingCommunicationId" && prior[key] ? (
                        <SourceWorkflowLink to={workUrl("communication", scalar(prior[key]))}>
                          View original conversation
                        </SourceWorkflowLink>
                      ) : (
                        scalar(before, "None")
                      )}
                    </td>
                    <td data-label="Replacement">
                      {scalar(after, values[key] ? "Name unavailable" : "None")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ResponsiveTable>
          {!changed && (
            <p>
              Choose the context that needs correcting, or reopen the original concern to continue
              there.
            </p>
          )}
        </>
      )}
    </section>
  );
}

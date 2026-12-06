import type { ReactNode } from "react";
import type { components } from "@epm/contracts/generated";
import { SourceWorkflowLink as Link } from "./home-navigation";
import { leaseLastCoveredOn } from "./lease-dates";
import { formatHomeTime } from "./home-time";
import { formatDate } from "./presentation";

export type RentalDrafts = components["schemas"]["RentalLeaseDraftCandidates"];

export function PropertyLeaseDrafts({
  drafts,
  canWrite,
  propertyId,
  unitId,
  alternateAction,
}: {
  drafts: RentalDrafts;
  canWrite: boolean;
  propertyId: string;
  unitId: string;
  alternateAction?: ReactNode;
}) {
  const [latest, ...others] = drafts.items;
  const hasMore = drafts.matchingTotal > drafts.items.length;
  const allDrafts = new URLSearchParams({ status: "draft", propertyId, spaceId: unitId });
  return (
    <>
      <Link className="button-link" to={`/leases/${latest.id}`}>
        {canWrite ? "Continue draft" : "View draft"}
      </Link>
      {(others.length > 0 || alternateAction) && (
        <details>
          <summary>{others.length > 0 ? "Other drafts" : "Other draft actions"}</summary>
          {others.length > 0 && (
            <ul>
              {others.map((draft) => (
                <li key={draft.id}>
                  <Link to={`/leases/${draft.id}`}>
                    Draft from {formatDate(draft.contractStartsOn)}
                    {draft.contractEndsOn
                      ? ` to ${formatDate(leaseLastCoveredOn(draft.contractEndsOn)!)}`
                      : " (open-ended)"}
                    {" · Created "}
                    {formatHomeTime(draft.createdAt)}
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {hasMore && (
            <Link to={`/leasing?${allDrafts}`}>View all {drafts.matchingTotal} drafts</Link>
          )}
          {alternateAction && <div>{alternateAction}</div>}
        </details>
      )}
    </>
  );
}

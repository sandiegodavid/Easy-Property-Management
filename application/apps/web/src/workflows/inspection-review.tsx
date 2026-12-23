import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { partyNames } from "../shared/party-names";
import { formatDate } from "../shared/presentation";
import { label } from "./fields";
import { readResult } from "./reads";

export type InspectionReport = components["schemas"]["ReportResponse"];
export type InspectionReadiness = components["schemas"]["FinalizationReadinessResponse"];
export type InspectionComparison = components["schemas"]["ComparisonResponse"];

export function useInspectionReadiness(report?: InspectionReport | null) {
  const { scope } = useWorkspace();
  const reportId = report?.id ?? "";
  return useQuery({
    queryKey: scope.key("inspection-readiness", reportId, report?.revision),
    enabled: report?.status === "draft",
    retry: false,
    queryFn: async ({ signal }) => {
      const facts = readResult(
        await api.GET("/api/condition-reports/{report_id}/finalization-readiness", {
          signal,
          params: { path: { report_id: reportId } },
        }),
      );
      return facts;
    },
  });
}

export function useInspectionParticipants(leaseId: string) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("inspection-acknowledgment-names", leaseId),
    enabled: Boolean(leaseId),
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      );
      const names = await partyNames(
        lease.participants.map((person) => person.tenantPartyId),
        signal,
      );
      return new Map(
        lease.participants.map((person) => [
          person.id,
          {
            name: names.get(person.tenantPartyId),
            partyId: person.tenantPartyId,
            role: person.participantRole,
          },
        ]),
      );
    },
  });
}

export function inspectionBlocked(facts: InspectionReadiness) {
  return (
    !facts.draft ||
    facts.leaseVoided ||
    facts.walkthroughInFuture ||
    facts.futureObservationIds.length > 0 ||
    facts.moveOutMissing ||
    !facts.hasObservations ||
    !!facts.incompleteObservationIds.length ||
    !!facts.pendingParticipantIds.length ||
    facts.participantScopeChanged ||
    facts.conflictingFinalizedReport
  );
}

export function InspectionFinalizationSummary({
  report,
  query,
}: {
  report: InspectionReport;
  query: ReturnType<typeof useInspectionReadiness>;
}) {
  const { scope } = useWorkspace();
  const participants = useInspectionParticipants(report.leaseId);
  const facts = query.data;
  const leaseReadiness = useQuery({
    queryKey: scope.key("inspection-lease-move-out", report.leaseId),
    enabled: Boolean(facts?.moveOutMissing && report.leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/action-readiness", {
          signal,
          params: { path: { lease_id: report.leaseId } },
        }),
      ),
  });
  if (query.isPending) return <p role="status">Checking finalization requirements…</p>;
  if (query.isError || !facts)
    return (
      <p role="alert">
        Finalization requirements are unavailable.{" "}
        <button type="button" onClick={() => void query.refetch()}>
          Retry
        </button>
      </p>
    );

  if (facts.leaseVoided) return <p>This lease was voided. The inspection is read-only.</p>;

  return (
    <section className="record-detail-panel" aria-label="Inspection progress">
      <h3 id="inspection-final-review" tabIndex={-1}>
        Before finalizing
      </h3>
      {facts.boundaryOn && (
        <p>
          {report.reportKind === "pre_move_in" ? "Move-in" : "Actual move-out"}{" "}
          {formatDate(facts.boundaryOn)}
        </p>
      )}
      {facts.moveOutMissing &&
        (leaseReadiness.data?.earlyMoveOutOn ? (
          <p>
            Early move-out was recorded for {formatDate(leaseReadiness.data.earlyMoveOutOn)}, but
            the lease is still active.{" "}
            <Link to={`/leases/${report.leaseId}#lease-termination`}>
              Complete early termination
            </Link>{" "}
            or <Link to={`/leases/${report.leaseId}#move-out`}>end the lease</Link> before
            finalizing.
          </p>
        ) : (
          <p>
            <Link to={`/leases/${report.leaseId}#move-out`}>Record actual move-out</Link> before
            finalizing.
          </p>
        ))}
      {facts.walkthroughInFuture && (
        <p>The planned walkthrough date is in the future. Edit the report after the visit.</p>
      )}
      {!!facts.futureObservationIds.length && (
        <p>Update future observation dates before finalizing.</p>
      )}
      {facts.timingReasonRequired && <p>A reason is required for this walkthrough date.</p>}
      {!facts.hasObservations && <p>Add at least one observation.</p>}
      {facts.incompleteObservationIds.length > 0 && (
        <ul>
          {report.areas.flatMap((area) =>
            area.observations
              .filter((item) => facts.incompleteObservationIds.includes(item.id))
              .map((item) => (
                <li key={item.id}>
                  <Link
                    to={`/inspections/${report.id}?observation=${item.id}#observation-${item.id}`}
                  >
                    {area.displayName} · {item.itemName}
                  </Link>
                </li>
              )),
          )}
        </ul>
      )}
      {facts.hasObservations && !facts.incompleteObservationIds.length && (
        <p>All observations complete.</p>
      )}
      {!facts.activeParticipantIds.length && (
        <p>No acknowledgments required for this walkthrough date.</p>
      )}
      {(facts.pendingParticipantIds.length > 0 || facts.participantScopeChanged) && (
        <>
          {scope.canWrite && (
            <p>
              <Link to={`/leasing?workflow=inspection.report.acknowledge&target=${report.id}`}>
                Review pending acknowledgments
              </Link>
            </p>
          )}
          <ul>
            {facts.pendingParticipantIds.map((id) => {
              const person = participants.data?.get(id);
              return (
                <li key={id}>
                  {person?.name ??
                    (participants.isPending
                      ? "Loading participant name…"
                      : "Participant name unavailable")}
                  {person?.role ? ` · ${label(person.role.replaceAll("_", " "))}` : ""}
                </li>
              );
            })}
          </ul>
        </>
      )}
      {facts.conflictingFinalizedReport && (
        <p>A current finalized report already exists. Review the lease inspections.</p>
      )}
    </section>
  );
}

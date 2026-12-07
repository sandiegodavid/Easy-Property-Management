import { useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatUsd } from "../shared/presentation";
import { cents } from "./money-presentation";
import { readResult } from "./reads";

export function LeaseRentCredit({ leaseId }: { leaseId: string }) {
  const { scope } = useWorkspace();
  const credit = useQuery({
    queryKey: scope.key("lease-rent-credit", leaseId),
    queryFn: ({ signal }) =>
      api
        .GET("/api/leases/{lease_id}/rent-credits", {
          signal,
          params: { path: { lease_id: leaseId } },
        })
        .then(readResult),
    retry: false,
  });
  if (credit.isError)
    return (
      <p role="status">
        Tenant credit is unavailable.{" "}
        <button type="button" onClick={() => void credit.refetch()}>
          Retry credit
        </button>
      </p>
    );
  if (!credit.data?.availableMinor) return null;
  return (
    <section className="record-detail-panel" aria-label="Tenant unapplied credit">
      <div className="record-title-line">
        <strong>Tenant credit available: {formatUsd(cents(credit.data.availableMinor))}</strong>
        {scope.canWrite && (
          <Link
            className="button-link"
            to={"/money?workflow=finance.rent_credit.apply&target=" + leaseId}
          >
            Apply tenant credit
          </Link>
        )}
      </div>
    </section>
  );
}

export function RentScheduleCheck({
  leaseId,
  onChecked,
  showManual = true,
  upToDate,
}: {
  leaseId: string;
  onChecked?: () => void;
  showManual?: boolean;
  upToDate?: boolean;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const key = useRef<string>(undefined);
  const autoCoverage = useQuery({
    queryKey: scope.key("rent-schedule-up-to-date", leaseId),
    enabled: scope.canWrite && upToDate === undefined,
    retry: false,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      );
      if (lease.status !== "executed" || !lease.terms.length) return true;
      const today = new Date().toISOString().slice(0, 10);
      const rows = await Promise.all(
        lease.terms.map(async (term) =>
          readResult(
            await api.GET("/api/leases/{lease_id}/rent-coverage", {
              signal,
              params: { path: { lease_id: leaseId }, query: { leaseTermId: term.id } },
            }),
          ),
        ),
      );
      return rows.every(
        (row) =>
          row.hasPeriods && !row.hasGaps && (!row.firstUncoveredOn || row.firstUncoveredOn > today),
      );
    },
  });
  const check = useMutation({
    mutationFn: async () =>
      readResult(
        await api.POST("/api/leases/{lease_id}/rent-expectations/ensure", {
          params: { path: { lease_id: leaseId } },
          body: { idempotencyKey: (key.current ??= crypto.randomUUID()) },
        }),
      ),
    onSuccess: async (result) => {
      key.current = undefined;
      if (result.status === "synchronized") {
        await queryClient.invalidateQueries();
        onChecked?.();
      }
    },
  });
  if (!scope.canWrite) return null;
  const knownUpToDate = upToDate ?? (autoCoverage.isSuccess ? autoCoverage.data : false);
  const checkingInitial = upToDate === undefined && autoCoverage.isPending;
  const showUpdateButton =
    !checkingInitial &&
    !knownUpToDate &&
    (!check.data || !["up_to_date", "synchronized", "not_eligible"].includes(check.data.status));
  const showManualLink =
    showManual || check.data?.needsTrackingStart || check.data?.status === "blocked";
  if (!showUpdateButton && !showManualLink && !check.data && !check.isError) return null;
  return (
    <section className="record-detail-panel" aria-label="Rent schedule readiness">
      {(showUpdateButton || showManualLink) && (
        <div className="record-title-line">
          {showUpdateButton && (
            <button type="button" disabled={check.isPending} onClick={() => check.mutate()}>
              {check.isPending
                ? "Updating rent schedule…"
                : check.isError
                  ? "Retry rent schedule update"
                  : "Update rent schedule"}
            </button>
          )}
          {showManualLink && (
            <Link to={"/money?workflow=finance.rent_expectation.synchronize&target=" + leaseId}>
              Review schedule options
            </Link>
          )}
        </div>
      )}
      {check.isError && (
        <p role="alert">
          The schedule update could not be confirmed. Retry to check the original update.
        </p>
      )}
      {!check.data && knownUpToDate && <p role="status">The rent schedule is up to date.</p>}
      {check.data && (
        <p role="status">
          {
            {
              synchronized:
                "Rent schedule updated. " +
                check.data.createdCount +
                " new rent periods and " +
                (check.data.coverageExtensions?.length ?? 0) +
                " coverage extensions.",
              up_to_date: "The rent schedule is up to date.",
              needs_tracking_start:
                "Choose a tracking start date to control which past periods are included.",
              not_eligible: "This lease is not eligible for automatic rent scheduling.",
              blocked: "Review the lease terms and schedule options to continue.",
            }[check.data.status]
          }
        </p>
      )}
    </section>
  );
}

import { useInfiniteQuery, useQuery, type InfiniteData } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { formatDate, formatUsd } from "../shared/presentation";
import { Fields, label } from "./fields";
import { cents, rentPeriodLabel } from "./money-presentation";
import { readResult } from "./reads";

type SourceKind = components["schemas"]["DeductionSourcePreviewResponse"]["sourceKind"];
type EvidenceIssue = components["schemas"]["DeductionEvidenceIssue"];
type EvidenceChoicePage = { items: { id: string; name: string }[]; nextCursor?: string | null };

const sourceKinds = {
  expense: "Paid expense",
  rent_expectation: "Rent period",
  inspection_observation: "Inspection observation",
  inspection_comparison: "Inspection comparison",
} satisfies Record<SourceKind, string>;

export function sourceReviewKey(values: Record<string, unknown>) {
  return JSON.stringify([
    values.expectedRevision,
    values.sourceKind,
    values.sourceId,
    values.historicalConfirmed,
    values.historicalReason,
    values.duplicateUseConfirmed,
  ]);
}

export function deductionEvidenceIssues(deduction: Record<string, unknown>) {
  return Array.isArray(deduction.evidenceIssues)
    ? (deduction.evidenceIssues as EvidenceIssue[])
    : undefined;
}

export function deductionsBlockApproval(settlement: Record<string, unknown> | undefined) {
  if (!Array.isArray(settlement?.deductions)) return true;
  if (Array.isArray(settlement.approvalBlockers) && settlement.approvalBlockers.length > 0)
    return true;
  return settlement.deductions.some((value) => {
    const issues = deductionEvidenceIssues(record(value));
    return !issues || issues.some((issue) => issue.blocking);
  });
}

export function DeductionEvidenceStatus({ deduction }: { deduction: Record<string, unknown> }) {
  const issues = deductionEvidenceIssues(deduction);
  if (!issues) return <p>Evidence readiness is unavailable.</p>;
  if (!issues.length) return <p>Supporting evidence ready</p>;
  return (
    <ul>
      {issues.map((issue, index) => (
        <li key={`${issue.code}-${index}`}>
          <strong>
            {issue.code === "missing"
              ? "Missing evidence"
              : issue.code === "source_ineligible"
                ? "Ineligible evidence"
                : "Unavailable evidence"}
          </strong>
          {issue.label ? ` · ${issue.label}` : ""}. {issue.message}
        </li>
      ))}
    </ul>
  );
}

export function DeductionSourceFields({
  account,
  deduction,
  schema,
  values,
  locked,
  onChange,
  onConfirm,
  confirmed,
}: {
  account: Record<string, unknown>;
  deduction: Record<string, unknown> | undefined;
  schema: RequestSchema;
  values: Record<string, unknown>;
  locked: boolean;
  onChange: (value: Record<string, unknown>) => void;
  onConfirm: (key: string | undefined) => void;
  confirmed: string | undefined;
}) {
  const { scope } = useWorkspace();
  const sourceKind = (Object.keys(sourceKinds) as SourceKind[]).find(
    (kind) => values.sourceKind === kind,
  );
  const sourceId = scalar(values.sourceId);
  const accountId = scalar(account.id);
  const leaseId = scalar(account.leaseId);
  const propertyId = scalar(account.propertyId);
  const spaceId = scalar(account.spaceId);
  const pages = useInfiniteQuery<
    EvidenceChoicePage,
    Error,
    InfiniteData<EvidenceChoicePage>,
    ReturnType<typeof scope.key>,
    string | undefined
  >({
    queryKey: scope.key("deduction-money-choices", sourceKind, propertyId, leaseId, spaceId),
    enabled: sourceKind === "expense" || sourceKind === "rent_expectation",
    retry: false,
    initialPageParam: undefined,
    getNextPageParam: (page) => page.nextCursor ?? undefined,
    queryFn: async ({ signal, pageParam }): Promise<EvidenceChoicePage> => {
      const query = { newestFirst: true, includeVoided: true, cursor: pageParam, pageSize: 25 };
      if (sourceKind === "expense") {
        const page = readResult(
          await api.GET("/api/expenses", {
            signal,
            params: { query: { ...query, propertyId } },
          }),
        );
        return {
          nextCursor: page.nextCursor,
          items: page.items
            .filter((item) => !item.spaceId || item.spaceId === spaceId)
            .map((item) => ({
              id: item.id,
              name: `${item.payeeName} · ${item.description} · ${formatDate(item.paidOn)} · ${formatUsd(item.amount)}${item.voidedAt ? " · Voided" : ""}`,
            })),
        };
      }
      const page = readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { ...query, leaseId } },
        }),
      );
      return {
        nextCursor: page.nextCursor,
        items: page.items.map((item) => ({
          id: item.id,
          name: `${rentPeriodLabel(item)} · ${item.voidedAt ? "Voided" : `Still due ${formatUsd(cents(item.outstandingAmountMinor))}`}`,
        })),
      };
    },
  });
  const reports = useQuery({
    queryKey: scope.key("deduction-inspection-choices", leaseId),
    enabled: sourceKind === "inspection_observation",
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/condition-reports", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const comparison = useQuery({
    queryKey: scope.key("deduction-comparison-choices", leaseId),
    enabled: sourceKind === "inspection_comparison",
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await api.GET("/api/leases/{lease_id}/condition-comparison", {
        signal,
        params: { path: { lease_id: leaseId } },
      });
      return response.response.status === 404 ? null : readResult(response);
    },
  });
  const observations = reports.data?.reports.flatMap((report) =>
    report.areas.flatMap((area) =>
      area.observations.map((observation) => ({
        id: observation.id,
        name: `${area.displayName} · ${observation.itemName} · ${formatDate(observation.observedOn)} · ${label(report.status)}`,
      })),
    ),
  );
  const comparisonReports = [comparison.data?.preReport, comparison.data?.postReport];
  const observationNames = new Map(
    comparisonReports.flatMap(
      (report) =>
        report?.areas.flatMap((area) =>
          area.observations.map(
            (observation) =>
              [observation.id, `${area.displayName} · ${observation.itemName}`] as const,
          ),
        ) ?? [],
    ),
  );
  const comparisons = comparison.data?.comparisons.map((item) => ({
    id: item.id,
    name: [
      observationNames.get(item.postObservationId ?? "") ??
        observationNames.get(item.preObservationId ?? ""),
      label(item.comparisonState.replaceAll("_", " ")),
      ...comparisonReports.map((report) => (report ? formatDate(report.walkthroughOn) : undefined)),
    ]
      .filter(Boolean)
      .join(" · "),
  }));
  const attachedIds = new Set(
    Array.isArray(deduction?.sources)
      ? deduction.sources
          .map(record)
          .filter((item) => item.sourceKind === sourceKind)
          .map((item) => item.sourceId)
      : [],
  );
  const choices = (
    (sourceKind === "inspection_observation"
      ? observations
      : sourceKind === "inspection_comparison"
        ? comparisons
        : pages.data?.pages.flatMap((page) => page.items)) ?? []
  ).filter((item) => !attachedIds.has(item.id));
  const options =
    sourceKind === "inspection_observation"
      ? reports
      : sourceKind === "inspection_comparison"
        ? comparison
        : pages;

  const selection = JSON.stringify([sourceKind, sourceId]);
  const [requested, setRequested] = useState<string>();
  const preview = useQuery({
    queryKey: scope.key("deduction-source-preview", accountId, selection),
    enabled: !!sourceKind && !!sourceId && requested === selection,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposits/{account_id}/deduction-source-preview", {
          signal,
          params: {
            path: { account_id: accountId },
            query: { sourceKind: sourceKind!, sourceId },
          },
        }),
      ),
  });
  const reviewed =
    requested === selection && preview.isSuccess && !preview.isFetching ? preview.data : undefined;
  const key = sourceReviewKey(values);
  const properties = schema.properties ?? {};
  const choose = (kind: string, id: string) => {
    setRequested(undefined);
    onConfirm(undefined);
    onChange({
      ...values,
      sourceKind: kind || undefined,
      sourceId: id || undefined,
      historicalConfirmed: undefined,
      historicalReason: undefined,
      duplicateUseConfirmed: undefined,
    });
  };
  return (
    <div className="tidy-form-sections">
      <fieldset className="tidy-form-section" disabled={locked}>
        <legend>Deduction evidence</legend>
        <label>
          Evidence type (required)
          <select
            required
            value={sourceKind ?? ""}
            onChange={(event) => choose(event.target.value, "")}
          >
            <option value="">Choose a type</option>
            {Object.entries(sourceKinds).map(([kind, name]) => (
              <option key={kind} value={kind}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {sourceKind && (
          <>
            <label>
              {sourceKinds[sourceKind]} (required)
              <select
                required
                value={sourceId}
                onChange={(event) => choose(sourceKind, event.target.value)}
              >
                <option value="">Choose evidence</option>
                {sourceId && !choices.some((item) => item.id === sourceId) && (
                  <option value={sourceId}>Previously selected evidence</option>
                )}
                {choices.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            {options.isFetching && <p role="status">Loading evidence choices…</p>}
            {options.isError && (
              <div role="alert">
                <p>Some evidence choices could not be loaded.</p>
                <button type="button" onClick={() => void options.refetch()}>
                  Retry evidence choices
                </button>
              </div>
            )}
            {options.isSuccess && !choices.length && <p>No matching evidence in these results.</p>}
            {options === pages && pages.hasNextPage && (
              <button
                type="button"
                disabled={pages.isFetching}
                onClick={() => void pages.fetchNextPage()}
              >
                Load more evidence
              </button>
            )}
          </>
        )}
      </fieldset>
      <section aria-label="Deduction source review" className="tidy-form-section">
        <h3>Review the deduction evidence</h3>
        <button
          type="button"
          disabled={
            locked || !sourceKind || !sourceId || attachedIds.has(sourceId) || preview.isFetching
          }
          onClick={() => {
            onConfirm(undefined);
            if (requested === selection) void preview.refetch();
            else setRequested(selection);
          }}
        >
          Preview deduction source
        </button>
        {requested === selection && preview.isError && <p role="alert">{preview.error.message}</p>}
        {reviewed && (
          <>
            <p>
              {choices.find((item) => item.id === sourceId)?.name ?? reviewed.sourceSummary} ·{" "}
              {reviewed.active
                ? "Active source"
                : "Historical source — confirmation and reason required"}
            </p>
            {reviewed.outstandingAmount !== null && (
              <p>Outstanding rent: {formatUsd(reviewed.outstandingAmount)}</p>
            )}
            <Fields
              schema={{
                ...schema,
                properties: {
                  ...(!reviewed.active && {
                    historicalConfirmed: properties.historicalConfirmed,
                    historicalReason: properties.historicalReason,
                  }),
                  ...(sourceKind === "expense" && {
                    duplicateUseConfirmed: properties.duplicateUseConfirmed,
                  }),
                },
              }}
              value={values}
              disabled={locked}
              showChangeControls={false}
              onChange={(value) => {
                onConfirm(undefined);
                onChange(record(value));
              }}
            />
            <button
              type="button"
              disabled={
                locked ||
                (!reviewed.active &&
                  !(values.historicalConfirmed === true && scalar(values.historicalReason).trim()))
              }
              onClick={() => onConfirm(key)}
            >
              Confirm reviewed deduction source
            </button>
            {confirmed === key && (
              <p>Selected source reviewed. Changed selection requires review again.</p>
            )}
          </>
        )}
      </section>
    </div>
  );
}

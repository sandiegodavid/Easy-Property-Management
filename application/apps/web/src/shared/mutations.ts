import { formatHomeTime } from "./home-time";

export type ApiProblem = {
  code: string;
  message: string;
  fieldErrors: Record<string, string[]>;
  retryable: boolean;
  confirmedCapacityRejection?: boolean;
  currentRevision?: string;
  correlationId?: string;
  lastUpdatedByDisplayName?: string;
  lastUpdatedAt?: string;
};

function object(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function normalizeApiError(status: number, value: unknown): ApiProblem {
  const outer = object(value);
  const detail = outer.detail ?? value;
  const data = object(detail);
  const fieldErrors: Record<string, string[]> = {};
  if (Array.isArray(detail)) {
    for (const entry of detail) {
      const issue = object(entry);
      if (Array.isArray(issue.loc) && typeof issue.msg === "string") {
        const field = issue.loc.filter((part) => part !== "body").join(".");
        (fieldErrors[field] ??= []).push(issue.msg);
      }
    }
  }
  for (const [field, errors] of Object.entries(object(data.fieldErrors))) {
    if (Array.isArray(errors) && errors.every((error) => typeof error === "string")) {
      fieldErrors[field] = errors;
    }
  }
  const lastUpdatedByDisplayName =
    typeof data.lastUpdatedByDisplayName === "string" && data.lastUpdatedByDisplayName.trim()
      ? data.lastUpdatedByDisplayName.trim()
      : undefined;
  const lastUpdatedAt =
    typeof data.lastUpdatedAt === "string" && data.lastUpdatedAt.trim()
      ? data.lastUpdatedAt.trim()
      : undefined;
  const baseMessage =
    typeof data.message === "string"
      ? data.message
      : typeof detail === "string"
        ? detail
        : "The request could not be completed. Review your input and try again.";
  const conflictMessage =
    status === 409 && lastUpdatedByDisplayName
      ? `Updated by ${lastUpdatedByDisplayName}${
          lastUpdatedAt ? ` at ${formatHomeTime(lastUpdatedAt)}` : ""
        } — review latest before saving.`
      : baseMessage;
  return {
    code: typeof data.code === "string" ? data.code : `http_${status}`,
    message: conflictMessage,
    fieldErrors,
    ...(data.outcome === "rejected" &&
    ((status === 403 && data.code === "subscription_restricted") ||
      (status === 503 && data.code === "hosted_entitlement_unavailable") ||
      (status === 409 && data.code === "unit_limit_exceeded"))
      ? { confirmedCapacityRejection: true }
      : {}),
    retryable: status === 503 && data.code !== "module_degraded",
    ...(typeof data.currentRevision === "string" || typeof data.currentRevision === "number"
      ? { currentRevision: String(data.currentRevision) }
      : {}),
    ...(typeof data.correlationId === "string" ? { correlationId: data.correlationId } : {}),
    ...(lastUpdatedByDisplayName ? { lastUpdatedByDisplayName } : {}),
    ...(lastUpdatedAt ? { lastUpdatedAt } : {}),
  };
}

export class MutationFailure extends Error {
  constructor(
    readonly problem: ApiProblem,
    readonly outcomeUnknown: boolean,
    readonly status = 0,
  ) {
    super(problem.message);
  }
}

export function isStorageQuotaRejection(status: number, code: string): boolean {
  return (
    status === 507 &&
    (code === "hosted_storage_quota_exceeded" ||
      code === "hosted_storage_limit_exceeded" ||
      code === "http_507")
  );
}

function isPrecommitRejection(status: number, code: string, error: unknown): boolean {
  if (status !== 503) return false;
  if (code === "module_degraded") return true;
  return (
    code === "hosted_entitlement_unavailable" && object(object(error).detail).outcome === "rejected"
  );
}

// A transport error, cancellation or server failure cannot establish rollback.
// A missing policy is definitive only with an explicit rejection from the guard.
export async function mutation<T>(
  request: () => Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  try {
    const result = await request();
    if (!result.response.ok || result.data === undefined) {
      const problem = normalizeApiError(result.response.status, result.error);
      const outcomeUnknown =
        (problem.code === "unit_limit_exceeded" && !problem.confirmedCapacityRejection) ||
        (!isStorageQuotaRejection(result.response.status, problem.code) &&
          !isPrecommitRejection(result.response.status, problem.code, result.error) &&
          (result.response.status >= 500 || result.response.ok));
      throw new MutationFailure(problem, outcomeUnknown, result.response.status);
    }
    return result.data;
  } catch (error) {
    if (error instanceof MutationFailure) throw error;
    throw new MutationFailure(
      {
        code: "outcome_unknown",
        message: "The response was interrupted. Reconcile the original attempt before continuing.",
        fieldErrors: {},
        retryable: false,
      },
      true,
    );
  }
}

// Stable bytes for detecting local edits; source-owned fingerprints come from OPS.
export function canonicalRequest(value: unknown): string {
  if (value === null || typeof value === "string" || typeof value === "boolean")
    return JSON.stringify(value);
  if (typeof value === "number" && Number.isFinite(value)) return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(canonicalRequest).join(",")}]`;
  if (typeof value === "object" && Object.getPrototypeOf(value) === Object.prototype) {
    const record = value as Record<string, unknown>;
    return `{${Object.keys(record)
      .filter((key) => record[key] !== undefined)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonicalRequest(record[key])}`)
      .join(",")}}`;
  }
  throw new Error("Recovery accepts JSON fields only. Files and credentials need reselection.");
}

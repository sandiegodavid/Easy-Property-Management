import type { components } from "@epm/contracts/generated";
import { checkHostedResponse, hostedCsrfToken, hostedMode } from "./hosted-session-state";

export type ExportCatalogResponse = components["schemas"]["ExportCatalogResponse"];
export type ExportCategoryContract = components["schemas"]["ExportCategoryContract"];
export type ExportDatasetContract = components["schemas"]["ExportDatasetContract"];
export type ExportDisclosureOptionsBody = components["schemas"]["ExportDisclosureOptionsBody"];
export type ExportPreviewRequest = components["schemas"]["ExportPreviewRequest"];
export type ExportPreviewResponse = components["schemas"]["ExportPreviewResponse"];
export type ExportPreviewItem = components["schemas"]["ExportPreviewItem"];
export type ExportBlockedItem = components["schemas"]["ExportBlockedItem"];
export type ExportGenerateChallengeRequest =
  components["schemas"]["ExportGenerateChallengeRequest"];
export type ExportChallengeResponse = components["schemas"]["ExportChallengeResponse"];
export type ExportCreateRequest = components["schemas"]["ExportCreateRequest"];
export type ExportOperationResponse = components["schemas"]["ExportOperationResponse"];
export type ExportOperationListResponse = components["schemas"]["ExportOperationListResponse"];
export type ExportDownloadRequest = components["schemas"]["ExportDownloadRequest"];

export const DEFAULT_DISCLOSURES: ExportDisclosureOptionsBody = {
  includePrivateNotes: false,
  includeCommunicationContent: false,
  includeUnsentDrafts: false,
  includeProviderReferences: false,
};

export class ExportApiError extends Error {
  status: number;
  code: string;
  retryAfterSeconds: number | null;

  constructor(
    status: number,
    code: string,
    message: string,
    retryAfterSeconds: number | null = null,
  ) {
    super(message);
    this.name = "ExportApiError";
    this.status = status;
    this.code = code;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

const EXPORTS_BASE = "/api/hosted/exports";

async function parseError(response: Response, fallback: string): Promise<ExportApiError> {
  const payload = (await response.json().catch(() => null)) as {
    code?: unknown;
    message?: unknown;
    retryAfterSeconds?: unknown;
    detail?: { code?: unknown; message?: unknown };
    error?: { code?: unknown; message?: unknown };
  } | null;
  const code =
    typeof payload?.code === "string"
      ? payload.code
      : typeof payload?.detail?.code === "string"
        ? payload.detail.code
        : typeof payload?.error?.code === "string"
          ? payload.error.code
          : "export_request_failed";
  const message =
    typeof payload?.message === "string"
      ? payload.message
      : typeof payload?.detail?.message === "string"
        ? payload.detail.message
        : typeof payload?.error?.message === "string"
          ? payload.error.message
          : fallback;
  const retryRaw = payload?.retryAfterSeconds;
  const retryAfterSeconds =
    typeof retryRaw === "number" && Number.isFinite(retryRaw) ? retryRaw : null;
  return new ExportApiError(response.status, code, message, retryAfterSeconds);
}

function requestHeaders(mutating: boolean): Record<string, string> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (mutating) {
    headers["Content-Type"] = "application/json";
    const csrf = hostedCsrfToken();
    if (csrf) headers["X-EPM-CSRF"] = csrf;
  }
  return headers;
}

async function requestJson<T>(
  path: string,
  options: { method: "GET" | "POST" | "DELETE"; body?: unknown; fallbackError: string },
): Promise<T> {
  const mutating = options.method !== "GET";
  if (mutating && hostedMode() && !hostedCsrfToken()) {
    throw new ExportApiError(
      401,
      "session_expired",
      "Your session needs to be refreshed before continuing.",
    );
  }
  const response = await fetch(`${EXPORTS_BASE}${path}`, {
    method: options.method,
    credentials: "same-origin",
    headers: requestHeaders(mutating),
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  await checkHostedResponse(response);
  if (!response.ok) {
    throw await parseError(response, options.fallbackError);
  }
  return (await response.json()) as T;
}

export function fetchExportCatalog(): Promise<ExportCatalogResponse> {
  return requestJson<ExportCatalogResponse>("/catalog", {
    method: "GET",
    fallbackError: "CSV export catalog is currently unavailable.",
  });
}

export function requestExportPreview(body: ExportPreviewRequest): Promise<ExportPreviewResponse> {
  return requestJson<ExportPreviewResponse>("/preview", {
    method: "POST",
    body,
    fallbackError: "Export preview could not be prepared.",
  });
}

export function beginGenerateChallenge(
  body: ExportGenerateChallengeRequest,
): Promise<ExportChallengeResponse> {
  return requestJson<ExportChallengeResponse>("/challenges/generate", {
    method: "POST",
    body,
    fallbackError: "Fresh verification could not be started.",
  });
}

export function admitCsvExport(body: ExportCreateRequest): Promise<ExportOperationResponse> {
  return requestJson<ExportOperationResponse>("", {
    method: "POST",
    body,
    fallbackError: "Export could not be admitted.",
  });
}

export function fetchExportByRequestKey(requestKey: string): Promise<ExportOperationResponse> {
  return requestJson<ExportOperationResponse>(`/by-key/${encodeURIComponent(requestKey)}`, {
    method: "GET",
    fallbackError: "Could not look up the export request.",
  });
}

export function fetchRecentExports(): Promise<ExportOperationListResponse> {
  return requestJson<ExportOperationListResponse>("", {
    method: "GET",
    fallbackError: "Recent exports could not be loaded.",
  });
}

export function fetchExportOperation(operationId: string): Promise<ExportOperationResponse> {
  return requestJson<ExportOperationResponse>(`/${encodeURIComponent(operationId)}`, {
    method: "GET",
    fallbackError: "Export status could not be loaded.",
  });
}

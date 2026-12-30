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
export type ExportDatasetOutcomeContract = components["schemas"]["ExportDatasetOutcomeContract"];

export const CSV_EXPORT_SYNC_CHANNEL = "epm-csv-export-sync";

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
  outcomeUnknown: boolean;

  constructor(
    status: number,
    code: string,
    message: string,
    retryAfterSeconds: number | null = null,
    outcomeUnknown = false,
  ) {
    super(message);
    this.name = "ExportApiError";
    this.status = status;
    this.code = code;
    this.retryAfterSeconds = retryAfterSeconds;
    this.outcomeUnknown = outcomeUnknown;
  }
}

export function broadcastExportSync(workspaceId: string, operationId?: string): void {
  if (typeof BroadcastChannel === "undefined") return;
  try {
    const channel = new BroadcastChannel(CSV_EXPORT_SYNC_CHANNEL);
    channel.postMessage({
      type: "csv-export-changed",
      workspaceId,
      operationId: operationId ?? null,
      at: Date.now(),
    });
    channel.close();
  } catch {
    // Ignore broadcast errors in restricted environments.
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
  return new ExportApiError(response.status, code, message, retryAfterSeconds, false);
}

function requestHeaders(mutating: boolean, accept = "application/json"): Record<string, string> {
  const headers: Record<string, string> = { Accept: accept };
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
  let response: Response;
  try {
    response = await fetch(`${EXPORTS_BASE}${path}`, {
      method: options.method,
      credentials: "same-origin",
      headers: requestHeaders(mutating),
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    });
  } catch {
    throw new ExportApiError(
      0,
      "network_error",
      "Connection was interrupted before the server response arrived.",
      null,
      true,
    );
  }
  await checkHostedResponse(response);
  if (!response.ok) {
    throw await parseError(response, options.fallbackError);
  }
  return (await response.json()) as T;
}

function extractFilename(contentDisposition: string | null): string {
  if (!contentDisposition) return "Stedana-Export.zip";
  const match = /filename="([^"]+)"/i.exec(contentDisposition);
  if (match && match[1]) return match[1];
  const bare = /filename=([^\s;]+)/i.exec(contentDisposition);
  return bare && bare[1] ? bare[1] : "Stedana-Export.zip";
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

export function cancelCsvExport(operationId: string): Promise<ExportOperationResponse> {
  return requestJson<ExportOperationResponse>(`/${encodeURIComponent(operationId)}/cancel`, {
    method: "POST",
    fallbackError: "Could not cancel the pending export.",
  });
}

export function beginDownloadChallenge(operationId: string): Promise<ExportChallengeResponse> {
  return requestJson<ExportChallengeResponse>(
    `/${encodeURIComponent(operationId)}/challenges/download`,
    {
      method: "POST",
      fallbackError: "Could not start fresh download verification.",
    },
  );
}

export async function downloadCsvExportArtifact(
  operationId: string,
  body: ExportDownloadRequest,
): Promise<{ filename: string; sizeBytes: number }> {
  if (hostedMode() && !hostedCsrfToken()) {
    throw new ExportApiError(
      401,
      "session_expired",
      "Your session needs to be refreshed before downloading.",
    );
  }
  let response: Response;
  try {
    response = await fetch(`${EXPORTS_BASE}/${encodeURIComponent(operationId)}/download`, {
      method: "POST",
      credentials: "same-origin",
      headers: requestHeaders(true, "application/zip, application/json"),
      body: JSON.stringify(body),
    });
  } catch {
    throw new ExportApiError(
      0,
      "network_error",
      "Download interrupted before completing. You can try downloading again before the export expires.",
      null,
      true,
    );
  }
  await checkHostedResponse(response);
  if (!response.ok) {
    throw await parseError(response, "Export download could not be started.");
  }
  const filename = extractFilename(response.headers.get("content-disposition"));
  let blob: Blob;
  try {
    blob = await response.blob();
  } catch {
    throw new ExportApiError(
      0,
      "network_error",
      "Download interrupted before completing. You can try downloading again before the export expires.",
      null,
      true,
    );
  }
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 10_000);
  return { filename, sizeBytes: blob.size };
}

export function deleteCsvExportArtifact(operationId: string): Promise<ExportOperationResponse> {
  return requestJson<ExportOperationResponse>(`/${encodeURIComponent(operationId)}/artifact`, {
    method: "DELETE",
    fallbackError: "Could not delete the server copy of this export.",
  });
}

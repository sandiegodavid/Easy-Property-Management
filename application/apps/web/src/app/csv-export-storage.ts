import type { ExportChallengeResponse, ExportDisclosureOptionsBody } from "./csv-export-api";
import {
  clearStepUpPending,
  readStepUpHash,
  takePendingStepUpPopup,
  type StepUpGrantPayload,
} from "./hosted-step-up";

export const PROVIDER_OPT_IN_KEYS = [
  "people/provider_references",
  "people/provider_reputation_links",
] as const;

export type StepUpDraftState = {
  selectedKeys: string[];
  disclosures: ExportDisclosureOptionsBody;
  sensitiveAcknowledged: boolean;
  requestKey: string | null;
  challenge: ExportChallengeResponse | null;
  expectedSelectionDigest: string | null;
  savedAt: number;
};

export type DownloadStepUpDraft = {
  operationId: string;
  challenge: ExportChallengeResponse;
  savedAt: number;
};

export type PendingResumeState = {
  formatVersion: string;
  selectedKeys: string[];
  disclosures: ExportDisclosureOptionsBody;
  sensitiveAcknowledged: boolean;
  requestKey: string;
  challenge: ExportChallengeResponse;
  expectedSelectionDigest: string;
};

const DRAFT_TTL_MS = 15 * 60_000;

function draftStorageKey(workspaceId: string): string {
  return `epm:csv-export:draft:${workspaceId}`;
}

function pendingKeyStorageKey(workspaceId: string): string {
  return `epm:csv-export:uncertain-key:${workspaceId}`;
}

function downloadDraftStorageKey(workspaceId: string): string {
  return `epm:csv-export:download-stepup:${workspaceId}`;
}

export function createExportRequestKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `csv-${crypto.randomUUID()}`;
  }
  return `csv-${Date.now()}-${Math.random().toString(16).slice(2, 14)}`;
}

export function isProviderOptInKey(key: string): boolean {
  return (PROVIDER_OPT_IN_KEYS as readonly string[]).includes(key);
}

function isChallengeValid(
  challenge: ExportChallengeResponse | null | undefined,
  nowMs: number,
): challenge is ExportChallengeResponse {
  return Boolean(
    challenge &&
    typeof challenge.challengeId === "string" &&
    typeof challenge.expiresAt === "number" &&
    challenge.expiresAt > nowMs,
  );
}

export function loadSessionDraft(workspaceId: string): StepUpDraftState | null {
  try {
    const raw = sessionStorage.getItem(draftStorageKey(workspaceId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StepUpDraftState>;
    const now = Date.now();
    if (
      typeof parsed.savedAt !== "number" ||
      now - parsed.savedAt > DRAFT_TTL_MS ||
      !Array.isArray(parsed.selectedKeys)
    ) {
      sessionStorage.removeItem(draftStorageKey(workspaceId));
      return null;
    }
    const validChallenge = isChallengeValid(parsed.challenge, now) ? parsed.challenge : null;
    const draft: StepUpDraftState = {
      selectedKeys: parsed.selectedKeys.filter((k): k is string => typeof k === "string"),
      disclosures: {
        includePrivateNotes: Boolean(parsed.disclosures?.includePrivateNotes),
        includeCommunicationContent: Boolean(parsed.disclosures?.includeCommunicationContent),
        includeUnsentDrafts: Boolean(parsed.disclosures?.includeUnsentDrafts),
        includeProviderReferences: Boolean(parsed.disclosures?.includeProviderReferences),
      },
      sensitiveAcknowledged: Boolean(parsed.sensitiveAcknowledged),
      requestKey:
        validChallenge && typeof parsed.requestKey === "string" ? parsed.requestKey : null,
      challenge: validChallenge,
      expectedSelectionDigest:
        validChallenge && typeof parsed.expectedSelectionDigest === "string"
          ? parsed.expectedSelectionDigest
          : null,
      savedAt: parsed.savedAt,
    };
    if (parsed.challenge && !validChallenge) {
      saveSessionDraft(workspaceId, draft);
    }
    return draft;
  } catch {
    return null;
  }
}

export function saveSessionDraft(workspaceId: string, state: StepUpDraftState): void {
  try {
    sessionStorage.setItem(draftStorageKey(workspaceId), JSON.stringify(state));
  } catch {
    // Session storage may be unavailable; in-memory state stays intact.
  }
}

export function clearSessionDraft(workspaceId: string): void {
  try {
    sessionStorage.removeItem(draftStorageKey(workspaceId));
  } catch {
    // Ignore storage errors.
  }
}

export function saveUncertainSubmissionKey(workspaceId: string, key: string): void {
  try {
    sessionStorage.setItem(
      pendingKeyStorageKey(workspaceId),
      JSON.stringify({ key, savedAt: Date.now() }),
    );
  } catch {
    // Ignore storage errors.
  }
}

export function loadUncertainSubmissionKey(workspaceId: string): string | null {
  try {
    const raw = sessionStorage.getItem(pendingKeyStorageKey(workspaceId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { key?: unknown; savedAt?: unknown };
    if (
      typeof parsed.key !== "string" ||
      typeof parsed.savedAt !== "number" ||
      Date.now() - parsed.savedAt > DRAFT_TTL_MS
    ) {
      sessionStorage.removeItem(pendingKeyStorageKey(workspaceId));
      return null;
    }
    return parsed.key;
  } catch {
    return null;
  }
}

export function clearUncertainSubmissionKey(workspaceId: string): void {
  try {
    sessionStorage.removeItem(pendingKeyStorageKey(workspaceId));
  } catch {
    // Ignore storage errors.
  }
}

export function saveDownloadStepUpDraft(workspaceId: string, draft: DownloadStepUpDraft): void {
  try {
    sessionStorage.setItem(downloadDraftStorageKey(workspaceId), JSON.stringify(draft));
  } catch {
    // Ignore storage errors.
  }
}

export function loadDownloadStepUpDraft(workspaceId: string): DownloadStepUpDraft | null {
  try {
    const raw = sessionStorage.getItem(downloadDraftStorageKey(workspaceId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<DownloadStepUpDraft>;
    const now = Date.now();
    if (
      typeof parsed.operationId !== "string" ||
      !isChallengeValid(parsed.challenge, now) ||
      typeof parsed.savedAt !== "number" ||
      now - parsed.savedAt > DRAFT_TTL_MS
    ) {
      sessionStorage.removeItem(downloadDraftStorageKey(workspaceId));
      return null;
    }
    return {
      operationId: parsed.operationId,
      challenge: parsed.challenge,
      savedAt: parsed.savedAt,
    };
  } catch {
    return null;
  }
}

export function clearDownloadStepUpDraft(workspaceId: string): void {
  try {
    sessionStorage.removeItem(downloadDraftStorageKey(workspaceId));
  } catch {
    // Ignore storage errors.
  }
}

export function readInitialStepUpReturn(): {
  popupPayload: StepUpGrantPayload | null;
  sameTabGrant: StepUpGrantPayload | null;
} {
  if (typeof window === "undefined") {
    return { popupPayload: null, sameTabGrant: null };
  }
  const hasOpener = Boolean(window.opener && !(window.opener as Window).closed);
  if (hasOpener) {
    return { popupPayload: takePendingStepUpPopup(), sameTabGrant: null };
  }
  const hash = readStepUpHash();
  if (!hash) {
    return { popupPayload: null, sameTabGrant: null };
  }
  clearStepUpPending();
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
  return { popupPayload: null, sameTabGrant: hash };
}

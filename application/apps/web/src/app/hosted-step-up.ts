export const stepUpChannelName = "epm-recent-auth";

const stepUpPendingKey = "epm-recent-auth-pending";
const stepUpWindowMs = 15 * 60_000;
const ackTimeoutMs = 500;

export type StepUpGrantPayload = {
  grant: string;
  challengeId: string;
};

let capturedPopupStepUp: StepUpGrantPayload | null | undefined;

export function markStepUpPending(challengeId: string) {
  try {
    localStorage.setItem(stepUpPendingKey, JSON.stringify({ startedAt: Date.now(), challengeId }));
  } catch {
    // Same-tab or manual token fallback remains available when storage is disabled.
  }
}

export function clearStepUpPending() {
  try {
    localStorage.removeItem(stepUpPendingKey);
  } catch {
    // Storage may be unavailable.
  }
}

export function readStepUpHash(): StepUpGrantPayload | null {
  const rawHash = window.location.hash.replace(/^#/, "");
  if (!rawHash) return null;
  const params = new URLSearchParams(rawHash);
  const grant = params.get("recent_auth_grant")?.trim() ?? "";
  if (grant.length < 16) return null;
  return {
    grant,
    challengeId: params.get("challenge_id")?.trim() ?? "",
  };
}

function consumePendingStepUpFromHash(): StepUpGrantPayload | null {
  const hash = readStepUpHash();
  if (!hash) return null;
  try {
    const raw = localStorage.getItem(stepUpPendingKey);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { startedAt?: unknown; challengeId?: unknown };
    const startedAt = parsed.startedAt;
    const expectedChallenge = typeof parsed.challengeId === "string" ? parsed.challengeId : "";
    if (
      typeof startedAt !== "number" ||
      !Number.isFinite(startedAt) ||
      Date.now() - startedAt > stepUpWindowMs
    ) {
      localStorage.removeItem(stepUpPendingKey);
      return null;
    }
    if (expectedChallenge && hash.challengeId && expectedChallenge !== hash.challengeId) {
      return null;
    }
    localStorage.removeItem(stepUpPendingKey);
  } catch {
    return null;
  }
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
  return hash;
}

export function takePendingStepUpPopup(): StepUpGrantPayload | null {
  if (capturedPopupStepUp !== undefined) return capturedPopupStepUp;
  capturedPopupStepUp = consumePendingStepUpFromHash();
  return capturedPopupStepUp;
}

export function deliverStepUpGrantToOpener(
  payload: StepUpGrantPayload,
  onSettled?: (delivered: boolean) => void,
): () => void {
  const message = {
    type: "epm-recent-auth-grant",
    challengeId: payload.challengeId,
    grant: payload.grant,
  };
  let finished = false;
  let timer: number | null = null;
  let channel: BroadcastChannel | null = null;

  const finish = (delivered: boolean) => {
    if (finished) return;
    finished = true;
    if (timer !== null) {
      window.clearTimeout(timer);
      timer = null;
    }
    channel?.close();
    channel = null;
    onSettled?.(delivered);
    if (delivered) {
      window.close();
    }
  };

  if (typeof BroadcastChannel !== "undefined") {
    channel = new BroadcastChannel(stepUpChannelName);
    channel.addEventListener("message", (event: MessageEvent) => {
      const data = event.data as { type?: unknown; challengeId?: unknown } | null;
      if (
        data?.type === "epm-recent-auth-ack" &&
        (!payload.challengeId ||
          typeof data.challengeId !== "string" ||
          !data.challengeId ||
          data.challengeId === payload.challengeId)
      ) {
        finish(true);
      }
    });
    channel.postMessage(message);
    timer = window.setTimeout(() => {
      const opener = window.opener as Window | null;
      if (opener && !opener.closed) {
        opener.postMessage(message, window.location.origin);
        finish(true);
        return;
      }
      finish(false);
    }, ackTimeoutMs);
  } else {
    const opener = window.opener as Window | null;
    if (opener && !opener.closed) {
      opener.postMessage(message, window.location.origin);
      finish(true);
    } else {
      finish(false);
    }
  }

  return () => {
    if (timer !== null) {
      window.clearTimeout(timer);
      timer = null;
    }
    channel?.close();
    channel = null;
  };
}

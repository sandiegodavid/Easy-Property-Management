import { api } from "@epm/contracts";

export const ROLE_CHANGED_EVENT = "epm-role-changed";
const DEFAULT_ROLE_CHANGED_MESSAGE =
  "Your workspace role changed; this action is no longer permitted.";

let csrf: string | undefined;
let blocked = true;
let writeDeadline = Infinity;
let sessionRefresher: (() => Promise<void>) | undefined;

function deployment() {
  return document.querySelector('meta[name="epm-deployment"]')?.getAttribute("content");
}

export function managedHostedMode() {
  return deployment() === "hosted_managed";
}

export function hostedMode() {
  return managedHostedMode() || deployment() === "hosted_demo";
}

export function supportContact(): string | null {
  const value = document
    .querySelector('meta[name="epm-administrator-contact"]')
    ?.getAttribute("content")
    ?.trim();
  return value ? value : null;
}

export function hostedWritesAllowed() {
  return !hostedMode() || (!blocked && Date.now() < writeDeadline);
}

export function registerHostedSessionRefresher(refresher?: () => Promise<void>) {
  sessionRefresher = refresher;
}

export async function ensureHostedWritesAllowed() {
  if (!hostedMode() || blocked || Date.now() < writeDeadline || !sessionRefresher) return;
  await sessionRefresher();
}

export function pauseHostedSession(message?: string) {
  blocked = true;
  csrf = undefined;
  window.dispatchEvent(new CustomEvent("epm-session-paused", { detail: message }));
}

export function admitHostedSession(token: string, deadline = Infinity) {
  csrf = token;
  writeDeadline = deadline;
  blocked = false;
}

export function hostedCsrfToken(): string | undefined {
  return csrf;
}

export async function checkHostedResponse(response: Response) {
  if (!hostedMode() || ![401, 403, 503].includes(response.status)) return;
  const problem: unknown = await response
    .clone()
    .json()
    .catch(() => null);
  const detail =
    problem &&
    typeof problem === "object" &&
    "detail" in problem &&
    problem.detail &&
    typeof problem.detail === "object"
      ? (problem.detail as { code?: unknown; message?: unknown })
      : null;
  const errorObj =
    problem &&
    typeof problem === "object" &&
    "error" in problem &&
    problem.error &&
    typeof problem.error === "object"
      ? (problem.error as { code?: unknown; message?: unknown })
      : null;
  const code =
    typeof detail?.code === "string"
      ? detail.code
      : typeof errorObj?.code === "string"
        ? errorObj.code
        : null;
  if (response.status === 403 && code === "insufficient_role") {
    const message =
      typeof detail?.message === "string" && detail.message.trim()
        ? detail.message
        : DEFAULT_ROLE_CHANGED_MESSAGE;
    window.dispatchEvent(
      new CustomEvent<{ message: string }>(ROLE_CHANGED_EVENT, {
        detail: {
          message:
            message === "Your workspace role does not permit this action."
              ? DEFAULT_ROLE_CHANGED_MESSAGE
              : message,
        },
      }),
    );
    return;
  }
  if (
    typeof code === "string" &&
    /^hosted_(session_|identity_|assertion_|demo_|csrf_|workspace_)/.test(code)
  ) {
    pauseHostedSession(
      code === "hosted_workspace_unavailable"
        ? "The workspace is unavailable. Editing is paused; contact the administrator."
        : code === "hosted_demo_expired"
          ? "The demo is inactive or expired. Contact the administrator."
          : undefined,
    );
  }
}

api.use({
  onRequest({ request }) {
    if (!hostedMode()) return request;
    const sessionRoute = new URL(request.url).pathname.startsWith("/api/hosted/session");
    if (blocked && !sessionRoute) throw new Error("Sign in before continuing.");
    if (!["GET", "HEAD", "OPTIONS"].includes(request.method)) {
      if (!sessionRoute && !hostedWritesAllowed())
        throw new Error("Workspace writes are unavailable.");
      if (csrf) request.headers.set("X-EPM-CSRF", csrf);
    }
    return request;
  },
  async onResponse({ response }) {
    await checkHostedResponse(response);
    return response;
  },
});

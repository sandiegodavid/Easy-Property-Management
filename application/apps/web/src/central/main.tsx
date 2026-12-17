import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { initializeApp, type FirebaseOptions } from "firebase/app";
import {
  initializeAuth,
  inMemoryPersistence,
  browserPopupRedirectResolver,
  GoogleAuthProvider,
  signInWithPopup,
  signOut,
  getMultiFactorResolver,
  TotpMultiFactorGenerator,
  type Auth,
  type MultiFactorError,
  type MultiFactorResolver,
} from "firebase/auth";
import "../admin/style.css";
import "./style.css";

declare global {
  interface Window {
    epmEmailCompletion?: { code: string | null; attempt: string | null };
  }
}
const emailCompletion = window.epmEmailCompletion;
delete window.epmEmailCompletion;
const searchParams = new URLSearchParams(location.search);
const flow = searchParams.get("flow");
const source = searchParams.get("source");
const emailLinkEnabled = document.querySelector('meta[name="epm-operator-email-link"]') !== null;
const recentChallenge = searchParams.get("recent_challenge");
const recentReturnTo = (() => {
  const raw = searchParams.get("return_to") ?? "/settings";
  if (!raw.startsWith("/") || raw.startsWith("//")) return "/settings";
  return raw;
})();
const invitationCapability = (() => {
  if (!location.hash.startsWith("#")) return null;
  const fragment = new URLSearchParams(location.hash.slice(1));
  const invitation = fragment.get("invitation");
  const token = fragment.get("token");
  if (!invitation || !token) return null;
  history.replaceState(null, "", location.pathname + location.search);
  return { invitation, token };
})();

interface Outcome {
  claim?: { state?: string };
  state: string;
  continueUrl?: string;
  handoffAttempt?: string;
  grant?: string;
  challengeId?: string;
  targetOrigin?: string;
}
interface Start {
  targetOrigin?: string;
  attemptId: string;
  firebase: FirebaseOptions;
  supportContact?: string;
}
class CentralAuthError extends Error {
  readonly kind: "account_mismatch" | "unavailable";
  constructor(kind: "account_mismatch" | "unavailable", message: string) {
    super(message);
    this.kind = kind;
  }
}

async function request<T>(path: string, body?: object): Promise<T> {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    credentials: "same-origin",
    signal: AbortSignal.timeout(15000),
    headers: {
      Accept: "application/json",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status >= 500)
    throw new CentralAuthError(
      "unavailable",
      "Sign-in is temporarily unavailable. Try again in a moment.",
    );
  if (!response.ok)
    throw new CentralAuthError(
      "account_mismatch",
      "Sign-in could not be completed. Start again from your workspace.",
    );
  return (await response.json()) as T;
}
function Login() {
  const [emailMode] = useState(Boolean(emailCompletion?.code && emailCompletion.attempt));
  const [email, setEmail] = useState("");
  const [remembered, setRemembered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [authError, setAuthError] = useState<"idle" | "account_mismatch" | "claim_check_failed">(
    "idle",
  );
  const [retryWorkspace, setRetryWorkspace] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<Outcome | null>(null);
  const [emailSent, setEmailSent] = useState(false);
  const [factors, setFactors] = useState<{ uid: string; displayName?: string | null }[]>([]);
  const [factorId, setFactorId] = useState("");
  const [code, setCode] = useState("");
  const [support, setSupport] = useState(
    () => document.querySelector('meta[name="epm-support-contact"]')?.getAttribute("content") ?? "",
  );
  const recentMode = Boolean(recentChallenge && source);
  const auth = useRef<Auth | null>(null);
  const attempt = useRef("");
  const resolver = useRef<MultiFactorResolver | null>(null);
  const capability = useRef(emailCompletion);
  const invitation = useRef(invitationCapability);
  const workspace = useRef<string | undefined>(undefined);
  const codeInput = useRef<HTMLInputElement>(null);
  const transfer = useRef<HTMLFormElement>(null);
  const transferred = useRef<Outcome | null>(null);

  useEffect(() => {
    if (!result || transferred.current === result) return;
    transferred.current = result;
    if (result.handoffAttempt) transfer.current?.requestSubmit();
    else if (result.continueUrl) window.location.assign(result.continueUrl);
  }, [result]);

  async function exchange(token: string) {
    const saved = await request<Outcome>(
      "/auth/complete",
      recentMode
        ? {
            attemptId: attempt.current,
            token,
            recentChallenge,
            source,
          }
        : {
            attemptId: attempt.current,
            token,
            remembered,
            ...(invitation.current
              ? {
                  invitationId: invitation.current.invitation,
                  invitationToken: invitation.current.token,
                }
              : {}),
          },
    );
    invitation.current = null;
    // The provider session uses memory persistence. A local cleanup error must
    // not interrupt an already-verified transfer.
    if (auth.current) await signOut(auth.current).catch(() => {});
    resolver.current = null;
    setCode("");
    if (recentMode && saved.grant && saved.targetOrigin) {
      const challengeId = saved.challengeId ?? recentChallenge ?? "";
      const hash = new URLSearchParams({
        recent_auth_grant: saved.grant,
        challenge_id: challengeId,
      }).toString();
      window.location.replace(`${saved.targetOrigin}${recentReturnTo}#${hash}`);
      return;
    }
    setResult(saved);
  }

  async function google() {
    if (!flow && !recentMode) return;
    setBusy(true);
    setAuthError("idle");
    setMessage("Connecting to Google…");
    try {
      const startUrl = recentMode
        ? `/auth/start?recent_challenge=${encodeURIComponent(recentChallenge ?? "")}&source=${encodeURIComponent(source ?? "")}`
        : `/auth/start?flow=${encodeURIComponent(flow ?? "")}&method=google${source ? `&source=${encodeURIComponent(source)}` : ""}`;
      const start = await request<Start>(startUrl);
      attempt.current = start.attemptId;
      workspace.current = start.targetOrigin;
      if (start.supportContact) setSupport(start.supportContact);
      auth.current ??= initializeAuth(initializeApp(start.firebase), {
        persistence: inMemoryPersistence,
        popupRedirectResolver: browserPopupRedirectResolver,
      });
      const provider = new GoogleAuthProvider();
      provider.setCustomParameters({ prompt: "select_account" });
      try {
        const user = await signInWithPopup(auth.current, provider);
        await exchange(await user.user.getIdToken());
      } catch (error) {
        const authError = (error as { code?: string }).code;
        if (authError === "auth/popup-blocked")
          throw new Error("Allow the Google sign-in window for this site and try again.");
        if (
          authError === "auth/popup-closed-by-user" ||
          authError === "auth/cancelled-popup-request"
        )
          throw new Error("Google sign-in was cancelled. You can try again.");
        if (authError !== "auth/multi-factor-auth-required") {
          if (authError) throw new Error("Google sign-in could not be completed. Try again.");
          throw error;
        }
        const nextResolver = getMultiFactorResolver(auth.current, error as MultiFactorError);
        const choices = nextResolver.hints.filter(
          (hint) => hint.factorId === TotpMultiFactorGenerator.FACTOR_ID,
        );
        if (!choices.length) throw new Error("Use an approved authenticator to continue.");
        resolver.current = nextResolver;
        setFactors(choices);
        setFactorId(choices[0]?.uid ?? "");
        setMessage("Enter your authenticator code.");
        queueMicrotask(() => codeInput.current?.focus());
      }
    } catch (error) {
      setAuthError(
        error instanceof CentralAuthError && error.kind === "account_mismatch"
          ? "account_mismatch"
          : "idle",
      );
      setMessage(error instanceof Error ? error.message : "Sign-in is unavailable.");
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(
      emailMode || resolver.current ? "Verifying your sign-in…" : "Sending your sign-in link…",
    );
    try {
      if (capability.current?.attempt && capability.current.code) {
        const saved = await request<Outcome>("/auth/email/continue", {
          attemptId: capability.current.attempt,
          code: capability.current.code,
          email,
          remembered,
          ...(invitation.current
            ? {
                invitationId: invitation.current.invitation,
                invitationToken: invitation.current.token,
              }
            : {}),
        });
        attempt.current = capability.current.attempt;
        invitation.current = null;
        capability.current.code = null;
        capability.current.attempt = null;
        capability.current = undefined;
        setResult(saved);
      } else if (resolver.current) {
        const user = await resolver.current.resolveSignIn(
          TotpMultiFactorGenerator.assertionForSignIn(factorId, code),
        );
        await exchange(await user.user.getIdToken());
      } else if (flow && emailLinkEnabled) {
        await request("/auth/email-link", {
          flowId: flow,
          ...(source ? { source } : {}),
          email,
        });
        setEmailSent(true);
        setMessage(
          "Check your email for a sign-in link. You can open it on this or another device.",
        );
      }
    } catch (error) {
      setAuthError(
        error instanceof CentralAuthError && error.kind === "account_mismatch"
          ? "account_mismatch"
          : "idle",
      );
      setMessage(error instanceof Error ? error.message : "Sign-in is unavailable.");
    } finally {
      setBusy(false);
    }
  }

  async function checkClaim() {
    setBusy(true);
    try {
      setResult(await request<Outcome>("/auth/complete", { checkClaim: attempt.current }));
      setAuthError("idle");
      setRetryWorkspace(null);
    } catch {
      setResult(null);
      setAuthError("claim_check_failed");
      setRetryWorkspace(workspace.current || null);
      setMessage("Sign in again using the same account to check your access.");
    } finally {
      setBusy(false);
    }
  }
  const waiting = result?.claim?.state === "claim_needs_checking";
  let status = message;
  if (result?.handoffAttempt || result?.continueUrl) status = "Opening your workspace…";
  else if (waiting)
    status = "We’re confirming your access. You can check again without starting over.";
  else if (result?.claim?.state === "claim_unavailable")
    status = "This invitation needs review. Contact support before trying again.";
  else if (result?.state === "unknown")
    status = "Sign-in could not be confirmed. Start again from your workspace.";
  else if (result) status = "Your identity was verified. Workspace access is not ready yet.";

  return (
    <section className="operator-sign-in">
      <p className="brand">Stedana</p>
      <h1>{recentMode ? "Confirm your identity" : "Sign in to your workspace"}</h1>
      <p role="status">{status}</p>
      {result ? (
        <>
          {waiting && (
            <button type="button" disabled={busy} onClick={() => void checkClaim()}>
              Check again
            </button>
          )}
          {result.continueUrl && <a href={result.continueUrl}>Continue to your workspace</a>}
          {result.handoffAttempt && (
            <form action="/auth/complete" method="post" ref={transfer}>
              <input name="attemptId" type="hidden" value={result.handoffAttempt} />
              <button type="submit">Continue to your workspace</button>
            </form>
          )}
        </>
      ) : authError === "claim_check_failed" ? (
        retryWorkspace ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              window.location.replace(retryWorkspace + "/auth/start");
            }}
          >
            Sign in again
          </button>
        ) : (
          <p>Open Sign in from your workspace to check your access.</p>
        )
      ) : !flow && !emailMode && !recentMode ? (
        <p>Open Sign in from your workspace or follow the link in your invitation.</p>
      ) : (
        <>
          {!emailMode && !factors.length && (
            <>
              {!recentMode && <p>Use the Google account associated with your workspace.</p>}
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  resolver.current = null;
                  void google();
                }}
              >
                {authError === "account_mismatch" ? "Switch account" : "Continue with Google"}
              </button>
            </>
          )}
          {!recentMode && (emailMode || !factors.length) && (
            <label className="remember-browser">
              <input
                type="checkbox"
                checked={remembered}
                disabled={busy}
                onChange={(event) => setRemembered(event.target.checked)}
              />
              Keep me signed in on this browser
            </label>
          )}
          {(emailMode || factors.length > 0 || (!recentMode && emailLinkEnabled)) && (
            <form
              className={!emailMode && !factors.length ? "email-alternative" : undefined}
              method="post"
              action={emailMode ? "/auth/email/continue" : "/auth/email-link"}
              onSubmit={(event) => {
                void submit(event);
              }}
            >
              {factors.length > 0 && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    resolver.current = null;
                    setFactors([]);
                    setFactorId("");
                    setCode("");
                    setMessage("");
                  }}
                >
                  Choose another sign-in method
                </button>
              )}
              {factors.length ? (
                <>
                  <label htmlFor="factor">Authenticator</label>
                  <select
                    id="factor"
                    name="factor"
                    value={factorId}
                    onChange={(event) => setFactorId(event.target.value)}
                  >
                    {factors.map((factor, index) => (
                      <option key={factor.uid} value={factor.uid}>
                        {factor.displayName || `Authenticator ${index + 1}`}
                      </option>
                    ))}
                  </select>
                  <label htmlFor="code">Authenticator code (required)</label>
                  <input
                    id="code"
                    name="code"
                    ref={codeInput}
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    pattern="[0-9]{6}"
                    maxLength={6}
                    required
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                  />
                </>
              ) : (
                <>
                  <label htmlFor="email">Email address (required)</label>
                  <input
                    id="email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    required
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                  />
                </>
              )}
              <button type="submit" disabled={busy}>
                {factors.length || emailMode
                  ? "Verify and continue"
                  : emailSent
                    ? "Send a new sign-in link"
                    : "Email me a sign-in link"}
              </button>
            </form>
          )}
        </>
      )}
      <p className="muted">
        Need help signing in? Contact{" "}
        {support ? <a href={"mailto:" + support}>{support}</a> : "your workspace administrator"}.
      </p>
    </section>
  );
}
const root = document.getElementById("root");
if (root) createRoot(root).render(<Login />);

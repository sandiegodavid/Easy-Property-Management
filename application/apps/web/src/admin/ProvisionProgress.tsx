import { useEffect, useRef, useState } from "react";
import { adminFetch, formatTimestamp } from "./admin-api";

type Delivery = {
  claim?: string | null;
  operator: string;
  recipient: string;
  generation: number;
  revision: number;
  status: string;
  expires: number;
  inbox: boolean;
  reissue: boolean;
};

type Progress = {
  delivery?: Delivery;
  state: string;
  stage: string;
  revision: number;
  started: number;
  updated: number;
  nextDue: number | null;
  action: "retry" | "reconcile" | null;
  reason: string | null;
  completed: { label: string; at: number }[];
  events: { sequence: number; safe_summary: string; recorded_at: number }[];
};
const PROVISIONING_STAGES = [
  "Verify reservation",
  "Prepare storage",
  "Initialize workspace",
  "Verify service",
  "Verify recovery",
] as const;

function formatProgressLabel(data: Progress | undefined): string {
  if (data?.state === "disabled") return "Access disabled";
  const claim = data?.delivery?.claim;
  if (claim === "active") return "Active";
  if (claim === "attention") return "Needs attention";
  if (claim && ["reserved", "dispatching", "unknown", "bound", "committed"].includes(claim)) {
    return "Activating";
  }
  switch (data?.state) {
    case "waiting":
      return "Checking outcome";
    case "needs_attention":
      return "Needs attention";
    case "succeeded":
      return "Complete";
    case "failed":
      return "Failed";
    default:
      return "Setting up";
  }
}

function isAllowedHandoffUrl(
  candidate: string | undefined,
  scheme: "http" | "https",
  hostSuffix: string,
): candidate is string {
  if (!candidate) return false;
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== `${scheme}:`) return false;
    if (!parsed.host.endsWith(`.${hostSuffix}`)) return false;
    const slug = parsed.host.slice(0, -(hostSuffix.length + 1));
    return (
      /^[a-z0-9-]+$/.test(slug) &&
      parsed.pathname === "/auth/start" &&
      /^#handoff=[\w-]+$/.test(parsed.hash)
    );
  } catch {
    return false;
  }
}

export function ProvisionProgress({
  id,
  csrf,
  workspaceScheme = "http",
  workspaceHostSuffix = "localhost:18803",
}: {
  id: string;
  csrf?: string;
  workspaceScheme?: "http" | "https";
  workspaceHostSuffix?: string;
}) {
  const url = "/api/admin/operations/" + id;
  const [data, setData] = useState<Progress>();
  const [observed, setObserved] = useState(0);
  const [stale, setStale] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const attempt = useRef<{ signature: string; key: string } | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let closed = false,
      sequence = 0,
      delay = 3000,
      signature = "",
      terminal = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      clearTimeout(timer);
      const request = ++sequence;
      if (document.hidden || terminal) return;
      try {
        const { progress } = await adminFetch<{ progress: Progress }>(url);
        if (closed || sequence !== request) return;
        const nextSignature = [
          progress.revision,
          progress.delivery?.generation ?? "",
          progress.delivery?.revision ?? "",
          progress.delivery?.status ?? "",
          progress.delivery?.claim ?? "",
        ].join(":");
        delay = signature === nextSignature ? Math.min(delay * 2, 30000) : 3000;
        signature = nextSignature;
        setData(progress);
        setObserved(Date.now());
        setStale(false);
        terminal =
          progress.delivery?.claim === "active" ||
          progress.state === "disabled" ||
          (!progress.delivery && ["succeeded", "failed"].includes(progress.state));
      } catch {
        if (closed || sequence !== request) return;
        setStale(true);
        delay = Math.min(delay * 2, 30000);
      }
      if (!terminal) timer = setTimeout(() => void poll(), delay);
    }
    const resume = () => void poll();
    document.addEventListener("visibilitychange", resume);
    void poll();
    return () => {
      closed = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [url, refresh]);
  async function request() {
    if (!data?.action || busy || stale) return;
    setBusy(true);
    setError(false);
    try {
      const signature = JSON.stringify([id, data.action, data.revision, reason.trim()]);
      if (attempt.current?.signature !== signature) {
        attempt.current = { signature, key: crypto.randomUUID() };
      }
      await adminFetch(url + "/" + data.action, {
        method: "POST",
        csrf,
        body: {
          reason: reason.trim(),
          actionKey: attempt.current.key,
          expectedRevision: data.revision,
        },
      });
      setReason("");
      attempt.current = null;
    } catch {
      setError(true);
    } finally {
      setStale(true);
      setRefresh((n) => n + 1);
      setBusy(false);
    }
  }
  const label = formatProgressLabel(data);
  const completedLabels = new Set(data?.completed.map((step) => step.label) ?? []);
  const remainingSteps =
    data && data.state !== "succeeded" && data.state !== "failed" && data.state !== "disabled"
      ? PROVISIONING_STAGES.filter((step) => !completedLabels.has(step))
      : [];
  const sortedEvents = data
    ? [...data.events].sort((a, b) => b.recorded_at - a.recorded_at || b.sequence - a.sequence)
    : [];
  const latestEvent = sortedEvents[0] ?? null;
  const waitingOnDelivery =
    data?.state === "succeeded" &&
    data.delivery?.claim !== "active" &&
    (!data.delivery || data.delivery.status === "Queued" || data.delivery.status === "Sending");
  const waitingOnClaim =
    data?.state === "succeeded" &&
    data.delivery &&
    data.delivery.claim !== "active" &&
    !waitingOnDelivery;
  return (
    <article className="card">
      <h3>Setup progress</h3>
      <div role="status">
        {stale && <p>Progress unavailable. Last known status may be stale.</p>}
        {data
          ? data.delivery?.claim
            ? label
            : label + " · " + data.stage
          : !stale && "Loading progress…"}
      </div>
      {data && (
        <>
          <p>
            Updated {formatTimestamp(data.updated)} ·{" "}
            {Math.max(
              0,
              Math.floor(
                ((["succeeded", "failed", "disabled"].includes(data.state)
                  ? data.updated
                  : observed) -
                  data.started) /
                  60000,
              ),
            )}{" "}
            min elapsed
          </p>
          {latestEvent && data.delivery?.claim !== "active" && (
            <p className="field-hint">
              <strong>Latest:</strong> {latestEvent.safe_summary} ·{" "}
              {formatTimestamp(latestEvent.recorded_at)}
            </p>
          )}
          {remainingSteps.length > 0 && (
            <p className="field-hint">
              <strong>Pending steps:</strong> {remainingSteps.join(" → ")}
            </p>
          )}
          {waitingOnDelivery && (
            <p className="field-hint">
              <strong>Pending:</strong> Invitation delivery
              {data.delivery?.recipient ? ` to ${data.delivery.recipient}` : ""} (preparing
              workspace sync &amp; dispatch)
            </p>
          )}
          {waitingOnClaim && data.delivery && (
            <p className="field-hint">
              <strong>Pending:</strong>{" "}
              {data.delivery.claim
                ? `Claim activation (${data.delivery.claim})`
                : `First sign-in by ${data.delivery.recipient}`}{" "}
              · Invitation #{data.delivery.generation} expires{" "}
              {formatTimestamp(data.delivery.expires)}
            </p>
          )}
          {data.delivery ? (
            <Invitation
              key={data.delivery.operator + data.delivery.generation}
              mail={data.delivery}
              csrf={csrf}
              stale={stale}
              workspaceScheme={workspaceScheme}
              workspaceHostSuffix={workspaceHostSuffix}
              reload={() => {
                setStale(true);
                setRefresh((n) => n + 1);
              }}
            />
          ) : (
            data.state === "succeeded" &&
            data.stage === "Ready for claim" && (
              <p>
                The invitation is queued. Workspace access stays off until the invitation is
                claimed.
              </p>
            )
          )}
          {data.completed.length > 0 && (
            <ol reversed>
              {data.completed
                .map((step, index) => ({ step, index }))
                .sort((a, b) => b.step.at - a.step.at || b.index - a.index)
                .map(({ step }) => (
                  <li key={step.label}>
                    {step.label} · Confirmed {formatTimestamp(step.at)}
                  </li>
                ))}
            </ol>
          )}
          {data.nextDue !== null && data.nextDue > data.updated && (
            <p>Next attempt {formatTimestamp(data.nextDue)}</p>
          )}
          {data.reason === "ownership_mismatch" && (
            <p>
              Evidence does not match this assignment. Ask host support to verify ownership before
              continuing.
            </p>
          )}
          {data.action && (
            <div>
              <p>
                {data.action === "reconcile"
                  ? "The last step may have completed. Check the original result without repeating it."
                  : data.reason === "absence_verified"
                    ? "No change was found. You can retry this step."
                    : "Automatic retries stopped. Resolve the temporary failure before retrying."}
              </p>
              <label>
                Reason
                <input
                  maxLength={1000}
                  value={reason}
                  disabled={busy}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              <button
                type="button"
                disabled={!csrf || busy || stale || !reason.trim()}
                onClick={() => void request()}
              >
                {data.action === "retry" ? "Retry step" : "Check again"}
              </button>
            </div>
          )}
          {error && (
            <p role="alert">
              Request could not be confirmed. Check the latest progress before trying again.
            </p>
          )}
          <details>
            <summary>Recent setup activity</summary>
            <ol reversed>
              {sortedEvents.map((e) => (
                <li key={e.sequence}>
                  {e.safe_summary} · {formatTimestamp(e.recorded_at)}
                </li>
              ))}
            </ol>
          </details>
        </>
      )}
    </article>
  );
}

function Invitation({
  mail,
  csrf,
  stale,
  workspaceScheme,
  workspaceHostSuffix,
  reload,
}: {
  mail: Delivery;
  csrf?: string;
  stale: boolean;
  workspaceScheme: "http" | "https";
  workspaceHostSuffix: string;
  reload: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const disabled = busy || stale || !csrf;
  async function submit(action: "open" | "reissue") {
    if (disabled) return;
    setBusy(true);
    setErrorMessage("");
    const tab = action === "open" ? window.open("about:blank", "_blank") : null;
    if (action === "open" && !tab) {
      setErrorMessage("Allow pop-ups for this site to open the test invitation.");
      setBusy(false);
      return;
    }
    try {
      if (tab) tab.opener = null;
      const result = await adminFetch<{ url?: string }>(
        "/api/admin/operators/" + mail.operator + "/invitations",
        {
          method: "POST",
          csrf,
          body:
            action === "open"
              ? { action, generation: mail.generation }
              : { action, expectedRevision: mail.revision, idempotencyKey: key },
        },
      );
      if (tab) {
        if (!isAllowedHandoffUrl(result.url, workspaceScheme, workspaceHostSuffix)) {
          tab.close();
          setErrorMessage("Received an invalid invitation handoff URL.");
          return;
        }
        tab.location.replace(result.url);
      }
      setConfirm(false);
    } catch (reason) {
      tab?.close();
      setErrorMessage(
        reason instanceof Error && reason.message
          ? reason.message
          : "Could not confirm this action. Check invitation status and try again.",
      );
    } finally {
      setBusy(false);
      reload();
    }
  }
  return (
    <section aria-label="Invitation delivery">
      <h4 aria-live="polite">Invitation · {mail.status}</h4>
      {mail.claim === "attention" && (
        <p>Ask support to verify the original binding. Workspace access stays closed.</p>
      )}
      {mail.status === "Bounced" && (
        <p>Check the invited address with support before proceeding.</p>
      )}
      {mail.status === "Delivery uncertain" && (
        <p>Check the original delivery with support before sending another invitation.</p>
      )}
      {mail.inbox && (
        <details>
          <summary>Open test inbox</summary>
          <p>
            {mail.recipient} · Generation {mail.generation} · Expires{" "}
            {formatTimestamp(mail.expires)}
          </p>
          <button type="button" disabled={disabled} onClick={() => void submit("open")}>
            Open invitation
          </button>
        </details>
      )}
      {mail.reissue &&
        (confirm ? (
          <div>
            <p>The previous link will stop working. Send a new invitation to {mail.recipient}?</p>
            <button type="button" disabled={disabled} onClick={() => void submit("reissue")}>
              Confirm reissue
            </button>
            <button type="button" disabled={busy} onClick={() => setConfirm(false)}>
              Cancel
            </button>
          </div>
        ) : (
          <button type="button" disabled={disabled} onClick={() => setConfirm(true)}>
            Reissue invitation
          </button>
        ))}
      {errorMessage && <p role="alert">{errorMessage}</p>}
    </section>
  );
}

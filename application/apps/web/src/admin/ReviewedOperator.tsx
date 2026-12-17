import { useEffect, useRef, useState } from "react";
import {
  AdminApiError,
  adminFetch,
  formatTimestamp,
  type AdminBootstrapResponse,
  type AdminSession,
} from "./admin-api";
import {
  formatEnvironmentLabel,
  formatWorkspaceUrl,
  LocalEnvironmentNotice,
} from "./LocalEnvironmentNotice";

type Pair = { operationId: string; idempotencyKey: string };
type Draft = {
  displayName: string;
  slug: string;
  email: string;
  supportContact: string;
  initialData: "empty" | "synthetic";
  releaseId: string;
};
type Review = Draft &
  Pair & { reviewRef: string; release: string; workspaceUrl: string; backupSeconds: number };
type Outcome = { operatorId?: string; state: string };
export function admissionKey(scope: AdminBootstrapResponse) {
  return `admin.pendingAdmission.${scope.deploymentId}.${scope.principalId}`;
}
const endpoint = "/api/admin/operators";

export function pendingAdmission(scope: AdminBootstrapResponse): Pair | null {
  let stored;
  try {
    stored = sessionStorage.getItem(admissionKey(scope));
  } catch {
    return null;
  }
  if (!stored) return null;
  const [operationId, idempotencyKey] = stored.split("/");
  if (
    !operationId ||
    !idempotencyKey ||
    ![operationId, idempotencyKey].every((id) => /^[0-9a-f-]{36}$/.test(id))
  )
    return null;
  return { operationId, idempotencyKey };
}

async function check(pair: Pair, csrf: string | undefined, signal: AbortSignal) {
  const start = Date.now();
  try {
    const result = await adminFetch<Outcome>(`/api/admin/operations/${pair.operationId}`);
    if (result.operatorId) return result;
  } catch (error) {
    if (!(error instanceof AdminApiError && error.status === 404)) throw error;
  }
  await new Promise<void>((resolve, reject) => {
    const abortError = () =>
      signal.reason instanceof Error ? signal.reason : new DOMException("Aborted", "AbortError");
    if (signal.aborted) {
      reject(abortError());
      return;
    }
    const ms = Math.max(0, 10000 - (Date.now() - start));
    const onAbort = () => {
      clearTimeout(timer);
      reject(abortError());
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal.addEventListener("abort", onAbort, { once: true });
  });
  signal.throwIfAborted();
  return adminFetch<Outcome>(`${endpoint}/attempts/${pair.operationId}/resolve-or-close`, {
    body: pair,
    csrf,
  });
}

type Props = {
  bootstrap: AdminBootstrapResponse;
  session: AdminSession;
  onSessionRefresh?: (next: AdminSession) => void;
  reload: () => Promise<void>;
  cancel: () => void;
  open: (id: string) => void;
};

function formatEligibilityCopy(provisioning: AdminBootstrapResponse["provisioning"]): string {
  const eligibility = provisioning.eligibility;
  if (eligibility?.mode === "local_synthetic") {
    return "Approved example.invalid addresses";
  }
  if (eligibility?.mode === "test_user_restricted") {
    return "Prequalified Google accounts only (test-user restriction confirmed)";
  }
  if (eligibility?.mode === "unknown") {
    return "Eligibility unknown — verify Google audience before inviting";
  }
  return provisioning.environment === "local_docker"
    ? "Approved example.invalid addresses"
    : "Eligibility unknown — verify Google audience before inviting";
}

function PendingSubmissionStatus({
  offline,
  onResume,
}: {
  offline: boolean;
  onResume: () => void;
}) {
  return (
    <div role="status">
      {offline ? (
        <>
          <p>Unable to confirm the result. Reconnect or sign in again.</p>
          <button onClick={onResume}>Resume check</button>
        </>
      ) : (
        <p>Checking the original operation. No second request will be sent.</p>
      )}
    </div>
  );
}

function ReviewConfirmationCard({
  review,
  local,
  confirmed,
  busy,
  renew,
  onConfirmedChange,
  onCreate,
  onBack,
  onCancel,
}: {
  review: Review;
  local: boolean;
  confirmed: boolean;
  busy: boolean;
  renew: boolean;
  onConfirmedChange: (checked: boolean) => void;
  onCreate: () => void;
  onBack: () => void;
  onCancel: () => void;
}) {
  return (
    <article className="card">
      <h3>{review.displayName}</h3>
      <p>
        {review.email} · {review.workspaceUrl}
      </p>
      <p>Free pilot · 50 MB · Backup every {review.backupSeconds / 3600} hours</p>
      <p>
        {review.initialData === "empty"
          ? "Empty workspace"
          : "Sample portfolio · Demo · Excluded from adoption metrics"}{" "}
        · {review.release}
      </p>
      <p>Support contact · {review.supportContact}</p>
      <p>
        Access stays off during setup. After verification, EPM will automatically send the
        invitation {local ? "to the private test inbox" : "by email to the eligible Google account"}
        .
      </p>
      {local && (
        <label className="choice-label">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => onConfirmedChange(e.target.checked)}
          />
          <span>Confirm this local test assignment</span>
        </label>
      )}
      <div className="action-row">
        <button type="button" disabled={busy || renew || (local && !confirmed)} onClick={onCreate}>
          Create and invite
        </button>
        <button className="secondary" type="button" disabled={busy} onClick={onBack}>
          Back
        </button>
        <button className="secondary" type="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </article>
  );
}

export function ReviewedOperator({
  bootstrap,
  session,
  onSessionRefresh,
  reload,
  cancel,
  open,
}: Props) {
  const { provisioning: status, qualifiedOperatorReleases: releases } = bootstrap;
  const local = status.environment === "local_docker";
  const [draft, setDraft] = useState<Draft>({
    displayName: "",
    slug: "",
    email: "",
    supportContact: "",
    initialData: "empty",
    releaseId: releases[0]?.release_id ?? "",
  });
  const [review, setReview] = useState<Review | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const key = admissionKey(bootstrap);
  const [pending, setPending] = useState(() => pendingAdmission(bootstrap));
  const [retry, setRetry] = useState(0);
  const [offline, setOffline] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [localCsrf, setLocalCsrf] = useState<string | undefined>(undefined);
  const csrf = localCsrf ?? session.csrfToken;
  const [renew, setRenew] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const onOpen = useRef(open);
  useEffect(() => {
    onOpen.current = open;
  }, [open]);
  useEffect(() => {
    title.current?.focus();
  }, [review, pending]);
  useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    void check(pending, csrf, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        if (!result.operatorId && result.state !== "closed") {
          throw new Error("Operation outcome could not be confirmed.");
        }
        sessionStorage.removeItem(key);
        if (result.operatorId) onOpen.current(result.operatorId);
        else {
          setPending(null);
          setReview(null);
          setError("No operator was created. Review the assignment again.");
        }
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setOffline(true);
          if (reason instanceof AdminApiError && [401, 403].includes(reason.status)) setRenew(true);
        }
      });
    return () => controller.abort();
  }, [pending, retry, csrf, key]);

  function failure(reason: unknown) {
    setError(reason instanceof Error ? reason.message : "Unable to check the assignment.");
    if (reason instanceof AdminApiError) {
      if ([401, 403].includes(reason.status)) setRenew(true);
      if ([409, 422, 503].includes(reason.status)) {
        setReview(null);
        void reload();
      }
      const field = reason.code.includes("slug")
        ? "slug"
        : reason.code.includes("email") || reason.code === "ineligible"
          ? "email"
          : null;
      if (field) requestAnimationFrame(() => document.getElementById(field)?.focus());
    }
  }

  async function preview() {
    setBusy(true);
    setError("");
    setConfirmed(false);
    const body = {
      ...draft,
      displayName: draft.displayName.trim(),
      slug: draft.slug.trim().toLowerCase(),
      email: draft.email.trim(),
      supportContact: draft.supportContact.trim(),
      operationId: crypto.randomUUID(),
      idempotencyKey: crypto.randomUUID(),
    };
    try {
      setReview(await adminFetch<Review>(endpoint + "/preview", { csrf, body }));
    } catch (reason) {
      failure(reason);
    } finally {
      setBusy(false);
    }
  }

  async function create(current: Review) {
    if (busy) return;
    const { operationId, idempotencyKey } = current;
    const pair = { operationId, idempotencyKey };
    try {
      sessionStorage.setItem(key, operationId + "/" + idempotencyKey);
    } catch {
      setError("Allow tab storage to safely track this submission.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await adminFetch<Outcome>(endpoint, {
        csrf,
        body: {
          displayName: current.displayName,
          slug: current.slug,
          email: current.email,
          supportContact: current.supportContact,
          initialData: current.initialData,
          releaseId: current.releaseId,
          ...pair,
          reviewRef: current.reviewRef,
          automaticInvite: true,
          localConfirmation: local && confirmed,
        },
      });
      if (!result.operatorId) {
        throw new Error("Operator assignment could not be confirmed.");
      }
      sessionStorage.removeItem(key);
      open(result.operatorId);
    } catch (reason) {
      if (
        reason instanceof AdminApiError &&
        ([401, 403, 409, 422].includes(reason.status) ||
          reason.code === "setup_unavailable" ||
          reason.code === "stale_capacity")
      ) {
        sessionStorage.removeItem(key);
        failure(reason);
      } else setPending(pair);
    } finally {
      setBusy(false);
    }
  }

  async function refresh() {
    setBusy(true);
    try {
      await adminFetch("/api/admin/capacity/refresh", { csrf, body: {} });
      await reload();
      setError("Capacity check pending. Check again after the next host measurement.");
    } catch (reason) {
      failure(reason);
    } finally {
      setBusy(false);
    }
  }

  const sample = status.samples?.[draft.releaseId];
  const fields = [
    ["displayName", "Display name"],
    ["email", "Invited email"],
    ["slug", "Workspace slug"],
    ["supportContact", "Support contact"],
  ] as const;
  const url = formatWorkspaceUrl(status, draft.slug, bootstrap.publicBaseDomain);
  const environment = formatEnvironmentLabel(status.environment);
  const heading = pending ? "Checking submission" : review ? "Review operator" : "Add operator";
  return (
    <section className="admin-panel">
      <h2 tabIndex={-1} ref={title}>
        {heading} · {environment}
      </h2>
      <LocalEnvironmentNotice local={local} />
      {error && <p role="alert">{error}</p>}
      {renew && (
        <p>
          <a href={location.pathname + "#renew-mfa"} target="_blank" rel="noreferrer">
            Sign in again in another tab
          </a>{" "}
          <button
            type="button"
            onClick={() =>
              void adminFetch<AdminSession>("/api/admin/session")
                .then((s) => {
                  setLocalCsrf(s.csrfToken);
                  onSessionRefresh?.(s);
                  setOffline(false);
                  setRetry((n) => n + 1);
                  setRenew(false);
                  setError("");
                })
                .catch(failure)
            }
          >
            Resume review
          </button>
        </p>
      )}
      {pending ? (
        <PendingSubmissionStatus
          offline={offline}
          onResume={() => {
            setOffline(false);
            setRetry(retry + 1);
          }}
        />
      ) : review ? (
        <ReviewConfirmationCard
          review={review}
          local={local}
          confirmed={confirmed}
          busy={busy}
          renew={renew}
          onConfirmedChange={setConfirmed}
          onCreate={() => void create(review)}
          onBack={() => {
            setReview(null);
            setError("");
          }}
          onCancel={cancel}
        />
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void preview();
          }}
        >
          <div className="summary-strip">
            <p>Free pilot · 50 MB</p>
            <p>
              {status.capacityStatus === "insufficient"
                ? "Insufficient capacity"
                : status.capacityStatus === "insufficient_memory"
                  ? "Insufficient memory"
                  : status.capacityStatus === "unavailable"
                    ? "Capacity check pending"
                    : "Capacity available"}{" "}
              · {formatTimestamp(bootstrap.capacity.observedAt)}{" "}
              {bootstrap.capacity.ageSeconds !== undefined &&
                `(${bootstrap.capacity.ageSeconds}s old at last check)`}
            </p>
            <p>Eligibility · {formatEligibilityCopy(status)}</p>
            <p>
              Recovery · {local ? "Local only" : "Off-host"} · Delivery ·{" "}
              {local ? "Private test inbox" : "Transactional email"} · Worker ·{" "}
              {status.workerHealth}
            </p>
          </div>
          {status.blockers.map((b) => (
            <p key={b}>{b}</p>
          ))}
          {status.capacityStatus !== "within_candidate_envelope" && (
            <button type="button" disabled={busy} onClick={() => void refresh()}>
              Refresh capacity
            </button>
          )}
          <fieldset className="form-fieldset" disabled={busy}>
            <legend className="visually-hidden">Operator assignment details</legend>
            {fields.map(([field, label]) => {
              const isIdentifier =
                field === "email" || field === "supportContact" || field === "slug";
              return (
                <div className="field" key={field}>
                  <label htmlFor={field}>{label}</label>
                  <input
                    id={field}
                    name={field}
                    required
                    type={field === "email" || field === "supportContact" ? "email" : "text"}
                    maxLength={field === "slug" ? 63 : field === "displayName" ? 120 : 254}
                    pattern={
                      field === "slug"
                        ? "[a-z0-9](?:[a-z0-9\\-]*[a-z0-9])?"
                        : field === "displayName"
                          ? ".*\\S.*"
                          : undefined
                    }
                    autoCorrect={isIdentifier ? "off" : undefined}
                    autoCapitalize={isIdentifier ? "none" : undefined}
                    spellCheck={isIdentifier ? false : undefined}
                    value={draft[field]}
                    onChange={(e) => setDraft({ ...draft, [field]: e.target.value })}
                  />
                  {field === "slug" && draft.slug && <p className="field-hint">{url}</p>}
                </div>
              );
            })}
            <details className="advanced-panel">
              <summary>
                Advanced ·{" "}
                {releases.find((r) => r.release_id === draft.releaseId)?.artifact_ref ??
                  "Choose release"}
              </summary>
              <div className="field">
                <label htmlFor="releaseId">Installed release</label>
                <select
                  id="releaseId"
                  name="releaseId"
                  required
                  value={draft.releaseId}
                  onChange={(e) => setDraft({ ...draft, releaseId: e.target.value })}
                >
                  {releases.map((r) => (
                    <option key={r.release_id} value={r.release_id}>
                      {r.artifact_ref}
                    </option>
                  ))}
                </select>
              </div>
            </details>
            <fieldset className="radio-group">
              <legend>Initial workspace data</legend>
              <label className="choice-label">
                <input
                  type="radio"
                  name="data"
                  checked={draft.initialData === "empty"}
                  onChange={() => setDraft({ ...draft, initialData: "empty" })}
                />
                <span>Empty workspace</span>
              </label>
              <label className="choice-label">
                <input
                  type="radio"
                  name="data"
                  disabled={!sample}
                  checked={draft.initialData === "synthetic"}
                  onChange={() => setDraft({ ...draft, initialData: "synthetic" })}
                />
                <span>Sample portfolio</span>
              </label>
              <p className="field-hint">
                {sample
                  ? `Demo · About ${(sample / 1000000).toFixed(2)} MB · Excluded from adoption metrics`
                  : "No verified sample bundle for this release."}
              </p>
            </fieldset>
          </fieldset>
          <div className="action-row">
            <button
              type="submit"
              disabled={
                busy ||
                renew ||
                !csrf ||
                status.blockers.length > 0 ||
                !releases.some((r) => r.release_id === draft.releaseId) ||
                (draft.initialData === "synthetic" && !sample)
              }
            >
              Review assignment
            </button>
            <button className="secondary" type="button" disabled={busy} onClick={cancel}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

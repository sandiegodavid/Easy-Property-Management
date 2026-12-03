import { useState, type ChangeEvent, type FormEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "./workspace-gate";
import { managedHostedMode } from "./hosted-session-state";
import { readResult } from "../workflows/reads";

type Feedback = components["schemas"]["FeedbackInput"];
type FeedbackScreenshot = components["schemas"]["FeedbackScreenshot"];
type AttachedScreenshot = FeedbackScreenshot & {
  id: string;
  size: number;
  previewUrl: string;
};

const MAX_SCREENSHOTS = 3;
const MAX_SCREENSHOT_BYTES = 2 * 1024 * 1024;
const MAX_TOTAL_SCREENSHOT_BYTES = 5 * 1024 * 1024;
const ALLOWED_SCREENSHOT_TYPES = new Set<FeedbackScreenshot["contentType"]>([
  "image/png",
  "image/jpeg",
  "image/webp",
]);

function isAllowedScreenshotType(type: string): type is FeedbackScreenshot["contentType"] {
  return ALLOWED_SCREENSHOT_TYPES.has(type as FeedbackScreenshot["contentType"]);
}

function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") resolve(reader.result);
      else reject(new Error("Could not read screenshot file."));
    };
    reader.onerror = () => reject(new Error("Could not read screenshot file."));
    reader.readAsDataURL(file);
  });
}

function formatByteSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const sections: Record<string, NonNullable<Feedback["section"]>> = {
  home: "home",
  properties: "properties",
  owners: "owners",
  tenants: "renters",
  renters: "renters",
  leasing: "leasing",
  leases: "leasing",
  money: "money",
  maintenance: "maintenance",
  providers: "providers",
  tasks: "tasks",
  conversations: "conversations",
  settings: "settings",
  search: "search",
};

export function feedbackSection(path: string) {
  const name = path.split("/", 3)[1];
  return Object.hasOwn(sections, name) ? sections[name] : undefined;
}

export function useFeedbackAvailability() {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("operator-feedback-availability"),
    enabled: managedHostedMode(),
    staleTime: 60_000,
    retry: false,
    queryFn: async ({ signal }) => readResult(await api.GET("/api/operator/feedback", { signal })),
  });
}

export function ProductFeedback() {
  const availability = useFeedbackAvailability();
  const location = useLocation();
  const locationState = location.state as { feedbackFrom?: string; feedbackUrl?: string } | null;
  const from = locationState?.feedbackFrom;
  const initialUrl =
    typeof locationState?.feedbackUrl === "string" ? locationState.feedbackUrl : "";
  const section = typeof from === "string" ? feedbackSection(`/${from}`) : undefined;
  const [attempt, setAttempt] = useState<Feedback>();
  const [screenshots, setScreenshots] = useState<AttachedScreenshot[]>([]);
  const [screenshotError, setScreenshotError] = useState<string>();
  const submit = useMutation({
    mutationFn: async (body: Feedback) =>
      readResult(await api.POST("/api/operator/feedback", { body })),
  });

  async function handleScreenshotsChange(event: ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = "";
    if (selected.length === 0) return;
    setScreenshotError(undefined);

    if (screenshots.length + selected.length > MAX_SCREENSHOTS) {
      setScreenshotError(`You can attach up to ${MAX_SCREENSHOTS} screenshots.`);
      return;
    }

    const existingBytes = screenshots.reduce((sum, item) => sum + item.size, 0);
    let addedBytes = 0;
    const next: AttachedScreenshot[] = [];

    for (const file of selected) {
      if (!isAllowedScreenshotType(file.type)) {
        setScreenshotError("Screenshots must be PNG, JPEG, or WebP images.");
        return;
      }
      if (file.size === 0 || file.size > MAX_SCREENSHOT_BYTES) {
        setScreenshotError("Each screenshot must be 2 MB or smaller.");
        return;
      }
      addedBytes += file.size;
      if (existingBytes + addedBytes > MAX_TOTAL_SCREENSHOT_BYTES) {
        setScreenshotError("Total screenshot size must be 5 MB or smaller.");
        return;
      }
      try {
        const previewUrl = await readFileAsDataUrl(file);
        const comma = previewUrl.indexOf(",");
        if (comma < 0) {
          setScreenshotError("Could not read screenshot file.");
          return;
        }
        next.push({
          id: crypto.randomUUID(),
          filename: file.name.slice(0, 120) || "screenshot.png",
          contentType: file.type,
          data: previewUrl.slice(comma + 1),
          size: file.size,
          previewUrl,
        });
      } catch {
        setScreenshotError("Could not read screenshot file.");
        return;
      }
    }

    setScreenshots((current) => [...current, ...next]);
  }

  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submit.isPending) return;
    if (attempt) {
      submit.mutate(attempt);
      return;
    }
    const fields = new FormData(event.currentTarget);
    const rawMessage = fields.get("message");
    const message = typeof rawMessage === "string" ? rawMessage.trim() : "";
    if (!message) {
      const input = event.currentTarget.elements.namedItem("message");
      if (input instanceof HTMLTextAreaElement) {
        input.setCustomValidity("Enter an issue description.");
        input.reportValidity();
      }
      return;
    }
    const rawUrl = fields.get("pageUrl");
    const replyEmail = fields.get("replyEmail");
    const request: Feedback = {
      submissionId: crypto.randomUUID(),
      category: fields.get("category") as Feedback["category"],
      message,
      pageUrl: typeof rawUrl === "string" ? rawUrl.trim() || undefined : undefined,
      replyEmail: typeof replyEmail === "string" ? replyEmail.trim() || undefined : undefined,
      section: fields.has("includeSection") ? section : undefined,
      screenshots:
        screenshots.length > 0
          ? screenshots.map(({ filename, contentType, data }) => ({
              filename,
              contentType,
              data,
            }))
          : undefined,
    };
    setAttempt(request);
    submit.mutate(request);
  }

  return (
    <section className="settings-card" aria-labelledby="product-feedback-title">
      <h2 id="product-feedback-title">Send feedback</h2>
      {!managedHostedMode() || (!availability.isPending && !availability.data?.enabled) ? (
        <p>
          Feedback is currently unavailable.{" "}
          {availability.isError && (
            <button type="button" onClick={() => void availability.refetch()}>
              Retry
            </button>
          )}
        </p>
      ) : availability.isPending ? (
        <p role="status">Checking feedback availability…</p>
      ) : submit.data ? (
        <p role="status">
          Thank you for your feedback! Your submission has been received and your reference is{" "}
          <strong>{submit.data.feedbackId}</strong>.
        </p>
      ) : (
        <form onSubmit={send}>
          <p id="product-feedback-sharing">
            Your message and any optional details below go to product support. Leave out passwords,
            payment details, and private tenant information.
          </p>
          <fieldset
            className="tidy-form-grid"
            disabled={!!attempt}
            aria-describedby="product-feedback-sharing"
          >
            <div className="workflow-field">
              <label htmlFor="feedback-category">Feedback type (required)</label>
              <select id="feedback-category" name="category" required defaultValue="">
                <option value="" disabled>
                  Choose a type
                </option>
                <option value="issue">Report an issue</option>
                <option value="improvement">Suggest an improvement</option>
                <option value="other">Other feedback</option>
              </select>
            </div>
            <div className="workflow-field">
              <label htmlFor="feedback-url">URL (optional)</label>
              <input
                id="feedback-url"
                name="pageUrl"
                type="url"
                maxLength={2000}
                placeholder="https://..."
                defaultValue={initialUrl}
              />
            </div>
            <div className="workflow-field">
              <label htmlFor="feedback-message">Issue description (required)</label>
              <textarea
                id="feedback-message"
                name="message"
                rows={6}
                maxLength={4000}
                required
                onInput={(event) => event.currentTarget.setCustomValidity("")}
              />
            </div>
            <div className="workflow-field">
              <label htmlFor="feedback-screenshots">Screenshots (optional, up to 3)</label>
              <input
                id="feedback-screenshots"
                name="screenshots"
                type="file"
                accept="image/png,image/jpeg,image/webp"
                multiple
                disabled={!!attempt || screenshots.length >= MAX_SCREENSHOTS}
                aria-describedby="feedback-screenshots-help"
                onChange={(event) => void handleScreenshotsChange(event)}
              />
              <small id="feedback-screenshots-help">
                PNG, JPEG, or WebP. Up to 3 images (2 MB each, 5 MB total).
              </small>
              {screenshotError && <p role="alert">{screenshotError}</p>}
              {screenshots.length > 0 && (
                <ul className="feedback-screenshots-list" aria-label="Attached screenshots">
                  {screenshots.map((shot) => (
                    <li key={shot.id} className="feedback-screenshot-item">
                      <div className="feedback-screenshot-meta">
                        <img src={shot.previewUrl} alt="" className="feedback-screenshot-thumb" />
                        <span className="feedback-screenshot-name">
                          {shot.filename} ({formatByteSize(shot.size)})
                        </span>
                      </div>
                      <button
                        type="button"
                        disabled={!!attempt}
                        onClick={() => {
                          setScreenshots((current) =>
                            current.filter((item) => item.id !== shot.id),
                          );
                          setScreenshotError(undefined);
                        }}
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="workflow-field">
              <label htmlFor="feedback-email">Reply email (optional)</label>
              <input
                id="feedback-email"
                name="replyEmail"
                type="email"
                autoComplete="email"
                maxLength={254}
              />
            </div>
            {section && (
              <label>
                <input name="includeSection" type="checkbox" /> Include the app section ({section})
              </label>
            )}
          </fieldset>
          {submit.isError && <p role="alert">{submit.error.message} Your message is still here.</p>}
          <div className="form-actions">
            <button type="submit" disabled={submit.isPending}>
              {submit.isPending ? "Sending…" : submit.isError ? "Retry sending" : "Send feedback"}
            </button>
            {submit.isError && (
              <button
                type="button"
                onClick={() => {
                  setAttempt(undefined);
                  submit.reset();
                }}
              >
                Edit as a new submission
              </button>
            )}
          </div>
        </form>
      )}
    </section>
  );
}

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useOptionalWorkspace, useWorkspace } from "../app/workspace-gate";
import { checkHostedResponse } from "../app/hosted-session-state";
import { previewCache } from "../shared/preview-cache";
import { EvidenceFilePicker } from "../shared/evidence-file-picker";
import { FileDownload } from "../shared/file-download";
import { formatUploadResponseError, validateUploadFile } from "../shared/upload-validation";
import { readResult } from "./reads";
import type { InspectionReport } from "./inspection-review";

type FileRecord = InspectionReport["areas"][number]["observations"][number]["files"][number];
const previewable = /^image\/(jpeg|png|gif|webp|avif)$/i;
const heicImage = /^image\/(heic|heif)(-sequence)?$/i;
const anyImage = /^image\//i;
const playableAudio = /^audio\/(mpeg|mp4|aac|wav|ogg|webm)$/i;
const playableVideo = /^video\/(mp4|quicktime|webm)$/i;

export function InspectionPhoto({ file, print = false }: { file: FileRecord; print?: boolean }) {
  const workspace = useOptionalWorkspace();
  const cache = workspace?.scope.previews ?? previewCache;
  const [shown, setShown] = useState(print);
  const [fetched, setFetched] = useState<{ fileId: string; url: string } | null>(null);
  const [failed, setFailed] = useState<{ fileId: string; message: string } | null>(null);
  const [attemptCount, setAttemptCount] = useState(0);
  const isImage = previewable.test(file.mediaType);
  const isAudio = playableAudio.test(file.mediaType);
  const isVideo = playableVideo.test(file.mediaType);
  const errorMessage = failed && failed.fileId === file.id ? failed.message : "";
  const fetchedUrl = fetched && fetched.fileId === file.id ? fetched.url : "";
  const cachedUrl = shown && file.available && isImage ? (cache.get(file.id) ?? "") : "";
  const url = cachedUrl || fetchedUrl;

  useEffect(() => {
    if (!shown || !file.available || !isImage || cachedUrl || errorMessage || cache.isDisposed()) {
      return;
    }
    const controller = new AbortController();
    void (async () => {
      try {
        const response = await fetch(`/api/files/${file.id}/content`, {
          cache: "no-store",
          signal: controller.signal,
        });
        await checkHostedResponse(response);
        if (!response.ok) {
          if (!controller.signal.aborted && !cache.isDisposed()) {
            setFailed({
              fileId: file.id,
              message:
                response.status === 503
                  ? "Evidence temporarily unavailable — retry later."
                  : "Photo preview unavailable.",
            });
          }
          return;
        }
        const blob = await response.blob();
        if (!previewable.test(blob.type)) {
          if (!controller.signal.aborted && !cache.isDisposed()) {
            setFailed({ fileId: file.id, message: "Photo preview unavailable." });
          }
          return;
        }
        if (!controller.signal.aborted && !cache.isDisposed()) {
          const objectUrl = cache.put(file.id, blob);
          if (objectUrl) {
            setFetched({ fileId: file.id, url: objectUrl });
            setFailed(null);
          }
        }
      } catch {
        if (!controller.signal.aborted && !cache.isDisposed()) {
          setFailed({
            fileId: file.id,
            message: "Evidence temporarily unavailable — retry later.",
          });
        }
      }
    })();
    const cancel = () => {
      controller.abort();
      setFetched(null);
      setShown(false);
    };
    window.addEventListener("epm-session-paused", cancel);
    return () => {
      window.removeEventListener("epm-session-paused", cancel);
      controller.abort();
    };
  }, [attemptCount, cache, cachedUrl, errorMessage, file.available, file.id, isImage, shown]);

  if (!file.available) return null;
  if (isAudio || isVideo) {
    const mediaSrc = `/api/files/${file.id}/content`;
    return (
      <div className="inspection-photo">
        {!print && (
          <button
            type="button"
            aria-expanded={shown}
            onClick={() => {
              setFailed(null);
              setShown(!shown);
            }}
          >
            {shown ? "Hide media" : isVideo ? "Play video" : "Play audio"}
          </button>
        )}
        {shown &&
          (isVideo ? (
            <video
              controls
              preload="metadata"
              src={mediaSrc}
              onError={() =>
                setFailed({
                  fileId: file.id,
                  message: "Evidence temporarily unavailable — retry later.",
                })
              }
            >
              <track kind="captions" />
            </video>
          ) : (
            <audio
              controls
              preload="metadata"
              src={mediaSrc}
              onError={() =>
                setFailed({
                  fileId: file.id,
                  message: "Evidence temporarily unavailable — retry later.",
                })
              }
            >
              <track kind="captions" />
            </audio>
          ))}
        {shown && errorMessage && <p role="status">{errorMessage}</p>}
      </div>
    );
  }
  if (!isImage) {
    if (!anyImage.test(file.mediaType)) return null;
    const isHeic = heicImage.test(file.mediaType);
    return (
      <div className="inspection-photo inspection-photo--fallback">
        <p className="field-hint">
          {isHeic
            ? "HEIC photo — browser preview unavailable"
            : "Image photo — browser preview unavailable"}
        </p>
        {!print && (
          <FileDownload fileId={file.id} name={file.originalName}>
            Open or download {file.originalName}
          </FileDownload>
        )}
      </div>
    );
  }
  return (
    <div className="inspection-photo">
      {!print && (
        <button
          type="button"
          aria-expanded={shown}
          onClick={() => {
            setFailed(null);
            setShown(!shown);
          }}
        >
          {shown ? "Hide photo" : "Preview photo"}
        </button>
      )}
      {shown && url && (
        <img
          src={url}
          alt={file.originalName}
          onError={() => {
            cache.delete(file.id);
            setFetched(null);
            setFailed({ fileId: file.id, message: "Photo preview unavailable." });
          }}
        />
      )}
      {shown && !url && !errorMessage && <span role="status">Loading photo…</span>}
      {shown && errorMessage && (
        <p role="status">
          {errorMessage}{" "}
          <button
            type="button"
            onClick={() => {
              setFailed(null);
              setAttemptCount((count) => count + 1);
            }}
          >
            Retry
          </button>
        </p>
      )}
    </div>
  );
}

type Attempt = { key: string; name: string; hash: string; revision: number };
async function fingerprint(file: File) {
  return Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer())),
    (byte) => byte.toString(16).padStart(2, "0"),
  ).join("");
}

export function InlineInspectionEvidence({
  report,
  observationId,
}: {
  report: InspectionReport;
  observationId: string;
}) {
  const { scope } = useWorkspace();
  const client = useQueryClient();
  const storageKey = `inspection-evidence:${scope.workspaceId}:${observationId}`;
  const [pending, setPending] = useState<Attempt | null>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(storageKey) ?? "null") as Attempt | null;
    } catch {
      return null;
    }
  });
  const remainingFiles = useRef<File[]>([]);
  const [canContinueBatch, setCanContinueBatch] = useState(false);
  const remainingKey = `${storageKey}:remaining`;
  const [unattempted, setUnattempted] = useState<string[]>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(remainingKey) ?? "[]") as string[];
    } catch {
      return [];
    }
  });
  const [retryOriginal, setRetryOriginal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<{ name: string; message: string }[]>([]);
  const picker = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const revision = useRef(report.revision);

  function saveAttempt(attempt: Attempt | null) {
    if (attempt) sessionStorage.setItem(storageKey, JSON.stringify(attempt));
    else sessionStorage.removeItem(storageKey);
    setPending(attempt);
  }

  async function refresh() {
    const next = readResult(
      await api.GET("/api/condition-reports/{report_id}", {
        params: { path: { report_id: report.id } },
      }),
    );
    revision.current = next.revision;
    client.setQueryData(scope.key("inspection-record", report.id), next);
    void client.invalidateQueries({ queryKey: scope.key("inspection-readiness", report.id) });
  }

  function recordRemaining(files: File[]) {
    remainingFiles.current = files;
    setCanContinueBatch(files.length > 0);
    const names = files.map((file) => file.name);
    if (names.length) sessionStorage.setItem(remainingKey, JSON.stringify(names));
    else sessionStorage.removeItem(remainingKey);
    setUnattempted(names);
  }

  async function upload(files: File[], afterRetry: File[] = []) {
    setRetryOriginal(false);
    setBusy(true);
    let expectedRevision = Math.max(report.revision, revision.current);
    let unconfirmed = pending;
    const next: typeof results = [];
    try {
      for (const [index, file] of files.entries()) {
        if (!pending || remainingFiles.current.length || files.length > 1)
          recordRemaining([...files.slice(index + 1), ...afterRetry]);
        const validationError = validateUploadFile(file);
        if (validationError) {
          next.push({ name: file.name, message: validationError });
          continue;
        }
        const hash = await fingerprint(file);
        if (unconfirmed && (unconfirmed.name !== file.name || unconfirmed.hash !== hash)) {
          next.push({
            name: file.name,
            message: "Reselect the original file to retry an unconfirmed attachment.",
          });
          break;
        }
        const attempt = unconfirmed ?? {
          key: crypto.randomUUID(),
          name: file.name,
          hash,
          revision: expectedRevision,
        };
        saveAttempt(attempt);
        unconfirmed = attempt;
        const purpose = file.type.startsWith("image/") ? "condition_photo" : "supporting_document";
        const body = new FormData();
        body.set("file", file);
        body.set("purpose", purpose);
        body.set("expected_revision", String(attempt.revision));
        body.set("idempotency_key", attempt.key);
        const answer = await api.POST("/api/condition-observations/{observation_id}/evidence", {
          params: { path: { observation_id: observationId } },
          body: {
            file: "",
            purpose,
            expected_revision: attempt.revision,
            idempotency_key: attempt.key,
          },
          bodySerializer: () => body,
        });
        if (answer.response.status < 500) {
          saveAttempt(null);
          unconfirmed = null;
        }
        if (!answer.data) {
          if (answer.response.status === 409) await refresh();
          const retryAfter = answer.response.headers.get("Retry-After");
          next.push({
            name: file.name,
            message: unconfirmed
              ? answer.response.status === 503
                ? "Evidence storage is temporarily unavailable — retry later."
                : "Submission needs checking."
              : formatUploadResponseError(answer.response.status, answer.error, retryAfter),
          });
          if (unconfirmed || answer.response.status === 409) break;
          continue;
        }
        expectedRevision = answer.data.revision;
        revision.current = expectedRevision;
        next.push({ name: file.name, message: "Attached." });
        setResults((previous) => [
          ...previous.filter((item) => item.name !== file.name),
          next[next.length - 1],
        ]);
      }
      await refresh();
    } catch {
      next.push({
        name: unconfirmed?.name ?? "Evidence",
        message: unconfirmed ? "Submission needs checking." : "Attachment could not be completed.",
      });
    } finally {
      setResults((previous) => [
        ...previous.filter((result) => !next.some((item) => item.name === result.name)),
        ...next,
      ]);
      setBusy(false);
      if (picker.current) picker.current.value = "";
      if (camera.current) camera.current.value = "";
    }
  }

  async function check() {
    if (!pending) return;
    setBusy(true);
    try {
      const outcome = await api.GET("/api/inspection-commands/by-key/{key}", {
        params: { path: { key: pending.key } },
      });
      if (outcome.data) {
        const name = pending.name;
        await refresh();
        saveAttempt(null);
        setResults((previous) => [
          ...previous.filter((item) => item.name !== name),
          { name, message: "Attached." },
        ]);
      } else {
        setRetryOriginal(outcome.response.status === 404);
        setResults([
          {
            name: pending.name,
            message:
              outcome.response.status === 404
                ? "No committed attachment found. Reselect the same file to retry."
                : "The original result is unavailable. Try checking again.",
          },
        ]);
      }
    } catch {
      setResults([
        { name: pending.name, message: "The original result is unavailable. Try checking again." },
      ]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="inspection-upload">
      <summary>Add photos or documents</summary>
      <EvidenceFilePicker
        fileLabel="Evidence files"
        cameraLabel="Take a photo"
        multiple
        fileInputRef={picker}
        cameraInputRef={camera}
        disabled={busy || Boolean(pending && !retryOriginal)}
        onFiles={(files) => {
          if (files.length) void upload(files, pending ? remainingFiles.current : []);
        }}
      />
      {pending && (
        <button type="button" disabled={busy} onClick={() => void check()}>
          Check original attachment
        </button>
      )}
      {!pending && !busy && canContinueBatch && (
        <button type="button" onClick={() => void upload(remainingFiles.current)}>
          Continue remaining attachments
        </button>
      )}
      <div role="status">
        {unattempted.map((name, index) => (
          <p key={`${name}-${index}`}>
            {name} · Not attempted
            {!canContinueBatch && ". Select this file again to attach it."}
          </p>
        ))}
        {busy && <p>Saving evidence…</p>}
        {pending && !busy && !retryOriginal && (
          <p>Check the submission for {pending.name} before retrying.</p>
        )}
        {results.map((result, index) => (
          <p key={index}>
            {result.name} · {result.message}
          </p>
        ))}
      </div>
    </details>
  );
}

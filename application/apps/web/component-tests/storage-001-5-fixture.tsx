import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { admitHostedSession } from "../src/app/hosted-session-state";
import { FileDownload } from "../src/shared/file-download";
import { previewCache } from "../src/shared/preview-cache";
import { formatUploadResponseError, validateUploadFile } from "../src/shared/upload-validation";
import { EvidenceItem } from "../src/workflows/evidence-item";

const meta = document.createElement("meta");
meta.name = "epm-deployment";
meta.content = "hosted_managed";
document.head.appendChild(meta);
admitHostedSession("test-csrf");

function Fixture() {
  const [uploadMsg, setUploadMsg] = useState("");
  const [cacheInfo, setCacheInfo] = useState("");

  return (
    <main>
      <h1>STORAGE-001.5 Evidence UI</h1>
      <section aria-label="Evidence states">
        <EvidenceItem name="pending-photo.jpg" integrityState="verification_pending">
          <FileDownload fileId="file-503" name="pending-photo.jpg">
            Download pending photo
          </FileDownload>
        </EvidenceItem>
        <EvidenceItem name="missing-lease.pdf" state="missing">
          <span>Missing file</span>
        </EvidenceItem>
        <EvidenceItem name="corrupt-video.mp4" state="quarantined">
          <FileDownload fileId="file-409" name="corrupt-video.mp4">
            Download quarantined video
          </FileDownload>
        </EvidenceItem>
      </section>

      <section aria-label="Upload validation">
        <button
          type="button"
          onClick={() =>
            setUploadMsg(
              validateUploadFile({ name: "archive.zip", type: "application/zip", size: 1024 }) ??
                "ok",
            )
          }
        >
          Check zip
        </button>
        <button
          type="button"
          onClick={() =>
            setUploadMsg(
              validateUploadFile({ name: "clip.mp4", type: "video/mp4", size: 100_000_000 }) ??
                "ok",
            )
          }
        >
          Check 100MB video
        </button>
        <button
          type="button"
          onClick={() =>
            setUploadMsg(
              validateUploadFile({ name: "clip.mp4", type: "video/mp4", size: 100_000_001 }) ??
                "ok",
            )
          }
        >
          Check 100MB+1 video
        </button>
        <button
          type="button"
          onClick={() =>
            setUploadMsg(formatUploadResponseError(429, { code: "file_rate_limited" }, "45"))
          }
        >
          Check 429
        </button>
        <p data-testid="upload-msg">{uploadMsg}</p>
      </section>

      <section aria-label="Preview cache">
        <button
          type="button"
          onClick={() => {
            const first = previewCache.put("img-1", new Blob(["abc"], { type: "image/png" }));
            const second = previewCache.get("img-1");
            setCacheInfo(
              `same=${String(first === second)} size=${previewCache.size()} bytes=${previewCache.bytes()}`,
            );
          }}
        >
          Populate preview cache
        </button>
        <button
          type="button"
          onClick={() => {
            window.dispatchEvent(new Event("epm-session-paused"));
            setCacheInfo(`afterPauseSize=${previewCache.size()} bytes=${previewCache.bytes()}`);
          }}
        >
          Pause session
        </button>
        <p data-testid="cache-info">{cacheInfo}</p>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Fixture />
  </StrictMode>,
);

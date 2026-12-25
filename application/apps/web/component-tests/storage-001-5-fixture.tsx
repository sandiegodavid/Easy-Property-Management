import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { workflows } from "@epm/contracts/workflows";
import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom";
import { AdminWorkspace } from "../src/admin/AdminWorkspace";
import { admitHostedSession } from "../src/app/hosted-session-state";
import { HostedSettings } from "../src/app/hosted-settings";
import { WorkspaceGate } from "../src/app/workspace-gate";
import { FileDownload } from "../src/shared/file-download";
import { previewCache } from "../src/shared/preview-cache";
import { formatUploadResponseError, validateUploadFile } from "../src/shared/upload-validation";
import { CommandLoader } from "../src/workflows/command";
import { EvidenceItem } from "../src/workflows/evidence-item";
import { InspectionPhoto } from "../src/workflows/inspection-evidence";
import { MoneyEvidence } from "../src/workflows/money-records";
import { WorkJournal } from "../src/workflows/work-journal";
import { EvidenceLinks } from "../src/workflows/work-records";

const params = new URLSearchParams(window.location.search);
const mode = params.get("mode") ?? "core";

const meta = document.createElement("meta");
meta.name = "epm-deployment";
meta.content = "hosted_managed";
document.head.appendChild(meta);
admitHostedSession("test-csrf");

function CoreFixture() {
  const [uploadMsg, setUploadMsg] = useState("");
  const [cacheInfo, setCacheInfo] = useState("");

  return (
    <main>
      <h1>STORAGE-001.5 Evidence UI</h1>
      <section aria-label="Evidence states">
        <EvidenceItem
          name="pending-photo.jpg"
          state="available"
          integrityState="verification_pending"
        >
          <FileDownload fileId="file-503" name="pending-photo.jpg">
            Download pending photo
          </FileDownload>
        </EvidenceItem>
        <EvidenceItem
          name="missing-lease.pdf"
          state="missing"
          integrityState="verification_pending"
        >
          <span>Missing file</span>
        </EvidenceItem>
        <EvidenceItem
          name="corrupt-video.mp4"
          state="quarantined"
          integrityState="verification_pending"
        >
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
            setUploadMsg(
              validateUploadFile({ name: "voice.webm", type: "audio/webm", size: 50_000_000 }) ??
                "ok",
            )
          }
        >
          Check 50MB audio/webm
        </button>
        <button
          type="button"
          onClick={() =>
            setUploadMsg(
              validateUploadFile({ name: "voice.webm", type: "audio/webm", size: 50_000_001 }) ??
                "ok",
            )
          }
        >
          Check 50MB+1 audio/webm
        </button>
        <button
          type="button"
          onClick={() =>
            setUploadMsg(
              validateUploadFile({ name: "movie.webm", type: "video/webm", size: 100_000_000 }) ??
                "ok",
            )
          }
        >
          Check 100MB video/webm
        </button>
        <button
          type="button"
          onClick={() =>
            setUploadMsg(
              validateUploadFile({ name: "movie.webm", type: "video/webm", size: 100_000_001 }) ??
                "ok",
            )
          }
        >
          Check 100MB+1 video/webm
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

function SettingsFixture() {
  return (
    <main>
      <MemoryRouter>
        <HostedSettings />
      </MemoryRouter>
    </main>
  );
}

function UploadFormFixture() {
  const definition = workflows.find((item) => item.formKey === "file.upload")!;
  const [router] = useState(() =>
    createMemoryRouter(
      [
        {
          path: "/maintenance",
          element: (
            <CommandLoader
              definition={definition}
              revision={1}
              showParentLink={false}
              initial={{
                entityType: "owner_concern",
                entityId: "00000000-0000-4000-8000-000000000099",
                purpose: "supporting_document",
              }}
            />
          ),
        },
      ],
      {
        initialEntries: [
          "/maintenance?workflow=file.upload&entityType=owner_concern&entityId=00000000-0000-4000-8000-000000000099",
        ],
      },
    ),
  );
  return (
    <WorkspaceGate>
      <RouterProvider router={router} />
    </WorkspaceGate>
  );
}

function AdminFixture() {
  return (
    <AdminWorkspace
      session={{
        expiresAt: Date.now() + 3_600_000,
        csrfToken: "admin-csrf",
      }}
    />
  );
}

const SHARED_PHOTO_FILE = {
  id: "00000000-0000-4000-8000-000000000123",
  originalName: "kitchen.jpg",
  mediaType: "image/jpeg",
  sizeBytes: 128,
  contentSha256: "a".repeat(64),
  storageProvider: "r2" as const,
  storageState: "available" as const,
  integrityCheckState: "verified" as const,
  available: true,
  verifiedAt: "2026-12-21T00:00:00Z",
  createdAt: "2026-12-21T00:00:00Z",
  links: [],
};

function PreviewScopeFixture() {
  const [epochKey, setEpochKey] = useState(0);
  return (
    <main>
      <button type="button" onClick={() => setEpochKey((k) => k + 1)}>
        Replace workspace scope
      </button>
      <div key={epochKey}>
        <WorkspaceGate>
          <InspectionPhoto file={SHARED_PHOTO_FILE} />
        </WorkspaceGate>
      </div>
    </main>
  );
}

function DecodeFailureFixture() {
  return (
    <main>
      <InspectionPhoto file={SHARED_PHOTO_FILE} />
    </main>
  );
}

function RecordScreensFixture() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const moneyItems = [
    {
      linkId: "ml-1",
      fileId: "mf-1",
      originalName: "money-pending.pdf",
      storageState: "available",
      integrityCheckState: "verification_pending",
      available: true,
      archivedAt: null,
    },
    {
      linkId: "ml-2",
      fileId: "mf-2",
      originalName: "money-missing.pdf",
      storageState: "missing",
      integrityCheckState: "verification_pending",
      available: false,
      archivedAt: null,
    },
    {
      linkId: "ml-3",
      fileId: "mf-3",
      originalName: "money-quarantined.pdf",
      storageState: "quarantined",
      integrityCheckState: "verification_pending",
      available: false,
      archivedAt: null,
    },
    {
      linkId: "ml-4",
      fileId: "mf-4",
      originalName: "money-archived-quarantined.pdf",
      storageState: "quarantined",
      integrityCheckState: "verification_pending",
      available: false,
      archivedAt: "2026-12-21T00:00:00Z",
      archiveReason: "Replaced",
    },
  ];
  const issueItems = [
    {
      id: "wl-1",
      fileId: "wf-1",
      originalName: "issue-pending.jpg",
      storageState: "available",
      integrityCheckState: "verification_pending",
      available: true,
      archivedAt: null,
    },
    {
      id: "wl-2",
      fileId: "wf-2",
      originalName: "issue-missing.jpg",
      storageState: "missing",
      integrityCheckState: "verification_pending",
      available: false,
      archivedAt: null,
    },
    {
      id: "wl-3",
      fileId: "wf-3",
      originalName: "issue-quarantined.jpg",
      storageState: "quarantined",
      integrityCheckState: "verification_pending",
      available: false,
      archivedAt: null,
    },
  ];
  const router = createMemoryRouter([
    {
      path: "*",
      element: (
        <WorkspaceGate>
          <main>
            <section aria-label="Money active evidence">
              <MoneyEvidence value={moneyItems} />
            </section>
            <section aria-label="Money archived evidence">
              <MoneyEvidence value={moneyItems} history />
            </section>
            <section aria-label="Maintenance issue evidence">
              <EvidenceLinks items={issueItems} issueId="issue-1" />
            </section>
            <section aria-label="Maintenance work journal">
              <WorkJournal id="issue-1" />
            </section>
          </main>
        </WorkspaceGate>
      ),
    },
  ]);
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}

function App() {
  if (mode === "settings") return <SettingsFixture />;
  if (mode === "upload-form") return <UploadFormFixture />;
  if (mode === "admin") return <AdminFixture />;
  if (mode === "preview-scope") return <PreviewScopeFixture />;
  if (mode === "decode-failure") return <DecodeFailureFixture />;
  if (mode === "record-screens") return <RecordScreensFixture />;
  return <CoreFixture />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

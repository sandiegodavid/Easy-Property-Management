import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { ReadableFacts } from "./readable-facts";
import { readResult } from "./reads";
import { FileDownload } from "../shared/file-download";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { workflowUrl } from "./command";

export function LeaseDocuments({
  leaseId,
  entityId,
  entityType,
  files,
}: {
  leaseId: string;
  entityId: string;
  entityType: "lease" | "lease_termination_case";
  files: components["schemas"]["LeaseFileResponse"][];
}) {
  const { scope } = useWorkspace();
  const title = entityType === "lease" ? "Lease documents" : "Termination documents";
  return (
    <section aria-label={title}>
      <div className="lease-detail-section-heading">
        <h3>{title}</h3>
        {scope.canWrite && (
          <Link
            className="button-link"
            to={`${workflowUrl("file.upload")}&${new URLSearchParams({ leaseId, entityType, entityId })}`}
          >
            {entityType === "lease" ? "Attach lease document" : "Attach termination document"}
          </Link>
        )}
      </div>
      {!files.length && <p>No current {title.toLowerCase()}.</p>}
      <ul>
        {files.map((file) => (
          <li key={file.linkId}>
            <strong>{file.originalName}</strong>
            <p>
              {file.purpose.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase())}
            </p>
            {file.available ? (
              <FileDownload fileId={file.id} name={file.originalName}>
                Download {file.originalName}
              </FileDownload>
            ) : (
              <p>Content unavailable; opening disabled.</p>
            )}
            {scope.canWrite && (
              <Link
                to={`/money?workflow=file.link.archive&target=${encodeURIComponent(file.linkId)}&leaseId=${encodeURIComponent(leaseId)}`}
              >
                Archive evidence association
              </Link>
            )}
            <LeaseDocumentDetails id={file.id} name={file.originalName} entityId={entityId} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function LeaseDocumentDetails({
  id,
  name,
  entityId,
}: {
  id: string;
  name: string;
  entityId: string;
}) {
  const { scope } = useWorkspace();
  const [open, setOpen] = useState(false);
  const file = useQuery({
    queryKey: scope.key("lease-document-details", id),
    enabled: open,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/files/{file_id}", {
          signal,
          params: { path: { file_id: id } },
        }),
      ),
  });
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Metadata and history: {name}</summary>
      {open && file.isPending && <p role="status">Loading document details…</p>}
      {file.isError && (
        <p role="alert">
          Document details are unavailable.{" "}
          <button type="button" onClick={() => void file.refetch()}>
            Retry document details
          </button>
        </p>
      )}
      {file.data && (
        <>
          <ReadableFacts value={file.data} fields={["mediaType", "createdAt", "verifiedAt"]} />
          {file.data.links
            .filter((link) => link.entityId === entityId)
            .map((link) => (
              <ReadableFacts
                key={link.id}
                value={link}
                fields={["purpose", "createdAt", "archivedAt", "archiveReason"]}
              />
            ))}
        </>
      )}
    </details>
  );
}

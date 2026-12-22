import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatHomeTime } from "../shared/home-time";
import { normalizeApiError } from "../shared/mutations";
import { workflowUrl } from "./command";
import { FileDownload } from "../shared/file-download";
import { EvidenceItem } from "./evidence-item";
import { label } from "./fields";
import { readResult } from "./reads";

export function ConcernFiles({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const files = useQuery({
    queryKey: scope.key("concern-files", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/files/owner-concerns/{concern_id}", {
          signal,
          params: { path: { concern_id: id } },
        }),
      ),
    retry: false,
  });

  const [historyOpen, setHistoryOpen] = useState(false);
  const [offset, setOffset] = useState(0);
  const history = useQuery({
    queryKey: scope.key("concern-files-history", id, offset),
    enabled: historyOpen,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/files/owner-concerns/{concern_id}", {
          signal,
          params: { path: { concern_id: id }, query: { history: true, offset } },
        }),
      ),
    retry: false,
  });

  return (
    <section className="record-detail-block" aria-label="Concern attachments">
      <div className="record-detail-heading">
        <h3>Attachments</h3>
        {scope.canWrite && (
          <Link
            className="button-link"
            to={`${workflowUrl("file.upload")}&entityType=owner_concern&entityId=${id}`}
          >
            Attach file
          </Link>
        )}
      </div>
      {files.isPending && <p role="status">Loading attachments…</p>}
      {files.isError && (
        <p role="alert">
          Attachments are unavailable.{" "}
          <button type="button" onClick={() => void files.refetch()}>
            Retry attachments
          </button>
        </p>
      )}
      {files.isSuccess && !files.data.length && <p>No files attached.</p>}
      {files.data?.map((file) => (
        <EvidenceItem
          key={file.id}
          name={file.originalName}
          state={file.storageState === "available" ? undefined : file.storageState}
          integrityState={file.integrityCheckState}
        >
          <span>Attached {formatHomeTime(file.createdAt)}</span>
          <Link to={`/money?file=${file.fileId}`}>View file details</Link>
          {scope.canWrite && (
            <Link to={`/maintenance?workflow=file.link.archive&target=${file.id}&concernId=${id}`}>
              Remove attachment from concern
            </Link>
          )}
          {file.storageState === "available" && (
            <FileDownload fileId={file.fileId} name={file.originalName}>
              Download {file.originalName}
            </FileDownload>
          )}
        </EvidenceItem>
      ))}
      <details onToggle={(event) => setHistoryOpen(event.currentTarget.open)}>
        <summary>Attachment history</summary>
        {historyOpen && history.isPending && <p role="status">Loading attachment history…</p>}
        {history.isError && (
          <p role="alert">
            Attachment history is unavailable.{" "}
            <button type="button" onClick={() => void history.refetch()}>
              Retry history
            </button>
          </p>
        )}
        {history.data?.length === 0 && (
          <p>{offset ? "No older removals." : "No attachments removed."}</p>
        )}
        {history.data?.map((file) => (
          <div className="record-detail-row" key={file.id}>
            <Link to={`/money?file=${file.fileId}`}>{file.originalName}</Link>
            <p>
              {file.archivedAt && `Removed ${formatHomeTime(file.archivedAt)}`} · Attached{" "}
              {formatHomeTime(file.createdAt)}
            </p>
            <p>{file.archiveReason}</p>
          </div>
        ))}
        {(offset > 0 || history.data?.length === 20) && (
          <nav aria-label="Attachment history pages">
            {offset > 0 && (
              <button type="button" onClick={() => setOffset(offset - 20)}>
                Newer removals
              </button>
            )}
            <span> Page {offset / 20 + 1} </span>
            {history.data?.length === 20 && (
              <button type="button" onClick={() => setOffset(offset + 20)}>
                Older removals
              </button>
            )}
          </nav>
        )}
      </details>
    </section>
  );
}

export function LinkConcernConversation({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState("");
  const [linked, setLinked] = useState(false);
  const searchInput = useRef<HTMLInputElement>(null);
  const openButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);

  const choices = useInfiniteQuery({
    queryKey: scope.key("concern-conversation-choices", id, query),
    enabled: open && scope.canWrite && query === search.trim(),
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/owner-concerns/{concern_id}/conversation-choices", {
          signal,
          params: { path: { concern_id: id }, query: { q: query, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
    retry: false,
  });
  const matching =
    query === search.trim() ? (choices.data?.pages.flatMap((page) => page.items) ?? []) : [];
  const selectedChoice = matching.find((item) => item.id === selected);
  const mutation = useMutation({
    mutationFn: async (item: { id: string; subject: string }) => {
      const result = await api
        .PUT("/api/owner-concerns/{concern_id}/conversations/{communication_id}", {
          params: { path: { concern_id: id, communication_id: item.id } },
        })
        .catch(() => {
          throw new Error("Couldn’t confirm the link. Select Link conversation to check it again.");
        });
      if (!result.response.ok)
        throw new Error(normalizeApiError(result.response.status, result.error).message);
      return item;
    },
    onSuccess: (item) => {
      setLinked(true);
      setOpen(false);
      setSelected("");
      void client.invalidateQueries({ queryKey: scope.key("work-record", "concern", id) });
      void client.invalidateQueries({
        queryKey: scope.key("work-record", "communication", item.id),
      });
      void client.invalidateQueries({ queryKey: scope.key("work-directory", "communication") });
      void client.invalidateQueries({ queryKey: scope.key("work-directory", "concern") });
      void client.invalidateQueries({ queryKey: scope.key("concern-conversation-choices", id) });
    },
  });
  useEffect(() => {
    if (open) searchInput.current?.focus();
  }, [open]);
  useEffect(() => {
    if (!open && linked && !mutation.isPending) openButton.current?.focus();
  }, [open, linked, mutation.isPending]);

  if (!scope.canWrite) return null;
  return (
    <>
      <button
        type="button"
        ref={openButton}
        aria-expanded={open}
        onClick={() => {
          mutation.reset();
          setOpen(!open);
        }}
        disabled={mutation.isPending}
      >
        Link existing conversation
      </button>
      {linked && !open && <p role="status">Conversation linked.</p>}
      {open && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (selectedChoice && !mutation.isPending) mutation.mutate(selectedChoice);
          }}
        >
          <fieldset className="maintenance-create-section" disabled={mutation.isPending}>
            <legend>Existing conversation</legend>
            <label>
              Find conversation by subject
              <input
                ref={searchInput}
                type="search"
                maxLength={240}
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setSelected("");
                  mutation.reset();
                }}
              />
            </label>
            <label>
              Conversation (required)
              <select
                value={selected}
                required
                onChange={(event) => {
                  setSelected(event.target.value);
                  mutation.reset();
                }}
              >
                <option value="">Choose a conversation</option>
                {matching.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.subject} · {label(item.channel.replaceAll("_", " "))} ·{" "}
                    {formatHomeTime(item.occurredAtUtc)}
                  </option>
                ))}
              </select>
            </label>
            {(choices.isFetching || query !== search.trim()) && (
              <p role="status">Finding conversations…</p>
            )}
            {choices.isError && (
              <p role="alert">
                Conversations are unavailable.{" "}
                <button type="button" onClick={() => void choices.refetch()}>
                  Retry search
                </button>
              </p>
            )}
            {choices.isSuccess && query === search.trim() && !matching.length && (
              <p>No matching recorded conversations for this property.</p>
            )}
            {choices.hasNextPage && (
              <button
                type="button"
                disabled={choices.isFetchingNextPage}
                onClick={() => void choices.fetchNextPage()}
              >
                More conversations
              </button>
            )}
            {mutation.error && <p role="alert">{mutation.error.message}</p>}
            <div className="lease-detail-actions">
              <button type="submit" disabled={!selectedChoice}>
                {mutation.isPending ? "Linking conversation…" : "Link conversation"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  setSelected("");
                  openButton.current?.focus();
                }}
              >
                Cancel
              </button>
            </div>
          </fieldset>
        </form>
      )}
    </>
  );
}

export function UnlinkConcernConversation({
  id,
  communicationId,
  linkId,
  onUnlinked,
}: {
  id: string;
  communicationId: string;
  linkId: string;
  onUnlinked: () => void;
}) {
  const { scope } = useWorkspace();
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const failure = useRef<HTMLParagraphElement>(null);
  const mutation = useMutation({
    mutationFn: async () => {
      const response = await api.POST(
        "/api/owner-concerns/{concern_id}/conversations/{communication_id}/unlink",
        {
          params: { path: { concern_id: id, communication_id: communicationId } },
          body: { linkId, reason: reason.trim() },
        },
      );
      if (!response.response.ok)
        throw new Error(normalizeApiError(response.response.status, response.error).message);
    },
    onSuccess: async () => {
      onUnlinked();
      await Promise.all([
        client.invalidateQueries({ queryKey: scope.key("concern-linked-conversations", id) }),
        client.invalidateQueries({ queryKey: scope.key("work-record", "concern", id) }),
        client.invalidateQueries({
          queryKey: scope.key("work-record", "communication", communicationId),
        }),
        client.invalidateQueries({ queryKey: scope.key("work-directory", "concern") }),
        client.invalidateQueries({ queryKey: scope.key("work-directory", "communication") }),
        client.invalidateQueries({ queryKey: scope.key("concern-conversation-choices", id) }),
        client.invalidateQueries({ queryKey: scope.key("workflow-history", "owner_concern", id) }),
      ]);
    },
  });
  useEffect(() => {
    if (mutation.error) failure.current?.focus();
  }, [mutation.error]);
  if (!scope.canWrite) return null;
  return (
    <details>
      <summary>Unlink conversation</summary>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (reason.trim() && !mutation.isPending) mutation.mutate();
        }}
      >
        <p>The conversation stays in Conversations.</p>
        <label>
          Reason for unlinking (required)
          <textarea
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            maxLength={1000}
            required
            disabled={mutation.isPending}
          />
        </label>
        {mutation.error && (
          <p role="alert" ref={failure} tabIndex={-1}>
            {mutation.error.message} Retry with the same reason to check or finish unlinking.
          </p>
        )}
        <button type="submit" disabled={!reason.trim() || mutation.isPending}>
          Unlink from concern
        </button>
      </form>
    </details>
  );
}

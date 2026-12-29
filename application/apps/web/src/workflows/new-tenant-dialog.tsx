import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { dispatchWorkflow, record, scalar, workflows } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { mutation, MutationFailure } from "../shared/mutations";
import { partyNames } from "../shared/party-names";
import { RecoveryController, type Recovery } from "../shared/recovery";
import { clean } from "./fields";
import { TenantCreateFields } from "./identity";
import { officialIdProblem } from "./official-id-fields";
import { readResult } from "./reads";
import { tenantNameWarning } from "./tenant-create";

const definition = workflows.find((item) => item.formKey === "tenant.create")!;
const initial = { partyKind: "individual", officialIds: [{ issuingCountry: "US" }] };

function payload(values: Record<string, unknown>) {
  return { ...record(clean(definition.schema, values)), expectedRevision: 0 };
}

export function NewTenantDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (id: string, displayName: string) => void;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const dialog = useRef<HTMLDialogElement>(null);
  const busyRef = useRef(false);
  const duplicateCandidatesRef = useRef<string[]>([]);
  const [controller] = useState(
    () =>
      new RecoveryController(
        scope,
        crypto.randomUUID(),
        {
          formKey: definition.formKey,
          schemaVersion: 1,
          sourceKind: null,
          sourceId: null,
          baseSourceRevision: null,
        },
        payload(initial),
      ),
  );
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot);
  const [values, setValues] = useState<Record<string, unknown>>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [duplicateWarning, setDuplicateWarning] = useState<string>();
  const unknown = state.command === "outcome_unknown";
  const committed = state.command === "committed";

  useEffect(() => {
    const node = dialog.current;
    if (node && !node.open) node.showModal();
    controller.activate();
    const timer = setInterval(() => void controller.renewEditing().catch(() => undefined), 60_000);
    return () => {
      clearInterval(timer);
      controller.dispose();
      if (node?.open) node.close();
    };
  }, [controller]);

  function dispatchTenant(saved: Recovery, headers?: Record<string, string>) {
    duplicateCandidatesRef.current = [];
    return mutation<unknown>(async () => {
      const response = await dispatchWorkflow(
        definition.formKey,
        "",
        "",
        { ...saved.payload, idempotencyKey: saved.attemptKey },
        headers,
      );
      const candidates = record(record(response.error).detail).candidatePartyIds;
      if (Array.isArray(candidates)) {
        duplicateCandidatesRef.current = candidates.filter(
          (entry): entry is string => typeof entry === "string",
        );
      }
      return response;
    });
  }

  async function selectSavedTenant() {
    const receiptId = controller.getSnapshot().record?.receipt?.receiptId;
    if (!receiptId) throw new Error("The saved tenant result is unavailable.");
    const result = readResult(
      await api.GET("/api/tenants/operations/{operation_id}", {
        params: { path: { operation_id: receiptId } },
      }),
    );
    if (!("displayName" in result)) throw new Error("The saved tenant result is unavailable.");
    queryClient.setQueryData(scope.key("lease-picker-tenant", result.id), result.displayName);
    void queryClient.invalidateQueries({ queryKey: scope.key("lease-picker-search") });
    dialog.current?.close();
    onCreated(result.id, result.displayName);
  }

  async function act(action: () => Promise<void>) {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await action();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not complete the tenant form.");
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  async function checkSubmission(retry: boolean) {
    try {
      await controller.reconcile();
    } catch (cause) {
      if (
        !retry ||
        !(cause instanceof MutationFailure) ||
        cause.problem.code !== "operator_conflict" ||
        cause.message !== "The owning command outcome is still unknown."
      )
        throw cause;
      await controller.replay(dispatchTenant);
    }
    await selectSavedTenant();
  }

  function close() {
    void act(async () => {
      if (!unknown && !committed && controller.getSnapshot().record) await controller.discard();
      dialog.current?.close();
      onClose();
    });
  }

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    event.stopPropagation();
    if (unknown || committed) return;
    void act(async () => {
      if (!scalar(values.displayName, "").trim()) throw new Error("Enter a display name.");
      const idProblem = officialIdProblem(values.officialIds);
      if (idProblem) throw new Error(idProblem);
      const warning = await tenantNameWarning(values);
      setDuplicateWarning(warning);
      if (warning) return;
      controller.edit(payload(values));
      try {
        await controller.submit(dispatchTenant);
      } catch (cause) {
        const candidates = duplicateCandidatesRef.current;
        if (cause instanceof MutationFailure && cause.status === 409 && candidates.length > 0) {
          const names = await partyNames(candidates).catch(() => new Map<string, string>());
          const summary = candidates
            .map((candidateId) => names.get(candidateId) ?? candidateId)
            .join(", ");
          setDuplicateWarning(
            `An existing contact matches these details (${summary}). Review existing contacts or confirm below that this is a new identity.`,
          );
          return;
        }
        throw cause;
      }
      await selectSavedTenant();
    });
  }

  return createPortal(
    <dialog
      ref={dialog}
      className="ui-dialog new-tenant-dialog"
      aria-labelledby="new-tenant-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!busyRef.current) close();
      }}
    >
      <div className="new-tenant-dialog-header">
        <h2 id="new-tenant-dialog-title">New tenant</h2>
        <button
          type="button"
          className="new-tenant-dialog-close"
          aria-label="Close new tenant dialog"
          disabled={busy}
          onClick={close}
        >
          Close
        </button>
      </div>
      <form onSubmit={submit} onChange={(event) => event.stopPropagation()}>
        <TenantCreateFields
          schema={definition.schema}
          values={values}
          onChange={setValues}
          disabled={busy || unknown || committed}
          duplicateWarning={duplicateWarning}
        />
        {unknown && (
          <p role="status">
            Check whether the tenant was saved before trying again. You can also check the
            submission from Unfinished forms.
          </p>
        )}
        {error && !unknown && <p role="alert">{error}</p>}
        {unknown && error && state.error !== error && <p role="alert">{error}</p>}
        <div className="ui-actions new-tenant-dialog-actions">
          {state.editAuthority === "required" && (
            <button
              type="button"
              disabled={busy || !scope.canWrite}
              onClick={() => void act(() => controller.claimEditing(false))}
            >
              Continue editing
            </button>
          )}
          {unknown ? (
            <>
              <button
                type="button"
                disabled={busy || !scope.canWrite}
                onClick={() => void act(() => checkSubmission(false))}
              >
                Check submission
              </button>
              {state.record?.status === "outcome_unknown" && (
                <button
                  type="button"
                  disabled={busy || !scope.canWrite}
                  onClick={() => void act(() => checkSubmission(true))}
                >
                  Retry original attempt
                </button>
              )}
            </>
          ) : committed ? (
            <button type="button" disabled={busy} onClick={() => void act(selectSavedTenant)}>
              Select saved tenant
            </button>
          ) : (
            <button type="submit" disabled={busy || !scope.canWrite}>
              {busy ? "Creating tenant…" : "Create tenant"}
            </button>
          )}
          <button type="button" disabled={busy} onClick={close}>
            {unknown || committed ? "Close" : "Cancel"}
          </button>
        </div>
      </form>
    </dialog>,
    document.body,
  );
}

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record, scalar, workflows } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { TenantCreateFields } from "./identity";
import { officialIdProblem } from "./official-id-fields";
import { readResult } from "./reads";

const tenantCreateDefinition = workflows.find((item) => item.formKey === "tenant.create");

export function NewTenantDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (id: string, displayName: string) => void;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [values, setValues] = useState<Record<string, unknown>>({
    partyKind: "individual",
    officialIds: [{ issuingCountry: "US" }],
  });
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string>();
  const [duplicateWarning, setDuplicateWarning] = useState<string>();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  if (!open || !tenantCreateDefinition) return null;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    event.stopPropagation();
    setError(undefined);
    const displayName = scalar(values.displayName, "").trim();
    if (!displayName) {
      setError("Enter a display name.");
      return;
    }
    const idProblem = officialIdProblem(values.officialIds);
    if (idProblem) {
      setError(idProblem);
      return;
    }
    setSubmitting(true);
    try {
      if (values.confirmedNewParty !== true) {
        const matches = readResult(
          await api.GET("/api/parties/selection", {
            params: { query: { search: displayName, limit: 5 } },
          }),
        );
        const exact = matches.items.find(
          (item) => item.displayName.trim().toLowerCase() === displayName.toLowerCase(),
        );
        if (exact) {
          const message = `An existing contact named "${exact.displayName}" already exists. Confirm below if you want to create a separate tenant.`;
          setDuplicateWarning(message);
          setError(message);
          return;
        }
        setDuplicateWarning(undefined);
      }

      const rawContacts = Array.isArray(values.contacts) ? values.contacts.map(record) : [];
      const contacts: components["schemas"]["ContactRequest"][] = rawContacts
        .filter((item) => scalar(item.value, "").trim())
        .map((item) => ({
          methodKind: scalar(
            item.methodKind,
            "email",
          ) as components["schemas"]["ContactRequest"]["methodKind"],
          value: scalar(item.value, "").trim(),
          ...(scalar(item.label, "").trim() ? { label: scalar(item.label, "").trim() } : {}),
        }));

      const rawOfficialIds = Array.isArray(values.officialIds)
        ? values.officialIds.map(record)
        : [];
      const officialIds: components["schemas"]["OfficialIdRequest"][] = rawOfficialIds.map(
        (item) => ({
          documentType: scalar(
            item.documentType,
          ) as components["schemas"]["OfficialIdRequest"]["documentType"],
          issuingCountry: scalar(item.issuingCountry, "").trim().toUpperCase(),
          lastFour: scalar(item.lastFour, "").trim(),
          ...(scalar(item.issuingRegion, "").trim()
            ? { issuingRegion: scalar(item.issuingRegion, "").trim().toUpperCase() }
            : {}),
          ...(scalar(item.expiresOn, "").trim()
            ? { expiresOn: scalar(item.expiresOn, "").trim() }
            : {}),
        }),
      );

      const created = readResult(
        await api.POST("/api/tenants", {
          body: {
            idempotencyKey,
            expectedRevision: 0,
            displayName,
            partyKind: values.partyKind === "organization" ? "organization" : "individual",
            contacts,
            officialIds,
            notes: scalar(values.notes, "").trim() || null,
            doNotContact: values.doNotContact === true,
            confirmedNewParty: values.confirmedNewParty === true,
          },
        }),
      );

      void queryClient.invalidateQueries({ queryKey: scope.key("lease-picker-search") });
      void queryClient.invalidateQueries({
        queryKey: scope.key("lease-picker-tenant", created.id),
      });
      setValues({ partyKind: "individual", officialIds: [{ issuingCountry: "US" }] });
      setIdempotencyKey(crypto.randomUUID());
      setDuplicateWarning(undefined);
      setError(undefined);
      onCreated(created.id, created.displayName);
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not create tenant.");
    } finally {
      setSubmitting(false);
    }
  }

  return createPortal(
    <dialog
      ref={dialogRef}
      className="ui-dialog new-tenant-dialog"
      aria-labelledby="new-tenant-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!submitting) onClose();
      }}
    >
      <div className="new-tenant-dialog-header">
        <h2 id="new-tenant-dialog-title">New tenant</h2>
        <button type="button" disabled={submitting} onClick={onClose}>
          Cancel
        </button>
      </div>
      <form
        onSubmit={(event) => void handleSubmit(event)}
        onChange={(event) => event.stopPropagation()}
        onReset={(event) => event.stopPropagation()}
      >
        <TenantCreateFields
          schema={tenantCreateDefinition.schema}
          values={values}
          onChange={setValues}
          disabled={submitting}
          duplicateWarning={duplicateWarning}
        />
        {error && <p role="alert">{error}</p>}
        <div className="ui-actions new-tenant-dialog-actions">
          <button type="submit" disabled={submitting}>
            {submitting ? "Creating tenant…" : "Create tenant"}
          </button>
          <button type="button" disabled={submitting} onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>,
    document.body,
  );
}

import { useEffect, useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { formatDate } from "../shared/presentation";
import type { Choices } from "./fields";
import { cents } from "./money-presentation";
import { readResult } from "./reads";
import { dollarCents } from "./receipt-fields";

const PAYMENT_METHODS = [
  { value: "cash", label: "Cash" },
  { value: "check", label: "Check" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "automatic_bank_payment", label: "Automatic bank payment" },
  { value: "online_payment", label: "Online payment" },
  { value: "other", label: "Other" },
] as const;

function DollarMinorInput({
  id,
  name,
  labelText,
  valueMinor,
  required,
  disabled,
  onChangeMinor,
}: {
  id: string;
  name: string;
  labelText: string;
  valueMinor: unknown;
  required?: boolean;
  disabled: boolean;
  onChangeMinor: (nextMinor: number | undefined) => void;
}) {
  const numericMinor =
    typeof valueMinor === "number" && Number.isFinite(valueMinor) ? valueMinor : undefined;
  const formatted = numericMinor !== undefined ? cents(numericMinor) : "";
  const [text, setText] = useState(formatted);
  const [prevFormatted, setPrevFormatted] = useState(formatted);
  if (formatted !== prevFormatted) {
    setPrevFormatted(formatted);
    if (dollarCents(text) !== numericMinor) setText(formatted);
  }
  return (
    <div className="workflow-field">
      <label htmlFor={id}>
        {labelText}
        {required ? " (required)" : ""}
      </label>
      <input
        id={id}
        name={name}
        type="text"
        inputMode="decimal"
        required={required}
        disabled={disabled}
        placeholder="0.00"
        value={text}
        onChange={(event) => {
          const next = event.target.value;
          setText(next);
          onChangeMinor(dollarCents(next));
        }}
      />
    </div>
  );
}

export function OwnerRentReportFields({
  values,
  creating,
  disabled,
  onChange,
}: {
  values: Record<string, unknown>;
  creating: boolean;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const id = useId();
  const leaseId = scalar(values.leaseId, "");
  const ownerPartyId = scalar(values.ownerPartyId, "");
  const paymentMethodKind = scalar(values.paymentMethodKind, "");

  const leasesQuery = useQuery({
    queryKey: scope.key("owner-report-form-leases"),
    enabled: creating,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/directory", {
          signal,
          params: { query: { limit: 50 } },
        }),
      ),
  });

  const selectedLeaseQuery = useQuery({
    queryKey: scope.key("owner-report-form-lease", leaseId),
    enabled: creating && !!leaseId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });

  const ownersQuery = useQuery({
    queryKey: scope.key("owner-report-form-owners"),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/owners", {
          signal,
          params: { query: { archiveState: "all", relationshipScope: "all", limit: 50 } },
        }),
      ),
  });

  const selectedOwnerQuery = useQuery({
    queryKey: scope.key("owner-report-form-owner", ownerPartyId),
    enabled: !!ownerPartyId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: ownerPartyId } },
        }),
      ),
  });

  const leaseItems = leasesQuery.data?.items ?? [];
  const hasSelectedLeaseInList = !leaseId || leaseItems.some((item) => item.id === leaseId);

  const ownerItems = ownersQuery.data?.items ?? [];
  const hasSelectedOwnerInList =
    !ownerPartyId || ownerItems.some((item) => item.partyId === ownerPartyId);

  function setNullableText(key: string, nextValue: string) {
    if (nextValue === "") {
      if (creating) {
        const next = { ...values };
        delete next[key];
        onChange(next);
      } else {
        onChange({ ...values, [key]: null });
      }
      return;
    }
    onChange({ ...values, [key]: nextValue });
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Owner rent report details">
        <div className="tidy-form-grid tidy-form-grid--two-col">
          {creating && (
            <div className="workflow-field">
              <label htmlFor={`${id}-lease`}>Lease (required)</label>
              <select
                id={`${id}-lease`}
                name="leaseId"
                required
                disabled={disabled}
                value={leaseId}
                onChange={(event) => {
                  const nextLeaseId = event.target.value;
                  const next: Record<string, unknown> = {
                    ...values,
                    leaseId: nextLeaseId || undefined,
                  };
                  if (nextLeaseId !== leaseId) delete next.ownerPartyId;
                  onChange(next);
                }}
              >
                <option value="">
                  {leasesQuery.isPending ? "Loading leases…" : "Choose a lease"}
                </option>
                {!hasSelectedLeaseInList && leaseId && (
                  <option value={leaseId}>
                    {selectedLeaseQuery.data
                      ? `${formatDate(selectedLeaseQuery.data.contractStartsOn)} – ${
                          selectedLeaseQuery.data.contractEndsOn
                            ? formatDate(
                                leaseLastCoveredOn(selectedLeaseQuery.data.contractEndsOn)!,
                              )
                            : "Month-to-month"
                        } · ${leaseStatusLabel(selectedLeaseQuery.data.status)}`
                      : "Selected lease"}
                  </option>
                )}
                {leaseItems.map((lease) => (
                  <option key={lease.id} value={lease.id}>
                    {lease.propertyName}
                    {lease.rentalName && lease.rentalName !== lease.propertyName
                      ? ` · ${lease.rentalName}`
                      : ""}{" "}
                    ({formatDate(lease.contractStartsOn)} –{" "}
                    {lease.contractEndsOn
                      ? formatDate(leaseLastCoveredOn(lease.contractEndsOn)!)
                      : "Month-to-month"}
                    ) · {leaseStatusLabel(lease.status)}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="workflow-field">
            <label htmlFor={`${id}-owner`}>Owner{creating ? " (required)" : ""}</label>
            <select
              id={`${id}-owner`}
              name="ownerPartyId"
              required={creating}
              disabled={disabled}
              value={ownerPartyId}
              onChange={(event) =>
                onChange({ ...values, ownerPartyId: event.target.value || undefined })
              }
            >
              <option value="">
                {ownersQuery.isPending ? "Loading owners…" : "Choose an owner"}
              </option>
              {!hasSelectedOwnerInList && ownerPartyId && (
                <option value={ownerPartyId}>
                  {selectedOwnerQuery.data
                    ? `${selectedOwnerQuery.data.displayName}${selectedOwnerQuery.data.archivedAt ? " · Archived" : ""}`
                    : "Selected owner"}
                </option>
              )}
              {ownerItems.map((owner) => (
                <option key={owner.partyId} value={owner.partyId}>
                  {owner.displayName}
                  {owner.archived ? " · Archived" : ""}
                </option>
              ))}
            </select>
          </div>

          <div className="workflow-field">
            <label htmlFor={`${id}-received-on`}>Received on{creating ? " (required)" : ""}</label>
            <input
              id={`${id}-received-on`}
              name="receivedOn"
              type="date"
              required={creating}
              disabled={disabled}
              value={scalar(values.receivedOn)}
              onChange={(event) =>
                onChange({ ...values, receivedOn: event.target.value || undefined })
              }
            />
          </div>

          <DollarMinorInput
            id={`${id}-amount`}
            name="amountMinor"
            labelText="Amount (USD)"
            valueMinor={values.amountMinor}
            required={creating}
            disabled={disabled}
            onChangeMinor={(nextMinor) => onChange({ ...values, amountMinor: nextMinor })}
          />

          <div className="workflow-field">
            <label htmlFor={`${id}-method`}>Payment method{creating ? " (required)" : ""}</label>
            <select
              id={`${id}-method`}
              name="paymentMethodKind"
              required={creating}
              disabled={disabled}
              value={paymentMethodKind}
              onChange={(event) => {
                const nextMethod = event.target.value || undefined;
                const next: Record<string, unknown> = { ...values, paymentMethodKind: nextMethod };
                if (nextMethod !== "other") {
                  if (creating) delete next.otherPaymentMethodNote;
                  else if (values.otherPaymentMethodNote) next.otherPaymentMethodNote = null;
                }
                onChange(next);
              }}
            >
              <option value="">Choose…</option>
              {PAYMENT_METHODS.map((method) => (
                <option key={method.value} value={method.value}>
                  {method.label}
                </option>
              ))}
            </select>
          </div>

          <div className="workflow-field">
            <label htmlFor={`${id}-method-label`}>Payment method details</label>
            <input
              id={`${id}-method-label`}
              name="paymentMethodLabel"
              type="text"
              maxLength={100}
              disabled={disabled}
              value={scalar(values.paymentMethodLabel)}
              onChange={(event) => setNullableText("paymentMethodLabel", event.target.value)}
            />
          </div>

          <div className="workflow-field">
            <label htmlFor={`${id}-masked-ref`}>Masked reference</label>
            <input
              id={`${id}-masked-ref`}
              name="maskedReference"
              type="text"
              maxLength={100}
              disabled={disabled}
              value={scalar(values.maskedReference)}
              onChange={(event) => setNullableText("maskedReference", event.target.value)}
            />
          </div>

          {paymentMethodKind === "other" && (
            <div className="workflow-field">
              <label htmlFor={`${id}-other-note`}>Other payment method note</label>
              <input
                id={`${id}-other-note`}
                name="otherPaymentMethodNote"
                type="text"
                maxLength={200}
                disabled={disabled}
                value={scalar(values.otherPaymentMethodNote)}
                onChange={(event) => setNullableText("otherPaymentMethodNote", event.target.value)}
              />
            </div>
          )}

          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-source-note`}>Source note</label>
            <textarea
              id={`${id}-source-note`}
              name="sourceNote"
              rows={3}
              maxLength={4000}
              disabled={disabled}
              value={scalar(values.sourceNote)}
              onChange={(event) => setNullableText("sourceNote", event.target.value)}
            />
          </div>
        </div>
      </section>
    </div>
  );
}

export function OwnerRentReportVerifyFields({
  values,
  mode,
  choices,
  disabled,
  onChange,
}: {
  values: Record<string, unknown>;
  mode: "existing" | "create";
  choices: Choices;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const id = useId();
  const allocations =
    Array.isArray(values.allocations) && values.allocations.length > 0
      ? values.allocations.map(record)
      : [{}];
  const expectationChoices = choices.expectationId ?? [];
  const existingReceiptChoices = choices.existingReceiptId ?? [];
  const replacesReceiptChoices = choices.replacesReceiptId ?? [];
  const replacesReceiptId = scalar(values.replacesReceiptId, "");

  useEffect(() => {
    if (
      mode === "create" &&
      (!Array.isArray(values.allocations) || values.allocations.length === 0)
    ) {
      onChange({ ...values, allocations: [{}] });
    }
  }, [mode, values, onChange]);

  function updateAllocation(index: number, patch: Record<string, unknown>) {
    const next = allocations.map((row, rowIndex) =>
      rowIndex === index ? { ...row, ...patch } : row,
    );
    onChange({ ...values, allocations: next });
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Owner rent report verification">
        <div className="tidy-form-grid tidy-form-grid--two-col">
          {mode === "existing" ? (
            <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
              <label htmlFor={`${id}-existing-receipt`}>Existing receipt (required)</label>
              <select
                id={`${id}-existing-receipt`}
                name="existingReceiptId"
                required
                disabled={disabled}
                value={scalar(values.existingReceiptId)}
                onChange={(event) =>
                  onChange({ ...values, existingReceiptId: event.target.value || undefined })
                }
              >
                <option value="">Choose a matching receipt…</option>
                {existingReceiptChoices.map((choice) => (
                  <option key={choice.id} value={choice.id}>
                    {choice.label}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <>
              <fieldset style={{ gridColumn: "1 / -1" }}>
                <legend>Rent allocations</legend>
                {allocations.map((row, index) => (
                  <div key={index} className="tidy-form-grid tidy-form-grid--two-col">
                    <div className="workflow-field">
                      <label htmlFor={`${id}-exp-${index}`}>Rent period (required)</label>
                      <select
                        id={`${id}-exp-${index}`}
                        name={`allocations.${index}.expectationId`}
                        required
                        disabled={disabled}
                        value={scalar(row.expectationId)}
                        onChange={(event) =>
                          updateAllocation(index, {
                            expectationId: event.target.value || undefined,
                          })
                        }
                      >
                        <option value="">Choose a rent period…</option>
                        {expectationChoices.map((choice) => (
                          <option key={choice.id} value={choice.id}>
                            {choice.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <DollarMinorInput
                      id={`${id}-amt-${index}`}
                      name={`allocations.${index}.amountMinor`}
                      labelText="Amount (USD)"
                      valueMinor={row.amountMinor}
                      required
                      disabled={disabled}
                      onChangeMinor={(nextMinor) =>
                        updateAllocation(index, { amountMinor: nextMinor })
                      }
                    />
                    {allocations.length > 1 && (
                      <div className="form-actions" style={{ gridColumn: "1 / -1" }}>
                        <button
                          type="button"
                          disabled={disabled}
                          onClick={() =>
                            onChange({
                              ...values,
                              allocations: allocations.filter((_, rowIndex) => rowIndex !== index),
                            })
                          }
                        >
                          Remove allocation
                        </button>
                      </div>
                    )}
                  </div>
                ))}
                <div className="form-actions">
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onChange({ ...values, allocations: [...allocations, {}] })}
                  >
                    Add allocation
                  </button>
                </div>
              </fieldset>

              {(replacesReceiptChoices.length > 0 || !!replacesReceiptId) && (
                <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
                  <label htmlFor={`${id}-replaces-receipt`}>Replaces voided receipt</label>
                  <select
                    id={`${id}-replaces-receipt`}
                    name="replacesReceiptId"
                    disabled={disabled}
                    value={replacesReceiptId}
                    onChange={(event) => {
                      const next = { ...values };
                      if (event.target.value) next.replacesReceiptId = event.target.value;
                      else delete next.replacesReceiptId;
                      onChange(next);
                    }}
                  >
                    <option value="">None</option>
                    {replacesReceiptId &&
                      !replacesReceiptChoices.some((choice) => choice.id === replacesReceiptId) && (
                        <option value={replacesReceiptId}>Prior verified receipt</option>
                      )}
                    {replacesReceiptChoices.map((choice) => (
                      <option key={choice.id} value={choice.id}>
                        {choice.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </>
          )}

          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-review-note`}>Review note (required)</label>
            <textarea
              id={`${id}-review-note`}
              name="reviewNote"
              required
              rows={3}
              maxLength={1000}
              disabled={disabled}
              value={scalar(values.reviewNote)}
              onChange={(event) => onChange({ ...values, reviewNote: event.target.value })}
            />
          </div>

          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label>
              <input
                type="checkbox"
                disabled={disabled}
                checked={values.confirmed === true}
                onChange={(event) => onChange({ ...values, confirmed: event.target.checked })}
              />{" "}
              I confirm this action
            </label>
          </div>
        </div>
      </section>
    </div>
  );
}

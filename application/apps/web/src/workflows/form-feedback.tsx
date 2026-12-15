import { useEffect, useRef } from "react";
import { fieldSchema, record, validateRequest, type RequestSchema } from "@epm/contracts/workflows";
import { label } from "./fields";

export function fieldName(path: string): string {
  const names: Record<string, string> = {
    propertyId: "Property",
    spaceId: "Rental unit",
    baseRentMinor: "Rent amount",
    agreedSecurityDepositMinor: "Security deposit amount",
    contractEndsOn: "Last covered day",
    partyId: "Person or business",
    tenantPartyId: "Tenant",
    ownerId: "Owner",
    ownerPartyId: "Owner",
    providerPartyId: "Provider",
    categoryId: "Category",
    payeeName: "Merchant / payee name",
    payerPartyId: "Payer",
    paidByPartyId: "Paid by",
    leaseId: "Lease",
    expectationId: "Rent period",
    reportedAtUtc: "Reported time (include time-zone offset)",
    body: "Message / notes",
    officialIds: "Official ID",
    official_ids: "Official ID",
    documentType: "Document type",
    document_type: "Document type",
    lastFour: "Last 4 characters",
    last_four: "Last 4 characters",
    issuingCountry: "Issuing country",
    issuing_country: "Issuing country",
  };
  const parts = path.split(".");
  return parts
    .filter((part, index) => {
      if (index === 0 && part === "Request") return false;
      if (index === 1 && parts[0] === "Request" && part === "body") return false;
      return true;
    })
    .map((part) =>
      /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(part)
        ? "Participant"
        : /^\d+$/.test(part)
          ? `Item ${Number(part) + 1}`
          : (names[part] ?? label(part.replaceAll("_", " "))),
    )
    .join(" · ");
}

function formatMissingLabel(labelText: string): string {
  const separatorIndex = labelText.lastIndexOf(" · ");
  if (separatorIndex === -1) return labelText.toLowerCase();
  const prefix = labelText.slice(0, separatorIndex);
  const leaf = labelText.slice(separatorIndex + 3).toLowerCase();
  return `${prefix}: ${leaf}`;
}

export function validateForm(schema: RequestSchema, value: unknown, name = "Your form"): void {
  const shape = fieldSchema(schema);
  if (shape.type === "array" && Array.isArray(value)) {
    validateRequest({ ...shape, items: undefined }, value, name);
    const errors: string[] = [];
    value.forEach((item, index) => {
      try {
        validateForm(shape.items ?? {}, item, `${name} ${index + 1}`);
      } catch (cause) {
        errors.push(
          cause instanceof Error ? cause.message : `Check ${name.toLowerCase()} ${index + 1}.`,
        );
      }
    });
    if (errors.length) throw new Error(errors.join("\n"));
    return;
  }
  if (shape.type !== "object" || value === null) return validateRequest(schema, value, name);
  const values = record(value);
  const errors: string[] = [];
  for (const [key, child] of Object.entries(shape.properties ?? {})) {
    const unwrapWrapper = name === "Your form" && key === "party";
    const childName = unwrapWrapper
      ? "Your form"
      : name === "Your form"
        ? fieldName(key)
        : `${name} · ${fieldName(key)}`;
    const childShape = fieldSchema(child);
    if (
      values[key] === undefined ||
      (childShape.type === "boolean" &&
        (key === "confirmed" || key === "operatorConfirmed") &&
        values[key] !== true)
    ) {
      if (key === "expectedCategoryRevision" && values.categoryId === undefined) continue;
      if (shape.required?.includes(key)) {
        errors.push(
          childShape.type === "boolean"
            ? key === "confirmed" || key === "operatorConfirmed"
              ? "Check the confirmation box before continuing."
              : `Check ${formatMissingLabel(childName)} before continuing.`
            : `Choose or enter ${formatMissingLabel(childName)}.`,
        );
      }
    } else {
      try {
        validateForm(child, values[key], childName);
      } catch (cause) {
        errors.push(
          cause instanceof Error ? cause.message : `Check ${fieldName(key).toLowerCase()}.`,
        );
      }
    }
  }
  if (errors.length) throw new Error(errors.join("\n"));
  validateRequest(schema, value, name);
}

export function FormFeedback({
  message,
  focusKey = 0,
  title = "Please review your form",
}: {
  message?: string;
  focusKey?: number;
  title?: string;
}) {
  const summary = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (message) {
      summary.current?.focus();
      summary.current?.scrollIntoView({ block: "center" });
    }
  }, [message, focusKey]);
  if (!message) return null;
  return (
    <div ref={summary} role="alert" tabIndex={-1} className="form-feedback">
      <strong>{title}</strong>
      <ul>
        {message.split("\n").map((item, index) => (
          <li key={index}>
            {item.replace(/\b(?:Request\.)?([a-z]+(?:[A-Z][a-z]+)+)\b/g, (key) => fieldName(key))}
          </li>
        ))}
      </ul>
    </div>
  );
}

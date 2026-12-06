import { record, scalar } from "@epm/contracts/workflows";
import { officialIdLabels } from "../shared/official-identification";

export function officialIdProblem(value: unknown, required = true): string | undefined {
  const items = Array.isArray(value) ? value : [];
  if (required && items.length === 0) return "Add at least one official ID.";
  for (const entry of items) {
    const item = record(entry);
    const documentType = scalar(item.documentType, "").trim();
    const lastFour = scalar(item.lastFour, "").trim();
    const issuingCountry = scalar(item.issuingCountry, "").trim();
    if (!documentType) return "Choose an ID type for each official ID.";
    if (!/^[A-Za-z0-9]{4}$/.test(lastFour))
      return "Enter the last four letters or digits for each official ID.";
    if (!/^[A-Z]{2}$/.test(issuingCountry))
      return "Enter a two-letter issuing country code (for example, US) for each official ID.";
  }
  return undefined;
}

export function OfficialIdFields({
  value,
  onChange,
  disabled,
  documentTypes,
  allowsFullNumber,
  required = false,
}: {
  value: unknown;
  onChange: (value: unknown) => void;
  disabled: boolean;
  documentTypes: (string | number)[];
  allowsFullNumber: boolean;
  required?: boolean;
}) {
  const items: unknown[] = Array.isArray(value) ? value : [];
  return (
    <fieldset disabled={disabled}>
      <legend className="workflow-array-heading">
        <span>{required ? "Official IDs (at least 1 required)" : "Official IDs"}</span>
        <button
          type="button"
          className="workflow-array-add"
          disabled={items.length >= 10}
          onClick={() => onChange([...items, { issuingCountry: "US" }])}
        >
          Add official ID
        </button>
      </legend>
      <p className="field-hint">
        {allowsFullNumber
          ? "Optional full ID number is hidden by default. Do not upload document scans."
          : "Enter only the last four letters or digits. Do not enter full document numbers or upload scans."}
      </p>
      {items.map((value, index) => {
        const item = record(value);
        const updateFields = (patch: Record<string, unknown>) =>
          onChange(
            items.map((old, position) => (position === index ? { ...item, ...patch } : old)),
          );
        const update = (key: string, next: string | null) => updateFields({ [key]: next });
        return (
          <fieldset key={index}>
            <legend className="workflow-array-heading">
              <span>Official ID {index + 1}</span>
              <button
                type="button"
                className="workflow-array-remove"
                disabled={required && items.length <= 1}
                onClick={() => onChange(items.filter((_, position) => position !== index))}
              >
                Remove
              </button>
            </legend>
            <div className="tidy-form-grid">
              <label>
                ID type (required)
                <select
                  required
                  value={scalar(item.documentType, "")}
                  onChange={(event) => update("documentType", event.target.value)}
                >
                  <option value="">Choose…</option>
                  {documentTypes.map((type) => (
                    <option key={type} value={type}>
                      {officialIdLabels[String(type)] ?? type}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Last four letters or digits (required)
                <input
                  required
                  value={scalar(item.lastFour, "")}
                  maxLength={4}
                  readOnly={!!item.documentNumber}
                  autoComplete="off"
                  onChange={(event) => update("lastFour", event.target.value)}
                />
              </label>
              {allowsFullNumber && (
                <label>
                  Full ID number (optional)
                  <input
                    type="password"
                    value={scalar(item.documentNumber, "")}
                    maxLength={80}
                    autoComplete="off"
                    onChange={(event) => {
                      const number = event.target.value;
                      updateFields({
                        documentNumber: number || null,
                        ...(number
                          ? { lastFour: number.replace(/[^A-Za-z0-9]/g, "").slice(-4) }
                          : {}),
                      });
                    }}
                  />
                </label>
              )}
              <label>
                Issuing country (required)
                <input
                  required
                  value={scalar(item.issuingCountry, "")}
                  maxLength={2}
                  placeholder="US"
                  onChange={(event) => update("issuingCountry", event.target.value.toUpperCase())}
                />
              </label>
              <label>
                Issuing state or region (optional)
                <input
                  value={scalar(item.issuingRegion, "")}
                  maxLength={10}
                  onChange={(event) =>
                    update("issuingRegion", event.target.value.toUpperCase() || null)
                  }
                />
              </label>
              <label>
                Expiration date (optional)
                <input
                  type="date"
                  value={scalar(item.expiresOn, "")}
                  onChange={(event) => update("expiresOn", event.target.value || null)}
                />
              </label>
            </div>
          </fieldset>
        );
      })}
    </fieldset>
  );
}

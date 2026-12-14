import { api } from "@epm/contracts";
import { scalar } from "@epm/contracts/workflows";
import { readResult } from "./reads";

export function tenantLeaseDraftPath(id: string) {
  return `/leasing?${new URLSearchParams({ workflow: "lease.create", tenantPartyId: id })}`;
}

function normalizedName(value: string) {
  return value.trim().replace(/\s+/g, " ").toLowerCase();
}

export function isDuplicateTenantName(candidate: string, entered: string) {
  const existing = normalizedName(candidate);
  const target = normalizedName(entered);
  if (!existing || !target) return false;
  return (
    existing === target || existing.startsWith(`${target} `) || target.startsWith(`${existing} `)
  );
}

export async function tenantNameWarning(values: Record<string, unknown>) {
  const name = scalar(values.displayName, "").trim();
  if (!name || values.confirmedNewParty === true) return undefined;
  const matches = readResult(
    await api.GET("/api/parties/selection", {
      params: { query: { search: name, limit: 10, includeArchived: true } },
    }),
  );
  const match = matches.items.find((item) => isDuplicateTenantName(item.displayName, name));
  return match
    ? `An existing contact named "${match.displayName}" already exists. Confirm below if you want to create a separate tenant.`
    : undefined;
}

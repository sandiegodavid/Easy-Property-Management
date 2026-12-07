import { api } from "@epm/contracts";
import { scalar } from "@epm/contracts/workflows";
import { readResult } from "./reads";

export function tenantLeaseDraftPath(id: string) {
  return `/leasing?${new URLSearchParams({ workflow: "lease.create", tenantPartyId: id })}`;
}

export async function tenantNameWarning(values: Record<string, unknown>) {
  const name = scalar(values.displayName, "").trim();
  if (!name || values.confirmedNewParty === true) return undefined;
  const matches = readResult(
    await api.GET("/api/parties/selection", { params: { query: { search: name, limit: 5 } } }),
  );
  const exact = matches.items.find(
    (item) => item.displayName.trim().toLowerCase() === name.toLowerCase(),
  );
  return exact
    ? `An existing contact named "${exact.displayName}" already exists. Confirm below if you want to create a separate tenant.`
    : undefined;
}

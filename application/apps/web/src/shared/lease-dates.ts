/** Lease boundaries are exclusive; this is the inclusive date shown to operators. */
export function leaseLastCoveredOn(exclusiveEnd: string | null): string | null {
  if (exclusiveEnd === null) return null;
  const date = new Date(`${exclusiveEnd}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() - 1);
  return date.toISOString().slice(0, 10);
}

/** Convert an entered last covered day to the lease's stored end boundary. */
export function leaseExclusiveEnd(lastCoveredOn: string): string | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(lastCoveredOn) || lastCoveredOn === "9999-12-31") return;
  const date = new Date(`${lastCoveredOn}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
}

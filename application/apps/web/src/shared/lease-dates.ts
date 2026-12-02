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

/** Add whole calendar months to a start date to get the exclusive end boundary. */
export function addLeaseMonthsExclusive(startsOn: string, months: number): string | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(startsOn)) return;
  const [year, month, day] = startsOn.split("-").map(Number);
  const targetMonthIndex = month - 1 + months;
  const maxDay = new Date(Date.UTC(year, targetMonthIndex + 1, 0)).getUTCDate();
  const clampedDay = Math.min(day, maxDay);
  return new Date(Date.UTC(year, targetMonthIndex, clampedDay)).toISOString().slice(0, 10);
}

import { formatDate } from "./presentation";

export const leasingStatusLabels: Record<string, string> = {
  available_now: "Available now",
  available_on: "Available later",
  not_available: "Not available",
};

export function availabilityText(status: string, date?: string | null): string {
  if (status === "unknown") return "Not set";
  if (date && status === "available_now") return `Available since ${formatDate(date)}`;
  if (date && status === "available_on") return `Available from ${formatDate(date)}`;
  return leasingStatusLabels[status] ?? "Availability unavailable";
}

export const leaseStatusLabels: Record<string, string> = {
  draft: "Draft",
  executed: "Signed",
  ended: "Ended",
  terminated: "Terminated",
  void: "Voided",
};

export function leaseStatusLabel(value: string): string {
  return (
    leaseStatusLabels[value] ??
    value.replaceAll("_", " ").replace(/^./, (character) => character.toUpperCase())
  );
}

export function hasCurrentLeaseOccupancy(occupancy: {
  sourceKind: string;
  occupancyStatus: string;
}): boolean {
  return occupancy.sourceKind === "lease" && occupancy.occupancyStatus === "occupied";
}

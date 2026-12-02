export const leasingStatusLabels: Record<string, string> = {
  available_now: "Available now",
  available_on: "Available later",
  not_available: "Not available",
};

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

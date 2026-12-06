const PARTICIPANT_ROLE_LABELS: Record<string, string> = {
  primary_tenant: "Primary tenant",
  business_signatory: "Business signatory",
  co_tenant: "Co-tenant",
  guarantor: "Guarantor",
};

const PARTICIPANT_ROLE_ORDER: Record<string, number> = {
  primary_tenant: 0,
  business_signatory: 0,
  co_tenant: 1,
  guarantor: 2,
};

export function participantRoleLabel(role: string) {
  return (
    PARTICIPANT_ROLE_LABELS[role] ??
    role.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase())
  );
}

export function sortLeaseParticipants<
  T extends {
    id?: string | null;
    tenantPartyId?: string | null;
    participantRole?: string | null;
    startsOn?: string | null;
  },
>(participants: readonly T[], names?: Map<string, string>): T[] {
  return [...participants].sort((left, right) => {
    const leftRole = PARTICIPANT_ROLE_ORDER[left.participantRole ?? ""] ?? 3;
    const rightRole = PARTICIPANT_ROLE_ORDER[right.participantRole ?? ""] ?? 3;
    if (leftRole !== rightRole) return leftRole - rightRole;

    const leftName = (left.tenantPartyId ? names?.get(left.tenantPartyId) : undefined) ?? "";
    const rightName = (right.tenantPartyId ? names?.get(right.tenantPartyId) : undefined) ?? "";
    if (leftName !== rightName) {
      if (!leftName) return 1;
      if (!rightName) return -1;
      const byName = leftName.localeCompare(rightName, undefined, { sensitivity: "base" });
      if (byName !== 0) return byName;
    }

    const byStart = (left.startsOn ?? "").localeCompare(right.startsOn ?? "");
    if (byStart !== 0) return byStart;

    return (left.id ?? "").localeCompare(right.id ?? "");
  });
}

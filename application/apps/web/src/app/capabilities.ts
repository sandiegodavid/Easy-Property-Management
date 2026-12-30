import type { components } from "@epm/contracts/generated";
import type { Bootstrap } from "./workspace-scope";
import { useOptionalWorkspace } from "./workspace-gate";

export type CurrentMember = components["schemas"]["CurrentMemberSummary"];
export type MemberRole = CurrentMember["role"];

/** Closed capability vocabulary matching backend `hosted_access.domain.capabilities.Capability`. */
export type MemberCapability =
  | "portfolio.read"
  | "leases.read"
  | "finance.read"
  | "maintenance.read"
  | "inspections.read"
  | "tasks.read"
  | "communications.read"
  | "owners.read"
  | "providers.read"
  | "reports.read"
  | "home.read"
  | "search.read"
  | "audit.read"
  | "files.read"
  | "portfolio.write"
  | "leases.write"
  | "finance.write"
  | "maintenance.write"
  | "inspections.write"
  | "tasks.write"
  | "communications.write"
  | "owners.write"
  | "providers.write"
  | "coverage.write"
  | "files.write"
  | "ai.review"
  | "preferences.self.write"
  | "sessions.self.manage"
  | "profile.self.write"
  | "team.self.leave"
  | "recovery.self.write"
  | "recovery.orphaned.reconcile"
  | "settings.provider_categories.write"
  | "settings.ai_config.write"
  | "settings.integrations.write"
  | "portals.grants.manage"
  | "team.read_summary"
  | "team.read_details"
  | "team.manage_standard"
  | "team.manage_admin"
  | "workspace.primary.transfer"
  | "workspace.primary.accept"
  | "workspace.subscription.manage"
  | "workspace.recovery.restore"
  | "workspace.export.full"
  | "workspace.export.csv"
  | "workspace.erasure.request";

export const ROLE_LABELS: Record<MemberRole, string> = {
  primary: "Primary",
  administrator: "Administrator",
  editor: "Editor",
  reader: "Reader",
};

export function roleLabel(role: string): string {
  if (role in ROLE_LABELS) return ROLE_LABELS[role as MemberRole];
  return role;
}

export function hasMemberCapability(bootstrap: Bootstrap, capability: MemberCapability): boolean {
  const member = bootstrap.currentMember;
  if (!member) return true;
  return member.capabilities.includes(capability);
}

export function isReaderMember(bootstrap: Bootstrap): boolean {
  return bootstrap.currentMember?.role === "reader";
}

export function hasBusinessWriteCapability(bootstrap: Bootstrap): boolean {
  return hasMemberCapability(bootstrap, "portfolio.write");
}

export function requiredCapabilityForWorkflow(formKey: string): MemberCapability {
  if (formKey.startsWith("provider.category.")) return "settings.provider_categories.write";
  if (formKey.startsWith("file.")) return "files.write";
  if (formKey.startsWith("ai.")) return "ai.review";
  if (formKey === "coverage.review") return "coverage.write";
  return "portfolio.write";
}

export function useCurrentMember(): CurrentMember | null {
  const workspace = useOptionalWorkspace();
  return workspace?.bootstrap.currentMember ?? null;
}

export function useCapability(capability: MemberCapability): boolean {
  const workspace = useOptionalWorkspace();
  if (!workspace) return true;
  return hasMemberCapability(workspace.bootstrap, capability);
}

export function useIsReader(): boolean {
  const workspace = useOptionalWorkspace();
  if (!workspace) return false;
  return isReaderMember(workspace.bootstrap);
}

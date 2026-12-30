import type { components } from "@epm/contracts/generated";
import type { Bootstrap } from "./workspace-scope";
import { useOptionalWorkspace } from "./workspace-gate";

export type CurrentMember = components["schemas"]["CurrentMemberSummary"];
export type MemberRole = CurrentMember["role"];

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

export function hasMemberCapability(bootstrap: Bootstrap, capability: string): boolean {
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

export function requiredCapabilityForWorkflow(formKey: string): string {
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

export function useCapability(capability: string): boolean {
  const workspace = useOptionalWorkspace();
  if (!workspace) return true;
  return hasMemberCapability(workspace.bootstrap, capability);
}

export function useIsReader(): boolean {
  const workspace = useOptionalWorkspace();
  if (!workspace) return false;
  return isReaderMember(workspace.bootstrap);
}

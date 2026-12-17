import type { AdminBootstrapResponse } from "./admin-api";

export const LOCAL_ENVIRONMENT_NOTICE =
  "Test environment · No email leaves this machine · Backups stay on this device.";

export function LocalEnvironmentNotice({ local }: { local: boolean }) {
  if (!local) return null;
  return <p className="local-environment-notice">{LOCAL_ENVIRONMENT_NOTICE}</p>;
}

export function formatEnvironmentLabel(environment: "hosted" | "local_docker"): string {
  return environment === "local_docker" ? "Local Docker" : "Hosted";
}

export function formatWorkspaceUrl(
  provisioning: AdminBootstrapResponse["provisioning"] | undefined,
  slug: string,
  fallbackDomain?: string,
): string {
  const scheme = provisioning?.workspaceScheme ?? "https";
  const suffix = provisioning?.workspaceHostSuffix ?? fallbackDomain ?? "stedana.com";
  return `${scheme}://${slug}.${suffix}`;
}

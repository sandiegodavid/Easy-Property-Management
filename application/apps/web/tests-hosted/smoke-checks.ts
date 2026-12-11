import type { Page } from "@playwright/test";
export type Protection = {
  state: string;
  data: {
    status: string;
    state?: string | null;
    last_verified_at: number | null;
    point_age_ms: number | null;
    proof_ref: string | null;
  } | null;
};

export function requireProtection(section: Protection, now: number) {
  const proof = section.data;
  const maxAge = 24 * 60 * 60 * 1000;
  if (
    section.state !== "ready" ||
    proof?.status !== "protected" ||
    !["healthy", "unchanged"].includes(proof.state ?? "") ||
    !proof.proof_ref ||
    !proof.last_verified_at ||
    proof.last_verified_at > now + 60000 ||
    now - proof.last_verified_at >= maxAge ||
    proof.point_age_ms == null ||
    proof.point_age_ms < 0 ||
    proof.point_age_ms >= maxAge
  )
    throw new Error("The live Operator has no current verified backup.");
}
export function ownedDraft(page: Page, tenantName: string, id: string | null) {
  const items = page.getByRole("listitem").filter({ hasText: tenantName });
  return id ? items.filter({ has: page.locator(`a[href$="resume=${id}"]`) }) : items;
}
export function requireCleanup(response: { status(): number; ok(): boolean }) {
  if (!response.ok()) throw new Error(`Cleanup failed (${response.status()})`);
}

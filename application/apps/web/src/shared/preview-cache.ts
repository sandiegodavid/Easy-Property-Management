/**
 * Bounded tab-scoped in-memory LRU cache for decrypted image preview BlobURLs.
 *
 * Implements STORAGE-001 Decision 8:
 * - Max 25 items and 50 MiB total across the current browser tab.
 * - Images/thumbnails only; never persisted across reloads.
 * - Revokes and clears all BlobURLs on logout, session pause/expiry, workspace switch,
 *   or page unload (`pagehide` / `beforeunload`).
 */

const MAX_PREVIEW_ITEMS = 25;
const MAX_PREVIEW_BYTES = 50 * 1024 * 1024;

type CacheEntry = {
  url: string;
  bytes: number;
};

class TabPreviewCache {
  private readonly entries = new Map<string, CacheEntry>();
  private totalBytes = 0;
  private bound = false;

  private ensureListeners(): void {
    if (this.bound || typeof window === "undefined") return;
    this.bound = true;
    const clear = () => this.clear();
    window.addEventListener("epm-session-paused", clear);
    window.addEventListener("epm-workspace-changed", clear);
    window.addEventListener("pagehide", clear);
    window.addEventListener("beforeunload", clear);
  }

  get(fileId: string): string | null {
    this.ensureListeners();
    const existing = this.entries.get(fileId);
    if (!existing) return null;
    // Refresh LRU order.
    this.entries.delete(fileId);
    this.entries.set(fileId, existing);
    return existing.url;
  }

  put(fileId: string, blob: Blob): string {
    this.ensureListeners();
    const existing = this.entries.get(fileId);
    if (existing) {
      this.entries.delete(fileId);
      this.entries.set(fileId, existing);
      return existing.url;
    }
    const url = URL.createObjectURL(blob);
    const bytes = Math.max(0, blob.size);
    if (bytes > MAX_PREVIEW_BYTES) {
      return url;
    }
    this.entries.set(fileId, { url, bytes });
    this.totalBytes += bytes;
    this.evictIfNeeded();
    return url;
  }

  delete(fileId: string): void {
    const existing = this.entries.get(fileId);
    if (!existing) return;
    this.entries.delete(fileId);
    this.totalBytes = Math.max(0, this.totalBytes - existing.bytes);
    URL.revokeObjectURL(existing.url);
  }

  clear(): void {
    for (const entry of this.entries.values()) {
      URL.revokeObjectURL(entry.url);
    }
    this.entries.clear();
    this.totalBytes = 0;
  }

  size(): number {
    return this.entries.size;
  }

  bytes(): number {
    return this.totalBytes;
  }

  private evictIfNeeded(): void {
    while (
      this.entries.size > MAX_PREVIEW_ITEMS ||
      (this.totalBytes > MAX_PREVIEW_BYTES && this.entries.size > 1)
    ) {
      const oldestKey = this.entries.keys().next().value;
      if (oldestKey === undefined) break;
      this.delete(oldestKey);
    }
  }
}

export const previewCache = new TabPreviewCache();
export const PREVIEW_CACHE_LIMITS = {
  maxItems: MAX_PREVIEW_ITEMS,
  maxBytes: MAX_PREVIEW_BYTES,
} as const;

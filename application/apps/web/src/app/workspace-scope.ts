import { QueryClient } from "@tanstack/react-query";
import type { components } from "@epm/contracts/generated";
import { TabPreviewCache } from "../shared/preview-cache";
import { hostedWritesAllowed } from "./hosted-session-state";

export type Bootstrap = components["schemas"]["BootstrapResponse"];

export class BootstrapFailure extends Error {
  constructor(
    public readonly network: boolean,
    public readonly explanation?: string,
  ) {
    super(network ? "Local server connection failed." : "Local server response could not be used.");
  }
}

export function readRetry(failures: number, error: Error) {
  return error instanceof BootstrapFailure && error.network && failures < 1;
}

export function queryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: readRetry, retryDelay: 250, refetchOnWindowFocus: true },
      mutations: { retry: false },
    },
  });
}

// A scope owns query pages/continuations and decrypted preview URLs and is never persisted across workspaces.
export class WorkspaceScope {
  readonly client = queryClient();
  readonly previews = new TabPreviewCache();
  private active = true;
  private listenerTarget: Window | null = null;
  private pause = () => {
    void this.client.cancelQueries();
    this.previews.clear();
  };
  readonly workspaceCanWrite: boolean;
  canWrite: boolean;
  constructor(
    readonly workspaceId: string,
    readonly runtimeEpoch: string,
    workspaceCanWrite: boolean,
    memberCanWrite = true,
  ) {
    this.workspaceCanWrite = workspaceCanWrite;
    this.canWrite = workspaceCanWrite && memberCanWrite;
  }

  syncMemberPermissions(memberCanWrite: boolean) {
    this.canWrite = this.workspaceCanWrite && memberCanWrite;
  }

  key(...parts: readonly unknown[]) {
    return [this.workspaceId, this.runtimeEpoch, ...parts] as const;
  }

  activate() {
    this.active = true;
    this.previews.activate();
    this.listenerTarget = window;
    this.listenerTarget.addEventListener("epm-session-paused", this.pause);
  }

  requireWrite() {
    if (!this.active || !this.canWrite || !hostedWritesAllowed())
      throw new Error("Workspace writes are unavailable.");
  }

  requirePreferenceWrite() {
    if (!this.active || !this.workspaceCanWrite || !hostedWritesAllowed())
      throw new Error("Workspace writes are unavailable.");
  }

  dispose() {
    this.active = false;
    this.listenerTarget?.removeEventListener("epm-session-paused", this.pause);
    this.listenerTarget = null;
    this.previews.dispose();
    void this.client.cancelQueries();
    this.client.clear();
  }
}

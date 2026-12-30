import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useCapability, useCurrentMember } from "./capabilities";
import {
  CSV_EXPORT_SYNC_CHANNEL,
  DEFAULT_DISCLOSURES,
  ExportApiError,
  admitCsvExport,
  beginDownloadChallenge,
  beginGenerateChallenge,
  broadcastExportSync,
  cancelCsvExport,
  deleteCsvExportArtifact,
  downloadCsvExportArtifact,
  fetchExportByRequestKey,
  fetchExportCatalog,
  fetchExportOperation,
  fetchRecentExports,
  requestExportPreview,
  type ExportCatalogResponse,
  type ExportCategoryContract,
  type ExportChallengeResponse,
  type ExportDatasetContract,
  type ExportDisclosureOptionsBody,
  type ExportOperationResponse,
  type ExportPreviewResponse,
} from "./csv-export-api";
import {
  ActiveExportProgressPanel,
  DeleteServerCopyDialog,
  ExportResultInspectionPanel,
  RecentExportsPanel,
  exportStageLabel,
  isDeliverableExportState,
  isPendingExportState,
} from "./csv-export-panels";
import { hostedMode, managedHostedMode } from "./hosted-session-state";
import {
  clearStepUpPending,
  deliverStepUpGrantToOpener,
  markStepUpPending,
  readStepUpHash,
  stepUpChannelName,
  takePendingStepUpPopup,
  type StepUpGrantPayload,
} from "./hosted-step-up";
import { useWorkspace } from "./workspace-gate";

const PROVIDER_OPT_IN_KEYS = [
  "people/provider_references",
  "people/provider_reputation_links",
] as const;

type StepUpDraftState = {
  selectedKeys: string[];
  disclosures: ExportDisclosureOptionsBody;
  sensitiveAcknowledged: boolean;
  requestKey: string | null;
  challenge: ExportChallengeResponse | null;
  expectedSelectionDigest: string | null;
  savedAt: number;
};

type DownloadStepUpDraft = {
  operationId: string;
  challenge: ExportChallengeResponse;
  savedAt: number;
};

type PendingResumeState = {
  formatVersion: string;
  selectedKeys: string[];
  disclosures: ExportDisclosureOptionsBody;
  sensitiveAcknowledged: boolean;
  requestKey: string;
  challenge: ExportChallengeResponse;
  expectedSelectionDigest: string;
};

const DRAFT_TTL_MS = 15 * 60_000;

function draftStorageKey(workspaceId: string): string {
  return `epm:csv-export:draft:${workspaceId}`;
}

function pendingKeyStorageKey(workspaceId: string): string {
  return `epm:csv-export:uncertain-key:${workspaceId}`;
}

function downloadDraftStorageKey(workspaceId: string): string {
  return `epm:csv-export:download-stepup:${workspaceId}`;
}

function createExportRequestKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `csv-${crypto.randomUUID()}`;
  }
  return `csv-${Date.now()}-${Math.random().toString(16).slice(2, 14)}`;
}

function isProviderOptInKey(key: string): boolean {
  return (PROVIDER_OPT_IN_KEYS as readonly string[]).includes(key);
}

function loadSessionDraft(workspaceId: string): StepUpDraftState | null {
  try {
    const raw = sessionStorage.getItem(draftStorageKey(workspaceId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StepUpDraftState>;
    if (
      typeof parsed.savedAt !== "number" ||
      Date.now() - parsed.savedAt > DRAFT_TTL_MS ||
      !Array.isArray(parsed.selectedKeys)
    ) {
      sessionStorage.removeItem(draftStorageKey(workspaceId));
      return null;
    }
    return {
      selectedKeys: parsed.selectedKeys.filter((k): k is string => typeof k === "string"),
      disclosures: {
        includePrivateNotes: Boolean(parsed.disclosures?.includePrivateNotes),
        includeCommunicationContent: Boolean(parsed.disclosures?.includeCommunicationContent),
        includeUnsentDrafts: Boolean(parsed.disclosures?.includeUnsentDrafts),
        includeProviderReferences: Boolean(parsed.disclosures?.includeProviderReferences),
      },
      sensitiveAcknowledged: Boolean(parsed.sensitiveAcknowledged),
      requestKey: typeof parsed.requestKey === "string" ? parsed.requestKey : null,
      challenge: parsed.challenge ?? null,
      expectedSelectionDigest:
        typeof parsed.expectedSelectionDigest === "string" ? parsed.expectedSelectionDigest : null,
      savedAt: parsed.savedAt,
    };
  } catch {
    return null;
  }
}

function saveSessionDraft(workspaceId: string, state: StepUpDraftState): void {
  try {
    sessionStorage.setItem(draftStorageKey(workspaceId), JSON.stringify(state));
  } catch {
    // Session storage may be unavailable; in-memory state stays intact.
  }
}

function clearSessionDraft(workspaceId: string): void {
  try {
    sessionStorage.removeItem(draftStorageKey(workspaceId));
  } catch {
    // Ignore storage errors.
  }
}

function saveUncertainSubmissionKey(workspaceId: string, key: string): void {
  try {
    sessionStorage.setItem(
      pendingKeyStorageKey(workspaceId),
      JSON.stringify({ key, savedAt: Date.now() }),
    );
  } catch {
    // Ignore storage errors.
  }
}

function loadUncertainSubmissionKey(workspaceId: string): string | null {
  try {
    const raw = sessionStorage.getItem(pendingKeyStorageKey(workspaceId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { key?: unknown; savedAt?: unknown };
    if (
      typeof parsed.key !== "string" ||
      typeof parsed.savedAt !== "number" ||
      Date.now() - parsed.savedAt > DRAFT_TTL_MS
    ) {
      sessionStorage.removeItem(pendingKeyStorageKey(workspaceId));
      return null;
    }
    return parsed.key;
  } catch {
    return null;
  }
}

function clearUncertainSubmissionKey(workspaceId: string): void {
  try {
    sessionStorage.removeItem(pendingKeyStorageKey(workspaceId));
  } catch {
    // Ignore storage errors.
  }
}

function saveDownloadStepUpDraft(workspaceId: string, draft: DownloadStepUpDraft): void {
  try {
    sessionStorage.setItem(downloadDraftStorageKey(workspaceId), JSON.stringify(draft));
  } catch {
    // Ignore storage errors.
  }
}

function loadDownloadStepUpDraft(workspaceId: string): DownloadStepUpDraft | null {
  try {
    const raw = sessionStorage.getItem(downloadDraftStorageKey(workspaceId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<DownloadStepUpDraft>;
    if (
      typeof parsed.operationId !== "string" ||
      !parsed.challenge ||
      typeof parsed.savedAt !== "number" ||
      Date.now() - parsed.savedAt > DRAFT_TTL_MS
    ) {
      sessionStorage.removeItem(downloadDraftStorageKey(workspaceId));
      return null;
    }
    return {
      operationId: parsed.operationId,
      challenge: parsed.challenge,
      savedAt: parsed.savedAt,
    };
  } catch {
    return null;
  }
}

function clearDownloadStepUpDraft(workspaceId: string): void {
  try {
    sessionStorage.removeItem(downloadDraftStorageKey(workspaceId));
  } catch {
    // Ignore storage errors.
  }
}

function readInitialStepUpReturn(): {
  popupPayload: StepUpGrantPayload | null;
  sameTabGrant: StepUpGrantPayload | null;
} {
  if (typeof window === "undefined") {
    return { popupPayload: null, sameTabGrant: null };
  }
  const hasOpener = Boolean(window.opener && !(window.opener as Window).closed);
  if (hasOpener) {
    return { popupPayload: takePendingStepUpPopup(), sameTabGrant: null };
  }
  const hash = readStepUpHash();
  if (!hash) {
    return { popupPayload: null, sameTabGrant: null };
  }
  clearStepUpPending();
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
  return { popupPayload: null, sameTabGrant: hash };
}

function formatMilestoneCategoryName(key: string): string {
  const labels: Record<string, string> = {
    maintenance: "Maintenance",
    inspections: "Inspections",
    tasks: "Tasks & reminders",
    communications: "Communications",
    owner_management: "Owner concerns",
    coverage: "Information reviews",
    documents: "Document metadata",
  };
  return labels[key] ?? key.replace(/_/g, " ");
}

function TriStateCheckbox({
  id,
  name,
  checked,
  indeterminate,
  disabled,
  onChange,
}: {
  id: string;
  name: string;
  checked: boolean;
  indeterminate: boolean;
  disabled?: boolean;
  onChange: () => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = indeterminate;
    }
  }, [indeterminate]);
  return (
    <input
      ref={ref}
      id={id}
      name={name}
      type="checkbox"
      checked={checked}
      disabled={disabled}
      onChange={onChange}
    />
  );
}

function CategorySelectionBlock({
  category,
  datasets,
  selectedSet,
  expanded,
  providerOptInAvailable,
  providerOptInEnabled,
  onToggleCategory,
  onToggleDataset,
  onToggleExpanded,
  onToggleProviderOptIn,
}: {
  category: ExportCategoryContract;
  datasets: ExportDatasetContract[];
  selectedSet: ReadonlySet<string>;
  expanded: boolean;
  providerOptInAvailable: boolean;
  providerOptInEnabled: boolean;
  onToggleCategory: (keys: string[], selectAll: boolean) => void;
  onToggleDataset: (key: string) => void;
  onToggleExpanded: (categoryKey: string) => void;
  onToggleProviderOptIn?: (enabled: boolean) => void;
}) {
  const ordinarySelectable = datasets.filter(
    (d) => d.selectable && d.available && !d.requiredDisclosure,
  );
  const ordinaryKeys = ordinarySelectable.map((d) => d.key);
  const checkedCount = ordinaryKeys.filter((k) => selectedSet.has(k)).length;
  const allChecked = ordinaryKeys.length > 0 && checkedCount === ordinaryKeys.length;
  const someChecked = checkedCount > 0 && checkedCount < ordinaryKeys.length;
  const checkboxId = `csv-cat-${category.key}`;
  const panelId = `csv-cat-panel-${category.key}`;
  const showProviderOptIn =
    category.key === "people" &&
    selectedSet.has("people/providers") &&
    providerOptInAvailable &&
    Boolean(onToggleProviderOptIn);

  return (
    <fieldset className="settings-card csv-export-category" data-testid={`csv-cat-${category.key}`}>
      <legend>{category.label}</legend>
      <div className="csv-export-category-row">
        <div className="csv-export-checkbox-line">
          <TriStateCheckbox
            id={checkboxId}
            name={`category:${category.key}`}
            checked={allChecked}
            indeterminate={someChecked}
            disabled={ordinaryKeys.length === 0}
            onChange={() => onToggleCategory(ordinaryKeys, !allChecked)}
          />
          <label htmlFor={checkboxId}>
            {category.label} ({checkedCount} of {ordinaryKeys.length} selected)
          </label>
        </div>
        <button
          type="button"
          className="csv-export-expand-btn"
          aria-expanded={expanded}
          aria-controls={panelId}
          onClick={() => onToggleExpanded(category.key)}
        >
          {expanded ? `Hide ${category.label} types` : `Show ${category.label} types`}
        </button>
      </div>
      <p className="ui-muted">{category.description}</p>
      {showProviderOptIn && onToggleProviderOptIn && (
        <div className="csv-export-provider-optin" data-testid="csv-provider-optin-block">
          <div className="csv-export-checkbox-line">
            <input
              id="csv-opt-provider-refs"
              name="includeProviderReferences"
              type="checkbox"
              checked={providerOptInEnabled}
              onChange={(event) => onToggleProviderOptIn(event.target.checked)}
            />
            <label htmlFor="csv-opt-provider-refs">
              Enable optional provider references &amp; reputation links (sensitive)
            </label>
          </div>
          <p className="ui-muted csv-export-dataset-desc">
            Off by default. Turning this on unlocks individual checkboxes below for Provider
            references and Provider reputation links. Clearing it clears both files.
          </p>
        </div>
      )}
      {expanded && (
        <div id={panelId} className="csv-export-dataset-group">
          {datasets.map((dataset) => {
            const dsId = `csv-ds-${dataset.key.replace("/", "-")}`;
            const isProviderOptIn =
              dataset.requiredDisclosure === "include_provider_references" &&
              isProviderOptInKey(dataset.key);
            const isOtherDisclosureGated = Boolean(dataset.requiredDisclosure) && !isProviderOptIn;
            const isSelectable =
              dataset.selectable &&
              dataset.available &&
              !isOtherDisclosureGated &&
              (!isProviderOptIn || (providerOptInEnabled && selectedSet.has("people/providers")));
            const descId = `${dsId}-desc`;
            return (
              <div key={dataset.key} className="csv-export-dataset-item">
                <div className="csv-export-checkbox-line">
                  <input
                    id={dsId}
                    name={`dataset:${dataset.key}`}
                    type="checkbox"
                    checked={selectedSet.has(dataset.key)}
                    disabled={!isSelectable}
                    aria-describedby={descId}
                    onChange={() => onToggleDataset(dataset.key)}
                  />
                  <label htmlFor={dsId}>{dataset.label}</label>
                  {!dataset.available && (
                    <span className="csv-export-badge">Unavailable right now</span>
                  )}
                  {isProviderOptIn && !providerOptInEnabled && (
                    <span className="csv-export-badge">Enable under Providers</span>
                  )}
                  {isOtherDisclosureGated && (
                    <span className="csv-export-badge">Controlled by sensitive option</span>
                  )}
                </div>
                <p id={descId} className="ui-muted csv-export-dataset-desc">
                  {dataset.description}
                  {dataset.dependencies.length > 0
                    ? ` Includes required reference rows from: ${dataset.dependencies.join(", ")}.`
                    : ""}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </fieldset>
  );
}

function PreviewRowList({
  heading,
  items,
}: {
  heading: string;
  items: ExportPreviewResponse["selectedDatasets"];
}) {
  if (items.length === 0) return null;
  return (
    <div className="csv-export-review-group">
      <h4>{heading}</h4>
      <table className="csv-export-table csv-export-responsive-table">
        <caption>{heading}</caption>
        <thead>
          <tr>
            <th scope="col">Record type</th>
            <th scope="col">Estimated rows</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={`${item.selectionOrigin}:${item.datasetKey}`}>
              <td data-label="Record type">
                <strong>{item.label}</strong> <span className="ui-muted">({item.datasetKey})</span>
              </td>
              <td data-label="Estimated rows">
                {typeof item.estimatedRows === "number"
                  ? item.estimatedRows.toLocaleString()
                  : "Count unavailable"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CsvExportSettings() {
  const { bootstrap } = useWorkspace();
  const member = useCurrentMember();
  const canExportCsv = useCapability("workspace.export.csv");
  const isHosted = hostedMode() || managedHostedMode();
  const isAdminNotPrimary = isHosted && !canExportCsv && member?.role === "administrator";
  const isDeniedOtherRole = isHosted && !canExportCsv && member?.role !== "administrator";
  const workspaceId = bootstrap.workspaceId ?? "standalone";

  const formHeadingId = useId();
  const reviewHeadingId = useId();
  const errorAlertRef = useRef<HTMLDivElement>(null);
  const chooseSectionRef = useRef<HTMLElement>(null);
  const lastStageRef = useRef<string | null>(null);

  const [initialStepUp] = useState(() => readInitialStepUpReturn());
  const [popupBanner, setPopupBanner] = useState<string | null>(() =>
    initialStepUp.popupPayload ? "Returning your verification to the export window…" : null,
  );
  const [sameTabGrant, setSameTabGrant] = useState<StepUpGrantPayload | null>(
    () => initialStepUp.sameTabGrant,
  );
  const [pendingResume, setPendingResume] = useState<PendingResumeState | null>(null);

  const [catalog, setCatalog] = useState<ExportCatalogResponse | null>(null);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [loadingCatalog, setLoadingCatalog] = useState(
    () => !isAdminNotPrimary && !isDeniedOtherRole,
  );

  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [disclosures, setDisclosures] = useState<ExportDisclosureOptionsBody>(DEFAULT_DISCLOSURES);
  const [expandedCategories, setExpandedCategories] = useState<Record<string, boolean>>({});
  const [sensitiveAcknowledged, setSensitiveAcknowledged] = useState(false);
  const [localConfirmed, setLocalConfirmed] = useState(false);

  const [preview, setPreview] = useState<ExportPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [requestKey, setRequestKey] = useState<string | null>(null);
  const [challenge, setChallenge] = useState<ExportChallengeResponse | null>(null);
  const [awaitingStepUp, setAwaitingStepUp] = useState(false);
  const [manualGrant, setManualGrant] = useState("");
  const [submitting, setSubmitting] = useState(false);

  // Slice A12: active progress, inspection, recent history, cancel, download, expiry & delete.
  const [recentOperations, setRecentOperations] = useState<ExportOperationResponse[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [inspectedOp, setInspectedOp] = useState<ExportOperationResponse | null>(null);
  const [canceling, setCanceling] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadStartedNote, setDownloadStartedNote] = useState<string | null>(null);
  const [downloadChallenge, setDownloadChallenge] = useState<{
    operationId: string;
    challenge: ExportChallengeResponse;
  } | null>(null);
  const [deleteDialogOp, setDeleteDialogOp] = useState<ExportOperationResponse | null>(null);
  const [deletingArtifact, setDeletingArtifact] = useState(false);
  const [uncertainKey, setUncertainKey] = useState<string | null>(() =>
    loadUncertainSubmissionKey(workspaceId),
  );
  const [resolvingUncertain, setResolvingUncertain] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const focusError = useCallback((message: string) => {
    setActionError(message);
    window.setTimeout(() => errorAlertRef.current?.focus(), 0);
  }, []);

  // Deliver popup step-up grant back to opener window when opened as a popup.
  useEffect(() => {
    if (!initialStepUp.popupPayload) return;
    return deliverStepUpGrantToOpener(initialStepUp.popupPayload, (delivered) => {
      if (!delivered) {
        setPopupBanner(
          "Verification completed. Return to your original export tab to finish preparing the export.",
        );
      }
    });
  }, [initialStepUp.popupPayload]);

  const datasetLabelByKey = useMemo(() => {
    const map = new Map<string, string>();
    if (!catalog) return map;
    for (const ds of catalog.datasets) {
      map.set(ds.key, ds.label);
    }
    return map;
  }, [catalog]);

  const inspectOperationById = useCallback(
    async (operationId: string) => {
      try {
        const detail = await fetchExportOperation(operationId);
        setInspectedOp(detail);
        setDownloadStartedNote(null);
        if (downloadChallenge && downloadChallenge.operationId !== operationId) {
          setDownloadChallenge(null);
        }
      } catch (err) {
        focusError(err instanceof Error ? err.message : "Could not load details for that export.");
      }
    },
    [downloadChallenge, focusError],
  );

  const refreshRecentExports = useCallback(
    async (preferredOperationId?: string | null) => {
      if (isAdminNotPrimary || isDeniedOtherRole) return;
      setLoadingHistory(true);
      try {
        const res = await fetchRecentExports();
        setRecentOperations(res.items);
        const targetId =
          preferredOperationId ??
          res.items.find((op) => isPendingExportState(op.lifecycleState))?.operationId ??
          null;
        if (targetId) {
          const detail = await fetchExportOperation(targetId).catch(() => null);
          if (detail) setInspectedOp(detail);
        }
      } catch {
        // Keep last known history visible when offline/transiently unreachable.
      } finally {
        setLoadingHistory(false);
      }
    },
    [isAdminNotPrimary, isDeniedOtherRole],
  );

  const applyCatalogPayload = useCallback(
    (data: ExportCatalogResponse) => {
      setCatalog(data);
      const saved = loadSessionDraft(workspaceId);
      const ordinaryAvailable = new Set(
        data.datasets
          .filter((d) => d.selectable && d.available && !d.requiredDisclosure)
          .map((d) => d.key),
      );
      const providerOptInAvailableSet = new Set(
        data.datasets
          .filter((d) => d.selectable && d.available && isProviderOptInKey(d.key))
          .map((d) => d.key),
      );
      if (saved && saved.selectedKeys.length > 0) {
        const providersSelected =
          saved.selectedKeys.includes("people/providers") &&
          ordinaryAvailable.has("people/providers");
        const allowProviderOptIn = providersSelected && saved.disclosures.includeProviderReferences;
        const validSaved = saved.selectedKeys.filter(
          (k) =>
            ordinaryAvailable.has(k) || (allowProviderOptIn && providerOptInAvailableSet.has(k)),
        );
        const restoredKeys = validSaved.length > 0 ? validSaved : Array.from(ordinaryAvailable);
        const hasAnyProviderOptIn =
          allowProviderOptIn && restoredKeys.some((k) => isProviderOptInKey(k));
        const restoredDisclosures: ExportDisclosureOptionsBody = {
          ...saved.disclosures,
          includeProviderReferences: hasAnyProviderOptIn,
        };
        setSelectedKeys(restoredKeys);
        setDisclosures(restoredDisclosures);
        setSensitiveAcknowledged(saved.sensitiveAcknowledged);
        setRequestKey(saved.requestKey);
        setChallenge(saved.challenge);
        if (hasAnyProviderOptIn) {
          setExpandedCategories((prev) => ({ ...prev, people: true }));
        }
        if (saved.challenge && saved.requestKey && saved.expectedSelectionDigest) {
          setPendingResume({
            formatVersion: data.formatVersion,
            selectedKeys: restoredKeys,
            disclosures: restoredDisclosures,
            sensitiveAcknowledged: saved.sensitiveAcknowledged,
            requestKey: saved.requestKey,
            challenge: saved.challenge,
            expectedSelectionDigest: saved.expectedSelectionDigest,
          });
        }
      } else {
        setSelectedKeys(Array.from(ordinaryAvailable));
        setDisclosures(DEFAULT_DISCLOSURES);
        setSensitiveAcknowledged(false);
      }
    },
    [workspaceId],
  );

  // Initial load: catalog + recent exports + download step-up restore.
  useEffect(() => {
    if (isAdminNotPrimary || isDeniedOtherRole) return;
    let active = true;
    fetchExportCatalog()
      .then((data) => {
        if (!active) return;
        applyCatalogPayload(data);
        setCatalogError(null);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setCatalogError(
          err instanceof Error ? err.message : "CSV export catalog could not be loaded right now.",
        );
      })
      .finally(() => {
        if (active) setLoadingCatalog(false);
      });

    fetchRecentExports()
      .then(async (res) => {
        if (!active) return;
        setRecentOperations(res.items);
        const savedDl = loadDownloadStepUpDraft(workspaceId);
        const activeOp = res.items.find((op) => isPendingExportState(op.lifecycleState));
        const readyOp = res.items.find(
          (op) => isDeliverableExportState(op.lifecycleState) && op.artifactState === "available",
        );
        const initialId = savedDl?.operationId ?? activeOp?.operationId ?? readyOp?.operationId;
        if (savedDl) {
          setDownloadChallenge({ operationId: savedDl.operationId, challenge: savedDl.challenge });
        }
        if (initialId) {
          const detail = await fetchExportOperation(initialId).catch(() => null);
          if (active && detail) setInspectedOp(detail);
        }
      })
      .catch(() => {
        // Non-fatal on initial mount.
      });

    return () => {
      active = false;
    };
  }, [applyCatalogPayload, isAdminNotPrimary, isDeniedOtherRole, workspaceId]);

  const loadCatalog = useCallback(async () => {
    if (isAdminNotPrimary || isDeniedOtherRole) return;
    setLoadingCatalog(true);
    setCatalogError(null);
    try {
      const data = await fetchExportCatalog();
      applyCatalogPayload(data);
      await refreshRecentExports();
    } catch (err) {
      setCatalogError(
        err instanceof Error ? err.message : "CSV export catalog could not be loaded right now.",
      );
    } finally {
      setLoadingCatalog(false);
    }
  }, [applyCatalogPayload, isAdminNotPrimary, isDeniedOtherRole, refreshRecentExports]);

  // Resolve any uncertain submission key via GET /by-key/{key} before allowing retries.
  const resolveUncertainSubmission = useCallback(
    async (keyToCheck: string) => {
      setResolvingUncertain(true);
      try {
        const found = await fetchExportByRequestKey(keyToCheck);
        clearUncertainSubmissionKey(workspaceId);
        clearSessionDraft(workspaceId);
        setUncertainKey(null);
        setInspectedOp(found);
        setStatusMessage(
          `Recovered your submitted export (${exportStageLabel(found.lifecycleState, found.stage)}).`,
        );
        broadcastExportSync(workspaceId, found.operationId);
        await refreshRecentExports(found.operationId);
      } catch (err) {
        if (err instanceof ExportApiError && err.status === 404) {
          clearUncertainSubmissionKey(workspaceId);
          setUncertainKey(null);
          setStatusMessage(
            "Confirmed that the interrupted request was not admitted. Your choices are preserved so you can safely try again.",
          );
        } else {
          focusError(
            "Still unable to confirm whether the previous submission succeeded. Check your connection and retry checking status before submitting again.",
          );
        }
      } finally {
        setResolvingUncertain(false);
      }
    },
    [focusError, refreshRecentExports, workspaceId],
  );

  useEffect(() => {
    if (!uncertainKey || isAdminNotPrimary || isDeniedOtherRole) return;
    let active = true;
    fetchExportByRequestKey(uncertainKey)
      .then((found) => {
        if (!active) return;
        clearUncertainSubmissionKey(workspaceId);
        clearSessionDraft(workspaceId);
        setUncertainKey(null);
        setInspectedOp(found);
        setStatusMessage(
          `Recovered your submitted export (${exportStageLabel(found.lifecycleState, found.stage)}).`,
        );
        broadcastExportSync(workspaceId, found.operationId);
        void refreshRecentExports(found.operationId);
      })
      .catch((err: unknown) => {
        if (!active) return;
        if (err instanceof ExportApiError && err.status === 404) {
          clearUncertainSubmissionKey(workspaceId);
          setUncertainKey(null);
          setStatusMessage(
            "Confirmed that the interrupted request was not admitted. Your choices are preserved so you can safely try again.",
          );
        } else {
          focusError(
            "Still unable to confirm whether the previous submission succeeded. Check your connection and retry checking status before submitting again.",
          );
        }
      });
    return () => {
      active = false;
    };
  }, [
    focusError,
    isAdminNotPrimary,
    isDeniedOtherRole,
    refreshRecentExports,
    uncertainKey,
    workspaceId,
  ]);

  // Multi-tab synchronization + window focus refresh.
  useEffect(() => {
    if (isAdminNotPrimary || isDeniedOtherRole) return;
    const onFocus = () => {
      setNowMs(Date.now());
      void refreshRecentExports(inspectedOp?.operationId ?? null);
    };
    window.addEventListener("focus", onFocus);

    let channel: BroadcastChannel | null = null;
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(CSV_EXPORT_SYNC_CHANNEL);
      channel.addEventListener("message", (event: MessageEvent) => {
        const data = event.data as {
          type?: unknown;
          workspaceId?: unknown;
          operationId?: unknown;
        } | null;
        if (data?.type === "csv-export-changed" && data.workspaceId === workspaceId) {
          const targetId =
            typeof data.operationId === "string"
              ? data.operationId
              : (inspectedOp?.operationId ?? null);
          void refreshRecentExports(targetId);
        }
      });
    }
    return () => {
      window.removeEventListener("focus", onFocus);
      channel?.close();
    };
  }, [
    inspectedOp?.operationId,
    isAdminNotPrimary,
    isDeniedOtherRole,
    refreshRecentExports,
    workspaceId,
  ]);

  // Live polling while an operation is pending (Queued / Preparing records / Checking files / Canceling).
  const activePendingOpId =
    inspectedOp && isPendingExportState(inspectedOp.lifecycleState)
      ? inspectedOp.operationId
      : (recentOperations.find((op) => isPendingExportState(op.lifecycleState))?.operationId ??
        null);

  useEffect(() => {
    if (!activePendingOpId || isAdminNotPrimary || isDeniedOtherRole) return;
    let active = true;
    let timer: number | null = null;

    const pollOnce = async () => {
      try {
        const latest = await fetchExportOperation(activePendingOpId);
        if (!active) return;
        setInspectedOp(latest);
        const stageText = exportStageLabel(latest.lifecycleState, latest.stage);
        if (lastStageRef.current !== `${latest.operationId}:${stageText}`) {
          lastStageRef.current = `${latest.operationId}:${stageText}`;
          if (!isPendingExportState(latest.lifecycleState)) {
            setStatusMessage(
              latest.lifecycleState === "complete"
                ? "Export ready for download."
                : latest.lifecycleState === "partial"
                  ? "Export ready with missing categories. Review the warning below."
                  : `Export ${stageText.toLowerCase()}.`,
            );
            broadcastExportSync(workspaceId, latest.operationId);
            void refreshRecentExports(latest.operationId);
            void fetchExportCatalog()
              .then((c) => {
                if (active) setCatalog(c);
              })
              .catch(() => undefined);
            return;
          }
        }
        timer = window.setTimeout(() => void pollOnce(), 1_500);
      } catch {
        if (active) {
          timer = window.setTimeout(() => void pollOnce(), 3_000);
        }
      }
    };

    timer = window.setTimeout(() => void pollOnce(), 1_200);
    return () => {
      active = false;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [activePendingOpId, isAdminNotPrimary, isDeniedOtherRole, refreshRecentExports, workspaceId]);

  // Live expiry clock & automatic server refresh when an available archive hits expiresAt.
  const hasAvailableExpiry = Boolean(
    (inspectedOp?.artifactState === "available" && typeof inspectedOp.expiresAt === "number") ||
    recentOperations.some(
      (op) => op.artifactState === "available" && typeof op.expiresAt === "number",
    ),
  );

  useEffect(() => {
    if (!hasAvailableExpiry) return;
    const interval = window.setInterval(() => {
      const current = Date.now();
      setNowMs(current);
      if (
        inspectedOp?.artifactState === "available" &&
        typeof inspectedOp.expiresAt === "number" &&
        current >= inspectedOp.expiresAt
      ) {
        void refreshRecentExports(inspectedOp.operationId);
      }
    }, 15_000);
    return () => window.clearInterval(interval);
  }, [
    hasAvailableExpiry,
    inspectedOp?.artifactState,
    inspectedOp?.expiresAt,
    inspectedOp?.operationId,
    refreshRecentExports,
  ]);

  const invalidateReviewAndVerification = useCallback((reason?: string) => {
    setPreview(null);
    setChallenge(null);
    setRequestKey(null);
    setAwaitingStepUp(false);
    setPendingResume(null);
    setSameTabGrant(null);
    setManualGrant("");
    setSensitiveAcknowledged(false);
    setLocalConfirmed(false);
    setActionError(null);
    clearStepUpPending();
    if (reason) setStatusMessage(reason);
  }, []);

  const selectedSet = useMemo(() => new Set(selectedKeys), [selectedKeys]);

  const availableCategories = useMemo(
    () => (catalog ? catalog.categories.filter((c) => c.available) : []),
    [catalog],
  );

  const datasetsByCategory = useMemo(() => {
    const map = new Map<string, ExportDatasetContract[]>();
    if (!catalog) return map;
    for (const ds of catalog.datasets) {
      const existing = map.get(ds.category) ?? [];
      existing.push(ds);
      map.set(ds.category, existing);
    }
    return map;
  }, [catalog]);

  const allAvailableKeys = useMemo(() => {
    if (!catalog) return [];
    return catalog.datasets
      .filter((d) => d.selectable && d.available && !d.requiredDisclosure)
      .map((d) => d.key);
  }, [catalog]);

  const availableProviderOptInKeys = useMemo(() => {
    if (!catalog) return [];
    return catalog.datasets
      .filter((d) => d.selectable && d.available && isProviderOptInKey(d.key))
      .map((d) => d.key);
  }, [catalog]);

  const applicableLocalSwitches = useMemo(() => {
    if (!catalog) {
      return {
        privateNotes: false,
        providerReferences: false,
        communicationContent: false,
        unsentDrafts: false,
      };
    }
    const chosen = catalog.datasets.filter((d) => selectedSet.has(d.key));
    const hasPrivate = chosen.some((d) => d.hasPrivateFields);
    const hasProviderRefTarget =
      selectedSet.has("people/providers") && availableProviderOptInKeys.length > 0;
    const hasComm = chosen.some((d) => d.category === "communications");
    return {
      privateNotes: hasPrivate,
      providerReferences: hasProviderRefTarget,
      communicationContent: hasComm,
      unsentDrafts: hasComm,
    };
  }, [availableProviderOptInKeys.length, catalog, selectedSet]);

  const hasSelectedProviderOptInDataset = useMemo(
    () => PROVIDER_OPT_IN_KEYS.some((key) => selectedSet.has(key)),
    [selectedSet],
  );

  const effectiveDisclosures: ExportDisclosureOptionsBody = useMemo(
    () => ({
      includePrivateNotes: applicableLocalSwitches.privateNotes && disclosures.includePrivateNotes,
      includeProviderReferences:
        applicableLocalSwitches.providerReferences &&
        disclosures.includeProviderReferences &&
        hasSelectedProviderOptInDataset,
      includeCommunicationContent:
        applicableLocalSwitches.communicationContent && disclosures.includeCommunicationContent,
      includeUnsentDrafts: applicableLocalSwitches.unsentDrafts && disclosures.includeUnsentDrafts,
    }),
    [applicableLocalSwitches, disclosures, hasSelectedProviderOptInDataset],
  );

  const anySensitiveSelected =
    effectiveDisclosures.includePrivateNotes ||
    effectiveDisclosures.includeProviderReferences ||
    effectiveDisclosures.includeCommunicationContent ||
    effectiveDisclosures.includeUnsentDrafts;

  const toggleCategory = useCallback(
    (keys: string[], selectAll: boolean) => {
      setSelectedKeys((prev) => {
        const next = new Set(prev);
        for (const k of keys) {
          if (selectAll) next.add(k);
          else next.delete(k);
        }
        if (!selectAll && keys.includes("people/providers")) {
          for (const optKey of PROVIDER_OPT_IN_KEYS) next.delete(optKey);
        }
        return Array.from(next);
      });
      if (!selectAll && keys.includes("people/providers")) {
        setDisclosures((prev) => ({ ...prev, includeProviderReferences: false }));
      }
      invalidateReviewAndVerification("Selection changed; review again before preparing.");
    },
    [invalidateReviewAndVerification],
  );

  const toggleDataset = useCallback(
    (key: string) => {
      setSelectedKeys((prev) => {
        const removing = prev.includes(key);
        const next = removing ? prev.filter((item) => item !== key) : [...prev, key];
        if (removing && key === "people/providers") {
          return next.filter((item) => !isProviderOptInKey(item));
        }
        return next;
      });
      if (key === "people/providers" && selectedSet.has("people/providers")) {
        setDisclosures((prev) => ({ ...prev, includeProviderReferences: false }));
      }
      invalidateReviewAndVerification("Selection changed; review again before preparing.");
    },
    [invalidateReviewAndVerification, selectedSet],
  );

  const handleToggleProviderOptIn = useCallback(
    (enabled: boolean) => {
      setDisclosures((prev) => ({ ...prev, includeProviderReferences: enabled }));
      if (enabled) {
        setExpandedCategories((prev) => ({ ...prev, people: true }));
        setSelectedKeys((prev) => {
          const next = new Set(prev);
          for (const k of availableProviderOptInKeys) next.add(k);
          return Array.from(next);
        });
        invalidateReviewAndVerification(
          "Enabled optional provider reference files. Uncheck either file individually if not needed, then review again.",
        );
      } else {
        setSelectedKeys((prev) => prev.filter((item) => !isProviderOptInKey(item)));
        invalidateReviewAndVerification(
          "Cleared optional provider reference and reputation link selections.",
        );
      }
    },
    [availableProviderOptInKeys, invalidateReviewAndVerification],
  );

  const handleReuseLastSelection = useCallback(() => {
    if (!catalog?.reusableSelection || catalog.reusableSelection.length === 0) return;
    const availableSet = new Set(allAvailableKeys);
    const valid = catalog.reusableSelection.filter((k) => availableSet.has(k));
    if (valid.length === 0) {
      focusError("None of the record types from your previous export are currently available.");
      return;
    }
    setSelectedKeys(valid);
    setDisclosures(DEFAULT_DISCLOSURES);
    invalidateReviewAndVerification(
      "Reused your previous non-sensitive selection. Sensitive options were reset to off.",
    );
  }, [allAvailableKeys, catalog, focusError, invalidateReviewAndVerification]);

  const runPreviewForSelection = useCallback(
    async (keys: string[], opts: ExportDisclosureOptionsBody, reasonText?: string) => {
      if (!catalog || keys.length === 0) return;
      setPreviewLoading(true);
      setActionError(null);
      try {
        const response = await requestExportPreview({
          formatVersion: catalog.formatVersion,
          datasets: keys,
          disclosures: opts,
        });
        setPreview(response);
        setChallenge(null);
        setRequestKey(null);
        setAwaitingStepUp(false);
        setManualGrant("");
        setSensitiveAcknowledged(false);
        setLocalConfirmed(false);
        saveSessionDraft(workspaceId, {
          selectedKeys: keys,
          disclosures: opts,
          sensitiveAcknowledged: false,
          requestKey: null,
          challenge: null,
          expectedSelectionDigest: response.selectionDigest,
          savedAt: Date.now(),
        });
        setStatusMessage(
          reasonText ?? "Export preview ready. Review the summary below before preparing.",
        );
      } catch (err) {
        focusError(
          err instanceof ExportApiError || err instanceof Error
            ? err.message
            : "Could not preview your export selection.",
        );
      } finally {
        setPreviewLoading(false);
      }
    },
    [catalog, focusError, workspaceId],
  );

  const handlePreviewSubmit = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!catalog || selectedKeys.length === 0 || previewLoading) return;
      await runPreviewForSelection(selectedKeys, effectiveDisclosures);
    },
    [catalog, effectiveDisclosures, previewLoading, runPreviewForSelection, selectedKeys],
  );

  const submitAdmitWithProof = useCallback(
    async (params: {
      activeRequestKey: string;
      activePreview: ExportPreviewResponse;
      datasetsOverride?: string[];
      disclosuresOverride?: ExportDisclosureOptionsBody;
      sensitiveAckOverride?: boolean;
      recentAuthGrant?: string;
      confirmLocal?: boolean;
    }) => {
      if (!catalog || submitting) return;
      setSubmitting(true);
      setActionError(null);
      saveUncertainSubmissionKey(workspaceId, params.activeRequestKey);
      try {
        const op = await admitCsvExport({
          requestKey: params.activeRequestKey,
          formatVersion: params.activePreview.formatVersion,
          datasets: params.datasetsOverride ?? selectedKeys,
          disclosures: params.disclosuresOverride ?? effectiveDisclosures,
          sensitiveAcknowledged: params.sensitiveAckOverride ?? sensitiveAcknowledged,
          expectedSelectionDigest: params.activePreview.selectionDigest,
          recentAuthGrant: params.recentAuthGrant,
          localConfirmed: Boolean(params.confirmLocal),
        });
        clearUncertainSubmissionKey(workspaceId);
        clearSessionDraft(workspaceId);
        clearStepUpPending();
        setUncertainKey(null);
        setInspectedOp(op);
        setPreview(null);
        setAwaitingStepUp(false);
        setChallenge(null);
        setSameTabGrant(null);
        setPendingResume(null);
        setManualGrant("");
        setDownloadStartedNote(null);
        setStatusMessage(`Export queued (${exportStageLabel(op.lifecycleState, op.stage)}).`);
        broadcastExportSync(workspaceId, op.operationId);
        void refreshRecentExports(op.operationId);
      } catch (err) {
        if (err instanceof ExportApiError && err.outcomeUnknown) {
          setUncertainKey(params.activeRequestKey);
          focusError(
            "Connection dropped before confirmation arrived. Checking server status by request key before allowing a retry…",
          );
        } else {
          clearUncertainSubmissionKey(workspaceId);
          const msg =
            err instanceof ExportApiError && err.code === "archive_slots_full"
              ? "Two export archives are already available for this workspace. Delete one from Recent exports below or wait for it to expire before starting another export."
              : err instanceof ExportApiError || err instanceof Error
                ? err.message
                : "Export admission failed. Your selection has been preserved.";
          focusError(msg);
        }
      } finally {
        setSubmitting(false);
      }
    },
    [
      catalog,
      effectiveDisclosures,
      focusError,
      refreshRecentExports,
      selectedKeys,
      sensitiveAcknowledged,
      submitting,
      workspaceId,
    ],
  );

  // Execute actual artifact download (supporting hosted 5-min grant, fresh download step-up & standalone).
  const executeDownload = useCallback(
    async (op: ExportOperationResponse, recentAuthGrant?: string) => {
      if (!catalog || downloading) return;
      setDownloading(true);
      setActionError(null);
      try {
        const result = await downloadCsvExportArtifact(op.operationId, {
          localConfirmed: catalog.accessMode === "standalone",
          recentAuthGrant,
        });
        clearDownloadStepUpDraft(workspaceId);
        setDownloadChallenge(null);
        setDownloadStartedNote(
          `Download started (${result.filename}). Check your browser's Downloads folder or download bar to confirm the file was saved.`,
        );
        setStatusMessage(`Download started for ${result.filename}.`);
      } catch (err) {
        if (
          err instanceof ExportApiError &&
          err.status === 403 &&
          (err.code === "download_verification_required" || err.code === "verification_required")
        ) {
          try {
            const ch = await beginDownloadChallenge(op.operationId);
            setDownloadChallenge({ operationId: op.operationId, challenge: ch });
            saveDownloadStepUpDraft(workspaceId, {
              operationId: op.operationId,
              challenge: ch,
              savedAt: Date.now(),
            });
            markStepUpPending(ch.challengeId);
            const url =
              ch.reauthUrl ??
              `/auth/start?recent_challenge=${encodeURIComponent(ch.challengeId)}&return_to=${encodeURIComponent("/settings/data/export")}`;
            const popup = window.open(url, "epm-export-download-verify", "width=560,height=720");
            setStatusMessage(
              popup
                ? "Complete fresh verification in the sign-in window to download this export."
                : "Fresh download verification required. Use the link or manual grant below.",
            );
          } catch (chErr) {
            focusError(
              chErr instanceof Error
                ? chErr.message
                : "Could not start fresh verification for download.",
            );
          }
        } else if (err instanceof ExportApiError && err.status === 410) {
          focusError(err.message);
          void refreshRecentExports(op.operationId);
        } else {
          focusError(err instanceof Error ? err.message : "Export download could not be started.");
        }
      } finally {
        setDownloading(false);
      }
    },
    [catalog, downloading, focusError, refreshRecentExports, workspaceId],
  );

  // Restore generation review/verification state after a same-tab redirect or page reload.
  useEffect(() => {
    if (!pendingResume || !catalog) return;
    let active = true;
    requestExportPreview({
      formatVersion: pendingResume.formatVersion,
      datasets: pendingResume.selectedKeys,
      disclosures: pendingResume.disclosures,
    })
      .then((refreshed) => {
        if (!active) return;
        setPreview(refreshed);
        setPendingResume(null);
        if (refreshed.selectionDigest !== pendingResume.expectedSelectionDigest) {
          setChallenge(null);
          setRequestKey(null);
          setAwaitingStepUp(false);
          setSameTabGrant(null);
          setStatusMessage(
            "Workspace export availability changed since verification started. Review and verify again.",
          );
          return;
        }
        if (
          sameTabGrant &&
          (!sameTabGrant.challengeId ||
            sameTabGrant.challengeId === pendingResume.challenge.challengeId)
        ) {
          const grantToUse = sameTabGrant.grant;
          setSameTabGrant(null);
          setAwaitingStepUp(true);
          void submitAdmitWithProof({
            activeRequestKey: pendingResume.requestKey,
            activePreview: refreshed,
            datasetsOverride: pendingResume.selectedKeys,
            disclosuresOverride: pendingResume.disclosures,
            sensitiveAckOverride: pendingResume.sensitiveAcknowledged,
            recentAuthGrant: grantToUse,
          });
        } else {
          setAwaitingStepUp(true);
          setStatusMessage(
            "Restored your pending verification request. Complete sign-in or paste the verification grant below.",
          );
        }
      })
      .catch((err: unknown) => {
        if (!active) return;
        setPendingResume(null);
        focusError(
          err instanceof Error
            ? err.message
            : "Could not restore your export preview after verification.",
        );
      });
    return () => {
      active = false;
    };
  }, [catalog, focusError, pendingResume, sameTabGrant, submitAdmitWithProof]);

  // Same-tab redirect return for download step-up verification.
  useEffect(() => {
    if (!sameTabGrant || !downloadChallenge || !inspectedOp || !catalog) return;
    if (inspectedOp.operationId !== downloadChallenge.operationId) return;
    if (
      sameTabGrant.challengeId &&
      sameTabGrant.challengeId !== downloadChallenge.challenge.challengeId
    ) {
      return;
    }
    let active = true;
    const grantToUse = sameTabGrant.grant;
    downloadCsvExportArtifact(inspectedOp.operationId, {
      localConfirmed: catalog.accessMode === "standalone",
      recentAuthGrant: grantToUse,
    })
      .then((result) => {
        if (!active) return;
        clearDownloadStepUpDraft(workspaceId);
        setDownloadChallenge(null);
        setSameTabGrant(null);
        setDownloadStartedNote(
          `Download started (${result.filename}). Check your browser's Downloads folder or download bar to confirm the file was saved.`,
        );
        setStatusMessage(`Download started for ${result.filename}.`);
      })
      .catch((err: unknown) => {
        if (!active) return;
        setSameTabGrant(null);
        focusError(err instanceof Error ? err.message : "Export download could not be started.");
      });
    return () => {
      active = false;
    };
  }, [catalog, downloadChallenge, focusError, inspectedOp, sameTabGrant, workspaceId]);

  // Listen for hosted step-up grant via BroadcastChannel or window.postMessage (generation & download).
  useEffect(() => {
    const genListening = Boolean(awaitingStepUp && challenge && preview && requestKey);
    const dlListening = Boolean(downloadChallenge && inspectedOp);
    if (!genListening && !dlListening) return;

    const handleGrant = (incomingGrant: string, incomingChallengeId: string) => {
      const trimmed = incomingGrant.trim();
      if (trimmed.length < 16) return;
      if (
        genListening &&
        challenge &&
        preview &&
        requestKey &&
        (!incomingChallengeId || incomingChallengeId === challenge.challengeId)
      ) {
        void submitAdmitWithProof({
          activeRequestKey: requestKey,
          activePreview: preview,
          recentAuthGrant: trimmed,
        });
        return;
      }
      if (
        dlListening &&
        downloadChallenge &&
        inspectedOp &&
        inspectedOp.operationId === downloadChallenge.operationId &&
        (!incomingChallengeId || incomingChallengeId === downloadChallenge.challenge.challengeId)
      ) {
        void executeDownload(inspectedOp, trimmed);
      }
    };

    const onWindowMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data as {
        type?: unknown;
        grant?: unknown;
        challengeId?: unknown;
      } | null;
      if (data?.type === "epm-recent-auth-grant" && typeof data.grant === "string") {
        handleGrant(data.grant, typeof data.challengeId === "string" ? data.challengeId : "");
      }
    };
    window.addEventListener("message", onWindowMessage);

    let channel: BroadcastChannel | null = null;
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(stepUpChannelName);
      channel.addEventListener("message", (event: MessageEvent) => {
        const data = event.data as {
          type?: unknown;
          grant?: unknown;
          challengeId?: unknown;
        } | null;
        if (data?.type === "epm-recent-auth-grant" && typeof data.grant === "string") {
          const ackId =
            (genListening && challenge?.challengeId) ||
            (dlListening && downloadChallenge?.challenge.challengeId) ||
            "";
          channel?.postMessage({ type: "epm-recent-auth-ack", challengeId: ackId });
          handleGrant(data.grant, typeof data.challengeId === "string" ? data.challengeId : "");
        }
      });
    }

    return () => {
      window.removeEventListener("message", onWindowMessage);
      channel?.close();
    };
  }, [
    awaitingStepUp,
    challenge,
    downloadChallenge,
    executeDownload,
    inspectedOp,
    preview,
    requestKey,
    submitAdmitWithProof,
  ]);

  const handleCancelOperation = useCallback(
    async (operationId: string) => {
      if (canceling) return;
      setCanceling(true);
      setActionError(null);
      try {
        const updated = await cancelCsvExport(operationId);
        if (isDeliverableExportState(updated.lifecycleState)) {
          const detail = await fetchExportOperation(updated.operationId).catch(() => updated);
          setInspectedOp(detail);
          setStatusMessage(
            "Your export finished before cancellation could take effect. You can download it or delete the server copy below.",
          );
        } else {
          setInspectedOp(updated);
          setStatusMessage(
            updated.lifecycleState === "canceled" ? "Export canceled." : "Canceling export…",
          );
        }
        broadcastExportSync(workspaceId, operationId);
        void refreshRecentExports(operationId);
      } catch (err) {
        focusError(err instanceof Error ? err.message : "Could not cancel the export.");
      } finally {
        setCanceling(false);
      }
    },
    [canceling, focusError, refreshRecentExports, workspaceId],
  );

  const handleConfirmDeleteArtifact = useCallback(
    async (op: ExportOperationResponse) => {
      setDeleteDialogOp(null);
      if (deletingArtifact) return;
      setDeletingArtifact(true);
      setActionError(null);
      try {
        const updated = await deleteCsvExportArtifact(op.operationId);
        setInspectedOp(updated);
        setDownloadChallenge(null);
        setDownloadStartedNote(null);
        clearDownloadStepUpDraft(workspaceId);
        setStatusMessage("Server copy deleted.");
        broadcastExportSync(workspaceId, op.operationId);
        void refreshRecentExports(op.operationId);
      } catch (err) {
        focusError(err instanceof Error ? err.message : "Could not delete the server copy.");
      } finally {
        setDeletingArtifact(false);
      }
    },
    [deletingArtifact, focusError, refreshRecentExports, workspaceId],
  );

  const handleRetryFailedCategories = useCallback(
    (op: ExportOperationResponse) => {
      const availableSet = new Set(allAvailableKeys);
      const failedKeys = op.datasets
        .filter(
          (d) =>
            d.selectionOrigin === "selected" &&
            (d.outcomeStatus === "failed" || d.outcomeStatus === "skipped") &&
            availableSet.has(d.datasetKey),
        )
        .map((d) => d.datasetKey);
      if (failedKeys.length === 0) {
        focusError("None of the failed categories are currently selectable to retry.");
        return;
      }
      setSelectedKeys(failedKeys);
      setDisclosures(DEFAULT_DISCLOSURES);
      invalidateReviewAndVerification();
      chooseSectionRef.current?.scrollIntoView({ behavior: "auto" });
      void runPreviewForSelection(
        failedKeys,
        DEFAULT_DISCLOSURES,
        "Prepared a fresh retry preview for the failed categories with sensitive options reset to off. Verify to create a new snapshot.",
      );
    },
    [allAvailableKeys, focusError, invalidateReviewAndVerification, runPreviewForSelection],
  );

  const handleExportEverythingAgain = useCallback(
    (op: ExportOperationResponse) => {
      const availableSet = new Set(allAvailableKeys);
      const originalSelected = op.datasets
        .filter((d) => d.selectionOrigin === "selected" && availableSet.has(d.datasetKey))
        .map((d) => d.datasetKey);
      const nextKeys = originalSelected.length > 0 ? originalSelected : allAvailableKeys;
      if (nextKeys.length === 0) {
        focusError("No selectable record types are currently available.");
        return;
      }
      setSelectedKeys(nextKeys);
      setDisclosures(DEFAULT_DISCLOSURES);
      invalidateReviewAndVerification();
      chooseSectionRef.current?.scrollIntoView({ behavior: "auto" });
      void runPreviewForSelection(
        nextKeys,
        DEFAULT_DISCLOSURES,
        "Prepared a fresh full-selection preview with sensitive options reset to off. Verify to create a single comparable snapshot.",
      );
    },
    [allAvailableKeys, focusError, invalidateReviewAndVerification, runPreviewForSelection],
  );

  const handleStartNewExport = useCallback(() => {
    setPreview(null);
    setActionError(null);
    setDownloadStartedNote(null);
    chooseSectionRef.current?.scrollIntoView({ behavior: "auto" });
    setStatusMessage("Choose records below to prepare a new export.");
  }, []);

  const handlePrepareSubmit = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!catalog || !preview || submitting || uncertainKey) return;
      if (preview.requiresSensitiveAcknowledgement && !sensitiveAcknowledged) {
        focusError("Acknowledge the sensitive data disclosure before preparing this export.");
        return;
      }
      const key = requestKey ?? createExportRequestKey();
      setRequestKey(key);

      if (catalog.accessMode === "standalone") {
        if (!localConfirmed) {
          focusError("Confirm the local export checkbox before preparing this export.");
          return;
        }
        await submitAdmitWithProof({
          activeRequestKey: key,
          activePreview: preview,
          confirmLocal: true,
        });
        return;
      }

      setSubmitting(true);
      setActionError(null);
      try {
        const ch = await beginGenerateChallenge({
          requestKey: key,
          formatVersion: preview.formatVersion,
          datasets: selectedKeys,
          disclosures: effectiveDisclosures,
          sensitiveAcknowledged,
        });
        setChallenge(ch);
        setAwaitingStepUp(true);
        saveSessionDraft(workspaceId, {
          selectedKeys,
          disclosures: effectiveDisclosures,
          sensitiveAcknowledged,
          requestKey: key,
          challenge: ch,
          expectedSelectionDigest: preview.selectionDigest,
          savedAt: Date.now(),
        });
        markStepUpPending(ch.challengeId);
        const targetUrl =
          ch.reauthUrl ??
          `/auth/start?recent_challenge=${encodeURIComponent(ch.challengeId)}&return_to=${encodeURIComponent("/settings/data/export")}`;
        const popup = window.open(targetUrl, "epm-export-verify", "width=560,height=720");
        if (!popup) {
          setStatusMessage(
            "Popup blocked. Use the verification link below to continue in this tab or paste the verification grant after signing in.",
          );
        } else {
          setStatusMessage(
            "Complete fresh verification in the sign-in window to start your export.",
          );
        }
      } catch (err) {
        focusError(
          err instanceof ExportApiError || err instanceof Error
            ? err.message
            : "Could not start fresh verification.",
        );
      } finally {
        setSubmitting(false);
      }
    },
    [
      catalog,
      effectiveDisclosures,
      focusError,
      localConfirmed,
      preview,
      requestKey,
      selectedKeys,
      sensitiveAcknowledged,
      submitAdmitWithProof,
      submitting,
      uncertainKey,
      workspaceId,
    ],
  );

  if (popupBanner) {
    return (
      <div className="settings-page">
        <p role="status">{popupBanner}</p>
      </div>
    );
  }

  if (isDeniedOtherRole) {
    return (
      <div className="settings-page">
        <p>
          <Link to="/settings">← Back to Settings</Link>
        </p>
        <h2>Export CSV</h2>
        <section className="settings-card" data-testid="csv-export-denied">
          <p>CSV export is not available for your workspace role.</p>
        </section>
      </div>
    );
  }

  if (isAdminNotPrimary) {
    return (
      <div className="settings-page">
        <p>
          <Link to="/settings">← Back to Settings</Link>
        </p>
        <h2>Export CSV</h2>
        <section className="settings-card" data-testid="csv-export-admin-notice">
          <h3>Primary owner required</h3>
          <p>
            Only the workspace Primary can preview, generate, or download workspace CSV exports.
            Workspace Administrators do not have access to export estimates, history, or files.
          </p>
        </section>
      </div>
    );
  }

  const verificationUrl = challenge
    ? (challenge.reauthUrl ??
      `/auth/start?recent_challenge=${encodeURIComponent(challenge.challengeId)}&return_to=${encodeURIComponent("/settings/data/export")}`)
    : null;

  return (
    <div className="settings-page">
      <p>
        <Link to="/settings">← Back to Settings</Link>
      </p>
      <header className="settings-header">
        <h2>Export CSV</h2>
        <p className="ui-muted">
          Download a spreadsheet-readable ZIP copy of current committed business records for
          analysis, accountant handoff, or migration. For restoring this workspace, use an encrypted
          backup archive (<code>.epmb</code>) or verified recovery points instead.
        </p>
      </header>

      {loadingCatalog && <p role="status">Loading export catalog…</p>}

      {catalogError && (
        <div className="settings-card" role="alert">
          <p>{catalogError}</p>
          <button type="button" onClick={() => void loadCatalog()}>
            Retry loading catalog
          </button>
        </div>
      )}

      {catalog && (
        <>
          <section className="settings-card" data-testid="csv-export-coverage-banner">
            <h3>
              {catalog.coverageScope === "core_records"
                ? "Coverage: Core records (Release A)"
                : "Coverage: Full records"}
            </h3>
            <p>
              Includes committed current state for{" "}
              {availableCategories.map((c) => c.label).join(", ")}. Archived records and future
              scheduled commitments are included; audit logs, change history, and attachment file
              bytes are excluded.
            </p>
            {catalog.outstandingMilestoneBCategories.length > 0 && (
              <p className="ui-muted" data-testid="csv-export-milestone-b-list">
                Not yet included in Core records (planned in Milestone B):{" "}
                {catalog.outstandingMilestoneBCategories
                  .map(formatMilestoneCategoryName)
                  .join(", ")}
                .
              </p>
            )}
            {catalog.sourceReadOnlyWarning && (
              <p role="status">
                This workspace is currently in validated read-only mode. Exports will reflect the
                validated read-only snapshot.
              </p>
            )}
            {catalog.readBlockedModules.length > 0 && (
              <p role="alert">
                Some source modules are temporarily read-blocked (
                {catalog.readBlockedModules.join(", ")}). Datasets depending on those modules are
                withheld until the source is readable again.
              </p>
            )}
          </section>

          {uncertainKey && (
            <section className="settings-card" role="status" data-testid="csv-uncertain-submission">
              <h3>Checking previous submission</h3>
              <p>
                A previous export submission did not receive a response. Check its server status
                before starting a retry.
              </p>
              <button
                type="button"
                disabled={resolvingUncertain}
                onClick={() => void resolveUncertainSubmission(uncertainKey)}
              >
                {resolvingUncertain ? "Checking server status…" : "Check submission status"}
              </button>
            </section>
          )}

          {actionError && (
            <div
              ref={errorAlertRef}
              tabIndex={-1}
              role="alert"
              className="settings-card csv-export-error"
              data-testid="csv-export-error"
            >
              <p>{actionError}</p>
            </div>
          )}

          {statusMessage && (
            <div role="status" aria-live="polite" className="csv-export-status-note">
              <p>{statusMessage}</p>
            </div>
          )}

          {inspectedOp && isPendingExportState(inspectedOp.lifecycleState) && (
            <ActiveExportProgressPanel
              operation={inspectedOp}
              canceling={canceling}
              onCancel={(id) => void handleCancelOperation(id)}
            />
          )}

          {inspectedOp && !isPendingExportState(inspectedOp.lifecycleState) && (
            <ExportResultInspectionPanel
              operation={inspectedOp}
              accessMode={catalog.accessMode}
              datasetLabelByKey={datasetLabelByKey}
              nowMs={nowMs}
              downloading={downloading}
              downloadStartedNote={downloadStartedNote}
              downloadChallenge={
                downloadChallenge?.operationId === inspectedOp.operationId
                  ? downloadChallenge.challenge
                  : null
              }
              onDownload={(op) => void executeDownload(op)}
              onSubmitDownloadManualGrant={(op, grant) => void executeDownload(op, grant)}
              onRetryFailed={handleRetryFailedCategories}
              onExportEverythingAgain={handleExportEverythingAgain}
              onRequestDelete={(op) => setDeleteDialogOp(op)}
              onStartNew={handleStartNewExport}
            />
          )}

          <form
            method="POST"
            action="/api/hosted/exports/preview"
            aria-labelledby={formHeadingId}
            onSubmit={(event) => void handlePreviewSubmit(event)}
          >
            <section ref={chooseSectionRef} className="settings-card">
              <h3 id={formHeadingId}>1. Choose records</h3>
              <div className="settings-card-actions csv-export-toolbar">
                <button
                  type="button"
                  onClick={() => {
                    setSelectedKeys(allAvailableKeys);
                    setDisclosures(DEFAULT_DISCLOSURES);
                    invalidateReviewAndVerification("Selected all available record types.");
                  }}
                >
                  Select all available
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedKeys([]);
                    setDisclosures(DEFAULT_DISCLOSURES);
                    invalidateReviewAndVerification("Cleared record selection.");
                  }}
                >
                  Clear selection
                </button>
                {catalog.reusableSelection && catalog.reusableSelection.length > 0 && (
                  <button
                    type="button"
                    data-testid="csv-reuse-selection-btn"
                    onClick={handleReuseLastSelection}
                  >
                    Reuse last selection
                  </button>
                )}
              </div>

              {availableCategories.map((category) => (
                <CategorySelectionBlock
                  key={category.key}
                  category={category}
                  datasets={datasetsByCategory.get(category.key) ?? []}
                  selectedSet={selectedSet}
                  expanded={Boolean(expandedCategories[category.key])}
                  providerOptInAvailable={availableProviderOptInKeys.length > 0}
                  providerOptInEnabled={disclosures.includeProviderReferences}
                  onToggleCategory={toggleCategory}
                  onToggleDataset={toggleDataset}
                  onToggleExpanded={(key) =>
                    setExpandedCategories((prev) => ({ ...prev, [key]: !prev[key] }))
                  }
                  onToggleProviderOptIn={
                    category.key === "people" ? handleToggleProviderOptIn : undefined
                  }
                />
              ))}

              {(applicableLocalSwitches.privateNotes ||
                applicableLocalSwitches.communicationContent ||
                applicableLocalSwitches.unsentDrafts) && (
                <fieldset className="settings-card" data-testid="csv-sensitive-options">
                  <legend>Optional sensitive fields (off by default)</legend>
                  <p className="ui-muted">
                    These fields are excluded unless you explicitly enable them and acknowledge the
                    additional disclosure risk during review.
                  </p>
                  {applicableLocalSwitches.privateNotes && (
                    <div className="csv-export-checkbox-line">
                      <input
                        id="csv-opt-private-notes"
                        name="includePrivateNotes"
                        type="checkbox"
                        checked={disclosures.includePrivateNotes}
                        onChange={(event) => {
                          setDisclosures((prev) => ({
                            ...prev,
                            includePrivateNotes: event.target.checked,
                          }));
                          invalidateReviewAndVerification(
                            "Sensitive options changed; review again before preparing.",
                          );
                        }}
                      />
                      <label htmlFor="csv-opt-private-notes">Include private internal notes</label>
                    </div>
                  )}
                  {applicableLocalSwitches.communicationContent && (
                    <div className="csv-export-checkbox-line">
                      <input
                        id="csv-opt-comm-content"
                        name="includeCommunicationContent"
                        type="checkbox"
                        checked={disclosures.includeCommunicationContent}
                        onChange={(event) => {
                          setDisclosures((prev) => ({
                            ...prev,
                            includeCommunicationContent: event.target.checked,
                          }));
                          invalidateReviewAndVerification(
                            "Sensitive options changed; review again before preparing.",
                          );
                        }}
                      />
                      <label htmlFor="csv-opt-comm-content">Include message bodies</label>
                    </div>
                  )}
                  {applicableLocalSwitches.unsentDrafts && (
                    <div className="csv-export-checkbox-line">
                      <input
                        id="csv-opt-unsent-drafts"
                        name="includeUnsentDrafts"
                        type="checkbox"
                        checked={disclosures.includeUnsentDrafts}
                        onChange={(event) => {
                          setDisclosures((prev) => ({
                            ...prev,
                            includeUnsentDrafts: event.target.checked,
                          }));
                          invalidateReviewAndVerification(
                            "Sensitive options changed; review again before preparing.",
                          );
                        }}
                      />
                      <label htmlFor="csv-opt-unsent-drafts">Include unsent message drafts</label>
                    </div>
                  )}
                </fieldset>
              )}

              <div className="settings-card-actions">
                <button
                  type="submit"
                  className="primary-action"
                  disabled={selectedKeys.length === 0 || previewLoading}
                  data-testid="csv-review-btn"
                >
                  {previewLoading ? "Preparing review…" : "Review export"}
                </button>
              </div>
            </section>
          </form>

          {preview && (
            <form
              method="POST"
              action="/api/hosted/exports"
              aria-labelledby={reviewHeadingId}
              onSubmit={(event) => void handlePrepareSubmit(event)}
              data-testid="csv-export-review"
            >
              <section className="settings-card">
                <h3 id={reviewHeadingId}>2. Review and verify</h3>
                <p className="ui-muted">
                  Counts below are estimates only until the export snapshot is captured.
                  {preview.estimatedAtUtc ? ` Estimated at ${preview.estimatedAtUtc}.` : ""}
                </p>

                {preview.warnings.length > 0 && (
                  <div role="status" className="csv-export-warnings">
                    {preview.warnings.map((warning) => (
                      <p key={warning}>{warning}</p>
                    ))}
                  </div>
                )}

                <PreviewRowList heading="Chosen records" items={preview.selectedDatasets} />
                <PreviewRowList
                  heading="Automatically required reference rows"
                  items={preview.requiredDependencies}
                />

                {preview.blockedDatasets.length > 0 && (
                  <div className="csv-export-review-group" data-testid="csv-blocked-list">
                    <h4>Omitted or unavailable records</h4>
                    <ul>
                      {preview.blockedDatasets.map((item) => (
                        <li key={item.datasetKey}>
                          <strong>{item.label}</strong> ({item.datasetKey}) — {item.reasonCode}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="csv-export-disclaimers" data-testid="csv-disclaimers">
                  <h4>Before you download</h4>
                  <ul>
                    {preview.disclaimers.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>

                {preview.requiresSensitiveAcknowledgement && anySensitiveSelected && (
                  <fieldset className="settings-card" data-testid="csv-sensitive-ack-group">
                    <legend>Sensitive data acknowledgement required</legend>
                    <div className="csv-export-checkbox-line">
                      <input
                        id="csv-sensitive-ack"
                        name="sensitiveAcknowledged"
                        type="checkbox"
                        required
                        checked={sensitiveAcknowledged}
                        onChange={(event) => {
                          setSensitiveAcknowledged(event.target.checked);
                          setChallenge(null);
                          setAwaitingStepUp(false);
                        }}
                      />
                      <label htmlFor="csv-sensitive-ack">
                        I understand this unencrypted CSV ZIP will include the selected sensitive
                        fields and personal contact details.
                      </label>
                    </div>
                  </fieldset>
                )}

                {catalog.accessMode === "standalone" && (
                  <fieldset className="settings-card" data-testid="csv-local-confirm-group">
                    <legend>Local export confirmation</legend>
                    <div className="csv-export-checkbox-line">
                      <input
                        id="csv-local-confirm"
                        name="localConfirmed"
                        type="checkbox"
                        required
                        checked={localConfirmed}
                        onChange={(event) => setLocalConfirmed(event.target.checked)}
                      />
                      <label htmlFor="csv-local-confirm">
                        Confirm preparing this unencrypted CSV export for this local workspace.
                      </label>
                    </div>
                  </fieldset>
                )}

                <div className="settings-card-actions">
                  <button
                    type="submit"
                    className="primary-action"
                    disabled={
                      submitting ||
                      Boolean(uncertainKey) ||
                      (preview.requiresSensitiveAcknowledgement && !sensitiveAcknowledged) ||
                      (catalog.accessMode === "standalone" && !localConfirmed)
                    }
                    data-testid="csv-prepare-btn"
                  >
                    {submitting
                      ? "Preparing…"
                      : catalog.accessMode === "hosted"
                        ? "Verify and prepare export"
                        : "Prepare export"}
                  </button>
                </div>

                {awaitingStepUp && challenge && verificationUrl && (
                  <div className="settings-card" data-testid="csv-step-up-panel">
                    <h4>Fresh verification required</h4>
                    <p>Complete fresh sign-in verification for this exact export request.</p>
                    <div className="settings-card-actions">
                      <button
                        type="button"
                        onClick={() => {
                          markStepUpPending(challenge.challengeId);
                          window.open(verificationUrl, "epm-export-verify", "width=560,height=720");
                        }}
                      >
                        Open verification window
                      </button>
                      <a
                        href={verificationUrl}
                        onClick={() => markStepUpPending(challenge.challengeId)}
                      >
                        Continue verification in this tab
                      </a>
                    </div>
                    <div className="settings-field-row">
                      <label htmlFor="csv-manual-grant">Verification grant (manual fallback)</label>
                      <input
                        id="csv-manual-grant"
                        name="recentAuthGrant"
                        type="text"
                        autoCorrect="off"
                        autoCapitalize="none"
                        spellCheck={false}
                        value={manualGrant}
                        onChange={(event) => setManualGrant(event.target.value)}
                      />
                    </div>
                    <div className="settings-card-actions">
                      <button
                        type="button"
                        disabled={submitting || manualGrant.trim().length < 16}
                        onClick={() => {
                          if (!requestKey) return;
                          void submitAdmitWithProof({
                            activeRequestKey: requestKey,
                            activePreview: preview,
                            recentAuthGrant: manualGrant.trim(),
                          });
                        }}
                      >
                        Submit verification grant
                      </button>
                    </div>
                  </div>
                )}
              </section>
            </form>
          )}

          <RecentExportsPanel
            operations={recentOperations}
            selectedOperationId={inspectedOp?.operationId ?? null}
            nowMs={nowMs}
            loading={loadingHistory}
            onSelectOperation={(id) => void inspectOperationById(id)}
            onRefresh={() => void refreshRecentExports(inspectedOp?.operationId ?? null)}
          />

          <DeleteServerCopyDialog
            operation={deleteDialogOp}
            deleting={deletingArtifact}
            onConfirmDelete={(op) => void handleConfirmDeleteArtifact(op)}
            onDismiss={() => setDeleteDialogOp(null)}
          />
        </>
      )}
    </div>
  );
}

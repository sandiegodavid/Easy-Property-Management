import {
  useEffect,
  useId,
  useLayoutEffect,
  useState,
  type ReactNode,
  createContext,
  useContext,
} from "react";
import { LocalPlan } from "../workflows/portfolio-status";
import { api } from "@epm/contracts";
import { Link } from "react-router-dom";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "./workspace-gate";
import { hasMemberCapability } from "./capabilities";
import { hostedMode, managedHostedMode } from "./hosted-session-state";
import { HostedSettings } from "./hosted-settings";
import { LocalWorkspaceIntegrity } from "./local-integrity";
import {
  defaultOrder,
  destination,
  orderedNavigationDestinations,
  selectMobileNavigationDestinations,
} from "./destinations";
import { mutation, MutationFailure } from "../shared/mutations";
import {
  appearanceKey,
  applyAppearance,
  preferredAppearance,
  saveAppearance,
  systemDarkScheme,
  type Appearance,
} from "./theme";
import {
  homeRefreshChoices,
  homeRefreshKey,
  preferredHomeRefresh,
  saveHomeRefresh,
  type HomeRefreshMinutes,
} from "./home-refresh";

type Preferences = components["schemas"]["PreferenceResponse"];
type Command = components["schemas"]["PreferenceInput"];
const defaults: Preferences = {
  appearance: "light",
  destinationOrder: defaultOrder,
  hiddenDestinationIds: [],
  revision: 0,
  updatedAt: null,
};
const PreferenceContext = createContext<ReturnType<typeof usePreferenceState> | null>(null);

function usePreferenceState() {
  const { bootstrap, scope } = useWorkspace();
  const [saved, setSaved] = useState(bootstrap.preferences);
  const [draft, setDraft] = useState(bootstrap.preferences ?? defaults);
  const [appearance, setAppearance] = useState(preferredAppearance);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const [conflict, setConflict] = useState(false);
  const [attempt, setAttempt] = useState<Command | null>(null);
  const [homeRefreshMinutes, setHomeRefresh] = useState(preferredHomeRefresh);
  const [homeRefreshMessage, setHomeRefreshMessage] = useState("");
  useEffect(() => {
    const changed = (event: StorageEvent) => {
      if (event.key === homeRefreshKey || event.key === null)
        setHomeRefresh(preferredHomeRefresh());
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, []);
  function setHomeRefreshMinutes(minutes: HomeRefreshMinutes) {
    setHomeRefresh(minutes);
    setHomeRefreshMessage(
      saveHomeRefresh(minutes)
        ? "Home refresh preference saved for this browser."
        : "Home refresh changed for this session, but could not be saved in this browser.",
    );
  }
  const writable =
    scope.workspaceCanWrite &&
    bootstrap.preferencesState === "available" &&
    saved !== null &&
    bootstrap.capabilities.includes("operator.preferences") &&
    hasMemberCapability(bootstrap, "preferences.self.write");
  useLayoutEffect(() => {
    const updateTheme = () => applyAppearance(appearance);
    updateTheme();
    if (appearance !== "system") return;
    const scheme = window.matchMedia(systemDarkScheme);
    scheme.addEventListener("change", updateTheme);
    return () => scheme.removeEventListener("change", updateTheme);
  }, [appearance]);

  useEffect(() => {
    const changed = (event: StorageEvent) => {
      if (event.key === appearanceKey || event.key === null) setAppearance(preferredAppearance());
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, []);

  function changeAppearance(value: Appearance) {
    setAppearance(value);
    saveAppearance(value);
  }

  async function save() {
    if (!writable || pending || conflict) return;
    scope.requirePreferenceWrite();
    const command = attempt ?? {
      appearance: appearance === "system" ? draft.appearance : appearance,
      destinationOrder: draft.destinationOrder,
      hiddenDestinationIds: draft.hiddenDestinationIds,
      expectedRevision: saved.revision,
      idempotencyKey: crypto.randomUUID(),
    };
    setAttempt(command);
    setPending(true);
    setMessage("");
    try {
      const result = await mutation(() => api.PUT("/api/operator/preferences", { body: command }));
      scope.requirePreferenceWrite();
      setSaved(result);
      setDraft(result);
      setAttempt(null);
      setMessage("Preferences saved.");
    } catch (error) {
      if (error instanceof MutationFailure && error.status === 409) {
        setConflict(true);
        setAttempt(null);
        setMessage(
          "Preferences changed in another window. Your choices are preserved. Load current preferences before applying them again.",
        );
      } else if (error instanceof MutationFailure && !error.outcomeUnknown) {
        setAttempt(null);
        setMessage(error.problem.message);
      } else {
        setMessage("Save outcome unknown. Retry the same request before making more changes.");
      }
    } finally {
      setPending(false);
    }
  }

  async function loadCurrent() {
    setPending(true);
    try {
      const result = await api.GET("/api/operator/preferences");
      if (!result.data) throw new Error("Unavailable");
      setSaved(result.data);
      setConflict(false);
      setMessage(
        "Current revision loaded. Your choices are preserved; review and save to apply them.",
      );
    } catch {
      setMessage("Current preferences could not be loaded. Your choices are preserved.");
    } finally {
      setPending(false);
    }
  }
  function restoreDefaults() {
    setDraft({ ...defaults, revision: saved?.revision ?? draft.revision });
    setAttempt(null);
    setConflict(false);
    changeAppearance("system");
    setHomeRefreshMinutes(5);
    setMessage("Defaults loaded. Click Save preferences to apply.");
  }

  const hasUnsavedChanges =
    saved !== null &&
    (draft.destinationOrder.join(",") !== saved.destinationOrder.join(",") ||
      draft.hiddenDestinationIds.join(",") !== saved.hiddenDestinationIds.join(","));

  return {
    draft,
    setDraft,
    appearance,
    changeAppearance,
    writable,
    pending,
    message,
    conflict,
    attempt,
    hasUnsavedChanges,
    save,
    loadCurrent,
    restoreDefaults,
    homeRefreshMinutes,
    setHomeRefreshMinutes,
    homeRefreshMessage,
  };
}

export function PreferencesProvider({ children }: { children: ReactNode }) {
  const value = usePreferenceState();
  return <PreferenceContext.Provider value={value}>{children}</PreferenceContext.Provider>;
}
export function usePreferences() {
  const value = useContext(PreferenceContext);
  if (!value) throw new Error("Preferences provider is required.");
  return value;
}

export function PreferenceSettings() {
  const { bootstrap } = useWorkspace();
  const previewTitleId = useId();
  const {
    draft,
    setDraft,
    appearance,
    changeAppearance,
    writable,
    pending,
    message,
    conflict,
    attempt,
    hasUnsavedChanges,
    save,
    loadCurrent,
    restoreDefaults,
    homeRefreshMinutes,
    setHomeRefreshMinutes,
    homeRefreshMessage,
  } = usePreferences();
  const editable = writable && !pending && !attempt;
  const middle = draft.destinationOrder.filter((id) => !destination(id)?.fixed);
  const mobilePreview = selectMobileNavigationDestinations(
    orderedNavigationDestinations(draft.destinationOrder, bootstrap.capabilities),
    draft.hiddenDestinationIds,
    draft.destinationOrder,
  );
  function move(index: number, delta: number) {
    const order = [...middle];
    const item = order.splice(index, 1)[0];
    if (!item) return;
    order.splice(index + delta, 0, item);
    setDraft({ ...draft, destinationOrder: ["home", ...order, "settings"] });
  }
  return (
    <div className="settings-page">
      <header className="settings-header">
        <h2>Appearance and navigation</h2>
        <nav className="settings-links" aria-label="Settings sections">
          <ul>
            {(managedHostedMode() || Boolean(bootstrap.currentMember)) && (
              <li>
                <Link to="/settings/team">Team</Link>
              </li>
            )}
            {(!hostedMode() ||
              hasMemberCapability(bootstrap, "workspace.export.csv") ||
              bootstrap.currentMember?.role === "administrator") && (
              <li>
                <Link to="/settings/data/export">Export CSV</Link>
              </li>
            )}
            <li>
              <Link to="/settings/provider-categories">Provider categories</Link>
            </li>
            {!hostedMode() && (
              <li>
                <Link to="/settings/ai">AI assistance</Link>
              </li>
            )}
          </ul>
        </nav>
      </header>
      {managedHostedMode() && <HostedSettings />}
      {!hostedMode() && <LocalPlan />}
      {!hostedMode() && <LocalWorkspaceIntegrity />}
      {!writable && (
        <p className="settings-notice" role="status">
          Preference editing requires available preferences and workspace write access.
        </p>
      )}
      <fieldset className="settings-card">
        <legend>Appearance</legend>
        <div className="settings-radio-row">
          {(["system", "light", "dark"] as const).map((option) => (
            <label key={option}>
              <input
                type="radio"
                name="appearance"
                checked={appearance === option}
                onChange={() => changeAppearance(option)}
              />
              {option === "system"
                ? "Use system appearance"
                : option === "light"
                  ? "Light"
                  : "Dark"}
            </label>
          ))}
        </div>
        <p className="ui-muted">Appearance is saved automatically for this browser.</p>
      </fieldset>
      <fieldset className="settings-card">
        <legend>Home</legend>
        <div className="settings-field-row">
          <label htmlFor="home-refresh-frequency">Automatic refresh</label>
          <select
            id="home-refresh-frequency"
            name="homeRefreshMinutes"
            value={homeRefreshMinutes}
            onChange={(event) => {
              const minutes = homeRefreshChoices.find(
                (value) => value === Number(event.target.value),
              );
              if (minutes !== undefined) setHomeRefreshMinutes(minutes);
            }}
            aria-describedby="home-refresh-help"
          >
            {homeRefreshChoices.map((minutes) => (
              <option key={minutes} value={minutes}>
                Every {minutes} {minutes === 1 ? "minute" : "minutes"}
                {minutes === 5 ? " (default)" : ""}
              </option>
            ))}
          </select>
        </div>
        <p id="home-refresh-help" className="ui-muted">
          This refresh interval saves automatically for this browser. Home refreshes at this
          interval while open. Needs action may update sooner when a deadline or follow-up becomes
          due.
        </p>
        {homeRefreshMessage && <p role="status">{homeRefreshMessage}</p>}
      </fieldset>
      <fieldset className="settings-card" disabled={!editable}>
        <legend>Navigation</legend>
        <p className="ui-muted">
          Home and Settings stay accessible. Hidden destinations remain in More and contextual
          links; hiding them does not hide obligations. On phones, the bottom bar pins Home plus
          Properties, Money, and Maintenance by default, or your first three visible destinations
          once reordered.
        </p>
        <div className="settings-mobile-preview">
          <p id={previewTitleId} className="settings-mobile-preview-title">
            Phone bottom bar preview
          </p>
          <div
            className="settings-mobile-preview-slots"
            role="group"
            aria-labelledby={previewTitleId}
          >
            {mobilePreview.pinned.map((item) => (
              <span key={item.id} className="settings-mobile-preview-slot">
                {item.label}
              </span>
            ))}
            <span className="settings-mobile-preview-slot settings-mobile-preview-more">More</span>
          </div>
        </div>
        <ol className="settings-nav-list">
          {middle.map((id, index) => (
            <li key={id} className="settings-nav-item">
              <label>
                <input
                  type="checkbox"
                  checked={!draft.hiddenDestinationIds.includes(id)}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      hiddenDestinationIds: event.target.checked
                        ? draft.hiddenDestinationIds.filter((item) => item !== id)
                        : [...draft.hiddenDestinationIds, id],
                    })
                  }
                />
                {destination(id)?.label}
              </label>
              <span className="settings-nav-order">
                <button
                  type="button"
                  aria-label={`Move ${destination(id)?.label} up`}
                  disabled={index === 0}
                  onClick={() => move(index, -1)}
                >
                  Up
                </button>
                <button
                  type="button"
                  aria-label={`Move ${destination(id)?.label} down`}
                  disabled={index === middle.length - 1}
                  onClick={() => move(index, 1)}
                >
                  Down
                </button>
              </span>
            </li>
          ))}
        </ol>
      </fieldset>
      <div className="settings-save-bar">
        <p className="ui-muted">
          {hasUnsavedChanges
            ? "You have unsaved navigation changes. Click Save preferences to apply them."
            : "Use Save preferences to save your navigation choices."}
        </p>
        <div className="settings-card-actions">
          <button
            type="button"
            className="primary-action"
            disabled={!writable || pending || conflict}
            onClick={() => void save()}
          >
            {pending ? "Saving…" : attempt ? "Retry save" : "Save preferences"}
          </button>
          <button type="button" disabled={!editable} onClick={restoreDefaults}>
            Restore defaults
          </button>
          {conflict && (
            <button type="button" disabled={pending} onClick={() => void loadCurrent()}>
              Load current preferences
            </button>
          )}
        </div>
        {message && <p role="status">{message}</p>}
      </div>
    </div>
  );
}

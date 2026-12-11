export type Appearance = "system" | "light" | "dark";

// The old key also stored automatic defaults, so it cannot identify an explicit choice.
export const appearanceKey = "epm.appearance.override";
export const systemDarkScheme = "(prefers-color-scheme: dark)";

export function preferredAppearance(): Appearance {
  try {
    const stored = localStorage.getItem(appearanceKey);
    return stored === "light" || stored === "dark" ? stored : "system";
  } catch {
    return "system";
  }
}

export function applyAppearance(appearance: Appearance) {
  const theme =
    appearance === "system"
      ? window.matchMedia(systemDarkScheme).matches
        ? "dark"
        : "light"
      : appearance;
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
}

export function saveAppearance(appearance: Appearance) {
  try {
    if (appearance === "system") localStorage.removeItem(appearanceKey);
    else localStorage.setItem(appearanceKey, appearance);
  } catch {
    // Appearance still applies when the browser does not allow persistent storage.
  }
}

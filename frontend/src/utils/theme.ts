/**
 * Persisted light/dark/system theme preference helper (T144, US-02 / US-16).
 *
 * Follows Modern Web Guidance (`dark-mode` guide):
 * - Applies `color-scheme` and `.dark` directly on `document.documentElement` (`:root`)
 *   so scrollbars, native date/time pickers, and canvas adapt without FOUC.
 * - Persists user choice (`"system" | "light" | "dark"`) in `localStorage`.
 * - Listens to `prefers-color-scheme` media changes while `"system"` is selected.
 */

export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "bodyshift_theme";
const THEME_CHANGE_EVENT = "bodyshift:theme-change";

export function isThemePreference(value: unknown): value is ThemePreference {
  return value === "system" || value === "light" || value === "dark";
}

export function getStoredThemePreference(): ThemePreference {
  if (typeof window === "undefined") {
    return "system";
  }
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isThemePreference(raw) ? raw : "system";
  } catch {
    return "system";
  }
}

export function getSystemPrefersDark(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function resolveEffectiveTheme(
  preference: ThemePreference,
  systemPrefersDark: boolean = getSystemPrefersDark()
): ResolvedTheme {
  if (preference === "dark") {
    return "dark";
  }
  if (preference === "light") {
    return "light";
  }
  return systemPrefersDark ? "dark" : "light";
}

export function applyThemePreference(
  preference: ThemePreference
): ResolvedTheme {
  const effective = resolveEffectiveTheme(preference);
  if (typeof document !== "undefined") {
    const root = document.documentElement;
    root.classList.toggle("dark", effective === "dark");
    root.dataset.theme = preference;
    root.style.colorScheme = effective;
  }
  return effective;
}

export function setThemePreference(
  preference: ThemePreference
): ResolvedTheme {
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, preference);
    } catch {
      // Ignore storage quota or private-mode errors gracefully.
    }
  }
  const effective = applyThemePreference(preference);
  if (typeof window !== "undefined") {
    window.dispatchEvent(
      new CustomEvent(THEME_CHANGE_EVENT, {
        detail: { preference, effective },
      })
    );
  }
  return effective;
}

/**
 * Apply stored theme immediately and keep `system` mode synced with OS changes.
 */
export function initThemeSync(): () => void {
  applyThemePreference(getStoredThemePreference());

  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return () => {};
  }

  const mql = window.matchMedia("(prefers-color-scheme: dark)");
  const onMediaChange = () => {
    if (getStoredThemePreference() === "system") {
      applyThemePreference("system");
    }
  };

  if (typeof mql.addEventListener === "function") {
    mql.addEventListener("change", onMediaChange);
    return () => mql.removeEventListener("change", onMediaChange);
  }
  return () => {};
}

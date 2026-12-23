import { useSyncExternalStore } from "react";
import { kitFor, loadKit, needsKit } from "../systems";
import type { Kit } from "../systems/kit";
import { DEFAULT_THEME, THEMES, type ResolvedMode, type ThemeId, type ThemeMode } from "./themes";

/*
 * The chosen theme and mode, saved on this device and set on <html> as data-look and data-theme.
 * boot.js sets the same two attributes before the page paints; from then on this file owns them.
 */
const LOOK_KEY = "chavanni_look";
const MODE_KEY = "chavanni_theme";

export interface ThemeState {
  theme: ThemeId;
  mode: ThemeMode;
  /** What "system" means right now. */
  resolved: ResolvedMode;
  /** Changes whenever any colour does; charts redraw on it. */
  key: string;
  /** The theme's own components, for a theme that brings them; null when it uses ours. */
  kit: Kit | null;
}

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function save(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage is full or blocked: the choice lasts until the page closes.
  }
}

const asTheme = (v: string | null): ThemeId => THEMES.find((t) => t.id === v)?.id ?? DEFAULT_THEME;
const asMode = (v: string | null): ThemeMode => (v === "light" || v === "dark" ? v : "system");
const darkQuery = () => window.matchMedia?.("(prefers-color-scheme: dark)");

let state: ThemeState | null = null;
const listeners = new Set<() => void>();

function apply(theme: ThemeId, mode: ThemeMode) {
  const resolved: ResolvedMode = mode === "system" ? (darkQuery()?.matches ? "dark" : "light") : mode;
  const key = `${theme}-${resolved}`;
  const kit = kitFor(theme);
  if (state && state.mode === mode && state.key === key && state.kit === kit) return;
  const before = state?.kit;
  state = { theme, mode, resolved, key, kit };

  // The page changes before React hears about it, so a chart that redraws reads the new colours.
  const root = document.documentElement;
  root.setAttribute("data-look", theme);
  root.setAttribute("data-theme", resolved);
  if (before && before !== kit) root.classList.remove(before.scope);
  if (kit) root.classList.add(kit.scope);
  // A phone's status bar and an installed app's title bar take the page's colour.
  const surface = getComputedStyle(root).getPropertyValue("--cv-surface").trim();
  if (surface) document.querySelector('meta[name="theme-color"]')?.setAttribute("content", surface);

  listeners.forEach((tell) => tell());
}

function current(): ThemeState {
  if (!state) apply(asTheme(read(LOOK_KEY)), asMode(read(MODE_KEY)));
  return state!;
}

/*
 * A theme with its own components waits for them, so the page never shows half of one. The last
 * choice wins if someone tries several quickly. If the download fails, the theme still applies, in
 * its colours and type, on our components.
 */
let wanted: ThemeId | null = null;
let wantedMode: ThemeMode = "system";
function show(theme: ThemeId, mode: ThemeMode) {
  wanted = theme;
  wantedMode = mode;
  if (!needsKit(theme)) return apply(theme, mode);
  void loadKit(theme)
    .catch(() => {})
    .then(() => wanted === theme && apply(theme, wantedMode));
}

/**
 * Fetches the saved theme's components. main.tsx waits for this before the first render, but not for
 * long: on a slow connection the page opens on our components and changes over when they arrive.
 */
export async function prepareTheme(): Promise<void> {
  const theme = asTheme(read(LOOK_KEY));
  const arrived = loadKit(theme)
    .catch(() => {})
    .then(() => {
      if (state?.theme === theme) apply(theme, state.mode);
    });
  await Promise.race([arrived, new Promise((done) => setTimeout(done, 1500))]);
}

const reread = () => show(asTheme(read(LOOK_KEY)), asMode(read(MODE_KEY)));
const systemChanged = () => apply(current().theme, current().mode);
// Another tab changed it. A null key means the storage was cleared.
const otherTab = (e: StorageEvent) => {
  if (e.key === null || e.key === LOOK_KEY || e.key === MODE_KEY) reread();
};

function subscribe(tell: () => void) {
  if (listeners.size === 0) {
    darkQuery()?.addEventListener("change", systemChanged);
    window.addEventListener("storage", otherTab);
  }
  listeners.add(tell);
  return () => {
    listeners.delete(tell);
    if (listeners.size === 0) {
      darkQuery()?.removeEventListener("change", systemChanged);
      window.removeEventListener("storage", otherTab);
    }
  };
}

export function setTheme(theme: ThemeId) {
  save(LOOK_KEY, theme);
  show(theme, current().mode);
}

export function setThemeMode(mode: ThemeMode) {
  save(MODE_KEY, mode);
  wantedMode = mode;
  apply(current().theme, mode);
}

/** The theme in use. Any component can call this; they all see the same one. */
export function useTheme(): ThemeState {
  return useSyncExternalStore(subscribe, current);
}

/** The theme's own components, or null. For code outside a component, read it at render time. */
export const currentKit = (): Kit | null => current().kit;

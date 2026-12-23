import type { ThemeId } from "../theme/themes";
import type { Kit } from "./kit";

/*
 * Themes that come with their own components. Each is a separate download (code and stylesheet),
 * fetched the first time the theme is chosen, so the other themes never pay for it.
 */
const loaders: Partial<Record<ThemeId, () => Promise<{ kit: Kit }>>> = {
  glaze: () => import("./glaze/kit"),
  quartz: () => import("./quartz/kit"),
  sodium: () => import("./sodium/kit"),
  lime: () => import("./lime/kit"),
};

const loaded: Partial<Record<ThemeId, Kit>> = {};

export const needsKit = (theme: ThemeId) => theme in loaders && !loaded[theme];
export const kitFor = (theme: ThemeId): Kit | null => loaded[theme] ?? null;

const loading: Partial<Record<ThemeId, Promise<void>>> = {};

/** One download at a time per theme. A failed one is forgotten, so choosing the theme again retries. */
export function loadKit(theme: ThemeId): Promise<void> {
  const load = loaders[theme];
  if (!load || loaded[theme]) return Promise.resolve();
  return (loading[theme] ??= load()
    .then((system) => {
      loaded[theme] = system.kit;
    })
    .finally(() => {
      delete loading[theme];
    }));
}

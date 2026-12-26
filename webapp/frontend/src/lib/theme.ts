import { useSyncExternalStore } from "react";
import { THEME_KEY } from "./theme-script";

export type Theme = "light" | "dark";
const CHANGED = "theme-changed";
const root = () => document.documentElement.classList;
const system = () => window.matchMedia("(prefers-color-scheme: dark)");
const chosen = () => { try { return localStorage.getItem(THEME_KEY); } catch { return null; } };

export function setTheme(theme: Theme) {
  try { localStorage.setItem(THEME_KEY, theme); } catch { /* storage is blocked: it lasts until the page is closed */ }
  root().toggle("dark", theme === "dark");
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(notify: () => void) {
  // Another tab changed it, or the system did and nothing was chosen here.
  const sync = () => { const theme = chosen(); root().toggle("dark", theme ? theme === "dark" : system().matches); notify(); };
  const media = system();
  window.addEventListener("storage", sync);
  media.addEventListener("change", sync);
  window.addEventListener(CHANGED, notify);
  return () => { window.removeEventListener("storage", sync); media.removeEventListener("change", sync); window.removeEventListener(CHANGED, notify); };
}

/** The colours in use. Until one is chosen, the app follows the system. */
export const useTheme = (): Theme => useSyncExternalStore(subscribe, () => (root().contains("dark") ? "dark" : "light"), () => "light");

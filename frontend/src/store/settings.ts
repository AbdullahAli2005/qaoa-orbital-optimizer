/** Client-side preferences (Zustand, persisted to localStorage). */
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

export type Theme = "light" | "dark" | "system";

interface SettingsState {
  theme: Theme;
  /** Sent as X-API-Key on write requests when the backend sets API_KEY. */
  apiKey: string;
  setTheme: (theme: Theme) => void;
  setApiKey: (key: string) => void;
}

function safeStorage(): Storage {
  try {
    const probe = "__probe__";
    window.localStorage.setItem(probe, probe);
    window.localStorage.removeItem(probe);
    return window.localStorage;
  } catch {
    const mem = new Map<string, string>();
    return {
      get length() {
        return mem.size;
      },
      clear: () => mem.clear(),
      getItem: (k) => mem.get(k) ?? null,
      key: (i) => [...mem.keys()][i] ?? null,
      removeItem: (k) => void mem.delete(k),
      setItem: (k, v) => void mem.set(k, v),
    };
  }
}

export const useSettings = create<SettingsState>()(
  persist(
    (set) => ({
      theme: "system",
      apiKey: "",
      setTheme: (theme) => set({ theme }),
      setApiKey: (apiKey) => set({ apiKey: apiKey.trim() }),
    }),
    { name: "qaoa-settings", storage: createJSONStorage(safeStorage) },
  ),
);

/** Apply the theme to <html> (class-based dark mode). */
export function applyTheme(theme: Theme): void {
  const dark =
    theme === "dark" ||
    (theme === "system" && window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", Boolean(dark));
}

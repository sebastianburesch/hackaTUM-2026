/** Theme switch (light/dark) – same mechanism as the reference design: `data-theme` on <html>, persisted. */
import { useCallback, useEffect, useState } from "react";

export type Theme = "light" | "dark";

function current(): Theme {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export function useTheme(): [Theme, (theme: Theme) => void] {
  const [theme, setThemeState] = useState<Theme>(() => (typeof document === "undefined" ? "light" : current()));
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("repomonitor-theme", theme);
    } catch {
      /* private mode */
    }
  }, [theme]);
  return [theme, useCallback((next: Theme) => setThemeState(next), [])];
}

/** Read a design token at runtime (for canvas/ECharts which cannot use CSS classes). */
export function token(name: string): string {
  if (typeof document === "undefined") return "";
  return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
}

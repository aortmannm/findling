/**
 * Light, dark, or whatever the system says. The choice lives in this browser only.
 *
 * src/app.html applies a stored choice before the first paint, so there is no flash;
 * keep its inline script in step with `apply` below (key, values, colours).
 */

import { tellTheme } from "./nativeApp.ts";

export type ThemeChoice = "system" | "light" | "dark";

export const THEMES: { value: ThemeChoice; label: string; icon: "monitor" | "sun" | "moon" }[] = [
  { value: "system", label: "System", icon: "monitor" },
  { value: "light", label: "Light", icon: "sun" },
  { value: "dark", label: "Dark", icon: "moon" },
];

const KEY = "findling.theme";
/** The browser bar colour per theme: tokens.css --bg. */
const BAR = { light: "#f5f6f7", dark: "#0f1316" } as const;

function parse(value: string | null): ThemeChoice {
  return value === "light" || value === "dark" ? value : "system";
}

function stored(): ThemeChoice {
  try {
    return parse(localStorage.getItem(KEY));
  } catch {
    return "system";
  }
}

function apply(choice: ThemeChoice): void {
  const root = document.documentElement;
  if (choice === "system") delete root.dataset.theme;
  else root.dataset.theme = choice;
  for (const meta of document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')) {
    const scheme = meta.media.includes("dark") ? "dark" : "light";
    meta.content = BAR[choice === "system" ? scheme : choice];
  }
  tellTheme(isDark(choice));
}

function isDark(choice: ThemeChoice): boolean {
  if (choice !== "system") return choice === "dark";
  return matchMedia("(prefers-color-scheme: dark)").matches;
}

class Theme {
  choice = $state<ThemeChoice>(typeof localStorage === "undefined" ? "system" : stored());

  constructor() {
    if (typeof window === "undefined") return;
    // Another tab changed it.
    window.addEventListener("storage", (event) => {
      if (event.key !== KEY) return;
      this.choice = parse(event.newValue);
      apply(this.choice);
    });
    // src/app.html applied the stored choice; the Android app still needs to hear it.
    tellTheme(isDark(this.choice));
  }

  set(choice: ThemeChoice): void {
    this.choice = choice;
    apply(choice);
    try {
      if (choice === "system") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, choice);
    } catch {
      // no storage: this page only
    }
  }

  /** System → Light → Dark → System. */
  next(): ThemeChoice {
    const at = THEMES.findIndex((t) => t.value === this.choice);
    return THEMES[(at + 1) % THEMES.length]?.value ?? "system";
  }
}

export const theme = new Theme();

/**
 * How a result opens: never inside Findling. On Android an installed web app would show
 * outside links in an in-app tab, so links go through intent URLs instead: to the
 * service's own app when it has one (with the web page as fallback), else to the
 * browser chosen on this phone (Account → Open links in). That browser hands a link on
 * to an installed web app whose scope covers it. A web page can't read the system's
 * default browser, so the choice starts as the browser Findling runs in. Elsewhere
 * (desktop, iOS) a new tab does the job.
 */

export interface AppLink {
  url: string;
  /** null: from older servers, which marked installed web apps this way. */
  android_package: string | null;
}

export interface Linkable {
  /** null: the source has no link for this item; show it without one. */
  url: string | null;
  app?: AppLink | null;
}

/** A result that opens somewhere. */
export type Linked = Linkable & { url: string };

export function hasLink(item: Linkable): item is Linked {
  return item.url !== null;
}

export interface Platform {
  android: boolean;
  /** Running as the installed app, not in a browser tab. */
  standalone: boolean;
  /** Android package of the browser links go to. */
  browser: string;
  /** Android package of the browser Findling runs in. */
  running: string;
}

export interface LinkAttributes {
  href: string;
  target?: "_blank";
  rel?: "noopener";
}

/** Browsers offered on Android, by package. */
export const BROWSERS: { pkg: string; label: string }[] = [
  { pkg: "com.android.chrome", label: "Chrome" },
  { pkg: "org.mozilla.firefox", label: "Firefox" },
  { pkg: "com.brave.browser", label: "Brave" },
  { pkg: "com.microsoft.emmx", label: "Edge" },
  { pkg: "com.sec.android.app.sbrowser", label: "Samsung Internet" },
  { pkg: "com.opera.browser", label: "Opera" },
  { pkg: "com.vivaldi.browser", label: "Vivaldi" },
  { pkg: "com.duckduckgo.mobile.android", label: "DuckDuckGo" },
];

const CHROME = "com.android.chrome";
const KEY = "findling.browser";

export function linkAttributes(item: Linked, platform: Platform): LinkAttributes {
  const newTab: LinkAttributes = { href: item.url, target: "_blank", rel: "noopener" };
  if (!platform.android) return newTab;
  if (item.app?.android_package) {
    return { href: intent(item.app.url, item.app.android_package, item.url) };
  }
  if (!/^https?:\/\//.test(item.url)) return newTab;
  // A tab of the chosen browser already opens a new tab of it.
  if (!platform.standalone && platform.browser === platform.running) return newTab;
  return { href: intent(item.url, platform.browser, item.url) };
}

/** An Android intent URL that opens `url` with `pkg`, or `fallback` without that app. */
function intent(url: string, pkg: string, fallback: string): string {
  const [scheme, rest] = url.split("://", 2) as [string, string];
  return (
    `intent://${rest}#Intent;scheme=${scheme};package=${pkg};` +
    `S.browser_fallback_url=${encodeURIComponent(fallback)};end`
  );
}

/** The Android browser behind a user agent; Brave looks like Chrome but has `navigator.brave`. */
export function detectBrowser(userAgent: string, brave: boolean): string {
  if (brave) return "com.brave.browser";
  const tokens: [RegExp, string][] = [
    [/SamsungBrowser\//, "com.sec.android.app.sbrowser"],
    [/EdgA\//, "com.microsoft.emmx"],
    [/OPR\//, "com.opera.browser"],
    [/Vivaldi\//, "com.vivaldi.browser"],
    [/DuckDuckGo\//, "com.duckduckgo.mobile.android"],
    [/Firefox\//, "org.mozilla.firefox"],
  ];
  return tokens.find(([re]) => re.test(userAgent))?.[1] ?? CHROME;
}

function runningBrowser(): string {
  return detectBrowser(navigator.userAgent, "brave" in navigator);
}

/** The browser chosen on this phone; the one Findling runs in until one is chosen. */
export function chosenBrowser(): string {
  if (typeof navigator === "undefined") return CHROME;
  try {
    const stored = localStorage.getItem(KEY);
    if (stored && BROWSERS.some((b) => b.pkg === stored)) return stored;
  } catch {
    // Storage blocked: fall back to the running browser.
  }
  return runningBrowser();
}

export function chooseBrowser(pkg: string): void {
  try {
    localStorage.setItem(KEY, pkg);
  } catch {
    // Storage blocked: the choice lasts until reload.
  }
}

export function currentPlatform(): Platform {
  if (typeof navigator === "undefined") {
    return { android: false, standalone: false, browser: CHROME, running: CHROME };
  }
  return {
    android: /Android/i.test(navigator.userAgent),
    standalone: matchMedia("(display-mode: standalone)").matches,
    browser: chosenBrowser(),
    running: runningBrowser(),
  };
}

/** Open `item` from script (e.g. the Enter key), the same way its link would; an item
 * without a link stays where it is. */
export function openItem(item: Linkable, platform: Platform = currentPlatform()): void {
  if (!hasLink(item)) return;
  const { href, target } = linkAttributes(item, platform);
  if (target) window.open(href, target, "noopener");
  else location.href = href;
}

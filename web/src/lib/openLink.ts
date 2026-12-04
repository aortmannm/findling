/**
 * How a result opens: never inside Findling. On Android an installed web app would show
 * outside links in Chrome's in-app tab, so links go through intent URLs instead: to
 * the service's own app when it has one (with the web page as fallback), else to
 * Chrome. A service whose web app is installed (setting `web_app`) keeps its plain
 * link, which Chrome passes to that app. Elsewhere a new tab does the job. What a web page can't do: pick the
 * user's default browser without naming one, or do any of this on iOS.
 */

export interface AppLink {
  url: string;
  /** null: an installed web app, which opens its normal https links itself. */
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
}

export interface LinkAttributes {
  href: string;
  target?: "_blank";
  rel?: "noopener";
}

const CHROME = "com.android.chrome";

export function linkAttributes(item: Linked, platform: Platform): LinkAttributes {
  const newTab: LinkAttributes = { href: item.url, target: "_blank", rel: "noopener" };
  if (!platform.android) return newTab;
  if (item.app?.android_package) {
    return { href: intent(item.app.url, item.app.android_package, item.url) };
  }
  // Chrome hands a plain link to an installed web app whose scope covers it.
  if (item.app) return newTab;
  if (platform.standalone && /^https?:\/\//.test(item.url)) {
    return { href: intent(item.url, CHROME, item.url) };
  }
  return newTab;
}

/** An Android intent URL that opens `url` with `pkg`, or `fallback` without that app. */
function intent(url: string, pkg: string, fallback: string): string {
  const [scheme, rest] = url.split("://", 2) as [string, string];
  return (
    `intent://${rest}#Intent;scheme=${scheme};package=${pkg};` +
    `S.browser_fallback_url=${encodeURIComponent(fallback)};end`
  );
}

export function currentPlatform(): Platform {
  if (typeof navigator === "undefined") return { android: false, standalone: false };
  return {
    android: /Android/i.test(navigator.userAgent),
    standalone: matchMedia("(display-mode: standalone)").matches,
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

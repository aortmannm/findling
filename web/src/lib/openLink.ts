/**
 * How a result opens. On Android, an item whose service has its own app opens in that
 * app through an intent URL (with the web page as fallback); every other link is a
 * plain link. An intent pinned to a browser would bring up Android's "Choose activity"
 * picker, and a web page can't reach the system's default browser, so the installed
 * web app shows plain links in an in-app tab. The Android app (android/) sends them to
 * the default browser instead. Elsewhere (desktop, iOS) a new tab does the job.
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
}

export interface LinkAttributes {
  href: string;
  target?: "_blank";
  rel?: "noopener";
}

export function linkAttributes(item: Linked, platform: Platform): LinkAttributes {
  if (platform.android && item.app?.android_package) {
    return { href: intent(item.app.url, item.app.android_package, item.url) };
  }
  // A page of this app, such as a workspace an answer cites: stay in the window.
  if (/^\/(?!\/)/.test(item.url)) return { href: item.url };
  return { href: item.url, target: "_blank", rel: "noopener" };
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
  if (typeof navigator === "undefined") return { android: false };
  return { android: /Android/i.test(navigator.userAgent) };
}

/** Open `item` from script (e.g. the Enter key), the same way its link would; an item
 * without a link stays where it is. */
export function openItem(item: Linkable, platform: Platform = currentPlatform()): void {
  if (!hasLink(item)) return;
  const { href, target } = linkAttributes(item, platform);
  if (target) window.open(href, target, "noopener");
  else location.href = href;
}

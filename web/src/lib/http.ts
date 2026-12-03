/**
 * Calls to the Findling API with the session cookie. Every request carries the CSRF
 * header the server requires; a 401 sends the user to the sign-in page.
 */

export const CSRF_HEADER = "X-Findling-CSRF";

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set(CSRF_HEADER, "1");
  const response = await fetch(path, { ...init, headers, credentials: "same-origin" });
  if (response.status === 401 && !path.startsWith("/api/v1/auth/")) {
    const next = encodeURIComponent(location.pathname + location.search);
    location.assign(`/login/?next=${next}`);
  }
  return response;
}

export async function postJson(path: string, body: unknown, method = "POST"): Promise<Response> {
  return apiFetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** The server's error text for a failed request. */
export async function problem(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    return typeof body.detail === "string" ? body.detail : `Error ${response.status}`;
  } catch {
    return `Error ${response.status}`;
  }
}

export interface Me {
  username: string;
  role: "admin" | "user";
  totp_enabled: boolean;
  must_enroll: boolean;
  via: "session" | "token" | "open";
}

export async function me(): Promise<Me | null> {
  const response = await apiFetch("/api/v1/auth/me");
  return response.ok ? ((await response.json()) as Me) : null;
}

/** Sign out and remove everything this site stored on the device. */
export async function signOut(everywhere = false): Promise<void> {
  await apiFetch(`/api/v1/auth/${everywhere ? "logout-everywhere" : "logout"}`, { method: "POST" });
  // The server also sends Clear-Site-Data; this covers browsers that ignore it.
  try {
    indexedDB.deleteDatabase("recallo"); // the offline copy (lib/offline.ts)
    for (const key of await caches.keys()) await caches.delete(key);
    for (const registration of await navigator.serviceWorker.getRegistrations()) {
      await registration.unregister();
    }
    localStorage.clear();
  } catch {
    // storage APIs unavailable: nothing to clear
  }
  location.assign("/login/");
}

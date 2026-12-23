/**
 * Calls to the Seekloft API with the session cookie. Every request carries the CSRF
 * header the server requires; a 401 sends the user to the sign-in page (only when
 * the server is reachable, so an offline app never bounces to login).
 */

export const CSRF_HEADER = "X-Seekloft-CSRF";

/** Called on every successful or failed API fetch; set by the connection tracker. */
let _onReached: (() => void) | undefined;
let _onUnreachable: (() => void) | undefined;

export function onApiFetch(reached: () => void, unreachable: () => void): void {
  _onReached = reached;
  _onUnreachable = unreachable;
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set(CSRF_HEADER, "1");
  let response: Response;
  try {
    response = await fetch(path, { ...init, headers, credentials: "same-origin" });
  } catch (error) {
    // An abort is the app's own doing (a newer search replaced this one), not the network.
    if (!init.signal?.aborted) _onUnreachable?.();
    throw error;
  }
  _onReached?.();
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

/** A failed request: the server's stable `code` (branch on it) and its `message` (show it). */
export interface ApiProblem {
  status: number;
  code: string;
  message: string;
}

/** Read the server's `{"error": {"code", "message"}}`; anything else becomes `http_<status>`. */
export async function apiProblem(response: Response): Promise<ApiProblem> {
  const fallback = {
    status: response.status,
    code: `http_${response.status}`,
    message: `Error ${response.status}`,
  };
  try {
    const body = (await response.json()) as { error?: { code?: unknown; message?: unknown } };
    const { code, message } = body.error ?? {};
    return {
      status: response.status,
      code: typeof code === "string" ? code : fallback.code,
      message: typeof message === "string" && message ? message : fallback.message,
    };
  } catch {
    return fallback;
  }
}

/** The server's error text for a failed request. */
export async function problem(response: Response): Promise<string> {
  return (await apiProblem(response)).message;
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
    indexedDB.deleteDatabase("seekloft"); // the offline copy (lib/offline.ts)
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

/** The API access token: asked for once, kept in this browser. */

const KEY = "recallo.token";

function read(): string {
  try {
    return localStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}

export const auth = $state({ token: read(), needed: false });

export function saveToken(token: string): void {
  auth.token = token.trim();
  auth.needed = false;
  try {
    localStorage.setItem(KEY, auth.token);
  } catch {
    // private mode: the token lasts for this page only
  }
}

/** `fetch` for the Recallo API with the token; a 401 makes the app ask for it. */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (auth.token) headers.set("Authorization", `Bearer ${auth.token}`);
  const response = await fetch(path, { ...init, headers });
  if (response.status === 401) auth.needed = true;
  return response;
}

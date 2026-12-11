/**
 * The Android app (android/) wraps Findling in a WebView. It sends outside links to
 * the default browser by itself, and it injects a message channel named
 * `FindlingAndroid`, for Findling's own origin only, for what a WebView can't do on its
 * own: open a file from the offline copy (a `blob:` URL can't be handed to another app),
 * and match the status bar to the page's theme.
 */

export interface Bridge {
  postMessage(message: string): void;
}

/** The Android app's channel, when running inside it. */
export function nativeBridge(): Bridge | null {
  const bridge = (globalThis as { FindlingAndroid?: Partial<Bridge> }).FindlingAndroid;
  return typeof bridge?.postMessage === "function" ? (bridge as Bridge) : null;
}

/** Open a file: in the Android app with the phone's viewer, elsewhere in a new tab. */
export async function openFile(
  blob: Blob,
  filename: string,
  bridge: Bridge | null = nativeBridge(),
): Promise<void> {
  if (!bridge) {
    window.open(URL.createObjectURL(blob), "_blank", "noopener");
    return;
  }
  const data = base64(new Uint8Array(await blob.arrayBuffer()));
  bridge.postMessage(JSON.stringify({ kind: "open-file", name: filename, type: blob.type, data }));
}

/** Tell the Android app whether the page is dark, so its status bar matches. */
export function tellTheme(dark: boolean, bridge: Bridge | null = nativeBridge()): void {
  bridge?.postMessage(JSON.stringify({ kind: "theme", dark }));
}

function base64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000; // String.fromCharCode takes a limited number of arguments.
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

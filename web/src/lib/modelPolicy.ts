/**
 * When the offline copy fetches its in-browser model (about 235 MB) for searching
 * by meaning without a connection. Online, the server always searches by meaning;
 * this model only matters offline, so it is fetched where offline use is likely:
 * in the installed app, off metered connections, or when the user asks for it.
 * Until it is there, offline search matches keywords.
 */

export interface Device {
  /** HTTPS or localhost: the browser only caches the model there. */
  secure: boolean;
  /** Running as the installed app rather than in a browser tab. */
  installed: boolean;
  /** The browser reports mobile data or data saver. */
  metered: boolean;
  /** The user asked for the model on this device. */
  requested: boolean;
}

export function loadModelNow(device: Device): boolean {
  if (!device.secure) return false;
  if (device.requested) return true;
  return device.installed && !device.metered;
}

interface Connection extends EventTarget {
  saveData?: boolean;
  type?: string;
}

function connection(): Connection | undefined {
  return (navigator as Navigator & { connection?: Connection }).connection;
}

/** What this browser says about itself; only call in the browser. */
export function thisDevice(secure: boolean, requested: boolean): Device {
  const net = connection();
  return {
    secure,
    installed: ["standalone", "fullscreen", "minimal-ui"].some(
      (mode) => matchMedia(`(display-mode: ${mode})`).matches,
    ),
    metered: Boolean(net?.saveData) || net?.type === "cellular",
    requested,
  };
}

/** Call `then` whenever the connection type changes (e.g. mobile data to Wi-Fi). */
export function onConnectionChange(then: () => void): void {
  connection()?.addEventListener("change", then);
}

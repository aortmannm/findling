/**
 * The user's workspaces, shared by the search page and the workspace page. Loaded from
 * the server; the last list is kept with the offline copy, so a search can be limited
 * to a workspace offline too. Changes need the server.
 */

import { connection } from "./connection.svelte.ts";
import { cachedWorkspaces, cacheWorkspaces } from "./offline.ts";
import { api, type ItemRole, type Workspace, type WorkspaceTexts } from "./workspaces.ts";

class WorkspaceStore {
  list = $state<Workspace[]>([]);
  /** The list is known, from the server or from this device. */
  loaded = $state(false);
  /** The workspace a hit was last added to, offered first for the next one. */
  last = $state<string | null>(null);
  #loading: Promise<void> | undefined;
  #started = false;
  /** Counts changes, so an answer asked for before one doesn't undo it. */
  #changes = 0;

  /** Load once, and again after a reconnect; resolves when the list is known. */
  start(): Promise<void> {
    if (!this.#started) {
      this.#started = true;
      connection.onReconnect(() => void this.refresh());
    }
    return this.loaded ? Promise.resolve() : this.refresh();
  }

  refresh(): Promise<void> {
    this.#loading ??= this.#load().finally(() => {
      this.#loading = undefined;
    });
    return this.#loading;
  }

  async #load(): Promise<void> {
    // The device's copy first: with no connection the server call may take long to fail.
    if (!this.loaded && !connection.maybeReachable) await this.#fromDevice();
    const before = this.#changes;
    try {
      const list = await api.list();
      if (before === this.#changes) this.#use(list);
    } catch {
      if (!this.loaded) await this.#fromDevice();
    }
  }

  async #fromDevice(): Promise<void> {
    try {
      this.list = await cachedWorkspaces();
    } catch {
      // no storage: no workspaces offline
    }
    this.loaded = true;
  }

  #use(list: Workspace[]): void {
    this.list = list;
    this.loaded = true;
    void cacheWorkspaces($state.snapshot(list)).catch(() => undefined);
  }

  get(id: string | null): Workspace | undefined {
    return this.list.find((w) => w.id === id);
  }

  #replace(changed: Workspace): Workspace {
    this.#changes += 1;
    const known = this.list.some((w) => w.id === changed.id);
    this.#use(
      known ? this.list.map((w) => (w.id === changed.id ? changed : w)) : [changed, ...this.list],
    );
    return changed;
  }

  // Each of these throws with the server's message if it refuses.

  async create(name: string): Promise<Workspace> {
    return this.#replace(await api.create(name));
  }

  async update(id: string, texts: WorkspaceTexts): Promise<Workspace> {
    return this.#replace(await api.update(id, texts));
  }

  async remove(id: string): Promise<void> {
    await api.remove(id);
    this.#changes += 1;
    this.#use(this.list.filter((w) => w.id !== id));
  }

  async putItem(
    id: string,
    item: { source: string; id: string },
    role: ItemRole,
  ): Promise<Workspace> {
    this.last = id;
    return this.#replace(await api.putItem(id, item, role));
  }

  async removeItem(id: string, item: { source: string; id: string }): Promise<Workspace> {
    return this.#replace(await api.removeItem(id, item));
  }

  async saveSearch(id: string, name: string, params: string): Promise<Workspace> {
    this.last = id;
    return this.#replace(await api.saveSearch(id, name, params));
  }

  async removeSearch(id: string, search: string): Promise<Workspace> {
    return this.#replace(await api.removeSearch(id, search));
  }
}

export const workspaceStore = new WorkspaceStore();

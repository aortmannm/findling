<script lang="ts">
import { onMount, onDestroy } from "svelte";
import { fuzzyMatch, type CheckItem } from "#lib/notes.ts";
import { notesStore } from "#lib/notesStore.svelte.ts";
import type { Note } from "#lib/notes.ts";
import Button from "#lib/ui/Button.svelte";
import Icon from "#lib/ui/Icon.svelte";
import IconButton from "#lib/ui/IconButton.svelte";
import Page from "#lib/ui/Page.svelte";

let newTitle = $state("");
let addItemTexts = $state<Record<string, string>>({});
let addItemFocus = $state<Record<string, boolean>>({});
let selectedSuggestion = $state<Record<string, number>>({});
let checkedCollapsed = $state<Record<string, boolean>>({});
let editingItem = $state<{ noteId: string; oldText: string; newText: string } | null>(null);

onMount(() => void notesStore.start());
onDestroy(() => notesStore.stop());

async function addNote(): Promise<void> {
  const title = newTitle.trim();
  if (!title) return;
  // Clear before awaiting: the card shows at once, so the user may already be
  // typing the next title when the IndexedDB write settles.
  newTitle = "";
  try {
    await notesStore.create(title, []);
  } catch (err) {
    if (!newTitle) newTitle = title;
    throw err;
  }
}

function sortedNotes(): Note[] {
  return [...notesStore.notes].sort((a, b) => {
    if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
    return b.created_at - a.created_at;
  });
}

function toggleItem(noteId: string, items: CheckItem[], text: string, checked: boolean): void {
  const updated = items.map((it) => it.text === text ? { ...it, checked } : it);
  void notesStore.update(noteId, { items: updated });
}

function removeItem(noteId: string, items: CheckItem[], text: string): void {
  const idx = items.findIndex((it) => it.text === text);
  if (idx < 0) return;
  const filtered = [...items];
  filtered.splice(idx, 1);
  void notesStore.update(noteId, { items: filtered });
}

function startEdit(noteId: string, text: string): void {
  editingItem = { noteId, oldText: text, newText: text };
}

function commitEdit(noteId: string, items: CheckItem[]): void {
  if (!editingItem) return;
  const trimmed = editingItem.newText.trim();
  if (trimmed && trimmed !== editingItem.oldText) {
    const updated = items.map((it) =>
      it.text === editingItem?.oldText ? { ...it, text: trimmed } : it,
    );
    void notesStore.update(noteId, { items: updated });
  } else if (!trimmed) {
    removeItem(noteId, items, editingItem.oldText);
  }
  editingItem = null;
}

function getSuggestions(query: string, noteId: string): Array<{ text: string; score: number; sourceNoteId: string }> {
  if (!query.trim()) return [];
  const results: Array<{ text: string; score: number; sourceNoteId: string }> = [];
  for (const note of notesStore.notes) {
    for (const item of note.items) {
      const score = fuzzyMatch(query, item.text);
      if (score > 0.2) {
        results.push({ text: item.text, score, sourceNoteId: note.id });
      }
    }
  }
  const seen = new Set<string>();
  return results
    .sort((a, b) => b.score - a.score)
    .filter((r) => {
      const key = r.text.toLowerCase();
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, 5);
}

function addItemToNote(noteId: string, items: CheckItem[], text: string): void {
  const trimmed = text.trim();
  if (!trimmed) return;
  void notesStore.update(noteId, { items: [...items, { text: trimmed, checked: false }] });
  addItemTexts[noteId] = "";
}

function useSuggestion(noteId: string, items: CheckItem[], suggestion: { text: string; sourceNoteId: string }): void {
  if (suggestion.sourceNoteId !== noteId) {
    const sourceNote = notesStore.notes.find((n) => n.id === suggestion.sourceNoteId);
    if (sourceNote) {
      const updatedSourceItems = sourceNote.items.map((it) =>
        it.text === suggestion.text ? { ...it, checked: false } : it,
      );
      void notesStore.update(suggestion.sourceNoteId, { items: updatedSourceItems });
    }
  }
  const existing = items.find((it) => it.text.toLowerCase() === suggestion.text.toLowerCase());
  if (existing) {
    const updated = items.map((it) =>
      it.text.toLowerCase() === suggestion.text.toLowerCase() ? { ...it, checked: false } : it,
    );
    void notesStore.update(noteId, { items: updated });
  } else {
    void notesStore.update(noteId, { items: [...items, { text: suggestion.text, checked: false }] });
  }
  addItemTexts[noteId] = "";
  selectedSuggestion[noteId] = -1;
}

const STATUS_LABEL = { synced: "Synced", pending: "Saving…", offline: "Offline" } as const;
</script>

<svelte:head><title>Notes · Findling</title></svelte:head>

<Page title="Notes" description="Local checklists — works offline, syncs when connected." wide>
  <div class="top-bar">
    <form class="add-bar-form" onsubmit={(e) => { e.preventDefault(); void addNote(); }}>
      <input
        type="text"
        class="add-input"
        placeholder="New note title…"
        enterkeyhint="done"
        bind:value={newTitle}
      />
      <Button type="submit" disabled={!newTitle.trim()}>
        <Icon name="plus" size={16} /> New note
      </Button>
    </form>
    {#if notesStore.notes.length > 0}
      <span class="sync-pill" class:pending={notesStore.syncStatus === "pending"} class:offline={notesStore.syncStatus === "offline"}>
        {STATUS_LABEL[notesStore.syncStatus]}
      </span>
    {/if}
  </div>

  {#if notesStore.loading}
    <p class="muted">Loading…</p>
  {:else if notesStore.notes.length === 0}
    <p class="muted empty">No notes yet. Create one above.</p>
  {:else}
    <div class="grid">
      {#each sortedNotes() as note (note.id)}
        {@const noteId = note.id}
        {@const unchecked = note.items.filter((i) => !i.checked)}
        {@const checked = note.items.filter((i) => i.checked)}
        {@const query = addItemTexts[noteId] ?? ""}
        {@const suggestions = addItemFocus[noteId] ? getSuggestions(query, noteId) : []}
        {@const selIdx = selectedSuggestion[noteId] ?? -1}
        {@const collapsed = checkedCollapsed[noteId] !== false && checked.length > 0}
        <div class="card" class:pinned={note.pinned}>
          <header>
            <h3 class="note-title">{note.title || "Untitled"}</h3>
            <div class="note-actions">
              <IconButton
                icon="pin"
                label={note.pinned ? "Unpin" : "Pin"}
                onclick={() => void notesStore.update(noteId, { pinned: !note.pinned })}
              />
              <IconButton
                icon="trash"
                label="Delete"
                onclick={() => void notesStore.delete(noteId)}
              />
            </div>
          </header>
          <ul class="items">
            {#each unchecked as item (item.text)}
              <li class="item">
                <label class="item-row">
                  <input type="checkbox" onchange={() => toggleItem(noteId, note.items, item.text, true)} />
                  {#if editingItem?.noteId === noteId && editingItem?.oldText === item.text}
                    <input
                      type="text"
                      class="edit-input"
                      enterkeyhint="done"
                      value={editingItem.newText}
                      oninput={(e) => { if (editingItem) editingItem.newText = (e.target as HTMLInputElement).value; }}
                      onblur={() => commitEdit(noteId, note.items)}
                      onkeydown={(e) => { if (e.key === "Enter") { e.preventDefault(); commitEdit(noteId, note.items); } else if (e.key === "Escape") { editingItem = null; } }}
                    />
                  {:else}
                    <span class="item-text" role="button" tabindex="0" onclick={() => startEdit(noteId, item.text)} onkeydown={(e) => { if (e.key === "Enter") startEdit(noteId, item.text); }}>{item.text}</span>
                  {/if}
                </label>
                <button type="button" class="remove-btn" onclick={() => removeItem(noteId, note.items, item.text)}>
                  <Icon name="x" size={14} />
                </button>
              </li>
            {/each}
          </ul>
          {#if checked.length > 0}
            <button
              type="button"
              class="checked-toggle"
              onclick={() => { checkedCollapsed[noteId] = !collapsed; }}
            >
              <Icon name={collapsed ? "chevron-right" : "chevron-down"} size={14} />
              {checked.length} checked
            </button>
            {#if !collapsed}
              <ul class="items checked-items">
                {#each checked as item (item.text)}
                  <li class="item checked">
                    <label class="item-row">
                      <input type="checkbox" checked onchange={() => toggleItem(noteId, note.items, item.text, false)} />
                      <span>{item.text}</span>
                    </label>
                  </li>
                {/each}
              </ul>
            {/if}
          {/if}
          <div class="add-item">
            <form
              class="add-item-row"
              onsubmit={(e) => {
                e.preventDefault();
                const curSugs = addItemFocus[noteId] ? getSuggestions(addItemTexts[noteId] ?? "", noteId) : [];
                const curSel = selectedSuggestion[noteId] ?? -1;
                const sel = curSugs[curSel];
                if (curSel >= 0 && sel) {
                  useSuggestion(noteId, note.items, sel);
                } else {
                  addItemToNote(noteId, note.items, addItemTexts[noteId] ?? "");
                }
              }}
            >
              <input
                type="text"
                class="add-item-input"
                placeholder="Add item…"
                enterkeyhint="done"
                autocomplete="off"
                value={query}
                oninput={(e) => { addItemTexts[noteId] = (e.target as HTMLInputElement).value; }}
                onfocus={() => { addItemFocus[noteId] = true; }}
                onblur={() => { setTimeout(() => { addItemFocus[noteId] = false; }, 150); }}
                onkeydown={(e) => {
                  const curSugs = addItemFocus[noteId] ? getSuggestions(addItemTexts[noteId] ?? "", noteId) : [];
                  const curSel = selectedSuggestion[noteId] ?? -1;
                  if (e.key === "ArrowDown") {
                    e.preventDefault();
                    selectedSuggestion[noteId] = Math.min(curSel + 1, curSugs.length - 1);
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    selectedSuggestion[noteId] = Math.max(curSel - 1, -1);
                  } else if (e.key === "Escape") {
                    addItemFocus[noteId] = false;
                  }
                }}
              />
              <button
                type="submit"
                class="add-item-btn"
                disabled={!(addItemTexts[noteId] ?? "").trim()}
              >
                <Icon name="plus" size={16} />
              </button>
            </form>
            {#if suggestions.length > 0}
              <ul class="suggestions" role="listbox">
                {#each suggestions as sug, i}
                  <li
                    role="option"
                    aria-selected={i === selIdx}
                    class="suggestion"
                    class:selected={i === selIdx}
                    onmousedown={(e) => { e.preventDefault(); useSuggestion(noteId, note.items, sug); }}
                  >
                    {sug.text}
                    {#if sug.sourceNoteId !== noteId}
                      <span class="sug-hint">from another note</span>
                    {/if}
                  </li>
                {/each}
              </ul>
            {/if}
          </div>
        </div>
      {/each}
    </div>
  {/if}
</Page>

<style>
  .top-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-2);
  }
  .add-bar-form {
    display: flex;
    gap: var(--sp-2);
    flex: 1 1 16rem;
    min-width: 0;
  }
  .add-input {
    flex: 1;
    min-width: 0;
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--fg);
    font: inherit;
  }
  .sync-pill {
    font-size: var(--t-xs, 0.75rem);
    padding: 2px 8px;
    border-radius: 999px;
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    white-space: nowrap;
    flex-shrink: 0;
  }
  .sync-pill.pending {
    color: var(--warning, #c08000);
    background: color-mix(in srgb, var(--warning, #c08000) 12%, transparent);
  }
  .sync-pill.offline {
    color: var(--muted);
    background: color-mix(in srgb, var(--muted) 12%, transparent);
  }
  .empty {
    padding: var(--sp-5);
    text-align: center;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(280px, 100%), 1fr));
    gap: var(--sp-4);
  }
  .card {
    min-width: 0;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--r);
  }
  .card.pinned {
    border-color: var(--accent);
  }
  .card header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2);
    padding: var(--sp-3) var(--sp-4) 0;
  }
  .note-title {
    font-size: var(--t-base);
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }
  .note-actions {
    display: flex;
    gap: 0;
    flex-shrink: 0;
  }
  .items {
    list-style: none;
    padding: var(--sp-2) var(--sp-4);
    margin: 0;
  }
  .checked-items {
    padding-top: 0;
  }
  .item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: var(--sp-1) 0;
    min-height: 36px;
    border-bottom: 1px solid var(--line-light, var(--line));
  }
  .item:last-child {
    border-bottom: none;
  }
  .item.checked span {
    text-decoration: line-through;
    opacity: 0.5;
  }
  .item-row {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    cursor: pointer;
    flex: 1;
    min-width: 0;
  }
  .item-row input[type="checkbox"] {
    width: 20px;
    height: 20px;
    margin: 0;
    accent-color: var(--accent);
    cursor: pointer;
    flex-shrink: 0;
  }
  .item-row > span {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .item-text {
    cursor: text;
  }
  .edit-input {
    flex: 1;
    min-width: 0;
    padding: var(--sp-1) var(--sp-1);
    border: 1px solid var(--accent);
    border-radius: var(--r-sm);
    background: var(--bg);
    color: var(--fg);
    font: inherit;
    font-size: inherit;
    outline: none;
  }
  .remove-btn {
    display: grid;
    place-items: center;
    width: 32px;
    height: 32px;
    border: none;
    background: none;
    color: var(--muted);
    cursor: pointer;
    border-radius: var(--r-sm);
    flex-shrink: 0;
  }
  .remove-btn:hover {
    color: var(--danger, var(--fg));
    background: var(--surface-2);
  }
  .checked-toggle {
    display: flex;
    align-items: center;
    gap: var(--sp-1);
    padding: var(--sp-1) var(--sp-4);
    background: none;
    border: none;
    color: var(--muted);
    font-size: var(--t-sm);
    cursor: pointer;
    width: 100%;
    text-align: left;
  }
  .checked-toggle:hover {
    color: var(--fg);
  }
  .add-item {
    padding: var(--sp-2) var(--sp-4) var(--sp-3);
  }
  .add-item-row {
    display: flex;
    gap: var(--sp-1);
  }
  .add-item-input {
    flex: 1;
    min-width: 0;
    padding: var(--sp-2);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--bg);
    color: var(--fg);
    font: inherit;
    font-size: var(--t-sm);
  }
  .add-item-btn {
    display: grid;
    place-items: center;
    width: 36px;
    height: 36px;
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--accent);
    cursor: pointer;
    flex-shrink: 0;
  }
  .add-item-btn:hover:not(:disabled) {
    background: var(--surface-2);
  }
  .add-item-btn:disabled {
    opacity: 0.3;
    cursor: not-allowed;
  }
  .suggestions {
    list-style: none;
    margin: var(--sp-1) 0 0;
    padding: var(--sp-1) 0;
    background: var(--surface-2);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    max-height: 180px;
    overflow-y: auto;
  }
  .suggestion {
    padding: var(--sp-2) var(--sp-3);
    cursor: pointer;
    font-size: var(--t-sm);
    overflow-wrap: anywhere;
  }
  .suggestion:hover,
  .suggestion.selected {
    background: var(--surface-2);
  }
  .sug-hint {
    font-size: var(--t-xs, 0.75rem);
    color: var(--muted);
    margin-left: var(--sp-2);
  }
</style>

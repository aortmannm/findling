<script lang="ts">
import { presets, rangeLabel, type TimeRange } from "./timeRange.ts";
import Button from "./ui/Button.svelte";
import Icon from "./ui/Icon.svelte";
import Switch from "./ui/Switch.svelte";

let {
  range,
  undated,
  onchange,
}: {
  range: TimeRange | null;
  /** With a range: also show items that have no date. */
  undated: boolean;
  onchange: (range: TimeRange | null, undated: boolean) => void;
} = $props();

let open = $state(false);
let root = $state<HTMLElement>();
let scrim = $state<HTMLElement>();
let customFrom = $state("");
let customTo = $state("");

const options = $derived(presets(new Date()));
const label = $derived(range ? rangeLabel(range, new Date()) : "Any time");
const activePreset = $derived(range && "preset" in range ? range.preset : null);

function toggle(): void {
  open = !open;
  if (open) {
    const custom = range && !("preset" in range) ? range : null;
    customFrom = custom?.from ?? "";
    customTo = custom?.to ?? "";
  }
}

function pick(preset: string): void {
  onchange({ preset }, undated);
  open = false;
}

function applyCustom(): void {
  let from = customFrom || null;
  let to = customTo || null;
  if (!from && !to) return;
  if (from && to && from > to) [from, to] = [to, from];
  onchange({ from, to }, undated);
  open = false;
}

function clear(): void {
  onchange(null, false);
  open = false;
}

// Close on a click outside (or on the sheet's scrim) or Escape.
$effect(() => {
  if (!open) return;
  const outside = (event: PointerEvent): void => {
    const target = event.target as Node;
    if (target === scrim || (root && !root.contains(target))) open = false;
  };
  const escape = (event: KeyboardEvent): void => {
    if (event.key === "Escape") open = false;
  };
  document.addEventListener("pointerdown", outside);
  document.addEventListener("keydown", escape);
  return () => {
    document.removeEventListener("pointerdown", outside);
    document.removeEventListener("keydown", escape);
  };
});
</script>

<div class="time" bind:this={root}>
  <span class="chip" class:active={range !== null}>
    <button
      type="button"
      class="open"
      aria-haspopup="dialog"
      aria-expanded={open}
      title="Filter by date"
      onclick={toggle}
    >
      <Icon name="calendar" size={14} />
      <span>{label}</span>
      {#if range === null}<Icon name="chevron" size={14} />{/if}
    </button>
    {#if range !== null}
      <button type="button" class="remove" aria-label="Remove the time filter" onclick={clear}>
        <Icon name="x" size={14} />
      </button>
    {/if}
  </span>

  {#if open}
    <div class="scrim" aria-hidden="true" bind:this={scrim}></div>
    <div class="panel" role="dialog" aria-label="Time range">
      <p class="eyebrow">Time range</p>
      <div class="presets">
        <button type="button" class="option" aria-pressed={range === null} onclick={clear}>
          Any time
        </button>
        {#each options as option (option.id)}
          <button
            type="button"
            class="option"
            aria-pressed={activePreset === option.id}
            onclick={() => pick(option.id)}
          >
            {option.label}
          </button>
        {/each}
      </div>

      <p class="eyebrow">Custom</p>
      <div class="custom">
        <label>
          <span>From</span>
          <input type="date" bind:value={customFrom} max={customTo || undefined} />
        </label>
        <label>
          <span>To</span>
          <input type="date" bind:value={customTo} min={customFrom || undefined} />
        </label>
        <Button size="sm" onclick={applyCustom} disabled={!customFrom && !customTo}>Apply</Button>
      </div>

      <div class="undated" class:off={range === null}>
        <Switch
          checked={undated}
          label="Show items without a date"
          disabled={range === null}
          onchange={(checked) => onchange(range, checked)}
        />
        <span>
          Show items without a date
          <small>Recipes, services and other items that carry no date</small>
        </span>
      </div>
    </div>
  {/if}
</div>

<style>
  .time {
    position: relative;
    flex: none;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    height: var(--chip-h);
    border: 1px solid var(--line);
    border-radius: var(--r-pill);
    background: var(--surface);
    color: var(--fg);
    font-size: var(--t-sm);
    font-weight: 500;
    white-space: nowrap;
  }
  .chip.active {
    background: var(--fg);
    border-color: var(--fg);
    color: var(--bg);
  }
  .chip button {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 100%;
    border: none;
    background: transparent;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }
  .open {
    padding: 0 var(--sp-3);
    border-radius: var(--r-pill);
  }
  .chip.active .open {
    padding-right: var(--sp-1);
  }
  .remove {
    padding: 0 var(--sp-2) 0 var(--sp-1);
    border-radius: 0 var(--r-pill) var(--r-pill) 0;
    opacity: 0.75;
  }
  .remove:hover {
    opacity: 1;
  }
  .chip:not(.active) .open:hover {
    background: var(--surface-2);
  }

  .panel {
    position: absolute;
    top: calc(100% + var(--sp-2));
    left: 0;
    z-index: 20;
    width: min(22rem, calc(100vw - 2 * var(--sp-4)));
    padding: var(--sp-4);
    border: 1px solid var(--line);
    border-radius: var(--r);
    background: var(--surface);
    box-shadow: var(--shadow-pop);
  }
  .scrim {
    display: none;
  }
  .eyebrow {
    margin: 0 0 var(--sp-2);
    color: var(--muted);
    font-size: var(--t-xs);
    font-weight: 700;
    letter-spacing: 0.07em;
    text-transform: uppercase;
  }
  .presets {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2);
    margin-bottom: var(--sp-4);
  }
  .option {
    height: var(--chip-h);
    padding: 0 var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--r-pill);
    background: var(--surface);
    color: var(--fg);
    font: inherit;
    font-size: var(--t-sm);
    cursor: pointer;
  }
  .option:hover:not([aria-pressed="true"]) {
    background: var(--surface-2);
  }
  .option[aria-pressed="true"] {
    background: var(--fg);
    border-color: var(--fg);
    color: var(--bg);
  }
  .custom {
    display: grid;
    grid-template-columns: 1fr 1fr auto;
    align-items: end;
    gap: var(--sp-2);
    margin-bottom: var(--sp-4);
  }
  .custom label {
    display: grid;
    gap: var(--sp-1);
    min-width: 0;
    color: var(--muted);
    font-size: var(--t-xs);
  }
  .custom input {
    width: 100%;
    min-width: 0;
    height: 34px;
    padding: 0 var(--sp-2);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--fg);
    font: inherit;
    font-size: var(--t-sm);
  }
  .undated {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-3);
    padding-top: var(--sp-3);
    border-top: 1px solid var(--line);
    font-size: var(--t-sm);
  }
  .undated span {
    display: grid;
    gap: 2px;
  }
  .undated small {
    color: var(--muted);
    font-size: var(--t-xs);
  }
  .undated.off {
    opacity: 0.55;
  }

  /* Phones: a bottom sheet above the tab bar. */
  @media (max-width: 699px) {
    .scrim {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 19;
      background: color-mix(in srgb, var(--fg) 25%, transparent);
    }
    .panel {
      position: fixed;
      top: auto;
      right: 0;
      bottom: 0;
      left: 0;
      width: auto;
      padding: var(--sp-5) var(--sp-4) calc(var(--sp-5) + env(safe-area-inset-bottom));
      border-radius: var(--r) var(--r) 0 0;
      border-bottom: none;
    }
    .custom {
      grid-template-columns: 1fr 1fr;
    }
    .custom :global(button) {
      grid-column: 1 / -1;
    }
    .option {
      height: 36px;
    }
  }
</style>

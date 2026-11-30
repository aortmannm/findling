<script lang="ts">
import { THEMES, theme } from "../theme.svelte.ts";
import Icon from "./Icon.svelte";

/** System / Light / Dark as a segmented control: native radios, so arrow keys work. */
</script>

<div class="segmented" role="radiogroup" aria-label="Theme">
  {#each THEMES as option (option.value)}
    <label class:on={theme.choice === option.value}>
      <input
        type="radio"
        name="theme"
        value={option.value}
        checked={theme.choice === option.value}
        onchange={() => theme.set(option.value)}
      />
      <Icon name={option.icon} size={16} />
      <span>{option.label}</span>
    </label>
  {/each}
</div>

<style>
  .segmented {
    display: inline-flex;
    justify-self: start;
    width: fit-content;
    max-width: 100%;
    padding: 3px;
    gap: 2px;
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface-2);
  }
  label {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 34px;
    padding: 0 var(--sp-3);
    border-radius: 6px;
    color: var(--muted);
    font-size: var(--t-md);
    font-weight: 500;
    cursor: pointer;
  }
  label:hover {
    color: var(--fg);
  }
  label.on {
    background: var(--surface);
    color: var(--accent);
    font-weight: 600;
    box-shadow: 0 1px 2px rgb(0 0 0 / 0.12), inset 0 0 0 1px var(--line);
  }
  input {
    position: absolute;
    inset: 0;
    margin: 0;
    opacity: 0;
    cursor: pointer;
  }
  label:has(input:focus-visible) {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
</style>

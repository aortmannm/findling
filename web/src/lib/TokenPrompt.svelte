<script lang="ts">
import { auth, saveToken } from "./token.svelte.ts";

let value = $state("");

function submit(event: SubmitEvent): void {
  event.preventDefault();
  saveToken(value);
  location.reload();
}
</script>

{#if auth.needed}
  <form class="token" onsubmit={submit}>
    <label>
      This Recallo needs its access token (<code>RECALLO_ACCESS_TOKEN</code>):
      <input type="password" bind:value autocomplete="current-password" required />
    </label>
    <button type="submit">Save</button>
  </form>
{/if}

<style>
  .token {
    display: flex;
    gap: 0.5rem;
    align-items: end;
    margin: 1rem 0;
    padding: 0.8rem;
    border-radius: 0.5rem;
    background: color-mix(in srgb, #facc15 20%, transparent);
  }
  label {
    flex: 1;
    display: grid;
    gap: 0.3rem;
    font-size: 0.9rem;
  }
  input {
    font: inherit;
    padding: 0.4rem 0.6rem;
  }
  button {
    font: inherit;
    padding: 0.45rem 0.9rem;
  }
</style>

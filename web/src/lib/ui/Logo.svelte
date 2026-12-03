<script lang="ts">
let { size = 28, wordmark = true }: { size?: number; wordmark?: boolean } = $props();
</script>

<span class="logo" style:font-size="{Math.round(size * 0.68)}px">
  <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
    <rect width="32" height="32" rx="8" fill="var(--accent)" />
    <path
      d="M11 24V8h6.2a4.6 4.6 0 0 1 0 9.2H11M16.4 17.2L23.5 26"
      fill="none"
      stroke="var(--on-accent)"
      stroke-width="3"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  </svg>
  {#if wordmark}<span class="word">Findling</span>{:else}<span class="visually-hidden">Findling</span>{/if}
</span>

<style>
  .logo {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    color: var(--fg);
  }
  .word {
    font-weight: 700;
    letter-spacing: -0.01em;
  }
</style>

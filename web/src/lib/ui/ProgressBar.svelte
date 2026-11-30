<script lang="ts">
/**
 * A slim progress bar. With a known `max` it shows how far along the work is;
 * without one it shimmers to say "working, end unknown" (static with reduced motion).
 */
let {
  value = 0,
  max = null,
  label,
}: { value?: number; max?: number | null; label: string } = $props();

const known = $derived(max !== null && max > 0);
const percent = $derived(known && max ? Math.min(100, (value / max) * 100) : 0);
</script>

<div
  class="track"
  class:indeterminate={!known}
  role="progressbar"
  aria-label={label}
  aria-valuemin={known ? 0 : undefined}
  aria-valuemax={known ? max : undefined}
  aria-valuenow={known ? Math.min(value, max ?? value) : undefined}
>
  {#if known}<span class="fill" style:width="{percent}%"></span>{/if}
</div>

<style>
  .track {
    position: relative;
    height: 6px;
    overflow: hidden;
    border-radius: var(--r-pill);
    background: var(--line);
  }
  .fill {
    position: absolute;
    inset: 0 auto 0 0;
    border-radius: inherit;
    background: var(--accent);
    transition: width 400ms ease;
  }
  .indeterminate {
    background: linear-gradient(
      90deg,
      var(--line) 0%,
      color-mix(in srgb, var(--accent) 55%, var(--line)) 50%,
      var(--line) 100%
    );
    background-size: 200% 100%;
    animation: shimmer 1.4s linear infinite;
  }
  @keyframes shimmer {
    from {
      background-position: 100% 0;
    }
    to {
      background-position: -100% 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .fill {
      transition: none;
    }
    .indeterminate {
      animation: none;
      background: color-mix(in srgb, var(--accent) 30%, var(--line));
    }
  }
</style>

<script lang="ts">
import { onMount } from "svelte";
import { scrollBehavior, showBackToTop } from "#lib/backToTop.ts";
import Icon from "#lib/ui/Icon.svelte";

/** Where focus goes once the page is back at the top (the search box). */
let { focusTarget }: { focusTarget?: HTMLElement } = $props();

let shown = $state(false);

onMount(() => {
  let frame = 0;
  const update = (): void => {
    frame = 0;
    shown = showBackToTop(window.scrollY, window.innerHeight);
  };
  const schedule = (): void => {
    frame ||= requestAnimationFrame(update);
  };
  update();
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule, { passive: true });
  return () => {
    cancelAnimationFrame(frame);
    window.removeEventListener("scroll", schedule);
    window.removeEventListener("resize", schedule);
  };
});

function toTop(): void {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollTo({ top: 0, behavior: scrollBehavior(reduced) });
  // preventScroll: focusing must not cut the smooth scroll short.
  focusTarget?.focus({ preventScroll: true });
}
</script>

<button
  type="button"
  class="to-top"
  class:shown
  aria-label="Back to top"
  title="Back to top"
  onclick={toTop}
>
  <Icon name="arrow-up" size={18} />
</button>

<style>
  /* Hidden (not just transparent) when off, so it leaves the tab order. */
  /* Bottom right, above the phone tab bar and the safe area; the results footer is
     centred and has room on both sides, so the button never covers it. */
  .to-top {
    position: fixed;
    right: var(--sp-4);
    bottom: calc(var(--tabbar) + env(safe-area-inset-bottom) + var(--sp-4));
    z-index: 9;
    display: grid;
    place-items: center;
    width: 44px;
    height: 44px;
    border: 1px solid var(--line);
    border-radius: var(--r-pill);
    background: var(--surface);
    color: var(--fg);
    box-shadow: var(--shadow-pop);
    cursor: pointer;
    opacity: 0;
    visibility: hidden;
    transform: translateY(8px);
    transition:
      opacity 0.18s ease,
      transform 0.18s ease,
      visibility 0s linear 0.18s;
  }
  .to-top.shown {
    opacity: 1;
    visibility: visible;
    transform: none;
    transition:
      opacity 0.18s ease,
      transform 0.18s ease;
  }
  .to-top:hover {
    color: var(--accent);
    border-color: color-mix(in srgb, var(--accent) 40%, var(--line));
  }
  @media (min-width: 700px) {
    .to-top {
      right: var(--sp-6);
      bottom: calc(env(safe-area-inset-bottom) + var(--sp-6));
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .to-top,
    .to-top.shown {
      transform: none;
      transition: none;
    }
  }
</style>

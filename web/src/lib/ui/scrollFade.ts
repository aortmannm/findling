/**
 * Marks a horizontal scroller with `data-fade-start` / `data-fade-end` while
 * there is hidden content on that side, so CSS can fade the edge as a
 * "there is more" cue. Nothing is set when everything fits.
 */
export function scrollFade(node: HTMLElement): { destroy(): void } {
  // Sub-pixel layouts never quite reach the end.
  const SLACK = 2;

  function update(): void {
    const max = node.scrollWidth - node.clientWidth;
    node.toggleAttribute("data-fade-start", node.scrollLeft > SLACK);
    node.toggleAttribute("data-fade-end", node.scrollLeft < max - SLACK);
  }

  const resized = new ResizeObserver(update);
  resized.observe(node);
  // Pills come and go (sources load, counts change width).
  const changed = new MutationObserver(update);
  changed.observe(node, { childList: true, subtree: true, characterData: true });
  node.addEventListener("scroll", update, { passive: true });
  update();

  return {
    destroy() {
      resized.disconnect();
      changed.disconnect();
      node.removeEventListener("scroll", update);
    },
  };
}

/** Scrolls the element into view inside its scroller, smoothly unless motion is reduced. */
export function revealInRow(element: Element | null): void {
  if (!element) return;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  element.scrollIntoView({
    inline: "nearest",
    block: "nearest",
    behavior: reduced ? "auto" : "smooth",
  });
}

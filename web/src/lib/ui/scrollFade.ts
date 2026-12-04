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

  // A mouse wheel only scrolls vertically, so without this a row with a
  // hidden scrollbar can't be moved at all on desktop.
  function wheel(event: WheelEvent): void {
    if (event.shiftKey || event.ctrlKey) return;
    const next = wheelTarget(event, {
      scrollLeft: node.scrollLeft,
      max: node.scrollWidth - node.clientWidth,
    });
    if (next === null) return;
    event.preventDefault();
    node.scrollLeft = next;
  }

  const resized = new ResizeObserver(update);
  resized.observe(node);
  // Pills come and go (sources load, counts change width).
  const changed = new MutationObserver(update);
  changed.observe(node, { childList: true, subtree: true, characterData: true });
  node.addEventListener("scroll", update, { passive: true });
  node.addEventListener("wheel", wheel, { passive: false });
  update();

  return {
    destroy() {
      resized.disconnect();
      changed.disconnect();
      node.removeEventListener("scroll", update);
      node.removeEventListener("wheel", wheel);
    },
  };
}

/** Pixels per line for wheels that report in lines (deltaMode 1). */
const LINE = 16;

/**
 * Where a vertical wheel turn should move a horizontal scroller, or null to
 * leave the event alone: horizontal gestures (trackpads) scroll natively, and
 * once the row is at its end the page scrolls on instead of being trapped.
 */
export function wheelTarget(
  event: Pick<WheelEvent, "deltaX" | "deltaY" | "deltaMode">,
  row: { scrollLeft: number; max: number },
): number | null {
  if (Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return null;
  const delta = event.deltaMode === 1 ? event.deltaY * LINE : event.deltaY;
  const next = Math.min(row.max, Math.max(0, row.scrollLeft + delta));
  return Math.abs(next - row.scrollLeft) < 1 ? null : next;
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

/** Which sides of a horizontal scroller hide content. */
export type Edges = { start: boolean; end: boolean };

/**
 * Marks a horizontal scroller with `data-fade-start` / `data-fade-end` while
 * there is hidden content on that side, so CSS can fade the edge as a
 * "there is more" cue, and reports the same to `onedges` (for scroll
 * buttons). Nothing is set when everything fits.
 */
export function scrollFade(
  node: HTMLElement,
  onedges?: (edges: Edges) => void,
): { destroy(): void } {
  // Sub-pixel layouts never quite reach the end.
  const SLACK = 2;

  function update(): void {
    const max = node.scrollWidth - node.clientWidth;
    const edges = { start: node.scrollLeft > SLACK, end: node.scrollLeft < max - SLACK };
    node.toggleAttribute("data-fade-start", edges.start);
    node.toggleAttribute("data-fade-end", edges.end);
    onedges?.(edges);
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

/** Moves before a press counts as a drag rather than a click. */
export const DRAG_THRESHOLD = 5;

/**
 * Where a mouse drag of `dx` pixels (since the press) should put a row that
 * was at `startLeft`, or null while the move is still too small to be a drag,
 * so a slightly shaky click still clicks.
 */
export function dragTarget(
  startLeft: number,
  dx: number,
  max: number,
  dragging: boolean,
): number | null {
  if (!dragging && Math.abs(dx) < DRAG_THRESHOLD) return null;
  return Math.min(max, Math.max(0, startLeft - dx));
}

/**
 * Lets a mouse drag the row sideways (touch and trackpads scroll natively).
 * A press that turns into a drag doesn't click the pill it started on.
 */
export function dragScroll(node: HTMLElement): { destroy(): void } {
  let press: { id: number; x: number; left: number; dragging: boolean } | null = null;

  function down(event: PointerEvent): void {
    if (event.pointerType !== "mouse" || event.button !== 0) return;
    press = { id: event.pointerId, x: event.clientX, left: node.scrollLeft, dragging: false };
  }

  function move(event: PointerEvent): void {
    if (!press || event.pointerId !== press.id) return;
    const max = node.scrollWidth - node.clientWidth;
    const next = dragTarget(press.left, event.clientX - press.x, max, press.dragging);
    if (next === null) return;
    if (!press.dragging) {
      press.dragging = true;
      node.setPointerCapture(press.id);
      node.dataset.dragging = "";
    }
    node.scrollLeft = next;
  }

  function up(event: PointerEvent): void {
    if (!press || event.pointerId !== press.id) return;
    if (press.dragging) {
      // The click that ends a drag is not a choice.
      node.addEventListener("click", swallow, { capture: true, once: true });
      setTimeout(() => node.removeEventListener("click", swallow, { capture: true }), 0);
    }
    delete node.dataset.dragging;
    press = null;
  }

  function swallow(event: Event): void {
    event.preventDefault();
    event.stopPropagation();
  }

  // Native image/text dragging would hijack the gesture.
  function nodrag(event: Event): void {
    event.preventDefault();
  }

  node.addEventListener("pointerdown", down);
  node.addEventListener("pointermove", move);
  node.addEventListener("pointerup", up);
  node.addEventListener("pointercancel", up);
  node.addEventListener("dragstart", nodrag);
  return {
    destroy() {
      node.removeEventListener("pointerdown", down);
      node.removeEventListener("pointermove", move);
      node.removeEventListener("pointerup", up);
      node.removeEventListener("pointercancel", up);
      node.removeEventListener("dragstart", nodrag);
    },
  };
}

/** Scrolls a row by most of its visible width, so one item stays for context. */
export function scrollByPage(node: HTMLElement, direction: -1 | 1): void {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  node.scrollBy({
    left: direction * Math.round(node.clientWidth * 0.8),
    behavior: reduced ? "auto" : "smooth",
  });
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

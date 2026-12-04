/** Show "Back to top" once the reader has scrolled more than one screen down. */
export function showBackToTop(scrollY: number, viewportHeight: number): boolean {
  return viewportHeight > 0 && scrollY > viewportHeight;
}

/** Jump instantly for readers who asked for less motion, glide otherwise. */
export function scrollBehavior(reducedMotion: boolean): ScrollBehavior {
  return reducedMotion ? "auto" : "smooth";
}

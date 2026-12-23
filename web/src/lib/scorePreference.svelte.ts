/** The owner's choice to show match scores on search results (this browser only). */

const KEY = "seekloft.showScores";

function read(): boolean {
  try {
    return localStorage.getItem(KEY) !== "0";
  } catch {
    return true;
  }
}

class ScorePreference {
  /** On unless turned off. */
  show = $state(read());

  set(show: boolean): void {
    this.show = show;
    try {
      if (show) localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, "0");
    } catch {
      // no storage: this page only
    }
  }
}

export const scorePreference = new ScorePreference();

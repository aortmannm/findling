/** Ids that tie a Field's label, hint and error to its control. */

import { getContext, setContext } from "svelte";

export interface FieldIds {
  readonly id: string;
  readonly describedBy: string | undefined;
  readonly invalid: boolean;
}

const KEY = Symbol("field");
let counter = 0;

export function uid(prefix: string): string {
  counter += 1;
  return `${prefix}-${counter}`;
}

export function provideField(ids: FieldIds): void {
  setContext(KEY, ids);
}

/** The surrounding Field's ids, if the control sits in one. */
export function fieldIds(): FieldIds | undefined {
  return getContext<FieldIds | undefined>(KEY);
}

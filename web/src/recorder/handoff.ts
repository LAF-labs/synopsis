import type { Source } from "./microphone";

/** The microphone is opened on one page and used on the next. */
let held: { recordId: string; source: Source } | null = null;

export function hand(recordId: string, source: Source): void {
  held = { recordId, source };
}
export function take(recordId: string): Source | null {
  const source = held?.recordId === recordId ? held.source : null;
  held = null;
  return source;
}

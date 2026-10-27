// One pop-up at a time. Pop-ups the app opens by itself (the app-install sheet, the promo, the notifications ask, an
// "item unavailable" decision) wait in a queue instead of stacking: the most important waiting one is shown first, and
// a pop-up that is already on screen is never swapped out from under the user's finger. When it closes, the next one
// shows.
import { useLayoutEffect, useSyncExternalStore } from "react";

export const PRIORITY = { decision: 100, confirm: 90, appPrompt: 30, notify: 20, promo: 10 } as const;

type Entry = { priority: number; seq: number };
const waiting = new Map<string, Entry>();
const listeners = new Set<() => void>();
let showing: string | null = null;
let seq = 0;
let scheduled = false;

function pick() {
  if (showing !== null && waiting.has(showing)) return; // keep the one on screen
  let best: string | null = null;
  waiting.forEach((e, id) => {
    const b = best === null ? null : waiting.get(best)!;
    if (!b || e.priority > b.priority || (e.priority === b.priority && e.seq < b.seq)) best = id;
  });
  showing = best;
}

// Pop-ups that ask in the same render (e.g. on page load) are compared together before any is shown.
function schedule() {
  if (scheduled) return;
  scheduled = true;
  queueMicrotask(() => {
    scheduled = false;
    const before = showing;
    pick();
    if (before !== showing) listeners.forEach((l) => l());
  });
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};

/** True while this pop-up has the screen. `want`: it would be open if nothing else were showing. */
export function usePopupTurn(id: string, priority: number, want: boolean): boolean {
  useLayoutEffect(() => {
    if (!want) return;
    waiting.set(id, { priority, seq: ++seq });
    schedule();
    return () => {
      waiting.delete(id);
      schedule();
    };
  }, [id, priority, want]);
  const current = useSyncExternalStore(subscribe, () => showing);
  return want && current === id;
}

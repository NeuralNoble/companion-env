import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

export type UiConfig = { popups: boolean; latency_ms: number; hide_aria_labels: boolean; login_required: boolean };
export const config: UiConfig = { popups: true, latency_ms: 0, hide_aria_labels: false, login_required: false };

/** aria-label props unless the episode hides them (a difficulty knob, like real sites with unlabelled icons). */
export function al(label: string): { "aria-label"?: string } {
  return config.hide_aria_labels ? {} : { "aria-label": label };
}

/** Fetch JSON; refetches when the path changes, on `reload()` / `refreshAll()`, and (live pages) when simulated
 * time moves (`sim:tick`). */
export function useApi<T = any>(path: string | null, opts: { live?: boolean; interval?: number } = {}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const seq = useRef(0);
  const load = useCallback(
    (quiet = false) => {
      if (!path) return;
      const my = ++seq.current;
      if (!quiet) setLoading(true);
      api
        .get<T>(path)
        .then((d) => {
          if (my !== seq.current) return;
          setData(d);
          setError(null);
        })
        .catch((e: ApiError) => {
          if (my !== seq.current) return;
          setError(e);
        })
        .finally(() => {
          if (my === seq.current) setLoading(false);
        });
    },
    [path],
  );
  useEffect(() => {
    load();
  }, [load]);
  useEffect(() => {
    const on = () => load(true);
    // live pages (order tracking, payment status) poll: they refetch whenever simulated time moves on.
    // Other pages show what they loaded until the user acts, like a real app.
    if (opts.live) window.addEventListener("sim:tick", on);
    window.addEventListener("app:refresh", on);
    let t: number | undefined;
    if (opts.live && opts.interval) t = window.setInterval(on, opts.interval);
    return () => {
      window.removeEventListener("sim:tick", on);
      window.removeEventListener("app:refresh", on);
      if (t) window.clearInterval(t);
    };
  }, [load, opts.live, opts.interval]);
  return { data, error, loading, reload: () => load(true), setData };
}

/** Ask every mounted query to refetch (after a mutation such as add-to-cart). */
export function refreshAll() {
  window.dispatchEvent(new Event("app:refresh"));
}

export function useMediaQuery(q: string) {
  const [m, setM] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [q]);
  return m;
}

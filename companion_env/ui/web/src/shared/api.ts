// JSON API client shared by the apps. Tracks in-flight requests so the agent's browser (headless Chrome) can wait
// until the page is idle (window.__appSettled), and applies the per-episode latency knob from /api/config.

export class ApiError extends Error {
  code: string;
  status: number;
  data: any;
  constructor(message: string, code: string, status: number, data: any) {
    super(message);
    this.code = code;
    this.status = status;
    this.data = data;
  }
}

let inflight = 0;
let lastActivity = 0;
let latencyMs = 0;

function touch() {
  lastActivity = performance.now();
}

let renderPending = 0;

/** A client-side navigation is under way: not idle until the router has rendered the new page. */
export function holdRender() {
  renderPending++;
  touch();
}

export function releaseRender() {
  renderPending = 0;
  touch();
}

(window as any).__appSettled = () =>
  inflight === 0 && renderPending === 0 && document.readyState === "complete" && performance.now() - lastActivity > 40;

export function setLatency(ms: number) {
  latencyMs = Math.max(0, Number(ms) || 0);
}

export function trackBusy<T>(p: Promise<T>): Promise<T> {
  inflight++;
  touch();
  return p.finally(() => {
    inflight--;
    touch();
  });
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  inflight++;
  touch();
  try {
    if (latencyMs) await new Promise((r) => setTimeout(r, latencyMs));
    const res = await fetch(path, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      credentials: "same-origin",
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || (data && data.error)) {
      const err = (data && data.error) || {};
      throw new ApiError(err.message || "Something went wrong. Please try again.", err.code || "ERROR", res.status, err);
    }
    return data as T;
  } finally {
    // let React commit the state update from this response before reporting idle
    setTimeout(() => {
      inflight--;
      touch();
    }, 0);
  }
}

export const api = {
  get: <T = any>(path: string) => request<T>("GET", path),
  post: <T = any>(path: string, body: unknown = {}) => request<T>("POST", path, body),
};

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    u.set(k, v === true ? "1" : String(v));
  }
  const s = u.toString();
  return s ? `?${s}` : "";
}

export function storage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function setStorage(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* private mode */
  }
}

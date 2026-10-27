// Tiny history-API router: real URLs and deep links (/restaurant/x, /order/y), back/forward, scroll restore.
import React, { createContext, useContext, useEffect, useLayoutEffect, useState } from "react";
import { holdRender, releaseRender } from "./api";

type Loc = { path: string; search: URLSearchParams; key: number };
const RouterCtx = createContext<Loc>({ path: "/", search: new URLSearchParams(), key: 0 });
let counter = 0;

function current(): Loc {
  return { path: window.location.pathname.replace(/\/+$/, "") || "/", search: new URLSearchParams(window.location.search), key: ++counter };
}

export function navigate(to: string, opts: { replace?: boolean } = {}) {
  holdRender();
  if (to === window.location.pathname + window.location.search) {
    window.dispatchEvent(new Event("app:navigate"));
    return;
  }
  if (opts.replace) window.history.replaceState({}, "", to);
  else window.history.pushState({}, "", to);
  window.scrollTo(0, 0);
  window.dispatchEvent(new Event("app:navigate"));
}

export function RouterProvider({ children }: { children: React.ReactNode }) {
  const [loc, setLoc] = useState<Loc>(current);
  useLayoutEffect(() => {
    releaseRender();
  }, [loc]);
  useEffect(() => {
    const on = () => {
      holdRender();
      setLoc(current());
    };
    window.addEventListener("popstate", on);
    window.addEventListener("app:navigate", on);
    return () => {
      window.removeEventListener("popstate", on);
      window.removeEventListener("app:navigate", on);
    };
  }, []);
  return <RouterCtx.Provider value={loc}>{children}</RouterCtx.Provider>;
}

export function useLocation() {
  return useContext(RouterCtx);
}

export function match(pattern: string, path: string): Record<string, string> | null {
  const p = pattern.split("/").filter(Boolean);
  const s = path.split("/").filter(Boolean);
  if (p.length !== s.length) return null;
  const out: Record<string, string> = {};
  for (let i = 0; i < p.length; i++) {
    if (p[i].startsWith(":")) out[p[i].slice(1)] = decodeURIComponent(s[i]);
    else if (p[i] !== s[i]) return null;
  }
  return out;
}

type LinkProps = React.AnchorHTMLAttributes<HTMLAnchorElement> & { to: string; replace?: boolean };

export function Link({ to, replace, onClick, children, ...rest }: LinkProps) {
  return (
    <a
      href={to}
      onClick={(e) => {
        onClick?.(e);
        if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
        e.preventDefault();
        navigate(to, { replace });
      }}
      {...rest}
    >
      {children}
    </a>
  );
}

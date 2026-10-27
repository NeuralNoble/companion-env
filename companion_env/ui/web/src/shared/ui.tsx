// Shared components for every app: modal/sheet/drawer dialogs, toasts, carousels, steppers, images, banners.
import React, { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { al, config } from "./hooks";
import { Icon } from "./icons";
import { setStorage, storage } from "./api";

// ---------------------------------------------------------------------------------------------- dialogs

const stack: HTMLElement[] = [];
function syncInert() {
  const root = document.getElementById("root");
  const any = stack.length > 0;
  if (root) {
    if (any) {
      root.setAttribute("inert", "");
      root.setAttribute("aria-hidden", "true");
    } else {
      root.removeAttribute("inert");
      root.removeAttribute("aria-hidden");
    }
  }
  stack.forEach((el, i) => {
    if (i < stack.length - 1) {
      el.setAttribute("inert", "");
      el.setAttribute("aria-hidden", "true");
    } else {
      el.removeAttribute("inert");
      el.removeAttribute("aria-hidden");
    }
  });
  document.body.style.overflow = any ? "hidden" : "";
}

type ModalProps = {
  open: boolean;
  onClose?: () => void;
  label: string;
  children: React.ReactNode;
  variant?: "center" | "sheet" | "drawer" | "full";
  className?: string;
  dismissable?: boolean;
  closeButton?: boolean;
};

/** A dialog rendered over the page. While open, the page behind it is inert (hidden from the accessibility tree). */
export function Modal({ open, onClose, label, children, variant = "center", className = "", dismissable = true, closeButton = true }: ModalProps) {
  const overlay = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!open || !overlay.current) return;
    const el = overlay.current;
    stack.push(el);
    syncInert();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && dismissable && stack[stack.length - 1] === el) onClose?.();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      const i = stack.indexOf(el);
      if (i >= 0) stack.splice(i, 1);
      syncInert();
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  if (!open) return null;
  return createPortal(
    <div
      ref={overlay}
      className={`overlay overlay-${variant}`}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && dismissable) onClose?.();
      }}
    >
      <div role="dialog" aria-modal="true" aria-label={label} className={`modal modal-${variant} ${className}`}>
        {closeButton && dismissable && onClose && (
          <button type="button" className="modal-close" onClick={onClose} {...al("Close")}>
            <Icon name="close" size={20} />
          </button>
        )}
        {children}
      </div>
    </div>,
    document.getElementById("modal-root") || document.body,
  );
}

// ---------------------------------------------------------------------------------------------- toasts

type Toast = { id: number; text: string; kind: "info" | "error" | "success" };
const ToastCtx = createContext<(text: string, kind?: Toast["kind"]) => void>(() => {});
let toastId = 0;

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const show = useCallback((text: string, kind: Toast["kind"] = "info") => {
    const id = ++toastId;
    setItems((xs) => [...xs.slice(-1), { id, text, kind }]);
    window.setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 3500);
  }, []);
  useEffect(() => {
    const clear = () => setItems([]);
    window.addEventListener("app:navigate", clear);
    window.addEventListener("popstate", clear);
    return () => {
      window.removeEventListener("app:navigate", clear);
      window.removeEventListener("popstate", clear);
    };
  }, []);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      {createPortal(
        <div className="toasts" role="status" aria-live="polite">
          {items.map((t) => (
            <div key={t.id} className={`toast toast-${t.kind}`}>
              {t.kind === "success" && <Icon name="check" size={16} />}
              {t.text}
            </div>
          ))}
        </div>,
        document.getElementById("toast-root") || document.body,
      )}
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);

// ---------------------------------------------------------------------------------------------- carousel

export function Carousel({ label, children, className = "", step = 0.8 }: { label: string; children: React.ReactNode; className?: string; step?: number }) {
  const track = useRef<HTMLDivElement>(null);
  const [edge, setEdge] = useState({ start: true, end: false });
  const update = () => {
    const t = track.current;
    if (!t) return;
    setEdge({ start: t.scrollLeft < 4, end: t.scrollLeft + t.clientWidth >= t.scrollWidth - 4 });
  };
  useEffect(() => {
    update();
    const t = track.current;
    t?.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => {
      t?.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
    };
  }, []);
  const go = (dir: number) => {
    const t = track.current;
    if (t) t.scrollBy({ left: dir * t.clientWidth * step, behavior: "smooth" });
  };
  return (
    <div className={`carousel ${className}`} role="group" aria-roledescription="carousel" aria-label={label}>
      <button type="button" className="car-btn car-prev" onClick={() => go(-1)} disabled={edge.start} {...al(`Previous ${label}`)}>
        <Icon name="chevronLeft" size={18} />
      </button>
      <div className="car-track" ref={track}>
        {children}
      </div>
      <button type="button" className="car-btn car-next" onClick={() => go(1)} disabled={edge.end} {...al(`Next ${label}`)}>
        <Icon name="chevronRight" size={18} />
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- small pieces

export function Img({ src, alt, className = "", ratio }: { src?: string | null; alt: string; className?: string; ratio?: string }) {
  const [bad, setBad] = useState(!src);
  useEffect(() => setBad(!src), [src]);
  if (bad)
    return (
      <div className={`img img-fallback ${className}`} style={ratio ? { aspectRatio: ratio } : undefined} role={alt ? "img" : undefined} aria-label={alt || undefined}>
        <span aria-hidden="true">{alt.slice(0, 1)}</span>
      </div>
    );
  return <img className={`img ${className}`} src={src!} alt={alt} loading="lazy" decoding="async" onError={() => setBad(true)} style={ratio ? { aspectRatio: ratio } : undefined} />;
}

export function Stepper({ qty, name, onChange, busy, className = "" }: { qty: number; name: string; onChange: (q: number) => void; busy?: boolean; className?: string }) {
  return (
    <div className={`stepper ${className}`} role="group" aria-label={`Quantity of ${name}`}>
      <button type="button" onClick={() => onChange(qty - 1)} disabled={busy} {...al(`Remove one ${name}`)}>
        <Icon name="minus" size={14} />
      </button>
      <span className="stepper-qty" aria-live="polite">
        {qty}
      </span>
      <button type="button" onClick={() => onChange(qty + 1)} disabled={busy} {...al(`Add one more ${name}`)}>
        <Icon name="plus" size={14} />
      </button>
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="spinner-wrap" role="status" aria-label={label}>
      <span className="spinner" />
    </div>
  );
}

export function SkeletonCards({ n = 6, className = "" }: { n?: number; className?: string }) {
  return (
    <div className={`skeletons ${className}`} aria-hidden="true">
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} className="skel-card">
          <div className="skel skel-img" />
          <div className="skel skel-line" />
          <div className="skel skel-line short" />
        </div>
      ))}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="error-state" role="alert">
      <div className="error-art" aria-hidden="true">!</div>
      <h2>Something went wrong</h2>
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="btn btn-primary" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Alert({ children, kind = "error" }: { children: React.ReactNode; kind?: "error" | "warn" | "info" }) {
  return (
    <div className={`alert alert-${kind}`} role={kind === "error" ? "alert" : "status"}>
      <Icon name="info" size={16} />
      <span>{children}</span>
    </div>
  );
}

/** First-visit cookie consent bar (fixed at the bottom; covers whatever sits under it until dismissed). */
export function CookieBanner({ brand }: { brand: string }) {
  const [open, setOpen] = useState(() => config.popups && !storage(`${brand}:cookies`));
  if (!open) return null;
  const done = (v: string) => {
    setStorage(`${brand}:cookies`, v);
    setOpen(false);
  };
  return (
    <section className="cookie-bar" aria-label="Cookie consent">
      <p>
        We use cookies to personalise your experience, show relevant offers and analyse our traffic. By using {brand} you agree to our{" "}
        <span className="u">Cookie Policy</span>.
      </p>
      <div className="cookie-actions">
        <button type="button" className="btn btn-ghost" onClick={() => done("essential")}>
          Only essential
        </button>
        <button type="button" className="btn btn-primary" onClick={() => done("all")}>
          Accept all
        </button>
      </div>
    </section>
  );
}

export function useOnce(key: string): [boolean, () => void] {
  const [open, setOpen] = useState(() => config.popups && !storage(key));
  return [
    open,
    () => {
      setStorage(key, "1");
      setOpen(false);
    },
  ];
}

export function fmtMoney(x: number) {
  const r = Math.round(x * 100) / 100;
  return "₹" + (Number.isInteger(r) ? r.toLocaleString("en-IN") : r.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
}

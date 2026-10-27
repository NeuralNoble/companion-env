import React, { createContext, useContext, useEffect, useRef, useState } from "react";
import { api, qs, trackBusy } from "../shared/api";
import { al, config, refreshAll, useApi, useMediaQuery } from "../shared/hooks";
import { DietMark, Icon } from "../shared/icons";
import { AddressSheet, LoginModal, PaymentStatus } from "../shared/payment";
import { Link, match, navigate, useLocation } from "../shared/router";
import { CookieBanner, Img, Modal, useOnce } from "../shared/ui";
import { Home } from "./Home";
import { Restaurant } from "./Restaurant";
import { Cart, CheckoutPayment } from "./Cart";
import { Order, Orders } from "./Order";
import { PRIORITY, usePopupTurn } from "./popups";

export const BRAND = "zomito";
type Session = any;
const SessionCtx = createContext<{ s: Session | null; reload: () => void; login: () => void }>({ s: null, reload: () => {}, login: () => {} });
export const useSession = () => useContext(SessionCtx);

export function Logo({ small = false }: { small?: boolean }) {
  return (
    <Link to="/" className={`logo ${small ? "logo-sm" : ""}`} aria-label="zomito home">
      zomito
    </Link>
  );
}

function SearchBox({ initial = "" }: { initial?: string }) {
  const [q, setQ] = useState(initial);
  const [open, setOpen] = useState(false);
  const [sug, setSug] = useState<any>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => setQ(initial), [initial]);
  useEffect(() => {
    if (q.trim().length < 2) {
      setSug(null);
      return;
    }
    let cancelled = false;
    // debounce typing; tracked so automation waits for the suggestions like a person would
    trackBusy(new Promise((r) => window.setTimeout(r, 120))).then(() => {
      if (!cancelled) api.get(`/api/suggest${qs({ q })}`).then(setSug).catch(() => setSug(null));
    });
    return () => {
      cancelled = true;
    };
  }, [q]);
  useEffect(() => {
    const off = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", off);
    return () => document.removeEventListener("mousedown", off);
  }, []);
  const go = (query: string) => {
    setOpen(false);
    navigate(`/${qs({ q: query.trim() })}`);
  };
  const show = open && sug && (sug.restaurants.length || sug.dishes.length);
  return (
    <div className="search" ref={box} role="search">
      <Icon name="search" size={19} className="search-ico" />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          go(q);
        }}
      >
        <input
          type="search"
          value={q}
          placeholder="Search for restaurant, cuisine or a dish"
          aria-label="Search for restaurant, cuisine or a dish"
          onChange={(e) => {
            setQ(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
        />
      </form>
      {show ? (
        <div className="suggest" aria-label="Search suggestions">
          <ul>
            {sug.dishes.map((d: any) => (
              <li key={"d" + d.name}>
                <button type="button" className="sug-row" onClick={() => go(d.name)}>
                  <Img src={d.image} alt={d.name} className="sug-img" />
                  <span>
                    <b>{d.name}</b>
                    <small>Dish</small>
                  </span>
                </button>
              </li>
            ))}
            {sug.restaurants.map((r: any) => (
              <li key={"r" + r.slug}>
                <Link to={`/ncr/${r.slug}/order`} className="sug-row" onClick={() => setOpen(false)}>
                  <Img src={r.image} alt={r.name} className="sug-img sq" />
                  <span>
                    <b>{r.name}</b>
                    <small>
                      Restaurant · {r.locality} · {r.open ? `${r.rating} ★ · ${r.eta_label}` : "Currently closed"}
                    </small>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function UserMenu() {
  const { s, login, reload } = useSession();
  const [open, setOpen] = useState(false);
  if (!s) return null;
  if (!s.user.logged_in)
    return (
      <div className="hdr-auth">
        <button type="button" className="hdr-link" onClick={login}>
          Log in
        </button>
        <button type="button" className="hdr-link hide-m" onClick={login}>
          Sign up
        </button>
      </div>
    );
  const first = (s.user.name || "").split(" ")[0];
  return (
    <div className="usermenu">
      <button type="button" className="avatar-btn" onClick={() => setOpen(!open)} aria-expanded={open} {...al(`Account: ${s.user.name}`)}>
        <span className="avatar" aria-hidden="true">
          {first.slice(0, 1)}
        </span>
        <span className="hide-m">{first}</span>
        <Icon name="chevronDown" size={16} className="hide-m" />
      </button>
      {open && (
        <div className="menu-pop" role="menu" aria-label="Account menu">
          <Link to="/orders" role="menuitem" onClick={() => setOpen(false)}>
            Your orders
          </Link>
          <Link to="/cart" role="menuitem" onClick={() => setOpen(false)}>
            Cart
          </Link>
          <button
            type="button"
            role="menuitem"
            onClick={async () => {
              setOpen(false);
              await api.post("/api/session/logout");
              reload();
            }}
          >
            Log out
          </button>
        </div>
      )}
    </div>
  );
}

function LocationButton({ compact = false }: { compact?: boolean }) {
  const { s, reload } = useSession();
  const [open, setOpen] = useState(false);
  if (!s) return <div className="loc" />;
  const pick = async (key: string) => {
    await api.post("/api/session/address", { key });
    setOpen(false);
    reload();
    refreshAll();
  };
  return (
    <>
      <button type="button" className={`loc ${compact ? "loc-compact" : ""}`} onClick={() => setOpen(true)} {...al(`Delivery location: ${s.address.label}, ${s.address.text}. Change`)}>
        <Icon name="pin" size={20} className="loc-pin" />
        {compact ? (
          <span className="loc-text">
            <b>
              {s.address.label} <Icon name="chevronDown" size={14} />
            </b>
            <small>{s.address.text}</small>
          </span>
        ) : (
          <>
            <span className="loc-area">{s.address.area}</span>
            <Icon name="chevronDown" size={16} />
          </>
        )}
      </button>
      <AddressSheet open={open} onClose={() => setOpen(false)} addresses={s.addresses} current={s.address.key} onPick={pick} />
    </>
  );
}

function Header() {
  const loc = useLocation();
  const isHome = loc.path === "/";
  const mobile = useMediaQuery("(max-width: 767px)");
  const q = loc.search.get("q") || "";
  if (mobile)
    return (
      <header className="hdr-m">
        <div className="hdr-m-top">
          <Logo small />
          <UserMenu />
        </div>
        {isHome && (
          <div className="hdr-m-loc">
            <LocationButton compact />
          </div>
        )}
        {isHome && <SearchBox initial={q} />}
      </header>
    );
  return (
    <header className="hdr">
      <div className="container hdr-row">
        <Logo />
        <div className="hdr-search">
          <LocationButton />
          <span className="hdr-div" aria-hidden="true" />
          <SearchBox initial={q} />
        </div>
        <UserMenu />
      </div>
    </header>
  );
}

function CartBar() {
  const { s } = useSession();
  const loc = useLocation();
  const { data } = useApi<any>("/api/cart");
  if (!data || data.empty) return null;
  if (!(loc.path === "/" || loc.path.startsWith("/ncr/"))) return null;
  const n = data.count;
  return (
    <div className="cartbar-wrap">
      <Link to="/cart" className="cartbar" aria-label={`${n} item${n > 1 ? "s" : ""} added, ${fmt(data.subtotal)} plus taxes. View cart`}>
        <span className="cartbar-left">
          <b>
            {n} item{n > 1 ? "s" : ""} added
          </b>
          <small>
            {data.restaurant.name} · {fmt(data.subtotal)} plus taxes
          </small>
        </span>
        <span className="cartbar-cta">
          View cart <Icon name="chevronRight" size={18} />
        </span>
      </Link>
    </div>
  );
}

const fmt = (x: number) => "₹" + Math.round(x).toLocaleString("en-IN");

function BottomNav() {
  const mobile = useMediaQuery("(max-width: 767px)");
  const loc = useLocation();
  if (!mobile || loc.path !== "/") return null;
  return (
    <nav className="bnav" aria-label="Sections">
      <a href="http://bookings.local/" className="bnav-i">
        <Icon name="note" size={22} />
        <span>Dining Out</span>
      </a>
      <span className="bnav-i on" aria-current="page">
        <Icon name="bag" size={22} />
        <span>Delivery</span>
      </span>
    </nav>
  );
}

function AppPrompt() {
  const mobile = useMediaQuery("(max-width: 767px)");
  const [open, close] = useOnce("zomito:app-prompt");
  const turn = usePopupTurn("app-prompt", PRIORITY.appPrompt, open && mobile);
  return (
    <Modal open={turn} onClose={close} label="zomito is better on the app" variant="sheet" className="appsheet" closeButton={false}>
      <div className="appsheet-art" aria-hidden="true">
        <span className="logo">zomito</span>
      </div>
      <h2 className="modal-title center">zomito is better on the app</h2>
      <p className="modal-text center">Get faster ordering, live order tracking and exclusive app-only offers.</p>
      <button type="button" className="btn btn-primary btn-block btn-lg" onClick={close}>
        Use the app
      </button>
      <button type="button" className="btn btn-link btn-block" onClick={close}>
        Continue on browser
      </button>
    </Modal>
  );
}

function PromoPopup() {
  const mobile = useMediaQuery("(max-width: 767px)");
  const loc = useLocation();
  const [open, close] = useOnce("zomito:promo");
  const turn = usePopupTurn("promo", PRIORITY.promo, open && !mobile && loc.path === "/");
  return (
    <Modal open={turn} onClose={close} label="Offer for you" variant="center" className="promo">
      <div className="promo-art" aria-hidden="true">
        <span>60%</span>
        <small>OFF</small>
      </div>
      <h2 className="modal-title center">60% OFF your first order*</h2>
      <p className="modal-text center">New to zomito? Get 60% OFF up to ₹120 on your first order with code TRYNEW. *For new users only.</p>
      <button type="button" className="btn btn-primary btn-block" onClick={close}>
        Order now
      </button>
    </Modal>
  );
}

function Footer() {
  return (
    <footer className="ftr">
      <div className="container">
        <div className="ftr-top">
          <span className="logo">zomito</span>
          <span className="ftr-loc">India · English</span>
        </div>
        <div className="ftr-cols">
          <div>
            <h4>About zomito</h4>
            <span>Who we are</span>
            <span>Work with us</span>
            <span>Report fraud</span>
          </div>
          <div>
            <h4>For restaurants</h4>
            <span>Partner with us</span>
            <span>Apps for you</span>
          </div>
          <div>
            <h4>Learn more</h4>
            <span>Privacy</span>
            <span>Security</span>
            <span>Terms</span>
          </div>
        </div>
        <p className="ftr-fine">
          By continuing past this page, you agree to our Terms of Service, Cookie Policy, Privacy Policy and Content Policies. zomito is a
          simulated app for research; restaurants, prices and offers are fictional.
        </p>
      </div>
    </footer>
  );
}

function NotFound() {
  return (
    <div className="container notfound">
      <h1>This page could not be found</h1>
      <p>The link may be broken, or the page may have been moved.</p>
      <Link to="/" className="btn btn-primary">
        Go to home
      </Link>
    </div>
  );
}

export function App() {
  const sess = useApi<any>("/api/session");
  const loc = useLocation();
  const [loginOpen, setLoginOpen] = useState(false);
  useEffect(() => {
    const on = () => sess.reload();
    window.addEventListener("app:refresh", on);
    return () => window.removeEventListener("app:refresh", on);
  }, []);
  let page: React.ReactNode;
  let m: Record<string, string> | null;
  const p = loc.path;
  if (p === "/") page = <Home />;
  else if ((m = match("/ncr/:slug/order", p)) || (m = match("/ncr/:slug", p))) page = <Restaurant slug={m.slug} key={m.slug} />;
  else if (p === "/cart") page = <Cart />;
  else if (p === "/checkout/payment") page = <CheckoutPayment />;
  else if ((m = match("/payment/:id", p)))
    page = (
      <div className="container page-pad">
        <PaymentStatus id={m.id} brand={BRAND} />
      </div>
    );
  else if ((m = match("/order/:id", p)) || (m = match("/orders/:id", p))) page = <Order id={m.id} key={m.id} />;
  else if (p === "/orders") page = <Orders />;
  else page = <NotFound />;
  const bare = p === "/checkout/payment" || p.startsWith("/payment/");
  useEffect(() => {
    const titles: Record<string, string> = { "/cart": "Cart", "/orders": "Your orders", "/checkout/payment": "Payment options" };
    if (titles[p]) document.title = `${titles[p]} | zomito`;
    else if (p === "/") document.title = "zomito | Order Food Online from Restaurants Near You";
    else if (p.startsWith("/payment/")) document.title = "Payment | zomito";
  }, [p]);
  return (
    <SessionCtx.Provider value={{ s: sess.data, reload: sess.reload, login: () => setLoginOpen(true) }}>
      <div className={`app ${bare ? "app-bare" : ""}`}>
        {!bare && <Header />}
        <main className="main">{page}</main>
        {!bare && p === "/" && <Footer />}
        <CartBar />
        <BottomNav />
      </div>
      <CookieBanner brand={BRAND} />
      {config.popups && <AppPrompt />}
      {config.popups && <PromoPopup />}
      <LoginModal
        open={loginOpen}
        onClose={() => setLoginOpen(false)}
        brand={BRAND}
        onDone={() => {
          setLoginOpen(false);
          sess.reload();
          refreshAll();
        }}
      />
    </SessionCtx.Provider>
  );
}

export { DietMark };

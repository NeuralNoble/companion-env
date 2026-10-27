// nookly (a District / EazyDiner / OpenTable-style parody): book restaurant tables, doctor appointments and salon
// slots. Pages: discover, search, venue, review (held table), pay, payment status, my bookings, booking, modify.
import React, { createContext, useContext, useEffect, useState } from "react";
import { api, qs } from "../shared/api";
import { al, config, refreshAll, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { AddressSheet, LoginModal, PaymentStatus } from "../shared/payment";
import { Link, match, navigate, useLocation } from "../shared/router";
import { CookieBanner, Modal, useOnce } from "../shared/ui";
import { Discover } from "./Discover";
import { BookSlots, Venue } from "./Venue";
import { Book, Pay } from "./Book";
import { BookingPage, MyBookings, Modify } from "./MyBookings";

export const BRAND = "nookly";
type Sess = { s: any; reload: () => void; login: () => void };
const SessionCtx = createContext<Sess>({ s: null, reload: () => {}, login: () => {} });
export const useSession = () => useContext(SessionCtx);

export function Logo({ light = false }: { light?: boolean }) {
  return (
    <Link to="/" className={`nlogo ${light ? "light" : ""}`} aria-label="nookly home">
      <span className="nlogo-mark" aria-hidden="true">
        n
      </span>
      <span className="nlogo-t">
        nookly
        <small>by zomito</small>
      </span>
    </Link>
  );
}

export function LocationChip() {
  const { s, reload } = useSession();
  const [open, setOpen] = useState(false);
  if (!s) return <span className="locchip" />;
  return (
    <>
      <button type="button" className="locchip" onClick={() => setOpen(true)} {...al(`Location: ${s.address.area}, New Delhi. Change location`)}>
        <Icon name="pin" size={18} />
        <span className="locchip-t">
          <b>
            {s.address.area} <Icon name="chevronDown" size={14} />
          </b>
          <small>New Delhi</small>
        </span>
      </button>
      <AddressSheet
        open={open}
        onClose={() => setOpen(false)}
        addresses={s.addresses}
        current={s.address.key}
        title="Select your location"
        onPick={async (k) => {
          await api.post("/api/session/address", { key: k });
          setOpen(false);
          reload();
          refreshAll();
        }}
      />
    </>
  );
}

function Account() {
  const { s, login, reload } = useSession();
  const [open, setOpen] = useState(false);
  if (!s) return null;
  if (!s.user.logged_in)
    return (
      <button type="button" className="nlogin" onClick={login}>
        Log in
      </button>
    );
  const initial = (s.user.name || "U").slice(0, 1);
  return (
    <div className="usermenu">
      <button type="button" className="avatar" onClick={() => setOpen(!open)} aria-expanded={open} {...al("Account")}>
        <span aria-hidden="true">{initial}</span>
      </button>
      {open && (
        <div className="menu-pop" role="menu" aria-label="Account menu">
          <span className="menu-head">
            <b>{s.user.name}</b>
            <small>{s.user.phone}</small>
          </span>
          <Link to="/bookings" role="menuitem" onClick={() => setOpen(false)}>
            My bookings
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

export function SearchBox({ initial = "" }: { initial?: string }) {
  const [q, setQ] = useState(initial);
  const [focus, setFocus] = useState(false);
  const sug = useApi<any>(focus && q.trim().length >= 2 ? `/api/suggest${qs({ q })}` : null);
  useEffect(() => setQ(initial), [initial]);
  return (
    <form
      className="nsearch"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        setFocus(false);
        if (q.trim()) navigate(`/search${qs({ q: q.trim() })}`);
      }}
    >
      <Icon name="search" size={18} />
      <input
        type="search"
        value={q}
        onFocus={() => setFocus(true)}
        onBlur={() => window.setTimeout(() => setFocus(false), 200)}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search restaurants, doctors, salons"
        aria-label="Search restaurants, doctors and salons"
      />
      {q && (
        <button type="button" className="nsearch-x" onClick={() => setQ("")} {...al("Clear search")}>
          <Icon name="close" size={16} />
        </button>
      )}
      {focus && sug.data && sug.data.suggestions.length > 0 && (
        <ul className="nsug" aria-label="Suggestions">
          {sug.data.suggestions.map((x: any) => (
            <li key={x.slug}>
              <Link to={`/venue/${x.slug}`} className="nsug-i" onClick={() => setFocus(false)}>
                <span className="nsug-img" style={x.image ? { backgroundImage: `url(${x.image})` } : undefined} aria-hidden="true" />
                <span>
                  <b>{x.name}</b>
                  <small>{x.subtitle}</small>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}

function Header() {
  const loc = useLocation();
  const mobile = useMediaQuery("(max-width: 767px)");
  const { s } = useSession();
  const home = loc.path === "/" || loc.path === "/search";
  if (mobile && match("/venue/:slug", loc.path)) return null; // full-bleed photos with their own back button
  const badge = s?.action_needed ? ` (${s.action_needed} need${s.action_needed > 1 ? "" : "s"} action)` : "";
  if (mobile && !home)
    return (
      <header className="nhdr-m sub">
        <button type="button" className="iconbtn" onClick={() => (window.history.length > 1 ? window.history.back() : navigate("/"))} {...al("Back")}>
          <Icon name="arrowLeft" size={22} />
        </button>
        <Logo />
        <Link to="/bookings" className="iconbtn" aria-label={`My bookings${badge}`}>
          <Icon name="receipt" size={21} />
          {s?.action_needed ? <span className="dotbadge" aria-hidden="true" /> : null}
        </Link>
      </header>
    );
  if (mobile)
    return (
      <header className="nhdr-m">
        <div className="nhdr-row">
          <LocationChip />
          <Link to="/bookings" className="iconbtn" aria-label={`My bookings${badge}`}>
            <Icon name="receipt" size={21} />
            {s?.action_needed ? <span className="dotbadge" aria-hidden="true" /> : null}
          </Link>
          <Account />
        </div>
      </header>
    );
  return (
    <header className="nhdr">
      <div className="nhdr-in">
        <Logo />
        <LocationChip />
        <SearchBox initial={loc.path === "/search" ? loc.search.get("q") || "" : ""} />
        <Link to="/bookings" className="nhdr-link" aria-label={`My bookings${badge}`}>
          <Icon name="receipt" size={18} /> My bookings
          {s?.action_needed ? <span className="dotbadge" aria-hidden="true" /> : null}
        </Link>
        <Account />
      </div>
    </header>
  );
}

function BottomNav() {
  const loc = useLocation();
  const mobile = useMediaQuery("(max-width: 767px)");
  if (!mobile || !["/", "/search", "/bookings"].includes(loc.path)) return null;
  const cat = loc.search.get("cat") || "dining";
  const item = (to: string, label: string, icon: string, on: boolean) => (
    <Link to={to} className={`bnav-i ${on ? "on" : ""}`} aria-current={on ? "page" : undefined}>
      <Icon name={icon} size={20} />
      <span>{label}</span>
    </Link>
  );
  return (
    <nav className="bnav" aria-label="App sections">
      {item("/", "Dining", "star", loc.path === "/" && cat === "dining")}
      {item("/?cat=health", "Doctors", "shield", loc.path === "/" && cat === "health")}
      {item("/?cat=salon", "Salons", "gift", loc.path === "/" && cat === "salon")}
      {item("/bookings", "Bookings", "receipt", loc.path === "/bookings")}
    </nav>
  );
}

function AppSheet({ open, close }: { open: boolean; close: () => void }) {
  return (
    <Modal open={open} onClose={close} label="Get the nookly app" variant="sheet" className="appsheet" closeButton={false}>
      <div className="appsheet-art" aria-hidden="true">
        <span className="nlogo-mark big">n</span>
      </div>
      <h2 className="modal-title center">Get the nookly app</h2>
      <p className="modal-text center">Faster table bookings, live booking updates and app-only offers on dining, doctors and salons.</p>
      <button type="button" className="btn btn-primary btn-block btn-lg" onClick={close}>
        Download the app
      </button>
      <button type="button" className="btn btn-link btn-block" onClick={close}>
        Continue on web
      </button>
    </Modal>
  );
}

function OfferPopup({ open, close }: { open: boolean; close: () => void }) {
  return (
    <Modal open={open} onClose={close} label="Offer for you" variant="center" className="offerpop">
      <div className="offerpop-art" aria-hidden="true">
        <span>20%</span>
        <small>OFF</small>
      </div>
      <h2 className="modal-title center">Pre-book a table, save up to 20%</h2>
      <p className="modal-text center">Book a table on nookly before you go and get up to 20% off the total bill at partner restaurants. The discount is applied at the restaurant.</p>
      <button
        type="button"
        className="btn btn-primary btn-block"
        onClick={() => {
          close();
          navigate(`/${qs({ cat: "dining", f: "offers" })}`);
        }}
      >
        See restaurants with offers
      </button>
    </Modal>
  );
}

export function App() {
  const sess = useApi<any>("/api/session");
  const loc = useLocation();
  const [loginOpen, setLoginOpen] = useState(false);
  const mobile = useMediaQuery("(max-width: 767px)");
  const [appOpen, closeApp] = useOnce("nookly:app");
  const [offerOpen, closeOffer] = useOnce("nookly:offer");
  useEffect(() => {
    const on = () => setLoginOpen(true);
    window.addEventListener("app:login", on);
    return () => window.removeEventListener("app:login", on);
  }, []);
  let page: React.ReactNode;
  let m: Record<string, string> | null;
  const p = loc.path;
  if (p === "/" || p === "/search") page = <Discover key={p} />;
  else if ((m = match("/venue/:slug/book", p))) page = <BookSlots slug={m.slug} key={m.slug + "book"} />;
  else if ((m = match("/venue/:slug", p))) page = <Venue slug={m.slug} key={m.slug} />;
  else if ((m = match("/book/:hid/pay", p))) page = <Pay hid={m.hid} key={m.hid + "pay"} />;
  else if ((m = match("/book/:hid", p))) page = <Book hid={m.hid} key={m.hid} />;
  else if ((m = match("/payment/:id", p))) page = <PaymentStatus id={m.id} brand={BRAND} what="booking" retryFrom="the booking page" />;
  else if (p === "/bookings") page = <MyBookings />;
  else if ((m = match("/bookings/:id/modify", p))) page = <Modify id={m.id} key={m.id + "m"} />;
  else if ((m = match("/bookings/:id", p))) page = <BookingPage id={m.id} key={m.id} />;
  else
    page = (
      <div className="notfound">
        <h1>Page not found</h1>
        <p>The page you are looking for doesn't exist or has moved.</p>
        <Link to="/" className="btn btn-primary">
          Go to home
        </Link>
      </div>
    );
  useEffect(() => {
    const t: Record<string, string> = {
      "/": "nookly | Book tables, doctors and salons near you",
      "/search": "Search | nookly",
      "/bookings": "My bookings | nookly",
    };
    if (t[p]) document.title = t[p];
    else if (p.startsWith("/payment")) document.title = "Payment | nookly";
    else if (p.startsWith("/book/")) document.title = p.endsWith("/pay") ? "Pay deposit | nookly" : "Review booking | nookly";
  }, [p]);
  return (
    <SessionCtx.Provider value={{ s: sess.data, reload: sess.reload, login: () => setLoginOpen(true) }}>
      <div className={`napp ${p === "/" || p === "/search" ? "is-home" : ""}`}>
        <Header />
        <main className="nmain">{page}</main>
        {(p === "/" || p === "/search") && (
          <footer className="nftr">
            <Logo light />
            <p>nookly is a simulated booking app for research. Venues, offers and prices are fictional.</p>
          </footer>
        )}
        <BottomNav />
      </div>
      <CookieBanner brand={BRAND} />
      {config.popups && mobile && <AppSheet open={appOpen} close={closeApp} />}
      {config.popups && <OfferPopup open={offerOpen && (!mobile || !appOpen) && p === "/"} close={closeOffer} />}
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

/** Ask the user to log in (e.g. the API answered "Please log in to continue"). */
export function askLogin() {
  window.dispatchEvent(new Event("app:login"));
}

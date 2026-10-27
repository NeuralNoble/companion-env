import React, { createContext, useContext, useEffect, useState } from "react";
import { api } from "../shared/api";
import { al, config, refreshAll, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { LoginModal } from "../shared/payment";
import { Link, match, navigate, useLocation } from "../shared/router";
import { CookieBanner, Modal, useOnce, useToast } from "../shared/ui";
import { Home } from "./Home";
import { Search } from "./Search";
import { Ride } from "./Ride";
import { PaymentWait, Trip, Trips } from "./Trip";

export const BRAND_FALLBACK = "Ubar";
type Sess = { s: any; reload: () => void; login: () => void; brand: string };
const SessionCtx = createContext<Sess>({ s: null, reload: () => {}, login: () => {}, brand: BRAND_FALLBACK });
export const useSession = () => useContext(SessionCtx);

export function Logo({ light = false }: { light?: boolean }) {
  const { brand } = useSession();
  return (
    <Link to="/" className={`rlogo ${light ? "rlogo-light" : ""}`} aria-label={`${brand} home`}>
      {brand}
    </Link>
  );
}

function AccountMenu({ light = false }: { light?: boolean }) {
  const { s, login, reload } = useSession();
  const [open, setOpen] = useState(false);
  if (!s) return null;
  if (!s.user.logged_in)
    return (
      <button type="button" className={`rpill ${light ? "rpill-dark" : ""}`} onClick={login}>
        <Icon name="user" size={16} /> Log in
      </button>
    );
  return (
    <div className="rmenu">
      <button type="button" className={`rpill ${light ? "rpill-dark" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open} {...al("Account")}>
        <span className="ravatar-s" aria-hidden="true">
          {s.user.name?.[0]}
        </span>
        <span className="hide-m">{s.user.name?.split(" ")[0]}</span>
        <Icon name="chevronDown" size={14} />
      </button>
      {open && (
        <div className="rmenu-pop" role="menu" aria-label="Account menu">
          <span className="rmenu-head">
            <b>{s.user.name}</b>
            <small>{s.user.phone}</small>
          </span>
          <Link to="/trips" role="menuitem" onClick={() => setOpen(false)}>
            Your trips
          </Link>
          <Link to="/search?schedule=1" role="menuitem" onClick={() => setOpen(false)}>
            Schedule a ride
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

/** Desktop: black top bar like the real web app. Mobile pages float their own controls over the map. */
function TopBar() {
  const loc = useLocation();
  const p = loc.path;
  const on = (x: boolean) => (x ? "on" : "");
  return (
    <header className="rtop">
      <div className="rtop-in">
        <Logo light />
        <nav className="rtop-nav" aria-label="Main">
          <Link to="/" className={on(p === "/" || p === "/search" || p === "/ride")}>
            <Icon name="direction" size={16} /> Ride
          </Link>
          <Link to="/search?schedule=1" className="">
            <Icon name="clock" size={16} /> Reserve
          </Link>
          <Link to="/trips" className={on(p.startsWith("/trip"))}>
            <Icon name="receipt" size={16} /> Your trips
          </Link>
        </nav>
        <AccountMenu light />
      </div>
    </header>
  );
}

export function MobileBar({ title, back = true, transparent = false }: { title?: string; back?: boolean; transparent?: boolean }) {
  return (
    <header className={`rbar ${transparent ? "rbar-t" : ""}`}>
      {back ? (
        <button type="button" className="rround" onClick={() => (window.history.length > 1 ? window.history.back() : navigate("/"))} {...al("Back")}>
          <Icon name="arrowLeft" size={22} />
        </button>
      ) : (
        <Logo />
      )}
      {title && <h1 className="rbar-t1">{title}</h1>}
      <span className="rbar-sp" />
      {!back && <AccountMenu />}
    </header>
  );
}

/** First visit: ask for location like the real web apps do (the browser has no location to share). */
function LocationPrompt() {
  const [open, close] = useOnce("ubar:location");
  const toast = useToast();
  const loc = useLocation();
  if (!(loc.path === "/" || loc.path === "/search")) return null;
  return (
    <Modal open={open} onClose={close} label="We need your location" variant="sheet" className="rlocpop" closeButton={false}>
      <div className="rlocpop-ico" aria-hidden="true">
        <Icon name="pin" size={40} />
      </div>
      <h2 className="modal-title center">We need your location</h2>
      <p className="modal-text center">
        Allow location access for an <b>accurate pickup</b> and <b>faster booking</b>.
      </p>
      <button
        type="button"
        className="btn rbtn btn-block btn-lg"
        onClick={() => {
          close();
          toast("We couldn't detect your location. Please enter your pickup location.", "error");
        }}
      >
        Allow location access
      </button>
      <button type="button" className="btn btn-link btn-block rlink" onClick={close}>
        Enter pickup manually
      </button>
    </Modal>
  );
}

export function App() {
  const sess = useApi<any>("/api/session");
  const loc = useLocation();
  const desktop = useMediaQuery("(min-width: 900px)");
  const [loginOpen, setLoginOpen] = useState(false);
  const brand = sess.data?.brand || BRAND_FALLBACK;
  const p = loc.path;
  let page: React.ReactNode;
  let m: Record<string, string> | null;
  let title = `${brand} - Request a ride`;
  if (p === "/") page = <Home />;
  else if (p === "/search") (page = <Search key="search" />), (title = `Plan your ride | ${brand}`);
  else if (p === "/ride") (page = <Ride key={loc.search.toString()} />), (title = `Choose a ride | ${brand}`);
  else if ((m = match("/trip/:id", p)) || (m = match("/rides/:id", p)) || (m = match("/trip/:id/receipt", p)) || (m = match("/rides/:id/receipt", p)))
    (page = <Trip id={m.id} key={m.id} />), (title = `Your trip | ${brand}`);
  else if (p === "/trips" || p === "/rides") (page = <Trips />), (title = `Your trips | ${brand}`);
  else if ((m = match("/payment/:id", p))) (page = <PaymentWait id={m.id} key={m.id} />), (title = `Payment | ${brand}`);
  else
    page = (
      <div className="rnotfound">
        <h1>Page not found</h1>
        <p>The page you're looking for doesn't exist.</p>
        <Link to="/" className="btn rbtn">
          Book a ride
        </Link>
      </div>
    );
  useEffect(() => {
    document.title = title;
  }, [title]);
  return (
    <SessionCtx.Provider value={{ s: sess.data, reload: sess.reload, login: () => setLoginOpen(true), brand }}>
      <div className={`rapp ${desktop ? "is-d" : "is-m"}`}>
        {desktop && <TopBar />}
        <main className="rmain">{page}</main>
      </div>
      <CookieBanner brand={brand} />
      {config.popups && <LocationPrompt />}
      <LoginModal
        open={loginOpen}
        onClose={() => setLoginOpen(false)}
        brand={brand}
        onDone={() => {
          setLoginOpen(false);
          sess.reload();
          refreshAll();
        }}
      />
    </SessionCtx.Provider>
  );
}

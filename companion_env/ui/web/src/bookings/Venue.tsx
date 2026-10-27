// Venue page: gallery, info, offers (with the pre-book timer), Overview / Menu / Offers / Reviews tabs and the slot
// picker (date, guests, lunch/dinner session, time). Also the shared hold action and the "slot was just taken" dialog.
import React, { useEffect, useRef, useState } from "react";
import { api, ApiError, qs } from "../shared/api";
import { al, useApi, useMediaQuery } from "../shared/hooks";
import { DietMark, Icon } from "../shared/icons";
import { Link, navigate, useLocation } from "../shared/router";
import { Alert, ErrorState, Img, Modal, Spinner, useToast } from "../shared/ui";
import { askLogin } from "./App";
import { bookUrl, guestsLabel } from "./Discover";

// ------------------------------------------------------------------------------------------- hold a time

export type Taken = { title: string; message: string; alternatives: any[]; venue?: any } | null;

export function useBookSlot(onTaken?: () => void) {
  const [busy, setBusy] = useState(false);
  const [taken, setTaken] = useState<Taken>(null);
  const go = async (slotId: string, guests: number | string, venue?: any, service?: string | null) => {
    setBusy(true);
    try {
      const r = await api.post("/api/holds", { slot_id: slotId, guests: Number(guests), service: service || undefined });
      setTaken(null);
      navigate(`/book/${r.hold_id}`);
    } catch (e) {
      const err = e as ApiError;
      if (err.status === 401) askLogin();
      else {
        const isTaken = err.code === "SLOT_TAKEN";
        setTaken({ title: isTaken ? "This slot was just taken" : "Couldn't book this time", message: err.message, alternatives: err.data?.alternatives || [], venue });
        onTaken?.();
      }
    } finally {
      setBusy(false);
    }
  };
  return { busy, taken, go, closeTaken: () => setTaken(null) };
}

export function TakenDialog({ state, onClose, onPick, prefs, onSeeAll }: { state: Taken; onClose: () => void; onPick: (slotId: string) => void; prefs?: any; onSeeAll?: () => void }) {
  return (
    <Modal open={!!state} onClose={onClose} label={state?.title || "This slot was just taken"} variant="center" className="taken">
      {state && (
        <>
          <div className="taken-art" aria-hidden="true">
            <Icon name="clock" size={30} />
          </div>
          <h2 className="modal-title center">{state.title}</h2>
          <p className="modal-text center" role="alert">
            {state.message}
          </p>
          {state.alternatives.length > 0 && (
            <>
              <h3 className="taken-h">Other times{state.venue?.name ? ` at ${state.venue.name}` : ""}</h3>
              <div className="slotchips center" role="group" aria-label="Other available times">
                {state.alternatives.map((a: any) => (
                  <button key={a.id} type="button" className="slotchip" onClick={() => onPick(a.id)} {...al(`Book ${a.label} instead`)}>
                    {a.label}
                  </button>
                ))}
              </div>
            </>
          )}
          <div className="modal-actions">
            {state.venue?.slug && !onSeeAll ? (
              <button
                type="button"
                className="btn btn-outline"
                onClick={() => {
                  onClose();
                  navigate(bookUrl(state.venue.slug, prefs || {}));
                }}
              >
                See all times
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-outline"
                onClick={() => {
                  onClose();
                  onSeeAll?.();
                }}
              >
                See all times
              </button>
            )}
          </div>
        </>
      )}
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------- slot picker

export function SlotPicker({ b, onDate, onGuests, sel, onSel, guestWord = "guest", mode = "book", offers = 0 }: { b: any; onDate: (d: string) => void; onGuests?: (n: number) => void; sel: string | null; onSel: (id: string) => void; guestWord?: string; mode?: "book" | "modify"; offers?: number }) {
  const [session, setSession] = useState<string | null>(b.session);
  useEffect(() => setSession(b.session), [b.date, b.guests, b.session]);
  const cur = b.sessions.find((x: any) => x.id === session) || b.sessions[0];
  const word = (n: number) => guestsLabel(n, guestWord);
  return (
    <div className="picker">
      {onGuests && (
        <div className="pk-sec pk-guests">
          <h2 className="pk-h">Select number of {guestWord === "person" ? "people" : `${guestWord}s`}</h2>
          <label className="guestsel">
            <Icon name="user" size={16} />
            <select value={b.guests} onChange={(e) => onGuests(Number(e.target.value))} aria-label="Guests">
              {Array.from({ length: Math.max(b.max_party, Math.min(b.guests, 20)) }, (_, i) => i + 1).map((n) => (
                <option key={n} value={n}>
                  {word(n)}
                </option>
              ))}
            </select>
            <Icon name="chevronDown" size={16} />
          </label>
        </div>
      )}
      <div className="pk-sec">
        <h2 className="pk-h big">Select day and time</h2>
        <div className="datechips" role="radiogroup" aria-label="Date">
          <span className="month" aria-hidden="true">
            {(b.dates[0]?.sub || "").split(" ").pop()}
          </span>
          {b.dates.map((d: any) => {
            const name = d.label === d.sub.slice(0, 3) ? d.sub : `${d.label}, ${d.sub}`;
            const [wd, rest] = d.sub.split(", ");
            return (
              <label key={d.value} className={`datechip ${d.value === b.date ? "on" : ""} ${d.has ? "" : "off"}`}>
                <input type="radio" name="pkdate" checked={d.value === b.date} disabled={!d.has} onChange={() => onDate(d.value)} aria-label={d.has && !d.count ? `${name}, fully booked` : name} />
                <b aria-hidden="true">{(rest || "").split(" ")[0]}</b>
                <small aria-hidden="true">{d.label === "Today" ? "Today" : wd}</small>
              </label>
            );
          })}
        </div>
      </div>
      {b.too_big ? (
        <Alert kind="warn">{b.too_big_note}</Alert>
      ) : b.sessions.length === 0 ? (
        <p className="pk-empty">No times left on this day. Please pick another date.</p>
      ) : (
        <div className="pk-sec">
          <div className="sesstabs" role="tablist" aria-label="Time of day">
            {b.sessions.map((x: any) => (
              <button key={x.id} type="button" role="tab" aria-selected={x.id === cur.id} className={`sesstab ${x.id === cur.id ? "on" : ""}`} onClick={() => setSession(x.id)}>
                {x.label}
                <small>{x.count ? `${x.count} slot${x.count === 1 ? "" : "s"}` : "Full"}</small>
              </button>
            ))}
          </div>
          <div className="slots" role="radiogroup" aria-label={`${cur.label} times`}>
            {cur.slots.map((s: any) => (
              <label key={s.id} className={`slot ${s.state} ${sel === s.id ? "on" : ""}`}>
                <input
                  type="radio"
                  name="pkslot"
                  checked={sel === s.id}
                  disabled={s.state === "full" || s.state === "current"}
                  onChange={() => onSel(s.id)}
                  aria-label={`${s.label}${s.note ? `, ${s.note.toLowerCase()}` : ""}`}
                />
                <b aria-hidden="true">{s.label}</b>
                {s.note ? (
                  <small aria-hidden="true">{s.note}</small>
                ) : offers > 0 && mode === "book" ? (
                  <small className="offers" aria-hidden="true">
                    {offers} offer{offers > 1 ? "s" : ""}
                  </small>
                ) : null}
              </label>
            ))}
          </div>
          {mode === "book" && cur.count === 0 && <p className="pk-empty">Everything is booked for {cur.label.toLowerCase()}. Try another session or date.</p>}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------- venue page

function Gallery({ v }: { v: any }) {
  const [open, setOpen] = useState(false);
  const [idx, setIdx] = useState(0);
  const mobile = useMediaQuery("(max-width: 767px)");
  const imgs: string[] = v.images.length ? v.images : [null];
  return (
    <section className="gallery" aria-label="Photos">
      {mobile ? (
        <div className="gal-m">
          <div
            className="gal-track"
            onScroll={(e) => {
              const t = e.currentTarget;
              setIdx(Math.round(t.scrollLeft / Math.max(1, t.clientWidth)));
            }}
          >
            {imgs.map((src, i) => (
              <Img key={i} src={src} alt="" className="gal-img" />
            ))}
          </div>
          <button type="button" className="gal-back" onClick={() => (window.history.length > 1 ? window.history.back() : navigate("/"))} {...al("Back")}>
            <Icon name="arrowLeft" size={20} />
          </button>
          <span className="gal-count" aria-hidden="true">
            {idx + 1} / {imgs.length}
          </span>
        </div>
      ) : (
        <div className="gal-d">
          <Img src={imgs[0]} alt="" className="gal-main" />
          <div className="gal-side">
            {imgs.slice(1, 3).map((src, i) => (
              <Img key={i} src={src} alt="" className="gal-img" />
            ))}
          </div>
        </div>
      )}
      {imgs.length > 1 && (
        <button type="button" className="gal-all" onClick={() => setOpen(true)}>
          <Icon name="bookmark" size={14} /> See all {imgs.length} photos
        </button>
      )}
      <Modal open={open} onClose={() => setOpen(false)} label={`Photos of ${v.name}`} variant="center" className="galmodal">
        <h2 className="modal-title">Photos of {v.name}</h2>
        <div className="galgrid">
          {imgs.map((src, i) => (
            <Img key={i} src={src} alt={`Photo ${i + 1} of ${imgs.length}`} className="galgrid-img" />
          ))}
        </div>
      </Modal>
    </section>
  );
}

function Tabs({ v }: { v: any }) {
  const [tab, setTab] = useState("overview");
  const tabs: [string, string][] = [
    ["overview", "Overview"],
    ["menu", v.category === "restaurant" ? "Menu" : "Services"],
    ["offers", `Offers${v.offers.length ? ` (${v.offers.length})` : ""}`],
    ["reviews", "Reviews"],
  ];
  return (
    <div className="vtabs">
      <div className="vtabs-bar" role="tablist" aria-label={`About ${v.name}`}>
        {tabs.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={`vtab ${tab === k ? "on" : ""}`} onClick={() => setTab(k)}>
            {label}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={tabs.find((t) => t[0] === tab)![1]} className="vpanel">
        {tab === "overview" && (
          <>
            {v.about && <p className="about">{v.about}</p>}
            <h3 className="vh3">Timings</h3>
            <p className={`openlbl ${v.open ? "ok" : "no"}`}>{v.open_label}</p>
            <ul className="timings">
              {v.timings.map((t: string) => (
                <li key={t}>{t}</li>
              ))}
            </ul>
            <h3 className="vh3">Address</h3>
            <p className="addr">{v.address}</p>
            {v.features.length > 0 && (
              <>
                <h3 className="vh3">{v.category === "restaurant" ? "Amenities" : "Good to know"}</h3>
                <ul className="feats">
                  {v.features.map((f: string) => (
                    <li key={f}>
                      <Icon name="check" size={14} /> {f}
                    </li>
                  ))}
                </ul>
              </>
            )}
            <h3 className="vh3">Booking & cancellation policy</h3>
            <ul className="policy">
              {v.policy.lines.map((l: string) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          </>
        )}
        {tab === "menu" &&
          v.menu.map((sec: any) => (
            <section key={sec.section} className="menusec" aria-label={sec.section}>
              <h3 className="vh3">{sec.section}</h3>
              <ul className="menu">
                {sec.items.map((it: any) => (
                  <li key={it.name} className="menu-i">
                    {it.image && <Img src={it.image} alt="" className="menu-img" />}
                    <span className="menu-t">
                      <span className="menu-n">
                        {it.veg !== null && it.veg !== undefined && <DietMark diet={it.veg ? "veg" : "non-veg"} size={13} />} {it.name}
                      </span>
                      {it.detail && <small>{it.detail}</small>}
                    </span>
                    <b className="menu-p">{it.price_label}</b>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        {tab === "offers" &&
          (v.offers.length ? (
            <ul className="offerlist">
              {v.offers.map((o: any) => (
                <li key={o.title} className="offercard">
                  <span className="offercard-ico" aria-hidden="true">
                    <Icon name="percent" size={20} />
                  </span>
                  <span>
                    <small>{o.kind}</small>
                    <b>{o.title}</b>
                    <span>{o.detail}</span>
                    {o.ends && <em className="ends">{o.ends}</em>}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No offers right now.</p>
          ))}
        {tab === "reviews" && (
          <>
            <div className="revsum">
              <span className="rate big">
                {v.rating} <Icon name="starFill" size={14} />
              </span>
              <span>{v.ratings_label} ratings</span>
            </div>
            <ul className="reviews">
              {v.reviews.map((r: any) => (
                <li key={r.name}>
                  <b>{r.name}</b> <span className="rate small">{r.rating} ★</span> <small>{r.when}</small>
                  <p>{r.text}</p>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}

function gwOf(category: string) {
  return category === "restaurant" ? "guest" : category === "clinic" ? "patient" : "person";
}

function OfferCards({ v }: { v: any }) {
  if (!v.offers.length) return null;
  return (
    <section className="offercards" aria-label="Offers">
      {v.offers.map((o: any) => (
        <div key={o.title} className={`ocard ${o.kind === "Bank offer" ? "bank" : ""}`}>
          <span className="ocard-l">
            <small>{o.kind}</small>
            <b>{o.title}</b>
          </span>
          <span className="ocard-r">
            <span>{o.detail}</span>
            {o.ends && <em>{o.ends}</em>}
            {o.left && <em className="left">{o.left}</em>}
          </span>
        </div>
      ))}
    </section>
  );
}

export function Venue({ slug }: { slug: string }) {
  const loc = useLocation();
  const toast = useToast();
  const mobile = useMediaQuery("(max-width: 899px)");
  const g = (k: string) => loc.search.get(k) || "";
  const { data: v, error, reload } = useApi<any>(`/api/venues/${slug}${qs({ date: g("date"), guests: g("guests"), time: g("time") })}`);
  const [saved, setSaved] = useState(false);
  const [date, setDate] = useState(g("date"));
  const [guests, setGuests] = useState(g("guests"));
  useEffect(() => {
    if (!v) return;
    document.title = `${v.name}, ${v.area} | ${v.verb} | nookly`;
    setDate(v.booking.date);
    setGuests(String(v.booking.guests));
  }, [v]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!v) return <Spinner />;
  const b = v.booking;
  const gw = gwOf(v.category);
  const bookUrl = (d = date, n = guests) => `/venue/${slug}/book${qs({ date: d, guests: n, time: g("time") || undefined })}`;
  const nextFree = b.sessions.flatMap((x: any) => x.slots).find((s: any) => s.state === "open");
  return (
    <div className="venue">
      <Gallery v={v} />
      <div className="container vlayout">
        <div className="vmain">
          <nav className="crumbs" aria-label="Breadcrumb">
            <Link to="/">Home</Link> / <Link to={`/${qs({ cat: v.category === "restaurant" ? undefined : v.category === "clinic" ? "health" : "salon" })}`}>{v.category === "restaurant" ? "Dining" : v.category === "clinic" ? "Doctors" : "Salons & spa"}</Link> / <span>{v.name}</span>
          </nav>
          <div className="vhead">
            <div>
              <h1 className="vname">{v.name}</h1>
              <p className="vsub">{v.subtitle}</p>
              {v.credentials && <p className="vcred">{v.credentials}</p>}
              <p className="vaddr">{v.address}</p>
              <p className="vmeta">
                {v.cost_label} · {v.distance_label}
              </p>
              <p className={`openlbl ${v.open ? "ok" : "no"}`}>{v.open_label}</p>
            </div>
            <div className="vrate">
              <span className="rate big">
                <span className="sr">Rated </span>
                {v.rating} <Icon name="starFill" size={13} />
              </span>
              <small>{v.ratings_label} ratings</small>
            </div>
          </div>
          <div className="vactions">
            <button type="button" className="vact" onClick={() => toast(`Address: ${v.address}`)}>
              <Icon name="direction" size={18} /> Directions
            </button>
            <button type="button" className="vact" onClick={() => toast("Link copied")}>
              <Icon name="share" size={18} /> Share
            </button>
            <button type="button" className="vact" onClick={() => toast(`Call ${v.name} on ${v.phone}`)}>
              <Icon name="phone" size={18} /> Call
            </button>
            <button type="button" className={`vact ${saved ? "on" : ""}`} aria-pressed={saved} onClick={() => setSaved(!saved)}>
              <Icon name="bookmark" size={18} /> {saved ? "Saved" : "Save"}
            </button>
          </div>
          <OfferCards v={v} />
        </div>
        {!mobile && (
          <aside className="vside">
            <section className="bookcard" aria-label={v.verb}>
              <h2 className="bookbox-h">{v.verb}</h2>
              <label className="field">
                <span>Date</span>
                <select value={date} onChange={(e) => setDate(e.target.value)} aria-label="Date">
                  {b.dates.map((d: any) => (
                    <option key={d.value} value={d.value} disabled={!d.has}>
                      {d.label === d.sub.slice(0, 3) ? d.sub : `${d.label}, ${d.sub.split(", ")[1]}`}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>{gw === "person" ? "People" : `${gw[0].toUpperCase()}${gw.slice(1)}s`}</span>
                <select value={guests} onChange={(e) => setGuests(e.target.value)} aria-label="Guests">
                  {Array.from({ length: b.max_party }, (_, i) => i + 1).map((n) => (
                    <option key={n} value={n}>
                      {guestsLabel(n, gw)}
                    </option>
                  ))}
                </select>
              </label>
              <Link to={bookUrl()} className="btn btn-primary btn-block btn-lg">
                {v.verb}
              </Link>
              <p className="bookcard-note">
                {nextFree ? `Next free time today: ${nextFree.label}` : "Fully booked for today"} · {v.policy.deposit_rate ? `deposit ${v.policy.deposit_rate}` : "no deposit"}
              </p>
            </section>
          </aside>
        )}
        <div className="vtabs-wrap">
          <Tabs v={v} />
        </div>
      </div>
      {mobile && (
        <div className="stickybook">
          <Link to={bookUrl()} className="btn btn-outline-dark btn-block btn-lg">
            {v.verb}
          </Link>
        </div>
      )}
    </div>
  );
}

/** /venue/:slug/book — District-style slot picker: guests, day, lunch / dinner, time, then "Proceed to book". */
export function BookSlots({ slug }: { slug: string }) {
  const loc = useLocation();
  const g = (k: string) => loc.search.get(k) || "";
  const [service, setService] = useState<string>(g("service"));
  const path = `/api/venues/${slug}${qs({ date: g("date"), guests: g("guests"), time: g("time") })}`;
  const { data: v, error, reload } = useApi<any>(path, { live: true });
  const [sel, setSel] = useState<string | null>(null);
  const [filled, setFilled] = useState<string | null>(null);
  const book = useBookSlot(reload);
  const prevKey = useRef("");
  useEffect(() => {
    if (!v) return;
    document.title = `${v.verb}: ${v.name} | nookly`;
    const key = `${v.booking.date}|${v.booking.guests}`;
    const all = v.booking.sessions.flatMap((x: any) => x.slots);
    if (key !== prevKey.current) {
      prevKey.current = key;
      setSel(v.booking.selected);
      setFilled(null);
      return;
    }
    const mine = all.find((s: any) => s.id === sel);
    if (sel && mine && mine.state === "full") {
      // live refresh: the time you picked filled up while you were looking
      setFilled(`${mine.label} just filled up. Please pick another time.`);
      setSel(null);
    }
  }, [v]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!v) return <Spinner />;
  const b = v.booking;
  const go = (patch: Record<string, string | number | undefined>) =>
    navigate(`/venue/${slug}/book${qs({ date: b.date, guests: b.guests, ...patch } as any)}`, { replace: true });
  const chosen = b.sessions.flatMap((x: any) => x.slots).find((s: any) => s.id === sel);
  const dl = b.dates.find((d: any) => d.value === b.date);
  const dayName = dl ? (dl.label === dl.sub.slice(0, 3) ? dl.sub : dl.label) : "";
  const gw = gwOf(v.category);
  const nOffers = v.offers.filter((o: any) => o.kind === "Pre-book offer").length;
  return (
    <div className="container narrow bookslots">
      <div className="bs-head">
        <Link to={`/venue/${slug}${qs({ date: b.date, guests: b.guests })}`} className="bs-venue" aria-label={`Back to ${v.name}`}>
          <Img src={v.images[0]} alt="" className="bs-img" />
          <span>
            <b>{v.name}</b>
            <small>
              {v.area} · {v.cost_label}
            </small>
          </span>
        </Link>
        <h1 className="book-h">{v.verb}</h1>
      </div>
      {filled && <Alert>{filled}</Alert>}
      <SlotPicker b={b} onDate={(d) => go({ date: d })} onGuests={(n) => go({ guests: n })} sel={sel} onSel={(id) => { setSel(id); setFilled(null); }} guestWord={gw} offers={nOffers} />
      {v.services.length > 1 && (
        <label className="field">
          <span>Service</span>
          <select value={service || v.services[0].id} onChange={(e) => setService(e.target.value)} aria-label="Service">
            {v.services.map((x: any) => (
              <option key={x.id} value={x.id}>
                {x.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {nOffers > 0 && (
        <p className="bookbox-offer">
          <Icon name="percent" size={14} /> {v.offers[0].title} {v.offers[0].detail}
        </p>
      )}
      <section className="tnc" aria-label="Booking terms">
        <h2 className="bh2">Terms & conditions</h2>
        <ul>
          {v.policy.lines.map((l: string) => (
            <li key={l}>{l}</li>
          ))}
          <li>Please arrive on time; the venue may release your {v.noun} 15 minutes after the booked time.</li>
        </ul>
      </section>
      <div className="bookcta">
        <div className="bookcta-row">
          <span>
            {v.policy.deposit ? "Deposit to pay now" : "Amount to pay now"}
            {chosen && (
              <small>
                {guestsLabel(b.guests, gw)} · {dayName} · {chosen.label}
              </small>
            )}
          </span>
          <b>{v.policy.deposit_label || "₹0"}</b>
        </div>
        <button
          type="button"
          className="btn btn-primary btn-block btn-lg"
          disabled={!chosen || book.busy || b.too_big}
          onClick={() => chosen && book.go(chosen.id, b.guests, { name: v.name, slug }, service || null)}
          {...al(chosen ? `Proceed to book ${chosen.label}, ${dayName}, for ${guestsLabel(b.guests, gw)}` : "Proceed: select a time first")}
        >
          {book.busy ? "Holding your slot…" : "Proceed to book"}
        </button>
      </div>
      <TakenDialog
        state={book.taken}
        onClose={book.closeTaken}
        onPick={(id) => book.go(id, b.guests, { name: v.name, slug }, service || null)}
        onSeeAll={() => {
          setSel(null);
          reload();
        }}
      />
    </div>
  );
}

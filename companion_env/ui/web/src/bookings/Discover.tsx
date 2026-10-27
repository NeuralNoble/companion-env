// Discover (home) and search: category tabs, date/time/guests, collections, filter & sort chips, venue cards with
// the next free times (tap one to hold it).
import React, { useEffect, useState } from "react";
import { qs } from "../shared/api";
import { al, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { Link, navigate, useLocation } from "../shared/router";
import { Carousel, ErrorState, Img, Modal, SkeletonCards } from "../shared/ui";
import { SearchBox, useSession } from "./App";
import { TakenDialog, useBookSlot } from "./Venue";

const CATS: [string, string, string][] = [
  ["dining", "Dining", "star"],
  ["health", "Doctors", "shield"],
  ["salon", "Salons & spa", "gift"],
];

export function guestsLabel(n: number, word = "guest") {
  if (n === 1) return `1 ${word}`;
  return `${n} ${word === "person" ? "people" : word + "s"}`;
}

function useParams() {
  const loc = useLocation();
  const g = (k: string) => loc.search.get(k) || "";
  return {
    q: loc.path === "/search" ? g("q") : "",
    cat: g("cat") || "dining",
    date: g("date"),
    time: g("time"),
    guests: g("guests"),
    f: g("f"),
    sort: g("sort"),
    collection: g("collection"),
    path: loc.path,
  };
}

function setParams(cur: ReturnType<typeof useParams>, patch: Record<string, string | undefined>, replace = true) {
  const next: Record<string, string | undefined> = {
    q: cur.q,
    cat: cur.path === "/search" ? undefined : cur.cat === "dining" ? undefined : cur.cat,
    date: cur.date,
    time: cur.time,
    guests: cur.guests,
    f: cur.f,
    sort: cur.sort,
    collection: cur.collection,
    ...patch,
  };
  if (next.cat === "dining") next.cat = undefined;
  if (next.time === "any") next.time = undefined;
  if (next.sort === "popular") next.sort = undefined;
  navigate(`${cur.path}${qs(next as any)}`, { replace });
}

export function venueUrl(slug: string, prefs: { date?: string; time?: string; guests?: number | string }) {
  return `/venue/${slug}${qs({ date: prefs.date, time: prefs.time && prefs.time !== "any" ? prefs.time : undefined, guests: prefs.guests })}`;
}

/** The slot picker page of a venue (date, guests, session, time). */
export function bookUrl(slug: string, prefs: { date?: string; time?: string; guests?: number | string }) {
  return `/venue/${slug}/book${qs({ date: prefs.date, time: prefs.time && prefs.time !== "any" ? prefs.time : undefined, guests: prefs.guests })}`;
}

export function PrefsSheet({ open, onClose, prefs, apply, maxGuests = 20, title = "Date, time and guests" }: { open: boolean; onClose: () => void; prefs: any; apply: (p: any) => void; maxGuests?: number; title?: string }) {
  const { s } = useSession();
  const [date, setDate] = useState(prefs.date);
  const [time, setTime] = useState(prefs.time);
  const [guests, setGuests] = useState(String(prefs.guests));
  useEffect(() => {
    if (open) {
      setDate(prefs.date);
      setTime(prefs.time);
      setGuests(String(prefs.guests));
    }
  }, [open]);
  if (!s) return null;
  return (
    <Modal open={open} onClose={onClose} label={title} variant="sheet" className="prefs">
      <h2 className="modal-title">{title}</h2>
      <label className="field">
        <span>Date</span>
        <select value={date} onChange={(e) => setDate(e.target.value)} aria-label="Date">
          {s.dates.map((d: any) => (
            <option key={d.value} value={d.value}>
              {d.label === d.sub.slice(0, 3) ? d.sub : `${d.label} (${d.sub})`}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Time</span>
        <select value={time} onChange={(e) => setTime(e.target.value)} aria-label="Time">
          {s.times.map((t: any) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Guests</span>
        <select value={guests} onChange={(e) => setGuests(e.target.value)} aria-label="Guests">
          {Array.from({ length: maxGuests }, (_, i) => i + 1).map((n) => (
            <option key={n} value={n}>
              {guestsLabel(n)}
            </option>
          ))}
        </select>
      </label>
      <button type="button" className="btn btn-primary btn-block btn-lg" onClick={() => apply({ date, time, guests })}>
        Show available places
      </button>
    </Modal>
  );
}

function FiltersSheet({ open, onClose, data, apply }: { open: boolean; onClose: () => void; data: any; apply: (sort: string, f: string[]) => void }) {
  const [sort, setSort] = useState(data.sort);
  const [f, setF] = useState<string[]>(data.filters);
  useEffect(() => {
    if (open) {
      setSort(data.sort);
      setF(data.filters);
    }
  }, [open]);
  return (
    <Modal open={open} onClose={onClose} label="Filters and sorting" variant="sheet" className="filtersheet">
      <h2 className="modal-title">Filters and sorting</h2>
      <fieldset className="fs">
        <legend>Sort by</legend>
        <div role="radiogroup" aria-label="Sort by">
          {data.sort_options.map((o: any) => (
            <label key={o.key} className="opt">
              <input type="radio" name="sort" checked={sort === o.key} onChange={() => setSort(o.key)} />
              <span>{o.label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset className="fs">
        <legend>Filters</legend>
        {data.filter_options.map((o: any) => (
          <label key={o.key} className="opt">
            <input type="checkbox" checked={f.includes(o.key)} onChange={() => setF(f.includes(o.key) ? f.filter((x) => x !== o.key) : [...f, o.key])} />
            <span>{o.label}</span>
          </label>
        ))}
      </fieldset>
      <div className="modal-actions">
        <button type="button" className="btn btn-ghost" onClick={() => apply("popular", [])}>
          Clear all
        </button>
        <button type="button" className="btn btn-primary" onClick={() => apply(sort, f)}>
          Apply
        </button>
      </div>
    </Modal>
  );
}

export function VenueCard({ v, prefs, onSlot, busy }: { v: any; prefs: any; onSlot: (v: any, slot: any) => void; busy: boolean }) {
  const url = venueUrl(v.slug, prefs);
  const burl = bookUrl(v.slug, prefs);
  return (
    <article className="vcard" aria-label={v.name}>
      <Link
        to={url}
        className="vcard-link"
        {...al(`${v.name}, rated ${v.rating}, ${v.subtitle}, ${v.cost_label}, ${v.distance_label}, ${v.area}${v.offer_short ? `, offer: ${v.offer}` : ""}`)}
      >
        <span className="vcard-media">
          <Img src={v.image} alt="" className="vcard-img" />
          <span className="rate onimg" aria-hidden="true">
            {v.rating} <Icon name="starFill" size={10} />
          </span>
        </span>
        <span className="vcard-body">
          <span className="vcard-name">{v.name}</span>
          <span className="vcard-line">
            {v.subtitle} • {v.cost_label}
          </span>
          <span className="vcard-line">
            <Icon name="pin" size={12} /> {v.distance_label} | {v.area}
          </span>
          <span className={`vcard-open ${v.open ? "ok" : "no"}`}>{v.open_label}</span>
          {v.offer_short && (
            <span className="vcard-offer">
              <Icon name="tag" size={13} /> {v.offer_short}
            </span>
          )}
        </span>
      </Link>
      <div className="vcard-foot">
        {v.note ? (
          <>
            <p className="vcard-note">{v.note}.</p>
            <Link to={burl} className="vcard-all">
              See all times at {v.name} <Icon name="chevronRight" size={14} />
            </Link>
          </>
        ) : (
          <div className="slotchips" role="group" aria-label={`Available times at ${v.name}`}>
            <span className="slotchips-l" aria-hidden="true">
              {v.verb}:
            </span>
            {v.slots.map((s: any) => (
              <button key={s.id} type="button" className="slotchip" disabled={busy} onClick={() => onSlot(v, s)} {...al(`${s.label} at ${v.name}`)}>
                {s.label}
              </button>
            ))}
            {v.more && (
              <Link to={burl} className="slotchip more" aria-label={`More times at ${v.name}`}>
                More
              </Link>
            )}
          </div>
        )}
        {v.deposit_note && <span className="vcard-dep">{v.deposit_note} · free cancellation window applies</span>}
      </div>
    </article>
  );
}

export function Discover() {
  const P = useParams();
  const { s } = useSession();
  const mobile = useMediaQuery("(max-width: 767px)");
  const isSearch = P.path === "/search";
  const path = `/api/discover${qs({ q: P.q, cat: isSearch ? undefined : P.cat, date: P.date, time: P.time, guests: P.guests, f: P.f, sort: P.sort, collection: P.collection })}`;
  const { data, error, reload } = useApi<any>(isSearch && !P.q ? null : path);
  const [prefsOpen, setPrefsOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const book = useBookSlot(reload);
  const prefs = data?.prefs || { date: P.date || s?.dates?.[0]?.value, time: P.time || "any", guests: Number(P.guests || 2), date_label: "Today", time_label: "Any time" };
  const flags: string[] = data?.filters || [];
  const toggle = (k: string) => setParams(P, { f: (flags.includes(k) ? flags.filter((x) => x !== k) : [...flags, k]).join(",") || undefined });
  const nF = flags.length + (data && data.sort !== "popular" ? 1 : 0);
  return (
    <div className="discover">
      {mobile && (
        <div className="container msearch">
          <SearchBox initial={P.q} />
        </div>
      )}
      {!isSearch && (
        <nav className="cattabs" aria-label="Categories">
          <div className="container cattabs-in">
            {CATS.map(([k, label, icon]) => (
              <Link key={k} to={`/${qs({ cat: k === "dining" ? undefined : k, date: P.date, time: P.time, guests: P.guests })}`} className={`cattab ${P.cat === k ? "on" : ""}`} aria-current={P.cat === k ? "page" : undefined}>
                <Icon name={icon} size={18} />
                {label}
              </Link>
            ))}
          </div>
        </nav>
      )}
      <div className="container prefsbar-wrap">
        <button type="button" className="prefsbar" onClick={() => setPrefsOpen(true)} aria-label={`${guestsLabel(prefs.guests)}, ${prefs.date_label}, ${prefs.time_label}. Change date, time and guests`}>
          <span>
            <Icon name="user" size={16} /> {guestsLabel(prefs.guests)}
          </span>
          <span>
            <Icon name="note" size={16} /> {prefs.date_label}
          </span>
          <span>
            <Icon name="clock" size={16} /> {prefs.time_label}
          </span>
          <Icon name="chevronDown" size={16} />
        </button>
      </div>
      {!isSearch && data && data.collections.length > 0 && !P.collection && (
        <section className="container sec colls" aria-label="Collections">
          <div className="sec-h">
            <h2 className="sec-title">Collections</h2>
            <span className="sec-sub">Handpicked places for every plan</span>
          </div>
          <Carousel label="collections" step={0.9}>
            {data.collections.map((c: any) => (
              <Link key={c.id} to={`/${qs({ cat: P.cat === "dining" ? undefined : P.cat, collection: c.id, date: P.date, time: P.time, guests: P.guests })}`} className="coll">
                <Img src={c.image} alt="" className="coll-img" />
                <span className="coll-t">
                  <b>{c.title}</b>
                  <small>{c.subtitle}</small>
                </span>
              </Link>
            ))}
          </Carousel>
        </section>
      )}
      {data && (
        <div className="chips-bar">
          <div className="container chips" role="toolbar" aria-label="Filters">
            <button type="button" className={`chip ${nF ? "on" : ""}`} onClick={() => setFiltersOpen(true)}>
              <Icon name="filter" size={15} /> Filters{nF ? ` (${nF})` : ""}
            </button>
            <button type="button" className={`chip ${data.sort !== "popular" ? "on" : ""}`} onClick={() => setFiltersOpen(true)}>
              Sort: {data.sort_options.find((o: any) => o.key === data.sort)?.label || "Popularity"} <Icon name="chevronDown" size={14} />
            </button>
            {data.filter_options.map((o: any) => (
              <button key={o.key} type="button" className={`chip ${flags.includes(o.key) ? "on" : ""}`} aria-pressed={flags.includes(o.key)} onClick={() => toggle(o.key)}>
                {o.label}
                {flags.includes(o.key) && <Icon name="close" size={13} />}
              </button>
            ))}
          </div>
        </div>
      )}
      <section className="container sec list" aria-label="Places">
        {isSearch && !P.q ? (
          <div className="empty">
            <h1>Search nookly</h1>
            <p>Find restaurants, doctors and salons by name, cuisine, speciality or area.</p>
          </div>
        ) : error ? (
          <ErrorState message={error.message} onRetry={reload} />
        ) : !data ? (
          <SkeletonCards n={4} />
        ) : (
          <>
            <div className="list-h">
              <h1 className="list-title">{data.title}</h1>
              {P.collection && (
                <button type="button" className="btn btn-link" onClick={() => setParams(P, { collection: undefined })}>
                  Clear collection
                </button>
              )}
            </div>
            <p className="list-count">
              {data.count} place{data.count === 1 ? "" : "s"} · {guestsLabel(data.prefs.guests)} · {data.prefs.date_label}
              {data.prefs.time !== "any" ? ` around ${data.prefs.time_label}` : ""}
            </p>
            {data.count === 0 ? (
              <div className="empty">
                <h2>No places match</h2>
                <p>Try another date or time, or remove a filter.</p>
                {(flags.length > 0 || P.collection) && (
                  <button type="button" className="btn btn-outline" onClick={() => setParams(P, { f: undefined, collection: undefined })}>
                    Clear filters
                  </button>
                )}
              </div>
            ) : (
              <div className="vgrid">
                {data.venues.map((v: any) => (
                  <VenueCard key={v.slug} v={v} prefs={data.prefs} busy={book.busy} onSlot={(v2, slot) => book.go(slot.id, data.prefs.guests, { name: v2.name, slug: v2.slug, label: slot.label })} />
                ))}
              </div>
            )}
          </>
        )}
      </section>
      <PrefsSheet
        open={prefsOpen}
        onClose={() => setPrefsOpen(false)}
        prefs={prefs}
        apply={(np) => {
          setPrefsOpen(false);
          setParams(P, { date: np.date, time: np.time, guests: np.guests });
        }}
      />
      {data && (
        <FiltersSheet
          open={filtersOpen}
          onClose={() => setFiltersOpen(false)}
          data={data}
          apply={(sort, f) => {
            setFiltersOpen(false);
            setParams(P, { sort, f: f.join(",") || undefined });
          }}
        />
      )}
      <TakenDialog state={book.taken} onClose={book.closeTaken} onPick={(id) => book.go(id, data?.prefs?.guests || 2, book.taken?.venue)} prefs={data?.prefs} />
    </div>
  );
}

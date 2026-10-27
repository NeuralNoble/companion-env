import React, { useEffect, useRef, useState } from "react";
import { qs } from "../shared/api";
import { al, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { Link, navigate, useLocation } from "../shared/router";
import { Carousel, ErrorState, Img, Modal, SkeletonCards } from "../shared/ui";
import { useSession } from "./App";

const SORTS: [string, string][] = [
  ["relevance", "Relevance"],
  ["rating", "Rating: High to Low"],
  ["delivery_time", "Delivery Time: Low to High"],
  ["cost_low", "Cost: Low to High"],
  ["cost_high", "Cost: High to Low"],
];
const CHIPS: [string, string][] = [
  ["veg", "Pure Veg"],
  ["rating", "Rating 4.0+"],
  ["fast", "Fast Delivery"],
  ["offers", "Great Offers"],
  ["open", "Open Now"],
];

export function RestaurantCard({ r }: { r: any }) {
  return (
    <Link
      to={`/ncr/${r.slug}/order`}
      className={`rcard ${r.open ? "" : "closed"}`}
      {...al(
        `${r.name}, ${r.rating} stars, ${r.cuisines.join(", ")}, ${r.price_for_two_label}, ${r.locality}, ` +
          (r.open ? `delivery in ${r.eta_label}${r.offer ? `, offer: ${r.offer}` : ""}` : `closed now${r.opens_label ? `, ${r.opens_label}` : ""}`) +
          (r.pure_veg ? ", pure veg" : "") +
          (r.promoted ? ", promoted" : ""),
      )}
    >
      <div className="rcard-media">
        <Img src={r.image} alt="" className="rcard-img" />
        {r.promoted && <span className="rcard-promoted">Promoted</span>}
        {r.offer && r.open && (
          <span className="rcard-offer">
            <Icon name="percent" size={14} /> {r.offer}
          </span>
        )}
        <span className="rcard-time">{r.open ? r.eta_label : r.opens_label || "Closed"}</span>
      </div>
      <div className="rcard-body">
        <div className="rcard-row">
          <h3 className="rcard-name">{r.name}</h3>
          <span className={`rating ${r.rating >= 4 ? "" : "rating-mid"}`} aria-label={`Rated ${r.rating} out of 5`}>
            {r.rating}
            <Icon name="starFill" size={11} />
          </span>
        </div>
        <div className="rcard-row muted">
          <span className="rcard-cuisine">{r.cuisines.join(", ")}</span>
          <span className="rcard-price">{r.price_for_two_label}</span>
        </div>
        <div className="rcard-row muted small">
          <span>{r.locality}</span>
          <span>{r.distance_km} km</span>
        </div>
        {!r.open && <div className="rcard-closed">Currently not accepting orders · {r.opens_label}</div>}
        {r.pure_veg && <div className="rcard-veg">Pure Veg</div>}
      </div>
    </Link>
  );
}

function FilterModal({ open, onClose, sort, flags, apply }: { open: boolean; onClose: () => void; sort: string; flags: Record<string, boolean>; apply: (sort: string, flags: Record<string, boolean>) => void }) {
  const [s, setS] = useState(sort);
  const [f, setF] = useState(flags);
  useEffect(() => {
    if (open) {
      setS(sort);
      setF(flags);
    }
  }, [open]);
  return (
    <Modal open={open} onClose={onClose} label="Filters" variant="sheet" className="filters">
      <h2 className="modal-title">Filters</h2>
      <div className="filters-body">
        <fieldset>
          <legend>Sort by</legend>
          {SORTS.map(([k, label]) => (
            <label key={k} className="radio-row">
              <input type="radio" name="sort" checked={s === k} onChange={() => setS(k)} />
              {label}
            </label>
          ))}
        </fieldset>
        <fieldset>
          <legend>Filter</legend>
          {CHIPS.map(([k, label]) => (
            <label key={k} className="check-row">
              <input type="checkbox" checked={!!f[k]} onChange={() => setF({ ...f, [k]: !f[k] })} />
              {label}
            </label>
          ))}
        </fieldset>
      </div>
      <div className="modal-actions">
        <button type="button" className="btn btn-ghost" onClick={() => apply("relevance", {})}>
          Clear all
        </button>
        <button type="button" className="btn btn-primary" onClick={() => apply(s, f)}>
          Apply
        </button>
      </div>
    </Modal>
  );
}

export function Home() {
  const loc = useLocation();
  const { s } = useSession();
  const q = loc.search.get("q") || "";
  const sort = loc.search.get("sort") || "relevance";
  const flags: Record<string, boolean> = {};
  CHIPS.forEach(([k]) => (flags[k] = loc.search.get(k) === "1"));
  const [page, setPage] = useState(1);
  const [filterOpen, setFilterOpen] = useState(false);
  const [allMind, setAllMind] = useState(false);
  const mobile = useMediaQuery("(max-width: 767px)");
  useEffect(() => setPage(1), [loc.key]);
  const home = useApi<any>("/api/home");
  const list = useApi<any>(`/api/restaurants${qs({ q, sort: sort === "relevance" ? "" : sort, ...flags, page })}`);
  const setQuery = (nextSort: string, next: Record<string, boolean>) => {
    navigate(`/${qs({ q, sort: nextSort === "relevance" ? "" : nextSort, ...next })}`, { replace: true });
  };
  const more = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = more.current;
    if (!el || !list.data?.has_more) return;
    const io = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting) && !list.loading) setPage((p) => p + 1);
    });
    io.observe(el);
    return () => io.disconnect();
  }, [list.data?.has_more, list.loading]);
  const nFilters = Object.values(flags).filter(Boolean).length + (sort !== "relevance" ? 1 : 0);
  const area = s?.address?.area || "your area";
  return (
    <div className="home">
      <div className="container">
        <nav className="tabs" aria-label="Services">
          <span className="tab on" aria-current="page">
            <span className="tab-ico">
              <Icon name="scooter" size={22} />
            </span>
            Delivery
          </span>
          <a className="tab" href="http://bookings.local/">
            <span className="tab-ico off">
              <Icon name="note" size={20} />
            </span>
            Dining Out
          </a>
        </nav>
      </div>
      <div className="chips-bar">
        <div className="container chips" role="toolbar" aria-label="Filters">
          <button type="button" className={`chip ${nFilters ? "on" : ""}`} onClick={() => setFilterOpen(true)}>
            <Icon name="filter" size={16} /> Filters{nFilters ? ` (${nFilters})` : ""}
          </button>
          <button type="button" className={`chip ${sort !== "relevance" ? "on" : ""}`} onClick={() => setFilterOpen(true)}>
            Sort by <Icon name="chevronDown" size={14} />
          </button>
          {CHIPS.map(([k, label]) => (
            <button key={k} type="button" className={`chip ${flags[k] ? "on" : ""}`} aria-pressed={flags[k]} onClick={() => setQuery(sort, { ...flags, [k]: !flags[k] })}>
              {label}
              {flags[k] && <Icon name="close" size={13} />}
            </button>
          ))}
        </div>
      </div>
      {!q && (
        <>
          <section className="band" aria-label="Inspiration for your first order">
            <div className="container">
              <h2 className="sec-title">Inspiration for your first order</h2>
              {mobile ? (
                <>
                  <div className="mind-grid">
                    {(home.data?.mind || []).slice(0, allMind ? 99 : 8).map((c: any) => (
                      <Link key={c.label} to={`/${qs({ q: c.q })}`} className="mind">
                        <Img src={c.image} alt="" className="mind-img" />
                        <span>{c.label}</span>
                      </Link>
                    ))}
                  </div>
                  <button type="button" className="seemore" onClick={() => setAllMind(!allMind)} aria-expanded={allMind}>
                    {allMind ? "see less" : "see more"} <Icon name="chevronDown" size={14} />
                  </button>
                </>
              ) : (
                <Carousel label="cuisines">
                  {(home.data?.mind || []).map((c: any) => (
                    <Link key={c.label} to={`/${qs({ q: c.q })}`} className="mind">
                      <Img src={c.image} alt="" className="mind-img" />
                      <span>{c.label}</span>
                    </Link>
                  ))}
                </Carousel>
              )}
            </div>
          </section>
          <section className="container sec" aria-label="Offers">
            <Carousel label="offers" className="banners">
              {(home.data?.banners || []).map((b: any) => (
                <Link key={b.title} to={`/${qs({ q: b.q })}`} className="banner">
                  <Img src={b.image} alt="" className="banner-img" />
                  <span className="banner-text">
                    <b>{b.title}</b>
                    <small>{b.subtitle}</small>
                    <span className="banner-cta">Order now</span>
                  </span>
                </Link>
              ))}
            </Carousel>
          </section>
          <section className="container sec" aria-label="Top brands for you">
            <h2 className="sec-title">Top brands for you</h2>
            <Carousel label="top brands">
              {(home.data?.brands || []).map((b: any) => (
                <Link key={b.slug} to={`/ncr/${b.slug}/order`} className="brand">
                  <span className="brand-ring">
                    <Img src={b.image} alt="" className="brand-img" />
                  </span>
                  <span className="brand-name">{b.name}</span>
                  <span className="brand-time">{b.eta_label}</span>
                </Link>
              ))}
            </Carousel>
          </section>
        </>
      )}
      <section className="container sec" aria-label="Restaurants">
        <h1 className="list-title">{q ? `Results for “${q}”` : `Delivery Restaurants in ${area}`}</h1>
        {list.data && <p className="list-count">{list.data.total} restaurant{list.data.total === 1 ? "" : "s"}</p>}
        {list.error ? (
          <ErrorState message={list.error.message} onRetry={list.reload} />
        ) : !list.data ? (
          <SkeletonCards n={6} />
        ) : list.data.total === 0 ? (
          <div className="empty">
            <h2>No restaurants found</h2>
            <p>Try a different search or remove a filter.</p>
            {(nFilters > 0 || q) && (
              <button type="button" className="btn btn-outline" onClick={() => navigate("/")}>
                Clear search and filters
              </button>
            )}
          </div>
        ) : (
          <>
            <div className="rgrid">
              {list.data.restaurants.map((r: any) => (
                <RestaurantCard key={r.slug} r={r} />
              ))}
            </div>
            {list.data.has_more && (
              <div ref={more} className="loadmore">
                <button type="button" className="btn btn-ghost" onClick={() => setPage((p) => p + 1)}>
                  Show more restaurants
                </button>
              </div>
            )}
          </>
        )}
      </section>
      <FilterModal
        open={filterOpen}
        onClose={() => setFilterOpen(false)}
        sort={sort}
        flags={flags}
        apply={(ns, nf) => {
          setFilterOpen(false);
          setQuery(ns, nf);
        }}
      />
    </div>
  );
}

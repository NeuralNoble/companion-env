import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, setStorage, storage } from "../shared/api";
import { al, refreshAll, useApi, useMediaQuery } from "../shared/hooks";
import { DietMark, Icon } from "../shared/icons";
import { Link } from "../shared/router";
import { Alert, Carousel, ErrorState, Img, Modal, Spinner, Stepper, fmtMoney, useToast } from "../shared/ui";

type Dish = any;

function Customise({ dish, onClose, onAdd }: { dish: Dish | null; onClose: () => void; onAdd: (body: any) => Promise<void> }) {
  const o = dish?.options || {};
  const [size, setSize] = useState<string>("");
  const [spice, setSpice] = useState("Medium");
  const [adds, setAdds] = useState<string[]>([]);
  const [msg, setMsg] = useState("");
  const [qty, setQty] = useState(1);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (dish) {
      setSize(dish.id);
      setSpice("Medium");
      setAdds([]);
      setMsg("");
      setQty(1);
      setErr(null);
    }
  }, [dish?.id]);
  if (!dish) return null;
  const sizeRow = (o.sizes || []).find((s: any) => s.item_id === size);
  const base = sizeRow ? sizeRow.price : dish.price;
  const addTotal = (o.addons || []).filter((a: any) => adds.includes(a.item_id)).reduce((t: number, a: any) => t + a.price, 0);
  const total = (base + addTotal) * qty;
  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      await onAdd({ item_id: size || dish.id, qty, addons: adds, spice: o.spice ? spice : undefined, message: o.message ? msg : undefined });
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={!!dish} onClose={onClose} label={`Customise ${dish.name}`} variant="sheet" className="custom">
      <div className="custom-head">
        <Img src={dish.image} alt="" className="custom-img" />
        <div>
          <div className="custom-name">
            <DietMark diet={dish.diet} /> {dish.name}
          </div>
          <p className="custom-desc">{dish.description}</p>
        </div>
      </div>
      {err && <Alert>{err}</Alert>}
      <div className="custom-body">
        {o.sizes && (
          <fieldset className="opt-group">
            <legend>
              Size <small>Required · Select any 1 option</small>
            </legend>
            {o.sizes.map((s: any) => (
              <label key={s.item_id} className={`opt ${s.available ? "" : "off"}`}>
                <input type="radio" name="size" checked={size === s.item_id} disabled={!s.available} onChange={() => setSize(s.item_id)} />
                <span className="opt-name">{s.label}</span>
                <span className="opt-price">{s.available ? fmtMoney(s.price) : "Sold out"}</span>
              </label>
            ))}
          </fieldset>
        )}
        {o.spice && (
          <fieldset className="opt-group">
            <legend>
              Spice level <small>Select any 1 option</small>
            </legend>
            {o.spice.map((s: string) => (
              <label key={s} className="opt">
                <input type="radio" name="spice" checked={spice === s} onChange={() => setSpice(s)} />
                <span className="opt-name">{s}</span>
              </label>
            ))}
          </fieldset>
        )}
        {o.addons && (
          <fieldset className="opt-group">
            <legend>
              Add-ons <small>Optional · select up to {o.addons.length} option{o.addons.length > 1 ? "s" : ""}</small>
            </legend>
            {o.addons.map((a: any) => (
              <label key={a.item_id} className="opt">
                <input type="checkbox" checked={adds.includes(a.item_id)} onChange={() => setAdds(adds.includes(a.item_id) ? adds.filter((x) => x !== a.item_id) : [...adds, a.item_id])} />
                <DietMark diet={a.diet} size={13} />
                <span className="opt-name">{a.name}</span>
                <span className="opt-price">+ {fmtMoney(a.price)}</span>
              </label>
            ))}
          </fieldset>
        )}
        {o.message && (
          <fieldset className="opt-group">
            <legend>
              Message on cake <small>Optional · up to 30 characters</small>
            </legend>
            <input className="field" maxLength={30} value={msg} onChange={(e) => setMsg(e.target.value)} placeholder="e.g. Happy Birthday Aarav" aria-label="Message on cake" />
          </fieldset>
        )}
      </div>
      <div className="custom-foot">
        <Stepper qty={qty} name={dish.name} onChange={(q) => setQty(Math.max(1, q))} className="stepper-light" />
        <button type="button" className="btn btn-primary custom-add" disabled={busy} onClick={submit}>
          Add item {fmtMoney(total)}
        </button>
      </div>
    </Modal>
  );
}

/** The start of a long description, cut at a word, for the collapsed menu row ("... read more"). */
function clip(text: string, max = 60) {
  if (text.length <= max) return text;
  const cut = text.slice(0, max);
  return cut.slice(0, Math.max(cut.lastIndexOf(" "), 20)).replace(/[\s,.;:–-]+$/, "") + "…";
}

function DishRow({ d, onAdd, onSet, busy }: { d: Dish; onAdd: (d: Dish) => void; onSet: (d: Dish, q: number) => void; busy: boolean }) {
  const [more, setMore] = useState(false);
  const long = d.description.length > 70;
  return (
    <article className={`dish ${d.available ? "" : "soldout"}`} aria-label={d.name}>
      <div className="dish-info">
        <div className="dish-tags">
          <DietMark diet={d.diet} />
          {d.bestseller && (
            <span className="bestseller">
              <Icon name="starFill" size={11} /> Bestseller
            </span>
          )}
        </div>
        <h4 className="dish-name">{d.name}</h4>
        <div className="dish-price">{d.price_label}</div>
        <div className="dish-rating" aria-label={`Rated ${d.rating} by ${d.votes} people`}>
          <span className="stars" aria-hidden="true">
            {[1, 2, 3, 4, 5].map((i) => (
              <Icon key={i} name="starFill" size={12} color={i <= Math.round(d.rating) ? "#f3a43b" : "#e0e0e0"} />
            ))}
          </span>
          <span>{d.votes} votes</span>
        </div>
        {d.tags.length > 0 && <div className="dish-badges">{d.tags.map((t: string) => <span key={t}>{t}</span>)}</div>}
        <p className={`dish-desc ${more || !long ? "open" : ""}`}>
          {more || !long ? d.description : clip(d.description)}
          {d.note ? <span className="dish-note"> · In your cart: {d.note}</span> : null}
        </p>
        {!more && long && (
          <button type="button" className="readmore" onClick={() => setMore(true)} aria-expanded={false} {...al(`Read more about ${d.name}`)}>
            read more
          </button>
        )}
      </div>
      <div className="dish-side">
        <Img src={d.image} alt="" className="dish-img" />
        <div className="dish-cta">
          {!d.available ? (
            <button type="button" className="add-btn" disabled {...al(`${d.name} is sold out`)}>
              Sold out
            </button>
          ) : d.qty > 0 ? (
            <Stepper qty={d.qty} name={d.name} busy={busy} onChange={(q) => onSet(d, q)} className="stepper-light" />
          ) : (
            <button type="button" className="add-btn" onClick={() => onAdd(d)} disabled={busy} {...al(`Add ${d.name}`)}>
              ADD
              <span className="add-plus" aria-hidden="true">
                +
              </span>
            </button>
          )}
        </div>
        {d.customisable && d.available && <span className="customisable">customisable</span>}
      </div>
    </article>
  );
}

export function Restaurant({ slug }: { slug: string }) {
  const { data: r, error, reload, setData } = useApi<any>(`/api/restaurants/${slug}`);
  const toast = useToast();
  const mobile = useMediaQuery("(max-width: 767px)");
  const [veg, setVeg] = useState(() => storage(`zomito:veg:${slug}`) === "1");
  const [find, setFind] = useState("");
  const [custom, setCustom] = useState<Dish | null>(null);
  const [repeat, setRepeat] = useState<Dish | null>(null);
  const [conflict, setConflict] = useState<{ body: any; text: string } | null>(null);
  const [soldOut, setSoldOut] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [tab, setTab] = useState<"order" | "overview">("order");
  useEffect(() => {
    if (r) document.title = `${r.name}, ${r.locality} | Order online | zomito`;
  }, [r?.name]);
  const sections = useMemo(() => {
    if (!r) return [];
    const f = find.trim().toLowerCase();
    return r.sections
      .map((s: any) => ({ ...s, items: s.items.filter((d: Dish) => (!veg || d.diet === "veg") && (!f || d.name.toLowerCase().includes(f))) }))
      .filter((s: any) => s.items.length);
  }, [r, veg, find]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!r) return <Spinner />;

  const add = async (body: any) => {
    setBusy(true);
    try {
      const res = await api.post("/api/cart/add", body);
      toast(`${res.added.join(" + ")} added to cart`, "success");
      setCustom(null);
      refreshAll();
    } catch (e) {
      const err = e as ApiError;
      if (err.code === "CART_CONFLICT") {
        setCustom(null);
        setConflict({ body, text: err.message });
      } else if (err.code === "ITEM_UNAVAILABLE") {
        setCustom(null);
        setSoldOut(err.message);
        reload();
      } else if (custom) throw err;
      else toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const onAdd = (d: Dish) => {
    if (d.customisable) setCustom(d);
    else add({ item_id: d.id, qty: 1 });
  };
  const onSet = async (d: Dish, q: number) => {
    if (q > d.qty && d.customisable) {
      setRepeat(d);
      return;
    }
    setBusy(true);
    try {
      await api.post("/api/cart/set", { item_id: d.id, qty: q });
      refreshAll();
    } catch (e) {
      const err = e as ApiError;
      if (err.code === "ITEM_UNAVAILABLE") setSoldOut(err.message);
      else toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  };
  const jump = (name: string) => {
    setMenuOpen(false);
    document.getElementById(`sec-${name}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const toggleVeg = () => {
    setVeg(!veg);
    setStorage(`zomito:veg:${slug}`, !veg ? "1" : "0");
  };

  return (
    <div className="rest">
      <div className="container">
        <nav className="crumbs hide-m" aria-label="Breadcrumb">
          <Link to="/">Home</Link> / <span>India</span> / <span>Delhi NCR</span> / <span>{r.area}</span> / <span className="cur">{r.name}</span>
        </nav>
        <div className="gallery hide-m" aria-hidden="true">
          {r.gallery.slice(0, 1).map((g: string) => (
            <Img key={g} src={g} alt={r.name} className="g-main" />
          ))}
          <div className="g-side">
            {r.gallery.slice(1, 5).map((g: string, i: number) => (
              <Img key={g + i} src={g} alt="" className="g-sm" />
            ))}
          </div>
        </div>
        <section className="rhead" aria-label="Restaurant details">
          <div className="rhead-main">
            <h1>{r.name}</h1>
            <p className="rhead-cuisine">{r.cuisines.join(", ")}</p>
            <p className="rhead-loc">{r.locality}</p>
            <p className="rhead-hours">
              <span className={r.open ? "open" : "closed"}>{r.open ? "Open now" : "Closed now"}</span>
              <span> – {r.hours_label}</span>
              {!r.open && r.opens_label ? <span> · {r.opens_label}</span> : null}
            </p>
            <div className="rhead-actions hide-m">
              <button type="button" className="btn btn-ghost" onClick={() => toast("Directions open in the maps app on your phone", "info")}>
                <Icon name="direction" size={16} /> Direction
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => toast("Saved to your bookmarks", "success")}>
                <Icon name="bookmark" size={16} /> Bookmark
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => {
                  navigator.clipboard?.writeText(window.location.href).catch(() => {});
                  toast("Link copied to clipboard", "success");
                }}
              >
                <Icon name="share" size={16} /> Share
              </button>
            </div>
          </div>
          <div className="rhead-ratings">
            <div className="rbox">
              <span className="rating big">
                {r.dining_rating} <Icon name="starFill" size={13} />
              </span>
              <span>
                <b>{Math.round(r.rating_count / 3).toLocaleString("en-IN")}</b>
                <small>Dining Ratings</small>
              </span>
            </div>
            <div className="rbox">
              <span className="rating big">
                {r.rating} <Icon name="starFill" size={13} />
              </span>
              <span>
                <b>{r.rating_count.toLocaleString("en-IN")}</b>
                <small>Delivery Ratings</small>
              </span>
            </div>
          </div>
        </section>
        <div className="rmeta-m show-m">
          <span>
            <Icon name="clock" size={15} /> {r.eta_label}
          </span>
          <span>{r.distance_km} km</span>
          <span>{r.delivery_fee_label}</span>
        </div>
        <div className="rtabs" role="tablist" aria-label="Restaurant sections">
          <button type="button" role="tab" aria-selected={tab === "overview"} className={tab === "overview" ? "on" : ""} onClick={() => setTab("overview")}>
            Overview
          </button>
          <button type="button" role="tab" aria-selected={tab === "order"} className={tab === "order" ? "on" : ""} onClick={() => setTab("order")}>
            Order Online
          </button>
        </div>
        {tab === "overview" ? (
          <section className="overview" aria-label="Overview">
            <h2>About this place</h2>
            <dl>
              <dt>Cuisines</dt>
              <dd>{r.cuisines.join(", ")}</dd>
              <dt>Average cost</dt>
              <dd>{r.price_for_two_label} (approx.)</dd>
              <dt>Opening hours</dt>
              <dd>{r.hours_label}</dd>
              <dt>Phone number</dt>
              <dd>{r.phone || "Not listed"}</dd>
              <dt>Address</dt>
              <dd>{r.locality}</dd>
              <dt>Delivery</dt>
              <dd>
                {r.delivery_fee_label}
                {r.min_order_label ? ` · ${r.min_order_label}` : ""}
              </dd>
            </dl>
          </section>
        ) : (
          <div className="order-online">
            <nav className="menu-nav hide-m" aria-label="Menu categories">
              {sections.map((s: any) => (
                <button key={s.name} type="button" onClick={() => jump(s.name)}>
                  {s.name} ({s.items.length})
                </button>
              ))}
            </nav>
            <div className="menu">
              <div className="menu-top hide-m">
                <h2>Order Online</h2>
                <p className="muted">
                  <Icon name="clock" size={15} /> Live track your order | {r.eta_label}
                </p>
              </div>
              {!r.open && (
                <Alert kind="warn">
                  {r.name} is closed right now{r.opens_label ? ` · ${r.opens_label}` : ""}. You can still schedule an order for later from your cart.
                </Alert>
              )}
              <section aria-label="Offers" className="offers">
                <Carousel label="restaurant offers" step={0.9}>
                  {r.offers.map((o: any) => (
                    <div key={o.title} className="offer">
                      <span className="offer-ico" aria-hidden="true">
                        <Icon name="percent" size={22} />
                      </span>
                      <span>
                        <b>{o.title}</b>
                        <small>{o.code}</small>
                      </span>
                    </div>
                  ))}
                </Carousel>
              </section>
              <div className="menu-tools">
                <label className="vegtoggle">
                  <input type="checkbox" role="switch" checked={veg} onChange={toggleVeg} aria-label="Veg only" />
                  <span className="vt-track" aria-hidden="true">
                    <span className="vt-knob" />
                  </span>
                  Veg Only
                </label>
                <div className="menu-search">
                  <Icon name="search" size={16} />
                  <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Search within menu" aria-label="Search within menu" />
                </div>
              </div>
              {r.min_order_label && <p className="muted small">{r.min_order_label} · {r.delivery_fee_label}</p>}
              {sections.length === 0 && <p className="empty">No dishes match. Try turning off Veg Only or clearing the menu search.</p>}
              {sections.map((s: any) => (
                <section key={s.name} id={`sec-${s.name}`} className="msec" aria-label={s.name}>
                  <h3 className="msec-title">{s.name}</h3>
                  {s.items.map((d: Dish) => (
                    <DishRow key={s.name + d.id} d={d} onAdd={onAdd} onSet={onSet} busy={busy} />
                  ))}
                </section>
              ))}
            </div>
          </div>
        )}
      </div>
      {mobile && tab === "order" && (
        <button type="button" className={`menu-fab ${r.cart?.count ? "up" : ""}`} onClick={() => setMenuOpen(true)}>
          <Icon name="menu" size={16} /> Menu
        </button>
      )}
      <Modal open={menuOpen} onClose={() => setMenuOpen(false)} label="Menu" variant="sheet" className="menu-sheet">
        <h2 className="modal-title">Menu</h2>
        <ul>
          {sections.map((s: any) => (
            <li key={s.name}>
              <button type="button" onClick={() => jump(s.name)}>
                <span>{s.name}</span>
                <span>{s.items.length}</span>
              </button>
            </li>
          ))}
        </ul>
      </Modal>
      <Customise dish={custom} onClose={() => setCustom(null)} onAdd={add} />
      <Modal open={!!repeat} onClose={() => setRepeat(null)} label="Repeat last used customisation?" variant="sheet">
        <h2 className="modal-title">Repeat last used customisation?</h2>
        <p className="modal-text">
          {repeat?.name}
          {repeat?.note ? ` · ${repeat.note}` : ""}
        </p>
        <div className="modal-actions">
          <button
            type="button"
            className="btn btn-outline"
            onClick={() => {
              const d = repeat;
              setRepeat(null);
              setCustom(d);
            }}
          >
            I'll choose
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={async () => {
              const d = repeat;
              setRepeat(null);
              await api.post("/api/cart/set", { item_id: d.id, qty: d.qty + 1 }).catch((e: ApiError) => toast(e.message, "error"));
              refreshAll();
            }}
          >
            Repeat
          </button>
        </div>
      </Modal>
      <Modal open={!!conflict} onClose={() => setConflict(null)} label="Replace cart item?" variant="center">
        <h2 className="modal-title">Replace cart item?</h2>
        <p className="modal-text">{conflict?.text}</p>
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setConflict(null)}>
            No
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={async () => {
              const body = conflict!.body;
              setConflict(null);
              await add({ ...body, replace: true });
            }}
          >
            Replace
          </button>
        </div>
      </Modal>
      <Modal open={!!soldOut} onClose={() => setSoldOut(null)} label="Item sold out" variant="center">
        <div className="soldout-art" aria-hidden="true">
          <Icon name="info" size={30} />
        </div>
        <h2 className="modal-title center">Item sold out</h2>
        <p className="modal-text center">{soldOut} Please choose something else from the menu.</p>
        <button type="button" className="btn btn-primary btn-block" onClick={() => setSoldOut(null)}>
          OK, got it
        </button>
      </Modal>
    </div>
  );
}

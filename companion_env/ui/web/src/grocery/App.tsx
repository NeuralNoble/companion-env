import React, { createContext, useContext, useEffect, useState } from "react";
import { api, ApiError, qs } from "../shared/api";
import { al, config, refreshAll, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { AddressSheet, LoginModal, PaymentOptions, PaymentStatus } from "../shared/payment";
import { Link, match, navigate, useLocation } from "../shared/router";
import { Alert, Carousel, CookieBanner, ErrorState, Img, Modal, SkeletonCards, Spinner, Stepper, useOnce, useToast } from "../shared/ui";
import { ProductCard, Timer, useCartSet } from "./components";
import { GOrder, GOrders } from "./Orders";

export const BRAND = "blinkly";
const SessionCtx = createContext<{ s: any; reload: () => void; login: () => void; openCart: () => void }>({
  s: null,
  reload: () => {},
  login: () => {},
  openCart: () => {},
});
export const useSession = () => useContext(SessionCtx);
const HINTS = ["milk", "bread", "sugar", "butter", "paneer", "chocolate", "curd", "rice", "egg", "chips"];

export function Logo() {
  return (
    <Link to="/" className="glogo" aria-label="blinkly home">
      <span className="glogo-b">blink</span>
      <span className="glogo-it">ly</span>
    </Link>
  );
}

function DeliveryInfo({ compact = false }: { compact?: boolean }) {
  const { s, reload } = useSession();
  const [open, setOpen] = useState(false);
  if (!s) return <div className="dinfo" />;
  return (
    <>
      <button type="button" className={`dinfo ${compact ? "dinfo-c" : ""}`} onClick={() => setOpen(true)} {...al(`Delivery in ${s.eta_minutes} minutes to ${s.address.label}: ${s.address.text}. Change address`)}>
        <b>Delivery in {s.eta_minutes} minutes</b>
        <span className="dinfo-a">
          <span className="dinfo-t">{s.address.text}</span>
          <Icon name="chevronDown" size={14} />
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

function SearchBar({ autoFocus = false }: { autoFocus?: boolean }) {
  const loc = useLocation();
  const { s } = useSession();
  const onSearch = loc.path === "/s";
  const [q, setQ] = useState(loc.search.get("q") || "");
  useEffect(() => setQ(loc.search.get("q") || ""), [loc.key]);
  const hint = HINTS[(parseInt((s?.clock?.hhmm || "00:00").slice(3), 10) || 0) % HINTS.length];
  if (!onSearch)
    return (
      <Link to="/s" className="gsearch" aria-label="Search for products">
        <Icon name="search" size={18} />
        <span className="gsearch-ph">Search "{hint}"</span>
      </Link>
    );
  return (
    <form
      className="gsearch on"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        navigate(`/s${qs({ q: q.trim() })}`, { replace: true });
      }}
    >
      <Icon name="search" size={18} />
      <input
        autoFocus={autoFocus}
        type="search"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          navigate(`/s${qs({ q: e.target.value })}`, { replace: true });
        }}
        placeholder={`Search "${hint}"`}
        aria-label="Search for products"
      />
      {q && (
        <button type="button" className="gsearch-x" onClick={() => navigate("/s", { replace: true })} {...al("Clear search")}>
          <Icon name="close" size={16} />
        </button>
      )}
    </form>
  );
}

function CartButton() {
  const { s, openCart } = useSession();
  const n = s?.cart?.count || 0;
  return (
    <button type="button" className={`mycart ${n ? "on" : ""}`} onClick={openCart} aria-label={n ? `My Cart: ${n} item${n > 1 ? "s" : ""}, ${s.cart.total_label}` : "My Cart"}>
      <Icon name="cart" size={22} />
      {n ? (
        <span className="mycart-t">
          <b>
            {n} item{n > 1 ? "s" : ""}
          </b>
          <span>{s.cart.total_label}</span>
        </span>
      ) : (
        <span className="mycart-t">
          <b>My Cart</b>
        </span>
      )}
    </button>
  );
}

function Account() {
  const { s, login, reload } = useSession();
  const [open, setOpen] = useState(false);
  if (!s) return null;
  if (!s.user.logged_in)
    return (
      <button type="button" className="glogin" onClick={login}>
        Login
      </button>
    );
  return (
    <div className="usermenu">
      <button type="button" className="gacct" onClick={() => setOpen(!open)} aria-expanded={open} {...al("Account")}>
        <Icon name="user" size={20} />
        <span className="hide-m">Account</span>
        <Icon name="chevronDown" size={14} className="hide-m" />
      </button>
      {open && (
        <div className="menu-pop" role="menu" aria-label="Account menu">
          <span className="menu-head">
            <b>My Account</b>
            <small>{s.user.phone}</small>
          </span>
          <Link to="/orders" role="menuitem" onClick={() => setOpen(false)}>
            My Orders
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
            Log Out
          </button>
        </div>
      )}
    </div>
  );
}

function Header() {
  const mobile = useMediaQuery("(max-width: 767px)");
  const loc = useLocation();
  const sub = loc.path !== "/";
  if (mobile && loc.path === "/cart")
    return (
      <header className="ghdr-m ghdr-cart">
        <button type="button" className="gback" onClick={() => (window.history.length > 1 ? window.history.back() : navigate("/"))} {...al("Back")}>
          <Icon name="arrowLeft" size={22} />
        </button>
        <h1>My Cart</h1>
        <span className="gshare">
          <Icon name="cart" size={16} /> Share
        </span>
      </header>
    );
  if (mobile)
    return (
      <header className="ghdr-m">
        <div className="ghdr-m-top">
          {sub && (
            <button type="button" className="gback" onClick={() => window.history.length > 1 ? window.history.back() : navigate("/")} {...al("Back")}>
              <Icon name="arrowLeft" size={22} />
            </button>
          )}
          <DeliveryInfo compact />
          <Account />
        </div>
        {(loc.path === "/" || loc.path === "/s") && <SearchBar autoFocus={loc.path === "/s"} />}
      </header>
    );
  return (
    <header className="ghdr">
      <Logo />
      <DeliveryInfo />
      <SearchBar />
      <Account />
      <CartButton />
    </header>
  );
}

function Home() {
  const { data, error, reload } = useApi<any>("/api/home");
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <SkeletonCards n={6} className="gskel" />;
  return (
    <div className="ghome">
      <section aria-label="Offers" className="gbanners">
        <Carousel label="offers">
          {data.banners.map((b: any) => (
            <Link key={b.title} to={`/cn/${b.cid}`} className="gbanner">
              <Img src={b.image} alt="" className="gbanner-img" />
              <span className="gbanner-t">
                <b>{b.title}</b>
                <small>{b.subtitle}</small>
                <span className="gbanner-cta">Order Now</span>
              </span>
            </Link>
          ))}
        </Carousel>
      </section>
      {data.sections.map((sec: any) => (
        <section key={sec.title} className="gsec" aria-label={sec.title}>
          <h2 className="gsec-t">{sec.title}</h2>
          <div className="tiles">
            {sec.tiles.map((t: any) =>
              t.cid ? (
                <Link key={t.label} to={`/cn/${t.cid}`} className="tile">
                  <span className="tile-img">
                    <Img src={t.image} alt="" />
                  </span>
                  <span className="tile-l">{t.label}</span>
                </Link>
              ) : (
                // not stocked here yet: a greyed tile; screen readers get the one-line summary below instead
                <span key={t.label} className="tile soon" aria-hidden="true">
                  <span className="tile-img">
                    <Img src={t.image} alt="" />
                  </span>
                  <span className="tile-l">{t.label}</span>
                  <small>Coming soon</small>
                </span>
              ),
            )}
          </div>
          {sec.tiles.some((t: any) => !t.cid) && (
            <p className="sr">
              Coming soon in your area: {sec.tiles.filter((t: any) => !t.cid).map((t: any) => t.label).join(", ")}.
            </p>
          )}
        </section>
      ))}
      {data.rails.map((r: any) => (
        <section key={r.title} className="gsec" aria-label={r.title}>
          <div className="gsec-h">
            <h2 className="gsec-t">{r.title}</h2>
            {r.cid && (
              <Link to={`/cn/${r.cid}`} className="seeall" aria-label={`See all ${r.title}`}>
                see all
              </Link>
            )}
          </div>
          <Carousel label={r.title} step={0.9}>
            {r.products.map((p: any) => (
              <ProductCard key={p.id} p={p} compact />
            ))}
          </Carousel>
        </section>
      ))}
    </div>
  );
}

const SORTS: [string, string][] = [
  ["relevance", "Relevance"],
  ["price_low", "Price (Low to High)"],
  ["price_high", "Price (High to Low)"],
  ["discount", "Discount (High to Low)"],
  ["name", "Name (A to Z)"],
];

function Category({ cid }: { cid: string }) {
  const loc = useLocation();
  const sort = loc.search.get("sort") || "relevance";
  const { data, error, reload } = useApi<any>(`/api/categories/${cid}${qs({ sort: sort === "relevance" ? "" : sort })}`);
  useEffect(() => {
    if (data) document.title = `Buy ${data.category.label} Online | blinkly`;
  }, [data?.category?.label]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <Spinner />;
  return (
    <div className="plp">
      <div className="plp-strip">
        <h1>{data.category.label}</h1>
        <label className="sortsel">
          <span className="hide-m">Sort By</span>
          <select value={sort} onChange={(e) => navigate(`/cn/${cid}${qs({ sort: e.target.value === "relevance" ? "" : e.target.value })}`, { replace: true })} aria-label="Sort by">
            {SORTS.map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="plp-body">
        <nav className="rail" aria-label="Categories">
          {data.rail.map((c: any) => (
            <Link key={c.id} to={`/cn/${c.id}`} className={`rail-i ${c.id === cid ? "on" : ""}`} aria-current={c.id === cid ? "page" : undefined}>
              <span className="rail-img">
                <Img src={c.image} alt="" />
              </span>
              <span>{c.label}</span>
            </Link>
          ))}
        </nav>
        <div className="pgrid" aria-label={`${data.category.label} products`}>
          {data.products.map((p: any) => (
            <ProductCard key={p.id} p={p} />
          ))}
        </div>
      </div>
    </div>
  );
}

function Search() {
  const loc = useLocation();
  const q = loc.search.get("q") || "";
  const sug = useApi<any>(`/api/suggest${qs({ q })}`);
  const res = useApi<any>(q.trim().length >= 2 ? `/api/search${qs({ q })}` : null);
  return (
    <div className="gsearch-page">
      {q.trim().length < 2 ? (
        <section aria-label="Trending searches" className="trend">
          <h2 className="gsec-t">Trending searches</h2>
          <div className="trend-chips">
            {(sug.data?.trending || HINTS.slice(0, 6)).map((t: string) => (
              <Link key={t} to={`/s${qs({ q: t })}`} className="tchip">
                <Icon name="search" size={14} /> {t}
              </Link>
            ))}
          </div>
        </section>
      ) : (
        <>
          {sug.data?.suggestions?.length > 0 && (
            <ul className="sugs" aria-label="Suggestions">
              {sug.data.suggestions.slice(0, 4).map((x: any) => (
                <li key={x.id}>
                  <Link to={`/prn/${x.id}`} className="sug">
                    <Img src={x.image} alt="" className="sug-th" />
                    <span>{x.text}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <h1 className="res-t">Showing results for "{q}"</h1>
          {res.error ? (
            <ErrorState message={res.error.message} onRetry={res.reload} />
          ) : !res.data ? (
            <Spinner />
          ) : res.data.products.length === 0 ? (
            <div className="empty">
              <h2>No results for "{q}"</h2>
              <p>Try searching for something else, like milk, bread or atta.</p>
            </div>
          ) : (
            <div className="pgrid wide">
              {res.data.products.map((p: any) => (
                <ProductCard key={p.id} p={p} />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Product({ pid }: { pid: string }) {
  const { data: p, error, reload } = useApi<any>(`/api/products/${pid}`);
  const { set, busy } = useCartSet();
  const [more, setMore] = useState(false);
  useEffect(() => {
    if (p) document.title = `${p.name} ${p.size} Price - Buy Online | blinkly`;
  }, [p?.name]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!p) return <Spinner />;
  return (
    <div className="pdp">
      <div className="pdp-left">
        <div className="pdp-img">
          <Img src={p.image} alt={p.name} />
        </div>
        <section className="pdp-details hide-m" aria-label="Product details">
          <h2>Product Details</h2>
          <dl>
            {p.details.map(([k, v]: [string, string]) => (
              <React.Fragment key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </React.Fragment>
            ))}
          </dl>
        </section>
      </div>
      <div className="pdp-right">
        <nav className="pcrumbs" aria-label="Breadcrumb">
          <Link to="/">Home</Link> / <Link to={`/cn/${p.category}`}>{p.category_label}</Link> / <span>{p.name}</span>
        </nav>
        <Timer text={p.eta} />
        <h1>{p.name}</h1>
        <Link to={`/cn/${p.category}`} className="pdp-brand">
          View all by {p.brand} <Icon name="chevronRight" size={14} />
        </Link>
        <div className="pdp-unit">
          <span className="ulabel">Select Unit</span>
          <span className="uchip on" aria-label={`Unit ${p.size}, ${p.price_label}`}>
            <span>{p.size}</span>
            <b>{p.price_label}</b>
            {p.mrp_label && (
              <del>
                <span className="sr">MRP </span>
                {p.mrp_label}
              </del>
            )}
          </span>
        </div>
        <div className="pdp-buy">
          <div>
            <b className="pdp-price">{p.price_label}</b>
            {p.mrp_label && (
              <span className="pdp-mrp">
                MRP <del>{p.mrp_label}</del> <span className="off">{p.discount}% OFF</span>
              </span>
            )}
            <small>(Inclusive of all taxes)</small>
          </div>
          {!p.in_stock ? (
            <button type="button" className="btn pdp-add" disabled>
              Out of stock
            </button>
          ) : p.qty > 0 ? (
            <Stepper qty={p.qty} name={p.name} busy={busy} onChange={(q) => set(p.id, q)} className="gstep big" />
          ) : (
            <button type="button" className="btn pdp-add" disabled={busy} onClick={() => set(p.id, 1)}>
              Add to cart
            </button>
          )}
        </div>
        {p.stock_note && <p className="lowstock">{p.stock_note}</p>}
        <section className="why" aria-label="Why shop from blinkly?">
          <h2>Why shop from blinkly?</h2>
          <div className="why-r">
            <span className="why-i">
              <Icon name="bolt" size={20} />
            </span>
            <span>
              <b>Superfast Delivery</b>
              <small>Get your order delivered to your doorstep at the earliest from dark stores near you.</small>
            </span>
          </div>
          <div className="why-r">
            <span className="why-i">
              <Icon name="tag" size={20} />
            </span>
            <span>
              <b>Best Prices & Offers</b>
              <small>Best price destination with offers directly from the manufacturers.</small>
            </span>
          </div>
        </section>
        <button type="button" className="btn btn-link show-m" onClick={() => setMore(!more)} aria-expanded={more}>
          View product details <Icon name="chevronDown" size={14} />
        </button>
        {more && (
          <dl className="pdp-dl show-m">
            {p.details.map(([k, v]: [string, string]) => (
              <React.Fragment key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </React.Fragment>
            ))}
          </dl>
        )}
      </div>
      {p.similar.length > 0 && (
        <section className="gsec pdp-sim" aria-label="Similar products">
          <h2 className="gsec-t">Similar products</h2>
          <Carousel label="similar products" step={0.9}>
            {p.similar.map((x: any) => (
              <ProductCard key={x.id} p={x} compact />
            ))}
          </Carousel>
        </section>
      )}
    </div>
  );
}

export function CartView({ onClose, page = false }: { onClose?: () => void; page?: boolean }) {
  const { data: c, error, reload } = useApi<any>("/api/cart");
  const { s, login } = useSession();
  const { set, busy } = useCartSet();
  const toast = useToast();
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!c) return <Spinner />;
  if (c.empty)
    return (
      <div className="cart-empty">
        <div className="cart-empty-art" aria-hidden="true">
          <Icon name="cart" size={44} />
        </div>
        <h2>You don't have any items in your cart</h2>
        <p>Your favourite items are just a click away</p>
        <button
          type="button"
          className="btn gbtn"
          onClick={() => {
            onClose?.();
            navigate("/");
          }}
        >
          Start Shopping
        </button>
      </div>
    );
  const blocked = c.items.some((i: any) => !i.in_stock) || !!c.min_order_note;
  return (
    <div className="gcart">
      <div className="gcart-body">
        <section className="gcard" aria-label="Items in cart">
          <div className="ship">
            <span className="ship-ico" aria-hidden="true">
              <Icon name="clock" size={22} />
            </span>
            <span>
              <b>{c.eta_label}</b>
              <small>
                Shipment of {c.count} item{c.count > 1 ? "s" : ""}
              </small>
            </span>
          </div>
          <ul className="gitems">
            {c.items.map((i: any) => (
              <li key={i.id} className={`gitem ${i.in_stock ? "" : "oos"}`}>
                <Img src={i.image} alt="" className="gitem-img" />
                <div className="gitem-info">
                  <span className="gitem-n">{i.name}</span>
                  <small>{i.size}</small>
                  <span className="gitem-p">
                    <b>{i.line_label}</b>
                    {i.mrp_label && (
                      <del>
                        <span className="sr">MRP </span>
                        {i.mrp_label}
                      </del>
                    )}
                  </span>
                  {i.stock_note && <span className="gitem-oos">{i.stock_note}</span>}
                  <label className="subpref">
                    <span>If out of stock:</span>
                    {/* the native select is laid over a box that shows the choice in full (wrapping on narrow
                        screens), since a select's own text can't wrap */}
                    <span className="subpref-box">
                      <span className="subpref-v" aria-hidden="true">
                        {(i.sub_options.find((o: any) => o.value === i.sub_pref) || i.sub_options[0])?.label}
                      </span>
                      <Icon name="chevronDown" size={14} className="subpref-chev" />
                      <select
                        value={i.sub_pref}
                        aria-label={`If ${i.name} is out of stock`}
                        onChange={async (e) => {
                          try {
                            await api.post("/api/cart/substitution", { product_id: i.id, pref: e.target.value });
                            toast("Preference saved", "success");
                            reload();
                          } catch (err) {
                            toast((err as ApiError).message, "error");
                          }
                        }}
                      >
                        {i.sub_options.map((o: any) => (
                          <option key={o.value} value={o.value}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                    </span>
                  </label>
                </div>
                {i.in_stock || i.qty > 0 ? (
                  <Stepper qty={i.qty} name={i.name} busy={busy} onChange={(q) => set(i.id, q)} className="gstep" />
                ) : null}
              </li>
            ))}
          </ul>
          {c.tier_note && <Alert kind="info">{c.tier_note}</Alert>}
          {c.min_order_note && <Alert kind="warn">{c.min_order_note}</Alert>}
        </section>
        <section className="gcard" aria-label="Bill details">
          <h2 className="gcard-t">Bill details</h2>
          <dl className="gbill">
            {c.bill.map((b: any) => (
              <div key={b.label} className="gbill-r">
                <dt>
                  <Icon name={b.label.startsWith("Items") ? "receipt" : "scooter"} size={15} /> {b.label}
                  {b.note && <span className="saved">{b.note}</span>}
                </dt>
                <dd>{b.value}</dd>
              </div>
            ))}
            <div className="gbill-r total">
              <dt>Grand total</dt>
              <dd>{c.total_label}</dd>
            </div>
          </dl>
        </section>
        <section className="gcard" aria-label="Tip your delivery partner">
          <h2 className="gcard-t">Tip your delivery partner</h2>
          <p className="muted small">You can tip your delivery partner from the order page after your order is delivered. 100% of the tip goes to them.</p>
        </section>
        <section className="gcard" aria-label="Cancellation Policy">
          <h2 className="gcard-t">Cancellation Policy</h2>
          <p className="muted small">Orders cannot be cancelled once packed for delivery. In case of unexpected delays or missing items, a refund will be provided, if applicable.</p>
        </section>
      </div>
      <div className="gcart-foot">
        <div className="gcart-addr">
          <Icon name={c.address.icon === "work" ? "work" : "home"} size={18} />
          <span>
            <b>Delivering to {c.address.label}</b>
            <small>{c.address.text}</small>
          </span>
        </div>
        <button
          type="button"
          className="proceed"
          disabled={blocked}
          onClick={() => {
            if (!s?.user?.logged_in) return login();
            onClose?.();
            navigate("/checkout");
          }}
        >
          <span className="proceed-t">
            <b>{c.total_label}</b>
            <small>TOTAL</small>
          </span>
          <span>
            {s?.user?.logged_in ? "Proceed To Pay" : "Login to Proceed"} <Icon name="chevronRight" size={16} />
          </span>
        </button>
      </div>
    </div>
  );
}

function Checkout() {
  const { data: c, error, reload } = useApi<any>("/api/cart?view=checkout");
  const [addrOpen, setAddrOpen] = useState(false);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!c) return <Spinner />;
  if (c.empty) {
    navigate("/", { replace: true });
    return null;
  }
  const pickSlot = async (id: string) => {
    await api.post("/api/cart/slot", { slot: id }).catch(() => {});
    reload();
  };
  return (
    <div className="gcheckout">
      <h1 className="gco-t">Checkout</h1>
      <section className="gcard" aria-label="Delivery address">
        <div className="row-btn static">
          <Icon name={c.address.icon === "work" ? "work" : "home"} size={20} />
          <span>
            <b>Delivering to {c.address.label}</b>
            <small>{c.address.text}</small>
          </span>
          <button type="button" className="btn btn-link" onClick={() => setAddrOpen(true)} {...al("Change delivery address")}>
            Change
          </button>
        </div>
      </section>
      <section className="gcard" aria-label="Delivery slot">
        <h2 className="gcard-t">Choose delivery time</h2>
        <div role="radiogroup" aria-label="Delivery slot" className="slots">
          {c.slots.map((sl: any) => (
            <label key={sl.id} className={`slot ${c.slot?.id === sl.id ? "on" : ""} ${sl.available ? "" : "full"}`}>
              <input type="radio" name="slot" checked={c.slot?.id === sl.id} disabled={!sl.available} onChange={() => pickSlot(sl.id)} />
              <span>
                <b>{sl.express ? `Express · ${sl.label.replace("Express: ", "")}` : sl.label}</b>
                {sl.note && <small>{sl.note}</small>}
              </span>
            </label>
          ))}
        </div>
      </section>
      <PaymentOptions
        amountLabel={c.total_label}
        payee={BRAND}
        methods={c.methods}
        initial={c.last_method}
        summary={
          <div className="gco-sum">
            {c.count} item{c.count > 1 ? "s" : ""} · {c.slot ? (c.slot.express ? "Express delivery" : c.slot.label) : "Choose a slot"}
          </div>
        }
        onPay={async (method) => {
          let res;
          try {
            res = await api.post("/api/checkout", { method });
          } catch (e) {
            reload(); // slots, stock and prices may have changed under us
            throw e;
          }
          refreshAll();
          if (res.status === "paid") navigate(`/order/${res.order_id}?placed=1`, { replace: true });
          else navigate(`/payment/${res.payment_id}`, { replace: true });
        }}
      />
      <AddressSheet
        open={addrOpen}
        onClose={() => setAddrOpen(false)}
        addresses={c.addresses}
        current={c.address.key}
        title="Select delivery address"
        onPick={async (k) => {
          await api.post("/api/session/address", { key: k });
          setAddrOpen(false);
          refreshAll();
        }}
      />
    </div>
  );
}

function ViewCartBar() {
  const { s } = useSession();
  const loc = useLocation();
  const mobile = useMediaQuery("(max-width: 767px)");
  const n = s?.cart?.count || 0;
  if (!mobile || !n || ["/cart", "/checkout"].includes(loc.path) || loc.path.startsWith("/order") || loc.path.startsWith("/payment")) return null;
  return (
    <Link to="/cart" className="viewcart" aria-label={`${n} item${n > 1 ? "s" : ""}, ${s.cart.total_label}. View Cart`}>
      <span className="vc-ico" aria-hidden="true">
        <Icon name="cart" size={20} />
      </span>
      <span className="vc-t">
        <small>
          {n} item{n > 1 ? "s" : ""}
        </small>
        <b>{s.cart.total_label}</b>
      </span>
      <span className="vc-cta">
        View Cart <Icon name="chevronRight" size={16} />
      </span>
    </Link>
  );
}

function AppSheet() {
  const mobile = useMediaQuery("(max-width: 767px)");
  const [open, close] = useOnce("blinkly:app");
  if (!mobile) return null;
  return (
    <Modal open={open} onClose={close} label="Get the blinkly app" variant="sheet" className="gappsheet" closeButton={false}>
      <div className="gapp-hero" aria-hidden="true">
        <Logo />
      </div>
      <p className="center">Get the blinkly app for</p>
      <h2 className="gapp-big">Better Experience</h2>
      <p className="gapp-sub">LIVE TRACKING • EXCLUSIVE OFFERS</p>
      <button type="button" className="btn gbtn btn-block btn-lg" onClick={close}>
        Download the app now
      </button>
      <button type="button" className="btn btn-link btn-block glink" onClick={close}>
        Continue on web
      </button>
    </Modal>
  );
}

function LocationConfirm() {
  const { s, reload } = useSession();
  const mobile = useMediaQuery("(max-width: 767px)");
  const [open, close] = useOnce("blinkly:loc");
  const [pick, setPick] = useState(false);
  if (!s || mobile) return null;
  return (
    <>
      <Modal open={open && !pick} onClose={close} label="Confirm your delivery location" variant="center" className="locpop">
        <h2 className="modal-title center">Welcome to blinkly</h2>
        <p className="modal-text center">
          We'll deliver to <b>{s.address.label}</b>: {s.address.text}. Products and delivery time depend on your location.
        </p>
        <div className="modal-actions">
          <button
            type="button"
            className="btn gbtn-o"
            onClick={() => {
              setPick(true);
            }}
          >
            Change location
          </button>
          <button type="button" className="btn gbtn" onClick={close}>
            Confirm location
          </button>
        </div>
      </Modal>
      <AddressSheet
        open={pick}
        onClose={() => {
          setPick(false);
          close();
        }}
        addresses={s.addresses}
        current={s.address.key}
        title="Select your location"
        onPick={async (k) => {
          await api.post("/api/session/address", { key: k });
          setPick(false);
          close();
          reload();
          refreshAll();
        }}
      />
    </>
  );
}

export function App() {
  const sess = useApi<any>("/api/session");
  const loc = useLocation();
  const mobile = useMediaQuery("(max-width: 767px)");
  const [loginOpen, setLoginOpen] = useState(false);
  const [drawer, setDrawer] = useState(false);
  useEffect(() => setDrawer(false), [loc.key]);
  let page: React.ReactNode;
  let m: Record<string, string> | null;
  const p = loc.path;
  if (p === "/") page = <Home />;
  else if ((m = match("/cn/:cid", p))) page = <Category cid={m.cid} key={m.cid} />;
  else if (p === "/s") page = <Search />;
  else if ((m = match("/prn/:pid", p))) page = <Product pid={m.pid} key={m.pid} />;
  else if (p === "/cart")
    page = (
      <div className="cartpage">
        <h1 className="gco-t hide-m">My Cart</h1>
        <CartView page />
      </div>
    );
  else if (p === "/checkout") page = <Checkout />;
  else if ((m = match("/payment/:id", p))) page = <PaymentStatus id={m.id} brand={BRAND} />;
  else if ((m = match("/order/:id", p)) || (m = match("/orders/:id", p))) page = <GOrder id={m.id} key={m.id} />;
  else if (p === "/orders") page = <GOrders />;
  else
    page = (
      <div className="notfound">
        <h1>Page not found</h1>
        <Link to="/" className="btn gbtn">
          Go to home
        </Link>
      </div>
    );
  useEffect(() => {
    const t: Record<string, string> = { "/": "blinkly | Groceries delivered in minutes", "/cart": "My Cart | blinkly", "/checkout": "Checkout | blinkly", "/orders": "My Orders | blinkly", "/s": "Search | blinkly" };
    if (t[p]) document.title = t[p];
    else if (p.startsWith("/payment")) document.title = "Payment | blinkly";
  }, [p]);
  return (
    <SessionCtx.Provider
      value={{
        s: sess.data,
        reload: sess.reload,
        login: () => setLoginOpen(true),
        openCart: () => (mobile ? navigate("/cart") : setDrawer(true)),
      }}
    >
      <div className="gapp">
        <Header />
        <main className="gmain">{page}</main>
        {p === "/" && (
          <footer className="gftr">
            <Logo />
            <p>blinkly is a simulated quick-commerce app for research. Products, prices and stores are fictional.</p>
          </footer>
        )}
        <ViewCartBar />
      </div>
      <Modal open={drawer} onClose={() => setDrawer(false)} label="My Cart" variant="drawer" className="gdrawer">
        <h2 className="drawer-t">My Cart</h2>
        <CartView onClose={() => setDrawer(false)} />
      </Modal>
      <CookieBanner brand={BRAND} />
      {config.popups && <AppSheet />}
      {config.popups && <LocationConfirm />}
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

import React, { useEffect, useState } from "react";
import { api, ApiError } from "../shared/api";
import { al, refreshAll, useApi } from "../shared/hooks";
import { DietMark, Icon } from "../shared/icons";
import { AddressSheet, PaymentOptions } from "../shared/payment";
import { Link, navigate } from "../shared/router";
import { Alert, ErrorState, Img, Modal, Spinner, Stepper, useToast } from "../shared/ui";
import { useSession } from "./App";

function Coupons({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { data } = useApi<any>(open ? "/api/coupons" : null);
  const [code, setCode] = useState("");
  // the reason a coupon was refused, shown once: next to the code field when typed, else on that coupon's row
  const [msg, setMsg] = useState<{ code: string; text: string; typed: boolean } | null>(null);
  useEffect(() => {
    if (!open) setMsg(null);
  }, [open]);
  const apply = async (c: string, typed: boolean) => {
    setMsg(null);
    try {
      await api.post("/api/coupons/apply", { code: c });
    } catch (e) {
      setMsg({ code: c.trim().toUpperCase(), text: (e as ApiError).message, typed });
    }
  };
  return (
    <Modal open={open} onClose={onClose} label="Apply coupon" variant="sheet" className="coupons">
      <h2 className="modal-title">Apply coupon</h2>
      <form
        className="coupon-input"
        onSubmit={(e) => {
          e.preventDefault();
          apply(code, true);
        }}
      >
        <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="Enter coupon code" aria-label="Coupon code" />
        <button type="submit" className="btn btn-link" disabled={!code.trim()}>
          Apply
        </button>
      </form>
      {msg?.typed && <Alert>{msg.text}</Alert>}
      <h3 className="addr-h">More offers</h3>
      <ul className="coupon-list">
        {(data?.coupons || []).map((c: any) => (
          <li key={c.code} className="coupon">
            <div>
              <span className="coupon-code">{c.code}</span>
              <b>{c.title}</b>
              {msg && !msg.typed && msg.code === c.code ? (
                <small className="coupon-err" role="alert">
                  {msg.text}
                </small>
              ) : (
                <small>{c.detail}</small>
              )}
            </div>
            <button type="button" className="btn btn-outline" onClick={() => apply(c.code, false)} {...al(`Apply ${c.code}`)}>
              Apply
            </button>
          </li>
        ))}
      </ul>
    </Modal>
  );
}

type PriceNotice = { before: any; after: any; method: string };

/** Pay was pressed on a page showing an old total: nothing was charged; show what changed and the new bill. */
function PriceChanged({ notice, busy, onClose, onPay }: { notice: PriceNotice | null; busy: boolean; onClose: () => void; onPay: () => void }) {
  const a = notice?.after;
  const was = new Map<string, any>((notice?.before?.items || []).map((i: any) => [i.id, i]));
  const changed = (a?.items || []).filter((i: any) => was.has(i.id) && was.get(i.id).price !== i.price);
  return (
    <Modal open={!!a} onClose={onClose} label="Prices have changed" variant="center" className="price-changed">
      {a && (
        <>
          <h2 className="modal-title">Prices have changed</h2>
          <p className="modal-text">
            The restaurant updated its prices after this page loaded, so your payment was not made. You have not been charged. Check the new total
            before you pay.
          </p>
          {changed.length > 0 && (
            <ul className="pc-items" aria-label="Price changes">
              {changed.map((i: any) => (
                <li key={i.id}>
                  {i.name}: was {was.get(i.id).price_label}, now {i.price_label}
                  {i.qty > 1 ? ` each (${i.qty} in cart)` : ""}
                </li>
              ))}
            </ul>
          )}
          <dl className="bill">
            {a.bill.map((b: any) => (
              <div key={b.label} className="bill-row">
                <dt>{b.label}</dt>
                <dd>{b.value}</dd>
              </div>
            ))}
            <div className="bill-row total">
              <dt>New total</dt>
              <dd>{a.total_label}</dd>
            </div>
          </dl>
          <p className="muted small">Previous total: {a.previous_total_label}</p>
          <div className="modal-actions col">
            <button type="button" className="btn btn-primary btn-block" disabled={busy} onClick={onPay}>
              {busy ? "Processing…" : `Pay ${a.total_label}`}
            </button>
            <button type="button" className="btn btn-ghost btn-block" onClick={() => navigate("/cart")}>
              Review cart
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}

export function Cart() {
  const { data: c, error, reload } = useApi<any>("/api/cart?view=1");
  const { s, login } = useSession();
  const toast = useToast();
  const [addrOpen, setAddrOpen] = useState(false);
  const [couponsOpen, setCouponsOpen] = useState(false);
  const [billOpen, setBillOpen] = useState(false);
  const [notes, setNotes] = useState("");
  const [noteOpen, setNoteOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [mode, setMode] = useState<"now" | "later">("now");
  const [notice, setNotice] = useState<PriceNotice | null>(null);
  useEffect(() => {
    if (c && !c.empty) {
      setNotes(c.instructions || "");
      setMode(c.schedule_for ? "later" : "now");
    }
  }, [c?.instructions, c?.schedule_for]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!c) return <Spinner />;
  if (c.empty)
    return (
      <div className="container cart-empty">
        <div className="cart-empty-art" aria-hidden="true">
          <Icon name="bag" size={48} />
        </div>
        <h1>Your cart is empty</h1>
        <p>You can go to home page to view more restaurants</p>
        <Link to="/" className="btn btn-primary">
          See restaurants near you
        </Link>
      </div>
    );
  const set = async (id: string, q: number) => {
    try {
      await api.post("/api/cart/set", { item_id: id, qty: q });
      refreshAll();
    } catch (e) {
      toast((e as ApiError).message, "error");
    }
  };
  const schedule = async (value: string) => {
    await api.post("/api/cart/delivery", { schedule_for: value }).catch(() => {});
    reload();
  };
  const placeWith = async (method: string, shown: number = c.total) => {
    if (!s?.user?.logged_in) {
      login();
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const res = await api.post("/api/checkout", { method, expected_total: shown });
      setNotice(null);
      refreshAll();
      if (res.status === "paid") navigate(`/order/${res.order_id}?placed=1`, { replace: true });
      else navigate(`/payment/${res.payment_id}`);
    } catch (e) {
      const x = e as ApiError;
      reload();
      if (x.code === "PRICE_CHANGED") {
        setNotice({ before: notice?.after || c, after: x.data, method });
        return;
      }
      setNotice(null);
      setErr(x.message);
      window.scrollTo(0, 0);
    } finally {
      setBusy(false);
    }
  };
  const last = c.methods.find((m: any) => m.id === c.last_method);
  const blocked = c.items.some((i: any) => !i.in_stock) || c.min_order_gap > 0;
  return (
    <div className="cart">
      <div className="container cart-wrap">
        <div className="cart-head">
          <Link to={`/ncr/${c.restaurant.slug}/order`} className="back" {...al(`Back to ${c.restaurant.name}`)}>
            <Icon name="arrowLeft" size={22} />
          </Link>
          <div>
            <h1>{c.restaurant.name}</h1>
            <p className="muted small">
              <Icon name="clock" size={13} /> {c.schedule_label ? `Scheduled for ${c.schedule_label}` : `${c.eta_label} to ${c.address.label}`} · {c.address.area}
            </p>
          </div>
        </div>
        {err && <Alert>{err}</Alert>}
        {!c.restaurant.open && !c.schedule_for && (
          <Alert kind="warn">
            {c.restaurant.name} is closed right now{c.restaurant.opens_label ? ` (${c.restaurant.opens_label})` : ""}. Schedule your order for a later time below.
          </Alert>
        )}
        <div className="cart-cols">
          <div className="cart-main">
            <section className="card" aria-label="Items in cart">
              <ul className="citems">
                {c.items.map((i: any) => (
                  <li key={i.id} className={`citem ${i.in_stock ? "" : "oos"}`}>
                    <DietMark diet={i.diet} />
                    <div className="citem-info">
                      <b>{i.name}</b>
                      <span className="muted small">{i.price_label}</span>
                      {i.note && <span className="citem-note">{i.note}</span>}
                      {i.stock_note && <span className="citem-oos">{i.stock_note}</span>}
                    </div>
                    <div className="citem-side">
                      {i.in_stock ? (
                        <Stepper qty={i.qty} name={i.name} onChange={(q) => set(i.id, q)} className="stepper-light" />
                      ) : (
                        <button type="button" className="btn btn-outline" onClick={() => set(i.id, 0)} {...al(`Remove ${i.name}`)}>
                          Remove
                        </button>
                      )}
                      <span className="citem-line">{i.line_label}</span>
                    </div>
                  </li>
                ))}
              </ul>
              <Link to={`/ncr/${c.restaurant.slug}/order`} className="add-more">
                <Icon name="plus" size={16} /> Add more items
              </Link>
              {c.min_order_note && <Alert kind="warn">{c.min_order_note}</Alert>}
            </section>
            <section className="card" aria-label="Savings corner">
              <h2 className="card-title">Savings corner</h2>
              <button type="button" className="row-btn" onClick={() => setCouponsOpen(true)}>
                <Icon name="percent" size={20} className="brand-c" />
                <span>
                  <b>Apply coupon</b>
                  <small>{c.coupons} offers available</small>
                </span>
                <Icon name="chevronRight" size={18} />
              </button>
            </section>
            <section className="card" aria-label="Delivery details">
              <button type="button" className="row-btn" onClick={() => setAddrOpen(true)} {...al(`Delivery at ${c.address.label}: ${c.address.text}. Change address`)}>
                <Icon name={c.address.icon === "work" ? "work" : "home"} size={20} />
                <span>
                  <b>Delivery at {c.address.label}</b>
                  <small>{c.address.text}</small>
                </span>
                <Icon name="chevronRight" size={18} />
              </button>
              <div className="when">
                <Icon name="clock" size={20} />
                <div className="when-body">
                  <b>Delivery time</b>
                  <div className="seg" role="radiogroup" aria-label="Delivery time">
                    <label className={mode === "now" ? "on" : ""}>
                      <input
                        type="radio"
                        name="when"
                        checked={mode === "now"}
                        onChange={() => {
                          setMode("now");
                          schedule("");
                        }}
                      />
                      Now · {c.eta_label}
                    </label>
                    <label className={mode === "later" ? "on" : ""}>
                      <input type="radio" name="when" checked={mode === "later"} onChange={() => setMode("later")} />
                      Schedule for later
                    </label>
                  </div>
                  {mode === "later" && (
                    <select className="field" value={c.schedule_for || ""} onChange={(e) => schedule(e.target.value)} aria-label="Delivery slot">
                      <option value="">Select a delivery slot</option>
                      {c.slots.map((sl: any) => (
                        <option key={sl.value} value={sl.value}>
                          {sl.label}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              </div>
              <button type="button" className="row-btn" onClick={() => setNoteOpen(!noteOpen)} aria-expanded={noteOpen}>
                <Icon name="note" size={20} />
                <span>
                  <b>Delivery instructions</b>
                  <small>{c.instructions || "Add instructions for your delivery partner"}</small>
                </span>
                <Icon name={noteOpen ? "chevronDown" : "chevronRight"} size={18} />
              </button>
              {noteOpen && (
                <form
                  className="note-form"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    await api.post("/api/cart/instructions", { text: notes });
                    setNoteOpen(false);
                    toast("Instructions saved", "success");
                    reload();
                  }}
                >
                  <textarea className="field" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. Ring the bell, leave at the door" aria-label="Instructions for delivery partner" />
                  <button type="submit" className="btn btn-outline">
                    Save
                  </button>
                </form>
              )}
              <div className="row-btn static">
                <Icon name="phone" size={20} />
                <span>
                  <b>{s?.user?.name || "Guest"}</b>
                  <small>{s?.user?.phone || ""}</small>
                </span>
              </div>
            </section>
            <section className="card" aria-label="Bill">
              <button type="button" className="row-btn" onClick={() => setBillOpen(!billOpen)} aria-expanded={billOpen}>
                <Icon name="receipt" size={20} />
                <span>
                  <b>Total Bill {c.total_label}</b>
                  <small>Incl. taxes and charges</small>
                </span>
                <Icon name={billOpen ? "chevronDown" : "chevronRight"} size={18} />
              </button>
              {billOpen && (
                <dl className="bill">
                  {c.bill.map((b: any) => (
                    <div key={b.label} className="bill-row">
                      <dt>
                        {b.label}
                        {b.note ? <small> · {b.note}</small> : null}
                      </dt>
                      <dd>{b.value}</dd>
                    </div>
                  ))}
                  <div className="bill-row total">
                    <dt>Grand Total</dt>
                    <dd>{c.total_label}</dd>
                  </div>
                </dl>
              )}
            </section>
            <section className="card policy" aria-label="Cancellation policy">
              <h2 className="card-title">Cancellation policy</h2>
              <p className="muted small">
                You can cancel until the order is picked up for delivery; the full amount is refunded. Orders that are already out for delivery
                cannot be cancelled or refunded.
              </p>
            </section>
          </div>
        </div>
      </div>
      <div className="paybar">
        <div className="container paybar-row">
          {last ? (
            <>
              <Link to="/checkout/payment" className="paybar-method" {...al(`Pay using ${last.title}. Change payment method`)}>
                <small>PAY USING</small>
                <b>
                  {last.title} <Icon name="chevronDown" size={14} />
                </b>
              </Link>
              <button type="button" className="btn btn-primary paybar-btn" disabled={busy || blocked} onClick={() => placeWith(last.id)}>
                <span className="paybar-total">
                  <b>{c.total_label}</b>
                  <small>TOTAL</small>
                </span>
                <span>{busy ? "Placing…" : "Place Order"}</span>
              </button>
            </>
          ) : (
            <button
              type="button"
              className="btn btn-primary paybar-btn wide"
              disabled={blocked}
              onClick={() => (s?.user?.logged_in ? navigate("/checkout/payment") : login())}
            >
              <span className="paybar-total">
                <b>{c.total_label}</b>
                <small>TOTAL</small>
              </span>
              <span>
                Select payment method <Icon name="chevronRight" size={16} />
              </span>
            </button>
          )}
        </div>
      </div>
      {s && <AddressSheet open={addrOpen} onClose={() => setAddrOpen(false)} addresses={c.addresses} current={c.address.key} onPick={async (k) => {
        await api.post("/api/session/address", { key: k });
        setAddrOpen(false);
        refreshAll();
      }} title="Select delivery address" />}
      <Coupons open={couponsOpen} onClose={() => setCouponsOpen(false)} />
      <PriceChanged notice={notice} busy={busy} onClose={() => setNotice(null)} onPay={() => notice && placeWith(notice.method, notice.after.total)} />
    </div>
  );
}

export function CheckoutPayment() {
  const { data: c, error, reload } = useApi<any>("/api/cart?view=1");
  const [notice, setNotice] = useState<PriceNotice | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (error) return <ErrorState message={error.message} />;
  if (!c) return <Spinner />;
  if (c.empty) {
    navigate("/cart", { replace: true });
    return null;
  }
  // `shown`: the total on screen. If prices changed since the page loaded, the server refuses before charging
  // (PRICE_CHANGED) and the "Prices have changed" dialog shows the new bill; paying again is a fresh attempt.
  const pay = async (method: string, shown: number) => {
    let res;
    try {
      res = await api.post("/api/checkout", { method, expected_total: shown });
    } catch (e) {
      const x = e as ApiError;
      reload();
      if (x.code === "PRICE_CHANGED") {
        setNotice({ before: notice?.after || c, after: x.data, method });
        return;
      }
      throw e;
    }
    setNotice(null);
    refreshAll();
    if (res.status === "paid") navigate(`/order/${res.order_id}?placed=1`, { replace: true });
    else navigate(`/payment/${res.payment_id}`, { replace: true });
  };
  return (
    <div className="container page-pad paypage">
      <div className="cart-head">
        <Link to="/cart" className="back" {...al("Back to cart")}>
          <Icon name="arrowLeft" size={22} />
        </Link>
        <div>
          <h1>Payment options</h1>
          <p className="muted small">
            {c.count} item{c.count > 1 ? "s" : ""} · Total {c.total_label}
          </p>
        </div>
      </div>
      {err && <Alert>{err}</Alert>}
      <PaymentOptions
        amountLabel={c.total_label}
        payee={c.restaurant.name}
        methods={c.methods}
        initial={c.last_method}
        summary={
          <div className="pay-summary">
            <Img src={c.restaurant.image} alt="" className="pay-thumb" />
            <span>
              <b>{c.restaurant.name}</b>
              <small>
                Delivery to {c.address.label} · {c.schedule_label ? `Scheduled for ${c.schedule_label}` : c.eta_label}
              </small>
            </span>
          </div>
        }
        onPay={async (method) => {
          setErr(null);
          await pay(method, c.total);
        }}
      />
      <PriceChanged
        notice={notice}
        busy={busy}
        onClose={() => setNotice(null)}
        onPay={async () => {
          if (!notice) return;
          setBusy(true);
          try {
            await pay(notice.method, notice.after.total);
          } catch (e) {
            setNotice(null);
            setErr((e as ApiError).message);
          } finally {
            setBusy(false);
          }
        }}
      />
    </div>
  );
}

import React, { useEffect, useState } from "react";
import { api, ApiError } from "../shared/api";
import { al, config, refreshAll, useApi } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { Link, useLocation } from "../shared/router";
import { Alert, ErrorState, Img, Modal, Spinner, useOnce, useToast } from "../shared/ui";

function MiniMap({ progress, label }: { progress: number; label: string }) {
  const x = 70 + progress * 560;
  const y = 170 - progress * 120;
  return (
    <div className="gmap" role="img" aria-label={label}>
      <svg viewBox="0 0 700 220" preserveAspectRatio="xMidYMid meet">
        <rect width="700" height="220" fill="#eaf3ea" />
        {[40, 110, 175].map((yy) => (
          <rect key={yy} x="0" y={yy} width="700" height="12" fill="#fff" />
        ))}
        {[120, 260, 400, 540].map((v) => (
          <rect key={v} x={v} y="0" width="12" height="220" fill="#fff" />
        ))}
        <rect x="290" y="130" width="90" height="34" rx="6" fill="#d3ead3" />
        <path d="M70 170 L 350 110 L 630 50" stroke="#0c831f" strokeWidth="4" fill="none" strokeDasharray="3 9" strokeLinecap="round" />
        <circle cx="70" cy="170" r="14" fill="#f8cb46" />
        <circle cx="630" cy="50" r="14" fill="#1f1f1f" />
        {progress > 0 && progress < 1 && <circle cx={x} cy={y} r="11" fill="#0c831f" stroke="#fff" strokeWidth="3" />}
      </svg>
    </div>
  );
}

export function GOrder({ id }: { id: string }) {
  const { data: o, error, reload, setData } = useApi<any>(`/api/orders/${id}`, { live: true, interval: 5000 });
  const loc = useLocation();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [hidden, setHidden] = useState<string | null>(null);
  const [notify, closeNotify] = useOnce("blinkly:notify");
  useEffect(() => {
    document.title = o ? `${o.headline} | blinkly` : "Track your order | blinkly";
  }, [o?.headline]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!o) return <Spinner />;
  const act = async (path: string, body: any) => {
    setBusy(true);
    setErr(null);
    try {
      const res = await api.post(path, body);
      setData(res.order);
      toast(res.message, "success");
      refreshAll();
    } catch (e) {
      setErr((e as ApiError).message);
      reload();
    } finally {
      setBusy(false);
      setConfirm(false);
    }
  };
  const offer = o.offers.find((x: any) => x.product_id !== hidden) || null;
  const progress = { placed: 0.05, packing: 0.2, substitution_pending: 0.2, out_for_delivery: 0.6, delivered: 1 }[o.status as string] ?? 0;
  return (
    <div className="gorder">
      {loc.search.get("placed") === "1" && o.active && (
        <div className="placed-banner" role="status">
          <Icon name="check" size={18} /> Order placed! We're getting it ready.
        </div>
      )}
      {err && <Alert>{err}</Alert>}
      <section className={`ghero st-${o.status}`} aria-label="Order status">
        <small>Order #{o.number}</small>
        <h1>{o.headline}</h1>
        <p>{o.detail}</p>
        {o.active && o.status !== "substitution_pending" && (
          <div className="ghero-eta">
            Arriving in <b>{o.eta_minutes} minutes</b>
          </div>
        )}
      </section>
      {o.active && <MiniMap progress={progress} label={`Map: store to ${o.address}`} />}
      {o.offers.length > 0 && (
        <section className="gcard warn-card" aria-label="Out of stock items">
          <h2 className="gcard-t">
            <Icon name="info" size={18} /> {o.offers.length} item{o.offers.length > 1 ? "s are" : " is"} out of stock
          </h2>
          <p className="muted small">Choose a replacement or get a refund. Unanswered items are removed and refunded after the deadline.</p>
          <button type="button" className="btn gbtn" onClick={() => setHidden(null)}>
            Review items
          </button>
        </section>
      )}
      <section className="gcard" aria-label="Order progress">
        <ol className="gtimeline">
          {o.steps.map((s: any) => (
            <li key={s.label} className={`${s.done ? "done" : ""} ${s.current ? "cur" : ""}`}>
              <span className="tl-dot" aria-hidden="true">
                {s.done && <Icon name="check" size={12} />}
              </span>
              <span className="tl-label">{s.label}</span>
              {s.time && <span className="tl-time">{s.time}</span>}
            </li>
          ))}
        </ol>
        <p className="muted small">
          {o.slot} · Delivering to {o.address}
        </p>
      </section>
      {o.rider && (
        <section className="gcard grider" aria-label="Delivery partner">
          <span className="grider-ico" aria-hidden="true">
            <Icon name="bike" size={22} />
          </span>
          <span>
            <b>{o.rider.name}</b>
            <small>Your delivery partner · {o.rider.rating} ★</small>
          </span>
        </section>
      )}
      <section className="gcard" aria-label="Order summary">
        <h2 className="gcard-t">
          {o.count} item{o.count > 1 ? "s" : ""} in this order
        </h2>
        <ul className="gitems">
          {o.items.map((i: any, k: number) => (
            <li key={k} className={`gitem ${i.removed ? "oos" : ""}`}>
              <Img src={i.image} alt="" className="gitem-img sm" />
              <div className="gitem-info">
                <span className="gitem-n">
                  {i.qty} x {i.name}
                </span>
                {i.note && <small className={i.removed ? "gitem-oos" : ""}>{i.note}</small>}
              </div>
              <b>{i.line_label}</b>
            </li>
          ))}
        </ul>
        <dl className="gbill">
          {o.payments.map((p: any) => (
            <div key={p.label} className="gbill-r">
              <dt>{p.label}</dt>
              <dd>{p.value}</dd>
            </div>
          ))}
        </dl>
        <p className="muted small">
          Paid via {o.paid_with} · Placed {o.placed_label}
        </p>
      </section>
      <section className="gcard" aria-label="Need help?">
        <h2 className="gcard-t">Need help?</h2>
        {o.cancellable ? (
          <button type="button" className="btn gbtn-o" onClick={() => setConfirm(true)}>
            Cancel order
          </button>
        ) : (
          <p className="muted small">{o.active ? "This order is already being packed or delivered, so it can't be cancelled." : "This order is closed."}</p>
        )}
      </section>
      <Modal open={!!offer} onClose={() => setHidden(offer?.product_id)} label={offer ? `${offer.item} is out of stock` : "Out of stock"} variant="sheet" className="gsub">
        {offer && (
          <>
            <h2 className="modal-title">{offer.item} is out of stock</h2>
            <p className="modal-text">
              We can send a replacement instead. Reply by {offer.deadline}, or the item will be removed and refunded.
            </p>
            <div className="gsub-cmp">
              <Img src={offer.image} alt="" className="gsub-img" />
              <div>
                <small>Suggested replacement</small>
                <b>{offer.substitute}</b>
                <span>
                  {offer.substitute_price} each (was {offer.price}) · Qty {offer.qty}
                </span>
                {offer.extra && <span className="gsub-extra">You pay {offer.extra} more</span>}
                {offer.diet_note && <span className="gsub-diet">Note: {offer.diet_note}</span>}
              </div>
            </div>
            <div className="modal-actions col">
              <button type="button" className="btn gbtn btn-block" disabled={busy} onClick={() => act(`/api/orders/${o.id}/substitution`, { product_id: offer.product_id, accept: true })}>
                Accept replacement
              </button>
              <button type="button" className="btn btn-ghost btn-block" disabled={busy} onClick={() => act(`/api/orders/${o.id}/substitution`, { product_id: offer.product_id, accept: false })}>
                Remove item and refund
              </button>
            </div>
          </>
        )}
      </Modal>
      <Modal open={confirm} onClose={() => setConfirm(false)} label="Cancel order?" variant="center">
        <h2 className="modal-title">Cancel this order?</h2>
        <p className="modal-text">You'll get a full refund of {o.total_label}.</p>
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setConfirm(false)}>
            Don't cancel
          </button>
          <button type="button" className="btn gbtn" disabled={busy} onClick={() => act(`/api/orders/${o.id}/cancel`, {})}>
            Yes, cancel
          </button>
        </div>
      </Modal>
      <Modal open={config.popups && notify && o.active && o.offers.length === 0} onClose={closeNotify} label="Turn on notifications" variant="center">
        <h2 className="modal-title center">Track your order live</h2>
        <p className="modal-text center">Allow notifications to know when your order is packed and on the way.</p>
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={closeNotify}>
            Not now
          </button>
          <button type="button" className="btn gbtn" onClick={closeNotify}>
            Allow
          </button>
        </div>
      </Modal>
    </div>
  );
}

export function GOrders() {
  const { data, error, reload } = useApi<any>("/api/orders", { live: true });
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <Spinner />;
  return (
    <div className="gorders">
      <h1 className="gco-t">My Orders</h1>
      {data.orders.length === 0 ? (
        <div className="empty">
          <h2>No orders yet</h2>
          <Link to="/" className="btn gbtn">
            Start Shopping
          </Link>
        </div>
      ) : (
        <ul className="olist">
          {data.orders.map((o: any) => (
            <li key={o.id}>
              <Link to={`/order/${o.id}`} className="gocard">
                <span className="gocard-top">
                  <b>{o.headline}</b>
                  <span>{o.total_label}</span>
                </span>
                <small>
                  {o.count} item{o.count > 1 ? "s" : ""} · Placed {o.placed_label}
                </small>
                <span className="gocard-thumbs" aria-hidden="true">
                  {o.items.slice(0, 5).map((i: any, k: number) => (
                    <Img key={k} src={i.image} alt="" className="gthumb" />
                  ))}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

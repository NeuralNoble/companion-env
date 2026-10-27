import React, { useEffect, useState } from "react";
import { api, ApiError } from "../shared/api";
import { al, config, refreshAll, useApi } from "../shared/hooks";
import { DietMark, Icon } from "../shared/icons";
import { Link, useLocation } from "../shared/router";
import { Alert, ErrorState, Modal, Spinner, useOnce, useToast } from "../shared/ui";
import { PRIORITY, usePopupTurn } from "./popups";

/** Illustrated live map: streets, the restaurant, home and the rider somewhere on the route. */
export function TrackMap({ progress, label }: { progress: number; label: string }) {
  const path = "M80 210 C 180 210, 220 140, 330 140 S 520 70, 620 60";
  const pts = [
    [80, 210],
    [200, 180],
    [330, 140],
    [480, 95],
    [620, 60],
  ];
  const i = Math.max(0, Math.min(pts.length - 1, Math.round(progress * (pts.length - 1))));
  return (
    <div className="map" role="img" aria-label={label}>
      <svg viewBox="0 0 700 260" preserveAspectRatio="xMidYMid meet">
        <rect width="700" height="260" fill="#eef1f4" />
        {[30, 100, 170, 235].map((y) => (
          <rect key={"h" + y} x="0" y={y} width="700" height="14" fill="#fff" />
        ))}
        {[60, 170, 290, 410, 530, 640].map((x) => (
          <rect key={"v" + x} x={x} y="0" width="14" height="260" fill="#fff" />
        ))}
        <rect x="200" y="40" width="70" height="44" rx="6" fill="#d9eed9" />
        <rect x="440" y="180" width="80" height="40" rx="6" fill="#d9eed9" />
        <path d={path} stroke="#1c1c1c" strokeWidth="4" fill="none" strokeDasharray="2 9" strokeLinecap="round" />
        <g transform="translate(80 210)">
          <circle r="16" fill="#e23744" />
          <text y="5" textAnchor="middle" fontSize="15" fill="#fff" fontWeight="700">
            R
          </text>
        </g>
        <g transform="translate(620 60)">
          <circle r="16" fill="#1c1c1c" />
          <text y="5" textAnchor="middle" fontSize="15" fill="#fff" fontWeight="700">
            H
          </text>
        </g>
        {progress > 0 && progress < 1 && (
          <g transform={`translate(${pts[i][0]} ${pts[i][1] - 22})`}>
            <circle r="15" fill="#fff" stroke="#24963f" strokeWidth="3" />
            <path d="M-8 4h6l3-7h5M-6 4a3 3 0 1 0 0 .1M7 4a3 3 0 1 0 0 .1" stroke="#24963f" strokeWidth="2" fill="none" />
          </g>
        )}
      </svg>
    </div>
  );
}

function NotifyPrompt() {
  const [open, close] = useOnce("zomito:notify");
  const turn = usePopupTurn("notify", PRIORITY.notify, open && config.popups); // waits behind an item decision
  return (
    <Modal open={turn} onClose={close} label="Turn on notifications" variant="center">
      <div className="soldout-art" aria-hidden="true">
        <Icon name="bell" size={28} />
      </div>
      <h2 className="modal-title center">Get live updates on your order</h2>
      <p className="modal-text center">zomito would like to send you notifications about your order status, delivery partner and offers.</p>
      <div className="modal-actions">
        <button type="button" className="btn btn-ghost" onClick={close}>
          Not now
        </button>
        <button type="button" className="btn btn-primary" onClick={close}>
          Allow
        </button>
      </div>
    </Modal>
  );
}

export function Order({ id }: { id: string }) {
  const { data: o, error, reload, setData } = useApi<any>(`/api/orders/${id}`, { live: true, interval: 5000 });
  const loc = useLocation();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const [subOpen, setSubOpen] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const subTurn = usePopupTurn("item-unavailable", PRIORITY.decision, !!o?.substitution && subOpen);
  const confirmTurn = usePopupTurn("cancel-order", PRIORITY.confirm, confirm);
  useEffect(() => {
    document.title = o ? `${o.headline} · ${o.restaurant.name} | zomito` : "Track your order | zomito";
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
  const progress = { placed: 0, accepted: 0.1, preparing: 0.25, picked_up: 0.6, delivered: 1 }[o.status as string] ?? 0;
  const placed = loc.search.get("placed") === "1";
  return (
    <div className="track">
      <div className="track-top">
        <div className="container">
          <div className="track-bar">
            <Link to="/orders" className="back" {...al("Back to your orders")}>
              <Icon name="arrowLeft" size={22} />
            </Link>
            <div>
              <b>{o.restaurant.name}</b>
              <small>Order #{o.number}</small>
            </div>
          </div>
        </div>
      </div>
      <div className="container track-wrap">
        {placed && o.active && (
          <div className="placed-banner" role="status">
            <Icon name="check" size={18} /> Order placed successfully
          </div>
        )}
        {err && <Alert>{err}</Alert>}
        <section className={`track-hero st-${o.status}`} aria-label="Order status">
          <h1>{o.headline}</h1>
          <p>{o.detail}</p>
          {o.active && o.status !== "item_unavailable" && (
            <div className="eta">
              {o.scheduled_label && o.status === "placed" ? (
                <>
                  Scheduled for <b>{o.scheduled_label}</b>
                </>
              ) : (
                <>
                  Arriving in <b>{o.eta_minutes} min</b> · by {o.eta_label}
                </>
              )}
            </div>
          )}
        </section>
        {o.active && <TrackMap progress={progress} label={`Map: ${o.restaurant.name} to ${o.address}`} />}
        {o.substitution && (
          <section className="card sub-card" aria-label="Item unavailable">
            <h2 className="card-title">
              <Icon name="info" size={18} /> {o.substitution.item} is unavailable
            </h2>
            <p className="muted small">The restaurant has suggested a replacement. Your order is on hold until you choose.</p>
            <button type="button" className="btn btn-primary" onClick={() => setSubOpen(true)}>
              Review replacement
            </button>
          </section>
        )}
        <section className="card" aria-label="Order progress">
          <ol className="timeline">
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
        </section>
        {o.rider && (
          <section className="card rider" aria-label="Delivery partner">
            <span className="rider-ava" aria-hidden="true">
              <Icon name="bike" size={22} />
            </span>
            <span className="rider-info">
              <b>{o.rider.name}</b>
              <small>
                Your delivery partner · {o.rider.rating} ★ · {o.rider.deliveries.toLocaleString("en-IN")} deliveries
              </small>
              <small>{o.rider.vehicle}</small>
            </span>
          </section>
        )}
        {o.refund_note && <Alert kind="info">{o.refund_note}</Alert>}
        <section className="card" aria-label="Order details">
          <h2 className="card-title">Order details</h2>
          <ul className="oitems">
            {o.items.map((i: any, k: number) => (
              <li key={k}>
                <DietMark diet={i.diet} size={13} />
                <span>
                  {i.qty} x {i.name}
                </span>
                <span>{i.line_label}</span>
              </li>
            ))}
          </ul>
          <div className="bill-row total">
            <span>Paid via {o.paid_with}</span>
            <b>{o.total_label}</b>
          </div>
          <p className="muted small">
            Placed {o.placed_label} · Delivering to {o.address}
          </p>
        </section>
        <section className="card" aria-label="Help">
          <h2 className="card-title">Need help with your order?</h2>
          {o.cancellable ? (
            <button type="button" className="btn btn-outline" onClick={() => setConfirm(true)}>
              Cancel order
            </button>
          ) : (
            <p className="muted small">
              {o.active ? "This order can no longer be cancelled because it is out for delivery." : "This order is complete. For issues, contact the restaurant."}
            </p>
          )}
          <p className="muted small">Restaurant: {o.restaurant.phone}</p>
        </section>
      </div>
      <Modal open={subTurn} onClose={() => setSubOpen(false)} label="Item unavailable" variant="sheet" className="sub-modal">
        {o.substitution && (
          <>
            <h2 className="modal-title">{o.substitution.item} is unavailable</h2>
            <p className="modal-text">The restaurant can send a replacement instead. Choose what you'd like to do.</p>
            <div className="sub-compare">
              <div className="sub-was">
                <small>Ordered</small>
                <b>{o.substitution.item}</b>
                <span>{o.substitution.original_price}</span>
              </div>
              <Icon name="chevronRight" size={20} />
              <div className="sub-new">
                <small>Replacement</small>
                <b>{o.substitution.substitute}</b>
                <span>
                  {o.substitution.substitute_price} · {o.substitution.substitute_diet}
                </span>
              </div>
            </div>
            <div className="modal-actions col">
              <button type="button" className="btn btn-primary btn-block" disabled={busy} onClick={() => act(`/api/orders/${o.id}/substitution`, { accept: true })}>
                Accept {o.substitution.substitute}
              </button>
              <button type="button" className="btn btn-ghost btn-block" disabled={busy} onClick={() => act(`/api/orders/${o.id}/substitution`, { accept: false })}>
                Cancel order and get a refund
              </button>
            </div>
          </>
        )}
      </Modal>
      <Modal open={confirmTurn} onClose={() => setConfirm(false)} label="Cancel order?" variant="center">
        <h2 className="modal-title">Cancel this order?</h2>
        <p className="modal-text">The restaurant may have started preparing your food. You'll get a full refund of {o.total_label} to your original payment method.</p>
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setConfirm(false)}>
            Don't cancel
          </button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => act(`/api/orders/${o.id}/cancel`, {})}>
            Yes, cancel order
          </button>
        </div>
      </Modal>
      {o.active && <NotifyPrompt />}
    </div>
  );
}

export function Orders() {
  const { data, error, reload } = useApi<any>("/api/orders", { live: true });
  useEffect(() => {
    document.title = "Your orders | zomito";
  }, []);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <Spinner />;
  return (
    <div className="container page-pad orders">
      <h1 className="list-title">Your orders</h1>
      {data.orders.length === 0 ? (
        <div className="empty">
          <h2>No orders yet</h2>
          <p>When you place an order, it will show up here.</p>
          <Link to="/" className="btn btn-primary">
            Order food
          </Link>
        </div>
      ) : (
        <ul className="olist">
          {data.orders.map((o: any) => (
            <li key={o.id}>
              <Link to={`/order/${o.id}`} className="ocard">
                <span className="ocard-top">
                  <b>{o.restaurant.name}</b>
                  <span className={`ostatus st-${o.status}`}>{o.headline}</span>
                </span>
                <small>{o.restaurant.locality}</small>
                <span className="ocard-items">{o.items.map((i: any) => `${i.qty} x ${i.name}`).join(", ")}</span>
                <span className="ocard-foot">
                  <span>Ordered {o.placed_label}</span>
                  <b>{o.total_label}</b>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

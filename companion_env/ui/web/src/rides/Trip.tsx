// Live trip (looking for a driver, driver on the way with PIN, on trip, receipt with tip and rating, cancel with a
// reason and fee warning), the trip history and the "waiting for approval on your phone" payment page.
import React, { useEffect, useState } from "react";
import { api, ApiError, qs, setStorage, storage } from "../shared/api";
import { config, refreshAll, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { Link, navigate } from "../shared/router";
import { Alert, ErrorState, Modal, Spinner, useToast } from "../shared/ui";
import { MobileBar, useSession } from "./App";
import { RideMap } from "./Map";
import { MethodIcon, MethodList } from "./Ride";

function Plate({ text }: { text: string }) {
  return (
    <span className="rplate">
      <span className="sr">Number plate </span>
      {text}
    </span>
  );
}

function DriverCard({ t }: { t: any }) {
  const d = t.driver;
  return (
    <section className="rdriver" aria-label="Your driver">
      <div className="rdriver-art" aria-hidden="true">
        <img src={t.vehicle.image} alt="" className="rdriver-img" />
        <div className="rdriver-ph">
          <span>{d.initials}</span>
        </div>
      </div>
      <div className="rdriver-t">
        <Plate text={d.plate} />
        <span className="rdriver-car">
          {d.car}
          {d.colour ? ` · ${d.colour}` : ""}
        </span>
        <span className="rdriver-name">
          <b>{d.name}</b>
          <span className="rrating">
            <Icon name="starFill" size={12} />
            <span className="sr">Rated </span>
            {d.rating}
          </span>
        </span>
        <small className="rdriver-trips">{d.trips}</small>
      </div>
    </section>
  );
}

function Pin({ pin }: { pin: string }) {
  return (
    <div className="rpin" role="group" aria-label={`Ride PIN ${pin}. Share it with your driver to start the trip`}>
      <span className="rpin-l" aria-hidden="true">Share PIN with driver</span>
      <span className="rpin-digits" aria-hidden="true">
        {pin.split("").map((c, i) => (
          <b key={i}>{c}</b>
        ))}
      </span>
    </div>
  );
}

function Route({ t }: { t: any }) {
  return (
    <ul className="rroute" aria-label="Route">
      <li>
        <span className="rdot" aria-hidden="true" />
        <span>
          <b>{t.pickup.title}</b>
          <small>{t.pickup.address}</small>
        </span>
      </li>
      <li>
        <span className="rsq" aria-hidden="true" />
        <span>
          <b>{t.drop.title}</b>
          <small>{t.drop.address}</small>
        </span>
      </li>
    </ul>
  );
}

function CancelSheet({ t, open, onClose, onDone }: { t: any; open: boolean; onClose: () => void; onDone: (r: any) => void }) {
  const [reason, setReason] = useState<string | null>(null);
  const [method, setMethod] = useState<string | null>(t.method || "upi");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) setErr(null);
  }, [open]);
  const go = async () => {
    setBusy(true);
    setErr(null);
    try {
      onDone(await api.post(`/api/trips/${t.id}/cancel`, { reason, method: t.cancel_fee ? method : undefined }));
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={open} onClose={onClose} label="Cancel your ride?" variant="sheet" className="rcancel">
      <h2 className="modal-title">Why do you want to cancel?</h2>
      {err && <Alert>{err}</Alert>}
      {t.cancel_fee ? (
        <Alert kind="warn">{t.cancel_note}</Alert>
      ) : (
        <p className="rfree">
          <Icon name="check" size={16} /> {t.cancel_note}
        </p>
      )}
      <div role="radiogroup" aria-label="Reason for cancelling" className="rreasons">
        {t.cancel_reasons.map((r: string) => (
          <label key={r} className={`rreason ${reason === r ? "on" : ""}`}>
            <input type="radio" name="reason" value={r} checked={reason === r} onChange={() => setReason(r)} aria-label={r} />
            <span aria-hidden="true">{r}</span>
          </label>
        ))}
      </div>
      {t.cancel_fee ? (
        <>
          <h3 className="rsub-h">Pay the {t.cancel_fee_label} cancellation fee with</h3>
          <MethodList methods={t.methods} sel={method} onSel={setMethod} name="feemethod" />
        </>
      ) : null}
      <div className="modal-actions">
        <button type="button" className="btn btn-ghost" onClick={onClose}>
          Don't cancel
        </button>
        <button type="button" className="btn rbtn-danger" disabled={!reason || busy} onClick={go}>
          {busy ? "Cancelling…" : t.cancel_fee ? `Cancel ride and pay ${t.cancel_fee_label}` : "Cancel ride"}
        </button>
      </div>
    </Modal>
  );
}

function DriverCancelled({ t, onCancel }: { t: any; onCancel: () => void }) {
  const key = `ubar:dc:${t.id}:${t.cancel_count}`;
  const [open, setOpen] = useState(() => config.popups && t.driver_cancelled && !storage(key));
  useEffect(() => {
    if (t.driver_cancelled && !storage(key) && config.popups) setOpen(true);
  }, [t.driver_cancelled, t.cancel_count]);
  const close = () => {
    setStorage(key, "1");
    setOpen(false);
  };
  return (
    <Modal open={open} onClose={close} label="Your driver cancelled" variant="center" className="rdc">
      <div className="rdc-ico" aria-hidden="true">
        <Icon name="close" size={26} />
      </div>
      <h2 className="modal-title center">Your driver cancelled</h2>
      <p className="modal-text center">Sorry about that. We're finding you another driver nearby - you won't be charged anything extra.</p>
      <div className="modal-actions rcol">
        <button type="button" className="btn rbtn btn-lg" onClick={close}>
          Keep searching
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => {
            close();
            onCancel();
          }}
        >
          Cancel ride
        </button>
      </div>
    </Modal>
  );
}

function Receipt({ t }: { t: any }) {
  const toast = useToast();
  const [tip, setTip] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const rc = t.receipt;
  const addTip = async () => {
    if (!tip) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post<any>(`/api/trips/${t.id}/tip`, { amount: tip, method: t.method || "upi" });
      if (r.status === "waiting") navigate(`/payment/${r.payment_id}`);
      else {
        toast(`Thanks! Your tip goes to ${t.driver.first}.`, "success");
        refreshAll();
      }
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  const rate = async (n: number) => {
    await api.post(`/api/trips/${t.id}/rate`, { stars: n });
    toast("Thanks for rating your trip", "success");
    refreshAll();
  };
  return (
    <>
      <section className="rcard rreceipt" aria-label="Receipt">
        <div className="rreceipt-top">
          <div>
            <h2>Receipt</h2>
            <small>
              {t.number} · {rc.ended}
            </small>
          </div>
          <b className="rreceipt-total">{rc.total_label}</b>
        </div>
        <dl className="rfare-rows">
          {rc.rows.map((r: any) => (
            <div key={r.label}>
              <dt>{r.label}</dt>
              <dd>{r.value}</dd>
            </div>
          ))}
          <div className="rfare-sum">
            <dt>Total paid</dt>
            <dd>{rc.total_label}</dd>
          </div>
        </dl>
        <p className="rreceipt-meta">
          {t.vehicle.label} with {t.driver.name} ({t.driver.plate}) · {rc.distance} · {rc.duration} · Paid with {t.paid_with}
          {t.tip_label ? ` · Tip ${t.tip_label}` : ""}
        </p>
      </section>
      <section className="rcard rrate" aria-label="Rate your trip">
        <h2 className="rcard-t">How was your trip with {t.driver.first}?</h2>
        <div className="rstars" role="group" aria-label="Rating">
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} type="button" className={`rstar ${t.rating && n <= t.rating ? "on" : ""}`} onClick={() => rate(n)} aria-pressed={t.rating === n} aria-label={`${n} star${n > 1 ? "s" : ""}`}>
              <Icon name="starFill" size={30} />
            </button>
          ))}
        </div>
        {t.rating ? <p className="rnote center">You rated this trip {t.rating} star{t.rating > 1 ? "s" : ""}.</p> : null}
        {t.tip_label ? (
          <p className="rtipped">
            <Icon name="check" size={16} /> You tipped {t.tip_label}. {t.driver.first} gets 100% of it.
          </p>
        ) : (
          <>
            <h3 className="rsub-h">Add a tip for {t.driver.first}</h3>
            {err && <Alert>{err}</Alert>}
            <div role="radiogroup" aria-label="Tip amount" className="rtips">
              {t.tips.map((x: any) => (
                <label key={x.amount} className={`rtip ${tip === x.amount ? "on" : ""}`}>
                  <input type="radio" name="tip" value={x.amount} checked={tip === x.amount} onChange={() => setTip(x.amount)} aria-label={`Tip ${x.label}`} />
                  <span aria-hidden="true">{x.label}</span>
                </label>
              ))}
            </div>
            <button type="button" className="btn rbtn btn-block" disabled={!tip || busy} onClick={addTip}>
              {tip ? `Pay tip of ₹${tip}` : "Choose a tip amount"}
            </button>
            <p className="rnote">Tips are optional and are paid with {t.paid_with}. Your driver gets 100% of the tip.</p>
          </>
        )}
      </section>
    </>
  );
}

export function Trip({ id }: { id: string }) {
  const { data: t, error, reload } = useApi<any>(`/api/trips/${id}`, { live: true });
  const desktop = useMediaQuery("(min-width: 900px)");
  const toast = useToast();
  const [cancelOpen, setCancelOpen] = useState(false);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!t) return <Spinner label="Loading your trip" />;
  const st = t.status;
  const map = (
    <RideMap
      data={t.map}
      pickup={{ ...t.pickup, title: t.pickup.short }}
      drop={{ ...t.drop, title: t.drop.short }}
      car={t.driver && t.progress ? { x: t.driver.x, y: t.driver.y, h: 0 } : null}
      carFrom={t.driver && t.progress ? { x: t.driver.x, y: t.driver.y } : null}
      progress={t.progress}
      searching={st === "searching"}
      showCars={st === "searching" || st === "scheduled"}
      label={`Map: ${t.pickup.short} to ${t.drop.short}`}
      padBottom={desktop ? 0 : 0.06}
      className={desktop ? "rmap-d" : ""}
    />
  );
  const panel = (
    <>
      <section className="rstatus" aria-label="Trip status">
        {st === "searching" && <div className="rprogress" aria-hidden="true"><span /></div>}
        <h1>{t.headline}</h1>
        <p className="rstatus-d">{t.detail}</p>
        {t.driver_cancelled && (
          <div className="rinfo" role="status">
            <Icon name="info" size={16} /> Your previous driver cancelled. We're finding you another one.
          </div>
        )}
      </section>
      {t.pin && t.driver && st !== "on_trip" && <Pin pin={t.pin} />}
      {t.driver && st !== "completed" && <DriverCard t={t} />}
      {st === "completed" && t.receipt && <Receipt t={t} />}
      <section className="rcard rtripinfo" aria-label="Trip details">
        <div className="rtripinfo-veh">
          <img src={t.vehicle.image} alt="" />
          <span>
            <b>{t.vehicle.label}</b>
            <small>
              {t.scheduled_label ? `Pickup ${t.scheduled_label}` : `Booked ${t.booked_label}`} · {t.number}
            </small>
          </span>
          <b className="rtripinfo-fare">{t.fare_label}</b>
        </div>
        <Route t={t} />
        <p className="rtripinfo-pay">
          <span className="rpayrow-ico" aria-hidden="true">
            <MethodIcon m={t.method ? t.methods.find((x: any) => x.id === t.method) || { icon: t.method === "upi" ? "upi" : t.method } : null} />
          </span>
          <span>
            {st === "cancelled" ? "Refunded to" : "Paid with"} {t.paid_with}
          </span>
        </p>
      </section>
      {t.cancellable && (
        <section className="rcancel-box" aria-label="Cancel ride">
          <p className="rnote">{t.cancel_note}</p>
          <button type="button" className="btn btn-ghost btn-block rcancel-btn" onClick={() => setCancelOpen(true)}>
            Cancel ride
          </button>
        </section>
      )}
      {st === "on_trip" && <p className="rnote center">Trip in progress. Rides can't be cancelled once the trip has started.</p>}
      {(st === "completed" || st === "cancelled") && (
        <div className="rafter">
          <Link to={`/ride${qs({ pickup: t.pickup.id, drop: t.drop.id })}`} className="btn rbtn">
            {st === "cancelled" ? "Book again" : "Book a return trip"}
          </Link>
          <Link to="/trips" className="btn btn-ghost">
            Your trips
          </Link>
        </div>
      )}
      {t.cancellable && (
        <CancelSheet
          t={t}
          open={cancelOpen}
          onClose={() => setCancelOpen(false)}
          onDone={(r) => {
            setCancelOpen(false);
            if (r.status === "waiting") navigate(`/payment/${r.payment_id}`);
            else {
              toast("Ride cancelled", "success");
              reload();
              refreshAll();
            }
          }}
        />
      )}
      {st === "searching" && <DriverCancelled t={t} onCancel={() => setCancelOpen(true)} />}
    </>
  );
  if (desktop)
    return (
      <div className="rtrip-d">
        <div className="rtrip-l">{panel}</div>
        <div className="rtrip-r">{map}</div>
      </div>
    );
  return (
    <div className="rtrip-m">
      <div className="rtrip-map">
        {map}
        <MobileBar transparent />
      </div>
      <div className="rsheet rsheet-trip">
        <span className="rgrab" aria-hidden="true" />
        {panel}
      </div>
    </div>
  );
}

export function Trips() {
  const { data, error, reload } = useApi<any>("/api/trips", { live: true });
  const desktop = useMediaQuery("(min-width: 900px)");
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <Spinner label="Loading your trips" />;
  const up = data.trips.filter((x: any) => x.live);
  const past = data.trips.filter((x: any) => !x.live);
  const row = (x: any) => (
    <li key={x.id}>
      <Link to={`/trip/${x.id}`} className="rtriprow" aria-label={`${x.vehicle} to ${x.drop} from ${x.pickup}, ${x.when}, ${x.fare_label}, ${x.badge}`}>
        <img src={x.image} alt="" />
        <span className="rtriprow-t">
          <b>{x.drop}</b>
          <small>
            {x.when} · From {x.pickup}
          </small>
          <small>
            {x.vehicle} · {x.fare_label}
            {x.refund ? " · Refunded" : ""}
          </small>
        </span>
        <span className={`rbadge rbadge-${x.badge.toLowerCase()}`}>{x.badge}</span>
      </Link>
    </li>
  );
  return (
    <div className={desktop ? "rtrips rtrips-d" : "rtrips"}>
      {!desktop && <MobileBar title="Your trips" />}
      {desktop && <h1 className="rpage-t">Your trips</h1>}
      {!data.trips.length && (
        <div className="rempty">
          <img src="/img/rides/mini.svg" alt="" />
          <h2>No trips yet</h2>
          <p>When you take a ride, it shows up here.</p>
          <Link to="/" className="btn rbtn">
            Book a ride
          </Link>
        </div>
      )}
      {up.length > 0 && (
        <section aria-label="Upcoming">
          <h2 className="rsec-t">Upcoming</h2>
          <ul className="rtriplist">{up.map(row)}</ul>
        </section>
      )}
      {past.length > 0 && (
        <section aria-label="Past">
          <h2 className="rsec-t">Past</h2>
          <ul className="rtriplist">{past.map(row)}</ul>
        </section>
      )}
    </div>
  );
}

const COPY: Record<string, { what: string; ok: string; next: string }> = {
  book: { what: "to confirm your ride", ok: "Booking your ride", next: "Your ride wasn't booked." },
  cancel: { what: "to pay the cancellation fee", ok: "Cancelling your ride", next: "Your ride is still active." },
  tip: { what: "to pay your tip", ok: "Adding your tip", next: "No tip was paid." },
};

/** /payment/:id — "Waiting for approval on your phone", then success / declined / failed. */
export function PaymentWait({ id }: { id: string }) {
  const { brand } = useSession();
  const { data, error } = useApi<any>(`/api/payments/${id}`, { live: true, interval: 2500 });
  const [confirmCancel, setConfirmCancel] = useState(false);
  useEffect(() => {
    if (data?.status === "paid" && data.result?.url) {
      const t = window.setTimeout(() => navigate(data.result.url, { replace: true }), 0);
      return () => window.clearTimeout(t);
    }
  }, [data?.status]);
  if (error) return <Alert>{error.message}</Alert>;
  if (!data) return <Spinner />;
  const c = COPY[data.kind] || COPY.book;
  return (
    <div className="paystat rpaystat">
      {data.status === "waiting" && (
        <>
          <div className="paystat-phone" aria-hidden="true">
            <div className="paystat-screen">
              <div className="paystat-bubble">₹</div>
            </div>
          </div>
          <h1>Waiting for approval on your phone</h1>
          <p className="paystat-amount">{data.amount_label}</p>
          <p>
            We've sent a UPI payment request to your phone {c.what}. Open your UPI app and approve it with your UPI PIN.
          </p>
          <div className="paystat-pulse" role="status">
            <span className="dot" /> Request sent at {data.requested_at} · checking for approval
          </div>
          <ol className="paystat-steps">
            <li>Open the UPI app on your phone</li>
            <li>Check the pending request from {brand}</li>
            <li>Approve with your UPI PIN</li>
          </ol>
          <button type="button" className="btn btn-ghost" onClick={() => setConfirmCancel(true)}>
            Cancel payment
          </button>
        </>
      )}
      {data.status === "paid" && (
        <>
          <div className="paystat-ok" aria-hidden="true">
            <Icon name="check" size={40} />
          </div>
          <h1>Payment successful</h1>
          <p>
            {data.amount_label} paid to {data.payee}.
          </p>
          <Spinner label={c.ok} />
        </>
      )}
      {(data.status === "declined" || data.status === "failed" || data.status === "cancelled") && (
        <>
          <div className="paystat-bad" aria-hidden="true">
            <Icon name="close" size={36} />
          </div>
          <h1>{data.status === "declined" ? "Payment declined on your phone" : data.status === "cancelled" ? "Payment cancelled" : "Payment failed"}</h1>
          <p role="alert">
            {data.status === "declined"
              ? `The UPI request for ${data.amount_label} was declined. ${c.next} You have not been charged.`
              : data.status === "cancelled"
                ? `You cancelled this payment. ${c.next} You have not been charged.`
                : `${data.failure || "The payment could not be completed."}`}
          </p>
          <button type="button" className="btn rbtn" onClick={() => navigate(data.back || "/", { replace: true })}>
            {data.kind === "book" ? "Choose another payment method" : "Back to your trip"}
          </button>
        </>
      )}
      <Modal open={confirmCancel} onClose={() => setConfirmCancel(false)} label="Cancel payment?" variant="center">
        <h2 className="modal-title">Cancel this payment?</h2>
        <p className="modal-text">If you cancel, approving the request on your phone will no longer complete it.</p>
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setConfirmCancel(false)}>
            Keep waiting
          </button>
          <button
            type="button"
            className="btn rbtn"
            onClick={async () => {
              await api.post(`/api/payments/${id}/cancel`);
              setConfirmCancel(false);
              navigate(data.back || "/", { replace: true });
            }}
          >
            Yes, cancel
          </button>
        </div>
      </Modal>
    </div>
  );
}


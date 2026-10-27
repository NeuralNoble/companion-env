// "Choose a ride": vehicle options with fare, ETA and seats; fare breakdown; payment method; surge confirmation;
// "fare updated" when the quote expired; booking goes through the shared payment flow (UPI asks on the phone).
import React, { useEffect, useState } from "react";
import { api, ApiError, qs } from "../shared/api";
import { al, config, refreshAll, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import type { Method } from "../shared/payment";
import { Link, navigate, useLocation } from "../shared/router";
import { Alert, Modal, Spinner, useOnce, useToast } from "../shared/ui";
import { MobileBar, useSession } from "./App";
import { RideMap } from "./Map";
import { ScheduleSheet } from "./Search";

export function MethodIcon({ m }: { m?: Method | null }) {
  if (!m) return <Icon name="wallet" size={20} />;
  return m.icon === "upi" ? <b className="rupi">UPI</b> : <Icon name={m.icon} size={20} />;
}

export function MethodList({ methods, sel, onSel, amount, balance, name = "method" }: { methods: Method[]; sel: string | null; onSel: (id: string) => void; amount?: number; balance?: number; name?: string }) {
  return (
    <div role="radiogroup" aria-label="Payment method" className="rmethods">
      {methods.map((m) => {
        const low = m.id === "wallet" && amount !== undefined && balance !== undefined && balance < amount;
        return (
          <label key={m.id} className={`rmethod ${sel === m.id ? "on" : ""} ${low ? "off" : ""}`}>
            <span className={`rmethod-ico rmethod-${m.icon}`} aria-hidden="true">
              <MethodIcon m={m} />
            </span>
            <span className="rmethod-t" aria-hidden="true">
              <b>{m.title}</b>
              <small>{low ? `${m.subtitle.split(" · ")[0]} · Not enough balance` : m.subtitle}</small>
            </span>
            <input type="radio" name={name} value={m.id} checked={sel === m.id} disabled={low} onChange={() => onSel(m.id)} onClick={() => sel === m.id && onSel(m.id)} aria-label={`${m.group}: ${m.title} (${low ? "Not enough balance" : m.subtitle.split(" · ").join(", ")})`} />
          </label>
        );
      })}
      <label className="rmethod off">
        <span className="rmethod-ico" aria-hidden="true">
          <Icon name="wallet" size={20} />
        </span>
        <span className="rmethod-t" aria-hidden="true">
          <b>Cash</b>
          <small>Not available for rides booked on the web</small>
        </span>
        <input type="radio" name={name} value="cash" disabled aria-label="Cash (not available for rides booked on the web)" />
      </label>
    </div>
  );
}

function PromoPopup() {
  const [open, close] = useOnce("ubar:promo");
  const { brand } = useSession();
  return (
    <Modal open={open} onClose={close} label="Offer for you" variant="center" className="rpromo">
      <div className="rpromo-art" aria-hidden="true">
        <img src="/img/rides/bike.svg" alt="" />
        <span>20% OFF</span>
      </div>
      <h2 className="modal-title">20% off your next 3 Bike rides</h2>
      <p className="modal-text">
        Exclusive to the {brand} app. Download the app and use code <b>ZOOM20</b> at checkout. Not valid on web bookings.
      </p>
      <div className="modal-actions">
        <button type="button" className="btn btn-ghost" onClick={close}>
          Maybe later
        </button>
        <button type="button" className="btn rbtn" onClick={close}>
          Get the app
        </button>
      </div>
    </Modal>
  );
}

export function Ride() {
  const loc = useLocation();
  const { s, login, brand } = useSession();
  const desktop = useMediaQuery("(min-width: 900px)");
  const toast = useToast();
  const pickup = loc.search.get("pickup") || "";
  const drop = loc.search.get("drop") || "";
  const when = loc.search.get("when");
  const path = `/api/quotes${qs({ pickup, drop, when })}`;
  const { data, error, loading, reload } = useApi<any>(path);
  const [sel, setSel] = useState<string | null>(loc.search.get("type"));
  const [method, setMethod] = useState<string | null>(null);
  const [payOpen, setPayOpen] = useState<null | "pick" | "book">(null);
  const [fareFor, setFareFor] = useState<any | null>(null);
  const [surgeOpen, setSurgeOpen] = useState(false);
  const [updated, setUpdated] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sched, setSched] = useState(false);
  useEffect(() => {
    if (data && method === null && data.method) setMethod(data.method);
  }, [data]);

  if (error)
    return (
      <div className={desktop ? "rride-d rride-err" : "rride-m rride-err"}>
        {!desktop && <MobileBar title="Choose a ride" />}
        <div className="rerr">
          <div className="rerr-art" aria-hidden="true">
            <img src="/img/rides/mini.svg" alt="" />
          </div>
          <h1 className="rerr-t">We couldn't show fares for this trip</h1>
          <Alert>{error.message}</Alert>
        </div>
        <div className="rerr-actions">
          {!["INVALID_TIME", "ADDRESS_NOT_FOUND", "AMBIGUOUS_ADDRESS", "SAME_PLACE", "ADDRESS_REQUIRED"].includes(error.code) && (
            <button type="button" className="btn rbtn" onClick={reload}>
              Try again
            </button>
          )}
          {error.code === "INVALID_TIME" && (
            <button type="button" className="btn rbtn" onClick={() => setSched(true)}>
              Change pickup time
            </button>
          )}
          <Link to={`/search${qs({ pickup, drop, when })}`} className="btn btn-ghost">
            Change pickup or drop
          </Link>
        </div>
        <ScheduleSheet open={sched} onClose={() => setSched(false)} when={when} onSet={(w) => navigate(`/ride${qs({ pickup, drop, when: w })}`, { replace: true })} />
      </div>
    );
  if (!data) return <Spinner label="Finding rides" />;
  const opts: any[] = data.options;
  const cur = opts.find((o) => o.type === sel) || null;
  const methods: Method[] = data.methods;
  const m = methods.find((x) => x.id === method) || null;

  const doBook = async (surgeOk = false, methodId = method) => {
    if (!cur) return;
    setErr(null);
    if (!methodId) {
      setPayOpen("book");
      return;
    }
    if (cur.surge > 1 && !surgeOk) {
      setSurgeOpen(true);
      return;
    }
    setBusy(true);
    try {
      const res = await api.post<any>("/api/book", { pickup: data.trip.pickup.id, drop: data.trip.drop.id, when: data.trip.when, ride_type: cur.type, method: methodId });
      refreshAll();
      if (res.status === "paid") {
        navigate(`/trip/${res.ride_id}`);
        toast("Ride booked", "success");
      } else navigate(`/payment/${res.payment_id}`);
    } catch (e) {
      const ex = e as ApiError;
      if (ex.code === "FARE_UPDATED") {
        setUpdated(ex.message);
        reload();
      } else if (ex.code === "LOGIN_REQUIRED") login();
      else {
        setErr(ex.message);
        toast(ex.message, "error");
      }
    } finally {
      setBusy(false);
    }
  };

  const trip = data.trip;
  const tripCard = (
    <section className="rtripbox" aria-label="Trip">
      <span className="rins-line" aria-hidden="true" />
      <Link to={`/search${qs({ pickup, drop, when, focus: "pickup" })}`} className="rtripbox-row" aria-label={`Pickup: ${trip.pickup.title}. Change pickup`}>
        <span className="rdot" aria-hidden="true" />
        <span>{trip.pickup.title}</span>
      </Link>
      <Link to={`/search${qs({ pickup, drop, when, focus: "drop" })}`} className="rtripbox-row" aria-label={`Drop: ${trip.drop.title}. Change drop`}>
        <span className="rsq" aria-hidden="true" />
        <span>{trip.drop.title}</span>
      </Link>
      <div className="rchips">
        <button type="button" className="rchip" onClick={() => setSched(true)} aria-label={`${trip.when_label}. Change pickup time`}>
          <Icon name="clock" size={15} /> {trip.when_label} <Icon name="chevronDown" size={13} />
        </button>
        <span className="rchip rchip-static">{trip.distance_label}</span>
      </div>
    </section>
  );

  const list = (
    <section className="rchoose" aria-label="Choose a ride">
      <h1 className="rchoose-t">Choose a ride</h1>
      {data.surge_note && (
        <div className="rsurge" role="status">
          <Icon name="bolt" size={16} /> {data.surge_note}
        </div>
      )}
      {err && <Alert>{err}</Alert>}
      <div role="radiogroup" aria-label="Ride options" className="ropts">
        {opts.map((o) => (
          <div key={o.type} className={`ropt ${sel === o.type ? "on" : ""}`}>
            <label className="ropt-main">
              <input
                type="radio"
                name="ride"
                value={o.type}
                checked={sel === o.type}
                onChange={() => {
                  setSel(o.type);
                  setErr(null);
                }}
                aria-label={`${o.label} · ${o.seats} seat${o.seats > 1 ? "s" : ""} · ${o.eta_label ? o.eta_label + " · " : ""}${o.fare_label}${o.surge > 1 ? ` · high demand, usually ${o.usual_label}` : ""}`}
              />
              <img src={o.image} alt="" className="ropt-img" />
              <span className="ropt-t" aria-hidden="true">
                <span className="ropt-name">
                  <b>{o.label}</b>
                  <span className="ropt-seats">
                    <Icon name="user" size={12} />
                    {o.seats}
                  </span>
                </span>
                <span className="ropt-eta">{o.eta_label ? `${o.drop_label.replace("Drop ", "")} · ${o.eta_label}` : o.drop_label}</span>
                {sel === o.type && <span className="ropt-tag">{o.tagline}</span>}
              </span>
              <span className="ropt-fare" aria-hidden="true">
                <b>{o.fare_label}</b>
                {o.usual_label && <s aria-label={`usually ${o.usual_label}`}>{o.usual_label}</s>}
                {o.surge > 1 && (
                  <span className="ropt-surge">
                    <Icon name="bolt" size={11} />
                    {o.surge}x
                  </span>
                )}
              </span>
            </label>
            <button type="button" className="ropt-info" onClick={() => setFareFor(o)} {...al(`Fare details for ${o.label}`)}>
              <Icon name="info" size={16} />
            </button>
          </div>
        ))}
      </div>
      <p className="rnote">
        Prices valid until {data.valid_until}.{" "}
        <button type="button" className="rlinkbtn" onClick={() => api.get(`${path}&fresh=1`).then(() => reload())}>
          Refresh prices
        </button>
      </p>
    </section>
  );

  const bar = (
    <div className="rbook">
      <button type="button" className="rpayrow" onClick={() => setPayOpen("pick")} aria-label={m ? `Payment method: ${m.title}. Change` : "Choose payment method"}>
        <span className="rpayrow-ico" aria-hidden="true">
          <MethodIcon m={m} />
        </span>
        <span className="rpayrow-t">{m ? m.title : "Choose payment method"}</span>
        <Icon name="chevronRight" size={16} />
      </button>
      <button type="button" className="btn rbtn btn-lg rbook-btn" disabled={!cur || busy} onClick={() => doBook()}>
        {busy ? "Booking…" : cur ? `Book ${cur.label}` : "Choose a ride"}
      </button>
    </div>
  );

  const dialogs = (
    <>
      <Modal open={!!fareFor} onClose={() => setFareFor(null)} label={fareFor ? `${fareFor.label} fare details` : "Fare details"} variant="sheet" className="rfare">
        {fareFor && (
          <>
            <div className="rfare-head">
              <img src={fareFor.image} alt="" />
              <div>
                <h2 className="modal-title">{fareFor.label}</h2>
                <p className="rfare-sub">{fareFor.tagline}</p>
              </div>
              <b className="rfare-total">{fareFor.fare_label}</b>
            </div>
            <h3 className="rfare-h">Fare breakdown</h3>
            <dl className="rfare-rows">
              {fareFor.breakdown.map((r: any) => (
                <div key={r.label}>
                  <dt>{r.label}</dt>
                  <dd>{r.value}</dd>
                </div>
              ))}
              <div className="rfare-sum">
                <dt>Total estimate</dt>
                <dd>{fareFor.fare_label}</dd>
              </div>
            </dl>
            <ul className="rfare-notes">
              <li>{data.fare_note}</li>
              <li>{data.cancel_note}</li>
              <li>Tolls and parking, if any, are included in the estimate.</li>
            </ul>
            <button type="button" className="btn rbtn btn-block" onClick={() => setFareFor(null)}>
              Got it
            </button>
          </>
        )}
      </Modal>
      <Modal open={!!payOpen} onClose={() => setPayOpen(null)} label="Payment options" variant="sheet" className="rpaysheet">
        <h2 className="modal-title">Payment options</h2>
        {cur && <p className="modal-text">{cur.label} ride · {cur.fare_label}</p>}
        <MethodList
          methods={methods}
          sel={method}
          onSel={(id) => {
            setMethod(id);
            if (payOpen === "pick") setPayOpen(null); // like the real apps: tapping a method picks it and goes back
          }}
          amount={cur?.fare}
          balance={data.wallet.balance}
        />
        <p className="rnote">
          <Icon name="shield" size={14} /> UPI requests are approved in the UPI app on your phone. Saved cards and {brand} Money pay instantly.
        </p>
        {payOpen === "book" && cur && (
          <button
            type="button"
            className="btn rbtn btn-block btn-lg"
            disabled={!method}
            onClick={() => {
              setPayOpen(null);
              doBook(false, method);
            }}
          >
            {`Continue to book ${cur.label}`}
          </button>
        )}
      </Modal>
      <Modal open={surgeOpen} onClose={() => setSurgeOpen(false)} label="Fares are higher due to demand" variant="center" className="rsurgepop">
        <div className="rsurgepop-ico" aria-hidden="true">
          <Icon name="bolt" size={30} />
        </div>
        <h2 className="modal-title center">Fares are higher due to demand</h2>
        {cur && (
          <p className="modal-text center">
            Lots of people are requesting rides right now, so fares are {cur.surge}x the usual price. {cur.label} costs <b>{cur.fare_label}</b>
            {cur.usual_label ? ` (usually ${cur.usual_label})` : ""}.
          </p>
        )}
        <div className="modal-actions rcol">
          <button
            type="button"
            className="btn rbtn btn-lg"
            onClick={() => {
              setSurgeOpen(false);
              doBook(true);
            }}
          >
            {cur ? `Book at ${cur.fare_label}` : "Book"}
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => setSurgeOpen(false)}>
            Not now
          </button>
        </div>
      </Modal>
      <Modal open={!!updated} onClose={() => setUpdated(null)} label="Fare updated" variant="center" className="rupdated">
        <div className="rsurgepop-ico" aria-hidden="true">
          <Icon name="tag" size={28} />
        </div>
        <h2 className="modal-title center">Fare updated</h2>
        <p className="modal-text center">{updated}</p>
        <button type="button" className="btn rbtn btn-block" onClick={() => setUpdated(null)}>
          Review new fares
        </button>
      </Modal>
      <ScheduleSheet open={sched} onClose={() => setSched(false)} when={when} onSet={(w) => navigate(`/ride${qs({ pickup, drop, when: w })}`, { replace: true })} />
      {config.popups && <PromoPopup />}
    </>
  );

  const mapEl = (
    <RideMap
      data={data.map}
      pickup={{ ...trip.pickup, title: trip.pickup.short }}
      drop={{ ...trip.drop, title: trip.drop.short, note: cur ? cur.drop_label.replace("Drop ", "") : undefined }}
      label={`Map: route from ${trip.pickup.short} to ${trip.drop.short}, ${trip.distance_label}`}
      padBottom={desktop ? 0 : 0.08}
      className={desktop ? "rmap-d" : ""}
    />
  );
  if (desktop)
    return (
      <div className="rride-d">
        <div className="rride-l">
          <section className="rcard">
            <h2 className="rcard-t">Your trip</h2>
            {tripCard}
          </section>
        </div>
        <div className="rride-c">
          {list}
          {bar}
        </div>
        <div className="rride-r">{mapEl}</div>
        {dialogs}
      </div>
    );
  return (
    <div className="rride-m">
      <div className="rride-map">
        {mapEl}
        <MobileBar transparent />
      </div>
      <div className="rsheet rsheet-ride">
        <span className="rgrab" aria-hidden="true" />
        {tripCard}
        {list}
      </div>
      {bar}
      {dialogs}
    </div>
  );
}


// My bookings: upcoming / past list, a booking (confirmation, status, provider changes, cancel with the policy,
// history) and the modify (change date or time) page.
import React, { useEffect, useState } from "react";
import { api, ApiError, qs } from "../shared/api";
import { al, config, refreshAll, useApi } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { Link, navigate, useLocation } from "../shared/router";
import { Alert, ErrorState, Img, Modal, Spinner, useOnce, useToast } from "../shared/ui";
import { useSession } from "./App";
import { SlotPicker } from "./Venue";

let flash: string | null = null; // a notice carried to the next booking page (after a change)

function Pill({ b }: { b: any }) {
  return <span className={`pill pill-${b.tone}`}>{b.status_label}</span>;
}

function BookingRow({ b }: { b: any }) {
  return (
    <li>
      <Link to={`/bookings/${b.id}`} className="brow" aria-label={`${b.venue.name}, ${b.when}, ${b.guests_label}${b.service ? `, ${b.service}` : ""}, ${b.status_label}, booking ID ${b.number}`}>
        <Img src={b.venue.image} alt="" className="brow-img" />
        <span className="brow-t">
          <b>{b.venue.name}</b>
          <small>{b.venue.area}</small>
          <span className="brow-when">
            {b.when} · {b.guests_label}
          </span>
          <Pill b={b} />
        </span>
        <Icon name="chevronRight" size={18} />
      </Link>
    </li>
  );
}

export function MyBookings() {
  const { s, login } = useSession();
  const { data, error, reload } = useApi<any>("/api/bookings", { live: true });
  const loc = useLocation();
  const tab = loc.search.get("tab") === "past" ? "past" : "upcoming";
  if (s && !s.user.logged_in)
    return (
      <div className="container narrow empty">
        <h1>My bookings</h1>
        <p>Log in to see your table, doctor and salon bookings.</p>
        <button type="button" className="btn btn-primary" onClick={login}>
          Log in
        </button>
      </div>
    );
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <Spinner />;
  const rows = tab === "past" ? data.past : data.upcoming;
  return (
    <div className="container narrow mybk">
      <h1 className="mybk-h">My bookings</h1>
      <div className="mybk-tabs" role="tablist" aria-label="Bookings">
        <Link to="/bookings" role="tab" aria-selected={tab === "upcoming"} className={`mybk-tab ${tab === "upcoming" ? "on" : ""}`} replace>
          Upcoming ({data.upcoming.length})
        </Link>
        <Link to="/bookings?tab=past" role="tab" aria-selected={tab === "past"} className={`mybk-tab ${tab === "past" ? "on" : ""}`} replace>
          Past & cancelled ({data.past.length})
        </Link>
      </div>
      {rows.length === 0 ? (
        <div className="empty">
          <div className="empty-art" aria-hidden="true">
            <Icon name="note" size={34} />
          </div>
          <h2>{tab === "past" ? "No past bookings" : "No upcoming bookings"}</h2>
          <p>Book a table, a doctor or a salon in a few taps.</p>
          <Link to="/" className="btn btn-primary">
            Explore places
          </Link>
        </div>
      ) : (
        <ul className="brows" aria-label={tab === "past" ? "Past and cancelled bookings" : "Upcoming bookings"}>
          {rows.map((b: any) => (
            <BookingRow key={b.id} b={b} />
          ))}
        </ul>
      )}
    </div>
  );
}

function NotifyPrompt({ show }: { show: boolean }) {
  const [open, close] = useOnce("nookly:notify");
  return (
    <Modal open={config.popups && show && open} onClose={close} label="Turn on notifications" variant="center">
      <div className="taken-art" aria-hidden="true">
        <Icon name="bell" size={28} />
      </div>
      <h2 className="modal-title center">Turn on notifications</h2>
      <p className="modal-text center">Get reminders before your booking and know at once if the venue changes or cancels it.</p>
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

export function BookingPage({ id }: { id: string }) {
  const loc = useLocation();
  const placed = loc.search.get("placed") === "1";
  const { data, error, reload, setData } = useApi<any>(`/api/bookings/${id}`, { live: true });
  const [notice, setNotice] = useState<string | null>(() => {
    const f = flash;
    flash = null;
    return f;
  });
  const [err, setErr] = useState<string | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useEffect(() => {
    if (data) document.title = `${data.status_label}: ${data.venue.name} | nookly`;
  }, [data?.status_label]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <Spinner />;
  const b = data;
  const act = async (path: string) => {
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post(path);
      setData(r.booking);
      setNotice(r.message);
      refreshAll();
    } catch (e) {
      setErr((e as ApiError).message);
      reload();
    } finally {
      setBusy(false);
      setConfirmCancel(false);
    }
  };
  return (
    <div className="container narrow bkpage">
      {placed && b.status === "confirmed" && (
        <section className="placed" aria-label="Booking confirmed">
          <div className="placed-ok" aria-hidden="true">
            <Icon name="check" size={34} />
          </div>
          <h1>Booking confirmed!</h1>
          <p>
            {b.venue.name} is expecting you on {b.when}. Booking ID <b>{b.number}</b>
          </p>
        </section>
      )}
      {notice && (
        <div className="notice" role="status">
          <Icon name="check" size={16} /> {notice}
        </div>
      )}
      {err && <Alert>{err}</Alert>}
      <div className="bk-top">
        <Pill b={b} />
        {!placed && <h1 className="bk-h">{b.headline}</h1>}
        <p className="bk-id">Booking ID {b.number}</p>
      </div>
      {b.moved && (
        <section className="banner warn" aria-label={`Time changed by ${b.venue.name}`}>
          <h2>{b.moved.title}</h2>
          <p>{b.moved.text}</p>
          <div className="banner-acts">
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => act(`/api/bookings/${id}/accept`)}>
              Keep new time
            </button>
            <Link to={`/bookings/${id}/modify`} className="btn btn-outline">
              Pick another time
            </Link>
            <button type="button" className="btn btn-ghost" onClick={() => setConfirmCancel(true)}>
              Cancel for a full refund
            </button>
          </div>
        </section>
      )}
      {b.cancelled && (
        <section className="banner bad" aria-label="Cancelled by the venue">
          <h2>{b.cancelled.title}</h2>
          <p>{b.cancelled.text}</p>
          <div className="banner-acts">
            <Link to={`/venue/${b.venue.slug}`} className="btn btn-primary">
              Book another time
            </Link>
            <Link to={`/${qs({ cat: b.category === "restaurant" ? undefined : b.category === "clinic" ? "health" : "salon" })}`} className="btn btn-outline">
              Find a similar place
            </Link>
          </div>
        </section>
      )}
      <section className="bkcard" aria-label="Booking details">
        <Link to={`/venue/${b.venue.slug}`} className="bkcard-venue">
          <Img src={b.venue.image} alt="" className="bkcard-img" />
          <span>
            <b>{b.venue.name}</b>
            <small>{b.venue.subtitle}</small>
            <small>{b.venue.address}</small>
          </span>
        </Link>
        <dl className="bkdl">
          <dt>Date</dt>
          <dd>{b.date_label}</dd>
          <dt>Time</dt>
          <dd>
            {b.time_label} – {b.end_label}
          </dd>
          <dt>{b.category === "clinic" ? "Patients" : "Guests"}</dt>
          <dd>{b.guests_label}</dd>
          {b.service && (
            <>
              <dt>Service</dt>
              <dd>{b.service}</dd>
            </>
          )}
          <dt>Booked under</dt>
          <dd>
            {b.name || "Not given"}
            {b.phone ? ` · ${b.phone}` : ""}
          </dd>
          {b.notes && (
            <>
              <dt>Special requests</dt>
              <dd>{b.notes}</dd>
            </>
          )}
          {b.offer && b.status === "confirmed" && (
            <>
              <dt>Offer</dt>
              <dd>{b.offer} on your bill (pre-booked)</dd>
            </>
          )}
        </dl>
        <div className="bkcard-acts">
          <button type="button" className="vact" onClick={() => toast(`Address: ${b.venue.address}`)}>
            <Icon name="direction" size={16} /> Directions
          </button>
          <button type="button" className="vact" onClick={() => toast(`Call ${b.venue.name} on ${b.venue.phone}`)}>
            <Icon name="phone" size={16} /> Call venue
          </button>
        </div>
      </section>
      {b.payments.length > 0 && (
        <section className="bkpay" aria-label="Payment">
          <h2 className="bh2">Payment</h2>
          {b.payments.map((r: any) => (
            <div key={r.label} className="bbill-row">
              <span>
                {r.label}
                {r.note && <small> · {r.note}</small>}
              </span>
              <b>{r.value}</b>
            </div>
          ))}
        </section>
      )}
      {b.status === "confirmed" && (
        <section className="bkmanage" aria-label="Manage booking">
          <h2 className="bh2">Manage booking</h2>
          {b.modify?.allowed ? (
            <Link to={`/bookings/${id}/modify`} className="btn btn-outline btn-block">
              <Icon name="clock" size={16} /> Modify booking
            </Link>
          ) : (
            <p className="muted">{b.modify?.note}</p>
          )}
          <p className="cnote">{b.cancel?.note}</p>
          <button type="button" className="btn btn-ghost btn-block danger" onClick={() => setConfirmCancel(true)}>
            Cancel booking
          </button>
        </section>
      )}
      <section className="bpol" aria-label="Cancellation policy">
        <h2 className="bh2">Cancellation policy</h2>
        <ul>
          {b.policy.map((l: string) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </section>
      <section className="bkhist" aria-label="Booking history">
        <h2 className="bh2">Booking history</h2>
        <ol>
          {b.history.map((h: any, i: number) => (
            <li key={i}>
              <span>
                {h.text}
                <span className="sr">{h.time ? ", " : "."}</span>
              </span>
              {h.time && (
                <small>
                  {h.time}
                  <span className="sr">.</span>
                </small>
              )}
            </li>
          ))}
        </ol>
      </section>
      <p className="center">
        <Link to="/bookings" className="btn btn-link">
          All my bookings
        </Link>
      </p>
      <Modal open={confirmCancel} onClose={() => setConfirmCancel(false)} label="Cancel this booking?" variant="center">
        <h2 className="modal-title">Cancel this booking?</h2>
        <p className="modal-text">
          {b.venue.name}, {b.when}, {b.guests_label}.
        </p>
        <p className="modal-text strong">{b.cancel?.note}</p>
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setConfirmCancel(false)}>
            Keep booking
          </button>
          <button type="button" className="btn btn-primary danger" disabled={busy} onClick={() => act(`/api/bookings/${id}/cancel`)}>
            Yes, cancel booking
          </button>
        </div>
      </Modal>
      <NotifyPrompt show={placed && b.status === "confirmed"} />
    </div>
  );
}

export function Modify({ id }: { id: string }) {
  const loc = useLocation();
  const date = loc.search.get("date") || "";
  const { data, error, reload } = useApi<any>(`/api/bookings/${id}/slots${qs({ date })}`, { live: true });
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setSel(null), [data?.date]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!data) return <Spinner />;
  const b = data.booking;
  const chosen = data.sessions.flatMap((x: any) => x.slots).find((s: any) => s.id === sel);
  const dl = data.dates.find((d: any) => d.value === data.date);
  const day = dl ? (dl.label === dl.sub.slice(0, 3) ? dl.sub : dl.label) : "";
  const move = async () => {
    if (!chosen) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await api.post(`/api/bookings/${id}/reschedule`, { slot_id: chosen.id });
      flash = r.message;
      refreshAll();
      navigate(`/bookings/${id}`, { replace: true });
    } catch (e) {
      setErr((e as ApiError).message);
      setSel(null);
      reload();
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="container narrow modify">
      <h1 className="book-h">Change date or time</h1>
      <p className="muted">
        {b.venue.name} · currently {b.when} · {b.guests_label}
      </p>
      {err && <Alert>{err}</Alert>}
      {!data.allowed ? (
        <>
          <Alert kind="warn">{data.note}</Alert>
          <Link to={`/bookings/${id}`} className="btn btn-outline">
            Back to booking
          </Link>
        </>
      ) : (
        <>
          <SlotPicker b={data} onDate={(d) => navigate(`/bookings/${id}/modify${qs({ date: d })}`, { replace: true })} sel={sel} onSel={setSel} mode="modify" guestWord={b.category === "restaurant" ? "guest" : b.category === "clinic" ? "patient" : "person"} />
          <div className="bookcta">
            <button type="button" className="btn btn-primary btn-block btn-lg" disabled={!chosen || busy} onClick={move} {...al(chosen ? `Move booking to ${chosen.label}, ${day}` : "Select a new time")}>
              {chosen ? `Change to ${chosen.label}` : "Select a new time"}
            </button>
            <Link to={`/bookings/${id}`} className="btn btn-link btn-block">
              Keep current time
            </Link>
          </div>
        </>
      )}
    </div>
  );
}

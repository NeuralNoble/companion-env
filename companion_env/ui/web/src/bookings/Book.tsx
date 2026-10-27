// Review booking (the table is held for a few minutes): guest details, service, offer, policy, deposit; then the
// shared payment step for a deposit.
import React, { useEffect, useState } from "react";
import { api, ApiError } from "../shared/api";
import { al, refreshAll, useApi } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { PaymentOptions } from "../shared/payment";
import { Link, navigate } from "../shared/router";
import { Alert, ErrorState, Img, Spinner } from "../shared/ui";
import { askLogin } from "./App";
import { bookUrl } from "./Discover";

function backToVenue(h: any) {
  return bookUrl(h.venue.slug, { date: h.date, guests: h.guests });
}

function Summary({ h, edit = true }: { h: any; edit?: boolean }) {
  return (
    <section className="bsum" aria-label="Booking summary">
      <Img src={h.venue.image} alt="" className="bsum-img" />
      <div className="bsum-t">
        <b>{h.venue.name}</b>
        <small>
          {h.venue.subtitle} · {h.venue.area}
        </small>
        <span className="bsum-when">
          <span>
            <Icon name="note" size={14} /> {h.date_label}
          </span>
          <span>
            <Icon name="clock" size={14} /> {h.time_label}
          </span>
          <span>
            <Icon name="user" size={14} /> {h.guests_label}
          </span>
        </span>
      </div>
      {edit && (
        <Link to={backToVenue(h)} className="bsum-edit" aria-label="Change date, time or guests">
          Edit
        </Link>
      )}
    </section>
  );
}

function HoldGone({ h }: { h: any }) {
  const t: Record<string, [string, string]> = {
    expired: ["Your hold has expired", `We held this ${h.noun} for you for 5 minutes. It has been released, so please pick a time again.`],
    lost: ["This slot was just taken", `Sorry, ${h.time_label} on ${h.date_label} was booked by another guest while you were filling in your details. You have not been charged.`],
    released: ["You released this slot", "Nothing was booked and you have not been charged."],
    confirmed: ["Already booked", "This slot is booked. You can see it in My bookings."],
  };
  const [title, text] = t[h.status] || ["This booking session has ended", "Please pick a time again."];
  return (
    <div className="holdgone">
      <div className="taken-art" aria-hidden="true">
        <Icon name={h.status === "confirmed" ? "check" : "clock"} size={30} />
      </div>
      <h1>{title}</h1>
      <p role={h.status === "lost" || h.status === "expired" ? "alert" : undefined}>{text}</p>
      <Summary h={h} edit={false} />
      {h.status === "confirmed" && h.booking_id ? (
        <Link to={`/bookings/${h.booking_id}`} className="btn btn-primary btn-block">
          View booking
        </Link>
      ) : (
        <Link to={backToVenue(h)} className="btn btn-primary btn-block">
          Pick another time
        </Link>
      )}
    </div>
  );
}

function HoldTimer({ h }: { h: any }) {
  const pct = Math.max(0, Math.min(100, (h.seconds_left / 300) * 100));
  return (
    <div className={`holdtimer ${h.seconds_left < 90 ? "low" : ""}`} role="status">
      <Icon name="clock" size={18} />
      <span>
        We're holding this {h.noun} for you for <b>{h.left_label}</b> minutes (until {h.expires_label})
      </span>
      <span className="holdbar" aria-hidden="true">
        <span style={{ width: `${pct}%` }} />
      </span>
    </div>
  );
}

export function Book({ hid }: { hid: string }) {
  const { data: h, error, reload } = useApi<any>(`/api/holds/${hid}`, { live: true });
  const [f, setF] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (h && !f) setF({ ...h.details, service: h.service.id });
  }, [h]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!h || !f) return <Spinner />;
  if (h.status !== "active")
    return (
      <div className="container narrow">
        <HoldGone h={h} />
      </div>
    );
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      if (h.deposit > 0) {
        await api.post(`/api/holds/${hid}/details`, f);
        navigate(`/book/${hid}/pay`);
      } else {
        const r = await api.post(`/api/holds/${hid}/confirm`, f);
        refreshAll();
        navigate(`/bookings/${r.booking_id}?placed=1`, { replace: true });
      }
    } catch (e) {
      const x = e as ApiError;
      if (x.status === 401) askLogin();
      setErr(x.message);
      reload();
    } finally {
      setBusy(false);
    }
  };
  const release = async () => {
    try {
      const r = await api.post(`/api/holds/${hid}/release`);
      navigate(bookUrl(r.venue, { date: r.date, guests: r.guests }), { replace: true });
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };
  const cta = h.deposit > 0 ? `Continue to pay ${h.deposit_label}` : "Confirm booking";
  return (
    <div className="container narrow book">
      <h1 className="book-h">Review your booking</h1>
      <HoldTimer h={h} />
      {err && <Alert>{err}</Alert>}
      <Summary h={h} />
      <form
        className="bform"
        aria-label="Guest details"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <h2 className="bh2">{h.category === "clinic" ? "Patient details" : "Guest details"}</h2>
        <label className="field">
          <span>Full name</span>
          <input type="text" value={f.name} onChange={set("name")} aria-label="Full name" autoComplete="name" />
        </label>
        <label className="field">
          <span>Mobile number</span>
          <input type="tel" value={f.phone} onChange={set("phone")} aria-label="Mobile number" autoComplete="tel" />
        </label>
        {h.services.length > 1 && (
          <label className="field">
            <span>Service</span>
            <select value={f.service} onChange={set("service")} aria-label="Service">
              {h.services.map((x: any) => (
                <option key={x.id} value={x.id}>
                  {x.label}
                </option>
              ))}
            </select>
          </label>
        )}
        {h.services.length === 1 && (
          <p className="svc1">
            {h.service.name} · {h.service.detail}
          </p>
        )}
        {h.occasions.length > 0 && (
          <label className="field">
            <span>Occasion (optional)</span>
            <select value={f.occasion} onChange={set("occasion")} aria-label="Occasion (optional)">
              <option value="">Select an occasion</option>
              {h.occasions.map((o: string) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field">
          <span>Special requests (optional)</span>
          <textarea rows={2} value={f.notes} onChange={set("notes")} placeholder={h.category === "restaurant" ? "e.g. window table, high chair, allergies" : "Anything the venue should know"} aria-label="Special requests (optional)" />
        </label>
      </form>
      {h.offer && (
        <section className="bofr" aria-label="Pre-book offer">
          <Icon name="percent" size={18} />
          <span>
            <b>{h.offer.title} applied</b>
            <small>{h.offer.detail}. Show this booking at the venue; the discount comes off your bill there.</small>
          </span>
        </section>
      )}
      <section className="bpol" aria-label="Cancellation policy">
        <h2 className="bh2">Cancellation policy</h2>
        <ul>
          {h.policy.lines.map((l: string) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </section>
      <section className="bbill" aria-label="Payment">
        <div className="bbill-row">
          <span>{h.deposit > 0 ? "Booking deposit (to pay now)" : "To pay now"}</span>
          <b>{h.deposit > 0 ? h.deposit_label : "₹0"}</b>
        </div>
        <small>{h.deposit > 0 ? "Adjusted against your final bill at the venue." : "Pay at the venue after your visit."}</small>
      </section>
      <div className="bbar">
        <button type="button" className="btn btn-primary btn-block btn-lg" disabled={busy} onClick={submit}>
          {busy ? "Please wait…" : cta}
        </button>
        <button type="button" className="btn btn-link btn-block" onClick={release} {...al(`Release this ${h.noun}`)}>
          Release this {h.noun}
        </button>
      </div>
      <p className="fine">By continuing you agree to nookly's Terms of Use and the venue's booking policy.</p>
    </div>
  );
}

export function Pay({ hid }: { hid: string }) {
  const { data: h, error, reload } = useApi<any>(`/api/holds/${hid}`, { live: true });
  useEffect(() => {
    if (h && h.status === "active" && !(h.deposit > 0)) navigate(`/book/${hid}`, { replace: true });
  }, [h]);
  if (error) return <ErrorState message={error.message} onRetry={reload} />;
  if (!h) return <Spinner />;
  if (h.status !== "active")
    return (
      <div className="container narrow">
        <HoldGone h={h} />
      </div>
    );
  return (
    <div className="container narrow paypage">
      <div className="pay-head">
        <Link to={`/book/${hid}`} className="iconbtn" aria-label="Back to booking details">
          <Icon name="arrowLeft" size={20} />
        </Link>
        <h1>Pay booking deposit</h1>
      </div>
      <HoldTimer h={h} />
      <PaymentOptions
        amountLabel={h.deposit_label}
        amountTitle="Booking deposit"
        payee={h.venue.name}
        methods={h.methods}
        initial={h.last_method}
        offline={{ title: "Pay at the venue", subtitle: `Unavailable: ${h.venue.name} needs the deposit to confirm this booking` }}
        summary={<Summary h={h} edit={false} />}
        onPay={async (method) => {
          let res;
          try {
            res = await api.post(`/api/holds/${hid}/confirm`, { method });
          } catch (e) {
            if ((e as ApiError).status === 401) askLogin();
            reload();
            throw e;
          }
          refreshAll();
          if (res.status === "paid") navigate(`/bookings/${res.booking_id}?placed=1`, { replace: true });
          else navigate(`/payment/${res.payment_id}`, { replace: true });
        }}
      />
    </div>
  );
}

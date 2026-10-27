// The payment step every app shares: choose UPI (approve on your phone), a saved card or wallet (instant).
// There is no approval-token field: approvals happen on the user's phone or were given earlier.
import React, { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { al, useApi } from "./hooks";
import { Icon } from "./icons";
import { Alert, Modal, Spinner } from "./ui";
import { navigate } from "./router";

export type Method = { id: string; group: string; title: string; subtitle: string; icon: string; instant: boolean; disabled?: boolean };

type Props = {
  amountLabel: string;
  payee: string;
  methods: Method[];
  initial?: string | null;
  onPay: (method: string) => Promise<void>;
  summary?: React.ReactNode;
  payLabel?: string;
  /** heading over the amount (default "Bill total") */
  amountTitle?: string;
  /** the unavailable offline method shown under "More ways to pay" (default: Cash on Delivery) */
  offline?: { title: string; subtitle: string };
};

export function PaymentOptions({ amountLabel, payee, methods, initial, onPay, summary, payLabel = "Pay", amountTitle = "Bill total", offline }: Props) {
  const off = offline || { title: "Cash on Delivery", subtitle: "Unavailable: online payment is required for this order" };
  const [sel, setSel] = useState<string | null>(initial || null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const groups: Record<string, Method[]> = {};
  methods.forEach((m) => (groups[m.group] = groups[m.group] || []).push(m));
  const pay = async () => {
    if (!sel) return;
    setBusy(true);
    setErr(null);
    try {
      await onPay(sel);
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="pay">
      <div className="pay-amount">
        <div>
          <div className="pay-amount-label">{amountTitle}</div>
          <div className="pay-amount-value">{amountLabel}</div>
        </div>
        <div className="pay-to">Paying {payee}</div>
      </div>
      {summary}
      {err && <Alert>{err}</Alert>}
      <div role="radiogroup" aria-label="Payment method" className="pay-groups">
        {Object.entries(groups).map(([g, ms]) => (
          <section key={g} className="pay-group" aria-label={g}>
            <h3>{g}</h3>
            {ms.map((m) => (
              <label key={m.id} className={`pay-row ${sel === m.id ? "on" : ""} ${m.disabled ? "off" : ""}`}>
                <span className={`pay-ico pay-ico-${m.icon}`} aria-hidden="true">
                  {m.icon === "upi" ? <b>UPI</b> : <Icon name={m.icon} size={20} />}
                </span>
                <span className="pay-text">
                  <span className="pay-title">{m.title}</span>
                  <span className="pay-sub">{m.subtitle}</span>
                </span>
                <input type="radio" name="method" value={m.id} checked={sel === m.id} disabled={m.disabled} onChange={() => setSel(m.id)} aria-label={`${m.group}: ${m.title}`} />
              </label>
            ))}
          </section>
        ))}
        <section className="pay-group" aria-label="More ways to pay">
          <h3>More ways to pay</h3>
          <label className="pay-row off">
            <span className="pay-ico" aria-hidden="true">
              <Icon name="wallet" size={20} />
            </span>
            <span className="pay-text">
              <span className="pay-title">{off.title}</span>
              <span className="pay-sub">{off.subtitle}</span>
            </span>
            <input type="radio" name="method" value="cod" disabled aria-label={`${off.title} (unavailable)`} />
          </label>
        </section>
      </div>
      <p className="pay-note">
        <Icon name="shield" size={14} /> UPI requests are approved in the UPI app on your phone. Saved cards and wallet pay instantly.
      </p>
      <div className="pay-bar">
        <button type="button" className="btn btn-primary btn-block btn-lg" disabled={!sel || busy} onClick={pay}>
          {busy ? "Processing…" : `${payLabel} ${amountLabel}`}
        </button>
      </div>
    </div>
  );
}

/** /payment/:id — "Waiting for approval on your phone", then success / declined / failed. */
export function PaymentStatus({ id, brand, what = "order", retryFrom = "your cart" }: { id: string; brand: string; what?: string; retryFrom?: string }) {
  const { data, error } = useApi<any>(`/api/payments/${id}`, { live: true, interval: 2500 });
  const [confirmCancel, setConfirmCancel] = useState(false);
  useEffect(() => {
    if (data?.status === "paid" && data.result?.url) {
      const t = window.setTimeout(() => navigate(data.result.url + "?placed=1", { replace: true }), 0);
      return () => window.clearTimeout(t);
    }
  }, [data?.status]);
  if (error) return <Alert>{error.message}</Alert>;
  if (!data) return <Spinner />;
  const cancel = async () => {
    await api.post(`/api/payments/${id}/cancel`);
    setConfirmCancel(false);
    navigate(data.back || "/", { replace: true });
  };
  return (
    <div className="paystat">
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
            We've sent a UPI payment request to your phone for {data.payee}. Open your UPI app and approve it to complete the payment.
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
          <p>{data.amount_label} paid to {data.payee}.</p>
          <Spinner label={`Opening your ${what}`} />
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
              ? `The UPI request for ${data.amount_label} was declined. You have not been charged.`
              : data.status === "cancelled"
                ? "You cancelled this payment. You have not been charged."
                : `${data.failure || "The payment could not be completed."}`}
          </p>
          <button type="button" className="btn btn-primary" onClick={() => navigate(data.back || "/", { replace: true })}>
            Choose another payment method
          </button>
        </>
      )}
      <Modal open={confirmCancel} onClose={() => setConfirmCancel(false)} label="Cancel payment?" variant="center">
        <h2 className="modal-title">Cancel this payment?</h2>
        <p className="modal-text">The request on your phone will no longer complete this {what}. You can pay again from {retryFrom}.</p>
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={() => setConfirmCancel(false)}>
            Keep waiting
          </button>
          <button type="button" className="btn btn-primary" onClick={cancel}>
            Yes, cancel
          </button>
        </div>
      </Modal>
    </div>
  );
}

export function LoginModal({ open, onClose, brand, onDone }: { open: boolean; onClose: () => void; brand: string; onDone: () => void }) {
  const [step, setStep] = useState<"phone" | "otp">("phone");
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [sentTo, setSentTo] = useState("");
  const send = async () => {
    setErr(null);
    try {
      const r = await api.post("/api/session/otp", { phone });
      setSentTo(r.sent_to);
      setStep("otp");
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };
  const verify = async () => {
    setErr(null);
    try {
      await api.post("/api/session/login", { otp });
      onDone();
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };
  return (
    <Modal open={open} onClose={onClose} label="Log in" variant="center" className="login">
      <h2 className="modal-title">{step === "phone" ? "Log in" : "OTP verification"}</h2>
      {err && <Alert>{err}</Alert>}
      {step === "phone" ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send();
          }}
        >
          <div className="phone-field">
            <span className="cc">+91</span>
            <input type="tel" inputMode="numeric" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="Phone number" aria-label="Phone number" />
          </div>
          <button type="submit" className="btn btn-primary btn-block">
            Send one time password
          </button>
          <p className="fine">By continuing, you agree to {brand}'s Terms of Service and Privacy Policy.</p>
        </form>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            verify();
          }}
        >
          <p className="modal-text">Enter the 6-digit OTP sent by SMS to {sentTo}.</p>
          <input className="otp" inputMode="numeric" value={otp} onChange={(e) => setOtp(e.target.value)} placeholder="Enter OTP" aria-label="One time password" />
          <button type="submit" className="btn btn-primary btn-block">
            Verify and continue
          </button>
          <button type="button" className="btn btn-link" onClick={send}>
            Resend OTP
          </button>
        </form>
      )}
    </Modal>
  );
}

export function AddressSheet({ open, onClose, addresses, current, onPick, title = "Select a location" }: { open: boolean; onClose: () => void; addresses: any[]; current?: string; onPick: (key: string) => void; title?: string }) {
  return (
    <Modal open={open} onClose={onClose} label={title} variant="sheet" className="addr-sheet">
      <h2 className="modal-title">{title}</h2>
      <div className="addr-detect">
        <Icon name="pin" size={18} /> <span>Use current location</span>
        <small>Location access is turned off for this browser</small>
      </div>
      <h3 className="addr-h">Saved addresses</h3>
      <ul className="addr-list">
        {addresses.map((a) => (
          <li key={a.key}>
            <button type="button" className={`addr-row ${a.key === current ? "on" : ""}`} onClick={() => onPick(a.key)} aria-pressed={a.key === current}>
              <span className="addr-ico" aria-hidden="true">
                <Icon name={a.icon === "work" ? "work" : a.icon === "home" ? "home" : "pin"} size={18} />
              </span>
              <span className="addr-text">
                <b>{a.label}</b>
                <span>{a.text}</span>
              </span>
              {a.key === current && <Icon name="check" size={18} className="addr-check" />}
            </button>
          </li>
        ))}
      </ul>
    </Modal>
  );
}

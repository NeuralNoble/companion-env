// "Plan your ride": pickup and drop with suggestions (saved places, recent, popular, search results) and pickup time.
import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, qs } from "../shared/api";
import { al, useApi, useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { navigate, useLocation } from "../shared/router";
import { Alert, Modal } from "../shared/ui";
import { MobileBar, useSession } from "./App";
import { PlaceIcon } from "./Home";
import { RideMap } from "./Map";

type Field = "pickup" | "drop";

const pad = (n: number) => String(n).padStart(2, "0");
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function hourLabel(h: number) {
  return `${h % 12 || 12} ${h < 12 ? "AM" : "PM"}`;
}

/** "2026-11-09T19:00" -> "Mon, 9 Nov · 7:00 PM" (calendar maths in UTC so the browser's zone doesn't matter). */
export function whenLabel(when: string | null | undefined, todayIso?: string) {
  if (!when) return "Pickup now";
  const [d, t] = when.split("T");
  const dt = new Date(d + "T00:00:00Z");
  const h = Number(t.slice(0, 2)), m = t.slice(3, 5);
  const day = todayIso && d === todayIso.slice(0, 10) ? "Today" : `${DAYS[dt.getUTCDay()]}, ${dt.getUTCDate()} ${MONTHS[dt.getUTCMonth()]}`;
  return `${day} · ${h % 12 || 12}:${m} ${h < 12 ? "AM" : "PM"}`;
}

export function ScheduleSheet({ open, onClose, when, onSet }: { open: boolean; onClose: () => void; when: string | null; onSet: (w: string | null) => void }) {
  const { s } = useSession();
  const iso: string = s?.clock?.iso || "2026-11-09T17:00";
  const days = useMemo(() => {
    const base = new Date(iso.slice(0, 10) + "T00:00:00Z");
    return Array.from({ length: 7 }, (_, i) => {
      const d = new Date(base.getTime() + i * 86400000);
      const key = `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
      const label = i === 0 ? "Today" : i === 1 ? "Tomorrow" : `${DAYS[d.getUTCDay()]}, ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
      return { key, label };
    });
  }, [iso]);
  const init = () => {
    if (when) return { day: when.slice(0, 10), hour: Number(when.slice(11, 13)), min: Number(when.slice(14, 16)) };
    let h = Number(iso.slice(11, 13)), m = Number(iso.slice(14, 16)) + 30;
    m = Math.ceil(m / 5) * 5;
    let day = days[0].key;
    if (m >= 60) (h += Math.floor(m / 60)), (m = m % 60);
    if (h >= 24) (h -= 24), (day = days[1].key);
    return { day, hour: h, min: m };
  };
  const [v, setV] = useState(init);
  useEffect(() => {
    if (open) setV(init());
  }, [open]);
  return (
    <Modal open={open} onClose={onClose} label="Schedule a ride" variant="sheet" className="rsched">
      <h2 className="modal-title">Schedule a ride</h2>
      <p className="modal-text">Choose a pickup time up to 7 days ahead. We'll start looking for a driver 15 minutes before.</p>
      <div className="rsched-row">
        <label className="rsel rsel-day">
          <span>Pickup date</span>
          <select value={v.day} onChange={(e) => setV({ ...v, day: e.target.value })} aria-label="Pickup date">
            {days.map((d) => (
              <option key={d.key} value={d.key}>
                {d.label}
              </option>
            ))}
          </select>
        </label>
        <label className="rsel">
          <span>Hour</span>
          <select value={v.hour} onChange={(e) => setV({ ...v, hour: Number(e.target.value) })} aria-label="Pickup hour">
            {Array.from({ length: 24 }, (_, h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
        </label>
        <label className="rsel">
          <span>Minute</span>
          <select value={v.min} onChange={(e) => setV({ ...v, min: Number(e.target.value) })} aria-label="Pickup minute">
            {Array.from({ length: 12 }, (_, i) => i * 5).map((m) => (
              <option key={m} value={m}>
                :{pad(m)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="rsched-sum">
        <Icon name="clock" size={16} /> {whenLabel(`${v.day}T${pad(v.hour)}:${pad(v.min)}`, iso)}
      </p>
      <div className="modal-actions">
        <button type="button" className="btn btn-ghost" onClick={() => onSet(null)}>
          Pickup now
        </button>
        <button type="button" className="btn rbtn" onClick={() => onSet(`${v.day}T${pad(v.hour)}:${pad(v.min)}`)}>
          Set pickup time
        </button>
      </div>
    </Modal>
  );
}

export function Search() {
  const loc = useLocation();
  const { s } = useSession();
  const desktop = useMediaQuery("(min-width: 900px)");
  const pickupId = loc.search.get("pickup") || "";
  const dropId = loc.search.get("drop") || "";
  const when = loc.search.get("when");
  const [focus, setFocus] = useState<Field>((loc.search.get("focus") as Field) || (dropId && !pickupId ? "pickup" : "drop"));
  const [text, setText] = useState<Record<Field, string | null>>({ pickup: null, drop: null });
  const [err, setErr] = useState<string | null>(null);
  const [sched, setSched] = useState(loc.search.get("schedule") === "1");
  const [chosen, setChosen] = useState<Record<string, any>>({});
  const refs = { pickup: useRef<HTMLInputElement>(null), drop: useRef<HTMLInputElement>(null) };
  const q = (text[focus] ?? "").trim();
  const ids = [pickupId, dropId].filter(Boolean).join(",");
  const sug = useApi<any>(`/api/places${qs({ q, ids })}`);
  const allKnown: Record<string, any> = {};
  for (const pl of s?.saved || []) allKnown[pl.id] = pl;
  for (const g of sug.data?.groups || []) for (const pl of g.places) allKnown[pl.id] = pl;
  for (const pl of sug.data?.known || []) allKnown[pl.id] = pl;
  Object.assign(allKnown, chosen);
  const pickup = pickupId ? allKnown[pickupId] : null;
  const drop = dropId ? allKnown[dropId] : null;

  useEffect(() => {
    refs[focus].current?.focus({ preventScroll: true });
  }, [focus]);

  const go = (next: { pickup?: string; drop?: string; when?: string | null; focus?: Field }) => {
    const p = { pickup: pickupId, drop: dropId, when, ...next };
    if (p.pickup && p.drop) {
      navigate(`/ride${qs({ pickup: p.pickup, drop: p.drop, when: p.when })}`);
      return;
    }
    navigate(`/search${qs({ pickup: p.pickup, drop: p.drop, when: p.when, focus: p.focus })}`, { replace: true });
  };
  const pick = (field: Field, pl: any) => {
    setErr(null);
    setChosen((c) => ({ ...c, [pl.id]: pl }));
    setText((t) => ({ ...t, [field]: null }));
    const other: Field = field === "pickup" ? "drop" : "pickup";
    if (field === "pickup" ? !dropId : !pickupId) setFocus(other);
    go({ [field]: pl.id, focus: other });
  };
  const submit = async (field: Field) => {
    const typed = (text[field] || "").trim();
    if (!typed) return;
    try {
      const r = await api.get<any>(`/api/places${qs({ q: typed })}`);
      const hits = (r.groups[0]?.places || []) as any[];
      if (hits.length === 1) pick(field, hits[0]);
      else if (!hits.length) setErr(`We couldn't find “${typed}”. Try a landmark or area name.`);
      else setErr(`Several places match “${typed}”. Pick one from the list.`);
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };
  const swap = () => go({ pickup: dropId, drop: pickupId, focus });
  const value = (f: Field) => (text[f] !== null ? text[f]! : f === "pickup" ? pickup?.title || "" : drop?.title || "");

  const field = (f: Field) => (
    <div className={`rin ${focus === f ? "on" : ""}`}>
      {f === "pickup" ? <span className="rdot" aria-hidden="true" /> : <span className="rsq" aria-hidden="true" />}
      <input
        ref={refs[f]}
        type="text"
        value={value(f)}
        placeholder={f === "pickup" ? "Pickup location" : "Dropoff location"}
        aria-label={f === "pickup" ? "Pickup location" : "Dropoff location"}
        autoComplete="off"
        onFocus={() => setFocus(f)}
        onChange={(e) => {
          setErr(null);
          setFocus(f);
          setText((t) => ({ ...t, [f]: e.target.value }));
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            submit(f);
          }
        }}
      />
      {value(f) && focus === f && (
        <button
          type="button"
          className="rin-x"
          onClick={() => {
            setText((t) => ({ ...t, [f]: "" }));
            refs[f].current?.focus();
          }}
          {...al(`Clear ${f === "pickup" ? "pickup" : "dropoff"} location`)}
        >
          <Icon name="close" size={14} />
        </button>
      )}
    </div>
  );

  const list = (
    <div className="rsug" aria-label={focus === "pickup" ? "Pickup suggestions" : "Dropoff suggestions"} role="region">
      {err && <Alert>{err}</Alert>}
      {focus === "pickup" && !q && (
        <div className="rsug-row rsug-off">
          <span className="rplace-ico" aria-hidden="true">
            <Icon name="direction" size={18} />
          </span>
          <span className="rplace-t">
            <b>Use current location</b>
            <small>Location access is turned off for this browser</small>
          </span>
        </div>
      )}
      {sug.data?.groups?.map((g: any) => (
        <section key={g.title} aria-label={g.title}>
          <h3 className="rsug-h">{g.title}</h3>
          <ul>
            {g.places.map((pl: any) => (
              <li key={pl.id}>
                <button type="button" className="rsug-row" onClick={() => pick(focus, pl)} aria-label={`${pl.title}, ${pl.address}`}>
                  <PlaceIcon icon={pl.icon} />
                  <span className="rplace-t">
                    <b>{pl.title}</b>
                    <small>{pl.address}</small>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {q && sug.data && !sug.data.groups.length && !err && (
        <p className="rsug-empty">
          No matching places for “{q}”. Try a landmark or an area name like Saket or Hauz Khas.
        </p>
      )}
    </div>
  );

  const planner = (
    <>
      <div className="rchips">
        <button type="button" className="rchip" onClick={() => setSched(true)} aria-label={`Pickup time: ${whenLabel(when, s?.clock?.iso)}. Change`}>
          <Icon name="clock" size={16} /> {whenLabel(when, s?.clock?.iso)} <Icon name="chevronDown" size={14} />
        </button>
        <span className="rchip rchip-static">
          <Icon name="user" size={16} /> For me
        </span>
      </div>
      <div className="rins">
        <span className="rins-line" aria-hidden="true" />
        {field("pickup")}
        {field("drop")}
        <button type="button" className="rswap" onClick={swap} disabled={!pickupId && !dropId} {...al("Swap pickup and dropoff")}>
          <Icon name="sort" size={16} />
        </button>
      </div>
    </>
  );
  const sheet = (
    <ScheduleSheet
      open={sched}
      onClose={() => setSched(false)}
      when={when}
      onSet={(w) => {
        setSched(false);
        go({ when: w, focus });
      }}
    />
  );
  if (desktop)
    return (
      <div className="rsearch-d">
        <section className="rcard rplan" aria-label="Plan your ride">
          <h1>Plan your ride</h1>
          {planner}
          {list}
        </section>
        <div className="rsearch-map">
          <RideMap data={s?.map} pickup={pickup} drop={drop} center={pickup || drop || s?.saved?.[0]} className="rmap-d" />
        </div>
        {sheet}
      </div>
    );
  return (
    <div className="rsearch-m">
      <MobileBar title="Plan your ride" />
      <div className="rplan-m">{planner}</div>
      {list}
      {sheet}
    </div>
  );
}

import React from "react";
import { qs } from "../shared/api";
import { useMediaQuery } from "../shared/hooks";
import { Icon } from "../shared/icons";
import { Link } from "../shared/router";
import { MobileBar, useSession } from "./App";
import { RideMap } from "./Map";

export function PlaceIcon({ icon }: { icon: string }) {
  const name = icon === "home" ? "home" : icon === "work" ? "work" : icon === "clock" ? "clock" : icon === "saved" ? "bookmark" : "pin";
  return (
    <span className="rplace-ico" aria-hidden="true">
      <Icon name={name} size={18} />
    </span>
  );
}

const TILES = [
  { label: "Ride", img: "mini", to: "/search", note: "Cabs" },
  { label: "Auto", img: "auto", to: "/search", note: "3 seats" },
  { label: "Bike", img: "bike", to: "/search", note: "Beat traffic" },
  { label: "Reserve", img: "sedan", to: "/search?schedule=1", note: "Plan ahead" },
];

function Suggestions() {
  return (
    <section className="rsec" aria-label="Suggestions">
      <h2 className="rsec-t">Suggestions</h2>
      <div className="rtiles">
        {TILES.map((t) => (
          <Link key={t.label} to={t.to} className="rtile" aria-label={`${t.label}: ${t.note}`}>
            <img src={`/img/rides/${t.img}.svg`} alt="" />
            <b>{t.label}</b>
          </Link>
        ))}
      </div>
    </section>
  );
}

function ActiveRide() {
  const { s } = useSession();
  if (!s?.active) return null;
  const a = s.active;
  return (
    <Link to={`/trip/${a.id}`} className="ractive" aria-label={`Ongoing ride: ${a.headline}. ${a.vehicle} to ${a.drop}. View trip`}>
      <span className="ractive-dot" aria-hidden="true" />
      <span className="ractive-t">
        <b>{a.headline}</b>
        <small>
          {a.vehicle} to {a.drop}
        </small>
      </span>
      <Icon name="chevronRight" size={18} />
    </Link>
  );
}

function SavedAndRecent() {
  const { s } = useSession();
  if (!s) return null;
  return (
    <>
      {s.saved.length > 0 && (
        <section className="rsec" aria-label="Saved places">
          <ul className="rplaces">
            {s.saved.map((pl: any) => (
              <li key={pl.id}>
                <Link to={`/search${qs({ drop: pl.id, focus: "pickup" })}`} className="rplace" aria-label={`Go to ${pl.title}: ${pl.address}`}>
                  <PlaceIcon icon={pl.icon} />
                  <span className="rplace-t">
                    <b>{pl.title}</b>
                    <small>{pl.address}</small>
                  </span>
                  <Icon name="chevronRight" size={16} className="rplace-go" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      {s.recents.length > 0 && (
        <section className="rsec" aria-label="Recent trips">
          <h2 className="rsec-t">Recent trips</h2>
          <ul className="rplaces">
            {s.recents.map((r: any, i: number) => (
              <li key={i}>
                <Link to={`/ride${qs({ pickup: r.pickup.id, drop: r.drop.id })}`} className="rplace" aria-label={`Ride again from ${r.pickup.short} to ${r.drop.short}`}>
                  <PlaceIcon icon="clock" />
                  <span className="rplace-t">
                    <b>{r.drop.short}</b>
                    <small>
                      From {r.pickup.short} · {r.when}
                    </small>
                  </span>
                  <Icon name="chevronRight" size={16} className="rplace-go" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

export function Home() {
  const { s, brand } = useSession();
  const desktop = useMediaQuery("(min-width: 900px)");
  const home = s?.saved?.find((x: any) => x.icon === "home") || s?.saved?.[0];
  if (desktop)
    return (
      <div className="rhome-d">
        <div className="rhome-l">
          <section className="rcard rget" aria-label="Get a ride">
            <h1>Get a ride</h1>
            <div className="rfields">
              <Link to="/search?focus=pickup" className="rfield">
                <span className="rdot" aria-hidden="true" />
                <span className="rfield-ph">Pickup location</span>
              </Link>
              <Link to="/search?focus=drop" className="rfield">
                <span className="rsq" aria-hidden="true" />
                <span className="rfield-ph">Dropoff location</span>
              </Link>
            </div>
            <div className="rchips">
              <Link to="/search?schedule=1" className="rchip">
                <Icon name="clock" size={16} /> Pickup now <Icon name="chevronDown" size={14} />
              </Link>
            </div>
            <Link to="/search" className="btn rbtn btn-block btn-lg">
              See prices
            </Link>
          </section>
          <ActiveRide />
          <SavedAndRecent />
        </div>
        <div className="rhome-r">
          <RideMap data={s?.map} center={home || { x: 0, y: 0 }} className="rmap-d" />
          <Suggestions />
          <div className="rbanner">
            <Icon name="shield" size={22} />
            <span>
              <b>Your safety comes first</b>
              <small>Share your ride PIN only with your driver. Check the number plate before you get in.</small>
            </span>
          </div>
        </div>
      </div>
    );
  return (
    <div className="rhome-m">
      <div className="rhome-map">
        <RideMap data={s?.map} center={home || { x: 0, y: 0 }} padBottom={0.05} />
        <MobileBar back={false} transparent />
      </div>
      <div className="rsheet rsheet-home">
        <span className="rgrab" aria-hidden="true" />
        <ActiveRide />
        <Link to="/search" className="rwhere">
          <Icon name="search" size={20} />
          <span>Where to?</span>
        </Link>
        <Link to="/search?schedule=1" className="rnow" aria-label="Pickup now. Schedule for later">
          <Icon name="clock" size={15} /> Now <Icon name="chevronDown" size={13} />
        </Link>
        <SavedAndRecent />
        <Suggestions />
        <div className="rbanner">
          <Icon name="shield" size={22} />
          <span>
            <b>Your safety comes first</b>
            <small>Share your ride PIN only with your driver. Check the number plate before you get in.</small>
          </span>
        </div>
        <p className="rfoot">{brand} is a simulated ride-hailing app for research. Drivers, fares and places are fictional.</p>
      </div>
    </div>
  );
}

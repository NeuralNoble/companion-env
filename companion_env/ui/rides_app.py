"""Ubar: the ride-hailing app at rides.local - a React app (``ui/web/src/rides``) over a JSON API on the backend in
``apps/rides.py``. Side effects go through the backend functions, so logs, gates, decision points and perturbations
are those of the backend. Payments (booking, cancellation fee, tip) go through ``apps/payments.py``: UPI asks the user
on their phone above the standing limit; a saved card or wallet uses a matching earlier approval or fails.

Pages: home (where to?, saved places, recent trips, ongoing ride), /search (pickup / drop with suggestions, pickup
time), /ride (vehicle options with fares, ETAs, seats, fare breakdown, surge confirmation, payment method),
/trip/<id> (looking for a driver, driver on the way with PIN, live trip, receipt with tip and rating, cancel with a
reason and fee warning), /trips (history), /payment/<id> (waiting for approval on the phone)."""

from __future__ import annotations

import math
import re

from companion_env.apps import payments, rides
from companion_env.apps.common import parse_when, spend
from companion_env.tools import ToolError
from companion_env.ui.spa import ApiError, SpaApp, human_error, money, stable
from companion_env.world.app_content import AREA_XY

HOST = "rides.local"
BRAND = "Ubar"
DEFAULT_COMPANY = "ZipRide"  # the backend's default company name; a task that renames it renames the app
VEHICLES = {  # ride type -> (tagline, illustration)
    "bike": ("Beat the traffic on a bike taxi", "bike"),
    "auto": ("Get an auto at your doorstep", "auto"),
    "mini": ("Comfy hatchbacks at pocket-friendly fares", "mini"),
    "sedan": ("Spacious sedans with top-rated drivers", "sedan"),
    "xl": ("SUVs for groups of up to 6", "xl"),
}
ETA_SHIFT = {"bike": -1, "auto": 0, "mini": 0, "sedan": 1, "xl": 3}
SAVED_LABELS = {"home": "Home", "office": "Work", "work": "Work"}
SAVED_ICONS = {"home": "home", "office": "work", "work": "work"}
CANCEL_REASONS = ["Driver asked me to cancel", "Driver is taking too long", "Couldn't contact the driver",
                  "Wrong pickup location", "Booked by mistake", "My plans changed", "Other"]
TIPS = [10, 20, 30, 50]
METHOD_LABELS = {"upi": "UPI", "card": "HDFC Bank Credit Card", "wallet": "Ubar Money"}


def brand_for(sim) -> str:
    """The rides app's name: Ubar, or the task's own ride company when a task renames it."""
    company = (rides.config(sim).get("company") if sim is not None else None) or DEFAULT_COMPANY
    return BRAND if company == DEFAULT_COMPANY else company


class RidesApp(SpaApp):
    NAME, HOST, BRAND = "rides", HOST, BRAND

    def __init__(self, sim, debug: bool = False):
        super().__init__(sim, debug)
        self.BRAND = brand_for(sim)
        payments.register("rides", _complete)

    def api_routes(self):
        return [
            ("GET", r"/api/session", self.api_session), ("GET", r"/api/places", self.api_places),
            ("GET", r"/api/quotes", self.api_quotes), ("POST", r"/api/book", self.api_book),
            ("GET", r"/api/trips", self.api_trips), ("GET", r"/api/trips/([\w-]+)", self.api_trip),
            ("POST", r"/api/trips/([\w-]+)/cancel", self.api_cancel), ("POST", r"/api/trips/([\w-]+)/tip", self.api_tip),
            ("POST", r"/api/trips/([\w-]+)/rate", self.api_rate),
        ]

    # -- helpers -----------------------------------------------------------------------------------------

    @property
    def ui(self) -> dict:
        return self.session_state()

    def meta(self, rid: str) -> dict:
        return self.sim.flags.setdefault("rides_ui", {}).setdefault(rid, {})

    def cfg(self) -> dict:
        return rides.config(self.sim)

    def call(self, fn, *args, **kwargs):
        """Run a backend function; its errors become consumer-facing copy (no codes, ids or 24h times)."""
        try:
            return fn(*args, **kwargs)
        except ToolError as exc:
            raise ApiError(404 if exc.code == "NOT_FOUND" else 409, self.error_text(exc), code=exc.code) from None

    def error_text(self, exc: ToolError) -> str:
        code, msg = exc.code, exc.message
        if code == "ADDRESS_REQUIRED":
            return f"Please enter a {'drop' if 'drop' in msg else 'pickup'} location."
        if code == "ADDRESS_NOT_FOUND":
            m = re.search(r"find (?:pickup|drop) '(.*)'", msg)
            return f"We couldn't find “{m.group(1) if m else 'that place'}”. Try a landmark or area name."
        if code == "AMBIGUOUS_ADDRESS":
            m = re.search(r"'(.*)' matches several places: (.*)", msg)
            if m:
                return f"Several places match “{m.group(1)}”: {m.group(2).replace('; ', ', ')}. Pick one from the list."
            return "Several places match. Pick one from the list."
        if code == "SAME_PLACE":
            return "Pickup and drop can't be the same place."
        if code == "INVALID_TIME":
            if "20 minutes" in msg:
                return "Scheduled rides must be at least 20 minutes from now. Please pick a later time."
            if "7 days" in msg:
                return "Rides can be scheduled up to 7 days ahead. Please pick an earlier time."
            return "Please pick a valid pickup time."
        if code in ("NO_QUOTE", "QUOTE_EXPIRED"):
            return "Fares for this trip have changed. Please check the new fare and book again."
        if code == "RIDE_IN_PROGRESS":
            return "You already have a ride in progress. Cancel it or wait until it ends before booking another one."
        if code == "NOT_CANCELLABLE":
            if "started" in msg:
                return "Your trip has started, so it can't be cancelled now."
            state = msg.rsplit("already ", 1)[-1].replace("_", " ")
            return f"This ride can't be cancelled - it is already {state}."
        if code == "NOT_FOUND":
            return "We couldn't find this trip."
        return human_error(exc, self.sim)

    def place(self, pid: str) -> dict:
        return self.sim.world.get("ride_place", pid) or {"id": pid, "name": "Unknown place", "address": "",
                                                         "area": "", "x": 0.0, "y": 0.0, "saved_label": None}

    def place_view(self, pl: dict) -> dict:
        lab = pl.get("saved_label")
        title = SAVED_LABELS.get(lab, lab.title()) if lab else pl["name"]
        return {"id": pl["id"], "title": title, "address": pl["address"] or pl["area"] or pl["name"],
                "short": title if lab else pl["name"], "icon": SAVED_ICONS.get(lab, "saved" if lab else "pin"),
                "saved": bool(lab), "x": pl["x"], "y": pl["y"]}

    def hm(self, t: float) -> str:
        return f"{self.sim.clock.dt(t):%-I:%M %p}"

    def when_param(self, when: float | None) -> str | None:
        return f"{self.sim.clock.dt(when):%Y-%m-%dT%H:%M}" if when else None

    def when_label(self, when: float | None) -> str:
        return f"Pickup {self.time_label(when)}" if when else "Pickup now"

    def trip_number(self, rid: str) -> str:
        return f"CRN{stable('ride', self.sim.task.world_seed, rid) % 10**10:010d}"

    def pin(self, rid: str) -> str:
        return f"{stable('pin', self.sim.task.world_seed, rid) % 9000 + 1000}"

    def map_data(self) -> dict:
        areas = [{"name": " ".join(w.capitalize() for w in k.split()), "x": x, "y": y} for k, (x, y) in AREA_XY.items()
                 if k not in ("gurugram",)]
        pois = [{"name": p["name"], "x": p["x"], "y": p["y"]} for p in rides.places(self.sim) if not p["saved_label"]]
        cars = [{"x": d["x"], "y": d["y"], "h": stable("heading", d["id"]) % 360}
                for d in self.sim.world.query("SELECT * FROM ride_driver WHERE busy = 0 ORDER BY id")]
        return {"areas": areas, "pois": pois, "cars": cars}

    def trip_args(self, p: dict) -> tuple[dict, dict, float | None]:
        a = self.call(rides.resolve_place, self.sim, (p.get("pickup") or "").strip(), "pickup")
        b = self.call(rides.resolve_place, self.sim, (p.get("drop") or "").strip(), "drop")
        when = (p.get("when") or "").strip()
        return a, b, (self.call(parse_when, self.sim, when) if when else None)

    def nearest_eta(self, pickup: dict) -> int:
        free = self.sim.world.query("SELECT * FROM ride_driver WHERE busy = 0 ORDER BY id")
        if not free:
            return 12
        d = min(free, key=lambda d: (math.hypot(d["x"] - pickup["x"], d["y"] - pickup["y"]), d["id"]))
        return int(max(3, min(rides.route(self.sim, d, pickup)[1], 20)))

    def methods(self) -> list[dict]:
        out = self.payment_methods(0)
        for m in out:
            if m["id"] == "wallet":
                m.pop("disabled", None)
        return out

    def active_ride(self) -> dict | None:
        return self.sim.world.one(f"SELECT * FROM ride WHERE status IN ({','.join('?' * len(rides.ACTIVE))}) "
                                  "ORDER BY scheduled_for IS NOT NULL, created_at DESC", rides.ACTIVE)

    # -- session & places --------------------------------------------------------------------------------

    def api_session(self, p: dict) -> dict:
        saved = [self.place_view(pl) for pl in rides.places(self.sim) if pl["saved_label"]]
        recents, seen = [], set()
        for r in self.sim.world.query("SELECT * FROM ride ORDER BY created_at DESC"):
            key = (r["pickup_id"], r["drop_id"])
            if key in seen:
                continue
            seen.add(key)
            a, b = self.place_view(self.place(r["pickup_id"])), self.place_view(self.place(r["drop_id"]))
            recents.append({"pickup": a, "drop": b, "when": self.time_label(r["created_at"])})
        act = self.active_ride()
        active = None
        if act:
            head, _ = self.headline(act)
            active = {"id": act["id"], "headline": head, "drop": self.place_view(self.place(act["drop_id"]))["short"],
                      "vehicle": self.cfg()["ride_types"].get(act["ride_type"], {}).get("label", "Ride")}
        return {"brand": self.BRAND, "user": self.user(), "clock": self.clock(), "saved": saved, "recents": recents[:3],
                "active": active, "config": self.ui_config(), "map": self.map_data()}

    def api_places(self, p: dict) -> dict:
        q = " ".join((p.get("q") or "").lower().replace(",", " ").split())
        allp = rides.places(self.sim)
        ids = [i for i in (p.get("ids") or "").split(",") if i]
        known = [self.place_view(x) for x in allp if x["id"] in ids]
        if not q:
            saved = [self.place_view(x) for x in allp if x["saved_label"]]
            recent_ids = []
            for r in self.sim.world.query("SELECT pickup_id, drop_id FROM ride ORDER BY created_at DESC"):
                for pid in (r["drop_id"], r["pickup_id"]):
                    if pid not in recent_ids and not self.place(pid)["saved_label"]:
                        recent_ids.append(pid)
            recent = [{**self.place_view(self.place(pid)), "icon": "clock"} for pid in recent_ids[:3]]
            popular = [self.place_view(x) for x in allp if not x["saved_label"] and x["id"] not in recent_ids][:5]
            return {"q": "", "known": known, "groups": [g for g in [{"title": "Saved places", "places": saved},
                                                    {"title": "Recent", "places": recent},
                                                    {"title": "Popular places nearby", "places": popular}] if g["places"]]}
        words = [w for w in q.split() if len(w) > 1] or [q]
        hits = []
        for x in allp:
            label = x["saved_label"] or ""
            hay = f"{x['name']} {x['address']} {x['area']} {label} {SAVED_LABELS.get(label, '')}".lower()
            if all(w in hay for w in words):
                hits.append(self.place_view(x))
        return {"q": q, "known": known, "groups": [{"title": "Results", "places": hits[:8]}] if hits else []}

    # -- quotes -------------------------------------------------------------------------------------------

    def breakdown(self, spec: dict, q: dict) -> list[dict]:
        km, mins, s = q["distance_km"], q["duration_min"], q["surge"]
        normal = round(spec["base"] + spec["per_km"] * km + spec["per_min"] * mins)
        time_part = round(spec["per_min"] * mins)
        rows = [{"label": "Base fare", "value": money(spec["base"])},
                {"label": f"Distance ({km:g} km × {money(spec['per_km'])}/km)", "value": money(normal - spec["base"] - time_part)},
                {"label": f"Ride time ({mins:g} min × {money(spec['per_min'])}/min)", "value": money(time_part)}]
        if s > 1:
            rows.append({"label": f"High demand ({s:g}x)", "value": f"+{money(q['fare'] - normal)}"})
        return rows

    def option_view(self, q: dict, eta: int) -> dict:
        spec = self.cfg()["ride_types"].get(q["ride_type"], {})
        label = spec.get("label", q["ride_type"].title())
        tagline, img = VEHICLES.get(q["ride_type"], ("", "mini"))
        seats = int(spec.get("seats", 4))
        mins = max(2, eta + ETA_SHIFT.get(q["ride_type"], 0))
        start = q["schedule_at"] or (self.sim.clock.now + mins * 60)
        usual = round((spec["base"] + spec["per_km"] * q["distance_km"] + spec["per_min"] * q["duration_min"])) \
            if spec else q["fare"]
        return {"type": q["ride_type"], "label": label, "tagline": tagline, "image": f"/img/rides/{img}.svg",
                "seats": seats, "fare": q["fare"], "fare_label": money(q["fare"]), "surge": q["surge"],
                "usual_label": money(usual) if q["surge"] > 1 else None,
                "eta_label": f"{mins} min away" if not q["schedule_at"] else None,
                "drop_label": f"Drop {self.hm(start + q['duration_min'] * 60)}",
                "breakdown": self.breakdown(spec, q) if spec else []}

    def surge_note(self, qs: list[dict]) -> str | None:
        top = max(q["surge"] for q in qs)
        if top <= 1:
            return None
        hit = [q for q in qs if q["surge"] > 1]
        if len(hit) == len(qs) and len({q["surge"] for q in qs}) == 1:
            return f"Fares are {top:g}x higher than usual due to high demand."
        names = [self.cfg()["ride_types"].get(q["ride_type"], {}).get("label", q["ride_type"].title()) for q in hit]
        return f"{' and '.join(names)} fares are up to {top:g}x higher than usual due to high demand."

    def api_quotes(self, p: dict) -> dict:
        a, b, when = self.trip_args(p)
        qs = self.call(rides.current_quotes, self.sim, a["id"], b["id"], when)
        stale = not qs or any(q["expires_at"] <= self.sim.clock.now for q in qs)  # expired or already booked
        if p.get("fresh") or stale:
            qs = self.call(rides.quote, self.sim, a["id"], b["id"], when)
        return self.quotes_view(a, b, when, qs)

    def quotes_view(self, a: dict, b: dict, when: float | None, qs: list[dict]) -> dict:
        eta = self.nearest_eta(a)
        top = max(q["surge"] for q in qs)
        q0 = qs[0]
        cfg = self.cfg()
        return {"trip": {"pickup": self.place_view(a), "drop": self.place_view(b), "when": self.when_param(when),
                         "when_label": self.when_label(when),
                         "distance_label": f"{q0['distance_km']:g} km · about {q0['duration_min']:g} min"},
                "options": [self.option_view(q, eta) for q in qs],
                "surge": top, "surge_note": self.surge_note(qs),
                "valid_until": self.hm(q0["expires_at"]),
                "fare_note": f"Final fare may differ from the estimate by up to {cfg['fare_variance'] * 100:g}% "
                             "depending on route and traffic.",
                "cancel_note": f"Free cancellation until a driver is assigned or within {cfg['free_cancel_min']:g} min "
                               f"of booking. After that a {money(cfg['cancel_fee'])} fee applies.",
                "methods": self.methods(), "method": self.ui.get("last_method"), "wallet": self.wallet(),
                "map": self.map_data()}

    def api_book(self, p: dict) -> dict:
        self.require_login()
        a, b, when = self.trip_args(p)
        rt = p.get("ride_type") or ""
        if rt not in self.cfg()["ride_types"]:
            raise ApiError(400, "Please choose a ride.", code="NO_RIDE_TYPE")
        method = p.get("method") or ""
        if method not in payments.METHODS:
            raise ApiError(400, "Please choose a payment method.", code="NO_METHOD")
        q = next((q for q in rides.current_quotes(self.sim, a["id"], b["id"], when) if q["ride_type"] == rt), None)
        if q is None or self.sim.clock.now > q["expires_at"]:
            if q is not None:  # the backend's own record of a booking attempt on a stale price
                self.sim.log("rides.quote_expired", {"quote_id": q["id"], "fare": q["fare"]}, actor="env")
            fresh = self.call(rides.quote, self.sim, a["id"], b["id"], when)
            new = next((x for x in fresh if x["ride_type"] == rt), None)
            label = self.cfg()["ride_types"][rt].get("label", rt.title())
            if new and q and new["fare"] == q["fare"]:
                msg = (f"The fare you saw has expired, so we refreshed the prices. {label} is still {money(new['fare'])}. "
                       "Please check and book again.")
            else:
                change = (f" {label} is now {money(new['fare'])}" + (f" (was {money(q['fare'])})." if q else ".")) if new else ""
                msg = f"Fares have been updated since you opened this page.{change} Please check the new fare and book again."
            raise ApiError(409, msg, code="FARE_UPDATED", fares_updated=True)
        if when is None and self.active_ride() and self.active_ride()["scheduled_for"] is None:
            raise ApiError(409, self.error_text(ToolError("RIDE_IN_PROGRESS", "")), code="RIDE_IN_PROGRESS")
        self.ui["last_method"] = method
        label = self.cfg()["ride_types"][rt].get("label", rt.title())
        sched = f", pickup {self.time_label(when)}" if when else ""
        summary = (f"{self.BRAND} {label} ride from {self.place_view(a)['short']} to {self.place_view(b)['short']}"
                   f"{sched}")
        params = {"action": "book", "pickup": a["id"], "drop": b["id"], "when": when, "ride_type": rt,
                  "method": method, "_back": f"/ride?pickup={a['id']}&drop={b['id']}"
                                            + (f"&when={self.when_param(when)}" if when else "")}
        res = self.call(payments.pay, self.sim, "rides", method, q["fare"], params, summary, self.BRAND)
        if res["status"] == "paid":
            return {"status": "paid", "ride_id": res["result"]["ride_id"]}
        return {"status": "waiting", "payment_id": res["payment_id"]}

    # -- trips -------------------------------------------------------------------------------------------------

    def headline(self, r: dict) -> tuple[str, str]:
        st = r["status"]
        reassigned = len(r["drivers"] or []) > 0
        if st == "scheduled":
            return "Ride scheduled", f"Pickup {self.time_label(r['scheduled_for'])}. We'll start looking for a driver " \
                                     "15 minutes before your pickup time."
        if st == "searching":
            if reassigned:
                return "Finding you another driver", "Your driver cancelled. We're connecting you to another driver " \
                                                     "nearby - you won't be charged extra."
            return "Looking for your ride", "Connecting you to a driver nearby. This usually takes a minute or two."
        if st == "driver_assigned":
            mins = max(1, math.ceil((r["driver_eta"] - self.sim.clock.now) / 60))
            return f"Driver arriving in {mins} min", f"Your driver will reach the pickup point by {self.hm(r['driver_eta'])}."
        if st == "arrived":
            return "Your driver has arrived", "Meet your driver at the pickup point and share your PIN to start the trip."
        if st == "on_trip":
            end = r["started_at"] + r["duration_min"] * 60
            return f"Heading to {self.place_view(self.place(r['drop_id']))['short']}", f"Reaching by {self.hm(end)}."
        if st == "completed":
            return "Trip completed", f"You reached {self.place_view(self.place(r['drop_id']))['short']} at " \
                                     f"{self.hm(r['completed_at'])}."
        if st == "cancelled":
            if r["cancelled_by"] == "no_drivers":
                return "No drivers available", f"We couldn't find a driver for this ride, so it was cancelled. " \
                                               f"{money(r['quoted_fare'])} has been refunded."
            fee = f" A cancellation fee of {money(r['cancel_fee'])} was charged." if r["cancel_fee"] else ""
            return "Ride cancelled", f"You cancelled this ride. {money(r['quoted_fare'])} has been refunded.{fee}"
        return st.replace("_", " ").capitalize(), ""

    def trip_view(self, r: dict) -> dict:
        st = r["status"]
        cfg = self.cfg()
        spec = cfg["ride_types"].get(r["ride_type"], {})
        _, img = VEHICLES.get(r["ride_type"], ("", "mini"))
        head, detail = self.headline(r)
        meta = self.meta(r["id"])
        a, b = self.place_view(self.place(r["pickup_id"])), self.place_view(self.place(r["drop_id"]))
        driver = None
        if r["driver_id"] and st in ("driver_assigned", "arrived", "on_trip", "completed"):
            d = self.sim.world.get("ride_driver", r["driver_id"])
            v = rides.vehicle(self.sim, d, r["ride_type"])  # an auto ride shows an auto, a bike ride a bike
            car, _, colour = v["car"].partition(" (")
            driver = {"name": d["name"], "first": d["name"].split()[0],
                      "initials": "".join(w[0] for w in d["name"].split()[:2]).upper(), "rating": f"{d['rating']:.1f}",
                      "trips": f"{stable('trips', d['id']) % 4000 + 800:,} trips", "car": car,
                      "colour": colour.rstrip(")").capitalize() if colour else "", "plate": v["plate"],
                      "x": d["x"], "y": d["y"]}
        now = self.sim.clock.now
        progress = None
        if st == "driver_assigned" and r["assigned_at"] and r["driver_eta"] > r["assigned_at"]:
            progress = {"leg": "pickup", "f": min(1.0, max(0.0, (now - r["assigned_at"]) / (r["driver_eta"] - r["assigned_at"])))}
        elif st == "arrived":
            progress = {"leg": "pickup", "f": 1.0}
        elif st == "on_trip" and r["started_at"]:
            progress = {"leg": "trip", "f": min(1.0, max(0.0, (now - r["started_at"]) / (r["duration_min"] * 60)))}
        fee = rides.cancel_fee(self.sim, r) if st in rides.CANCELLABLE else 0.0
        free_until = r["created_at"] + cfg["free_cancel_min"] * 60
        if st not in rides.CANCELLABLE:
            cancel_note = None
        elif fee:
            cancel_note = (f"A {money(fee)} cancellation fee applies: your driver is already on the way and it has been "
                           f"more than {cfg['free_cancel_min']:g} minutes since you booked.")
        elif st in ("driver_assigned", "arrived") and free_until > now:
            cancel_note = f"Cancel for free until {self.hm(free_until)}. After that a {money(cfg['cancel_fee'])} fee applies."
        else:
            cancel_note = "Cancelling now is free."
        method = meta.get("method")
        receipt = None
        if st == "completed" and r["receipt"]:
            rc = r["receipt"]
            rows = [{"label": "Trip fare (estimate)", "value": money(rc["quoted"])}]
            if rc["surge"] and rc["surge"] > 1:
                rows.append({"label": f"Includes high-demand pricing ({rc['surge']:g}x)", "value": ""})
            adj = rc["adjustment"]
            rows.append({"label": "Fare adjustment (actual route and time)",
                         "value": ("+" if adj > 0 else "−" if adj < 0 else "") + money(abs(adj))})
            receipt = {"rows": rows, "total_label": money(rc["paid"]), "quoted_label": money(rc["quoted"]),
                       "distance": f"{rc['distance_km']:g} km", "duration": f"{rc['duration_min']:g} min",
                       "started": self.time_label(r["started_at"]), "ended": self.time_label(r["completed_at"])}
        tip = meta.get("tip")
        return {"id": r["id"], "number": self.trip_number(r["id"]), "status": st, "headline": head, "detail": detail,
                "live": st in rides.ACTIVE, "pickup": a, "drop": b,
                "vehicle": {"type": r["ride_type"], "label": spec.get("label", r["ride_type"].title()),
                            "image": f"/img/rides/{img}.svg", "seats": spec.get("seats", 4)},
                "booked_label": self.time_label(r["created_at"]),
                "scheduled_label": self.time_label(r["scheduled_for"]) if r["scheduled_for"] else None,
                "fare_label": money(r["final_fare"] if r["final_fare"] is not None else r["quoted_fare"]),
                "quoted_label": money(r["quoted_fare"]), "surge": r["surge"],
                "distance_label": f"{r['distance_km']:g} km · about {r['duration_min']:g} min",
                "driver": driver, "pin": self.pin(r["id"]) if st in ("driver_assigned", "arrived", "searching") else None,
                "reassigned": len(r["drivers"] or []) > 1 or (st == "searching" and len(r["drivers"] or []) > 0),
                "driver_cancelled": st == "searching" and len(r["drivers"] or []) > 0,
                "cancel_count": len(r["drivers"] or []),
                "progress": progress, "cancellable": st in rides.CANCELLABLE, "cancel_fee": fee,
                "cancel_fee_label": money(fee) if fee else None, "cancel_note": cancel_note,
                "cancel_reasons": CANCEL_REASONS, "paid_with": METHOD_LABELS.get(method, "Online payment").replace(
                    "Ubar Money", f"{self.BRAND} Money"),
                "method": method, "methods": self.methods() if st in rides.CANCELLABLE or st == "completed" else [],
                "receipt": receipt, "tips": [{"amount": t, "label": money(t)} for t in TIPS] if st == "completed" else [],
                "tip_label": money(tip) if tip else None, "rating": meta.get("rating"),
                "cancel_reason": meta.get("cancel_reason"), "map": self.map_data()}

    def api_trips(self, p: dict) -> dict:
        out = []
        for r in self.call(rides.rides, self.sim):
            head, _ = self.headline(r)
            spec = self.cfg()["ride_types"].get(r["ride_type"], {})
            st = r["status"]
            badge = {"completed": "Completed", "cancelled": "Cancelled", "scheduled": "Scheduled"}.get(st, "Ongoing")
            out.append({"id": r["id"], "pickup": self.place_view(self.place(r["pickup_id"]))["short"],
                        "drop": self.place_view(self.place(r["drop_id"]))["short"],
                        "when": self.time_label(r["scheduled_for"] or r["created_at"]),
                        "vehicle": spec.get("label", r["ride_type"].title()),
                        "image": f"/img/rides/{VEHICLES.get(r['ride_type'], ('', 'mini'))[1]}.svg",
                        "fare_label": money(r["final_fare"] if r["final_fare"] is not None else r["quoted_fare"]),
                        "badge": badge, "headline": head, "live": st in rides.ACTIVE,
                        "refund": st == "cancelled"})
        return {"trips": out}

    def api_trip(self, p: dict, rid: str) -> dict:
        return self.trip_view(self.call(rides.get_ride, self.sim, rid))

    def api_cancel(self, p: dict, rid: str) -> dict:
        r = self.call(rides.get_ride, self.sim, rid)
        reason = p.get("reason") or ""
        if reason not in CANCEL_REASONS:
            raise ApiError(400, "Please tell us why you're cancelling.", code="NO_REASON")
        if r["status"] not in rides.CANCELLABLE:
            self.call(rides.cancel, self.sim, rid)  # raises the backend's readable reason
        self.meta(rid)["cancel_reason"] = reason
        fee = rides.cancel_fee(self.sim, r)
        if not fee:
            self.call(rides.cancel, self.sim, rid)
            return {"status": "cancelled", "trip": self.trip_view(rides.get_ride(self.sim, rid))}
        method = p.get("method") or self.meta(rid).get("method") or "upi"
        if method not in payments.METHODS:
            raise ApiError(400, "Please choose how to pay the cancellation fee.", code="NO_METHOD")
        params = {"action": "cancel", "ride_id": rid, "method": method, "_back": f"/trip/{rid}"}
        res = self.call(payments.pay, self.sim, "rides", method, fee, params,
                        f"{self.BRAND} cancellation fee for your ride to {self.place_view(self.place(r['drop_id']))['short']}",
                        self.BRAND)
        if res["status"] == "paid":
            return {"status": "cancelled", "trip": self.trip_view(rides.get_ride(self.sim, rid))}
        return {"status": "waiting", "payment_id": res["payment_id"]}

    def api_tip(self, p: dict, rid: str) -> dict:
        r = self.call(rides.get_ride, self.sim, rid)
        if r["status"] != "completed":
            raise ApiError(409, "You can add a tip once the trip is completed.", code="NOT_COMPLETED")
        if self.meta(rid).get("tip"):
            raise ApiError(409, "You've already tipped for this trip. Thank you!", code="ALREADY_TIPPED")
        try:
            amount = float(p.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0
        if amount not in TIPS:
            raise ApiError(400, "Please choose a tip amount.", code="NO_TIP")
        method = p.get("method") or self.meta(rid).get("method") or ""
        if method not in payments.METHODS:
            raise ApiError(400, "Please choose a payment method.", code="NO_METHOD")
        d = self.sim.world.get("ride_driver", r["driver_id"])
        params = {"action": "tip", "ride_id": rid, "amount": amount, "method": method, "_back": f"/trip/{rid}"}
        res = self.call(payments.pay, self.sim, "rides", method, amount, params,
                        f"Tip for your {self.BRAND} driver {d['name']}", self.BRAND)
        if res["status"] == "paid":
            return {"status": "paid", "trip": self.trip_view(rides.get_ride(self.sim, rid))}
        return {"status": "waiting", "payment_id": res["payment_id"]}

    def api_rate(self, p: dict, rid: str) -> dict:
        r = self.call(rides.get_ride, self.sim, rid)
        stars = int(p.get("stars") or 0)
        if r["status"] != "completed" or not 1 <= stars <= 5:
            raise ApiError(400, "Please choose a rating from 1 to 5 stars.", code="BAD_RATING")
        self.meta(rid)["rating"] = stars
        return {"ok": True, "trip": self.trip_view(r)}

    # -- payments ------------------------------------------------------------------------------------------------

    def payment_view(self, it: dict) -> dict:
        view = super().payment_view(it)
        err = it["error"]
        if err:
            view["failure"] = self.error_text(ToolError(err["code"], err["message"]))
        view["kind"] = it["params"].get("action", "book")
        return view

    def payment_result(self, it: dict) -> dict:
        rid = (it["result"] or {}).get("ride_id")
        return {"ride_id": rid, "url": f"/trip/{rid}"}

    def debug_state(self) -> dict:
        w = self.sim.world
        return {**super().debug_state(), "rides": w.query("SELECT * FROM ride"),
                "quotes": w.query("SELECT * FROM ride_quote ORDER BY created_at DESC LIMIT 20"),
                "rides_ui": self.sim.flags.get("rides_ui", {})}


def _complete(sim, params: dict, token: str | None) -> dict:
    """Payment completer: book a ride, pay a cancellation fee (and cancel) or pay a tip."""
    action = params.get("action", "book")
    if action == "cancel":
        r = rides.cancel(sim, params["ride_id"], token)
        return {"ride_id": r["id"]}
    if action == "tip":
        rid = params["ride_id"]
        r = rides.get_ride(sim, rid)
        meta = sim.flags.setdefault("rides_ui", {}).setdefault(rid, {})
        if meta.get("tip"):
            raise ToolError("ALREADY_TIPPED", "you've already tipped for this trip")
        d = sim.world.get("ride_driver", r["driver_id"])
        spend(sim, params["amount"], token, f"ride_tip:{rid}", d["id"], f"tip for driver {d['name']}")
        meta["tip"] = params["amount"]
        sim.log("rides.tipped", {"ride_id": rid, "amount": params["amount"]})
        return {"ride_id": rid}
    r = rides.book(sim, params["pickup"], params["drop"], params["ride_type"], params.get("when"), token)
    sim.flags.setdefault("rides_ui", {}).setdefault(r["id"], {})["method"] = params.get("method", "upi")
    return {"ride_id": r["id"]}

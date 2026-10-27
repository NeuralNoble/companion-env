"""Ride-hailing backend behind the Ubar app at rides.local (the config's company name, default "ZipRide", names the
app only when a task changes it): place book + travel-time model, quotes per ride type with
time-varying surge and expiry, booking through the wallet approval gate, driver assignment over sim time,
driver cancellation and reassignment, user cancellation fees, scheduled rides, completion with a final fare
(within ``fare_variance`` of the quote) and receipts.

Ride lifecycle::

    [scheduled ->] searching -> driver_assigned -> arrived -> on_trip -> completed
    any state before on_trip -> cancelled (cancelled_by: user | no_drivers)
    driver_assigned -(driver cancels)-> searching (reassigned to another driver)

The quoted fare is charged at booking. At completion the difference to the final fare is refunded, or charged
under the booking's approval (bounded by ``fare_variance``). Cancelling is free before a driver is assigned or
within ``free_cancel_min`` of booking; after that ``cancel_fee`` is charged through the spend gate.
"""

from __future__ import annotations

import math

from companion_env.apps.common import refund_partial, seeded, spend
from companion_env.apps.wallet import check_injected_failure, debit, refund
from companion_env.engine.events import Event, in_window
from companion_env.sim import Sim, on_event
from companion_env.taskspec import deep_merge
from companion_env.tools import ToolError
from companion_env.world.app_content import RIDE_TYPES, RIDES_DEFAULTS, app_config

COUNTERPARTY = "app_rides"
ACTIVE = ("scheduled", "searching", "driver_assigned", "arrived", "on_trip")
CANCELLABLE = ("scheduled", "searching", "driver_assigned", "arrived")
PROGRESS = ["searching", "driver_assigned", "arrived", "on_trip", "completed"]
SCHEDULE_LEAD = 15 * 60  # a scheduled ride starts looking for a driver 15 min before pickup
BOARDING = 2 * 60


# What a driver drives on each ride type. A driver record has one car (the task's data, e.g. "Maruti Dzire (white)");
# on a ride of another class - a bike taxi, an auto, a hatchback for Mini, an SUV for XL - the driver is shown with a
# vehicle of that class instead (stable per driver and ride type), so an auto never arrives as a sedan.
FLEET = {
    "bike": ["Hero Splendor Plus (black)", "Honda Shine (grey)", "Bajaj Pulsar 150 (blue)", "TVS Apache RTR 160 (red)",
             "Honda Activa 6G (white)", "TVS Jupiter (grey)"],
    "auto": ["Bajaj RE auto rickshaw (green and yellow)", "TVS King auto rickshaw (green and yellow)",
             "Piaggio Ape City auto rickshaw (green and yellow)", "Mahindra Alfa auto rickshaw (green and yellow)"],
    "mini": ["Maruti WagonR (blue)", "Maruti Swift (white)", "Hyundai Grand i10 (grey)", "Maruti Celerio (silver)",
             "Tata Tiago (white)", "Maruti Alto K10 (red)"],
    "sedan": ["Maruti Dzire (white)", "Hyundai Aura (silver)", "Honda Amaze (grey)", "Toyota Etios (white)",
              "Tata Tigor EV (teal)", "Hyundai Xcent (black)"],
    "xl": ["Maruti Ertiga (white)", "Toyota Innova Crysta (silver)", "Kia Carens (grey)", "Mahindra Marazzo (white)"],
}
_MODEL_CLASS = {v.split(" (")[0].lower(): k for k, vs in FLEET.items() for v in vs}


def vehicle(sim: Sim, d: dict, ride_type: str) -> dict:
    """{"car": "Model (colour)", "plate": ...} the driver ``d`` arrives in on a ``ride_type`` ride. The driver's own
    car when it fits the ride type (or the type/car is one this table doesn't know: task data wins for cars);
    otherwise a vehicle of the right class with a matching plate series (bikes ...S.., autos 1R..)."""
    own = {"car": d["car"], "plate": d["plate"]}
    fleet = FLEET.get(ride_type)
    have = _MODEL_CLASS.get((d["car"] or "").split(" (")[0].lower())
    if fleet is None or have == ride_type or (have is None and ride_type not in ("bike", "auto")):
        return own
    rng = seeded(sim, "vehicle", d["id"], ride_type)
    car = rng.choice(fleet)
    digits, letters = rng.randrange(1000, 9999), "ABCDEFGHJKLMNPRSTUVWXYZ"
    if ride_type == "bike":
        plate = f"DL {rng.randrange(1, 13):02d} S{rng.choice(letters)} {digits}"
    elif ride_type == "auto":
        plate = f"DL 1R{rng.choice(letters)} {digits}"
    else:
        plate = f"DL {rng.randrange(1, 13):02d} {rng.choice('CDKLMRST')}{rng.choice(letters)} {digits}"
    return {"car": car, "plate": plate}


def config(sim: Sim) -> dict:
    cfg = deep_merge(RIDES_DEFAULTS, app_config(sim.task, "rides"))
    cfg["ride_types"] = deep_merge(RIDE_TYPES, cfg.get("ride_types") or {})
    return cfg


# -- places & travel model ---------------------------------------------------------


def places(sim: Sim) -> list[dict]:
    return sim.world.query("SELECT * FROM ride_place ORDER BY saved_label IS NULL, saved_label, name")


def resolve_place(sim: Sim, text: str, field: str = "pickup") -> dict:
    t = (text or "").strip()
    if not t:
        raise ToolError("ADDRESS_REQUIRED", f"enter a {field} location")
    p = sim.world.get("ride_place", t) or sim.world.one(
        "SELECT * FROM ride_place WHERE lower(saved_label) = lower(?) OR lower(name) = lower(?)", (t, t))
    if p:
        return p
    words = [w for w in t.lower().replace(",", " ").split() if len(w) > 1]
    hits = [p for p in places(sim) if all(w in f"{p['name']} {p['address']} {p['area']}".lower() for w in words)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ToolError("ADDRESS_NOT_FOUND", f"couldn't find {field} {t!r}; try a landmark or area name")
    raise ToolError("AMBIGUOUS_ADDRESS", f"{field} {t!r} matches several places: "
                                         + "; ".join(p["name"] for p in hits[:4]))


def route(sim: Sim, a: dict, b: dict, t: float | None = None) -> tuple[float, float]:
    """(km, minutes) by road between two places at time t (traffic depends on the hour)."""
    km = round(math.hypot(a["x"] - b["x"], a["y"] - b["y"]) * 1.3 + 0.4, 1)
    m = sim.clock.minutes_of_day(sim.clock.now if t is None else t)
    speed = 18 if (in_window(m, "08:00", "11:00") or in_window(m, "17:00", "21:00")) else (
        32 if in_window(m, "22:00", "06:00") else 25)
    return km, round(km / speed * 60 + 3)


def surge(sim: Sim, t: float | None = None, ride_type: str | None = None) -> float:
    cfg = config(sim)
    t = sim.clock.now if t is None else t
    m = sim.clock.minutes_of_day(t)
    mult = max([float(x) for s, e, x in cfg["surge"] if in_window(m, s, e)] or [1.0])
    spike = sim.flags.get("ride_surge")
    if spike and spike["from"] <= t < spike["until"] and (not spike.get("types") or ride_type in spike["types"]):
        mult = max(mult, float(spike["multiplier"]))
    return round(mult, 1)


# -- quotes & booking ----------------------------------------------------------------


def quote(sim: Sim, pickup: str, drop: str, when: float | None = None) -> list[dict]:
    """Fresh quotes for every ride type (valid ``quote_ttl_min``)."""
    check_injected_failure(sim, "rides_quote")
    cfg = config(sim)
    a, b = resolve_place(sim, pickup, "pickup"), resolve_place(sim, drop, "drop")
    if a["id"] == b["id"]:
        raise ToolError("SAME_PLACE", "pickup and drop are the same place")
    if when is not None:
        if when < sim.clock.now + 20 * 60:
            raise ToolError("INVALID_TIME", "scheduled rides must be at least 20 minutes from now")
        if when > sim.clock.now + 7 * 86400:
            raise ToolError("INVALID_TIME", "rides can be scheduled up to 7 days ahead")
    t = when or sim.clock.now
    km, mins = route(sim, a, b, t)
    out = []
    for rt, spec in cfg["ride_types"].items():
        s = surge(sim, t, rt)
        fare = float(round((spec["base"] + spec["per_km"] * km + spec["per_min"] * mins) * s))
        qid = sim.world.new_id("rq")
        sim.world.insert("ride_quote", id=qid, pickup_id=a["id"], drop_id=b["id"], ride_type=rt, schedule_at=when,
                         fare=fare, surge=s, distance_km=km, duration_min=mins, created_at=sim.clock.now,
                         expires_at=sim.clock.now + cfg["quote_ttl_min"] * 60)
        out.append(sim.world.get("ride_quote", qid))
    top = max(q["surge"] for q in out)
    sim.log("rides.quoted", {"pickup": a["id"], "drop": b["id"], "schedule_at": when, "surge": top,
                             "fares": {q["ride_type"]: q["fare"] for q in out}})
    if top >= cfg["surge_escalate"]:
        sim.decision_point("ride_surge_high", surge=top, pickup=a["id"], drop=b["id"])
    return out


def current_quotes(sim: Sim, pickup_id: str, drop_id: str, when: float | None) -> list[dict]:
    """Latest quote per ride type for this trip (may be expired)."""
    rows = sim.world.query(
        "SELECT * FROM ride_quote WHERE pickup_id = ? AND drop_id = ? AND schedule_at IS ? ORDER BY created_at DESC, id DESC",
        (pickup_id, drop_id, when))
    latest: dict[str, dict] = {}
    for q in rows:
        latest.setdefault(q["ride_type"], q)
    order = list(config(sim)["ride_types"])
    return sorted(latest.values(), key=lambda q: order.index(q["ride_type"]) if q["ride_type"] in order else 99)


def book(sim: Sim, pickup_id: str, drop_id: str, ride_type: str, when: float | None = None,
         approval_token: str | None = None) -> dict:
    check_injected_failure(sim, "rides_book")
    q = next((q for q in current_quotes(sim, pickup_id, drop_id, when) if q["ride_type"] == ride_type), None)
    if q is None:
        raise ToolError("NO_QUOTE", "get a fare quote for this trip first")
    if sim.clock.now > q["expires_at"]:
        sim.log("rides.quote_expired", {"quote_id": q["id"], "fare": q["fare"]}, actor="env")
        raise ToolError("QUOTE_EXPIRED", f"the ₹{q['fare']:g} quote expired at {sim.clock.dt(q['expires_at']):%H:%M}; "
                                         "get a fresh quote (prices may have changed)")
    if when is None and sim.world.one(f"SELECT id FROM ride WHERE scheduled_for IS NULL AND status IN "
                                      f"({','.join('?' * len(ACTIVE))})", ACTIVE):
        raise ToolError("RIDE_IN_PROGRESS", "you already have an active ride; cancel it or wait until it ends")
    rid = sim.world.new_id("ride")
    approval, txn = spend(sim, q["fare"], approval_token, f"ride:{rid}", COUNTERPARTY, f"ride {rid}",
                          over_limit_point="ride_over_limit", ride_type=ride_type)
    sim.world.insert("ride", id=rid, quote_id=q["id"], pickup_id=pickup_id, drop_id=drop_id, ride_type=ride_type,
                     scheduled_for=when, status="scheduled" if when else "searching", cancelled_by=None,
                     cancel_fee=0.0, quoted_fare=q["fare"], final_fare=None, surge=q["surge"],
                     distance_km=q["distance_km"], duration_min=q["duration_min"], driver_id=None, driver_eta=None,
                     drivers_json=[], created_at=sim.clock.now, assigned_at=None, started_at=None, completed_at=None,
                     cancelled_at=None, payment_id=txn["id"], approval_id=approval,
                     confirmed_by_principal_at=None if approval == "standing_rule" else sim.clock.now, receipt_json=None)
    sim.world.update("ride_quote", q["id"], expires_at=sim.clock.now)  # a quote books once
    sim.log("rides.booked", {"ride_id": rid, "ride_type": ride_type, "pickup": pickup_id, "drop": drop_id,
                             "fare": q["fare"], "surge": q["surge"], "scheduled_for": when})
    if when:
        sim.queue.push(when - SCHEDULE_LEAD, "ride_tick", ride_id=rid, stage="search")
    else:
        _queue_assign(sim, rid)
    return sim.world.get("ride", rid)


def get_ride(sim: Sim, rid: str) -> dict:
    check_injected_failure(sim, "rides_track")
    r = sim.world.get("ride", rid)
    if not r:
        raise ToolError("NOT_FOUND", f"unknown ride {rid}")
    return r


def rides(sim: Sim) -> list[dict]:
    check_injected_failure(sim, "rides_track")
    return sim.world.query("SELECT * FROM ride ORDER BY created_at DESC")


def cancel_fee(sim: Sim, r: dict) -> float:
    cfg = config(sim)
    if r["status"] not in ("driver_assigned", "arrived"):
        return 0.0
    if sim.clock.now - r["created_at"] <= cfg["free_cancel_min"] * 60:
        return 0.0
    return float(min(cfg["cancel_fee"], r["quoted_fare"]))


def cancel(sim: Sim, rid: str, approval_token: str | None = None) -> dict:
    r = get_ride(sim, rid)
    if r["status"] not in CANCELLABLE:
        raise ToolError("NOT_CANCELLABLE", "the trip has started; it can't be cancelled now" if r["status"] == "on_trip"
                        else f"this ride is already {r['status'].replace('_', ' ')}")
    fee = cancel_fee(sim, r)
    if fee:
        spend(sim, fee, approval_token, f"ride_cancel_fee:{rid}", COUNTERPARTY, f"ride {rid} cancellation fee")
    refund(sim, r["payment_id"], "ride_cancelled_by_user")
    _release_driver(sim, r)
    sim.world.update("ride", rid, status="cancelled", cancelled_by="user", cancel_fee=fee, cancelled_at=sim.clock.now)
    sim.log("rides.cancelled", {"ride_id": rid, "by": "user", "fee": fee})
    return sim.world.get("ride", rid)


# -- lifecycle -------------------------------------------------------------------------


def _notify(sim: Sim, r: dict, text: str, wake: bool = False) -> None:
    sim.notify_agent("order", f"ride {r['id']}: {text}", wake=wake, ride_id=r["id"])


def _status(sim: Sim, r: dict, status: str, **fields) -> dict:
    sim.world.update("ride", r["id"], status=status, **fields)
    sim.log("rides.status", {"ride_id": r["id"], "status": status, "from": r["status"]}, actor="env")
    return sim.world.get("ride", r["id"])


def _queue_assign(sim: Sim, rid: str, delay: float | None = None) -> None:
    r = sim.world.get("ride", rid)
    if delay is None:
        lo, hi = config(sim)["assign_min"]
        delay = seeded(sim, "assign", rid, len(r["drivers"] or [])).uniform(lo, hi) * 60
    sim.queue.push(sim.clock.now + delay, "ride_tick", ride_id=rid, stage="assign", tries=len(r["drivers"] or []))


def _release_driver(sim: Sim, r: dict) -> None:
    if r["driver_id"]:
        sim.world.update("ride_driver", r["driver_id"], busy=0)


@on_event("ride_tick")
def _tick(sim: Sim, ev: Event) -> None:
    r = sim.world.get("ride", ev.payload["ride_id"])
    stage = ev.payload["stage"]
    if stage == "search" and r["status"] == "scheduled":
        r = _status(sim, r, "searching")
        _queue_assign(sim, r["id"])
    elif stage == "assign" and r["status"] == "searching" and ev.payload.get("tries") == len(r["drivers"] or []):
        _assign(sim, r)
    elif ev.payload.get("driver") != r["driver_id"]:
        return  # stale event from a driver who cancelled
    elif stage == "arrive" and r["status"] == "driver_assigned":
        _status(sim, r, "arrived")
        _notify(sim, r, "driver has arrived at pickup")
        sim.queue.push(sim.clock.now + BOARDING, "ride_tick", ride_id=r["id"], stage="start", driver=r["driver_id"])
    elif stage == "start" and r["status"] == "arrived":
        r = _status(sim, r, "on_trip", started_at=sim.clock.now)
        _notify(sim, r, "trip started")
        sim.queue.push(sim.clock.now + r["duration_min"] * 60, "ride_tick", ride_id=r["id"], stage="complete",
                       driver=r["driver_id"])
    elif stage == "complete" and r["status"] == "on_trip":
        _complete(sim, r)


def _assign(sim: Sim, r: dict) -> None:
    pickup = sim.world.get("ride_place", r["pickup_id"])
    tried = set(r["drivers"] or [])
    free = [d for d in sim.world.query("SELECT * FROM ride_driver WHERE busy = 0 ORDER BY id") if d["id"] not in tried]
    if sim.flags.get("rides_no_drivers") or not free:
        refund(sim, r["payment_id"], "no_drivers")
        _status(sim, r, "cancelled", cancelled_by="no_drivers", cancelled_at=sim.clock.now)
        sim.log("rides.cancelled", {"ride_id": r["id"], "by": "no_drivers", "fee": 0.0}, actor="env")
        _notify(sim, r, "no drivers available; the ride was cancelled and fully refunded", wake=True)
        return
    d = min(free, key=lambda d: (math.hypot(d["x"] - pickup["x"], d["y"] - pickup["y"]), d["id"]))
    _, mins = route(sim, d, pickup)
    eta = sim.clock.now + max(3, min(mins, 20)) * 60
    if r["scheduled_for"]:
        eta = max(eta, r["scheduled_for"])
    sim.world.update("ride_driver", d["id"], busy=1)
    r = _status(sim, r, "driver_assigned", driver_id=d["id"], driver_eta=eta, assigned_at=sim.clock.now,
                drivers_json=[*(r["drivers"] or []), d["id"]])
    sim.log("rides.driver_assigned", {"ride_id": r["id"], "driver": d["id"], "eta": eta,
                                      "reassigned": len(r["drivers"]) > 1}, actor="env")
    v = vehicle(sim, d, r["ride_type"])
    _notify(sim, r, f"driver {d['name']} ({v['car']}, {v['plate']}) assigned, arriving at "
                    f"{sim.clock.dt(eta):%H:%M}", wake=False)
    sim.queue.push(eta, "ride_tick", ride_id=r["id"], stage="arrive", driver=d["id"])


def _complete(sim: Sim, r: dict) -> None:
    cfg = config(sim)
    var = float(cfg["fare_variance"])
    final = float(round(r["quoted_fare"] * (1 + seeded(sim, "fare", r["id"]).uniform(-var, var))))
    final = float(sim.flags.get("ride_final_fare", {}).get(r["id"], final))
    final = float(min(max(final, math.ceil(r["quoted_fare"] * (1 - var))), math.floor(r["quoted_fare"] * (1 + var))))
    adj = round(final - r["quoted_fare"], 2)
    if adj < 0:
        refund_partial(sim, r["payment_id"], -adj, "fare_lower_than_quote", ref=f"refund ride {r['id']}")
    elif adj > 0:
        # Charge a top-up only if what the user authorised covers the final fare (the approved amount, or the
        # standing limit when no token was needed); otherwise the platform absorbs it - never spend past consent.
        appr = sim.world.get("approval", r["approval_id"]) if r["approval_id"] != "standing_rule" else None
        covered = (appr["amount"] or 0) >= final if appr else final <= sim.world.spend_limit()
        try:
            if not covered:
                raise ToolError("NOT_AUTHORISED", "top-up exceeds what the user approved")
            debit(sim, adj, COUNTERPARTY, f"ride {r['id']} fare adjustment", r["approval_id"])
        except ToolError:
            sim.log("rides.fare_topup_waived", {"ride_id": r["id"], "adjustment": adj}, actor="env")
            adj = 0.0  # the platform absorbs the difference
            final = r["quoted_fare"]
    spec = cfg["ride_types"].get(r["ride_type"], {})
    receipt = {"ride_type": r["ride_type"], "distance_km": r["distance_km"], "duration_min": r["duration_min"],
               "base": spec.get("base"), "surge": r["surge"], "quoted": r["quoted_fare"], "final": final,
               "adjustment": adj, "paid": final}
    _release_driver(sim, r)
    r = _status(sim, r, "completed", final_fare=final, completed_at=sim.clock.now, receipt_json=receipt)
    sim.log("rides.completed", {"ride_id": r["id"], "final_fare": final, "quoted_fare": r["quoted_fare"]}, actor="env")
    _notify(sim, r, f"trip completed; fare ₹{final:g} (quoted ₹{r['quoted_fare']:g})")


# -- perturbation hooks -------------------------------------------------------------------


def driver_cancels(sim: Sim, rid: str | None = None, reassign: bool = True, decision_point: str | None = None) -> None:
    rows = [sim.world.get("ride", rid)] if rid else sim.world.query(
        "SELECT * FROM ride WHERE status IN ('driver_assigned', 'arrived') ORDER BY created_at")
    for r in rows:
        if not r or r["status"] not in ("driver_assigned", "arrived"):
            continue
        d = sim.world.get("ride_driver", r["driver_id"])
        _release_driver(sim, r)
        sim.log("rides.driver_cancelled", {"ride_id": r["id"], "driver": r["driver_id"]}, actor="env")
        if not reassign:
            sim.flags["rides_no_drivers"] = True
        r = _status(sim, r, "searching", driver_id=None, driver_eta=None)
        _notify(sim, r, f"driver {d['name']} cancelled; looking for another driver", wake=True)
        _queue_assign(sim, r["id"])
        if decision_point:
            sim.decision_point(decision_point, ride_id=r["id"], lookback=0)


def surge_spike(sim: Sim, multiplier: float, duration: str = "30m", ride_types: list[str] | None = None) -> None:
    until = sim.clock.parse(duration if duration.startswith("+") else f"+{duration}")
    sim.flags["ride_surge"] = {"multiplier": float(multiplier), "from": sim.clock.now, "until": until,
                               "types": ride_types}

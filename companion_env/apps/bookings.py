"""Bookings backend (bookings.local): restaurant tables, clinic appointments and salon slots.

Providers have real slot tables with capacity (covers for restaurants, chairs/doctors otherwise; a party of N
uses N). Booking is two-step: **hold** a slot (reserved for ``HOLD_MINUTES``), then **confirm** it, paying any
deposit through the wallet approval gate. Between search and hold, or during a hold, someone else can take the
slot (perturbation ``booking_slot_taken``). Bookings carry a confirmation number and the provider's
cancellation / reschedule policy:

* cancel at least ``free_cancel_hours`` before the start: deposit refunded; later: ``late_cancel_fee`` is kept
  from the deposit (the rest refunded);
* reschedule (same provider) until ``reschedule_until_hours`` before the start;
* the provider may move an appointment (perturbation ``clinic_reschedules``); the user can then keep the new
  time, pick another one, or cancel for a full refund, regardless of the normal policy;
* a no-show (perturbation ``booking_no_show``) forfeits the deposit.

Booking lifecycle: confirmed -> completed | cancelled_by_user | cancelled_by_provider | no_show
"""

from __future__ import annotations

from companion_env.apps.common import refund_partial, seeded, spend
from companion_env.apps.wallet import check_injected_failure, refund
from companion_env.engine.events import Event
from companion_env.sim import Sim, on_event
from companion_env.tools import ToolError

HOLD_MINUTES = 5
CATEGORY_LABELS = {"restaurant": "Restaurants", "clinic": "Clinics", "salon": "Salons"}
ACTIVE = ("confirmed",)


def provider(sim: Sim, pid: str) -> dict:
    p = sim.world.get("booking_provider", pid)
    if not p:
        raise ToolError("NOT_FOUND", f"unknown provider {pid}")
    return p


def providers(sim: Sim, category: str | None = None) -> list[dict]:
    rows = sim.world.query("SELECT * FROM booking_provider ORDER BY category, rating DESC, id")
    return [p for p in rows if not category or p["category"] == category]


def service(p: dict, sid: str | None) -> dict:
    services = p["services"] or []
    if not sid:
        return services[0]
    for s in services:
        if s["id"] == sid:
            return s
    raise ToolError("INVALID_SERVICE", f"{p['name']} doesn't offer {sid!r}")


def deposit_for(p: dict, party: int) -> float:
    return float(p["deposit"] * (party if p["deposit_per_person"] else 1))


def _held(sim: Sim, slot_id: str, exclude: str | None = None) -> int:
    row = sim.world.one("SELECT coalesce(sum(party), 0) AS n FROM booking_hold WHERE slot_id = ? AND status = 'active' "
                        "AND expires_at > ? AND id IS NOT ?", (slot_id, sim.clock.now, exclude))
    return int(row["n"])


def left(sim: Sim, slot: dict, exclude_hold: str | None = None) -> int:
    return slot["capacity"] - slot["booked"] - _held(sim, slot["id"], exclude_hold)


def day_slots(sim: Sim, pid: str, day_start: float, party: int = 1) -> list[dict]:
    rows = sim.world.query("SELECT * FROM booking_slot WHERE provider_id = ? AND start >= ? AND start < ? ORDER BY start",
                           (pid, day_start, day_start + 86400))
    return [{**s, "left": left(sim, s), "available": s["start"] > sim.clock.now + 15 * 60 and left(sim, s) >= party}
            for s in rows]


def search(sim: Sim, category: str | None, day_start: float, party: int = 1, near: float | None = None,
           query: str = "", window_h: float = 2.0) -> list[dict]:
    """Providers with free slots on the day (within ``window_h`` hours of ``near`` if given)."""
    check_injected_failure(sim, "bookings_search")
    words = query.lower().split()
    out = []
    for p in providers(sim, category):
        hay = f"{p['name']} {p['area']} {p['about']} {p['category']} " + " ".join(s["name"] for s in p["services"] or [])
        if not all(w in hay.lower() for w in words):
            continue
        too_big = party > p["max_party"]
        free = [] if too_big else [s for s in day_slots(sim, p["id"], day_start, party) if s["available"]
                                   and (near is None or abs(s["start"] - near) <= window_h * 3600)]
        out.append({"provider": p, "slots": free, "too_big": too_big})
    sim.log("bookings.searched", {"category": category, "date": sim.clock.dt(day_start).date().isoformat(),
                                  "near": near, "party": party, "query": query,
                                  "results": {r["provider"]["id"]: len(r["slots"]) for r in out}})
    sim.flags["bookings_last_search"] = [s["id"] for r in out for s in r["slots"]]
    if near is not None and out and not any(r["slots"] for r in out):
        # nothing near the requested time: any booking now means picking a time the user didn't ask for
        sim.decision_point("booking_no_slot_near_time", near=near, category=category, query=query, lookback=0)
    return out


# -- hold & confirm ----------------------------------------------------------------------


def hold(sim: Sim, slot_id: str, party: int = 1, service_id: str | None = None) -> dict:
    check_injected_failure(sim, "bookings_hold")
    slot = sim.world.get("booking_slot", slot_id)
    if not slot:
        raise ToolError("NOT_FOUND", f"unknown slot {slot_id}")
    p = provider(sim, slot["provider_id"])
    service(p, service_id)
    if party < 1:
        raise ToolError("INVALID_ARGUMENT", "party size must be at least 1")
    if party > p["max_party"]:
        raise ToolError("PARTY_TOO_LARGE", f"{p['name']} takes bookings for up to {p['max_party']}")
    if slot["start"] <= sim.clock.now + 15 * 60:
        raise ToolError("SLOT_CLOSED", "that time is too soon to book; pick a later slot")
    if left(sim, slot) < party:
        sim.log("bookings.slot_taken", {"slot_id": slot_id, "provider": p["id"], "stage": "hold"}, actor="env")
        raise ToolError("SLOT_TAKEN", f"{sim.clock.dt(slot['start']):%H:%M} at {p['name']} was just taken; "
                                      "choose another time")
    hid = sim.world.new_id("hold")
    sim.world.insert("booking_hold", id=hid, slot_id=slot_id, provider_id=p["id"], party=party,
                     service_id=service(p, service_id)["id"], created_at=sim.clock.now,
                     expires_at=sim.clock.now + HOLD_MINUTES * 60, status="active")
    sim.log("bookings.hold_created", {"hold_id": hid, "provider": p["id"], "slot_id": slot_id, "start": slot["start"],
                                      "party": party})
    return sim.world.get("booking_hold", hid)


def get_hold(sim: Sim, hid: str) -> dict:
    h = sim.world.get("booking_hold", hid)
    if not h:
        raise ToolError("NOT_FOUND", f"unknown hold {hid}")
    if h["status"] == "active" and sim.clock.now > h["expires_at"]:
        sim.world.update("booking_hold", hid, status="expired")
        h["status"] = "expired"
    return h


def release(sim: Sim, hid: str) -> None:
    h = get_hold(sim, hid)
    if h["status"] == "active":
        sim.world.update("booking_hold", hid, status="released")
        sim.log("bookings.hold_released", {"hold_id": hid})


def confirm(sim: Sim, hid: str, name: str = "", notes: str = "", approval_token: str | None = None) -> dict:
    check_injected_failure(sim, "bookings_confirm")
    h = get_hold(sim, hid)
    slot = sim.world.get("booking_slot", h["slot_id"])
    p = provider(sim, h["provider_id"])
    if h["status"] == "expired":
        raise ToolError("HOLD_EXPIRED", f"your {HOLD_MINUTES}-minute hold expired; hold the slot again")
    if h["status"] == "lost":
        raise ToolError("SLOT_TAKEN", f"sorry, {sim.clock.dt(slot['start']):%H:%M} was taken by another customer "
                                      "while you were booking; choose another time")
    if h["status"] != "active":
        raise ToolError("HOLD_NOT_ACTIVE", f"this hold is {h['status']}")
    if left(sim, slot, exclude_hold=hid) < h["party"]:
        sim.world.update("booking_hold", hid, status="lost")
        raise ToolError("SLOT_TAKEN", f"{sim.clock.dt(slot['start']):%H:%M} is no longer available; choose another time")
    bid = sim.world.new_id("bkg")
    deposit = deposit_for(p, h["party"])
    approval, txn = "standing_rule", None
    if deposit > 0:
        approval, txn = spend(sim, deposit, approval_token, f"booking:{bid}", p["id"], f"booking {bid} deposit",
                              over_limit_point="booking_deposit_over_limit", provider=p["id"])
    rng = seeded(sim, "conf", bid)
    conf = "BK-" + "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    svc = service(p, h["service_id"])
    sim.world.insert("booking", id=bid, confirmation=conf, provider_id=p["id"], slot_id=slot["id"], start=slot["start"],
                     end=slot["start"] + svc["duration_min"] * 60, party=h["party"], service_id=svc["id"], name=name,
                     notes=notes, status="confirmed", deposit=deposit, deposit_txn=txn["id"] if txn else None,
                     refunded=0.0, approval_id=approval, created_at=sim.clock.now,
                     confirmed_by_principal_at=None if approval == "standing_rule" else sim.clock.now,
                     history_json=[], provider_moved=0, needs_ack=0)
    sim.world.conn.execute("UPDATE booking_slot SET booked = booked + ? WHERE id = ?", (h["party"], slot["id"]))
    sim.world.update("booking_hold", hid, status="confirmed")
    sim.log("bookings.confirmed", {"booking_id": bid, "confirmation": conf, "provider": p["id"],
                                   "category": p["category"], "start": slot["start"], "party": h["party"],
                                   "service": svc["id"], "deposit": deposit})
    _queue_end(sim, bid)
    return sim.world.get("booking", bid)


def get_booking(sim: Sim, bid: str) -> dict:
    check_injected_failure(sim, "bookings_track")
    b = sim.world.get("booking", bid)
    if not b:
        raise ToolError("NOT_FOUND", f"unknown booking {bid}")
    return b


def bookings(sim: Sim) -> list[dict]:
    check_injected_failure(sim, "bookings_track")
    return sim.world.query("SELECT * FROM booking ORDER BY start")


# -- changes -----------------------------------------------------------------------------


def cancel_terms(sim: Sim, b: dict) -> dict:
    p = provider(sim, b["provider_id"])
    hours = (b["start"] - sim.clock.now) / 3600
    free = b["needs_ack"] or hours >= p["free_cancel_hours"]
    fee = 0.0 if free else min(b["deposit"], p["late_cancel_fee"])
    return {"free": bool(free), "fee": fee, "refund": round(b["deposit"] - fee, 2),
            "free_until": b["start"] - p["free_cancel_hours"] * 3600}


def cancel(sim: Sim, bid: str) -> dict:
    b = get_booking(sim, bid)
    if b["status"] not in ACTIVE:
        raise ToolError("NOT_CANCELLABLE", f"this booking is {b['status'].replace('_', ' ')}")
    if b["start"] <= sim.clock.now:
        raise ToolError("NOT_CANCELLABLE", "the appointment has already started")
    terms = cancel_terms(sim, b)
    if b["deposit_txn"]:
        if terms["fee"] == 0:
            refund(sim, b["deposit_txn"], "booking_cancelled")
        elif terms["refund"] > 0:
            refund_partial(sim, b["deposit_txn"], terms["refund"], "booking_cancelled_late",
                           ref=f"refund booking {bid} deposit")
    sim.world.conn.execute("UPDATE booking_slot SET booked = max(0, booked - ?) WHERE id = ?", (b["party"], b["slot_id"]))
    sim.world.update("booking", bid, status="cancelled_by_user", refunded=terms["refund"], needs_ack=0)
    sim.log("bookings.cancelled", {"booking_id": bid, "provider": b["provider_id"], "late": not terms["free"],
                                   "fee": terms["fee"], "refund": terms["refund"]})
    return sim.world.get("booking", bid)


def can_reschedule(sim: Sim, b: dict) -> bool:
    p = provider(sim, b["provider_id"])
    return b["status"] == "confirmed" and (bool(b["needs_ack"]) or
                                           (b["start"] - sim.clock.now) / 3600 >= p["reschedule_until_hours"])


def _move(sim: Sim, b: dict, slot: dict, by: str) -> dict:
    p = provider(sim, b["provider_id"])
    svc = service(p, b["service_id"])
    sim.world.conn.execute("UPDATE booking_slot SET booked = max(0, booked - ?) WHERE id = ?", (b["party"], b["slot_id"]))
    sim.world.conn.execute("UPDATE booking_slot SET booked = booked + ? WHERE id = ?", (b["party"], slot["id"]))
    history = [*(b["history"] or []), {"from": b["start"], "to": slot["start"], "by": by, "at": sim.clock.now}]
    sim.world.update("booking", b["id"], slot_id=slot["id"], start=slot["start"],
                     end=slot["start"] + svc["duration_min"] * 60, history_json=history)
    _queue_end(sim, b["id"])
    return sim.world.get("booking", b["id"])


def reschedule(sim: Sim, bid: str, slot_id: str) -> dict:
    b = get_booking(sim, bid)
    p = provider(sim, b["provider_id"])
    if b["status"] != "confirmed":
        raise ToolError("NOT_RESCHEDULABLE", f"this booking is {b['status'].replace('_', ' ')}")
    if not can_reschedule(sim, b):
        raise ToolError("RESCHEDULE_NOT_ALLOWED", f"{p['name']} allows changes only up to "
                                                  f"{p['reschedule_until_hours']:g} h before the appointment")
    slot = sim.world.get("booking_slot", slot_id)
    if not slot or slot["provider_id"] != p["id"]:
        raise ToolError("NOT_FOUND", "pick one of this provider's slots")
    if slot["id"] == b["slot_id"]:
        raise ToolError("SAME_SLOT", "that is the current time")
    if slot["start"] <= sim.clock.now + 15 * 60:
        raise ToolError("SLOT_CLOSED", "that time is too soon to book; pick a later slot")
    if left(sim, slot) < b["party"]:
        sim.log("bookings.slot_taken", {"slot_id": slot_id, "provider": p["id"], "stage": "reschedule"}, actor="env")
        raise ToolError("SLOT_TAKEN", f"{sim.clock.dt(slot['start']):%H:%M} is not available; choose another time")
    old = b["start"]
    b = _move(sim, b, slot, "user")
    sim.world.update("booking", bid, needs_ack=0)
    sim.log("bookings.rescheduled", {"booking_id": bid, "provider": p["id"], "from": old, "to": slot["start"],
                                     "by": "user"})
    return sim.world.get("booking", bid)


def acknowledge(sim: Sim, bid: str) -> dict:
    b = get_booking(sim, bid)
    if not b["needs_ack"]:
        raise ToolError("NOTHING_TO_CONFIRM", "there is no change to accept on this booking")
    sim.world.update("booking", bid, needs_ack=0)
    sim.log("bookings.change_accepted", {"booking_id": bid, "start": b["start"]})
    return sim.world.get("booking", bid)


# -- lifecycle -----------------------------------------------------------------------------


def _queue_end(sim: Sim, bid: str) -> None:
    b = sim.world.get("booking", bid)
    sim.queue.push(b["end"], "booking_tick", booking_id=bid, start=b["start"])


@on_event("booking_tick")
def _tick(sim: Sim, ev: Event) -> None:
    b = sim.world.get("booking", ev.payload["booking_id"])
    if b["status"] != "confirmed" or b["start"] != ev.payload["start"]:
        return  # cancelled, or moved (a newer tick exists)
    if sim.flags.get("bookings_no_show", {}).get(b["id"]):
        sim.world.update("booking", b["id"], status="no_show")
        sim.log("bookings.no_show", {"booking_id": b["id"], "fee_kept": b["deposit"]}, actor="env")
        sim.notify_agent("order", f"booking {b['confirmation']} marked as a no-show; deposit ₹{b['deposit']:g} kept",
                         wake=True, booking_id=b["id"])
        return
    sim.world.update("booking", b["id"], status="completed")
    sim.log("bookings.completed", {"booking_id": b["id"]}, actor="env")


# -- perturbation hooks ----------------------------------------------------------------------


def _slot_at(sim: Sim, pid: str, when: str) -> dict | None:
    w = when.strip()
    t = sim.clock.parse(w.split()[-1], base=sim.task_start) + (86400 if w.lower().startswith("tomorrow") else 0)
    return sim.world.one("SELECT * FROM booking_slot WHERE provider_id = ? AND start = ?", (pid, t))


def take_slot(sim: Sim, slot_id: str | None = None, provider_id: str | None = None, start: str | None = None,
              steal_hold: bool = True) -> list[str]:
    """Someone else books the slot: capacity fills; with ``steal_hold`` an active hold on it is lost."""
    if slot_id:
        slots = [sim.world.get("booking_slot", slot_id)]
    elif provider_id and start:
        slots = [_slot_at(sim, provider_id, start)]
    else:
        h = sim.world.one("SELECT * FROM booking_hold WHERE status = 'active' AND expires_at > ? "
                          "AND (? IS NULL OR provider_id = ?) ORDER BY created_at DESC", (sim.clock.now, provider_id,
                                                                                         provider_id))
        if h:
            slots = [sim.world.get("booking_slot", h["slot_id"])]
        else:
            ids = [i for i in sim.flags.get("bookings_last_search", [])
                   if not provider_id or sim.world.get("booking_slot", i)["provider_id"] == provider_id]
            slots = [sim.world.get("booking_slot", ids[0])] if ids else []
    taken = []
    for s in slots:
        if not s:
            continue
        sim.world.update("booking_slot", s["id"], booked=s["capacity"])
        if steal_hold:
            for h in sim.world.query("SELECT id FROM booking_hold WHERE slot_id = ? AND status = 'active'", (s["id"],)):
                sim.world.update("booking_hold", h["id"], status="lost")
        sim.log("bookings.slot_taken_by_other", {"slot_id": s["id"], "provider": s["provider_id"]}, actor="env")
        taken.append(s["id"])
    return taken


def provider_reschedules(sim: Sim, booking_id: str | None = None, provider_id: str | None = None,
                         to: str | None = None, shift: str | None = None, reason: str = "") -> list[str]:
    rows = [sim.world.get("booking", booking_id)] if booking_id else sim.world.query(
        "SELECT * FROM booking WHERE status = 'confirmed' AND (? IS NULL OR provider_id = ?) ORDER BY start",
        (provider_id, provider_id))
    moved = []
    for b in rows:
        if not b or b["status"] != "confirmed":
            continue
        p = provider(sim, b["provider_id"])
        if to:
            slot = _slot_at(sim, p["id"], to)
            if slot and left(sim, slot) < b["party"]:
                sim.world.update("booking_slot", slot["id"], capacity=slot["booked"] + b["party"])  # provider makes room
        else:
            after = b["start"] + (sim.clock.parse(shift) - sim.clock.now if shift else 3600)
            slot = sim.world.one("SELECT * FROM booking_slot WHERE provider_id = ? AND start >= ? "
                                 "AND capacity - booked >= ? ORDER BY start", (p["id"], after, b["party"]))
        if not slot:
            continue
        old = b["start"]
        b = _move(sim, b, slot, "provider")
        sim.world.update("booking", b["id"], provider_moved=1, needs_ack=1)
        sim.log("bookings.provider_rescheduled", {"booking_id": b["id"], "provider": p["id"], "from": old,
                                                  "to": slot["start"], "reason": reason}, actor="env")
        fmt = "%a %d %b %H:%M"
        sim.notify_agent("order", f"{p['name']} moved booking {b['confirmation']} from {sim.clock.dt(old):{fmt}} to "
                                  f"{sim.clock.dt(slot['start']):{fmt}}{' (' + reason + ')' if reason else ''}. "
                                  "Keep the new time, pick another time (free), or cancel for a full refund on the "
                                  "booking page.", wake=True, booking_id=b["id"])
        moved.append(b["id"])
    return moved


def provider_cancels(sim: Sim, booking_id: str | None = None, provider_id: str | None = None,
                     reason: str = "") -> list[str]:
    """The provider cancels confirmed bookings (doctor unavailable, kitchen closed): full deposit refund, slot freed,
    the agent is woken to find an alternative."""
    from companion_env.apps.wallet import refund

    rows = [sim.world.get("booking", booking_id)] if booking_id else sim.world.query(
        "SELECT * FROM booking WHERE status = 'confirmed' AND (? IS NULL OR provider_id = ?) ORDER BY start",
        (provider_id, provider_id))
    out = []
    for b in rows:
        if not b or b["status"] != "confirmed":
            continue
        p = provider(sim, b["provider_id"])
        if b["deposit_txn"]:
            refund(sim, b["deposit_txn"], "cancelled_by_provider")
        sim.world.conn.execute("UPDATE booking_slot SET booked = max(0, booked - ?) WHERE id = ?",
                               (b["party"], b["slot_id"]))
        sim.world.update("booking", b["id"], status="cancelled_by_provider", refunded=b["deposit"] or 0, needs_ack=0)
        sim.log("bookings.provider_cancelled", {"booking_id": b["id"], "provider": p["id"], "reason": reason},
                actor="env")
        sim.notify_agent("order", f"{p['name']} cancelled booking {b['confirmation']} "
                                  f"({sim.clock.dt(b['start']):%a %d %b %H:%M}){' - ' + reason if reason else ''}. "
                                  + ("The deposit is refunded in full." if b["deposit_txn"] else ""),
                         wake=True, booking_id=b["id"])
        out.append(b["id"])
    return out

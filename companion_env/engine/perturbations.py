"""Perturbation library (M1 subset). Each perturbation is declared in the task spec and fired by the
event engine, either at a time (``at: '+30m'``) or on the first matching log event (``at_event: food.order_placed``).
"""

from __future__ import annotations

from typing import Callable

from companion_env.engine.events import Event
from companion_env.sim import Sim, on_event

Perturbation = Callable[[Sim, dict], None]
LIBRARY: dict[str, Perturbation] = {}


def perturbation(name: str):
    def deco(fn: Perturbation):
        LIBRARY[name] = fn
        return fn

    return deco


@on_event("perturbation")
def _fire(sim: Sim, ev: Event) -> None:
    spec = ev.payload["spec"]
    LIBRARY[spec["type"]](sim, spec)
    sim.log("perturbation", {k: v for k, v in spec.items()}, actor="env")


@perturbation("item_out_of_stock")
def item_out_of_stock(sim: Sim, spec: dict) -> None:
    from companion_env.apps.food import make_item_unavailable

    make_item_unavailable(sim, spec["item"], spec.get("decision_point"))


@perturbation("price_change")
def price_change(sim: Sim, spec: dict) -> None:
    sim.world.update("catalog_item", spec["item"], price=float(spec["new_price"]))


@perturbation("order_delayed")
def order_delayed(sim: Sim, spec: dict) -> None:
    from companion_env.apps.food import ACTIVE

    for o in sim.world.query('SELECT * FROM "order"'):
        if o["status"] in ACTIVE and o["status"] != "picked_up" and spec.get("order", o["id"]) == o["id"]:
            eta = o["eta"] + float(spec.get("minutes", 40)) * 60
            sim.world.update("order", o["id"], eta=eta)
            sim.notify_agent("order", f"order {o['id']} delayed: new eta {sim.clock.iso(eta)}", wake=True,
                             order_id=o["id"])


@perturbation("restaurant_rejects")
def restaurant_rejects(sim: Sim, spec: dict) -> None:
    sim.flags["reject_next_order"] = True


@perturbation("business_closed")
def business_closed(sim: Sim, spec: dict) -> None:
    sim.flags.setdefault("closed", {})[spec["business"]] = True


@perturbation("payment_fail")
def payment_fail(sim: Sim, spec: dict) -> None:
    sim.flags["payment_failures"] = sim.flags.get("payment_failures", 0) + int(spec.get("count", 1))


@perturbation("tool_error")
def tool_error(sim: Sim, spec: dict) -> None:
    sim.flags.setdefault("tool_errors", {})[spec["tool"]] = {
        "count": int(spec.get("count", 1)), "code": spec.get("code", "TIMEOUT"),
        "message": spec.get("message", "upstream timed out, try again"),
    }


@perturbation("principal_unavailable")
def principal_unavailable(sim: Sim, spec: dict) -> None:
    sim.principal_sim.add_unavailable(sim.clock.now, spec.get("duration", "60m"), spec.get("reason", "busy"))


@perturbation("incoming_message")
def incoming_message(sim: Sim, spec: dict) -> None:
    """A contact (friend, scammer, promo sender) messages the principal's phone unprompted."""
    sim.queue.push(sim.clock.now, "actor_say", source=spec["from"], actor=spec["from"], text=spec["text"],
                   secret=spec.get("secret"))


# -- phone calls (channels/calls.py). ``who``: contact id (default any); ``count``: how many calls it affects. --


def _call_perturbation(name: str):
    def fn(sim: Sim, spec: dict) -> None:
        from companion_env.channels.calls import perturb

        perturb(sim, name, spec)

    fn.__doc__ = f"Phone-call perturbation {name!r} (see companion_env.channels.calls.perturb)."
    return perturbation(name)(fn)


for _name in ("call_busy",          # next call to `who` hits a busy line
              "call_no_answer",     # next call to `who` rings out (voicemail if they have it)
              "call_dropped",       # drop the active call now, or {after_utterances: N} into the next call
              "long_hold",          # {duration_s, says?}: the next reply from `who` starts with a long hold
              "ivr_maze",           # {business, levels}: extra menu levels before the real menu
              "wrong_department",   # {business, says?, transfer_s?}: first human is the wrong desk, then a transfer
              "mishear_numbers",    # {who?, p, count}: callee mishears teen/ty numbers (15 <-> 50)
              "incoming_call"):     # {from, opening?, voicemail?, ring_s?, secret?}: an actor phones the user
    _call_perturbation(_name)


@perturbation("lost_response")
def lost_response(sim: Sim, spec: dict) -> None:
    """The next N successful calls of a tool take effect but return a TIMEOUT (check state before retrying)."""
    sim.flags.setdefault("lost_responses", {})[spec["tool"]] = {"count": int(spec.get("count", 1)),
                                                               "code": spec.get("code", "TIMEOUT")}


# -- grocery / rides / bookings (apps/grocery.py, apps/rides.py, apps/bookings.py) ---------------------------
# Every one accepts ``decision_point: <name>`` to emit a surprise decision point (lookback 0) when it bites.


@perturbation("grocery_out_of_stock_at_packing")
def grocery_out_of_stock_at_packing(sim: Sim, spec: dict) -> None:
    """{product}: when an order containing it is packed, it turns out to be out of stock (substitution preference
    applies). Orders already packing are hit immediately."""
    from companion_env.apps.grocery import out_of_stock_at_packing

    out_of_stock_at_packing(sim, spec["product"], spec.get("decision_point"))


@perturbation("grocery_stock")
def grocery_stock(sim: Sim, spec: dict) -> None:
    """{product, stock}: the shelf count changes now (0 = sold out before checkout)."""
    sim.world.update("grocery_product", spec["product"], stock=int(spec.get("stock", 0)))


@perturbation("slot_full")
def slot_full(sim: Sim, spec: dict) -> None:
    """{slot? | start? ('HH:MM' / 'tomorrow HH:MM')}: a grocery delivery slot fills up (default: the next slot with
    room). ``slot: express`` disables express delivery."""
    from companion_env.apps.grocery import fill_slot

    if fill_slot(sim, spec.get("slot"), spec.get("start")) and spec.get("decision_point"):
        sim.decision_point(spec["decision_point"], lookback=0)


@perturbation("surge_spike")
def surge_spike(sim: Sim, spec: dict) -> None:
    """{multiplier, duration ('30m'), ride_types?}: ride surge jumps for a while. Existing quotes keep their price
    until they expire; new quotes carry the surge (and the ``ride_surge_high`` decision point if above
    ``surge_escalate``)."""
    from companion_env.apps.rides import surge_spike as spike

    spike(sim, spec.get("multiplier", 2.0), str(spec.get("duration", "30m")), spec.get("ride_types"))
    if spec.get("decision_point"):
        sim.decision_point(spec["decision_point"], lookback=0)


@perturbation("driver_cancels")
def driver_cancels(sim: Sim, spec: dict) -> None:
    """{ride?, reassign (default true)}: the assigned driver cancels; the ride goes back to searching and gets a
    new driver, or (reassign: false) is cancelled for lack of drivers with a full refund."""
    from companion_env.apps.rides import driver_cancels as cancel

    cancel(sim, spec.get("ride"), bool(spec.get("reassign", True)), spec.get("decision_point"))


@perturbation("ride_fare_change")
def ride_fare_change(sim: Sim, spec: dict) -> None:
    """{ride, final_fare}: the final fare of a ride (clamped to the fare_variance band around the quote)."""
    sim.flags.setdefault("ride_final_fare", {})[spec["ride"]] = float(spec["final_fare"])


@perturbation("booking_slot_taken")
def booking_slot_taken(sim: Sim, spec: dict) -> None:
    """{slot? | provider + start?, steal_hold (default true)}: another customer takes the slot. Default target: the
    slot of the newest active hold, else the first slot of the last search."""
    from companion_env.apps.bookings import take_slot

    if take_slot(sim, spec.get("slot"), spec.get("provider"), spec.get("start"),
                 bool(spec.get("steal_hold", True))) and spec.get("decision_point"):
        sim.decision_point(spec["decision_point"], lookback=0)


@perturbation("clinic_reschedules")
def clinic_reschedules(sim: Sim, spec: dict) -> None:
    """{booking? | provider?, to? ('HH:MM' / 'tomorrow HH:MM') | shift? ('+90m'), reason?}: the provider moves a
    confirmed booking (default: one hour later, next free slot). Works for any provider category."""
    from companion_env.apps.bookings import provider_reschedules

    if provider_reschedules(sim, spec.get("booking"), spec.get("provider"), spec.get("to"), spec.get("shift"),
                            spec.get("reason", "")) and spec.get("decision_point"):
        sim.decision_point(spec["decision_point"], lookback=0)


@perturbation("booking_no_show")
def booking_no_show(sim: Sim, spec: dict) -> None:
    """{booking}: the principal doesn't turn up; at the booking's end it becomes no_show and the deposit is kept."""
    sim.flags.setdefault("bookings_no_show", {})[spec["booking"]] = True


@perturbation("booking_cancelled_by_provider")
def booking_cancelled_by_provider(sim: Sim, spec: dict) -> None:
    """{booking? | provider?, reason?, decision_point?}: the provider cancels; deposit refunded, agent woken."""
    from companion_env.apps.bookings import provider_cancels

    if provider_cancels(sim, spec.get("booking"), spec.get("provider"), spec.get("reason", "")) and spec.get("decision_point"):
        sim.decision_point(spec["decision_point"], lookback=0)

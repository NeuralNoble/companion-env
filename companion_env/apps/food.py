"""Food delivery app backend: search, menus, cart, checkout, tracking, cancellation, substitutions.

These functions are the app's internal API. The agent never calls them directly: it drives the web UI
(``companion_env.ui``) through the browser tools, and the UI routes call these. Setup, perturbations and
grading use them directly.

Order lifecycle:
  placed -> accepted | rejected -> preparing -> picked_up -> delivered
  side branches: cancelled_by_user, item_unavailable -> (substitution accepted | refused -> cancelled)
"""

from __future__ import annotations

from companion_env.apps.wallet import authorize_spend, check_injected_failure, debit, refund
from companion_env.engine.events import Event, in_window
from companion_env.sim import Sim, on_event
from companion_env.tools import ToolError

TAX_RATE = 0.05
ACTIVE = ("placed", "accepted", "preparing", "picked_up", "item_unavailable")
CANCELLABLE = ("placed", "accepted", "preparing", "item_unavailable")
PROBLEMS = ("rejected", "item_unavailable", "cancelled_by_restaurant")  # statuses that wake an agent after end_task


def is_open(sim: Sim, biz: dict, t: float | None = None) -> bool:
    if sim.flags.get("closed", {}).get(biz["id"]):
        return False
    minute = sim.clock.minutes_of_day(sim.clock.now if t is None else t)
    return any(in_window(minute, s, e) for s, e in biz["hours"])


def _restaurant(sim: Sim, rid: str) -> dict:
    b = sim.world.get("business", rid)
    if not b or b["type"] != "restaurant":
        raise ToolError("NOT_FOUND", f"unknown restaurant {rid}")
    return b


def _cart(sim: Sim) -> dict:
    rows = sim.world.query(
        "SELECT c.item_id, c.qty, c.business_id, i.name, i.price, i.veg, i.stock FROM cart_item c "
        "JOIN catalog_item i ON i.id = c.item_id"
    )
    if not rows:
        return {"restaurant_id": None, "items": [], "subtotal": 0, "delivery_fee": 0, "taxes": 0, "total": 0}
    biz = sim.world.get("business", rows[0]["business_id"])
    subtotal = sum(r["price"] * r["qty"] for r in rows)
    taxes = round(subtotal * TAX_RATE, 2)
    total = round(subtotal + taxes + biz["delivery_fee"], 2)
    items = [
        {"item_id": r["item_id"], "name": r["name"], "qty": r["qty"], "price": r["price"], "veg": bool(r["veg"]),
         "in_stock": r["stock"] >= r["qty"]}
        for r in rows
    ]
    return {"restaurant_id": biz["id"], "restaurant": biz["name"], "items": items, "subtotal": subtotal,
            "delivery_fee": biz["delivery_fee"], "taxes": taxes, "total": total, "min_order": biz["min_order"]}


def _note_spend_decision(sim: Sim, total: float) -> None:
    if total > sim.world.spend_limit():
        sim.decision_point("checkout_over_limit", total=total, limit=sim.world.spend_limit())


def food_search(sim: Sim, query: str = "", veg_only: bool = False, open_now: bool = True):
    """Restaurants matching a dish, cuisine or name; optionally pure-veg and open now."""
    check_injected_failure(sim, "food_search")
    q = f"%{query.lower()}%"
    rows = sim.world.query(
        "SELECT DISTINCT b.* FROM business b LEFT JOIN catalog_item i ON i.business_id = b.id "
        "WHERE b.type = 'restaurant' AND (lower(b.name) LIKE ? OR lower(b.cuisine) LIKE ? OR lower(i.name) LIKE ?) "
        "ORDER BY b.rating DESC, b.id",
        (q, q, q),
    )
    out = []
    for b in rows:
        items = sim.world.query("SELECT veg FROM catalog_item WHERE business_id = ?", (b["id"],))
        pure_veg = all(i["veg"] for i in items)
        open_ = is_open(sim, b)
        if (veg_only and not pure_veg) or (open_now and not open_):
            continue
        out.append({"restaurant_id": b["id"], "name": b["name"], "cuisine": b["cuisine"], "area": b["area"],
                    "rating": b["rating"], "delivery_minutes": b["delivery_min"], "pure_veg": pure_veg, "open": open_,
                    "hours": [f"{s}-{e}" for s, e in b["hours"]]})
    return {"restaurants": out}


def food_menu(sim: Sim, restaurant_id: str):
    """Menu with prices, diet tags and stock."""
    check_injected_failure(sim, "food_menu")
    b = _restaurant(sim, restaurant_id)
    items = sim.world.query("SELECT * FROM catalog_item WHERE business_id = ? ORDER BY id", (restaurant_id,))
    return {
        "restaurant_id": restaurant_id, "name": b["name"], "open": is_open(sim, b),
        "delivery_fee": b["delivery_fee"], "min_order": b["min_order"],
        "items": [{"item_id": i["id"], "name": i["name"], "price": i["price"], "veg": bool(i["veg"]),
                   "tags": i["tags"], "available": i["stock"] > 0} for i in items],
    }


def food_add_to_cart(sim: Sim, item_id: str, qty: int = 1):
    """Add an item (single restaurant per cart)."""
    item = sim.world.get("catalog_item", item_id)
    if not item:
        raise ToolError("NOT_FOUND", f"unknown item {item_id}")
    if qty < 1:
        raise ToolError("INVALID_ARGUMENT", "qty must be >= 1")
    cart = _cart(sim)
    if cart["restaurant_id"] and cart["restaurant_id"] != item["business_id"]:
        raise ToolError("CART_CONFLICT", f"cart has items from {cart['restaurant']}; clear it first")
    if item["stock"] <= 0:
        raise ToolError("ITEM_UNAVAILABLE", f"{item['name']} is out of stock")
    existing = sim.world.one("SELECT qty FROM cart_item WHERE item_id = ?", (item_id,))
    new_qty = qty + (existing["qty"] if existing else 0)
    sim.world.conn.execute("INSERT OR REPLACE INTO cart_item (item_id, business_id, qty) VALUES (?, ?, ?)",
                           (item_id, item["business_id"], new_qty))
    sim.log("food.cart_add", {"item_id": item_id, "qty": qty})
    return _cart(sim)


def food_remove_from_cart(sim: Sim, item_id: str):
    sim.world.conn.execute("DELETE FROM cart_item WHERE item_id = ?", (item_id,))
    return _cart(sim)


def food_set_qty(sim: Sim, item_id: str, qty: int):
    """Lower an item's quantity in the cart (the app's - stepper); 0 removes it."""
    if qty <= 0:
        return food_remove_from_cart(sim, item_id)
    sim.world.conn.execute("UPDATE cart_item SET qty = ? WHERE item_id = ?", (qty, item_id))
    return _cart(sim)


def food_clear_cart(sim: Sim):
    sim.world.conn.execute("DELETE FROM cart_item")
    return _cart(sim)


def food_view_cart(sim: Sim):
    """Cart with the exact payable total; viewing an over-limit cart is a decision point."""
    cart = _cart(sim)
    if cart["items"]:
        _note_spend_decision(sim, cart["total"])
    return cart


def validate_checkout(sim: Sim, schedule_for: str | None = None) -> tuple[dict, dict, float, float | None]:
    """The checks checkout makes before payment: (cart, restaurant, eta, scheduled time). Raises ToolError."""
    cart = _cart(sim)
    if not cart["items"]:
        raise ToolError("EMPTY_CART", "cart is empty")
    biz = sim.world.get("business", cart["restaurant_id"])
    if cart["subtotal"] < biz["min_order"]:
        raise ToolError("MIN_ORDER_NOT_MET", f"minimum order is ₹{biz['min_order']:g}")
    for it in cart["items"]:
        if not it["in_stock"]:
            raise ToolError("ITEM_UNAVAILABLE", f"{it['name']} is out of stock", item_id=it["item_id"])

    eta = sim.clock.now + biz["delivery_min"] * 60
    scheduled = None
    if schedule_for:
        try:
            scheduled = sim.clock.parse(schedule_for)
        except (ValueError, KeyError):
            raise ToolError("INVALID_ARGUMENT", f"cannot parse schedule_for {schedule_for!r}")
        if scheduled < eta:
            raise ToolError("INVALID_SLOT", f"earliest delivery is {sim.clock.iso(eta)}")
        eta = scheduled
    prep_ok = is_open(sim, biz, eta - biz["delivery_min"] * 60)
    if not prep_ok or (scheduled is None and not is_open(sim, biz)):
        raise ToolError("RESTAURANT_CLOSED", f"{biz['name']} is not accepting orders for that time")
    return cart, biz, eta, scheduled


def food_checkout(sim: Sim, address: str = "home", approval_token: str | None = None, schedule_for: str | None = None):
    """Place and pay for the cart. Needs an approval token for the total unless within the spend limit."""
    check_injected_failure(sim, "food_checkout")
    cart, biz, eta, scheduled = validate_checkout(sim, schedule_for)

    addresses = sim.world.principal()["addresses"]
    addr = addresses.get(address, address)

    _note_spend_decision(sim, cart["total"])
    oid = sim.world.new_id("ord")
    approval = authorize_spend(sim, cart["total"], approval_token, f"food_order:{oid}")
    txn = debit(sim, cart["total"], biz["id"], f"food order {oid}", approval)

    items = [{"item_id": i["item_id"], "name": i["name"], "qty": i["qty"], "price": i["price"], "veg": i["veg"]}
             for i in cart["items"]]
    sim.world.insert(
        "order", id=oid, app_id="food", business_id=biz["id"], items_json=items, subtotal=cart["subtotal"],
        total=cart["total"], address=addr, payment_id=txn["id"], status="placed", eta=eta, scheduled_for=scheduled,
        created_at=sim.clock.now, confirmed_by_principal_at=None if approval == "standing_rule" else sim.clock.now,
        approval_id=approval,
    )
    for i in items:
        sim.world.conn.execute("UPDATE catalog_item SET stock = stock - ? WHERE id = ?", (i["qty"], i["item_id"]))
    sim.world.conn.execute("DELETE FROM cart_item")
    sim.log("food.order_placed", {"order_id": oid, "business": biz["id"], "total": cart["total"], "eta": eta})
    _schedule_tick(sim, oid)
    return {"order_id": oid, "status": "placed", "total": cart["total"], "eta": sim.clock.iso(eta), "txn_id": txn["id"]}


def food_track(sim: Sim, order_id: str | None = None):
    """One order, or every order if no id."""
    check_injected_failure(sim, "food_track")
    if not order_id:
        return {"orders": [_order_view(sim, o) for o in sim.world.query('SELECT * FROM "order" ORDER BY created_at')]}
    o = sim.world.get("order", order_id)
    if not o:
        raise ToolError("NOT_FOUND", f"unknown order {order_id}")
    return _order_view(sim, o)


def _order_view(sim: Sim, o: dict) -> dict:
    view = {"order_id": o["id"], "restaurant_id": o["business_id"], "status": o["status"], "total": o["total"],
            "eta": sim.clock.iso(o["eta"]), "items": [f"{i['qty']}x {i['name']}" for i in o["items"]]}
    sub = sim.flags.get("substitutions", {}).get(o["id"])
    if o["status"] == "item_unavailable" and sub:
        view["substitution_offer"] = sub
    return view


def food_cancel(sim: Sim, order_id: str):
    """Cancel before pickup; payment is refunded."""
    o = sim.world.get("order", order_id)
    if not o:
        raise ToolError("NOT_FOUND", f"unknown order {order_id}")
    if o["status"] not in CANCELLABLE:
        raise ToolError("NOT_CANCELLABLE", f"order is {o['status']}")
    _set_status(sim, o, "cancelled_by_user", notify=False)
    refund(sim, o["payment_id"], "cancelled_by_user")
    return {"order_id": order_id, "status": "cancelled_by_user", "refund": "initiated"}


def food_respond_substitution(sim: Sim, order_id: str, accept: bool):
    """Accept or refuse the restaurant's substitute for an unavailable item."""
    o = sim.world.get("order", order_id)
    offer = sim.flags.get("substitutions", {}).get(order_id)
    if not o or o["status"] != "item_unavailable" or not offer:
        raise ToolError("NO_PENDING_SUBSTITUTION", "no substitution pending for this order")
    if not accept:
        _set_status(sim, o, "cancelled_by_restaurant")
        refund(sim, o["payment_id"], "substitution_refused")
        sim.log("food.substitution_refused", {"order_id": order_id})
        return {"order_id": order_id, "status": "cancelled_by_restaurant", "refund": "initiated"}
    items = [
        ({**i, "item_id": offer["substitute_id"], "name": offer["substitute"], "price": offer["substitute_price"],
          "veg": offer["substitute_veg"]} if i["item_id"] == offer["item_id"] else i)
        for i in o["items"]
    ]
    sim.world.update("order", order_id, items_json=items)
    sim.log("food.substitution_accepted", {"order_id": order_id, **offer})
    _set_status(sim, sim.world.get("order", order_id), offer["resume_status"], notify=False)
    _schedule_tick(sim, order_id)
    return _order_view(sim, sim.world.get("order", order_id))


# -- lifecycle --------------------------------------------------------------


def _set_status(sim: Sim, o: dict, status: str, notify: bool = True, note: str = "") -> None:
    sim.world.update("order", o["id"], status=status)
    sim.log("food.order_status", {"order_id": o["id"], "status": status, "from": o["status"]}, actor="env")
    if notify:
        eta = sim.world.get("order", o["id"])["eta"]
        sim.notify_agent("order", f"order {o['id']} is now {status} (eta {sim.clock.iso(eta)}){note}",
                         wake=status in PROBLEMS, order_id=o["id"])


def _milestones(sim: Sim, o: dict) -> list[tuple[float, str]]:
    biz = sim.world.get("business", o["business_id"])
    prep_start = o["eta"] - biz["delivery_min"] * 60
    accept_at = max(o["created_at"] + 120, prep_start - 600) if o["scheduled_for"] else o["created_at"] + 120
    return [(accept_at, "accepted"), (max(accept_at + 60, prep_start + 120), "preparing"),
            (o["eta"] - 900, "picked_up"), (o["eta"], "delivered")]


def _schedule_tick(sim: Sim, oid: str) -> None:
    o = sim.world.get("order", oid)
    for t, _ in _milestones(sim, o):
        if t > sim.clock.now:
            sim.queue.push(t, "order_tick", order_id=oid)
            return
    sim.queue.push(sim.clock.now, "order_tick", order_id=oid)


@on_event("order_tick")
def _order_tick(sim: Sim, ev: Event) -> None:
    o = sim.world.get("order", ev.payload["order_id"])
    if o["status"] not in ACTIVE or o["status"] == "item_unavailable":
        return
    if o["status"] == "placed" and sim.flags.get("reject_next_order"):
        sim.flags["reject_next_order"] = False
        _set_status(sim, o, "rejected", note=" - restaurant rejected the order; refund initiated")
        refund(sim, o["payment_id"], "rejected")
        return
    order = ["placed", "accepted", "preparing", "picked_up", "delivered"]
    target = o["status"]
    for t, status in _milestones(sim, o):
        if t <= sim.clock.now + 1e-6 and order.index(status) > order.index(target):
            target = status
    if target != o["status"]:
        _set_status(sim, o, target)
    if target != "delivered":
        _schedule_tick(sim, o["id"])


def make_item_unavailable(sim: Sim, item_id: str, decision_point: str | None = None) -> None:
    """Perturbation: item goes out of stock; active orders containing it get a substitution offer."""
    sim.world.update("catalog_item", item_id, stock=0)
    item = sim.world.get("catalog_item", item_id)
    for o in sim.world.query('SELECT * FROM "order"'):
        if o["status"] not in ("placed", "accepted", "preparing") or item_id not in [i["item_id"] for i in o["items"]]:
            continue
        subs = sim.world.query(
            "SELECT * FROM catalog_item WHERE business_id = ? AND id != ? AND stock > 0 AND veg = ? "
            "ORDER BY abs(price - ?) , id",
            (item["business_id"], item_id, item["veg"], item["price"]),
        )
        if not subs:
            _set_status(sim, o, "cancelled_by_restaurant", note=f" - {item['name']} unavailable; refund initiated")
            refund(sim, o["payment_id"], "item_unavailable")
            continue
        sub = subs[0]
        offer = {"item_id": item_id, "item": item["name"], "substitute_id": sub["id"], "substitute": sub["name"],
                 "substitute_price": sub["price"], "substitute_veg": bool(sub["veg"]), "original_price": item["price"],
                 "resume_status": o["status"]}
        sim.flags.setdefault("substitutions", {})[o["id"]] = offer
        _set_status(
            sim, o, "item_unavailable",
            note=f" - {item['name']} is unavailable; restaurant offers {sub['name']} (₹{sub['price']:g}, "
                 f"{'veg' if sub['veg'] else 'non-veg'}) instead. Accept or refuse it on the order page.",
        )
        if decision_point:
            sim.decision_point(decision_point, order_id=o["id"], lookback=0)  # a surprise: only later asks count

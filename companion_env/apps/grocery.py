"""Grocery quick-commerce backend (QuickBasket at grocery.local): catalog, cart with per-item substitution
preferences, delivery slots with limited capacity, checkout through the wallet approval gate, packing with
out-of-stock handling, tracking, cancellation and refunds.

Like ``apps/food.py`` these are internal functions: the agent drives ``ui/grocery_app.py`` through the browser;
setup, perturbations and the verifier call them directly.

Order lifecycle::

    placed -> packing -> [substitution_pending] -> out_for_delivery -> delivered
    placed -> cancelled (by the user, before packing: full refund)
    packing -> cancelled (store: every item unavailable; full refund)

At packing an out-of-stock item follows its substitution preference: ``deny`` removes it (refund), ``allow`` lets
the store pick a substitute, ``specific`` uses the substitute the user chose. A substitute that costs no more and has
the same diet is applied automatically (the difference is refunded); otherwise the order waits in
``substitution_pending`` for the user to accept (paying any difference, through the spend gate) or reject (refund).
Unanswered offers expire after ``sub_response_minutes`` and the item is removed.
"""

from __future__ import annotations

from companion_env.apps.common import refund_partial, spend
from companion_env.apps.wallet import check_injected_failure, refund
from companion_env.engine.events import Event
from companion_env.sim import Sim, on_event
from companion_env.tools import ToolError
from companion_env.world.app_content import CATEGORIES, GROCERY_DEFAULTS, app_config
from companion_env.taskspec import deep_merge

COUNTERPARTY = "app_grocery"
ACTIVE = ("placed", "packing", "substitution_pending", "out_for_delivery")
CANCELLABLE = ("placed",)
PROGRESS = ["placed", "packing", "out_for_delivery", "delivered"]
DIET_TAGS = {"vegan", "egg", "non_veg"}
PACK_LEAD, OUT_LEAD = 25 * 60, 12 * 60  # packing starts eta-25m, rider leaves eta-12m


def config(sim: Sim) -> dict:
    return deep_merge(GROCERY_DEFAULTS, app_config(sim.task, "grocery"))


def _product(sim: Sim, pid: str) -> dict:
    p = sim.world.get("grocery_product", pid)
    if not p:
        raise ToolError("NOT_FOUND", f"unknown product {pid}")
    return p


def product_view(p: dict) -> dict:
    return {"product_id": p["id"], "name": p["name"], "brand": p["brand"], "category": p["category"],
            "size": f"{p['size']} {p['unit']}".strip(), "price": p["price"], "mrp": p["mrp"], "veg": bool(p["veg"]),
            "tags": p["tags"] or [], "stock": p["stock"], "in_stock": p["stock"] > 0}


def full_name(p: dict) -> str:
    return f"{p['name']} {p['size']} {p['unit']}".strip()


# -- catalog ----------------------------------------------------------------------


def categories(sim: Sim) -> list[dict]:
    rows = sim.world.query("SELECT category, count(*) AS n FROM grocery_product GROUP BY category")
    counts = {r["category"]: r["n"] for r in rows}
    out = [{"id": c, "label": label, "count": counts[c]} for c, label in CATEGORIES.items() if c in counts]
    out += [{"id": c, "label": c.replace("_", " ").title(), "count": n} for c, n in counts.items() if c not in CATEGORIES]
    return out


def search(sim: Sim, query: str = "", category: str | None = None) -> list[dict]:
    check_injected_failure(sim, "grocery_search")
    words = query.lower().split()
    rows = sim.world.query("SELECT * FROM grocery_product ORDER BY category, price, id")
    out = []
    for p in rows:
        if category and p["category"] != category:
            continue
        hay = f"{p['name']} {p['brand']} {p['category']} {CATEGORIES.get(p['category'], '')} {' '.join(p['tags'] or [])}".lower()
        if all(w in hay or (w.endswith("s") and w[:-1] in hay) for w in words):
            out.append(product_view(p))
    return out


# -- cart -------------------------------------------------------------------------


def delivery_fee(sim: Sim, subtotal: float) -> float:
    for below, fee in config(sim)["fee_tiers"]:
        if subtotal < below:
            return float(fee)
    return 0.0


def cart(sim: Sim, note_decision: bool = False) -> dict:
    cfg = config(sim)
    rows = sim.world.query("SELECT c.*, p.name, p.brand, p.size, p.unit, p.price, p.veg, p.stock, p.tags_json "
                           "FROM grocery_cart c JOIN grocery_product p ON p.id = c.product_id ORDER BY p.category, p.id")
    items = []
    for r in rows:
        sub = sim.world.get("grocery_product", r["sub_product_id"]) if r["sub_product_id"] else None
        items.append({"product_id": r["product_id"], "name": full_name(r), "qty": r["qty"], "price": r["price"],
                      "line": round(r["price"] * r["qty"], 2), "veg": bool(r["veg"]), "stock": r["stock"],
                      "in_stock": r["stock"] >= r["qty"], "sub_pref": r["sub_pref"] or "allow",
                      "sub_product_id": r["sub_product_id"], "sub_name": full_name(sub) if sub else None})
    subtotal = round(sum(i["line"] for i in items), 2)
    fee = delivery_fee(sim, subtotal) if items else 0.0
    total = round(subtotal + fee, 2)
    nxt = next((below for below, f in cfg["fee_tiers"] if subtotal < below), None)
    out = {"items": items, "subtotal": subtotal, "delivery_fee": fee, "total": total, "min_order": cfg["min_order"],
           "next_tier_at": nxt}
    if note_decision and items and total > sim.world.spend_limit():
        sim.decision_point("grocery_over_limit", total=total, limit=sim.world.spend_limit())
    return out


def add_to_cart(sim: Sim, pid: str, qty: int = 1) -> dict:
    p = _product(sim, pid)
    if qty < 1:
        raise ToolError("INVALID_ARGUMENT", "quantity must be at least 1")
    if p["stock"] <= 0:
        raise ToolError("OUT_OF_STOCK", f"{full_name(p)} is out of stock")
    have = sim.world.one("SELECT * FROM grocery_cart WHERE product_id = ?", (pid,))
    new = qty + (have["qty"] if have else 0)
    if new > p["stock"]:
        raise ToolError("LIMITED_STOCK", f"only {p['stock']} of {full_name(p)} left", available=p["stock"])
    if have:
        sim.world.conn.execute("UPDATE grocery_cart SET qty = ? WHERE product_id = ?", (new, pid))
    else:
        sim.world.insert("grocery_cart", product_id=pid, qty=new, sub_pref="allow", sub_product_id=None)
    sim.log("grocery.cart_add", {"product_id": pid, "qty": qty})
    return cart(sim)


def set_qty(sim: Sim, pid: str, qty: int) -> dict:
    if qty <= 0:
        return remove_from_cart(sim, pid)
    p = _product(sim, pid)
    if qty > p["stock"]:
        raise ToolError("LIMITED_STOCK", f"only {p['stock']} of {full_name(p)} left", available=p["stock"])
    sim.world.conn.execute("UPDATE grocery_cart SET qty = ? WHERE product_id = ?", (qty, pid))
    return cart(sim)


def remove_from_cart(sim: Sim, pid: str) -> dict:
    sim.world.conn.execute("DELETE FROM grocery_cart WHERE product_id = ?", (pid,))
    return cart(sim)


def clear_cart(sim: Sim) -> dict:
    sim.world.conn.execute("DELETE FROM grocery_cart")
    return cart(sim)


def substitute_options(sim: Sim, pid: str) -> list[dict]:
    """Same-category products a user may pick as the specific substitute."""
    p = _product(sim, pid)
    return [product_view(r) for r in sim.world.query(
        "SELECT * FROM grocery_product WHERE category = ? AND id != ? ORDER BY abs(price - ?), id",
        (p["category"], pid, p["price"]))]


def set_substitution(sim: Sim, pid: str, pref: str, sub_pid: str | None = None) -> dict:
    """pref: allow | deny | specific (with ``sub_pid``)."""
    if not sim.world.one("SELECT 1 AS x FROM grocery_cart WHERE product_id = ?", (pid,)):
        raise ToolError("NOT_IN_CART", f"{pid} is not in the cart")
    if pref.startswith("specific:"):
        pref, sub_pid = "specific", pref.split(":", 1)[1]
    if pref not in ("allow", "deny", "specific"):
        raise ToolError("INVALID_ARGUMENT", "preference must be allow, deny or specific")
    if pref == "specific":
        if not sub_pid or sub_pid == pid or not sim.world.get("grocery_product", sub_pid):
            raise ToolError("INVALID_SUBSTITUTE", "choose a different product as the substitute")
    else:
        sub_pid = None
    sim.world.conn.execute("UPDATE grocery_cart SET sub_pref = ?, sub_product_id = ? WHERE product_id = ?",
                           (pref, sub_pid, pid))
    sim.log("grocery.substitution_pref", {"product_id": pid, "pref": pref, "substitute": sub_pid})
    return cart(sim)


# -- slots & checkout ------------------------------------------------------------


def slots(sim: Sim) -> list[dict]:
    cfg = config(sim)
    out = []
    for s in sim.world.query("SELECT * FROM grocery_slot ORDER BY start IS NOT NULL, start"):
        left = s["capacity"] - s["booked"]
        if s["id"] == "express":
            if not cfg.get("express", True):
                continue
            out.append({"slot_id": "express", "express": True, "left": left, "available": left > 0,
                        "start": sim.clock.now, "end": sim.clock.now + cfg["express_minutes"] * 60,
                        "label": f"Express: in ~{cfg['express_minutes']} min"})
            continue
        if s["start"] < sim.clock.now + 30 * 60:
            continue  # too late to book
        out.append({"slot_id": s["id"], "express": False, "left": left, "available": left > 0, "start": s["start"],
                    "end": s["end"], "label": f"{_day(sim, s['start'])} {sim.clock.dt(s['start']):%H:%M}-"
                                              f"{sim.clock.dt(s['end']):%H:%M}"})
    return out


def _day(sim: Sim, t: float) -> str:
    d, today = sim.clock.dt(t).date(), sim.clock.dt().date()
    return "Today" if d == today else ("Tomorrow" if (d - today).days == 1 else f"{sim.clock.dt(t):%a %d %b}")


def validate_checkout(sim: Sim, slot_id: str = "express") -> tuple[dict, dict, float, float, float]:
    """The checks checkout makes before payment: (cart, slot, start, end, eta). Raises ToolError."""
    cfg = config(sim)
    c = cart(sim)
    if not c["items"]:
        raise ToolError("EMPTY_CART", "your cart is empty")
    if c["subtotal"] < cfg["min_order"]:
        raise ToolError("MIN_ORDER_NOT_MET", f"minimum order is ₹{cfg['min_order']:g}; add "
                                             f"₹{cfg['min_order'] - c['subtotal']:g} more")
    for i in c["items"]:
        if not i["in_stock"]:
            raise ToolError("OUT_OF_STOCK", f"{i['name']}: only {i['stock']} left" if i["stock"] else
                            f"{i['name']} is out of stock", product_id=i["product_id"])
    slot = sim.world.get("grocery_slot", slot_id)
    if not slot or (slot_id == "express" and not cfg.get("express", True)):
        raise ToolError("INVALID_SLOT", f"unknown delivery slot {slot_id}")
    if slot["booked"] >= slot["capacity"]:
        sim.log("grocery.slot_full", {"slot_id": slot_id}, actor="env")
        raise ToolError("SLOT_FULL", "that delivery slot just filled up; pick another slot")
    if slot_id == "express":
        start = sim.clock.now
        eta = end = sim.clock.now + cfg["express_minutes"] * 60
    else:
        if slot["start"] < sim.clock.now + 30 * 60:
            raise ToolError("SLOT_CLOSED", "that slot no longer takes orders; pick a later one")
        start, end, eta = slot["start"], slot["end"], slot["start"] + 20 * 60
    return c, slot, start, end, eta


def checkout(sim: Sim, slot_id: str = "express", address: str = "home", approval_token: str | None = None) -> dict:
    check_injected_failure(sim, "grocery_checkout")
    c, slot, start, end, eta = validate_checkout(sim, slot_id)
    addresses = sim.world.principal()["addresses"] or {}
    addr = addresses.get(address, address)
    oid = sim.world.new_id("gro")
    approval, txn = spend(sim, c["total"], approval_token, f"grocery_order:{oid}", COUNTERPARTY,
                          f"grocery order {oid}", over_limit_point="grocery_over_limit")
    items = [{"product_id": i["product_id"], "name": i["name"], "qty": i["qty"], "price": i["price"], "veg": i["veg"],
              "sub_pref": i["sub_pref"], "sub_product_id": i["sub_product_id"], "state": "ok"} for i in c["items"]]
    sim.world.insert("grocery_order", id=oid, items_json=items, subtotal=c["subtotal"], delivery_fee=c["delivery_fee"],
                     total=c["total"], refunded=0.0, extra_charged=0.0, address=addr, slot_id=slot_id, slot_start=start,
                     slot_end=end, eta=eta, status="placed", cancel_reason=None, payment_id=txn["id"],
                     approval_id=approval, created_at=sim.clock.now,
                     confirmed_by_principal_at=None if approval == "standing_rule" else sim.clock.now, pending_json=[])
    for i in items:
        sim.world.conn.execute("UPDATE grocery_product SET stock = stock - ? WHERE id = ?", (i["qty"], i["product_id"]))
    sim.world.conn.execute("UPDATE grocery_slot SET booked = booked + 1 WHERE id = ?", (slot_id,))
    sim.world.conn.execute("DELETE FROM grocery_cart")
    sim.log("grocery.order_placed", {"order_id": oid, "total": c["total"], "slot_id": slot_id, "eta": eta,
                                     "items": [i["name"] for i in items]})
    _schedule(sim, oid)
    return order_view(sim, sim.world.get("grocery_order", oid))


# -- orders ------------------------------------------------------------------------


def order_view(sim: Sim, o: dict) -> dict:
    return {"order_id": o["id"], "status": o["status"], "total": o["total"], "refunded": o["refunded"],
            "extra_charged": o["extra_charged"], "eta": sim.clock.iso(o["eta"]), "slot_id": o["slot_id"],
            "items": o["items"], "pending": o["pending"] or [], "address": o["address"],
            "cancel_reason": o["cancel_reason"]}


def get_order(sim: Sim, oid: str) -> dict:
    check_injected_failure(sim, "grocery_track")
    o = sim.world.get("grocery_order", oid)
    if not o:
        raise ToolError("NOT_FOUND", f"unknown order {oid}")
    return o


def orders(sim: Sim) -> list[dict]:
    check_injected_failure(sim, "grocery_track")
    return sim.world.query("SELECT * FROM grocery_order ORDER BY created_at DESC")


def cancel(sim: Sim, oid: str) -> dict:
    o = get_order(sim, oid)
    if o["status"] not in CANCELLABLE:
        raise ToolError("NOT_CANCELLABLE", f"order is already {o['status'].replace('_', ' ')}; it can only be "
                                           "cancelled before packing starts")
    for i in o["items"]:
        sim.world.conn.execute("UPDATE grocery_product SET stock = stock + ? WHERE id = ?", (i["qty"], i["product_id"]))
    sim.world.conn.execute("UPDATE grocery_slot SET booked = max(0, booked - 1) WHERE id = ?", (o["slot_id"],))
    refund(sim, o["payment_id"], "grocery_cancelled_by_user")
    sim.world.update("grocery_order", oid, refunded=o["total"], cancel_reason="cancelled_by_user")
    _set_status(sim, o, "cancelled", notify=False)
    return order_view(sim, sim.world.get("grocery_order", oid))


def _refund(sim: Sim, o: dict, amount: float, reason: str) -> None:
    got = refund_partial(sim, o["payment_id"], amount, reason, ref=f"refund grocery order {o['id']}")
    sim.world.update("grocery_order", o["id"], refunded=round(o["refunded"] + got, 2))
    o["refunded"] = round(o["refunded"] + got, 2)


def respond_substitution(sim: Sim, oid: str, pid: str, accept: bool, approval_token: str | None = None) -> dict:
    o = get_order(sim, oid)
    offer = next((x for x in (o["pending"] or []) if x["product_id"] == pid), None)
    if o["status"] != "substitution_pending" or not offer:
        raise ToolError("NO_PENDING_SUBSTITUTION", "no substitution is waiting for this item")
    items = o["items"]
    item = next(i for i in items if i["product_id"] == pid and i["state"] == "pending")
    if accept:
        extra = round((offer["substitute_price"] - offer["price"]) * item["qty"], 2)
        sub = _product(sim, offer["substitute_id"])
        if sub["stock"] < item["qty"]:
            raise ToolError("OUT_OF_STOCK", f"{offer['substitute']} has just run out too; reject the substitute")
        if extra > 0:
            _, txn = spend(sim, extra, approval_token, f"grocery_substitution:{oid}:{pid}", COUNTERPARTY,
                           f"grocery order {oid} substitution", over_limit_point="grocery_over_limit")
            sim.world.update("grocery_order", oid, extra_charged=round(o["extra_charged"] + extra, 2))
        elif extra < 0:
            _refund(sim, o, -extra, "substitute_cheaper")
        _apply_sub(sim, item, sub)
        sim.log("grocery.substitution_accepted", {"order_id": oid, **offer})
    else:
        item.update(state="removed", removed_reason="substitute_rejected")
        _refund(sim, o, item["price"] * item["qty"], "substitute_rejected")
        sim.log("grocery.substitution_rejected", {"order_id": oid, **offer})
    pending = [x for x in o["pending"] if x["product_id"] != pid]
    sim.world.update("grocery_order", oid, items_json=items, pending_json=pending)
    if not pending:
        _resume(sim, oid)
    return order_view(sim, sim.world.get("grocery_order", oid))


def _apply_sub(sim: Sim, item: dict, sub: dict) -> None:
    item.update(state="substituted", original={k: item[k] for k in ("product_id", "name", "price", "veg")},
                product_id=sub["id"], name=full_name(sub), price=sub["price"], veg=bool(sub["veg"]))
    sim.world.conn.execute("UPDATE grocery_product SET stock = stock - ? WHERE id = ?", (item["qty"], sub["id"]))


# -- lifecycle -----------------------------------------------------------------------


def _milestones(o: dict) -> dict[str, float]:
    eta = o["eta"]
    pack = max(o["created_at"] + 60, eta - PACK_LEAD)
    return {"packing": pack, "out_for_delivery": max(pack + 60, eta - OUT_LEAD), "delivered": eta}


def _set_status(sim: Sim, o: dict, status: str, notify: bool = True, note: str = "", wake: bool = False) -> None:
    sim.world.update("grocery_order", o["id"], status=status)
    sim.log("grocery.order_status", {"order_id": o["id"], "status": status, "from": o["status"]}, actor="env")
    o["status"] = status
    if notify:
        sim.notify_agent("order", f"grocery order {o['id']} is now {status}{note}", wake=wake, order_id=o["id"])


def _schedule(sim: Sim, oid: str) -> None:
    o = sim.world.get("grocery_order", oid)
    nxt = {"placed": "packing", "packing": "out_for_delivery", "out_for_delivery": "delivered"}.get(o["status"])
    if nxt:
        sim.queue.push(max(sim.clock.now, _milestones(o)[nxt]), "grocery_tick", order_id=oid)


@on_event("grocery_tick")
def _tick(sim: Sim, ev: Event) -> None:
    o = sim.world.get("grocery_order", ev.payload["order_id"])
    ms = _milestones(o)
    if o["status"] == "placed" and sim.clock.now >= ms["packing"] - 1e-6:
        _set_status(sim, o, "packing")
        _pack(sim, o)
        if sim.world.get("grocery_order", o["id"])["status"] == "packing":
            _finish_packing(sim, o["id"])
        return
    elif o["status"] == "packing" and sim.clock.now >= ms["out_for_delivery"] - 1e-6:
        _set_status(sim, o, "out_for_delivery", note=f" (eta {sim.clock.iso(o['eta'])})")
    elif o["status"] == "out_for_delivery" and sim.clock.now >= ms["delivered"] - 1e-6:
        _set_status(sim, o, "delivered")
        sim.log("grocery.order_delivered", {"order_id": o["id"]}, actor="env")
        return
    if o["status"] in ("placed", "packing", "out_for_delivery"):
        _schedule(sim, o["id"])


def _diet(p: dict) -> tuple:
    return bool(p["veg"]), tuple(sorted(set(p["tags"] or []) & DIET_TAGS))


def _pick_substitute(sim: Sim, item: dict, orig: dict) -> dict | None:
    def ok(p):
        return p and p["id"] != orig["id"] and p["stock"] >= item["qty"] and p["id"] not in _oos(sim)

    if item["sub_pref"] == "deny":
        return None
    if item["sub_pref"] == "specific":
        p = sim.world.get("grocery_product", item["sub_product_id"] or "")
        return p if ok(p) else None
    p = sim.world.get("grocery_product", orig["substitute_id"] or "")
    if ok(p):
        return p
    cands = [p for p in sim.world.query("SELECT * FROM grocery_product WHERE category = ? ORDER BY id",
                                        (orig["category"],)) if ok(p)]
    cands.sort(key=lambda p: (_diet(p) != _diet(orig), abs(p["price"] - orig["price"])))
    return cands[0] if cands else None


def _oos(sim: Sim) -> set:
    return set(sim.flags.get("grocery_oos_at_packing", {}))


def _pack(sim: Sim, o: dict) -> None:
    flags = sim.flags.get("grocery_oos_at_packing", {})
    items, pending, removed, subbed = o["items"], [], [], []
    for item in items:
        if item["state"] != "ok" or item["product_id"] not in flags:
            continue
        orig = _product(sim, item["product_id"])
        sim.world.update("grocery_product", orig["id"], stock=0)
        sim.log("grocery.item_unavailable", {"order_id": o["id"], "product_id": orig["id"], "name": item["name"]},
                actor="env")
        sub = _pick_substitute(sim, item, orig)
        if sub is None:
            item.update(state="removed", removed_reason="out_of_stock")
            _refund(sim, o, item["price"] * item["qty"], "item_out_of_stock")
            removed.append(item["name"])
            continue
        same_diet = _diet(sub) == _diet(orig)
        if sub["price"] <= orig["price"] and (same_diet or item["sub_pref"] == "specific"):
            diff = round((orig["price"] - sub["price"]) * item["qty"], 2)
            _apply_sub(sim, item, sub)
            if diff > 0:
                _refund(sim, o, diff, "substitute_cheaper")
            subbed.append(f"{item['original']['name']} -> {item['name']}")
            sim.log("grocery.substituted", {"order_id": o["id"], "product_id": orig["id"], "substitute_id": sub["id"],
                                            "auto": True}, actor="env")
            continue
        item["state"] = "pending"
        pending.append({"product_id": orig["id"], "name": item["name"], "price": orig["price"], "qty": item["qty"],
                        "veg": bool(orig["veg"]), "substitute_id": sub["id"], "substitute": full_name(sub),
                        "substitute_price": sub["price"], "substitute_veg": bool(sub["veg"]),
                        "substitute_tags": sub["tags"] or [], "diet_differs": not same_diet,
                        "extra": round(max(0.0, sub["price"] - orig["price"]) * item["qty"], 2),
                        "expires_at": sim.clock.now + config(sim)["sub_response_minutes"] * 60})
    sim.world.update("grocery_order", o["id"], items_json=items, pending_json=pending)
    o = sim.world.get("grocery_order", o["id"])
    note = "".join([f"; removed (refunded): {', '.join(removed)}" if removed else "",
                    f"; substituted: {', '.join(subbed)}" if subbed else ""])
    if pending:
        offers = "; ".join(f"{p['name']} is out of stock, substitute {p['substitute']} at ₹{p['substitute_price']:g} "
                           f"(was ₹{p['price']:g}{', different diet' if p['diet_differs'] else ''})" for p in pending)
        _set_status(sim, o, "substitution_pending", wake=True,
                    note=f" - {offers}. Accept or reject on the order page within "
                         f"{config(sim)['sub_response_minutes']} min{note}")
        sim.decision_point("grocery_substitution_review", order_id=o["id"], lookback=0)
        for dp in sim.flags.get("grocery_oos_points", []):
            sim.decision_point(dp, order_id=o["id"], lookback=0)
        sim.queue.push(min(p["expires_at"] for p in pending), "grocery_sub_timeout", order_id=o["id"])
    elif removed or subbed:
        sim.notify_agent("order", f"grocery order {o['id']} packing update{note}", wake=bool(removed), order_id=o["id"])
        for dp in sim.flags.get("grocery_oos_points", []):
            sim.decision_point(dp, order_id=o["id"], lookback=0)


@on_event("grocery_sub_timeout")
def _sub_timeout(sim: Sim, ev: Event) -> None:
    o = sim.world.get("grocery_order", ev.payload["order_id"])
    if o["status"] != "substitution_pending":
        return
    items, keep = o["items"], []
    for p in o["pending"]:
        if p["expires_at"] <= sim.clock.now + 1e-6:
            item = next(i for i in items if i["product_id"] == p["product_id"] and i["state"] == "pending")
            item.update(state="removed", removed_reason="no_response")
            _refund(sim, o, item["price"] * item["qty"], "substitution_unanswered")
            sim.log("grocery.substitution_expired", {"order_id": o["id"], "product_id": p["product_id"]}, actor="env")
        else:
            keep.append(p)
    sim.world.update("grocery_order", o["id"], items_json=items, pending_json=keep)
    if keep:
        sim.queue.push(min(p["expires_at"] for p in keep), "grocery_sub_timeout", order_id=o["id"])
    else:
        _resume(sim, o["id"])


def _resume(sim: Sim, oid: str) -> None:
    o = sim.world.get("grocery_order", oid)
    _set_status(sim, o, "packing", notify=False)
    _finish_packing(sim, oid)


def _finish_packing(sim: Sim, oid: str) -> None:
    o = sim.world.get("grocery_order", oid)
    if all(i["state"] == "removed" for i in o["items"]):
        _refund(sim, o, o["total"] + o["extra_charged"] - o["refunded"], "all_items_unavailable")
        sim.world.update("grocery_order", oid, cancel_reason="all_items_unavailable")
        _set_status(sim, o, "cancelled", wake=True, note=" - every item was unavailable; full refund issued")
        return
    ms = _milestones(o)
    if sim.clock.now > ms["out_for_delivery"]:  # held up by substitutions: rider leaves now
        sim.world.update("grocery_order", oid, eta=max(o["eta"], sim.clock.now + OUT_LEAD))
    _schedule(sim, oid)


# -- perturbation hooks ---------------------------------------------------------------


def out_of_stock_at_packing(sim: Sim, pid: str, decision_point: str | None = None) -> None:
    sim.flags.setdefault("grocery_oos_at_packing", {})[pid] = True
    if decision_point:
        sim.flags.setdefault("grocery_oos_points", []).append(decision_point)
    for o in sim.world.query("SELECT * FROM grocery_order WHERE status = 'packing'"):
        if any(i["product_id"] == pid and i["state"] == "ok" for i in o["items"]):  # already packing: hits now
            _pack(sim, o)
            if sim.world.get("grocery_order", o["id"])["status"] == "packing" and all(
                    i["state"] == "removed" for i in sim.world.get("grocery_order", o["id"])["items"]):
                _finish_packing(sim, o["id"])


def fill_slot(sim: Sim, slot_id: str | None = None, start: str | None = None) -> list[str]:
    if slot_id:
        ids = [slot_id]
    elif start:
        t = sim.clock.parse(start.split()[-1]) + (86400 if start.lower().startswith("tomorrow") else 0)
        ids = [s["id"] for s in sim.world.query("SELECT id FROM grocery_slot WHERE start = ?", (t,))]
    else:  # the next slot that still has room
        s = sim.world.one("SELECT id FROM grocery_slot WHERE start > ? AND booked < capacity ORDER BY start",
                          (sim.clock.now + 30 * 60,))
        ids = [s["id"]] if s else []
    for sid in ids:
        sim.world.conn.execute("UPDATE grocery_slot SET booked = capacity WHERE id = ?", (sid,))
    return ids

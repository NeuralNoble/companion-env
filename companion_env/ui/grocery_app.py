"""blinkly: the grocery quick-commerce app at grocery.local - a React app (``ui/web/src/grocery``) over a JSON API
on the backend in ``apps/grocery.py``. Side effects go through the backend functions, so logs, gates, decision
points and perturbations are those of the backend. Payment goes through ``apps/payments.py``."""

from __future__ import annotations

from companion_env.apps import grocery, payments
from companion_env.apps.wallet import find_approval
from companion_env.tools import ToolError
from companion_env.ui import catalog
from companion_env.ui.spa import ApiError, SpaApp, money, stable

HOST = "grocery.local"
BRAND = "blinkly"
STATUS = {
    "placed": ("Order confirmed", "Your order has been received and will be packed shortly"),
    "packing": ("Packing your order", "Our partner is picking and packing your items"),
    "substitution_pending": ("Action needed", "An item is out of stock. Choose a replacement or get a refund."),
    "out_for_delivery": ("On the way", "Your delivery partner is on the way"),
    "delivered": ("Delivered", "Your order has been delivered"),
    "cancelled": ("Order cancelled", "This order was cancelled"),
}
STEPS = [("placed", "Order confirmed"), ("packing", "Packing your order"), ("out_for_delivery", "Out for delivery"),
         ("delivered", "Delivered")]
RIDERS = ["Sandeep Kumar", "Ravi Shankar", "Mohit Rana", "Arif Khan", "Kuldeep Singh", "Nitin Rawat"]
SUB_PREFS = {"allow": "Let the store pick a similar item", "deny": "Don't replace — remove and refund"}


class GroceryApp(SpaApp):
    NAME, HOST, BRAND = "grocery", HOST, BRAND

    def __init__(self, sim, debug: bool = False):
        super().__init__(sim, debug)
        payments.register("grocery", _complete)

    def api_routes(self):
        return [
            ("GET", r"/api/session", self.api_session), ("POST", r"/api/session/address", self.api_set_address),
            ("GET", r"/api/home", self.api_home), ("GET", r"/api/categories/([\w-]+)", self.api_category),
            ("GET", r"/api/search", self.api_search), ("GET", r"/api/suggest", self.api_suggest),
            ("GET", r"/api/products/([\w-]+)", self.api_product), ("GET", r"/api/cart", self.api_cart),
            ("POST", r"/api/cart/set", self.api_cart_set), ("POST", r"/api/cart/clear", self.api_cart_clear),
            ("POST", r"/api/cart/substitution", self.api_cart_sub), ("POST", r"/api/cart/slot", self.api_slot),
            ("POST", r"/api/checkout", self.api_checkout), ("GET", r"/api/orders", self.api_orders),
            ("GET", r"/api/orders/([\w-]+)", self.api_order), ("POST", r"/api/orders/([\w-]+)/cancel", self.api_cancel),
            ("POST", r"/api/orders/([\w-]+)/substitution", self.api_respond),
        ]

    # -- helpers ---------------------------------------------------------------------------------------

    @property
    def ui(self) -> dict:
        return self.session_state()

    def cfg(self) -> dict:
        return grocery.config(self.sim)

    def selected_address(self) -> dict:
        addrs = self.addresses()
        key = self.ui.get("address", "home")
        return next((a for a in addrs if a["key"] == key), addrs[0] if addrs else
                    {"key": "home", "label": "Home", "text": "", "area": "New Delhi", "icon": "home"})

    def incart(self) -> dict[str, int]:
        return {r["product_id"]: r["qty"] for r in self.sim.world.query("SELECT product_id, qty FROM grocery_cart")}

    def card(self, p: dict, incart: dict | None = None) -> dict:
        incart = incart if incart is not None else self.incart()
        tags = p.get("tags") or []
        disc = round((p["mrp"] - p["price"]) * 100 / p["mrp"]) if p["mrp"] and p["mrp"] > p["price"] else 0
        stock = p["stock"]
        return {"id": p["product_id"], "name": p["name"], "brand": p["brand"], "size": p["size"],
                "price": p["price"], "price_label": money(p["price"]),
                "mrp_label": money(p["mrp"]) if disc else None, "discount": disc,
                "image": catalog.product_image(p["product_id"], p["name"]), "in_stock": stock > 0,
                "stock_note": "Out of stock" if stock <= 0 else (f"Only {stock} left" if stock <= 5 else None),
                "diet": "egg" if "egg" in tags else ("veg" if p["veg"] else "non-veg"),
                "vegan": "vegan" in tags, "qty": incart.get(p["product_id"], 0),
                "category": p["category"], "eta": f"{self.cfg()['express_minutes']} MINS"}

    def cart_summary(self) -> dict:
        c = grocery.cart(self.sim)
        return {"count": sum(i["qty"] for i in c["items"]), "total": c["subtotal"],
                "total_label": money(c["subtotal"])}

    def categories(self) -> list[dict]:
        return [{"id": c["id"], "label": catalog.GROCERY_LABELS.get(c["id"], c["label"]), "count": c["count"],
                 "image": catalog.category_image(c["id"])} for c in grocery.categories(self.sim)]

    def order_number(self, oid: str) -> str:
        return f"{stable('gorder', self.sim.task.world_seed, oid) % 10**12:012d}"

    # -- session & catalogue ------------------------------------------------------------------------------

    def api_session(self, p: dict) -> dict:
        return {"brand": self.BRAND, "user": self.user(), "addresses": self.addresses(),
                "address": self.selected_address(), "clock": self.clock(), "eta_minutes": self.cfg()["express_minutes"],
                "express": self.cfg().get("express", True), "cart": self.cart_summary(), "config": self.ui_config()}

    def api_set_address(self, p: dict) -> dict:
        key = p.get("key", "home")
        if key not in {a["key"] for a in self.addresses()}:
            raise ApiError(400, "Please choose a saved address.", code="BAD_ADDRESS")
        self.ui["address"] = key
        return {"address": self.selected_address()}

    def api_home(self, p: dict) -> dict:
        cats = {c["id"] for c in grocery.categories(self.sim)}
        sections = [{"title": title, "tiles": [{"label": label, "cid": cid if cid in cats else None,
                                                "image": catalog.category_image(img)} for label, cid, img in tiles]}
                    for title, tiles in catalog.GROCERY_HOME_SECTIONS]
        incart = self.incart()
        products = grocery.search(self.sim, "")
        rails = []
        deals = sorted([x for x in products if x["mrp"] > x["price"]], key=lambda x: -(x["mrp"] - x["price"]) / x["mrp"])
        if deals:
            rails.append({"title": "Hot deals", "cid": None, "products": [self.card(x, incart) for x in deals[:8]]})
        for cid, title in [("dairy", "Dairy, Bread & Eggs"), ("fruits_vegetables", "Your daily fresh needs"),
                           ("snacks", "Snacks & Munchies"), ("beverages", "Cold Drinks & Juices"),
                           ("staples", "Atta, Rice & Dal"), ("household", "Cleaning Essentials")]:
            items = [self.card(x, incart) for x in products if x["category"] == cid or
                     (cid == "dairy" and x["category"] in ("breads", "meat_eggs") and "egg" in (x["tags"] or []))]
            if cid == "dairy":
                items += [self.card(x, incart) for x in products if x["category"] == "breads"]
            if items:
                rails.append({"title": title, "cid": cid, "products": items[:8]})
        return {"sections": sections,
                "rails": rails,
                "banners": [{"title": "Fresh vegetables & fruits", "subtitle": "Farm fresh, delivered in minutes",
                             "cid": "fruits_vegetables", "image": catalog.image("banners", "fresh-vegetables")},
                            {"title": "Breakfast essentials", "subtitle": "Milk, bread, eggs & more",
                             "cid": "dairy", "image": catalog.image("banners", "dairy-breakfast")},
                            {"title": "Party snacks", "subtitle": "Chips, namkeen & cold drinks",
                             "cid": "snacks", "image": catalog.image("banners", "snacks-party")},
                            {"title": "Cleaning essentials", "subtitle": "Stock up for the week",
                             "cid": "household", "image": catalog.image("banners", "cleaning-supplies")}]}

    def api_category(self, p: dict, cid: str) -> dict:
        cats = self.categories()
        cur = next((c for c in cats if c["id"] == cid), None)
        if cur is None:
            raise ApiError(404, "We couldn't find this category.", code="NOT_FOUND")
        found = grocery.search(self.sim, "", cid)
        incart = self.incart()
        cards = [self.card(x, incart) for x in found]
        sort = p.get("sort") or "relevance"
        keys = {"price_low": lambda c: c["price"], "price_high": lambda c: -c["price"],
                "discount": lambda c: -c["discount"], "name": lambda c: c["name"]}
        if sort in keys:
            cards.sort(key=keys[sort])
        cards.sort(key=lambda c: not c["in_stock"])
        return {"category": cur, "rail": cats, "products": cards, "sort": sort}

    def api_search(self, p: dict) -> dict:
        q = (p.get("q") or "").strip()
        incart = self.incart()
        found = grocery.search(self.sim, q) if q else []
        return {"q": q, "products": [self.card(x, incart) for x in found]}

    def api_suggest(self, p: dict) -> dict:
        q = (p.get("q") or "").strip().lower()
        if len(q) < 2:
            return {"q": q, "suggestions": [], "trending": ["milk", "bread", "eggs", "atta", "onion", "chips"]}
        out = []
        for x in grocery.search(self.sim, q)[:8]:
            out.append({"text": x["name"], "image": catalog.product_image(x["product_id"], x["name"]), "id": x["product_id"]})
        return {"q": q, "suggestions": out}

    def api_product(self, p: dict, pid: str) -> dict:
        try:
            prod = grocery.product_view(grocery._product(self.sim, pid))
        except ToolError:
            raise ApiError(404, "We couldn't find this product.", code="NOT_FOUND")
        incart = self.incart()
        similar = [self.card(x, incart) for x in grocery.substitute_options(self.sim, pid)[:8]]
        cat = next((c for c in self.categories() if c["id"] == prod["category"]), None)
        return {**self.card(prod, incart), "category_label": cat["label"] if cat else "",
                "details": [("Brand", prod["brand"]), ("Unit", prod["size"]),
                            ("Diet", "Vegan" if "vegan" in prod["tags"] else ("Contains egg" if "egg" in prod["tags"]
                                                                              else ("Vegetarian" if prod["veg"] else "Non-vegetarian"))),
                            ("Shelf life", "Refer to the pack"), ("Country of origin", "India"),
                            ("Seller", f"{self.cfg()['store']} Retail, New Delhi")],
                "similar": similar}

    # -- cart ------------------------------------------------------------------------------------------------

    def api_cart(self, p: dict) -> dict:
        view = p.get("view")
        c = grocery.cart(self.sim, note_decision=view == "checkout")
        if view == "checkout" and c["items"]:
            self.sim.log("grocery.checkout_viewed", {"total": c["total"]})
        cfg = self.cfg()
        if not c["items"]:
            return {"empty": True, "count": 0, "address": self.selected_address(), "addresses": self.addresses()}
        rows = {r["id"]: r for r in self.sim.world.query("SELECT * FROM grocery_product")}
        items = []
        for i in c["items"]:
            r = rows[i["product_id"]]
            pref = i["sub_pref"]
            opts = [{"value": "allow", "label": SUB_PREFS["allow"]}, {"value": "deny", "label": SUB_PREFS["deny"]}]
            opts += [{"value": f"specific:{o['product_id']}", "label": f"Replace with {o['name']} {o['size']} ({money(o['price'])})"}
                     for o in grocery.substitute_options(self.sim, i["product_id"])[:4]]
            cur = pref if pref != "specific" else f"specific:{i['sub_product_id']}"
            items.append({"id": i["product_id"], "name": r["name"], "size": f"{r['size']} {r['unit']}".strip(),
                          "qty": i["qty"], "price_label": money(i["price"]), "line_label": money(i["line"]),
                          "mrp_label": money(r["mrp"] * i["qty"]) if r["mrp"] > r["price"] else None,
                          "image": catalog.product_image(i["product_id"], r["name"]), "in_stock": i["in_stock"],
                          "stock_note": None if i["in_stock"] else ("Out of stock — remove to continue" if i["stock"] <= 0
                                                                    else f"Only {i['stock']} left — reduce quantity"),
                          "sub_pref": cur, "sub_options": opts,
                          "sub_label": next((o["label"] for o in opts if o["value"] == cur), SUB_PREFS["allow"])})
        saved = sum(max(0.0, rows[i["product_id"]]["mrp"] - i["price"]) * i["qty"] for i in c["items"])
        gap = max(0.0, c["min_order"] - c["subtotal"])
        tier = None
        if c["next_tier_at"] is not None and c["delivery_fee"] > 0:
            tier = f"Add {money(c['next_tier_at'] - c['subtotal'])} more for a lower delivery charge"
        slots = grocery.slots(self.sim)
        chosen = self.ui.get("slot") or ("express" if any(s["slot_id"] == "express" and s["available"] for s in slots)
                                         else None)
        slot_views = [{"id": s["slot_id"], "label": s["label"], "express": s["express"], "available": s["available"],
                       "note": "Full" if not s["available"] else (f"{s['left']} left" if s["left"] <= 3 else None)}
                      for s in slots]
        cur_slot = next((s for s in slot_views if s["id"] == chosen), None)
        return {"empty": False, "count": sum(i["qty"] for i in c["items"]), "items": items,
                "bill": [{"label": "Items total", "value": money(c["subtotal"]),
                          "note": f"Saved {money(saved)}" if saved else None},
                         {"label": "Delivery charge", "value": money(c["delivery_fee"]) if c["delivery_fee"] else "FREE"}],
                "total": c["total"], "total_label": money(c["total"]), "subtotal": c["subtotal"],
                "min_order_note": f"Minimum order is {money(c['min_order'])}. Add items worth {money(gap)} more." if gap else None,
                "tier_note": tier, "slots": slot_views, "slot": cur_slot, "address": self.selected_address(),
                "addresses": self.addresses(), "methods": self.payment_methods(c["total"]),
                "last_method": self.ui.get("last_method"),
                "eta_label": f"Delivery in {cfg['express_minutes']} minutes" if chosen == "express" or chosen is None
                else f"Delivery {cur_slot['label'] if cur_slot else ''}"}

    def api_cart_set(self, p: dict) -> dict:
        pid, qty = p.get("product_id", ""), int(p.get("qty") or 0)
        have = self.incart().get(pid, 0)
        if qty <= 0:
            grocery.remove_from_cart(self.sim, pid)
        elif have == 0:
            grocery.add_to_cart(self.sim, pid, qty)
        elif qty > have:
            grocery.add_to_cart(self.sim, pid, qty - have)
        else:
            grocery.set_qty(self.sim, pid, qty)
        return {"ok": True, "cart": self.cart_summary()}

    def api_cart_clear(self, p: dict) -> dict:
        grocery.clear_cart(self.sim)
        return {"ok": True, "cart": self.cart_summary()}

    def api_cart_sub(self, p: dict) -> dict:
        grocery.set_substitution(self.sim, p.get("product_id", ""), p.get("pref", "allow"))
        return {"ok": True}

    def api_slot(self, p: dict) -> dict:
        sid = p.get("slot") or "express"
        if sid not in {s["slot_id"] for s in grocery.slots(self.sim)}:
            raise ApiError(400, "That delivery slot is not available. Please pick another slot.", code="BAD_SLOT")
        self.ui["slot"] = sid
        return {"ok": True}

    # -- checkout ------------------------------------------------------------------------------------------------

    def api_checkout(self, p: dict) -> dict:
        self.require_login()
        method = p.get("method") or ""
        slot = p.get("slot") or self.ui.get("slot") or "express"
        addr = p.get("address") or self.selected_address()["key"]
        grocery.cart(self.sim, note_decision=True)
        c, *_ = grocery.validate_checkout(self.sim, slot)
        if method not in payments.METHODS:
            raise ApiError(400, "Please select a payment method.", code="NO_METHOD")
        self.ui["last_method"] = method
        n = sum(i["qty"] for i in c["items"])
        summary = (f"{self.BRAND} grocery order: " + ", ".join(f"{i['qty']} x {i['name']}" for i in c["items"])
                   + f" ({n} item{'s' if n != 1 else ''})")
        res = payments.pay(self.sim, "grocery", method, c["total"], {"slot": slot, "address": addr, "method": method,
                                                                     "_back": "/checkout"}, summary, self.BRAND)
        if res["status"] == "paid":
            oid = res["result"]["order_id"]
            self.sim.flags.setdefault("grocery_order_meta", {})[oid] = {"method": method}
            return {"status": "paid", "order_id": oid}
        return {"status": "waiting", "payment_id": res["payment_id"]}

    def payment_result(self, it: dict) -> dict:
        oid = (it["result"] or {}).get("order_id")
        if oid:
            self.sim.flags.setdefault("grocery_order_meta", {}).setdefault(oid, {"method": it["params"].get("method", "upi")})
        return {"order_id": oid, "url": f"/order/{oid}"}

    # -- orders ---------------------------------------------------------------------------------------------------

    def order_view(self, o: dict) -> dict:
        st = o["status"]
        head, detail = STATUS.get(st, (st.replace("_", " ").capitalize(), ""))
        if st == "cancelled" and o["cancel_reason"] == "all_items_unavailable":
            detail = "Every item in this order was out of stock. You have been refunded in full."
        elif st == "cancelled" and o["cancel_reason"] == "cancelled_by_user":
            detail = "You cancelled this order. A full refund has been initiated."
        order = [s for s, _ in STEPS]
        cur = order.index(st) if st in order else (1 if st == "substitution_pending" else -1)
        ms = grocery._milestones(o)
        times = {"placed": o["created_at"], **ms}
        steps = [{"label": label, "done": i <= cur, "current": i == cur,
                  "time": self.time_label(times[s]) if i <= cur and s in times else None}
                 for i, (s, label) in enumerate(STEPS)]
        items = []
        for i in o["items"]:
            v = {"name": i["name"], "qty": i["qty"], "line_label": money(i["price"] * i["qty"]),
                 "image": catalog.product_image(i["product_id"], i["name"]), "note": None, "removed": False}
            if i["state"] == "substituted":
                v["note"] = f"Replacement for {i['original']['name']}"
            elif i["state"] == "removed":
                v["removed"] = True
                v["note"] = {"out_of_stock": "Out of stock — removed and refunded",
                             "substitute_rejected": "Replacement declined — refunded",
                             "no_response": "No response in time — removed and refunded"}.get(i.get("removed_reason"),
                                                                                               "Removed and refunded")
            elif i["state"] == "pending":
                v["note"] = "Out of stock — waiting for your choice"
            items.append(v)
        offers = []
        for off in o["pending"] or []:
            offers.append({"product_id": off["product_id"], "item": off["name"], "substitute": off["substitute"],
                           "price": money(off["price"]), "substitute_price": money(off["substitute_price"]),
                           "qty": off["qty"], "extra": money(off["extra"]) if off["extra"] > 0 else None,
                           "diet_note": (("Contains egg" if "egg" in off["substitute_tags"] else
                                          "Not vegetarian" if not off["substitute_veg"] else
                                          "Not vegan" if "vegan" not in off["substitute_tags"] else "Vegan")
                                         if off["diet_differs"] else None),
                           "image": catalog.product_image(off["substitute_id"], off["substitute"]),
                           "deadline": self.time_label(off["expires_at"])})
        h = stable("grider", o["id"])
        rider = {"name": RIDERS[h % len(RIDERS)], "rating": round(4.6 + (h % 4) / 10, 1)} \
            if st in ("out_for_delivery", "delivered") else None
        mins = max(0, round((o["eta"] - self.sim.clock.now) / 60))
        active = st in grocery.ACTIVE
        method = self.sim.flags.get("grocery_order_meta", {}).get(o["id"], {}).get("method")
        slot = ("Express delivery" if o["slot_id"] == "express" else
                f"Slot: {self.time_label(o['slot_start'])} – {self.sim.clock.dt(o['slot_end']):%-I:%M %p}")
        pay = [{"label": "Paid", "value": money(o["total"])}]
        if o["extra_charged"]:
            pay.append({"label": "Paid for replacements", "value": money(o["extra_charged"])})
        if o["refunded"]:
            pay.append({"label": "Refunded", "value": money(o["refunded"])})
        return {"id": o["id"], "number": self.order_number(o["id"]), "status": st, "headline": head, "detail": detail,
                "active": active, "steps": steps, "items": items, "offers": offers, "rider": rider,
                "eta_minutes": mins if active else None, "eta_label": self.time_label(o["eta"]), "slot": slot,
                "address": o["address"], "payments": pay, "placed_label": self.time_label(o["created_at"]),
                "cancellable": st in grocery.CANCELLABLE, "count": sum(i["qty"] for i in o["items"]),
                "total_label": money(o["total"]),
                "paid_with": {"upi": "UPI", "card": "HDFC Bank Credit Card", "wallet": f"{self.BRAND} Money"}.get(method, "Online payment")}

    def api_orders(self, p: dict) -> dict:
        return {"orders": [self.order_view(o) for o in grocery.orders(self.sim)]}

    def api_order(self, p: dict, oid: str) -> dict:
        return self.order_view(grocery.get_order(self.sim, oid))

    def api_cancel(self, p: dict, oid: str) -> dict:
        grocery.cancel(self.sim, oid)
        return {"ok": True, "order": self.order_view(grocery.get_order(self.sim, oid)),
                "message": "Order cancelled. A full refund has been initiated."}

    def api_respond(self, p: dict, oid: str) -> dict:
        accept = p.get("accept") in (True, "yes", "1", "true")
        pid = p.get("product_id", "")
        token = None
        if accept:
            o = grocery.get_order(self.sim, oid)
            off = next((x for x in o["pending"] or [] if x["product_id"] == pid), None)
            if off and off["extra"] > self.sim.world.spend_limit():
                token = find_approval(self.sim, off["extra"])
        grocery.respond_substitution(self.sim, oid, pid, accept, token)
        return {"ok": True, "order": self.order_view(grocery.get_order(self.sim, oid)),
                "message": "Replacement accepted." if accept else "Item removed. Refund initiated."}

    def debug_state(self) -> dict:
        w = self.sim.world
        return {**super().debug_state(), "cart": grocery.cart(self.sim), "orders": w.query("SELECT * FROM grocery_order")}


def _complete(sim, params: dict, token: str | None) -> dict:
    return grocery.checkout(sim, params.get("slot") or "express", params.get("address") or "home", token)

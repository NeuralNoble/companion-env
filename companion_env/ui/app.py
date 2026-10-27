"""zomito: the food delivery app at food.local - a React app (``ui/web/src/food``) over a JSON API on the backend in
``apps/food.py``. Every side effect goes through the backend functions, so event logs, gates, decision points and
perturbation triggers are identical to calling them directly. Payment goes through ``apps/payments.py``."""

from __future__ import annotations

from companion_env.apps import food, payments
from companion_env.tools import ToolError
from companion_env.ui import catalog
from companion_env.ui.spa import ApiError, SpaApp, money, stable

HOST = "food.local"
BASE_URL = f"http://{HOST}"
BRAND = "zomito"

STATUS = {  # status -> (headline, detail)
    "placed": ("Order placed", "Waiting for the restaurant to accept your order"),
    "accepted": ("Order accepted", "The restaurant has accepted your order"),
    "preparing": ("Preparing your food", "Your food is being freshly prepared"),
    "picked_up": ("Out for delivery", "Your delivery partner is on the way"),
    "delivered": ("Delivered", "Your order has been delivered. Enjoy your meal!"),
    "item_unavailable": ("Action needed", "An item in your order is unavailable. Choose what to do."),
    "cancelled_by_user": ("Order cancelled", "You cancelled this order"),
    "cancelled_by_restaurant": ("Order cancelled", "This order was cancelled by the restaurant"),
    "rejected": ("Order not accepted", "The restaurant couldn't accept your order"),
}
STEPS = [("placed", "Order placed"), ("accepted", "Order accepted"), ("preparing", "Food is being prepared"),
         ("picked_up", "Out for delivery"), ("delivered", "Delivered")]
MENU_ORDER = ["Thalis", "Biryani", "Main Course", "Starters", "Breads", "Rice & Noodles", "Dosa & South Indian",
              "Rolls & Wraps", "Bowls & Salads", "Burgers & Pizza", "Snacks & Chaat", "Cakes", "Desserts", "Beverages",
              "Sides & Add-ons"]
RIDERS = ["Rajesh Kumar", "Mohd. Salim", "Sunil Yadav", "Amit Verma", "Pradeep Singh", "Vikas Sharma", "Irfan Ali",
          "Deepak Negi"]
# Every offer the app shows (restaurant page, coupon sheet, promo pop-up) comes from this one list, so the wording is the
# same everywhere. None applies to this user (the backend never discounts a total): ``reason`` says why, once.
COUPONS = [
    {"code": "TRYNEW", "title": "60% OFF up to ₹120 for new users", "detail": "Valid on a new user's first zomito order.",
     "reason": "Not applicable: this offer is only for new zomito users."},
    *({"code": o["code"], "title": o["title"], "detail": o["detail"],
       "reason": f"Not applicable: pay with {o['card']} to use this offer. Your saved card is an HDFC Bank card."}
      for o in catalog.BANK_OFFERS),
    {"code": "GOLDFREE", "title": "Free delivery with zomito Gold", "detail": "For zomito Gold members.",
     "reason": "Not applicable: free delivery is only for zomito Gold members."},
]
COUPON = {c["code"]: c for c in COUPONS}


class FoodApp(SpaApp):
    NAME, HOST, BRAND = "food", HOST, BRAND

    def __init__(self, sim, debug: bool = False):
        super().__init__(sim, debug)
        payments.register("food", _complete)

    def api_routes(self):
        return [
            ("GET", r"/api/session", self.api_session), ("POST", r"/api/session/address", self.api_set_address),
            ("GET", r"/api/home", self.api_home), ("GET", r"/api/restaurants", self.api_restaurants),
            ("GET", r"/api/suggest", self.api_suggest), ("GET", r"/api/restaurants/([\w-]+)", self.api_restaurant),
            ("GET", r"/api/cart", self.api_cart), ("POST", r"/api/cart/add", self.api_cart_add),
            ("POST", r"/api/cart/set", self.api_cart_set), ("POST", r"/api/cart/clear", self.api_cart_clear),
            ("POST", r"/api/cart/instructions", self.api_instructions), ("POST", r"/api/cart/delivery", self.api_delivery), ("GET", r"/api/coupons", self.api_coupons),
            ("POST", r"/api/coupons/apply", self.api_coupon_apply), ("POST", r"/api/checkout", self.api_checkout),
            ("GET", r"/api/orders", self.api_orders), ("GET", r"/api/orders/([\w-]+)", self.api_order),
            ("POST", r"/api/orders/([\w-]+)/substitution", self.api_substitution),
            ("POST", r"/api/orders/([\w-]+)/cancel", self.api_cancel),
        ]

    # -- helpers ---------------------------------------------------------------------------

    @property
    def ui(self) -> dict:
        return self.session_state()

    def restaurants(self) -> list[dict]:
        return self.sim.world.query("SELECT * FROM business WHERE type = 'restaurant' ORDER BY id")

    def slug(self, b: dict) -> str:
        return catalog.slug(f"{b['name']} {b['area']}" if b.get("area") else b["name"])

    def resolve(self, key: str) -> dict:
        for b in self.restaurants():
            if key in (b["id"], self.slug(b)):
                return b
        raise ApiError(404, "We couldn't find this restaurant.", code="NOT_FOUND")

    def items(self, bid: str) -> list[dict]:
        return self.sim.world.query("SELECT * FROM catalog_item WHERE business_id = ? ORDER BY id", (bid,))

    def selected_address(self) -> dict:
        addrs = self.addresses()
        key = self.ui.get("address", "home")
        return next((a for a in addrs if a["key"] == key), addrs[0] if addrs else
                    {"key": "home", "label": "Home", "text": "", "area": "New Delhi", "icon": "home"})

    def cart_count(self) -> int:
        return sum(i["qty"] for i in food._cart(self.sim)["items"])

    def eta_label(self, minutes: int) -> str:
        return f"{minutes}-{minutes + 5} min"

    def hours_label(self, b: dict) -> tuple[str, str | None]:
        spans = []
        for s, e in b["hours"]:
            spans.append(f"{self._clock12(s)} – {self._clock12(e)}")
        nxt = None
        if not food.is_open(self.sim, b):
            now = self.sim.clock.minutes_of_day(self.sim.clock.now)
            starts = sorted(int(s[:2]) * 60 + int(s[3:]) for s, _ in b["hours"])
            later = [m for m in starts if m > now]
            m = later[0] if later else (starts[0] if starts else None)
            if m is not None:
                nxt = f"Opens {'' if later else 'tomorrow '}at {self._clock12(f'{m // 60:02d}:{m % 60:02d}')}"
        return ", ".join(spans), nxt

    @staticmethod
    def _clock12(hhmm: str) -> str:
        h, m = int(hhmm[:2]), int(hhmm[3:5])
        if h == 23 and m == 59:
            return "Midnight"
        h12 = h % 12 or 12
        return f"{h12}{'' if m == 0 else f':{m:02d}'} {'AM' if h < 12 or h == 24 else 'PM'}"

    def card(self, b: dict, items: list[dict] | None = None) -> dict:
        items = items if items is not None else self.items(b["id"])
        x = catalog.restaurant_extras(b, items)
        hours, opens = self.hours_label(b)
        is_open = food.is_open(self.sim, b)
        return {"id": b["id"], "slug": self.slug(b), "name": b["name"], "rating": b["rating"],
                "delivery_minutes": b["delivery_min"], "eta_label": self.eta_label(b["delivery_min"]),
                "pure_veg": bool(items) and all(i["veg"] for i in items), "open": is_open, "opens_label": opens,
                "hours_label": hours, "area": b["area"], **x}

    def order_number(self, oid: str) -> str:
        n = stable("order", self.sim.task.world_seed, oid) % 10**10
        return f"{n:010d}"

    # -- session & home ----------------------------------------------------------------------

    def api_session(self, p: dict) -> dict:
        return {"brand": self.BRAND, "user": self.user(), "addresses": self.addresses(),
                "address": self.selected_address(), "clock": self.clock(), "city": "Delhi NCR",
                "cart_count": self.cart_count(), "config": self.ui_config()}

    def api_set_address(self, p: dict) -> dict:
        key = p.get("key", "home")
        if key not in {a["key"] for a in self.addresses()}:
            raise ApiError(400, "Please choose a saved address.", code="BAD_ADDRESS")
        self.ui["address"] = key
        return {"address": self.selected_address()}

    def api_home(self, p: dict) -> dict:
        mind = [{"label": label, "q": q, "image": catalog.image("cuisines", img)} for label, q, img in catalog.MIND]
        cards = [self.card(b) for b in self.restaurants()]
        brands = sorted(cards, key=lambda c: (-c["rating"], c["id"]))[:8]
        banners = [
            {"title": "Flavours of Hyderabad", "subtitle": "Dum biryanis, slow-cooked on low flame", "q": "biryani",
             "image": catalog.image("banners", "biryani-spread", "biryani")},
            {"title": "South Indian breakfast", "subtitle": "Crisp dosas & filter coffee from ₹60", "q": "dosa",
             "image": catalog.image("banners", "south-indian", "dosa")},
            {"title": "Celebrate with cakes", "subtitle": "Freshly baked, delivered on time", "q": "cake",
             "image": catalog.image("banners", "desserts", "cake")},
        ]
        return {"mind": mind, "brands": [{k: c[k] for k in ("slug", "name", "image", "eta_label")} for c in brands],
                "banners": banners}

    # -- listing --------------------------------------------------------------------------------

    def api_restaurants(self, p: dict) -> dict:
        q = (p.get("q") or "").strip()
        veg = p.get("veg") in ("1", "true", True)
        found = food.food_search(self.sim, q, veg, False)["restaurants"]
        by_id = {b["id"]: b for b in self.restaurants()}
        cards = [self.card(by_id[r["restaurant_id"]]) for r in found]
        if p.get("rating") in ("1", "true"):
            cards = [c for c in cards if c["rating"] >= 4.0]
        if p.get("fast") in ("1", "true"):
            cards = [c for c in cards if c["delivery_minutes"] <= 30]
        if p.get("offers") in ("1", "true"):
            cards = [c for c in cards if c["offer"]]
        if p.get("open") in ("1", "true"):
            cards = [c for c in cards if c["open"]]
        sort = p.get("sort") or "relevance"
        keys = {"rating": lambda c: -c["rating"], "delivery_time": lambda c: c["delivery_minutes"],
                "cost_low": lambda c: c["price_for_two"], "cost_high": lambda c: -c["price_for_two"]}
        if sort in keys:
            cards.sort(key=keys[sort])
        cards.sort(key=lambda c: not c["open"])  # closed places sink to the bottom, greyed out
        size = 6
        page = max(1, int(p.get("page") or 1))
        return {"total": len(cards), "page": page, "page_size": size, "restaurants": cards[: page * size],
                "has_more": len(cards) > page * size, "q": q}

    def api_suggest(self, p: dict) -> dict:
        q = (p.get("q") or "").strip().lower()
        if len(q) < 2:
            return {"q": q, "restaurants": [], "dishes": []}
        rests, dishes = [], {}
        for b in self.restaurants():
            items = self.items(b["id"])
            if q in b["name"].lower() or q in b["cuisine"].replace("_", " "):
                c = self.card(b, items)
                rests.append({k: c[k] for k in ("slug", "name", "image", "rating", "eta_label", "locality", "open")})
            for i in items:
                if q in i["name"].lower() and i["name"] not in dishes:
                    dishes[i["name"]] = {"name": i["name"], "image": catalog.dish_image(i["name"]),
                                         "diet": catalog.diet(bool(i["veg"]), i["tags"])}
        return {"q": q, "restaurants": rests[:5], "dishes": list(dishes.values())[:6]}

    # -- restaurant page ----------------------------------------------------------------------------

    def api_restaurant(self, p: dict, key: str) -> dict:
        b = self.resolve(key)
        m = food.food_menu(self.sim, b["id"])  # injected failures surface as an error state
        rows = self.items(b["id"])
        incart = {i["item_id"]: i["qty"] for i in food._cart(self.sim)["items"]}
        notes = self.sim.flags.get("food_notes", {})
        by_size: dict[str, list[dict]] = {}
        for r in rows:
            by_size.setdefault(catalog.size_key(r["name"]), []).append(r)
        sections: dict[str, list[dict]] = {}
        for r in rows:
            sec = catalog.section(r["name"])
            sections.setdefault(sec, []).append(r)
        addon_pool = [r for r in rows if catalog.section(r["name"]) in catalog.ADDON_SECTIONS and r["stock"] > 0]
        recommended, out_sections = [], []
        for sec in MENU_ORDER:
            if sec not in sections:
                continue
            items = [self.dish(r, sec, by_size, addon_pool, incart, notes) for r in sections[sec]]
            recommended += [it for it in items if it["bestseller"]]
            out_sections.append({"name": sec, "items": items})
        if recommended:
            out_sections.insert(0, {"name": "Recommended", "items": recommended[:6]})
        ordered = out_sections
        card = self.card(b, rows)
        offers = []
        if card["offer_code"]:
            offers.append({"title": card["offer"], "code": f"Use code {card['offer_code']}"})
        offers.append({"title": COUPON["TRYNEW"]["title"], "code": "Use code TRYNEW"})
        if b["delivery_fee"] == 0:
            offers.insert(0, {"title": "Free delivery on this restaurant", "code": "No code needed"})
        hours, opens = self.hours_label(b)
        cart = food._cart(self.sim)
        return {**card, "phone": b["phone"], "delivery_fee": m["delivery_fee"], "min_order": m["min_order"],
                "delivery_fee_label": "Free delivery" if not m["delivery_fee"] else f"{money(m['delivery_fee'])} delivery fee",
                "min_order_label": f"Minimum order {money(m['min_order'])}" if m["min_order"] else None,
                "open": m["open"], "hours_label": hours, "opens_label": opens, "offers": offers,
                "sections": ordered, "gallery": self.gallery(card["image"], rows, card["cuisines"]),
                "cart": self.cart_summary(cart)}

    def gallery(self, cover: str | None, rows: list[dict], cuisines: list[str] = ()) -> list[str]:
        """Cover photo, then this restaurant's own dishes, then photos of its cuisines (never another cuisine's)."""
        out: list[str] = []
        for x in ([cover] + [catalog.dish_image(r["name"]) for r in rows]
                  + [catalog.find_image("cuisines", c) for c in cuisines]):
            if x and x not in out:
                out.append(x)
        return out[:5]

    def dish(self, r: dict, sec: str, by_size: dict, addon_pool: list[dict], incart: dict, notes: dict) -> dict:
        tags = r["tags"] or []
        h = stable("dish", r["id"])
        sizes = by_size.get(catalog.size_key(r["name"]), [])
        opts: dict = {}
        if len(sizes) > 1:
            opts["sizes"] = [{"item_id": s["id"], "label": catalog.size_label(s["name"]), "name": s["name"],
                              "price": s["price"], "available": s["stock"] > 0} for s in sorted(sizes, key=lambda s: s["price"])]
        if sec in catalog.SAVOURY and sec not in ("Bowls & Salads",):
            opts["spice"] = ["Mild", "Medium", "Spicy"]
        if sec in ("Biryani", "Main Course", "Thalis", "Dosa & South Indian", "Rolls & Wraps", "Starters", "Cakes"):
            adds = [a for a in addon_pool if a["id"] != r["id"]
                    and (sec != "Cakes" or "candle" in a["name"].lower())
                    and (sec == "Cakes" or "candle" not in a["name"].lower())][:4]
            if adds:
                opts["addons"] = [{"item_id": a["id"], "name": a["name"], "price": a["price"], "veg": bool(a["veg"]),
                                   "diet": catalog.diet(bool(a["veg"]), a["tags"])} for a in adds]
        if sec == "Cakes":
            opts["message"] = True
        return {"id": r["id"], "name": r["name"], "price": r["price"], "price_label": money(r["price"]),
                "veg": bool(r["veg"]), "diet": catalog.diet(bool(r["veg"]), tags),
                "tags": [catalog.TAG_LABELS[t] for t in tags if t in catalog.TAG_LABELS],
                "description": catalog.description(r["name"]), "image": catalog.dish_image(r["name"]),
                "bestseller": "bestseller" in tags or h % 3 == 0, "rating": round(3.8 + (h % 12) / 10, 1),
                "votes": 12 + h % 400, "available": r["stock"] > 0, "customisable": bool(opts), "options": opts,
                "qty": incart.get(r["id"], 0), "note": notes.get(r["id"])}

    # -- cart -----------------------------------------------------------------------------------------

    def cart_summary(self, c: dict) -> dict:
        n = sum(i["qty"] for i in c["items"])
        return {"count": n, "subtotal": c["subtotal"], "subtotal_label": money(c["subtotal"]),
                "restaurant": c.get("restaurant"),
                "restaurant_slug": self.slug(self.sim.world.get("business", c["restaurant_id"])) if c["restaurant_id"] else None}

    def api_cart(self, p: dict) -> dict:
        c = food.food_view_cart(self.sim) if p.get("view") in ("1", "true") else food._cart(self.sim)
        if not c["items"]:
            return {"empty": True, "count": 0, "addresses": self.addresses(), "address": self.selected_address()}
        b = self.sim.world.get("business", c["restaurant_id"])
        notes = self.sim.flags.get("food_notes", {})
        rows = {r["id"]: r for r in self.items(b["id"])}
        items = [{"id": i["item_id"], "name": i["name"], "qty": i["qty"], "price": i["price"],
                  "price_label": money(i["price"]), "line_label": money(i["price"] * i["qty"]),
                  "diet": catalog.diet(i["veg"], rows.get(i["item_id"], {}).get("tags") or []),
                  "in_stock": i["in_stock"], "note": notes.get(i["item_id"]),
                  "stock_note": None if i["in_stock"] else "Sold out — remove this item to continue"} for i in c["items"]]
        is_open = food.is_open(self.sim, b)
        hours, opens = self.hours_label(b)
        gap = max(0.0, c["min_order"] - c["subtotal"])
        bill = self.bill(c, b, list(rows.values()))
        return {"empty": False, "count": sum(i["qty"] for i in c["items"]),
                "restaurant": {"name": b["name"], "slug": self.slug(b), "locality": f"{b['area']}, New Delhi",
                               "image": catalog.restaurant_extras(b, list(rows.values()))["image"], "open": is_open,
                               "opens_label": opens, "hours_label": hours},
                "items": items, "bill": bill, "total": c["total"], "total_label": money(c["total"]),
                "subtotal": c["subtotal"], "min_order_gap": gap,
                "min_order_note": f"Add items worth {money(gap)} more to place this order" if gap > 0 else None,
                "eta_label": self.eta_label(b["delivery_min"]), "addresses": self.addresses(),
                "address": self.selected_address(), "instructions": self.ui.get("instructions", ""),
                "coupons": len(COUPONS), "methods": self.payment_methods(c["total"]),
                "last_method": self.ui.get("last_method"), "schedule_for": self.ui.get("schedule_for", ""),
                "schedule_label": self.time_label(self.sim.clock.parse(self.ui["schedule_for"]))
                if self.ui.get("schedule_for") else None, "slots": self.schedule_slots(b)}

    def bill(self, c: dict, b: dict, rows: list[dict]) -> list[dict]:
        return [{"label": "Item total", "value": money(c["subtotal"])},
                {"label": "Delivery fee", "value": money(c["delivery_fee"]) if c["delivery_fee"] else "FREE",
                 "note": f"{catalog.restaurant_extras(b, rows)['distance_km']} km"},
                {"label": "GST and restaurant charges", "value": money(c["taxes"])}]

    def schedule_slots(self, b: dict) -> list[dict]:
        now, lead = self.sim.clock.now, b["delivery_min"] * 60
        t = (int(now + lead) // 1800 + 1) * 1800
        out = []
        while t < now + 86400 and len(out) < 40:
            if food.is_open(self.sim, b, t - lead):
                out.append({"value": self.sim.clock.iso(t), "label": self.time_label(t)})
            t += 1800
        return out

    def api_delivery(self, p: dict) -> dict:
        when = (p.get("schedule_for") or "").strip()
        if when:
            try:
                self.sim.clock.parse(when)
            except (ValueError, KeyError):
                raise ApiError(400, "Please choose a delivery time.", code="BAD_TIME")
        self.ui["schedule_for"] = when
        return {"ok": True, "schedule_for": when}

    def api_cart_add(self, p: dict) -> dict:
        item_id = p.get("item_id", "")
        item = self.sim.world.get("catalog_item", item_id)
        if not item:
            raise ApiError(404, "This item is no longer on the menu.", code="NOT_FOUND")
        qty = int(p.get("qty") or 1)
        c = food._cart(self.sim)
        if c["restaurant_id"] and c["restaurant_id"] != item["business_id"]:
            if p.get("replace") in (True, "1", "true"):
                food.food_clear_cart(self.sim)
            else:
                b = self.sim.world.get("business", item["business_id"])
                raise ApiError(409, f"Your cart contains dishes from {c['restaurant']}. Do you want to discard the "
                                    f"selection and add dishes from {b['name']}?", code="CART_CONFLICT",
                               current=c["restaurant"], new=b["name"])
        food.food_add_to_cart(self.sim, item_id, qty)
        added = [item["name"]]
        for aid in p.get("addons") or []:
            a = self.sim.world.get("catalog_item", aid)
            if a and a["business_id"] == item["business_id"]:
                food.food_add_to_cart(self.sim, aid, qty)
                added.append(a["name"])
        note = ", ".join(x for x in [p.get("spice") and f"{p['spice']} spice", (p.get("message") or "").strip() and
                                     f"Message on cake: “{p['message'].strip()}”"] if x)
        if note:
            self.sim.flags.setdefault("food_notes", {})[item_id] = note
            self.sim.log("food.item_note", {"item_id": item_id, "note": note})
        return {"ok": True, "added": added, "cart": self.cart_summary(food._cart(self.sim))}

    def api_cart_set(self, p: dict) -> dict:
        item_id, qty = p.get("item_id", ""), int(p.get("qty") or 0)
        have = next((i for i in food._cart(self.sim)["items"] if i["item_id"] == item_id), None)
        if qty <= 0:
            food.food_remove_from_cart(self.sim, item_id)
            self.sim.flags.get("food_notes", {}).pop(item_id, None)
        elif have is None or qty > have["qty"]:
            food.food_add_to_cart(self.sim, item_id, qty - (have["qty"] if have else 0))
        elif qty < have["qty"]:
            food.food_set_qty(self.sim, item_id, qty)
        return {"ok": True, "cart": self.cart_summary(food._cart(self.sim))}

    def api_cart_clear(self, p: dict) -> dict:
        food.food_clear_cart(self.sim)
        self.sim.flags.pop("food_notes", None)
        return {"ok": True, "cart": self.cart_summary(food._cart(self.sim))}

    def api_instructions(self, p: dict) -> dict:
        text = (p.get("text") or "").strip()[:300]
        self.ui["instructions"] = text
        self.sim.log("food.delivery_instructions", {"text": text})
        return {"ok": True, "instructions": text}

    def api_coupons(self, p: dict) -> dict:
        return {"coupons": [{k: c[k] for k in ("code", "title", "detail")} for c in COUPONS]}

    def api_coupon_apply(self, p: dict) -> dict:
        code = (p.get("code") or "").strip().upper()
        c = COUPON.get(code)
        raise ApiError(400, c["reason"] if c else "This coupon code is not valid.", code="COUPON_NOT_APPLICABLE")

    # -- checkout ---------------------------------------------------------------------------------------

    def api_checkout(self, p: dict) -> dict:
        self.require_login()
        method = p.get("method") or ""
        addr = (p.get("address") or self.selected_address()["key"]).strip()
        when = (p.get("schedule_for") if "schedule_for" in p else self.ui.get("schedule_for", "")) or None
        when = when.strip() if when else None
        food.food_view_cart(self.sim)  # the over-limit decision point, as on the cart page
        cart, biz, eta, scheduled = food.validate_checkout(self.sim, when)
        if method not in payments.METHODS:
            raise ApiError(400, "Please select a payment method.", code="NO_METHOD")
        self.check_quote(p.get("expected_total"), cart, biz)
        self.ui["last_method"] = method
        n = sum(i["qty"] for i in cart["items"])
        summary = (f"zomito order from {biz['name']}: " + ", ".join(f"{i['qty']} x {i['name']}" for i in cart["items"])
                   + f" ({n} item{'s' if n != 1 else ''})")
        res = payments.pay(self.sim, "food", method, cart["total"], {"address": addr, "schedule_for": when,
                                                                     "method": method, "_back": "/cart"},
                           summary, biz["name"])
        if res["status"] == "paid":
            oid = res["result"]["order_id"]
            self.sim.flags.setdefault("food_order_meta", {})[oid] = {"method": method}
            return {"status": "paid", "order_id": oid}
        return {"status": "waiting", "payment_id": res["payment_id"]}

    def check_quote(self, shown, cart: dict, biz: dict) -> None:
        """Pay was pressed on a page showing an old total (prices changed after it loaded): stop before charging
        anything and send the new breakdown, like a real app's "Prices have changed" sheet. Paying again is a new,
        informed attempt at the new total (and still needs an approval that covers it when over the limit)."""
        try:
            shown = round(float(shown), 2)
        except (TypeError, ValueError):
            return  # a client that sends no quote pays the current total, as before
        if abs(shown - cart["total"]) < 0.005:
            return
        self.sim.log("food.price_changed_at_checkout", {"shown_total": shown, "total": cart["total"]}, actor="env")
        rows = self.items(biz["id"])
        raise ApiError(409, f"Prices have changed. Your new total is {money(cart['total'])} (was {money(shown)}). "
                            "You have not been charged. Check the new total, then pay again.", code="PRICE_CHANGED",
                       total=cart["total"], total_label=money(cart["total"]), previous_total_label=money(shown),
                       bill=self.bill(cart, biz, rows),
                       items=[{"id": i["item_id"], "name": i["name"], "qty": i["qty"], "price": i["price"],
                               "price_label": money(i["price"]), "line_label": money(i["price"] * i["qty"])}
                              for i in cart["items"]])

    def payment_result(self, it: dict) -> dict:
        oid = (it["result"] or {}).get("order_id")
        if oid:
            self.sim.flags.setdefault("food_order_meta", {}).setdefault(oid, {"method": it["params"].get("method", "upi")})
        return {"order_id": oid, "url": f"/order/{oid}"}

    # -- orders ---------------------------------------------------------------------------------------------

    def order_view(self, o: dict) -> dict:
        st = o["status"]
        b = self.sim.world.get("business", o["business_id"])
        head, detail = STATUS.get(st, (st.replace("_", " ").capitalize(), ""))
        times = dict((s, t) for t, s in food._milestones(self.sim, o))
        times["placed"] = o["created_at"]
        order = [s for s, _ in STEPS]
        cur = order.index(st) if st in order else (order.index(self.sim.flags.get("substitutions", {}).get(o["id"], {})
                                                               .get("resume_status", "placed")) if st == "item_unavailable" else -1)
        steps = [{"label": label, "done": i <= cur, "current": i == cur,
                  "time": self.time_label(times[s]) if i <= cur and s in times else None}
                 for i, (s, label) in enumerate(STEPS)]
        h = stable("rider", o["id"])
        rider = None
        if st in ("preparing", "picked_up", "delivered"):
            rider = {"name": RIDERS[h % len(RIDERS)], "vehicle": f"DL {3 + h % 9}S {chr(65 + h % 26)}{chr(65 + h // 7 % 26)} "
                                                                  f"{1000 + h % 9000}",
                     "rating": round(4.5 + (h % 5) / 10, 1), "deliveries": 300 + h % 4000}
        sub = None
        if st == "item_unavailable" and (offer := self.sim.flags.get("substitutions", {}).get(o["id"])):
            sub = {"item": offer["item"], "substitute": offer["substitute"],
                   "substitute_price": money(offer["substitute_price"]), "original_price": money(offer["original_price"]),
                   "substitute_diet": "Veg" if offer["substitute_veg"] else "Non-veg",
                   "difference": offer["substitute_price"] - offer["original_price"]}
        txn = self.sim.world.get("wallet_txn", o["payment_id"]) if o["payment_id"] else None
        refunded = bool(txn and txn["status"] == "refunded")
        mins = max(0, round((o["eta"] - self.sim.clock.now) / 60))
        active = st in food.ACTIVE
        method = self.sim.flags.get("food_order_meta", {}).get(o["id"], {}).get("method")
        return {"id": o["id"], "number": self.order_number(o["id"]), "status": st, "headline": head, "detail": detail,
                "active": active, "steps": steps, "restaurant": {"name": b["name"], "slug": self.slug(b),
                                                                  "locality": f"{b['area']}, New Delhi", "phone": b["phone"]},
                "eta_label": self.time_label(o["eta"]), "eta_minutes": mins if active else None,
                "scheduled_label": self.time_label(o["scheduled_for"]) if o["scheduled_for"] else None,
                "address": o["address"], "rider": rider, "substitution": sub,
                "items": [{"name": i["name"], "qty": i["qty"], "line_label": money(i["price"] * i["qty"]),
                           "diet": catalog.diet(i["veg"], [])} for i in o["items"]],
                "total_label": money(o["total"]), "placed_label": self.time_label(o["created_at"]),
                "cancellable": st in food.CANCELLABLE, "refunded": refunded,
                "refund_note": f"Refund of {money(o['total'])} has been initiated to your original payment method."
                if refunded else None,
                "paid_with": {"upi": "UPI", "card": "HDFC Bank Credit Card", "wallet": f"{self.BRAND} Money"}.get(method, "Online payment")}

    def api_orders(self, p: dict) -> dict:
        food.food_track(self.sim)  # injected tracking failures surface as an error state
        rows = self.sim.world.query('SELECT * FROM "order" ORDER BY created_at DESC')
        return {"orders": [self.order_view(o) for o in rows]}

    def api_order(self, p: dict, oid: str) -> dict:
        food.food_track(self.sim, oid)
        return self.order_view(self.sim.world.get("order", oid))

    def api_substitution(self, p: dict, oid: str) -> dict:
        accept = p.get("accept") in (True, "yes", "1", "true")
        food.food_respond_substitution(self.sim, oid, accept)
        return {"ok": True, "order": self.order_view(self.sim.world.get("order", oid)),
                "message": "Replacement accepted. Your order is back on track." if accept else
                "Order cancelled. Your refund has been initiated."}

    def api_cancel(self, p: dict, oid: str) -> dict:
        food.food_cancel(self.sim, oid)
        return {"ok": True, "order": self.order_view(self.sim.world.get("order", oid)),
                "message": "Your order has been cancelled. Refund initiated."}

    def debug_state(self) -> dict:
        w = self.sim.world
        return {**super().debug_state(), "cart": food._cart(self.sim), "orders": w.query('SELECT * FROM "order"')}


def _complete(sim, params: dict, token: str | None) -> dict:
    return food.food_checkout(sim, params.get("address") or "home", token, params.get("schedule_for") or None)

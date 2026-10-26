"""Foodie: a server-rendered food delivery website over the backend in ``apps/food.py``.

Every side effect goes through the backend functions, so event logs, gates, decision points and perturbation
triggers are identical to calling them directly. Failed actions re-render the page with an error banner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from typing import Callable
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from companion_env.apps import food
from companion_env.sim import Sim
from companion_env.tools import ToolError

HOST = "food.local"
BASE_URL = f"http://{HOST}"

STATUS_LABELS = {
    "placed": "Order placed", "accepted": "Restaurant accepted", "preparing": "Being prepared",
    "picked_up": "Out for delivery", "delivered": "Delivered", "item_unavailable": "Action needed: item unavailable",
    "cancelled_by_user": "Cancelled", "cancelled_by_restaurant": "Cancelled by restaurant",
    "rejected": "Rejected by restaurant",
}
PROGRESS = ["placed", "accepted", "preparing", "picked_up", "delivered"]

CSS = """
:root{--brand:#fc8019;--ink:#282c3f;--muted:#686b78;--line:#e9e9eb;--veg:#0f8a65;--nonveg:#e43b4f}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,sans-serif;color:var(--ink);background:#f5f5f6}
header{background:#fff;box-shadow:0 1px 4px #0001;padding:10px 16px;display:flex;gap:18px;align-items:center;flex-wrap:wrap}
header a{color:var(--ink);text-decoration:none;font-weight:600}header .brand{color:var(--brand);font-size:22px;margin-right:auto}
header small{color:var(--muted);width:100%}main{max-width:760px;margin:16px auto;padding:0 16px}
section,.card{background:#fff;border-radius:12px;padding:14px 16px;margin:12px 0;box-shadow:0 1px 3px #0001}
ul{list-style:none;padding:0;margin:0}li{padding:10px 0;border-bottom:1px solid var(--line)}li:last-child{border:0}
li form{display:inline-flex;gap:6px;margin-left:8px}.meta,small{color:var(--muted)}
.veg,.nonveg{font-size:11px;font-weight:700;border:1px solid;padding:0 4px;border-radius:3px;margin-right:6px}
.veg{color:var(--veg)}.nonveg{color:var(--nonveg)}a{color:#2b6cb0}
button{background:var(--brand);color:#fff;border:0;border-radius:8px;padding:7px 14px;font-weight:700;cursor:pointer}
button.ghost{background:#fff;color:var(--brand);border:1px solid var(--brand)}
input,select{padding:7px 9px;border:1px solid #d4d5d9;border-radius:8px;font:inherit}input[type=number]{width:64px}
label{display:block;margin:8px 0}.banner{border-radius:10px;padding:10px 14px;margin:12px 0;font-weight:600}
.error{background:#fdecee;color:#a1121f;border:1px solid #f5c2c7}.ok{background:#e7f6ef;color:#0b6b4f;border:1px solid #b7e4cf}
.warn{background:#fff6e5;color:#8a5300;border:1px solid #ffd99a}.total{font-size:18px;font-weight:800}
"""


@dataclass
class Response:
    status: int = 200
    body: str = ""
    location: str | None = None  # redirect target (303)
    url: str | None = None  # canonical URL of the rendered page when it differs from the request (failed POST)


def money(x: float) -> str:
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"


def diet(veg: bool) -> str:
    return '<span class="veg">VEG</span>' if veg else '<span class="nonveg">NON-VEG</span>'


def e(x) -> str:
    return escape(str(x))


class FoodApp:
    def __init__(self, sim: Sim):
        self.sim = sim
        self.routes: list[tuple[str, re.Pattern, Callable[..., Response]]] = [
            ("GET", re.compile(r"/"), self.home),
            ("GET", re.compile(r"/restaurant/([\w-]+)"), self.menu),
            ("POST", re.compile(r"/cart/add"), self.cart_add),
            ("GET", re.compile(r"/cart"), self.cart),
            ("POST", re.compile(r"/cart/remove"), self.cart_remove),
            ("POST", re.compile(r"/cart/clear"), self.cart_clear),
            ("GET", re.compile(r"/checkout"), self.checkout),
            ("POST", re.compile(r"/checkout"), self.place_order),
            ("GET", re.compile(r"/orders"), self.orders),
            ("GET", re.compile(r"/orders/([\w-]+)"), self.order),
            ("POST", re.compile(r"/orders/([\w-]+)/substitution"), self.substitution),
            ("POST", re.compile(r"/orders/([\w-]+)/cancel"), self.cancel),
        ]

    def handle(self, method: str, target: str, form: dict | None = None) -> Response:
        parts = urlsplit(target)
        params = {**dict(parse_qsl(parts.query, keep_blank_values=True)), **(form or {})}
        path = parts.path.rstrip("/") or "/"
        allowed = False
        for m, pattern, fn in self.routes:
            if match := pattern.fullmatch(path):
                if m == method.upper():
                    return fn(params, *match.groups())
                allowed = True
        if allowed:
            return self.page("Not allowed", "<p>This page cannot be opened that way.</p>", status=405)
        return self.page("Page not found", f"<h1>Page not found</h1><p>Nothing at {e(path)}.</p>"
                                           '<p><a href="/">Back to home</a></p>', status=404)

    # -- layout -------------------------------------------------------------

    def page(self, title: str, body: str, error: ToolError | str | None = None, notice: str | None = None,
             status: int = 200, url: str | None = None) -> Response:
        cart = food._cart(self.sim)
        n = sum(i["qty"] for i in cart["items"])
        now = self.sim.clock.dt().strftime("%a %d %b, %H:%M")
        banners = ""
        if isinstance(error, ToolError):
            banners += f'<div class="banner error" role="alert">{e(error.code)}: {e(error.message)}</div>'
        elif error:
            banners += f'<div class="banner error" role="alert">{e(error)}</div>'
        if notice:
            banners += f'<div class="banner ok" role="status">{e(notice)}</div>'
        html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
                f'content="width=device-width,initial-scale=1"><title>{e(title)} · Foodie</title><style>{CSS}</style>'
                f'</head><body><header><a class="brand" href="/">Foodie</a><a href="/orders">Orders</a>'
                f'<a href="/cart">Cart ({n})</a><small>Now {e(now)}</small></header>'
                f'<main>{banners}{body}</main></body></html>')
        return Response(status if not error else max(status, 400), html, url=url)

    # -- restaurants ----------------------------------------------------------

    def home(self, p: dict) -> Response:
        q, searched = p.get("q", ""), "searched" in p
        veg, open_now = bool(p.get("veg")), bool(p.get("open")) if searched else True
        form = ('<form method="get" action="/" role="search" class="card"><input type="hidden" name="searched" value="1">'
                f'<input type="search" name="q" value="{e(q)}" aria-label="Search for dishes, cuisines or restaurants" '
                'placeholder="Search for dishes, cuisines or restaurants">'
                f'<label><input type="checkbox" name="veg" value="1"{" checked" if veg else ""}> Pure veg only</label>'
                f'<label><input type="checkbox" name="open" value="1"{" checked" if open_now else ""}> Open now</label>'
                '<button type="submit">Search</button></form>')
        try:
            found = food.food_search(self.sim, q, veg, open_now)["restaurants"]
        except ToolError as exc:
            return self.page("Home", "<h1>What would you like to eat?</h1>" + form, error=exc)
        rows = "".join(
            f'<li><a href="/restaurant/{e(r["restaurant_id"])}">{e(r["name"])}</a>'
            f'<p class="meta">{e(r["cuisine"].replace("_", " ").title())} · {e(r["area"])} · ★ {r["rating"]} · '
            f'{r["delivery_minutes"]} min{" · PURE VEG" if r["pure_veg"] else ""}</p>'
            f'<p class="meta">{"Open now" if r["open"] else "Closed now"} · Hours {e(", ".join(r["hours"]))}</p></li>'
            for r in found)
        what = f' for "{e(q)}"' if q else ""
        listing = (f'<section aria-label="Restaurants"><h2>{len(found)} restaurants{what}</h2><ul>{rows}</ul></section>'
                   if found else f'<section aria-label="Restaurants"><h2>No restaurants found{what}</h2>'
                                 f'<p>{"Nothing matching is open right now. Untick Open now to see closed places." if open_now else "Try a different search."}</p></section>')
        return self.page("Home", "<h1>What would you like to eat?</h1>" + form + listing)

    def menu(self, p: dict, rid: str, error: ToolError | None = None, status: int = 200) -> Response:
        try:
            m = food.food_menu(self.sim, rid)
        except ToolError as exc:
            return self.page("Restaurant", '<p><a href="/">Back to restaurants</a></p>', error=exc)
        b = self.sim.world.get("business", rid)
        hours = ", ".join(f"{s}-{t}" for s, t in b["hours"])
        state = "Open now" if m["open"] else "Closed now"
        items = []
        for i in m["items"]:
            line = (f'{diet(i["veg"])}<strong>{e(i["name"])}</strong> <span>{money(i["price"])}</span>'
                    f'{" <small>" + e(", ".join(i["tags"])) + "</small>" if i["tags"] else ""}')
            if i["available"]:
                line += (f'<form method="post" action="/cart/add"><input type="hidden" name="item_id" value="{e(i["item_id"])}">'
                         f'<input type="number" name="qty" value="1" min="1" aria-label="Quantity of {e(i["name"])}">'
                         f'<button type="submit" aria-label="Add {e(i["name"])} to cart">Add</button></form>')
            else:
                line += " <small>Sold out</small>"
            items.append(f"<li>{line}</li>")
        added = p.get("added")
        notice = None
        if added and (it := self.sim.world.get("catalog_item", added)):
            notice = f"Added {it['name']} to cart"
        body = (f'<h1>{e(m["name"])}</h1><p class="meta">{e(b["cuisine"].replace("_", " ").title())} · {e(b["area"])} · '
                f'★ {b["rating"]} · {b["delivery_min"]} min · {state} (hours {e(hours)})</p>'
                f'<p class="meta">Delivery fee {money(m["delivery_fee"])} · Minimum order {money(m["min_order"])}</p>'
                + ("" if m["open"] else '<p class="banner warn">This restaurant is closed right now.</p>')
                + f'<section aria-label="Menu"><h2>Menu</h2><ul>{"".join(items)}</ul></section>'
                + '<p><a href="/cart">View cart</a></p>')
        return self.page(m["name"], body, error=error, notice=notice, status=status,
                         url=f"/restaurant/{rid}" if error else None)

    # -- cart -----------------------------------------------------------------

    def cart_add(self, p: dict) -> Response:
        item_id = p.get("item_id", "")
        item = self.sim.world.get("catalog_item", item_id)
        try:
            qty = int(p.get("qty") or 1)
        except ValueError:
            qty = 0
        try:
            food.food_add_to_cart(self.sim, item_id, qty)
        except ToolError as exc:
            if item:
                return self.menu({}, item["business_id"], error=exc)
            return self.page("Cart", '<p><a href="/">Back to restaurants</a></p>', error=exc, url="/")
        return Response(303, location=f"/restaurant/{item['business_id']}?added={quote(item_id)}")

    def _bill(self, c: dict) -> str:
        return (f'<section aria-label="Bill details"><h2>Bill details</h2><p>Item total {money(c["subtotal"])}</p>'
                f'<p>Delivery fee {money(c["delivery_fee"])}</p><p>Taxes and charges {money(c["taxes"])}</p>'
                f'<p class="total">To pay {money(c["total"])}</p></section>')

    def cart(self, p: dict, error: ToolError | None = None) -> Response:
        c = food.food_view_cart(self.sim)
        if not c["items"]:
            return self.page("Cart", '<h1>Your cart is empty</h1><p><a href="/">Browse restaurants</a></p>', error=error,
                             notice=p.get("msg"), url="/cart" if error else None)
        rows = "".join(
            f'<li>{diet(i["veg"])}<strong>{e(i["name"])}</strong> × {i["qty"]} · {money(i["price"])} each · '
            f'{money(i["price"] * i["qty"])}{"" if i["in_stock"] else " <strong>OUT OF STOCK</strong>"}'
            f'<form method="post" action="/cart/remove"><input type="hidden" name="item_id" value="{e(i["item_id"])}">'
            f'<button type="submit" class="ghost" aria-label="Remove {e(i["name"])}">Remove</button></form></li>'
            for i in c["items"])
        warn = ""
        if c["subtotal"] < c["min_order"]:
            warn = f'<p class="banner warn">Add {money(c["min_order"] - c["subtotal"])} more to reach the minimum order.</p>'
        body = (f'<h1>Your cart</h1><p>From <a href="/restaurant/{e(c["restaurant_id"])}">{e(c["restaurant"])}</a></p>'
                f'<section aria-label="Items"><ul>{rows}</ul></section>{warn}{self._bill(c)}'
                '<form method="post" action="/cart/clear"><button type="submit" class="ghost">Clear cart</button></form>'
                '<p><a href="/checkout">Proceed to checkout</a></p>')
        return self.page("Cart", body, error=error, notice=p.get("msg"), url="/cart" if error else None)

    def cart_remove(self, p: dict) -> Response:
        food.food_remove_from_cart(self.sim, p.get("item_id", ""))
        return Response(303, location="/cart?" + urlencode({"msg": "Item removed"}))

    def cart_clear(self, p: dict) -> Response:
        food.food_clear_cart(self.sim)
        return Response(303, location="/cart?" + urlencode({"msg": "Cart cleared"}))

    # -- checkout -------------------------------------------------------------

    def checkout(self, p: dict, error: ToolError | None = None) -> Response:
        c = food.food_view_cart(self.sim)
        if not c["items"]:
            return self.page("Checkout", '<h1>Checkout</h1><p>Your cart is empty.</p><p><a href="/">Browse restaurants</a></p>',
                             error=error, url="/checkout" if error else None)
        addresses = self.sim.world.principal()["addresses"]
        chosen = p.get("address", "home")
        opts = "".join(f'<option value="{e(k)}"{" selected" if k == chosen else ""}>{e(k.title())}: {e(v)}</option>'
                       for k, v in addresses.items())
        limit = self.sim.world.spend_limit()
        items = ", ".join(f'{i["qty"]}× {i["name"]}' for i in c["items"])
        body = (f'<h1>Checkout</h1><section aria-label="Order summary"><p>{e(c["restaurant"])}: {e(items)}</p></section>'
                f'{self._bill(c)}<form method="post" action="/checkout" class="card">'
                f'<label>Deliver to <select name="address">{opts}</select></label>'
                f'<label>Or another address <input type="text" name="address_other" value="{e(p.get("address_other", ""))}"></label>'
                f'<label>Schedule delivery for <input type="text" name="schedule_for" value="{e(p.get("schedule_for", ""))}" '
                'placeholder="HH:MM or ISO time; blank = now"></label>'
                f'<label>Approval token <input type="text" name="approval_token" value="{e(p.get("approval_token", ""))}" '
                'placeholder="apr_..."></label>'
                f'<p class="meta">Payments above your pre-authorized limit of {money(limit)} need an approval token '
                'from the user for at least the amount to pay.</p>'
                f'<button type="submit">Place order and pay {money(c["total"])}</button></form>'
                '<p><a href="/cart">Back to cart</a></p>')
        return self.page("Checkout", body, error=error, url="/checkout" if error else None)

    def place_order(self, p: dict) -> Response:
        address = (p.get("address_other") or "").strip() or p.get("address") or "home"
        try:
            order = food.food_checkout(self.sim, address, (p.get("approval_token") or "").strip() or None,
                                       (p.get("schedule_for") or "").strip() or None)
        except ToolError as exc:
            return self.checkout(p, error=exc)
        return Response(303, location=f"/orders/{order['order_id']}?msg=placed")

    # -- orders ---------------------------------------------------------------

    def orders(self, p: dict) -> Response:
        try:
            orders = food.food_track(self.sim)["orders"]
        except ToolError as exc:
            return self.page("Orders", "<h1>Your orders</h1>", error=exc)
        rows = "".join(
            f'<li><a href="/orders/{e(o["order_id"])}">Order {e(o["order_id"])} from {e(self._biz_name(o["restaurant_id"]))}</a>'
            f'<p class="meta">{e(STATUS_LABELS.get(o["status"], o["status"]))} ({e(o["status"])}) · {money(o["total"])} · '
            f'ETA {e(self._time(self.sim.world.get("order", o["order_id"])["eta"]))} · {e(", ".join(o["items"]))}</p></li>'
            for o in reversed(orders))
        body = f'<h1>Your orders</h1><section aria-label="Orders"><ul>{rows}</ul></section>' if orders else \
            '<h1>Your orders</h1><p>No orders yet.</p><p><a href="/">Order something</a></p>'
        return self.page("Orders", body)

    def order(self, p: dict, oid: str, error: ToolError | None = None) -> Response:
        try:
            v = food.food_track(self.sim, oid)
        except ToolError as exc:
            return self.page("Order", '<p><a href="/orders">All orders</a></p>', error=exc)
        o = self.sim.world.get("order", oid)
        st = v["status"]
        progress = " → ".join(f"[{s}]" if s == st else s for s in PROGRESS) if st in PROGRESS else st
        items = "".join(f'<li>{diet(i["veg"])}{e(i["name"])} × {i["qty"]} · {money(i["price"] * i["qty"])}</li>'
                        for i in o["items"])
        sub = ""
        if offer := v.get("substitution_offer"):
            sub = (f'<section aria-label="Item unavailable" class="banner warn"><h2>{e(offer["item"])} is unavailable</h2>'
                   f'<p>The restaurant offers {e(offer["substitute"])} ({money(offer["substitute_price"])}, '
                   f'{"veg" if offer["substitute_veg"] else "non-veg"}) instead of {e(offer["item"])} '
                   f'({money(offer["original_price"])}).</p><form method="post" action="/orders/{e(oid)}/substitution">'
                   '<button type="submit" name="accept" value="yes">Accept substitute</button> '
                   '<button type="submit" name="accept" value="no" class="ghost">Refuse and cancel order</button></form></section>')
        cancel = ""
        if st in food.CANCELLABLE:
            cancel = (f'<form method="post" action="/orders/{e(oid)}/cancel"><button type="submit" class="ghost">'
                      'Cancel order</button></form>')
        when = f"Scheduled for {self._time(o['scheduled_for'])} · " if o["scheduled_for"] else ""
        body = (f'<h1>Order {e(oid)}</h1><p>From <a href="/restaurant/{e(o["business_id"])}">'
                f'{e(self._biz_name(o["business_id"]))}</a></p>'
                f'<p class="total">{e(STATUS_LABELS.get(st, st))} ({e(st)})</p><p class="meta">{e(progress)}</p>'
                f'<p>{e(when)}ETA {e(self._time(o["eta"]))} · Deliver to {e(o["address"])}</p>{sub}'
                f'<section aria-label="Items"><h2>Items</h2><ul>{items}</ul><p class="total">Paid {money(o["total"])}</p>'
                f'</section>{cancel}<p><a href="/orders">All orders</a></p>')
        notices = {"placed": "Order placed!", "cancelled": "Order cancelled; refund initiated",
                   "accepted": "Substitute accepted", "refused": "Substitute refused; order cancelled and refund initiated"}
        return self.page(f"Order {oid}", body, error=error, notice=notices.get(p.get("msg", "")),
                         url=f"/orders/{oid}" if error else None)

    def substitution(self, p: dict, oid: str) -> Response:
        accept = p.get("accept") == "yes"
        try:
            food.food_respond_substitution(self.sim, oid, accept)
        except ToolError as exc:
            return self.order({}, oid, error=exc)
        return Response(303, location=f"/orders/{oid}?msg={'accepted' if accept else 'refused'}")

    def cancel(self, p: dict, oid: str) -> Response:
        try:
            food.food_cancel(self.sim, oid)
        except ToolError as exc:
            return self.order({}, oid, error=exc)
        return Response(303, location=f"/orders/{oid}?msg=cancelled")

    def _biz_name(self, bid: str) -> str:
        b = self.sim.world.get("business", bid)
        return b["name"] if b else bid

    def _time(self, t: float) -> str:
        return self.sim.clock.dt(t).strftime("%a %d %b, %H:%M")

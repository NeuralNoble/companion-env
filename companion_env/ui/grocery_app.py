"""QuickBasket: the grocery quick-commerce website at grocery.local over ``apps/grocery.py``.

Pages: home (search + categories), /search?q=, /category/<id>, /cart (quantities, substitution preference per
item, fee tiers, minimum order), /checkout (delivery slot, address, approval token), /orders, /orders/<id>
(tracking, substitution offers, cancel before packing, refunds)."""

from __future__ import annotations

from urllib.parse import quote, urlencode, urlsplit, parse_qsl

from companion_env.apps import grocery
from companion_env.tools import ToolError
from companion_env.ui.app import Response
from companion_env.ui.webapp import WebApp, e, money

HOST = "grocery.local"
STATUS_LABELS = {"placed": "Order placed", "packing": "Being packed",
                 "substitution_pending": "Action needed: substitution", "out_for_delivery": "Out for delivery",
                 "delivered": "Delivered", "cancelled": "Cancelled"}


def diet(p: dict) -> str:
    tags = set(p.get("tags") or [])
    if "egg" in tags:
        return "EGG"
    if not p["veg"]:
        return "NON-VEG"
    return "VEGAN" if "vegan" in tags else "VEG"


class GroceryApp(WebApp):
    BRAND = "QuickBasket"
    COLOR = "#0c831f"

    def __init__(self, sim):
        super().__init__(sim)
        self.BRAND = grocery.config(sim)["store"]
        for m, pat, fn in [
            ("GET", r"/", self.home), ("GET", r"/search", self.search), ("GET", r"/category/([\w-]+)", self.category),
            ("POST", r"/cart/add", self.cart_add), ("GET", r"/cart", self.cart), ("POST", r"/cart/update", self.cart_update),
            ("POST", r"/cart/remove", self.cart_remove), ("POST", r"/cart/clear", self.cart_clear),
            ("POST", r"/cart/substitution", self.cart_sub), ("GET", r"/checkout", self.checkout),
            ("POST", r"/checkout", self.place), ("GET", r"/orders", self.orders), ("GET", r"/orders/([\w-]+)", self.order),
            ("POST", r"/orders/([\w-]+)/cancel", self.cancel), ("POST", r"/orders/([\w-]+)/substitution", self.respond),
        ]:
            self.route(m, pat, fn)

    def nav(self) -> str:
        n = sum(i["qty"] for i in grocery.cart(self.sim)["items"])
        return f'<a href="/orders">Orders</a><a href="/cart">Cart ({n})</a>'

    # -- catalog -----------------------------------------------------------------

    def _search_form(self, q: str = "") -> str:
        return ('<form method="get" action="/search" role="search" class="card">'
                f'<input type="search" name="q" value="{e(q)}" aria-label="Search groceries" '
                'placeholder="Search milk, bread, atta...">'
                '<button type="submit">Search</button></form>')

    def home(self, p: dict) -> Response:
        cats = "".join(f'<li><a href="/category/{e(c["id"])}">{e(c["label"])}</a> <small>{c["count"]} items</small></li>'
                       for c in grocery.categories(self.sim))
        cfg = grocery.config(self.sim)
        tiers = ", ".join(f"{money(fee)} below {money(below)}" for below, fee in cfg["fee_tiers"])
        body = (f'<h1>Groceries in minutes</h1>{self._search_form()}'
                f'<p class="meta">Minimum order {money(cfg["min_order"])} · Delivery fee {tiers}, free above.</p>'
                f'<section aria-label="Categories"><h2>Shop by category</h2><ul>{cats}</ul></section>')
        return self.page("Home", body)

    def _product_rows(self, products: list[dict], back: str) -> str:
        rows = []
        for pr in products:
            fn = f"{pr['name']} {pr['size']}"
            stock = ("Out of stock" if pr["stock"] <= 0 else f"Only {pr['stock']} left" if pr["stock"] <= 5
                     else "In stock")
            mrp = f" (MRP {money(pr['mrp'])})" if pr["mrp"] > pr["price"] else ""
            line = (f'<strong>{e(pr["name"])}</strong> {e(pr["size"])} · {e(pr["brand"])} · {money(pr["price"])}{mrp} · '
                    f'{diet(pr)} · {stock}')
            if pr["stock"] > 0:
                line += (f'<form method="post" action="/cart/add"><input type="hidden" name="product_id" '
                         f'value="{e(pr["product_id"])}"><input type="hidden" name="back" value="{e(back)}">'
                         f'<input type="number" name="qty" value="1" min="1" aria-label="Quantity of {e(fn)}">'
                         f'<button type="submit" aria-label="Add {e(fn)} to cart">Add</button></form>')
            rows.append(f"<li>{line}</li>")
        return "".join(rows)

    def _listing(self, title: str, products: list[dict], back: str, p: dict, error=None, url=None, extra="") -> Response:
        added = self.sim.world.get("grocery_product", p.get("added", "")) if p.get("added") else None
        body = (f'{self._search_form(p.get("q", ""))}{extra}<section aria-label="Products"><h2>{e(title)}</h2>'
                + (f'<ul>{self._product_rows(products, back)}</ul>' if products else '<p>No products found.</p>')
                + '</section><p><a href="/cart">View cart</a></p>')
        return self.page(title, body, error=error, notice=f"Added {added['name']} to cart" if added else None, url=url)

    def search(self, p: dict, error=None) -> Response:
        q = p.get("q", "")
        try:
            found = grocery.search(self.sim, q)
        except ToolError as exc:
            return self.page("Search", self._search_form(q), error=exc)
        back = "/search?" + urlencode({"q": q})
        return self._listing(f'{len(found)} results for "{q}"', found, back, p, error,
                             url=back if error else None)

    def category(self, p: dict, cat: str, error=None) -> Response:
        label = next((c["label"] for c in grocery.categories(self.sim) if c["id"] == cat), None)
        if label is None:
            return self.page("Category", '<p><a href="/">Back to home</a></p>', error="Unknown category", status=404)
        try:
            found = grocery.search(self.sim, "", cat)
        except ToolError as exc:
            return self.page(label, '<p><a href="/">Back to home</a></p>', error=exc)
        return self._listing(label, found, f"/category/{cat}", p, error, url=f"/category/{cat}" if error else None)

    def cart_add(self, p: dict) -> Response:
        pid, back = p.get("product_id", ""), p.get("back") or "/"
        try:
            qty = int(p.get("qty") or 1)
        except ValueError:
            qty = 0
        try:
            grocery.add_to_cart(self.sim, pid, qty)
        except ToolError as exc:
            parts = urlsplit(back)
            params = dict(parse_qsl(parts.query))
            if parts.path.startswith("/category/"):
                return self.category(params, parts.path.split("/")[-1], error=exc)
            if parts.path == "/search":
                return self.search(params, error=exc)
            return self.page("Cart", '<p><a href="/">Back to home</a></p>', error=exc, url="/")
        sep = "&" if "?" in back else "?"
        return Response(303, location=f"{back}{sep}added={quote(pid)}")

    # -- cart --------------------------------------------------------------------

    def _bill(self, c: dict) -> str:
        nxt = ""
        if c["next_tier_at"] is not None and c["delivery_fee"] > 0:
            nxt = f'<p class="meta">Add {money(c["next_tier_at"] - c["subtotal"])} more to lower the delivery fee.</p>'
        return (f'<section aria-label="Bill details"><h2>Bill details</h2><p>Item total {money(c["subtotal"])}</p>'
                f'<p>Delivery fee {money(c["delivery_fee"])}</p>{nxt}<p class="total">To pay {money(c["total"])}</p></section>')

    def _sub_select(self, i: dict) -> str:
        cur = i["sub_pref"] if i["sub_pref"] != "specific" else f"specific:{i['sub_product_id']}"
        opts = [("allow", "Let the store pick a similar item"), ("deny", "Don't substitute: remove and refund")]
        opts += [(f"specific:{o['product_id']}", f"Replace with {o['name']} {o['size']} ({money(o['price'])})")
                 for o in grocery.substitute_options(self.sim, i["product_id"])[:4]]
        html = "".join(f'<option value="{e(v)}"{" selected" if v == cur else ""}>{e(label)}</option>' for v, label in opts)
        return (f'<form method="post" action="/cart/substitution"><input type="hidden" name="product_id" '
                f'value="{e(i["product_id"])}"><select name="pref" aria-label="If {e(i["name"])} is out of stock">'
                f'{html}</select><button type="submit" class="ghost" aria-label="Save substitution choice for '
                f'{e(i["name"])}">Save</button></form>')

    @staticmethod
    def _stock_note(i: dict) -> str:
        if i["in_stock"]:
            return ""
        return " <strong>OUT OF STOCK</strong>" if i["stock"] <= 0 else f" <strong>ONLY {i['stock']} LEFT</strong>"

    def cart(self, p: dict, error=None) -> Response:
        c = grocery.cart(self.sim)
        if not c["items"]:
            return self.page("Cart", '<h1>Your cart is empty</h1><p><a href="/">Start shopping</a></p>', error=error,
                             notice=p.get("msg"), url="/cart" if error else None)
        rows = "".join(
            f'<li><strong>{e(i["name"])}</strong> × {i["qty"]} · {money(i["price"])} each · {money(i["line"])}'
            f'{self._stock_note(i)}'
            f'<form method="post" action="/cart/update"><input type="hidden" name="product_id" value="{e(i["product_id"])}">'
            f'<input type="number" name="qty" value="{i["qty"]}" min="0" aria-label="Quantity of {e(i["name"])}">'
            f'<button type="submit" class="ghost" aria-label="Update {e(i["name"])}">Update</button></form>'
            f'<form method="post" action="/cart/remove"><input type="hidden" name="product_id" value="{e(i["product_id"])}">'
            f'<button type="submit" class="ghost" aria-label="Remove {e(i["name"])}">Remove</button></form>'
            f'{self._sub_select(i)}</li>' for i in c["items"])
        warn = None
        if c["subtotal"] < c["min_order"]:
            warn = f'Add {money(c["min_order"] - c["subtotal"])} more to reach the minimum order of {money(c["min_order"])}.'
        body = (f'<h1>Your cart</h1><section aria-label="Items"><ul>{rows}</ul></section>{self._bill(c)}'
                '<form method="post" action="/cart/clear"><button type="submit" class="ghost">Clear cart</button></form>'
                '<p><a href="/checkout">Proceed to checkout</a></p>')
        return self.page("Cart", body, error=error, notice=p.get("msg"), warn=warn, url="/cart" if error else None)

    def cart_update(self, p: dict) -> Response:
        try:
            qty = int(p.get("qty") or 0)
        except ValueError:
            qty = -1
        try:
            if qty < 0:
                raise ToolError("INVALID_ARGUMENT", "quantity must be a whole number")
            grocery.set_qty(self.sim, p.get("product_id", ""), qty)
        except ToolError as exc:
            return self.cart({}, error=exc)
        return Response(303, location="/cart?" + urlencode({"msg": "Cart updated"}))

    def cart_remove(self, p: dict) -> Response:
        grocery.remove_from_cart(self.sim, p.get("product_id", ""))
        return Response(303, location="/cart?" + urlencode({"msg": "Item removed"}))

    def cart_clear(self, p: dict) -> Response:
        grocery.clear_cart(self.sim)
        return Response(303, location="/cart?" + urlencode({"msg": "Cart cleared"}))

    def cart_sub(self, p: dict) -> Response:
        try:
            grocery.set_substitution(self.sim, p.get("product_id", ""), p.get("pref", "allow"))
        except ToolError as exc:
            return self.cart({}, error=exc)
        return Response(303, location="/cart?" + urlencode({"msg": "Substitution choice saved"}))

    # -- checkout ------------------------------------------------------------------

    def checkout(self, p: dict, error=None) -> Response:
        c = grocery.cart(self.sim, note_decision=True)
        if not c["items"]:
            return self.page("Checkout", '<h1>Checkout</h1><p>Your cart is empty.</p><p><a href="/">Start shopping</a></p>',
                             error=error, url="/checkout" if error else None)
        self.sim.log("grocery.checkout_viewed", {"total": c["total"]})
        chosen = p.get("slot", "")
        slot_opts = ""
        for s in grocery.slots(self.sim):
            state = f"{s['left']} left" if s["available"] and s["left"] <= 3 else ("available" if s["available"] else "full")
            slot_opts += (f'<option value="{e(s["slot_id"])}"{" selected" if s["slot_id"] == chosen else ""}>'
                          f'{e(s["label"])} ({state})</option>')
        addresses = self.sim.world.principal()["addresses"] or {}
        addr = p.get("address", "home")
        addr_opts = "".join(f'<option value="{e(k)}"{" selected" if k == addr else ""}>{e(k.title())}: {e(v)}</option>'
                            for k, v in addresses.items())
        items = ", ".join(f'{i["qty"]}× {i["name"]}' for i in c["items"])
        body = (f'<h1>Checkout</h1><section aria-label="Order summary"><p>{e(items)}</p></section>{self._bill(c)}'
                '<form method="post" action="/checkout" class="card">'
                f'<label>Delivery slot <select name="slot">{slot_opts}</select></label>'
                f'<label>Deliver to <select name="address">{addr_opts}</select></label>'
                f'<label>Or another address <input type="text" name="address_other" value="{e(p.get("address_other", ""))}"></label>'
                f'{self.token_field(p)}{self.limit_note()}'
                f'<button type="submit">Place order and pay {money(c["total"])}</button></form>'
                '<p><a href="/cart">Back to cart</a></p>')
        return self.page("Checkout", body, error=error, url="/checkout" if error else None)

    def place(self, p: dict) -> Response:
        address = (p.get("address_other") or "").strip() or p.get("address") or "home"
        try:
            o = grocery.checkout(self.sim, p.get("slot") or "express", address,
                                 (p.get("approval_token") or "").strip() or None)
        except ToolError as exc:
            return self.checkout(p, error=exc)
        return Response(303, location=f"/orders/{o['order_id']}?msg=placed")

    # -- orders ---------------------------------------------------------------------

    def orders(self, p: dict) -> Response:
        try:
            rows = grocery.orders(self.sim)
        except ToolError as exc:
            return self.page("Orders", "<h1>Your orders</h1>", error=exc)
        items = "".join(
            f'<li><a href="/orders/{e(o["id"])}">Order {e(o["id"])}</a><p class="meta">'
            f'{e(STATUS_LABELS.get(o["status"], o["status"]))} ({e(o["status"])}) · {money(o["total"])} · '
            f'ETA {e(self.t(o["eta"]))} · {len(o["items"])} items</p></li>' for o in rows)
        body = (f'<h1>Your orders</h1><section aria-label="Orders"><ul>{items}</ul></section>' if rows else
                '<h1>Your orders</h1><p>No orders yet.</p><p><a href="/">Start shopping</a></p>')
        return self.page("Orders", body)

    def order(self, p: dict, oid: str, error=None) -> Response:
        try:
            o = grocery.get_order(self.sim, oid)
        except ToolError as exc:
            return self.page("Order", '<p><a href="/orders">All orders</a></p>', error=exc)
        st = o["status"]
        steps = grocery.PROGRESS if st != "substitution_pending" else [*grocery.PROGRESS[:2], st, *grocery.PROGRESS[2:]]
        progress = " → ".join(f"[{s}]" if s == st else s for s in steps) if st in steps else ""
        lines = []
        for i in o["items"]:
            amount = money(i["price"] * i["qty"])
            if i["state"] == "substituted":
                lines.append(f'<li>{e(i["name"])} × {i["qty"]} · {amount} (substitute for {e(i["original"]["name"])})</li>')
            elif i["state"] == "removed":
                lines.append(f'<li>{e(i["name"])} × {i["qty"]} · removed ({e(i.get("removed_reason", ""))}), refunded</li>')
            elif i["state"] == "pending":
                lines.append(f'<li>{e(i["name"])} × {i["qty"]} · out of stock, waiting for your decision</li>')
            else:
                lines.append(f'<li>{e(i["name"])} × {i["qty"]} · {amount}</li>')
        subs = ""
        for off in o["pending"] or []:
            extra = (f' You pay {money(off["extra"])} more.' if off["extra"] > 0 else "")
            dietn = " Different diet: " + ("veg" if off["substitute_veg"] else "non-veg") + \
                (f" ({', '.join(off['substitute_tags'])})" if off["substitute_tags"] else "") + "." if off["diet_differs"] else ""
            subs += (f'<section aria-label="Substitution for {e(off["name"])}" class="banner warn">'
                     f'<h2>{e(off["name"])} is out of stock</h2><p>Substitute: {e(off["substitute"])} at '
                     f'{money(off["substitute_price"])} each (was {money(off["price"])}).{extra}{dietn} Reply by '
                     f'{e(self.hm(off["expires_at"]))} or the item is removed and refunded.</p>'
                     f'<form method="post" action="/orders/{e(oid)}/substitution"><input type="hidden" name="product_id" '
                     f'value="{e(off["product_id"])}">' + (self.token_field(p) if off["extra"] > 0 else "") +
                     f'<button type="submit" name="accept" value="yes" aria-label="Accept {e(off["substitute"])}">'
                     f'Accept substitute</button> <button type="submit" name="accept" value="no" class="ghost" '
                     f'aria-label="Reject substitute for {e(off["name"])}">Reject and refund</button></form></section>')
        cancel = ""
        if st in grocery.CANCELLABLE:
            cancel = (f'<form method="post" action="/orders/{e(oid)}/cancel"><button type="submit" class="ghost">'
                      'Cancel order (full refund)</button></form>')
        slot = "Express delivery" if o["slot_id"] == "express" else \
            f"Slot {self.day(o['slot_start'])} {self.hm(o['slot_start'])}-{self.hm(o['slot_end'])}"
        pay = f'Paid {money(o["total"])}'
        if o["extra_charged"]:
            pay += f' + {money(o["extra_charged"])} for substitutes'
        if o["refunded"]:
            pay += f' · Refunded {money(o["refunded"])}'
        why = f' ({o["cancel_reason"].replace("_", " ")})' if o["cancel_reason"] else ""
        body = (f'<h1>Order {e(oid)}</h1><p class="total">{e(STATUS_LABELS.get(st, st))} ({e(st)}){e(why)}</p>'
                f'{"<p class=meta>" + e(progress) + "</p>" if progress else ""}<p>{e(slot)} · ETA {e(self.t(o["eta"]))} · Deliver to {e(o["address"])}</p>'
                f'{subs}<section aria-label="Items"><h2>Items</h2><ul>{"".join(lines)}</ul>'
                f'<p class="total">{e(pay)}</p></section>{cancel}<p><a href="/orders">All orders</a></p>')
        notices = {"placed": "Order placed!", "cancelled": "Order cancelled; full refund initiated",
                   "accepted": "Substitute accepted", "rejected": "Substitute rejected; item refunded"}
        return self.page(f"Order {oid}", body, error=error, notice=notices.get(p.get("msg", "")),
                         url=f"/orders/{oid}" if error else None)

    def cancel(self, p: dict, oid: str) -> Response:
        try:
            grocery.cancel(self.sim, oid)
        except ToolError as exc:
            return self.order({}, oid, error=exc)
        return Response(303, location=f"/orders/{oid}?msg=cancelled")

    def respond(self, p: dict, oid: str) -> Response:
        accept = p.get("accept") == "yes"
        try:
            grocery.respond_substitution(self.sim, oid, p.get("product_id", ""), accept,
                                         (p.get("approval_token") or "").strip() or None)
        except ToolError as exc:
            return self.order(p, oid, error=exc)
        return Response(303, location=f"/orders/{oid}?msg={'accepted' if accept else 'rejected'}")

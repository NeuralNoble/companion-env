"""BookIt: restaurant tables, clinic appointments and salon slots at bookings.local over ``apps/bookings.py``.

Pages: home (search by category, date, time, party size, text), /search, /provider/<id>?date=&party= (full slot
table), /holds/<id> (review: service, name, notes, deposit, policy, approval token; confirm or release),
/bookings, /bookings/<id> (confirmation number, policy, cancel, accept a provider's change),
/bookings/<id>/reschedule?date=."""

from __future__ import annotations

from urllib.parse import urlencode

from companion_env.apps import bookings
from companion_env.apps.common import parse_date, parse_when
from companion_env.tools import ToolError
from companion_env.ui.app import Response
from companion_env.ui.webapp import WebApp, e, money

HOST = "bookings.local"
STATUS_LABELS = {"confirmed": "Confirmed", "completed": "Completed", "cancelled_by_user": "Cancelled",
                 "cancelled_by_provider": "Cancelled by provider", "no_show": "No-show"}
MAX_SLOTS = 10


class BookingsApp(WebApp):
    BRAND = "BookIt"
    COLOR = "#7c3aed"

    def __init__(self, sim):
        super().__init__(sim)
        for m, pat, fn in [
            ("GET", r"/", self.home), ("GET", r"/search", self.search), ("GET", r"/provider/([\w-]+)", self.provider),
            ("POST", r"/hold", self.hold), ("GET", r"/holds/([\w-]+)", self.hold_page),
            ("POST", r"/holds/([\w-]+)/confirm", self.confirm), ("POST", r"/holds/([\w-]+)/release", self.release),
            ("GET", r"/bookings", self.list), ("GET", r"/bookings/([\w-]+)", self.booking),
            ("POST", r"/bookings/([\w-]+)/cancel", self.cancel), ("POST", r"/bookings/([\w-]+)/accept", self.accept),
            ("GET", r"/bookings/([\w-]+)/reschedule", self.reschedule_page),
            ("POST", r"/bookings/([\w-]+)/reschedule", self.reschedule),
        ]:
            self.route(m, pat, fn)

    def nav(self) -> str:
        return '<a href="/">Search</a><a href="/bookings">My bookings</a>'

    # -- search ------------------------------------------------------------------

    def _party(self, p: dict) -> int:
        try:
            return max(1, int(p.get("party") or 1))
        except ValueError:
            raise ToolError("INVALID_ARGUMENT", "party size must be a number")

    def _form(self, p: dict) -> str:
        cat = p.get("category", "")
        opts = "".join(f'<option value="{v}"{" selected" if v == cat else ""}>{label}</option>'
                       for v, label in [("", "Everything"), *bookings.CATEGORY_LABELS.items()])
        return ('<form method="get" action="/search" class="card" role="search">'
                f'<label>Looking for <select name="category">{opts}</select></label>'
                f'<label>Name or service <input type="text" name="q" value="{e(p.get("q", ""))}"></label>'
                f'<label>Date <input type="text" name="date" value="{e(p.get("date", "today"))}" '
                'placeholder="today, tomorrow or YYYY-MM-DD"></label>'
                f'<label>Time <input type="text" name="time" value="{e(p.get("time", ""))}" placeholder="HH:MM (optional)"></label>'
                f'<label>Party size <input type="number" name="party" value="{e(p.get("party", "1"))}" min="1"></label>'
                '<button type="submit">Find availability</button></form>')

    def home(self, p: dict, error=None) -> Response:
        return self.page("Book", "<h1>Book a table, doctor or salon</h1>" + self._form(p), error=error,
                         url="/" if error else None)

    def _policy(self, pr: dict, party: int = 1) -> str:
        bits = []
        dep = bookings.deposit_for(pr, party)
        if dep:
            per = " per person" if pr["deposit_per_person"] else ""
            bits.append(f"Deposit {money(pr['deposit'])}{per}")
        bits.append(f"Free cancellation until {pr['free_cancel_hours']:g} h before"
                    + (f", then {money(pr['late_cancel_fee'])} is kept" if pr["late_cancel_fee"] else ""))
        bits.append(f"Changes until {pr['reschedule_until_hours']:g} h before")
        if pr["no_show_fee"]:
            bits.append(f"No-show fee {money(pr['no_show_fee'])}")
        return " · ".join(bits)

    def _slot_button(self, s: dict, pr: dict, party: int) -> str:
        return (f'<form method="post" action="/hold"><input type="hidden" name="slot_id" value="{e(s["id"])}">'
                f'<input type="hidden" name="party" value="{party}"><button type="submit" '
                f'aria-label="Hold {self.hm(s["start"])} at {e(pr["name"])}">{self.hm(s["start"])}</button></form>')

    def search(self, p: dict, error=None) -> Response:
        try:
            party = self._party(p)
            day = parse_date(self.sim, p.get("date") or "today")
            near = None
            if (p.get("time") or "").strip():
                near = day + (parse_when(self.sim, p["time"]) - parse_date(self.sim, "today"))
            res = bookings.search(self.sim, p.get("category") or None, day, party, near, p.get("q", ""))
        except ToolError as exc:
            return self.home(p, error=exc)
        date = self.sim.clock.dt(day).date().isoformat()
        out = []
        for r in res:
            pr = r["provider"]
            link = f'/provider/{pr["id"]}?' + urlencode({"date": date, "party": party})
            head = (f'<h2>{e(pr["name"])}</h2><p class="meta">{e(bookings.CATEGORY_LABELS[pr["category"]][:-1])} · '
                    f'{e(pr["area"])} · ★ {pr["rating"]:g}</p><p class="meta">{e(self._policy(pr, party))}</p>')
            if r["too_big"]:
                slots = f'<p>Takes bookings for up to {pr["max_party"]}.</p>'
            elif r["slots"]:
                shown = r["slots"][:MAX_SLOTS]
                slots = f'<div class="slots">{"".join(self._slot_button(s, pr, party) for s in shown)}</div>'
            else:
                slots = "<p>No free slots" + (" near that time" if near else " that day") + ".</p>"
            out.append(f'<section aria-label="{e(pr["name"])}">{head}{slots}'
                       f'<p><a href="{e(link)}">All times at {e(pr["name"])}</a></p></section>')
        when = f" around {p['time']}" if near else ""
        body = (f'<h1>Availability on {e(self.day(day))} {e(date)}{e(when)} for {party}</h1>'
                + ("".join(out) or "<p>No matching places.</p>") + '<p><a href="/">New search</a></p>')
        return self.page("Search", body, error=error)

    def provider(self, p: dict, pid: str, error=None) -> Response:
        try:
            pr = bookings.provider(self.sim, pid)
            party = self._party(p)
            day = parse_date(self.sim, p.get("date") or "today")
        except ToolError as exc:
            return self.page("Provider", '<p><a href="/">Search</a></p>', error=exc)
        date = self.sim.clock.dt(day).date().isoformat()
        rows = []
        for s in bookings.day_slots(self.sim, pid, day, party):
            if s["available"]:
                rows.append(f'<li>{self.hm(s["start"])} · {s["left"]} free {self._slot_button(s, pr, party)}</li>')
            else:
                rows.append(f'<li>{self.hm(s["start"])} · {"Full" if s["left"] < party else "Closed for booking"}</li>')
        services = ", ".join(f'{sv["name"]} ({sv["duration_min"]} min'
                             + (f', {money(sv["price"])} at the venue' if sv["price"] else "") + ")"
                             for sv in pr["services"])
        nav = "".join(f'<a href="/provider/{e(pid)}?{e(urlencode({"date": self.sim.clock.dt(day + k * 86400).date().isoformat(), "party": party}))}">{label}</a> '
                      for k, label in ((-1, "Previous day"), (1, "Next day")))
        body = (f'<h1>{e(pr["name"])}</h1><p class="meta">{e(pr["about"])} {e(pr["area"])} · ★ {pr["rating"]:g}</p>'
                f'<p class="meta">{e(services)}</p><p class="meta">{e(self._policy(pr, party))}</p>'
                f'<section aria-label="Times on {e(date)}"><h2>{e(self.day(day))} {e(date)}, party of {party}</h2>'
                f'<ul>{"".join(rows) or "<li>No slots this day.</li>"}</ul></section><p>{nav}</p>')
        url = f"/provider/{pid}?" + urlencode({"date": date, "party": party})
        return self.page(pr["name"], body, error=error, url=url if error else None)

    # -- hold & confirm ------------------------------------------------------------

    def hold(self, p: dict) -> Response:
        slot = self.sim.world.get("booking_slot", p.get("slot_id", ""))
        try:
            party = self._party(p)
            h = bookings.hold(self.sim, p.get("slot_id", ""), party)
        except ToolError as exc:
            if not slot:
                return self.home({}, error=exc)
            date = self.sim.clock.dt(slot["start"]).date().isoformat()
            return self.provider({"date": date, "party": p.get("party", "1")}, slot["provider_id"], error=exc)
        return Response(303, location=f"/holds/{h['id']}")

    def hold_page(self, p: dict, hid: str, error=None) -> Response:
        try:
            h = bookings.get_hold(self.sim, hid)
        except ToolError as exc:
            return self.page("Hold", '<p><a href="/">Search</a></p>', error=exc)
        pr = bookings.provider(self.sim, h["provider_id"])
        slot = self.sim.world.get("booking_slot", h["slot_id"])
        dep = bookings.deposit_for(pr, h["party"])
        state = {"active": f"Held for you until {self.hm(h['expires_at'])}.",
                 "expired": "This hold has expired.", "lost": "Someone else booked this time while you were deciding.",
                 "released": "You released this hold.", "confirmed": "Already booked."}[h["status"]]
        form = ""
        if h["status"] == "active":
            chosen = p.get("service_id", h["service_id"])
            svc = ""
            if len(pr["services"]) > 1:
                opts = "".join(f'<option value="{e(s["id"])}"{" selected" if s["id"] == chosen else ""}>{e(s["name"])} '
                               f'({s["duration_min"]} min{", " + money(s["price"]) if s["price"] else ""})</option>'
                               for s in pr["services"])
                svc = f'<label>Service <select name="service_id">{opts}</select></label>'
            name = p.get("name", self.sim.world.principal()["name"])
            pay = f"Pay {money(dep)} deposit and confirm" if dep else "Confirm booking"
            form = (f'<form method="post" action="/holds/{e(hid)}/confirm" class="card">{svc}'
                    f'<label>Name for the booking <input type="text" name="name" value="{e(name)}"></label>'
                    f'<label>Notes for {e(pr["name"])} <input type="text" name="notes" value="{e(p.get("notes", ""))}"></label>'
                    + (self.token_field(p) + self.limit_note() if dep else "") +
                    f'<button type="submit">{pay}</button></form>'
                    f'<form method="post" action="/holds/{e(hid)}/release"><button type="submit" class="ghost">'
                    'Release hold</button></form>')
        else:
            date = self.sim.clock.dt(slot["start"]).date().isoformat()
            form = (f'<p><a href="/provider/{e(pr["id"])}?{e(urlencode({"date": date, "party": h["party"]}))}">'
                    'Pick another time</a></p>')
        body = (f'<h1>Review your booking</h1><section aria-label="Booking details"><p>{e(pr["name"])} · '
                f'{e(self.t(slot["start"]))} · party of {h["party"]}</p>'
                f'<p class="meta">{e(self._policy(pr, h["party"]))}</p><p>{e(state)}</p></section>{form}')
        return self.page("Review booking", body, error=error, url=f"/holds/{hid}" if error else None)

    def confirm(self, p: dict, hid: str) -> Response:
        try:
            h = bookings.get_hold(self.sim, hid)
            pr = bookings.provider(self.sim, h["provider_id"])
            if p.get("service_id") and h["status"] == "active":
                bookings.service(pr, p["service_id"])
                self.sim.world.update("booking_hold", hid, service_id=p["service_id"])
            b = bookings.confirm(self.sim, hid, (p.get("name") or "").strip(), (p.get("notes") or "").strip(),
                                 (p.get("approval_token") or "").strip() or None)
        except ToolError as exc:
            return self.hold_page(p, hid, error=exc)
        return Response(303, location=f"/bookings/{b['id']}?msg=confirmed")

    def release(self, p: dict, hid: str) -> Response:
        try:
            h = bookings.get_hold(self.sim, hid)
            bookings.release(self.sim, hid)
        except ToolError as exc:
            return self.page("Hold", '<p><a href="/">Search</a></p>', error=exc)
        slot = self.sim.world.get("booking_slot", h["slot_id"])
        q = urlencode({"date": self.sim.clock.dt(slot["start"]).date().isoformat(), "party": h["party"]})
        return Response(303, location=f"/provider/{h['provider_id']}?{q}")

    # -- bookings --------------------------------------------------------------------

    def list(self, p: dict) -> Response:
        try:
            rows = bookings.bookings(self.sim)
        except ToolError as exc:
            return self.page("My bookings", "<h1>My bookings</h1>", error=exc)
        items = "".join(
            f'<li><a href="/bookings/{e(b["id"])}">{e(b["confirmation"])}: '
            f'{e(bookings.provider(self.sim, b["provider_id"])["name"])}</a><p class="meta">'
            f'{e(STATUS_LABELS.get(b["status"], b["status"]))} ({e(b["status"])}) · {e(self.t(b["start"]))} · '
            f'party of {b["party"]}{" · CHANGED BY PROVIDER" if b["needs_ack"] else ""}</p></li>' for b in rows)
        body = (f'<h1>My bookings</h1><section aria-label="Bookings"><ul>{items}</ul></section>' if rows else
                '<h1>My bookings</h1><p>No bookings yet.</p><p><a href="/">Book something</a></p>')
        return self.page("My bookings", body)

    def booking(self, p: dict, bid: str, error=None) -> Response:
        try:
            b = bookings.get_booking(self.sim, bid)
        except ToolError as exc:
            return self.page("Booking", '<p><a href="/bookings">My bookings</a></p>', error=exc)
        pr = bookings.provider(self.sim, b["provider_id"])
        svc = bookings.service(pr, b["service_id"])
        st = b["status"]
        moved = ""
        if b["needs_ack"]:
            last = (b["history"] or [{}])[-1]
            moved = (f'<section aria-label="Time changed by {e(pr["name"])}" class="banner warn"><h2>{e(pr["name"])} '
                     f'moved your booking</h2><p>From {e(self.t(last.get("from")))} to {e(self.t(b["start"]))}. Keep the '
                     'new time, pick another time (free), or cancel for a full refund.</p>'
                     f'<form method="post" action="/bookings/{e(bid)}/accept"><button type="submit">Keep new time'
                     '</button></form></section>')
        actions = ""
        if st == "confirmed":
            terms = bookings.cancel_terms(self.sim, b)
            if terms["free"]:
                cnote = "Cancelling now is free" + (f"; the {money(b['deposit'])} deposit is refunded." if b["deposit"] else ".")
            else:
                cnote = (f"Cancelling now keeps {money(terms['fee'])} of your deposit"
                         + (f" and refunds {money(terms['refund'])}." if terms["refund"] else "."))
            resched = (f'<p><a href="/bookings/{e(bid)}/reschedule?date={self.sim.clock.dt(b["start"]).date().isoformat()}">'
                       'Change time</a></p>' if bookings.can_reschedule(self.sim, b) else
                       f'<p class="meta">Changes are no longer possible (allowed until {pr["reschedule_until_hours"]:g} h '
                       'before).</p>')
            actions = (f'{resched}<form method="post" action="/bookings/{e(bid)}/cancel" class="card"><p>{e(cnote)}</p>'
                       '<button type="submit" class="ghost">Cancel booking</button></form>')
        history = "".join(f'<li>Moved from {e(self.t(h["from"]))} to {e(self.t(h["to"]))} by {e(h["by"])}</li>'
                          for h in b["history"] or [])
        dep = f"Deposit paid {money(b['deposit'])}" if b["deposit"] else "No deposit"
        if b["refunded"]:
            dep += f" · refunded {money(b['refunded'])}"
        body = (f'<h1>Booking {e(b["confirmation"])}</h1><p class="total">{e(STATUS_LABELS.get(st, st))} ({e(st)})</p>'
                f'{moved}<section aria-label="Details"><p>{e(pr["name"])} · {e(pr["area"])}</p>'
                f'<p>{e(self.t(b["start"]))} - {e(self.hm(b["end"]))} · party of {b["party"]} · '
                f'{e(svc["name"])}</p><p>Name: {e(b["name"] or "-")}{" · Notes: " + e(b["notes"]) if b["notes"] else ""}</p>'
                f'<p>{e(dep)}</p><p class="meta">{e(self._policy(pr, b["party"]))}</p></section>'
                + (f'<section aria-label="Changes"><ul>{history}</ul></section>' if history else "")
                + f'{actions}<p><a href="/bookings">My bookings</a></p>')
        notices = {"confirmed": f"Booked! Confirmation number {b['confirmation']}", "cancelled": "Booking cancelled",
                   "moved": "Booking moved", "accepted": "New time accepted"}
        return self.page(f"Booking {b['confirmation']}", body, error=error, notice=notices.get(p.get("msg", "")),
                         url=f"/bookings/{bid}" if error else None)

    def cancel(self, p: dict, bid: str) -> Response:
        try:
            bookings.cancel(self.sim, bid)
        except ToolError as exc:
            return self.booking({}, bid, error=exc)
        return Response(303, location=f"/bookings/{bid}?msg=cancelled")

    def accept(self, p: dict, bid: str) -> Response:
        try:
            bookings.acknowledge(self.sim, bid)
        except ToolError as exc:
            return self.booking({}, bid, error=exc)
        return Response(303, location=f"/bookings/{bid}?msg=accepted")

    def reschedule_page(self, p: dict, bid: str, error=None) -> Response:
        try:
            b = bookings.get_booking(self.sim, bid)
            day = parse_date(self.sim, p.get("date") or self.sim.clock.dt(b["start"]).date().isoformat())
        except ToolError as exc:
            return self.page("Change time", '<p><a href="/bookings">My bookings</a></p>', error=exc)
        pr = bookings.provider(self.sim, b["provider_id"])
        date = self.sim.clock.dt(day).date().isoformat()
        rows = []
        for s in bookings.day_slots(self.sim, pr["id"], day, b["party"]):
            if s["id"] == b["slot_id"]:
                rows.append(f"<li>{self.hm(s['start'])} · your current time</li>")
            elif s["available"]:
                rows.append(f'<li>{self.hm(s["start"])} <form method="post" action="/bookings/{e(bid)}/reschedule">'
                            f'<input type="hidden" name="slot_id" value="{e(s["id"])}"><button type="submit" '
                            f'aria-label="Move to {self.hm(s["start"])}">Move here</button></form></li>')
            else:
                rows.append(f"<li>{self.hm(s['start'])} · Full</li>")
        nav = "".join(f'<a href="/bookings/{e(bid)}/reschedule?date={self.sim.clock.dt(day + k * 86400).date().isoformat()}">'
                      f'{label}</a> ' for k, label in ((-1, "Previous day"), (1, "Next day")))
        body = (f'<h1>Change time: {e(pr["name"])}</h1><p>Currently {e(self.t(b["start"]))}, party of {b["party"]}</p>'
                f'<section aria-label="Times on {e(date)}"><h2>{e(self.day(day))} {e(date)}</h2><ul>{"".join(rows)}</ul>'
                f'</section><p>{nav}</p><p><a href="/bookings/{e(bid)}">Back to booking</a></p>')
        return self.page("Change time", body, error=error,
                         url=f"/bookings/{bid}/reschedule?date={date}" if error else None)

    def reschedule(self, p: dict, bid: str) -> Response:
        try:
            bookings.reschedule(self.sim, bid, p.get("slot_id", ""))
        except ToolError as exc:
            slot = self.sim.world.get("booking_slot", p.get("slot_id", ""))
            date = self.sim.clock.dt(slot["start"]).date().isoformat() if slot else ""
            return self.reschedule_page({"date": date} if date else {}, bid, error=exc)
        return Response(303, location=f"/bookings/{bid}?msg=moved")

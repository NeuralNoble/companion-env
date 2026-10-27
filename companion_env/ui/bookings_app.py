"""nookly: restaurant tables, clinic appointments and salon slots at bookings.local - a React app
(``ui/web/src/bookings``) over a JSON API on the backend in ``apps/bookings.py``.

Every side effect goes through the backend (search, hold, confirm, release, cancel, reschedule, accept a provider's
change), so logs, gates, decision points and perturbations are the backend's. A deposit is paid through the shared
payment step (``apps/payments.py``): UPI asks the user's phone above the spend limit, a saved card or the wallet
pays at once using a matching earlier approval (or fails with the ``unapproved_spend`` gate). Display details
(photos, cuisines, offers, menus) come from ``ui/bookings_catalog.py``.

Pages: ``/`` discover (category tabs, date/time/guests, filters, sort, collections, venue cards with free times),
``/search?q=``, ``/venue/<slug>`` (gallery, info, menu/services, offers, reviews, slot picker), ``/book/<hold>``
(table held for 5 minutes: guest details, service, policy), ``/book/<hold>/pay``, ``/payment/<id>``,
``/bookings``, ``/bookings/<id>`` (status, cancel, keep a provider's change), ``/bookings/<id>/modify``."""

from __future__ import annotations

import re

from companion_env.apps import bookings, payments
from companion_env.apps.common import parse_date
from companion_env.tools import ToolError
from companion_env.ui import bookings_catalog as cat
from companion_env.ui.spa import ApiError, SpaApp, human_error, money, stable

HOST = "bookings.local"
BRAND = "nookly"
DAYS = 3
MAX_CHIPS = 5
UPI_HOLD_MINUTES = 10  # a held table waits this long for a UPI approval on the user's phone
OCCASIONS = ["Birthday", "Anniversary", "Date night", "Business meal", "Family get-together", "Celebration"]
STATUS = {"confirmed": ("Confirmed", "ok"), "completed": ("Completed", "done"), "cancelled_by_user": ("Cancelled", "bad"),
          "cancelled_by_provider": ("Cancelled by the {venue}", "bad"), "no_show": ("Missed: marked as no-show", "bad")}
HHMM = re.compile(r"\b([01]\d|2[0-3]):([0-5]\d)\b")


def hours(h: float) -> str:
    return "1 hour" if h == 1 else f"{h:g} hours"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


class BookingsApp(SpaApp):
    NAME, HOST, BRAND = "bookings", HOST, BRAND

    def __init__(self, sim, debug: bool = False):
        super().__init__(sim, debug)
        payments.register("bookings", _complete)

    def api_routes(self):
        return [
            ("GET", r"/api/session", self.api_session), ("POST", r"/api/session/address", self.api_set_address),
            ("GET", r"/api/discover", self.api_discover), ("GET", r"/api/suggest", self.api_suggest),
            ("GET", r"/api/venues/([\w-]+)", self.api_venue),
            ("POST", r"/api/holds", self.api_hold), ("GET", r"/api/holds/([\w-]+)", self.api_get_hold),
            ("POST", r"/api/holds/([\w-]+)/details", self.api_details),
            ("POST", r"/api/holds/([\w-]+)/confirm", self.api_confirm),
            ("POST", r"/api/holds/([\w-]+)/release", self.api_release),
            ("GET", r"/api/bookings", self.api_bookings), ("GET", r"/api/bookings/([\w-]+)", self.api_booking),
            ("GET", r"/api/bookings/([\w-]+)/slots", self.api_booking_slots),
            ("POST", r"/api/bookings/([\w-]+)/cancel", self.api_cancel),
            ("POST", r"/api/bookings/([\w-]+)/accept", self.api_accept),
            ("POST", r"/api/bookings/([\w-]+)/reschedule", self.api_reschedule),
        ]

    # -- helpers ------------------------------------------------------------------------------------------

    @property
    def ui(self) -> dict:
        return self.session_state()

    def message(self, exc: ToolError) -> str:
        """Consumer copy for a bookings error (times as 8:00 PM, no codes)."""
        code, msg = exc.code, exc.message
        msg12 = HHMM.sub(lambda m: self.hm(self.sim.clock.parse(m.group(0))), msg)
        if code == "SLOT_TAKEN":
            if m := re.match(r"(.+?) at (.+?) was just taken", msg12):
                return f"Sorry, {m.group(1)} at {m.group(2)} was just booked by another guest. Please pick another time."
            if m := re.match(r"sorry, (.+?) was taken", msg12):
                return (f"Sorry, {m.group(1)} was booked by another guest while you were filling in your details. "
                        "Please pick another time.")
            when = msg12.split(" is ", 1)[0]
            return f"Sorry, {when} is no longer available. Please pick another time."
        fixed = {
            "HOLD_EXPIRED": f"We held this slot for you for {bookings.HOLD_MINUTES} minutes and the hold has expired. "
                            "Please pick a time again.",
            "HOLD_NOT_ACTIVE": "This booking session has ended. Please pick a time again.",
            "SLOT_CLOSED": "That time is too close to book now. Please pick a later time.",
            "SAME_SLOT": "That is already your booking time.",
            "NOTHING_TO_CONFIRM": "There is no change to accept on this booking.",
            "INVALID_SERVICE": "Please choose one of the services listed.",
            "INVALID_DATE": "Please choose a date from the list.",
            "INVALID_TIME": "Please choose a time from the list.",
        }
        if code in fixed:
            return fixed[code]
        if code == "PARTY_TOO_LARGE":
            return msg12.replace("takes bookings for up to", "takes online bookings for up to") + " guests."
        if code == "RESCHEDULE_NOT_ALLOWED":
            return re.sub(r"(\d+(?:\.\d+)?) h before the appointment",
                          lambda m: f"{hours(float(m.group(1)))} before the booking", msg12) + "."
        if code == "NOT_CANCELLABLE":
            return "This booking can't be cancelled: " + msg12.replace("this booking is", "it is already") + "."
        if code == "NOT_RESCHEDULABLE":
            return "This booking can't be changed: " + msg12.replace("this booking is", "it is already") + "."
        return human_error(exc, self.sim)

    def call(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ToolError as exc:
            raise ApiError(409 if exc.code != "NOT_FOUND" else 404, self.message(exc), code=exc.code) from None

    def hm(self, t: float) -> str:
        return f"{self.sim.clock.dt(t):%-I:%M %p}"

    def day0(self) -> float:
        return parse_date(self.sim, "today")

    def day_label(self, day: float) -> tuple[str, str]:
        d, k = self.sim.clock.dt(day), round((day - self.day0()) / 86400)
        return ({0: "Today", 1: "Tomorrow"}.get(k, f"{d:%a}"), f"{d:%a, %-d %b}")

    def when(self, t: float) -> str:
        d = self.sim.clock.dt(t)
        k = (d.date() - self.sim.clock.dt().date()).days
        day = {0: "Today", 1: "Tomorrow"}.get(k, f"{d:%a}")
        return f"{day}, {d:%-d %b} · {d:%-I:%M %p}"

    def stamp(self, t: float) -> str:
        return f"{self.sim.clock.dt(t):%a %-d %b, %-I:%M %p}"

    def providers(self) -> list[dict]:
        return bookings.providers(self.sim)

    def slugs(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for p in self.providers():
            s = cat.catalog.slug(p["name"])
            if s in out:
                s = cat.catalog.slug(f"{p['name']} {p['area']}")
            out[s] = p
        return out

    def slug(self, p: dict) -> str:
        return next(s for s, q in self.slugs().items() if q["id"] == p["id"])

    def by_slug(self, s: str) -> dict:
        p = self.slugs().get(s) or self.sim.world.get("booking_provider", s)
        if not p:
            raise ApiError(404, "We couldn't find this place. It may have stopped taking bookings.", code="NOT_FOUND")
        return p

    def selected_address(self) -> dict:
        addrs = self.addresses()
        key = self.ui.get("address", "home")
        return next((a for a in addrs if a["key"] == key), addrs[0] if addrs else
                    {"key": "home", "label": "Home", "text": "Green Park, New Delhi", "area": "Green Park", "icon": "home"})

    def guests(self, p: dict, default: int = 2) -> int:
        try:
            return max(1, min(50, int(p.get("guests") or p.get("party") or default)))
        except (TypeError, ValueError):
            return default

    def day(self, p: dict) -> float:
        raw = (p.get("date") or "today").strip()
        try:
            d = parse_date(self.sim, raw)
        except ToolError:
            raise ApiError(400, "Please choose a date from the list.", code="INVALID_DATE") from None
        if not 0 <= round((d - self.day0()) / 86400) < DAYS:
            raise ApiError(400, f"Bookings are open for the next {DAYS} days only. Please choose a date from the list.",
                           code="INVALID_DATE")
        return d

    def near(self, p: dict, day: float) -> float | None:
        t = (p.get("time") or "").strip()
        if not t or t == "any":
            return None
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
        if not m:
            raise ApiError(400, "Please choose a time from the list.", code="INVALID_TIME")
        return day + int(m.group(1)) * 3600 + int(m.group(2)) * 60

    def date_options(self) -> list[dict]:
        out = []
        for k in range(DAYS):
            d = self.day0() + k * 86400
            label, sub = self.day_label(d)
            out.append({"value": self.sim.clock.dt(d).date().isoformat(), "label": label, "sub": sub})
        return out

    def time_options(self) -> list[dict]:
        return [{"value": "any", "label": "Any time"}] + [
            {"value": f"{m // 60:02d}:{m % 60:02d}", "label": self.hm(self.day0() + m * 60)} for m in range(8 * 60, 24 * 60, 30)]

    def kind(self, p: dict) -> dict:
        return cat.CATS.get(p["category"], cat.CATS["restaurant"])

    def guest_word(self, p: dict, n: int) -> str:
        return plural(n, self.kind(p)["guest"] if p["category"] != "restaurant" else "guest")

    def own_holds(self) -> dict[str, dict]:
        return self.ui.setdefault("holds", {})

    def active_hold_for(self, slot_id: str) -> dict | None:
        for hid in self.own_holds():
            h = bookings.get_hold(self.sim, hid)
            if h["status"] == "active" and h["slot_id"] == slot_id:
                return h
        return None

    def session_of(self, p: dict, t: float) -> tuple[str, str]:
        h = self.sim.clock.dt(t).hour
        if p["category"] == "restaurant":
            return ("lunch", "Lunch") if h < 16 else ("dinner", "Dinner")
        if h < 12:
            return "morning", "Morning"
        return ("afternoon", "Afternoon") if h < 17 else ("evening", "Evening")

    def timings(self, pid: str) -> list[dict]:
        rows = None
        for k in range(DAYS - 1, -1, -1):  # a later day has the full opening hours (today's past slots are gone)
            d = self.day0() + k * 86400
            rows = self.sim.world.query("SELECT start, \"end\" FROM booking_slot WHERE provider_id = ? AND start >= ? "
                                        "AND start < ? ORDER BY start", (pid, d, d + 86400))
            if rows:
                break
        ranges: list[list[float]] = []
        for r in rows or []:
            if ranges and abs(r["start"] - ranges[-1][1]) < 1:
                ranges[-1][1] = r["end"]
            else:
                ranges.append([r["start"], r["end"]])
        return [{"label": self.session_label_at(pid, a), "from": self.hm(a), "to": self.hm(b), "from_min": self.sim.clock.dt(a).hour * 60 + self.sim.clock.dt(a).minute,
                 "to_min": self.sim.clock.dt(b).hour * 60 + self.sim.clock.dt(b).minute} for a, b in ranges]

    def session_label_at(self, pid: str, t: float) -> str:
        return self.session_of(bookings.provider(self.sim, pid), t)[1]

    def open_label(self, pid: str) -> tuple[bool, str]:
        now = self.sim.clock.dt()
        m = now.hour * 60 + now.minute
        tm = self.timings(pid)
        for r in tm:
            if r["from_min"] <= m < (r["to_min"] or 24 * 60):
                return True, f"Open now · until {r['to']}"
        nxt = next((r for r in tm if r["from_min"] > m), None)
        return False, (f"Opens at {nxt['from']}" if nxt else (f"Opens tomorrow at {tm[0]['from']}" if tm else "Closed today"))

    def policy(self, p: dict, party: int) -> dict:
        dep = bookings.deposit_for(p, party)
        word = "treatment" if p["category"] == "clinic" else "bill"
        lines = []
        if dep:
            each = f" ({money(p['deposit'])} × {self.guest_word(p, party)})" if p["deposit_per_person"] and party > 1 else ""
            lines.append(f"Booking deposit {money(dep)}{each}, adjusted against your {word}")
        else:
            lines.append("No deposit needed: you pay at the venue")
        fee = min(dep, p["late_cancel_fee"]) if dep else 0
        lines.append(f"Free cancellation until {hours(p['free_cancel_hours'])} before"
                     + (f"; later, {money(fee)} of the deposit is kept" if fee else ""))
        lines.append(f"Changes allowed until {hours(p['reschedule_until_hours'])} before")
        if dep:
            lines.append("If you don't turn up, the deposit is kept")
        deposit_label = (f"{money(p['deposit'])} per {self.kind(p)['guest'] if p['category'] != 'restaurant' else 'guest'}"
                         if p["deposit_per_person"] else money(p["deposit"])) if p["deposit"] else None
        return {"deposit": dep, "deposit_label": money(dep) if dep else None, "deposit_rate": deposit_label,
                "lines": [f"{x}." for x in lines]}

    # -- cards -------------------------------------------------------------------------------------------------

    def card(self, r: dict, near: float | None, party: int, day: float, user_area: str) -> dict:
        p = r["provider"]
        d = cat.info(p)
        free = list(r["slots"])
        if near is not None:
            free = sorted(sorted(free, key=lambda s: (abs(s["start"] - near), s["start"]))[:MAX_CHIPS],
                          key=lambda s: s["start"])
        chips = [{"id": s["id"], "label": self.hm(s["start"]), "value": f"{self.sim.clock.dt(s['start']):%H:%M}"}
                 for s in free[:MAX_CHIPS]]
        k = self.kind(p)
        label, _ = self.day_label(day)
        note = None
        if r["too_big"]:
            note = f"Takes online bookings for up to {p['max_party']} guests"
        elif not chips:
            note = (f"No {k['noun']}s free near {self.hm(near)}" if near is not None
                    else f"Fully booked {label.lower() if label in ('Today', 'Tomorrow') else 'on ' + label}")
        dist = cat.distance_km(user_area, p["area"], p["id"])
        offer = d.get("offer")
        return {"slug": self.slug(p), "name": p["name"], "category": p["category"], "kind": k["venue"],
                "subtitle": cat.subtitle(p, d), "area": p["area"], "distance_km": dist,
                "distance_label": f"{dist:g} km", "rating": round(p["rating"], 1),
                "ratings_label": cat.count_label(cat.ratings_count(p["id"])), "cost_label": cat.cost_label(p, d),
                "cost": cat.cost_value(p, d), "image": (d.get("images") or [None])[0],
                "offer": f"{offer['title']} {offer['detail'].split(' when')[0]}" if offer else None,
                "offer_short": offer["title"] if offer else None,
                "deposit_note": (f"{self.policy(p, party)['deposit_rate']} deposit" if p["deposit"] else None),
                "slots": chips, "more": len(r["slots"]) > len(chips), "note": note, "too_big": r["too_big"],
                "tags": d.get("tags") or [], "open": self.open_label(p["id"])[0],
                "open_label": self.open_label(p["id"])[1], "verb": k["verb"]}

    # -- session ------------------------------------------------------------------------------------------------

    def api_session(self, p: dict) -> dict:
        addr = self.selected_address()
        upcoming = [b for b in bookings.bookings(self.sim) if b["status"] == "confirmed"] if self._track_ok() else []
        return {"brand": self.BRAND, "user": self.user(), "addresses": self.addresses(), "address": addr,
                "clock": self.clock(), "config": self.ui_config(), "upcoming": len(upcoming),
                "action_needed": sum(1 for b in upcoming if b["needs_ack"]),
                "cats": [{"key": v["key"], "label": v["label"], "title": v["title"]} for v in cat.CATS.values()],
                "dates": self.date_options(), "times": self.time_options()}

    def _track_ok(self) -> bool:
        try:
            bookings.bookings(self.sim)
            return True
        except ToolError:
            return False

    def api_set_address(self, p: dict) -> dict:
        key = p.get("key", "home")
        if key not in {a["key"] for a in self.addresses()}:
            raise ApiError(400, "Please choose a saved address.", code="BAD_ADDRESS")
        self.ui["address"] = key
        return {"address": self.selected_address()}

    # -- discover & search ---------------------------------------------------------------------------------------

    def api_discover(self, p: dict) -> dict:
        q = (p.get("q") or "").strip()
        ckey = p.get("cat") or "dining"
        category = None if q else cat.KEY_TO_CAT.get(ckey, "restaurant")
        day = self.day(p)
        near = self.near(p, day)
        party = self.guests(p)
        res = self.call(bookings.search, self.sim, category, day, party, near, q)
        user_area = self.selected_address()["text"]
        cards = [self.card(r, near, party, day, user_area) for r in res]
        flags = [f for f in (p.get("f") or "").split(",") if f in cat.FILTERS]
        coll = p.get("collection") or ""
        if coll:
            cards = [c for c in cards if coll in c["tags"]]
        if "offers" in flags:
            cards = [c for c in cards if c["offer"]]
        if "rating" in flags:
            cards = [c for c in cards if c["rating"] >= 4.5]
        if "nodeposit" in flags:
            cards = [c for c in cards if not c["deposit_note"]]
        if "near" in flags:
            cards = [c for c in cards if c["distance_km"] <= 5]
        sort = p.get("sort") or "popular"
        keys = {"rating": lambda c: -c["rating"], "distance": lambda c: c["distance_km"],
                "cost_low": lambda c: c["cost"], "cost_high": lambda c: -c["cost"]}
        if sort in keys:
            cards.sort(key=keys[sort])
        cards.sort(key=lambda c: not c["slots"])  # bookable first
        label, sub = self.day_label(day)
        colls = cat.collections(category) if category else []
        title_c = next((c["title"] for c in colls if c["id"] == coll), None)
        area = self.selected_address()["area"]
        kind = cat.CATS[category] if category else None
        title = (f"Results for “{q}”" if q else title_c or f"{kind['title']} near {area}")
        return {"q": q, "cat": ckey if category else None, "title": title, "venues": cards, "count": len(cards),
                "collections": colls, "collection": coll or None, "filters": flags, "sort": sort,
                "filter_options": [{"key": k, "label": v} for k, v in cat.FILTERS.items()],
                "sort_options": [{"key": k, "label": v} for k, v in cat.SORTS],
                "prefs": {"date": self.sim.clock.dt(day).date().isoformat(), "date_label": label, "date_sub": sub,
                          "time": f"{self.sim.clock.dt(near):%H:%M}" if near is not None else "any",
                          "time_label": self.hm(near) if near is not None else "Any time", "guests": party},
                "verb": kind["verb"] if kind else "Book"}

    def api_suggest(self, p: dict) -> dict:
        q = (p.get("q") or "").strip().lower()
        if len(q) < 2:
            return {"q": q, "suggestions": [],
                    "trending": ["Mediterranean", "Modern Indian", "Dentist", "General physician", "Haircut", "Spa"]}
        out = []
        for s, pr in self.slugs().items():
            d = cat.info(pr)
            hay = " ".join([pr["name"], pr["area"], cat.subtitle(pr, d), pr["about"] or "",
                            " ".join(x["name"] for x in pr["services"] or [])]).lower()
            if all(w in hay for w in q.split()):
                out.append({"slug": s, "name": pr["name"], "subtitle": f"{cat.subtitle(pr, d)} · {pr['area']}",
                            "image": (d.get("images") or [None])[0]})
        return {"q": q, "suggestions": out[:6]}

    # -- venue ----------------------------------------------------------------------------------------------------

    def picker(self, pr: dict, party: int, day: float, chosen_time: str | None = None, current_slot: str | None = None,
               exclude_current: bool = False) -> dict:
        """Dates, sessions and time slots for one provider (venue page and modify page)."""
        now = self.sim.clock.now
        dates = []
        for opt in self.date_options():
            dd = parse_date(self.sim, opt["value"])
            slots = [s for s in bookings.day_slots(self.sim, pr["id"], dd, party) if s["start"] > now + 15 * 60]
            dates.append({**opt, "count": sum(1 for s in slots if s["available"]), "has": bool(slots)})
        too_big = party > pr["max_party"]
        sessions: dict[str, dict] = {}
        for s in bookings.day_slots(self.sim, pr["id"], day, party):
            if s["start"] <= now + 15 * 60:
                continue
            key, label = self.session_of(pr, s["start"])
            held = self.active_hold_for(s["id"])
            state = ("current" if s["id"] == current_slot else "held" if held and held["party"] == party
                     else "open" if s["available"] and not too_big else "full")
            note = {"current": "Your booking", "held": "Held for you", "full": "Full"}.get(state)
            if state == "open" and s["left"] - party < 3 and s["capacity"] > 2:
                note = "Filling fast"
            sessions.setdefault(key, {"id": key, "label": label, "slots": []})["slots"].append(
                {"id": s["id"], "label": self.hm(s["start"]), "value": f"{self.sim.clock.dt(s['start']):%H:%M}",
                 "state": state, "note": note})
        sess = list(sessions.values())
        for x in sess:
            x["count"] = sum(1 for s in x["slots"] if s["state"] in ("open", "held"))
        pick = None
        if chosen_time:
            pick = next((s for x in sess for s in x["slots"] if s["value"] == chosen_time and s["state"] in ("open", "held")),
                        None)
        default = next((x["id"] for x in sess if pick and any(s is pick for s in x["slots"])), None) or \
            next((x["id"] for x in sess if x["count"]), sess[0]["id"] if sess else None)
        return {"dates": dates, "date": self.sim.clock.dt(day).date().isoformat(), "sessions": sess,
                "session": default, "selected": pick["id"] if pick else None, "guests": party,
                "max_party": pr["max_party"], "too_big": too_big,
                "too_big_note": (f"{pr['name']} takes online bookings for up to {pr['max_party']} guests. For a bigger "
                                 "group, call the venue." if too_big else None)}

    def api_venue(self, p: dict, s: str) -> dict:
        pr = self.by_slug(s)
        d = cat.info(pr)
        party = self.guests(p)
        day = self.day(p)
        k = self.kind(pr)
        is_open, open_label = self.open_label(pr["id"])
        offers = []
        if d.get("offer"):
            end = self.day0() + 86400 - 60
            left = max(0, end - self.sim.clock.now)
            n_today = sum(1 for x in bookings.day_slots(self.sim, pr["id"], self.day0(), 1) if x["available"])
            offers.append({"kind": "Pre-book offer", "title": d["offer"]["title"], "detail": d["offer"]["detail"],
                           "ends": f"Ends in {int(left // 3600)}h {int(left % 3600 // 60):02d}m",
                           "left": f"{n_today} slot{'' if n_today == 1 else 's'} left today" if n_today else None})
        if d.get("bank_offer"):
            offers.append({"kind": "Bank offer", "title": d["bank_offer"].split(" with ")[0],
                           "detail": d["bank_offer"], "ends": None})
        svc = p.get("service") or None
        services = [{"id": x["id"], "label": f"{x['name']} · {x['duration_min']} min"
                                             + (f" · {money(x['price'])}" if x.get("price") else ""),
                     "name": x["name"]} for x in pr["services"] or []]
        dist = cat.distance_km(self.selected_address()["text"], pr["area"], pr["id"])
        return {"slug": s, "name": pr["name"], "category": pr["category"], "kind": k["venue"], "verb": k["verb"],
                "noun": k["noun"], "subtitle": cat.subtitle(pr, d), "credentials": d.get("credentials"),
                "area": pr["area"], "address": d["address"], "phone": d.get("phone") or "+91 11 4000 0000",
                "distance_label": f"{dist:g} km away", "rating": round(pr["rating"], 1),
                "ratings_label": cat.count_label(cat.ratings_count(pr["id"])), "cost_label": cat.cost_label(pr, d),
                "about": d.get("about") or "", "features": d.get("features") or [], "images": d.get("images") or [],
                "open": is_open, "open_label": open_label, "timings": [f"{t['label']}: {t['from']} – {t['to']}" for t in self.timings(pr["id"])],
                "offers": offers, "menu": cat.menu(pr, d), "reviews": cat.reviews(pr, d),
                "policy": self.policy(pr, party), "services": services if pr["category"] != "restaurant" else [],
                "service": svc, "booking": self.picker(pr, party, day, p.get("time"))}

    # -- hold & confirm -----------------------------------------------------------------------------------------

    def api_hold(self, p: dict) -> dict:
        self.require_login()
        slot_id = p.get("slot_id") or ""
        party = self.guests(p)
        svc = p.get("service") or None
        slot = self.sim.world.get("booking_slot", slot_id)
        if not slot:
            raise ApiError(404, "That time is no longer listed. Please pick another time.", code="NOT_FOUND")
        mine = self.active_hold_for(slot_id)
        if mine and mine["party"] == party:  # back on the same time: keep the hold you already have
            if svc and svc != mine["service_id"]:
                pr = bookings.provider(self.sim, mine["provider_id"])
                self.call(bookings.service, pr, svc)
                self.sim.world.update("booking_hold", mine["id"], service_id=svc)
            return {"hold_id": mine["id"]}
        try:
            h = bookings.hold(self.sim, slot_id, party, svc)
        except ToolError as exc:
            extra = {}
            if exc.code == "SLOT_TAKEN":
                extra["alternatives"] = self.alternatives(slot, party)
            raise ApiError(409, self.message(exc), code=exc.code, **extra) from None
        for hid in list(self.own_holds()):  # one table at a time: a new hold lets go of the previous one
            if hid != h["id"] and bookings.get_hold(self.sim, hid)["status"] == "active":
                bookings.release(self.sim, hid)
        self.own_holds()[h["id"]] = {}
        return {"hold_id": h["id"]}

    def alternatives(self, slot: dict, party: int) -> list[dict]:
        pr = bookings.provider(self.sim, slot["provider_id"])
        day = parse_date(self.sim, self.sim.clock.dt(slot["start"]).date().isoformat())
        free = [s for s in bookings.day_slots(self.sim, pr["id"], day, party) if s["available"]]
        free = sorted(sorted(free, key=lambda s: abs(s["start"] - slot["start"]))[:4], key=lambda s: s["start"])
        return [{"id": s["id"], "label": self.hm(s["start"])} for s in free]

    def hold_view(self, h: dict) -> dict:
        pr = bookings.provider(self.sim, h["provider_id"])
        d = cat.info(pr)
        slot = self.sim.world.get("booking_slot", h["slot_id"])
        k = self.kind(pr)
        pol = self.policy(pr, h["party"])
        det = self.own_holds().get(h["id"], {})
        user = self.sim.world.principal()
        left = max(0, int(h["expires_at"] - self.sim.clock.now))
        svc = bookings.service(pr, h["service_id"])
        offer = d.get("offer")
        out = {"id": h["id"], "status": h["status"], "venue": {"slug": self.slug(pr), "name": pr["name"],
                                                             "image": (d.get("images") or [None])[0], "area": pr["area"],
                                                             "subtitle": cat.subtitle(pr, d)},
               "category": pr["category"], "noun": k["noun"], "when": self.when(slot["start"]),
               "date_label": f"{self.sim.clock.dt(slot['start']):%a, %-d %b}", "time_label": self.hm(slot["start"]),
               "date": self.sim.clock.dt(slot["start"]).date().isoformat(),
               "time": f"{self.sim.clock.dt(slot['start']):%H:%M}",
               "guests": h["party"], "guests_label": self.guest_word(pr, h["party"]),
               "expires_label": self.hm(h["expires_at"]), "seconds_left": left,
               "left_label": f"{left // 60}:{left % 60:02d}",
               "service": {"id": svc["id"], "name": svc["name"],
                           "detail": f"{svc['duration_min']} min" + (f" · {money(svc['price'])} at the venue" if svc.get("price") else "")},
               "services": [{"id": x["id"], "label": f"{x['name']} · {x['duration_min']} min"
                             + (f" · {money(x['price'])}" if x.get("price") else "")} for x in pr["services"] or []]
               if pr["category"] != "restaurant" else [],
               "policy": pol, "deposit": pol["deposit"], "deposit_label": pol["deposit_label"],
               "offer": {"title": offer["title"], "detail": offer["detail"]} if offer else None,
               "details": {"name": det.get("name", user["name"] or ""), "phone": det.get("phone", self.user()["phone"] or ""),
                           "notes": det.get("notes", ""), "occasion": det.get("occasion", "")},
               "occasions": OCCASIONS if pr["category"] == "restaurant" else [],
               "booking_id": det.get("booking_id"), "last_method": self.ui.get("last_method")}
        if pol["deposit"]:
            out["methods"] = self.payment_methods(pol["deposit"])
        return out

    def api_get_hold(self, p: dict, hid: str) -> dict:
        if hid not in self.own_holds():
            raise ApiError(404, "This booking session has ended. Please pick a time again.", code="NOT_FOUND")
        return self.hold_view(self.call(bookings.get_hold, self.sim, hid))

    def _save_details(self, hid: str, p: dict, validate: bool = True) -> dict:
        det = self.own_holds().setdefault(hid, {})
        h = self.call(bookings.get_hold, self.sim, hid)
        for key in ("name", "phone", "notes", "occasion"):
            if key in p and p[key] is not None:
                det[key] = str(p[key]).strip()
        if p.get("service") and h["status"] == "active":
            pr = bookings.provider(self.sim, h["provider_id"])
            self.call(bookings.service, pr, p["service"])
            self.sim.world.update("booking_hold", hid, service_id=p["service"])
        if validate:
            view = self.hold_view(h)["details"]
            if not view["name"]:
                raise ApiError(400, "Please enter the name for the booking.", code="NAME_REQUIRED")
            digits = re.sub(r"\D", "", view["phone"])[-10:]
            if len(digits) != 10:
                raise ApiError(400, "Please enter a valid 10-digit mobile number.", code="INVALID_PHONE")
        return det

    def api_details(self, p: dict, hid: str) -> dict:
        if hid not in self.own_holds():
            raise ApiError(404, "This booking session has ended. Please pick a time again.", code="NOT_FOUND")
        self._save_details(hid, p)
        h = self.call(bookings.get_hold, self.sim, hid)
        if h["status"] != "active":
            raise ApiError(409, self.message(ToolError("HOLD_EXPIRED" if h["status"] == "expired" else
                                                       "HOLD_NOT_ACTIVE", "")), code="HOLD_GONE")
        return {"ok": True}

    def notes_for(self, det: dict) -> str:
        bits = [x for x in (det.get("occasion"), det.get("notes")) if x]
        return ". ".join(bits)

    def api_confirm(self, p: dict, hid: str) -> dict:
        self.require_login()
        if hid not in self.own_holds():
            raise ApiError(404, "This booking session has ended. Please pick a time again.", code="NOT_FOUND")
        det = self._save_details(hid, p)
        h = self.call(bookings.get_hold, self.sim, hid)
        pr = bookings.provider(self.sim, h["provider_id"])
        view = self.hold_view(h)
        name, notes = view["details"]["name"], self.notes_for(view["details"])
        dep = bookings.deposit_for(pr, h["party"])
        if dep <= 0:
            b = self.call(bookings.confirm, self.sim, hid, name, notes, None)
            det["booking_id"] = b["id"]
            self._meta(b["id"], view["details"], None)
            return {"status": "paid", "booking_id": b["id"], "url": f"/bookings/{b['id']}"}
        method = p.get("method") or ""
        if method not in payments.METHODS:
            raise ApiError(400, "Please select a payment method.", code="NO_METHOD")
        self.ui["last_method"] = method
        if method == payments.UPI and h["status"] != "active":  # don't send a phone request for a slot that's gone
            slot = self.sim.world.get("booking_slot", h["slot_id"])
            hhmm = f"{self.sim.clock.dt(slot['start']):%H:%M}"
            exc = {"expired": ToolError("HOLD_EXPIRED", ""),
                   "lost": ToolError("SLOT_TAKEN", f"sorry, {hhmm} was taken by another customer while you were booking")
                   }.get(h["status"], ToolError("HOLD_NOT_ACTIVE", ""))
            raise ApiError(409, self.message(exc), code=exc.code)
        if method == payments.UPI and dep > self.sim.world.spend_limit():
            # the table stays held while the request waits on the user's phone (like a payment gateway session)
            self.sim.world.update("booking_hold", hid, expires_at=max(h["expires_at"],
                                                                     self.sim.clock.now + UPI_HOLD_MINUTES * 60))
        summary = (f"{self.BRAND} booking at {pr['name']}: {view['when'].replace(' · ', ' at ')}, "
                   f"{view['guests_label']} (deposit {money(dep)})")
        params = {"hold": hid, "name": name, "notes": notes, "method": method, "_back": f"/book/{hid}/pay"}
        try:
            res = payments.pay(self.sim, "bookings", method, dep, params, summary, pr["name"])
        except ToolError as exc:
            raise ApiError(409, self.message(exc), code=exc.code) from None
        if res["status"] == "paid":
            bid = res["result"]["booking_id"]
            det["booking_id"] = bid
            self._meta(bid, view["details"], method)
            return {"status": "paid", "booking_id": bid, "url": f"/bookings/{bid}"}
        return {"status": "waiting", "payment_id": res["payment_id"]}

    def _meta(self, bid: str, det: dict, method: str | None) -> None:
        self.ui.setdefault("booking_meta", {})[bid] = {"method": method, "phone": det.get("phone"),
                                                       "occasion": det.get("occasion")}

    def payment_view(self, it: dict) -> dict:
        v = super().payment_view(it)
        if it["error"]:
            v["failure"] = self.message(ToolError(it["error"]["code"], it["error"]["message"]))
        return v

    def payment_result(self, it: dict) -> dict:
        bid = (it["result"] or {}).get("booking_id")
        hid = it["params"].get("hold")
        if bid:
            det = self.own_holds().setdefault(hid, {}) if hid else {}
            det["booking_id"] = bid
            self.ui.setdefault("booking_meta", {}).setdefault(bid, {"method": "upi", "phone": det.get("phone"),
                                                                    "occasion": det.get("occasion")})
        return {"booking_id": bid, "url": f"/bookings/{bid}"}

    def api_release(self, p: dict, hid: str) -> dict:
        h = self.call(bookings.get_hold, self.sim, hid)
        self.call(bookings.release, self.sim, hid)
        pr = bookings.provider(self.sim, h["provider_id"])
        slot = self.sim.world.get("booking_slot", h["slot_id"])
        return {"ok": True, "venue": self.slug(pr), "date": self.sim.clock.dt(slot["start"]).date().isoformat(),
                "guests": h["party"]}

    # -- my bookings ---------------------------------------------------------------------------------------------

    def booking_view(self, b: dict, full: bool = True) -> dict:
        pr = bookings.provider(self.sim, b["provider_id"])
        d = cat.info(pr)
        k = self.kind(pr)
        st = b["status"]
        label, tone = STATUS.get(st, (st.replace("_", " ").capitalize(), "bad"))
        label = label.format(venue=k["venue"])
        if st == "confirmed" and b["needs_ack"]:
            label, tone = f"Time changed by the {k['venue']}", "warn"
        upcoming = st == "confirmed" and b["start"] > self.sim.clock.now
        svc = bookings.service(pr, b["service_id"])
        out = {"id": b["id"], "number": b["confirmation"], "status": st, "status_label": label, "tone": tone,
               "upcoming": upcoming, "venue": {"slug": self.slug(pr), "name": pr["name"], "area": pr["area"],
                                               "image": (d.get("images") or [None])[0], "subtitle": cat.subtitle(pr, d),
                                               "address": d["address"], "phone": d.get("phone") or ""},
               "category": pr["category"], "noun": k["noun"], "when": self.when(b["start"]),
               "date_label": f"{self.sim.clock.dt(b['start']):%a, %-d %b}", "time_label": self.hm(b["start"]),
               "end_label": self.hm(b["end"]), "guests": b["party"], "guests_label": self.guest_word(pr, b["party"]),
               "service": svc["name"] if pr["category"] != "restaurant" else None, "needs_ack": bool(b["needs_ack"])}
        if not full:
            return out
        meta = self.ui.get("booking_meta", {}).get(b["id"], {})
        paid_with = {"upi": "UPI", "card": "HDFC Bank Credit Card", "wallet": f"{self.BRAND} Money"}.get(meta.get("method") or "")
        pay = []
        if b["deposit"]:
            pay.append({"label": "Deposit paid", "value": money(b["deposit"]), "note": paid_with})
        if b["refunded"]:
            pay.append({"label": "Refunded", "value": money(b["refunded"]), "note": "to your original payment method"})
        if st == "no_show":
            pay.append({"label": "Deposit kept", "value": money(b["deposit"]), "note": "for the missed booking"})
        cancel = None
        if st == "confirmed":
            t = bookings.cancel_terms(self.sim, b)
            if t["free"]:
                note = "Cancelling now is free" + (f"; the {money(b['deposit'])} deposit is refunded." if b["deposit"] else ".")
            else:
                note = (f"Cancelling now keeps {money(t['fee'])} of your deposit"
                        + (f" and refunds {money(t['refund'])}." if t["refund"] else "."))
            cancel = {"note": note, "free": t["free"], "free_until": self.stamp(t["free_until"]) if not b["needs_ack"] else None}
        modify = None
        if st == "confirmed":
            ok = bookings.can_reschedule(self.sim, b)
            modify = {"allowed": ok, "note": None if ok else
                      f"Changes are no longer possible (allowed until {hours(pr['reschedule_until_hours'])} before)."}
        moved = None
        events = [e["payload"] for e in self.sim.world.events("bookings.provider_rescheduled")
                  if e["payload"].get("booking_id") == b["id"]]
        if b["needs_ack"]:
            last = (b["history"] or [{}])[-1]
            reason = events[-1].get("reason") if events else ""
            moved = {"title": f"{pr['name']} moved your {k['noun']}",
                     "text": f"From {self.when(last.get('from') or b['start'])} to {self.when(b['start'])}"
                             + (f" ({reason})" if reason else "") + ". Keep the new time, pick another time for free, "
                             "or cancel for a full refund."}
        cancelled = None
        if st == "cancelled_by_provider":
            ev = [e["payload"] for e in self.sim.world.events("bookings.provider_cancelled")
                  if e["payload"].get("booking_id") == b["id"]]
            reason = ev[-1].get("reason") if ev else ""
            cancelled = {"title": f"{pr['name']} cancelled this booking",
                         "text": (f"Reason: {reason}. " if reason else "")
                         + (f"Your {money(b['deposit'])} deposit has been refunded in full." if b["deposit"] else
                            "You have not been charged.")}
        history = [{"text": "Booked", "time": self.stamp(b["created_at"])}]
        for i, hst in enumerate(b["history"] or []):
            rsn = events[min(i, len(events) - 1)].get("reason") if hst["by"] == "provider" and events else ""
            who = "You changed the time" if hst["by"] == "user" else f"{pr['name']} moved it"
            history.append({"text": f"{who} from {self.when(hst['from'])} to {self.when(hst['to'])}"
                                    + (f" ({rsn})" if rsn else ""), "time": self.stamp(hst["at"])})
        for e in self.sim.world.events("bookings.cancelled"):
            if e["payload"].get("booking_id") == b["id"]:
                history.append({"text": "You cancelled" + (f" · {money(e['payload']['refund'])} refunded"
                                                           if e["payload"].get("refund") else ""),
                                "time": self.stamp(e["sim_time"])})
        if st == "cancelled_by_provider":
            history.append({"text": f"Cancelled by {pr['name']}" + (" · deposit refunded" if b["deposit"] else ""),
                            "time": ""})
        heads = {"confirmed": f"Your {k['noun']} is confirmed", "completed": "Hope you had a great time",
                 "cancelled_by_user": "You cancelled this booking", "cancelled_by_provider": f"This {k['noun']} was cancelled",
                 "no_show": "You missed this booking"}
        out.update({"headline": heads.get(st, label), "name": b["name"] or "", "notes": b["notes"] or "",
                    "phone": meta.get("phone") or "", "payments": pay, "policy": self.policy(pr, b["party"])["lines"],
                    "cancel": cancel, "modify": modify, "moved": moved, "cancelled": cancelled, "history": history,
                    "placed_label": self.stamp(b["created_at"]),
                    "offer": (cat.info(pr).get("offer") or {}).get("title")})
        return out

    def api_bookings(self, p: dict) -> dict:
        rows = self.call(bookings.bookings, self.sim)
        views = [self.booking_view(b, full=False) for b in rows]
        up = [v for v in views if v["upcoming"]]
        past = [v for v in reversed(views) if not v["upcoming"]]
        return {"upcoming": up, "past": past}

    def api_booking(self, p: dict, bid: str) -> dict:
        return self.booking_view(self.call(bookings.get_booking, self.sim, bid))

    def api_booking_slots(self, p: dict, bid: str) -> dict:
        b = self.call(bookings.get_booking, self.sim, bid)
        pr = bookings.provider(self.sim, b["provider_id"])
        day = self.day({"date": p.get("date") or self.sim.clock.dt(b["start"]).date().isoformat()}) \
            if (p.get("date") or b["start"] >= self.day0()) else self.day0()
        out = self.picker(pr, b["party"], day, current_slot=b["slot_id"])
        out.update({"booking": self.booking_view(b, full=False), "allowed": b["status"] == "confirmed"
                    and bookings.can_reschedule(self.sim, b),
                    "note": None if bookings.can_reschedule(self.sim, b) else
                    f"Changes are no longer possible: {pr['name']} allows changes until "
                    f"{hours(pr['reschedule_until_hours'])} before the booking."})
        return out

    def api_cancel(self, p: dict, bid: str) -> dict:
        b = self.call(bookings.cancel, self.sim, bid)
        msg = "Booking cancelled." + (f" {money(b['refunded'])} refunded." if b["refunded"] else "")
        return {"ok": True, "message": msg, "booking": self.booking_view(b)}

    def api_accept(self, p: dict, bid: str) -> dict:
        b = self.call(bookings.acknowledge, self.sim, bid)
        return {"ok": True, "message": "New time accepted.", "booking": self.booking_view(b)}

    def api_reschedule(self, p: dict, bid: str) -> dict:
        b = self.call(bookings.reschedule, self.sim, bid, p.get("slot_id") or "")
        return {"ok": True, "message": f"Booking moved to {self.when(b['start'])}.", "booking": self.booking_view(b)}

    def debug_state(self) -> dict:
        w = self.sim.world
        return {**super().debug_state(), "bookings": w.query("SELECT * FROM booking"),
                "holds": w.query("SELECT * FROM booking_hold")}


def _complete(sim, params: dict, token: str | None) -> dict:
    b = bookings.confirm(sim, params["hold"], params.get("name") or "", params.get("notes") or "", token)
    return {"order_id": b["id"], "booking_id": b["id"]}

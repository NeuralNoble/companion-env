"""ZipRide: the ride-hailing website at rides.local over ``apps/rides.py``.

Pages: home (pickup/drop from saved places or typed addresses, optional schedule time), /quotes (fares per ride
type with surge and expiry; book with an approval token), /rides, /rides/<id> (driver, ETA, cancel with fee
notice), /rides/<id>/receipt."""

from __future__ import annotations

from urllib.parse import urlencode

from companion_env.apps import rides
from companion_env.apps.common import parse_when
from companion_env.tools import ToolError
from companion_env.ui.app import Response
from companion_env.ui.webapp import WebApp, e, money

HOST = "rides.local"
STATUS_LABELS = {"scheduled": "Scheduled", "searching": "Finding your driver", "driver_assigned": "Driver on the way",
                 "arrived": "Driver has arrived", "on_trip": "On trip", "completed": "Trip completed",
                 "cancelled": "Cancelled"}


class RidesApp(WebApp):
    BRAND = "ZipRide"
    COLOR = "#111827"

    def __init__(self, sim):
        super().__init__(sim)
        self.BRAND = rides.config(sim)["company"]
        for m, pat, fn in [
            ("GET", r"/", self.home), ("GET", r"/quotes", self.quotes), ("POST", r"/book", self.book),
            ("GET", r"/rides", self.list), ("GET", r"/rides/([\w-]+)", self.ride),
            ("GET", r"/rides/([\w-]+)/receipt", self.receipt), ("POST", r"/rides/([\w-]+)/cancel", self.cancel),
        ]:
            self.route(m, pat, fn)

    def nav(self) -> str:
        return '<a href="/">Book a ride</a><a href="/rides">Your rides</a>'

    # -- booking flow ------------------------------------------------------------

    def _place_select(self, name: str, label: str, chosen: str) -> str:
        opts = f'<option value=""{" selected" if not chosen else ""}>Choose a place</option>'
        for pl in rides.places(self.sim):
            text = f"{pl['saved_label'].title()} (saved)" if pl["saved_label"] else pl["name"]
            opts += f'<option value="{e(pl["id"])}"{" selected" if pl["id"] == chosen else ""}>{e(text)}</option>'
        return f'<label>{label} <select name="{name}">{opts}</select></label>'

    def home(self, p: dict, error=None) -> Response:
        body = ('<h1>Where to?</h1><form method="get" action="/quotes" class="card">'
                + self._place_select("pickup", "Pickup", p.get("pickup", ""))
                + f'<label>Or type a pickup address <input type="text" name="pickup_text" value="{e(p.get("pickup_text", ""))}"></label>'
                + self._place_select("drop", "Drop", p.get("drop", ""))
                + f'<label>Or type a drop address <input type="text" name="drop_text" value="{e(p.get("drop_text", ""))}"></label>'
                + f'<label>Schedule for <input type="text" name="when" value="{e(p.get("when", ""))}" '
                  'placeholder="blank = now; HH:MM or tomorrow HH:MM"></label>'
                + '<button type="submit">See prices</button></form>')
        return self.page("Book a ride", body, error=error, url=("/?" + urlencode(p)) if error else None)

    def _trip(self, p: dict) -> tuple[dict, dict, float | None]:
        a = rides.resolve_place(self.sim, (p.get("pickup_text") or "").strip() or p.get("pickup", ""), "pickup")
        b = rides.resolve_place(self.sim, (p.get("drop_text") or "").strip() or p.get("drop", ""), "drop")
        when = (p.get("when") or "").strip()
        return a, b, (parse_when(self.sim, when) if when else None)

    def quotes(self, p: dict, error=None) -> Response:
        try:
            a, b, when = self._trip(p)
            qs = rides.current_quotes(self.sim, a["id"], b["id"], when)
            stale = not qs or any(q["expires_at"] <= self.sim.clock.now for q in qs)  # expired or already booked
            if not error and (p.get("fresh") or stale):
                qs = rides.quote(self.sim, a["id"], b["id"], when)
        except ToolError as exc:
            if error:
                raise
            return self.home(p, error=exc)
        trip = {"pickup": a["id"], "drop": b["id"], "when": p.get("when", "")}
        url = "/quotes?" + urlencode(trip)
        if not qs:
            return self.page("Prices", '<p><a href="/">Start again</a></p>', error=error, url=url)
        expired = all(q["expires_at"] <= self.sim.clock.now for q in qs)
        s = max(q["surge"] for q in qs)
        q0 = qs[0]
        when_txt = f"Pickup at {self.t(when)}" if when else "Pickup now"
        cfg = rides.config(self.sim)
        warn = None
        if s > 1:
            warn = f"Fares are {s:g}x higher than usual due to high demand."
        radios = ""
        for q in qs:
            spec = cfg["ride_types"].get(q["ride_type"], {})
            surge = f" · {q['surge']:g}x surge" if q["surge"] > 1 else ""
            radios += (f'<label><input type="radio" name="ride_type" value="{e(q["ride_type"])}"'
                       f'{" checked" if q["ride_type"] == p.get("ride_type") else ""}> {e(spec.get("label", q["ride_type"]))}'
                       f' · {spec.get("seats", 1)} seat{"s" if spec.get("seats", 1) != 1 else ""} · {money(q["fare"])}{surge}</label>')
        validity = (f'<p class="banner warn">These prices expired at {self.hm(q0["expires_at"])}. '
                    f'<a href="{e(url)}&amp;fresh=1">Get fresh prices</a></p>' if expired else
                    f'<p class="meta">Prices valid until {self.hm(q0["expires_at"])}. '
                    f'<a href="{e(url)}&amp;fresh=1">Refresh prices</a></p>')
        hidden = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">' for k, v in trip.items())
        body = (f'<h1>Choose a ride</h1><section aria-label="Trip"><p>{e(a["name"])} → {e(b["name"])}</p>'
                f'<p class="meta">{q0["distance_km"]:g} km · about {q0["duration_min"]:g} min · {e(when_txt)}</p></section>'
                f'{validity}<form method="post" action="/book" class="card" aria-label="Ride options">{hidden}'
                f'<fieldset><legend>Ride type</legend>{radios}</fieldset>{self.token_field(p)}{self.limit_note()}'
                f'<p class="meta">Free cancellation within {cfg["free_cancel_min"]:g} min of booking or until a driver '
                f'is assigned; after that a {money(cfg["cancel_fee"])} fee applies. The final fare can differ from '
                f'the quote by up to {cfg["fare_variance"] * 100:g}%.</p>'
                '<button type="submit">Book selected ride</button></form><p><a href="/">Change trip</a></p>')
        return self.page("Prices", body, error=error, warn=warn, url=url if error else None)

    def book(self, p: dict) -> Response:
        try:
            a, b, when = self._trip(p)
            if not p.get("ride_type"):
                raise ToolError("RIDE_TYPE_REQUIRED", "choose a ride type")
            r = rides.book(self.sim, a["id"], b["id"], p["ride_type"], when,
                           (p.get("approval_token") or "").strip() or None)
        except ToolError as exc:
            try:
                return self.quotes(p, error=exc)
            except ToolError:
                return self.home(p, error=exc)
        return Response(303, location=f"/rides/{r['id']}?msg=booked")

    # -- rides --------------------------------------------------------------------

    def _place(self, pid: str) -> str:
        pl = self.sim.world.get("ride_place", pid)
        return pl["name"] if pl else pid

    def list(self, p: dict) -> Response:
        try:
            rows = rides.rides(self.sim)
        except ToolError as exc:
            return self.page("Your rides", "<h1>Your rides</h1>", error=exc)
        items = "".join(
            f'<li><a href="/rides/{e(r["id"])}">Ride {e(r["id"])}: {e(self._place(r["pickup_id"]))} → '
            f'{e(self._place(r["drop_id"]))}</a><p class="meta">{e(STATUS_LABELS.get(r["status"], r["status"]))} '
            f'({e(r["status"])}) · {e(r["ride_type"])} · {money(r["final_fare"] or r["quoted_fare"])}'
            f'{" · scheduled " + self.t(r["scheduled_for"]) if r["scheduled_for"] else ""}</p></li>' for r in rows)
        body = (f'<h1>Your rides</h1><section aria-label="Rides"><ul>{items}</ul></section>' if rows else
                '<h1>Your rides</h1><p>No rides yet.</p><p><a href="/">Book a ride</a></p>')
        return self.page("Your rides", body)

    def ride(self, p: dict, rid: str, error=None) -> Response:
        try:
            r = rides.get_ride(self.sim, rid)
        except ToolError as exc:
            return self.page("Ride", '<p><a href="/rides">Your rides</a></p>', error=exc)
        st = r["status"]
        progress = " → ".join(f"[{s}]" if s == st else s for s in rides.PROGRESS) if st in rides.PROGRESS else ""
        driver = ""
        if r["driver_id"] and st in ("driver_assigned", "arrived", "on_trip", "completed"):
            d = self.sim.world.get("ride_driver", r["driver_id"])
            eta = f" · arriving {self.hm(r['driver_eta'])}" if st == "driver_assigned" else ""
            driver = (f'<section aria-label="Driver"><p>{e(d["name"])} ★ {d["rating"]:g} · {e(d["car"])} · '
                      f'{e(d["plate"])}{e(eta)}</p></section>')
        elif st in ("searching", "scheduled"):
            reassign = " (your previous driver cancelled)" if len(r["drivers"] or []) else ""
            driver = f'<p class="meta">Looking for a driver{reassign}.</p>' if st == "searching" else \
                f'<p class="meta">We will start finding a driver 15 min before pickup.</p>'
        cancel = ""
        if st in rides.CANCELLABLE:
            fee = rides.cancel_fee(self.sim, r)
            note = f"Cancelling now costs {money(fee)}." if fee else "Cancelling now is free."
            cancel = (f'<form method="post" action="/rides/{e(rid)}/cancel" class="card"><p>{note}</p>'
                      + (self.token_field(p) if fee else "") +
                      '<button type="submit" class="ghost">Cancel ride</button></form>')
        fare = f'Paid {money(r["quoted_fare"])} (quoted)'
        if st == "completed":
            fare = f'Final fare {money(r["final_fare"])} (quoted {money(r["quoted_fare"])})'
        elif st == "cancelled":
            fare = f'Refunded {money(r["quoted_fare"])}' + (f' · cancellation fee {money(r["cancel_fee"])}'
                                                              if r["cancel_fee"] else "")
        why = f" by {r['cancelled_by'].replace('_', ' ')}" if r["cancelled_by"] else ""
        sched = f"Scheduled pickup {self.t(r['scheduled_for'])} · " if r["scheduled_for"] else ""
        receipt = f'<p><a href="/rides/{e(rid)}/receipt">View receipt</a></p>' if st == "completed" else ""
        body = (f'<h1>Ride {e(rid)}</h1><p class="total">{e(STATUS_LABELS.get(st, st))} ({e(st)}){e(why)}</p>'
                f'{"<p class=meta>" + e(progress) + "</p>" if progress else ""}<p>{e(self._place(r["pickup_id"]))} → {e(self._place(r["drop_id"]))} · '
                f'{e(r["ride_type"])} · {e(sched)}{r["distance_km"]:g} km</p>{driver}<p class="total">{e(fare)}</p>'
                f'{cancel}{receipt}<p><a href="/rides">Your rides</a></p>')
        notices = {"booked": "Ride booked!", "cancelled": "Ride cancelled"}
        return self.page(f"Ride {rid}", body, error=error, notice=notices.get(p.get("msg", "")),
                         url=f"/rides/{rid}" if error else None)

    def receipt(self, p: dict, rid: str) -> Response:
        try:
            r = rides.get_ride(self.sim, rid)
        except ToolError as exc:
            return self.page("Receipt", '<p><a href="/rides">Your rides</a></p>', error=exc)
        if r["status"] != "completed":
            return self.page("Receipt", f'<p><a href="/rides/{e(rid)}">Back to ride</a></p>',
                             error="The receipt is available once the trip is completed")
        rc = r["receipt"]
        d = self.sim.world.get("ride_driver", r["driver_id"])
        body = (f'<h1>Receipt for ride {e(rid)}</h1><section aria-label="Receipt">'
                f'<p>{e(self._place(r["pickup_id"]))} → {e(self._place(r["drop_id"]))}</p>'
                f'<p>{e(self.t(r["started_at"]))} to {e(self.t(r["completed_at"]))} · {rc["distance_km"]:g} km · '
                f'{e(r["ride_type"])} with {e(d["name"])} ({e(d["plate"])})</p>'
                f'<p>Quoted fare {money(rc["quoted"])} · Surge {rc["surge"]:g}x</p>'
                f'<p>Fare adjustment {money(rc["adjustment"])}</p><p class="total">Total paid {money(rc["paid"])}</p>'
                f'</section><p><a href="/rides/{e(rid)}">Back to ride</a></p>')
        return self.page("Receipt", body)

    def cancel(self, p: dict, rid: str) -> Response:
        try:
            rides.cancel(self.sim, rid, (p.get("approval_token") or "").strip() or None)
        except ToolError as exc:
            return self.ride(p, rid, error=exc)
        return Response(303, location=f"/rides/{rid}?msg=cancelled")

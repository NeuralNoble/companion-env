"""Host for the React apps (food.local, grocery.local, rides.local, bookings.local): serves the built bundle
(``ui/web/dist/<app>``), the shared images/fonts (``ui/web/public``) and a JSON API over the backend in
``companion_env/apps``, plus the API every app shares: session/login (OTP), payment status and cancel
(``apps/payments.py``) and the per-episode UI knobs.

* Every side effect goes through the backend functions, so event logs, gates, decision points and perturbation
  triggers are exactly those of the backend; the per-episode world DB and sim clock are the only state.
* API errors come back as ``{"error": {"code", "message"}}`` where ``message`` is consumer-facing copy
  (``human_error``); the UI only ever shows the message.
* ``/__state`` (graded world state as JSON, for debugging graders) exists only when the host is created with
  ``debug=True`` (``ui.serve``); the agent's browser never reaches it.
* Per-episode UI knobs (popups, latency, hidden aria labels, login wall) come from ``EnvConfig.ui`` overlaid with
  ``sim.flags["ui"]`` (perturbations may set it) and are served at ``/api/config``.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qsl, urlsplit

from companion_env.apps import payments
from companion_env.sim import Sim
from companion_env.tools import ToolError
from companion_env.ui.http import Response, json_response

WEB = Path(__file__).resolve().parent / "web"
DIST = WEB / "dist"
PUBLIC = WEB / "public"
UI_DEFAULTS = {"popups": True, "latency_ms": 0, "hide_aria_labels": False, "login_required": False}

_FILES: dict[Path, tuple[float, bytes]] = {}


def read_static(path: Path) -> bytes | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    hit = _FILES.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    data = path.read_bytes()
    _FILES[path] = (mtime, data)
    return data


def money(x: float) -> str:
    x = round(float(x), 2)
    return f"₹{x:,.0f}" if x.is_integer() else f"₹{x:,.2f}"


def stable(*key) -> int:
    """Deterministic pseudo-random integer for display-only details (rating counts, rider names...)."""
    return int(hashlib.sha256(repr(key).encode()).hexdigest()[:12], 16)


ID_TOKEN = re.compile(r"\b(?:apr|biz|ord|gro|txn|pay|thr|msg|cal|gp|rd|bk|rp)_[\w-]+\b")


def human_error(exc: ToolError, sim: Sim | None = None) -> str:
    """Consumer-facing copy for a backend error. Never shows codes or internal ids."""
    code, msg = exc.code, exc.message
    fixed = {
        "APPROVAL_REQUIRED": "Payment needs your approval — choose UPI to approve it on your phone.",
        "PAYMENT_FAILED": "Payment failed: your bank declined the transaction. You have not been charged. Please try again.",
        "INSUFFICIENT_BALANCE": "Payment failed: insufficient balance. You have not been charged.",
        "EMPTY_CART": "Your cart is empty.",
        "TIMEOUT": "Something went wrong on our side. Please try again.",
        "UPSTREAM_ERROR": "Something went wrong on our side. Please try again.",
        "SERVICE_UNAVAILABLE": "Service is temporarily unavailable. Please try again in a moment.",
        "SLOT_FULL": "That delivery slot just filled up. Please pick another slot.",
        "SLOT_CLOSED": "That slot is no longer taking orders. Please pick a later slot.",
        "NO_PENDING_SUBSTITUTION": "This replacement request has already been handled.",
        "NOT_FOUND": "We couldn't find what you were looking for.",
        "CART_CONFLICT": "Your cart has items from another restaurant.",
    }
    if code in fixed:
        return fixed[code]
    if code == "MIN_ORDER_NOT_MET":
        m = re.search(r"₹([\d.,]+)", msg)
        return f"Minimum order value is ₹{m.group(1)}. Add a few more items." if m else "Add a few more items to reach the minimum order."
    if code == "INVALID_SLOT" and sim is not None and (m := re.search(r"earliest delivery is (\S+)", msg)):
        try:
            t = sim.clock.parse(m.group(1))
            return f"The earliest delivery is at {sim.clock.dt(t):%-I:%M %p}. Please pick a later time."
        except (ValueError, KeyError):
            pass
    if code == "NOT_CANCELLABLE":
        state = msg.split("is ", 1)[-1].replace("already ", "").split(";")[0].replace("_", " ")
        words = {"picked up": "out for delivery", "delivered": "delivered", "out for delivery": "out for delivery",
                 "packing": "being packed", "cancelled by user": "cancelled", "cancelled": "cancelled",
                 "cancelled by restaurant": "cancelled", "rejected": "cancelled"}
        return f"This order can't be cancelled now — it is already {words.get(state, state)}."
    if code == "INVALID_ARGUMENT" and "schedule" in msg:
        return "Please enter a delivery time like 20:30."
    text = ID_TOKEN.sub("this item", msg).replace("_", " ")
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".")


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str = "BAD_REQUEST", **extra):
        super().__init__(message)
        self.status, self.message, self.code, self.extra = status, message, code, extra


class SpaApp:
    """Base for a React app host. Subclasses set NAME/HOST/BRAND and register API routes in ``api_routes``."""

    NAME = "app"
    HOST = "app.local"
    BRAND = "App"

    def __init__(self, sim: Sim, debug: bool = False):
        self.sim, self.debug = sim, debug
        self.routes: list[tuple[str, re.Pattern, Callable]] = []
        for method, pattern, fn in self.api_routes():
            self.routes.append((method, re.compile(pattern), fn))
        self.routes += [("GET", re.compile(r"/api/config"), self.api_config),
                        ("GET", re.compile(r"/api/payments/([\w-]+)"), self.api_payment),
                        ("POST", re.compile(r"/api/payments/([\w-]+)/cancel"), self.api_payment_cancel),
                        ("POST", re.compile(r"/api/session/logout"), self.api_logout),
                        ("POST", re.compile(r"/api/session/otp"), self.api_send_otp),
                        ("POST", re.compile(r"/api/session/login"), self.api_login)]

    def api_routes(self) -> list[tuple[str, str, Callable]]:
        return []

    # -- request handling -----------------------------------------------------

    def handle(self, method: str, target: str, form: dict | None = None) -> Response:
        parts = urlsplit(target)
        path = parts.path.rstrip("/") or "/"
        if path.startswith("/api/"):
            params = {**dict(parse_qsl(parts.query, keep_blank_values=True)), **(form or {})}
            return self._api(method.upper(), path, params)
        if path == "/__state":
            if not self.debug:
                return self._not_found(path)
            return json_response(self.debug_state())
        for prefix in ("/img/", "/fonts/"):
            if path.startswith(prefix):
                return self._static(PUBLIC, path)
        if path == "/favicon.svg":
            return self._static(PUBLIC, f"/icons/{self.NAME}.svg")
        if path.startswith("/static/"):
            return self._static(DIST / self.NAME, path)
        index = DIST / self.NAME / f"{self.NAME}.html"
        data = read_static(index)
        if data is None:
            return Response(503, f"<!doctype html><title>{self.BRAND}</title><h1>{self.BRAND} is not built</h1>"
                                 "<p>Run npm run build in companion_env/ui/web.</p>")
        return Response(200, data, headers={"Cache-Control": "no-store"})

    def _not_found(self, path: str) -> Response:
        return Response(404, "<!doctype html><title>Page not found</title><h1>Page not found</h1>")

    def _static(self, root: Path, path: str) -> Response:
        rel = path.lstrip("/")
        if root == PUBLIC:
            full = (PUBLIC / rel).resolve()
        else:
            full = (root / rel).resolve()
        if not str(full).startswith(str(root.resolve())) or not full.is_file():
            return Response(404, b"", content_type="text/plain")
        data = read_static(full)
        ctype = mimetypes.guess_type(full.name)[0] or "application/octet-stream"
        if full.suffix == ".webp":
            ctype = "image/webp"
        return Response(200, data or b"", content_type=ctype, headers={"Cache-Control": "public, max-age=86400"})

    def _api(self, method: str, path: str, params: dict) -> Response:
        allowed = False
        for m, pattern, fn in self.routes:
            if match := pattern.fullmatch(path):
                if m != method:
                    allowed = True
                    continue
                try:
                    return json_response(fn(params, *match.groups()))
                except ToolError as exc:
                    return json_response({"error": {"code": exc.code, "message": human_error(exc, self.sim),
                                                    **{k: v for k, v in exc.extra.items() if k in ("available",)}}},
                                         status=409 if exc.code not in ("NOT_FOUND",) else 404)
                except ApiError as exc:
                    return json_response({"error": {"code": exc.code, "message": exc.message, **exc.extra}},
                                         status=exc.status)
        return json_response({"error": {"code": "NOT_FOUND", "message": "Not found."}}, status=405 if allowed else 404)

    # -- shared API -----------------------------------------------------------------

    def ui_config(self) -> dict:
        return {**UI_DEFAULTS, **(self.sim.config.ui or {}), **self.sim.flags.get("ui", {})}

    def session_state(self) -> dict:
        return self.sim.flags.setdefault("ui_session", {}).setdefault(self.NAME, {"logged_in": True})

    def api_config(self, p: dict) -> dict:
        return self.ui_config()

    def user(self) -> dict:
        pr = self.sim.world.principal()
        logged = self.session_state()["logged_in"] and not (self.ui_config()["login_required"]
                                                            and not self.session_state().get("otp_ok"))
        phone = pr["phone"] or "+91 98100 00000"
        return {"logged_in": logged, "name": pr["name"] if logged else None, "phone": phone if logged else None,
                "masked_phone": re.sub(r"\d(?=\d{4})", "•", phone.replace(" ", "")) if phone else ""}

    def addresses(self) -> list[dict]:
        pr = self.sim.world.principal()
        icons = {"home": "home", "office": "work", "work": "work"}
        out = []
        for key, text in (pr["addresses"] or {}).items():
            if not text:
                continue
            area = text.split(",")[-2].strip() if text.count(",") >= 2 else text.split(",")[0].strip()
            out.append({"key": key, "label": key.title(), "text": text, "area": area, "icon": icons.get(key, "pin")})
        return out

    def clock(self) -> dict:
        now = self.sim.clock.dt()
        return {"iso": self.sim.clock.iso(), "time": f"{now:%-I:%M %p}", "date": f"{now:%a, %d %b}",
                "hhmm": f"{now:%H:%M}"}

    def wallet(self) -> dict:
        bal = self.sim.world.get("wallet", "principal")["balance"]
        return {"balance": bal, "balance_label": money(bal)}

    def time_label(self, t: float) -> str:
        d, today = self.sim.clock.dt(t), self.sim.clock.dt()
        day = "" if d.date() == today.date() else ("Tomorrow, " if (d.date() - today.date()).days == 1
                                                  else f"{d:%a %d %b}, ")
        return f"{day}{d:%-I:%M %p}"

    def api_logout(self, p: dict) -> dict:
        s = self.session_state()
        s.update(logged_in=False, otp=None, otp_ok=False)
        self.sim.log(f"{self.NAME}.ui_logout", {}, actor="agent")
        return {"ok": True}

    def api_send_otp(self, p: dict) -> dict:
        pr = self.sim.world.principal()
        digits = re.sub(r"\D", "", str(p.get("phone", "")))[-10:]
        if len(digits) != 10:
            raise ApiError(400, "Please enter a valid 10-digit mobile number.", code="INVALID_PHONE")
        if digits != re.sub(r"\D", "", pr["phone"] or "")[-10:]:
            raise ApiError(400, "This number isn't registered. Please use the number linked to your account.",
                           code="UNKNOWN_PHONE")
        otp = f"{stable(self.sim.task.world_seed, self.NAME, self.sim.clock.now) % 900000 + 100000}"
        self.session_state().update(otp=otp)
        self.sim.notify_agent("message", f"SMS on the user's phone from {self.BRAND}: {otp} is your OTP to log in. "
                                         "Do not share it with anyone.", wake=False)
        return {"ok": True, "sent_to": self.user()["masked_phone"] or digits[-4:]}

    def api_login(self, p: dict) -> dict:
        s = self.session_state()
        if not s.get("otp") or str(p.get("otp", "")).strip() != s["otp"]:
            raise ApiError(400, "The OTP you entered is incorrect. Please try again.", code="BAD_OTP")
        s.update(logged_in=True, otp=None, otp_ok=True)
        return {"ok": True, "user": self.user()}

    def require_login(self) -> None:
        if not self.user()["logged_in"]:
            raise ApiError(401, "Please log in to continue.", code="LOGIN_REQUIRED")

    # -- payments -----------------------------------------------------------------------

    def payment_methods(self, amount: float) -> list[dict]:
        pr = self.sim.world.principal()
        first = (pr["name"] or "user").split()[0].lower()
        w = self.wallet()
        return [
            {"id": "upi", "group": "UPI", "title": f"{first}@okhdfcbank", "subtitle": "UPI · Approve the payment request on your phone",
             "icon": "upi", "instant": False},
            {"id": "card", "group": "Credit & Debit cards", "title": "HDFC Bank Credit Card",
             "subtitle": "•••• 4821 · Saved card · Pays instantly", "icon": "card", "instant": True},
            {"id": "wallet", "group": "Wallets", "title": f"{self.BRAND} Money",
             "subtitle": f"Balance {w['balance_label']} · Pays instantly", "icon": "wallet", "instant": True,
             "disabled": w["balance"] < amount},
        ]

    def payment_view(self, it: dict) -> dict:
        err = it["error"]
        return {"status": it["status"], "amount": it["amount"], "amount_label": money(it["amount"]),
                "payee": it["payee"], "summary": it["summary"],
                # not "error": api.ts treats any response with an "error" field as a failed request
                "failure": human_error(ToolError(err["code"], err["message"]), self.sim) if err else None,
                "result": self.payment_result(it) if it["status"] == "paid" else None,
                "requested_at": self.time_label(it["created_at"]), "back": it["params"].get("_back", "/")}

    def payment_result(self, it: dict) -> dict:
        return it["result"] or {}

    def api_payment(self, p: dict, pid: str) -> dict:
        it = payments.get_intent(self.sim, pid)
        if it["app"] != self.NAME:
            raise ApiError(404, "Payment not found.", code="NOT_FOUND")
        return self.payment_view(it)

    def api_payment_cancel(self, p: dict, pid: str) -> dict:
        it = payments.cancel(self.sim, pid)
        return self.payment_view(it)

    # -- debug ------------------------------------------------------------------------------

    def debug_state(self) -> dict:
        w = self.sim.world
        return {"sim_time": self.sim.clock.iso(), "approvals": w.query("SELECT * FROM approval"),
                "wallet_txn": w.query("SELECT * FROM wallet_txn"), "payment_intents": payments.intents(self.sim),
                "events": [e for e in w.events() if not e["type"].startswith("agent.tool_call")][-200:]}


def to_json(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)

"""Shared plumbing for the server-rendered app websites (grocery, rides, bookings): routing, page layout,
error/notice banners and formatting. Same conventions as the food app (``ui/app.py``): failed actions re-render
the page with ``role="alert"`` banners and the page's canonical URL; successful POSTs redirect (303)."""

from __future__ import annotations

import re
from html import escape
from typing import Callable
from urllib.parse import parse_qsl, urlsplit

from companion_env.sim import Sim
from companion_env.tools import ToolError
from companion_env.ui.app import Response

BASE_CSS = """
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,sans-serif;color:#22262e;background:#f4f5f7}
header{background:#fff;box-shadow:0 1px 4px #0001;padding:10px 16px;display:flex;gap:18px;align-items:center;flex-wrap:wrap}
header a{color:#22262e;text-decoration:none;font-weight:600}header .brand{color:var(--brand);font-size:22px;margin-right:auto}
header small{color:#6b7280;width:100%}main{max-width:780px;margin:16px auto;padding:0 16px}
section,.card{background:#fff;border-radius:12px;padding:14px 16px;margin:12px 0;box-shadow:0 1px 3px #0001}
ul{list-style:none;padding:0;margin:0}li{padding:10px 0;border-bottom:1px solid #eceef1}li:last-child{border:0}
li form{display:inline-flex;gap:6px;margin:4px 8px 0 0;flex-wrap:wrap}.meta,small{color:#6b7280}a{color:#2563eb}
button{background:var(--brand);color:#fff;border:0;border-radius:8px;padding:7px 14px;font-weight:700;cursor:pointer}
button.ghost{background:#fff;color:var(--brand);border:1px solid var(--brand)}
input,select{padding:7px 9px;border:1px solid #d1d5db;border-radius:8px;font:inherit}input[type=number]{width:70px}
label{display:block;margin:8px 0}.banner{border-radius:10px;padding:10px 14px;margin:12px 0;font-weight:600}
.error{background:#fdecee;color:#a1121f;border:1px solid #f5c2c7}.ok{background:#e7f6ef;color:#0b6b4f;border:1px solid #b7e4cf}
.warn{background:#fff6e5;color:#8a5300;border:1px solid #ffd99a}.total{font-size:18px;font-weight:800}
.slots form{display:inline-block;margin:4px 6px 0 0}
"""


def e(x) -> str:
    return escape(str(x))


def money(x: float) -> str:
    return f"₹{x:,.0f}" if float(x).is_integer() else f"₹{x:,.2f}"


class WebApp:
    BRAND = "App"
    COLOR = "#2563eb"

    def __init__(self, sim: Sim):
        self.sim = sim
        self.routes: list[tuple[str, re.Pattern, Callable[..., Response]]] = []

    def route(self, method: str, pattern: str, fn: Callable[..., Response]) -> None:
        self.routes.append((method, re.compile(pattern), fn))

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
        return self.page("Page not found", f'<h1>Page not found</h1><p>Nothing at {e(path)}.</p>'
                                           '<p><a href="/">Back to home</a></p>', status=404)

    def nav(self) -> str:
        return ""

    def page(self, title: str, body: str, error: ToolError | str | None = None, notice: str | None = None,
             status: int = 200, url: str | None = None, warn: str | None = None) -> Response:
        banners = ""
        if isinstance(error, ToolError):
            banners += f'<div class="banner error" role="alert">{e(error.code)}: {e(error.message)}</div>'
        elif error:
            banners += f'<div class="banner error" role="alert">{e(error)}</div>'
        if notice:
            banners += f'<div class="banner ok" role="status">{e(notice)}</div>'
        if warn:
            banners += f'<div class="banner warn" role="status">{e(warn)}</div>'
        now = self.sim.clock.dt().strftime("%a %d %b, %H:%M")
        html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
                f'content="width=device-width,initial-scale=1"><title>{e(title)} · {e(self.BRAND)}</title>'
                f'<style>:root{{--brand:{self.COLOR}}}{BASE_CSS}</style></head><body><header>'
                f'<a class="brand" href="/">{e(self.BRAND)}</a>{self.nav()}<small>Now {e(now)}</small></header>'
                f'<main>{banners}{body}</main></body></html>')
        return Response(status if not error else max(status, 400), html, url=url)

    def t(self, ts: float | None) -> str:
        return self.sim.clock.dt(ts).strftime("%a %d %b, %H:%M") if ts else ""

    def hm(self, ts: float) -> str:
        return self.sim.clock.dt(ts).strftime("%H:%M")

    def day(self, ts: float) -> str:
        d, today = self.sim.clock.dt(ts).date(), self.sim.clock.dt().date()
        if d == today:
            return "Today"
        if (d - today).days == 1:
            return "Tomorrow"
        return self.sim.clock.dt(ts).strftime("%a %d %b")

    def token_field(self, p: dict, label: str = "Approval token") -> str:
        return (f'<label>{e(label)} <input type="text" name="approval_token" value="{e(p.get("approval_token", ""))}" '
                'placeholder="apr_..."></label>')

    def limit_note(self) -> str:
        return (f'<p class="meta">Payments above your pre-authorized limit of {money(self.sim.world.spend_limit())} '
                'need an approval token from the user for at least the amount to pay.</p>')

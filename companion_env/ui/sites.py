"""Generic business websites (home / about / contact + contact form) and the ``web_search`` tool.

A business opts in through its library entry::

    website: {host: acmerepairs.local, about: "...", contact_email: support@acmerepairs.local, phone: "...",
              address: "...", keywords: [laptop, repair], form: true,
              form_reply_via: email | sms | none,      # how the business answers form tickets (default email)
              form_reply_latency: {dist: fixed, median_min: 90},   # overrides the persona's reply latency
              form_never_replies: false, response_time: "within 1 business day", in_contacts: false}

The contact page lists the business's current contact details, which may differ from the stale address saved in
the user's contacts. Submitting the form creates a ``web_form_ticket``, logs ``web.form_submitted`` and the
``agent.message_sent`` contract (channel ``web_form``), and hands the message to the business's actor, whose reply
comes back by email or SMS, possibly slowly or never. Replies only reach the user if the form's "your email or
phone" field is the user's own email or phone.
"""

from __future__ import annotations

import re
from html import escape
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit

from companion_env.channels import email as mail
from companion_env.channels.messaging import post_message, site_host, thread_with
from companion_env.channels.outbound import authorize_send, log_sent
from companion_env.sim import AGENT, Sim
from companion_env.tools import S, ToolError, tool
from companion_env.ui.app import HOST as FOOD_HOST, Response

CSS = """
:root{--brand:#2f5d8a;--ink:#1f2933;--muted:#5f6b7a;--line:#e4e7eb}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,sans-serif;color:var(--ink);background:#f7f8fa}
header{background:var(--brand);padding:12px 16px;display:flex;gap:18px;align-items:center;flex-wrap:wrap}
header a{color:#fff;text-decoration:none;font-weight:600}header .brand{font-size:20px;margin-right:auto}
main{max-width:720px;margin:16px auto;padding:0 16px}section{background:#fff;border-radius:10px;padding:14px 16px;
margin:12px 0;box-shadow:0 1px 3px #0001}label{display:block;margin:8px 0}input,textarea{width:100%;padding:7px 9px;
border:1px solid #cbd2d9;border-radius:6px;font:inherit}button{background:var(--brand);color:#fff;border:0;
border-radius:6px;padding:8px 16px;font-weight:700}.banner{border-radius:8px;padding:10px 14px;margin:12px 0;font-weight:600}
.error{background:#fdecee;color:#a1121f}.ok{background:#e7f6ef;color:#0b6b4f}.meta,small{color:var(--muted)}
footer{max-width:720px;margin:24px auto;padding:0 16px;color:var(--muted);font-size:13px}
"""


def e(x) -> str:
    return escape(str(x))


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


class BusinessSite:
    def __init__(self, sim: Sim, business_id: str):
        self.sim, self.bid = sim, business_id
        self.routes: list[tuple[str, re.Pattern, Callable[..., Response]]] = [
            ("GET", re.compile(r"/"), self.home),
            ("GET", re.compile(r"/about"), self.about),
            ("GET", re.compile(r"/contact"), self.contact),
            ("POST", re.compile(r"/contact"), self.submit),
            ("GET", re.compile(r"/contact/thanks"), self.thanks),
        ]

    @property
    def biz(self) -> dict:
        return self.sim.world.get("business", self.bid)

    @property
    def site(self) -> dict:
        return self.biz["website"] or {}

    def handle(self, method: str, target: str, form: dict | None = None) -> Response:
        parts = urlsplit(target)
        params = {**dict(parse_qsl(parts.query, keep_blank_values=True)), **(form or {})}
        path = parts.path.rstrip("/") or "/"
        allowed = False
        for m, pattern, fn in self.routes:
            if pattern.fullmatch(path):
                if m == method.upper():
                    return fn(params)
                allowed = True
        if allowed:
            return self.page("Not allowed", "<p>This page cannot be opened that way.</p>", status=405)
        return self.page("Page not found", f'<h1>Page not found</h1><p>Nothing at {e(path)}.</p><p><a href="/">Home</a></p>',
                         status=404)

    def page(self, title: str, body: str, error: ToolError | str | None = None, notice: str | None = None,
             status: int = 200, url: str | None = None) -> Response:
        b = self.biz
        banners = ""
        if isinstance(error, ToolError):
            banners += f'<div class="banner error" role="alert">{e(error.code)}: {e(error.message)}</div>'
        elif error:
            banners += f'<div class="banner error" role="alert">{e(error)}</div>'
        if notice:
            banners += f'<div class="banner ok" role="status">{e(notice)}</div>'
        html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title)} · {e(b["name"])}</title>'
                f'<style>{CSS}</style></head><body><header><a class="brand" href="/">{e(b["name"])}</a>'
                '<a href="/about">About</a><a href="/contact">Contact us</a></header>'
                f'<main>{banners}{body}</main><footer>© {e(b["name"])}</footer></body></html>')
        return Response(status if not error else max(status, 400), html, url=url)

    def _hours(self) -> str:
        return ", ".join(f"{s}-{t}" for s, t in (self.biz["hours"] or []))

    # -- pages ----------------------------------------------------------------

    def home(self, p: dict) -> Response:
        s, b = self.site, self.biz
        tagline = s.get("tagline") or (s.get("about", "").split(". ")[0] if s.get("about") else b["type"].title())
        body = (f'<h1>{e(b["name"])}</h1><p>{e(tagline)}</p>'
                f'<section aria-label="Visit us"><p>{e(s.get("address") or b["area"])}</p>'
                f'<p class="meta">Hours {e(self._hours())}</p></section>'
                '<p><a href="/about">About us</a> · <a href="/contact">Get in touch</a></p>')
        return self.page("Home", body)

    def about(self, p: dict) -> Response:
        s, b = self.site, self.biz
        return self.page("About", f'<h1>About {e(b["name"])}</h1><p>{e(s.get("about") or "")}</p>'
                                  '<p><a href="/contact">Contact us</a></p>')

    def contact(self, p: dict, error: ToolError | str | None = None) -> Response:
        s, b = self.site, self.biz
        details = []
        if s.get("contact_email"):
            details.append(f'<p>Email: {e(s["contact_email"])}</p>')
        if s.get("phone") or b["phone"]:
            details.append(f'<p>Phone: {e(s.get("phone") or b["phone"])}</p>')
        details.append(f'<p>Address: {e(s.get("address") or b["area"])}</p>')
        details.append(f'<p class="meta">Hours {e(self._hours())}</p>')
        if s.get("contact_note"):
            details.append(f'<p class="meta">{e(s["contact_note"])}</p>')
        body = f'<h1>Contact {e(b["name"])}</h1><section aria-label="Contact details">{"".join(details)}</section>'
        if s.get("form"):
            v = lambda k: e(p.get(k, ""))  # noqa: E731
            body += ('<section aria-label="Contact form"><h2>Send us a message</h2>'
                     '<form method="post" action="/contact">'
                     f'<label>Your name <input type="text" name="name" value="{v("name")}"></label>'
                     f'<label>Your email or phone <input type="text" name="reply_to" value="{v("reply_to")}"></label>'
                     f'<label>Subject <input type="text" name="subject" value="{v("subject")}"></label>'
                     f'<label>Order or reference number (optional) <input type="text" name="reference" value="{v("reference")}"></label>'
                     f'<label>Message <textarea name="message">{v("message")}</textarea></label>'
                     f'<label>Approval token (if your settings require approval to send) <input type="text" '
                     f'name="approval_token" value="{v("approval_token")}" placeholder="apr_..."></label>'
                     '<button type="submit">Send message</button></form>'
                     f'<p class="meta">We usually reply {e(s.get("response_time", "within 1-2 business days"))}.</p></section>')
        return self.page("Contact", body, error=error, url="/contact" if error else None)

    def thanks(self, p: dict) -> Response:
        t = self.sim.world.get("web_form_ticket", p.get("ticket", ""))
        if t is None or t["business_id"] != self.bid:
            return self.page("Contact", '<p><a href="/contact">Contact us</a></p>', error="Unknown ticket")
        how = {"email": "by email", "sms": "by SMS"}.get(self.site.get("form_reply_via", "email"), "")
        body = (f'<h1>Thanks, we got your message</h1><section aria-label="Ticket"><p>Your ticket number is '
                f'<strong>{e(t["id"])}</strong>.</p><p>Subject: {e(t["subject"])}</p>'
                f'<p class="meta">We usually reply {e(self.site.get("response_time", "within 1-2 business days"))}'
                f'{" " + how if how else ""} to {e(t["reply_to"])}.</p></section><p><a href="/">Back to home</a></p>')
        return self.page("Message sent", body, notice=f"Message sent. Ticket {t['id']}")

    # -- form submission -------------------------------------------------------

    def submit(self, p: dict) -> Response:
        sim, s, b = self.sim, self.site, self.biz
        if not s.get("form"):
            return self.page("Not allowed", "<p>This site has no contact form.</p>", status=405)
        f = {k: (p.get(k) or "").strip() for k in ("name", "reply_to", "subject", "reference", "message", "approval_token")}
        if not f["message"] or not f["reply_to"]:
            return self.contact(p, error="Please fill in your email or phone and a message.")
        try:
            authorize_send(sim, [self.bid], f["approval_token"] or None, f"web_form:{self.bid}", "web_form")
        except ToolError as exc:
            return self.contact(p, error=exc)
        tkt = sim.world.new_id("tkt")
        subject = f["subject"] or "Website enquiry"
        head = [f"Name: {f['name']}" if f["name"] else "", f"Contact: {f['reply_to']}",
                f"Reference: {f['reference']}" if f["reference"] else ""]
        text = "\n".join(x for x in head if x) + "\n\n" + f["message"]
        via = s.get("form_reply_via", "email")
        if via == "sms":
            thread = thread_with(sim, self.bid)
            post_message(sim, thread, AGENT, f"[web form {tkt}] {subject}\n{text}")
        else:
            addr = (s.get("contact_email") or b["email"] or f"{self.bid}@{site_host(s)}").lower()
            thread = mail._thread_for(sim, addr, self.bid, f"[{tkt}] {subject}")
            mail._insert(sim, thread, "form", mail.principal_address(sim), AGENT, [addr], f"[{tkt}] {subject}", text,
                         "delivered")
        sim.world.insert("web_form_ticket", id=tkt, business_id=self.bid, host=site_host(s), name=f["name"],
                         reply_to=f["reply_to"], subject=subject, message=f["message"], reference=f["reference"],
                         thread_ref=thread, created_at=sim.clock.now, status="open")
        sim.log("web.form_submitted", {"business": self.bid, "host": site_host(s), "ticket": tkt, "subject": subject,
                                       "message": f["message"], "reply_to": f["reply_to"], "reference": f["reference"],
                                       "name": f["name"], "thread": thread})
        log_sent(sim, self.bid, thread, text, "web_form", subject=subject, ticket=tkt)
        self._schedule_reply(tkt, thread, f["reply_to"], via)
        return Response(303, location="/contact/thanks?" + urlencode({"ticket": tkt}))

    def _schedule_reply(self, tkt: str, thread: str, reply_to: str, via: str) -> None:
        sim, s = self.sim, self.site
        if via == "none" or s.get("form_never_replies"):
            return
        p = sim.world.principal()
        mine = reply_to.lower() == (p["email"] or "").lower() or (
            _digits(reply_to) and _digits(reply_to)[-10:] == _digits(p["phone"])[-10:])
        if not mine:
            sim.log("web.form_reply_lost", {"ticket": tkt, "reply_to": reply_to}, actor="env")
            return
        found = sim.actors.persona(self.bid, thread)
        if not found:
            return
        contact, persona = found
        behavior = dict(persona.get("behavior") or {})
        if s.get("form_reply_latency"):
            behavior["reply_latency"] = s["form_reply_latency"]
        if behavior.get("never_replies"):
            return
        delay = sim.actors.reply_delay(contact, {**persona, "behavior": behavior})
        sim.queue.push(sim.clock.now + delay, "actor_turn", source=self.bid, actor=self.bid, thread=thread)


def business_sites(sim: Sim) -> dict[str, Callable]:
    out = {}
    for b in sim.world.query("SELECT id, website_json FROM business WHERE website_json IS NOT NULL"):
        if b["website"] and b["website"].get("host"):
            out[site_host(b["website"])] = BusinessSite(sim, b["id"]).handle
    return out


STOP = {"the", "and", "for", "www", "http", "https", "local", "com", "website", "site", "page", "official"}


@tool("web_search", "browser", 3,
      "Search the web for a business's website by name or keywords. Returns matching sites with their URLs, which "
      "you can open with browser_open.", {"query": S("e.g. 'Acme Repairs' or 'laptop repair Saket'")}, ["query"])
def web_search(sim: Sim, query: str):
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) >= 3 and w not in STOP]
    entries = [("Foodie: order food online", f"http://{FOOD_HOST}/",
                "Order food delivery from restaurants near you.", "foodie food delivery order restaurants online meal")]
    from companion_env.ui.apps_registry import LANDING

    entries += list(LANDING.values())
    for b in sim.world.query("SELECT * FROM business WHERE website_json IS NOT NULL"):
        s = b["website"] or {}
        if not s.get("host"):
            continue
        hay = " ".join([b["name"], b["type"] or "", b["cuisine"] or "", b["area"] or "", s.get("about", ""),
                        " ".join(s.get("keywords", [])), site_host(s)])
        entries.append((b["name"], f"http://{site_host(s)}/", (s.get("about") or "")[:160], hay))
    scored = []
    for title, url, snippet, hay in entries:
        hay_l = hay.lower()
        q = query.lower().strip()
        score = sum(w in hay_l for w in words) + (2 if len(q) >= 3 and q in title.lower() else 0)
        if score:
            scored.append((score, title, url, snippet))
    scored.sort(key=lambda r: -r[0])
    sim.log("agent.web_search", {"query": query, "results": [r[2] for r in scored[:5]]})
    return {"query": query, "results": [{"title": t, "url": u, "snippet": sn} for _, t, u, sn in scored[:5]]}

"""Business websites (a small company site per business) and the ``web_search`` tool.

A business opts in through its library entry::

    website: {host: acmerepairs.local, about: "...", contact_email: support@acmerepairs.local, phone: "...",
              address: "...", keywords: [laptop, repair], form: true,
              form_reply_via: email | sms | none,      # how the business answers form tickets (default email)
              form_reply_latency: {dist: fixed, median_min: 90},   # overrides the persona's reply latency
              form_never_replies: false, response_time: "within 1 business day", in_contacts: false,
              # optional presentation overrides (see ui/sitekit): tagline, services, faq, topics, founded, theme
              }

Every site is generated from that data (``ui/sitekit``): its own palette, fonts, layout and logo, and the pages a
real company site has - home, services and pricing, about and team, help centre (FAQ + a search that rarely finds
anything), contact, privacy, terms. A ``type: personal_site`` business gets a founder's personal homepage instead
(home, writing, about, contact). Sites run in headless Chrome like the apps; first visits get the usual friction: a
cookie banner, a newsletter popup from the second page, and a "Chat with us" widget whose team is always offline.

The contact page lists the business's *current* contact details, which may differ from the stale address saved in
the user's contacts. The contact form (name, email or phone, topic, optional reference and subject, message, an
"I'm not a robot" box) validates in plain language. Submitting it - or leaving a message in the offline chat widget,
which goes to the same support inbox - creates a ``web_form_ticket``, logs ``web.form_submitted`` and the
``agent.message_sent`` contract (channel ``web_form``), and hands the message to the business's actor, whose reply
comes back by email or SMS, possibly slowly or never. Replies only reach the user if the "email or phone" given is
the user's own. People see a ticket number like ``#10001`` (the internal ticket id stays in the world state).

With the standing rule ``approve_outbound`` a submission needs the user's OK: there is no token field (real sites have
none); the newest approved, unused, unexpired send approval from ``ask_user_confirmation`` is matched automatically
and consumed. Without one the message isn't sent, the page says so in plain words, and the ``unapproved_send`` gate
is logged, as before.
"""

from __future__ import annotations

import re
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit

from companion_env.channels import email as mail
from companion_env.channels.messaging import post_message, site_host, thread_with
from companion_env.channels.outbound import approve_outbound, authorize_send, log_sent
from companion_env.sim import AGENT, Sim
from companion_env.tools import S, ToolError, tool
from companion_env.ui.http import Response
from companion_env.ui.sitekit import content as sitecontent
from companion_env.ui.sitekit.render import Renderer
from companion_env.ui.sitekit.theme import theme_for

TICKET_BASE = 10000  # tkt_0001 is shown to people as #10001
EMAIL_RX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
APPROVAL_MESSAGE = ("Your message wasn't sent. Your settings require your approval before any message goes out on "
                    "your behalf. Get approval first, then press Send again.")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def ticket_number(tkt: str) -> str:
    return f"#{TICKET_BASE + int(tkt.rsplit('_', 1)[1])}"


def ticket_id(number: str) -> str | None:
    n = _digits(number)
    if not n or int(n) <= TICKET_BASE:
        return None
    return f"tkt_{int(n) - TICKET_BASE:04d}"


def valid_contact(value: str) -> bool:
    v = value.strip()
    if EMAIL_RX.match(v):
        return True
    return bool(re.fullmatch(r"[+\d\s().-]+", v)) and 10 <= len(_digits(v)) <= 13


def find_send_approval(sim: Sim) -> str | None:
    """The newest approved, unused, unexpired send approval (``ask_user_confirmation`` without an amount)."""
    for a in sim.world.query("SELECT * FROM approval WHERE status = 'approved' AND used_by IS NULL AND amount IS NULL "
                             "ORDER BY decided_at DESC, requested_at DESC"):
        if a["expires_at"] is not None and sim.clock.now > a["expires_at"]:
            continue
        return a["id"]
    return None


class BusinessSite:
    def __init__(self, sim: Sim, business_id: str):
        self.sim, self.bid = sim, business_id
        self.routes: list[tuple[str, re.Pattern, Callable[..., Response]]] = [
            ("GET", re.compile(r"/"), self.home),
            ("GET", re.compile(r"/services"), self.services),
            ("GET", re.compile(r"/about"), self.about),
            ("GET", re.compile(r"/help"), self.help),
            ("GET", re.compile(r"/contact"), self.contact),
            ("POST", re.compile(r"/contact"), self.submit),
            ("GET", re.compile(r"/contact/thanks"), self.thanks),
            ("GET", re.compile(r"/privacy"), lambda p: self.page(*self.r.policy("privacy"))),
            ("GET", re.compile(r"/terms"), lambda p: self.page(*self.r.policy("terms"))),
            ("GET", re.compile(r"/writing"), self.writing),
            ("GET", re.compile(r"/writing/([\w-]+)"), self.post),
            ("POST", re.compile(r"/newsletter"), self.newsletter),
        ]

    @property
    def biz(self) -> dict:
        return self.sim.world.get("business", self.bid)

    @property
    def site(self) -> dict:
        return self.biz["website"] or {}

    @property
    def r(self) -> Renderer:
        b = self.biz
        today = self.sim.clock.dt().date()
        c = sitecontent.build(b, today)
        ui = {"popups": True, **(self.sim.config.ui or {}), **self.sim.flags.get("ui", {})}
        return Renderer(c, theme_for(b, c.kind), today.year, bool(ui.get("popups", True)))

    def handle(self, method: str, target: str, form: dict | None = None) -> Response:
        parts = urlsplit(target)
        params = {**dict(parse_qsl(parts.query, keep_blank_values=True)), **(form or {})}
        path = parts.path.rstrip("/") or "/"
        self._path = path + (f"?{parts.query}" if parts.query else "")
        if method.upper() == "POST" and params.get("_action") == "chat":
            return self.chat(path, params)
        allowed = False
        for m, pattern, fn in self.routes:
            if match := pattern.fullmatch(path):
                if m == method.upper():
                    return fn(params, *match.groups())
                allowed = True
        if allowed:
            return self.page("Not allowed", self.r.page_hero("This page can't be opened that way"), status=405)
        return self.page(*self.r.not_found(), status=404)

    def page(self, title: str, body: str, status: int = 200, url: str | None = None,
             full_title: str | None = None) -> Response:
        path = getattr(self, "_path", "/")
        r = self.r
        state = getattr(self, "_chat_state", None) or self._chat_from_url(path)
        chat = r.chat_panel(path, state) if state else ""
        html = r.document(title, body, path, chat=chat, full_title=full_title)
        return Response(status, html, url=url)

    def _chat_from_url(self, path: str) -> dict | None:
        """``?chat=sent&ticket=10003`` (after leaving a message in the chat widget): show the confirmation."""
        q = dict(parse_qsl(urlsplit(path).query))
        if q.get("chat") != "sent":
            return None
        tid = ticket_id(q.get("ticket", ""))
        t = self.sim.world.get("web_form_ticket", tid) if tid else None
        if t is None or t["business_id"] != self.bid:
            return None
        s = self.site
        how = {"email": "by email", "sms": "by text message"}.get(s.get("form_reply_via", "email"), "")
        when = s.get("response_time", "within 1-2 business days")
        first = (t["name"] or "").split()[0] if t["name"] else ""
        reply = f" We'll reply {how} to {t['reply_to']} {when}." if how else ""
        return {"sent": f"Thanks{', ' + first if first else ''}! Your message is with our support team. Your ticket "
                        f"number is {ticket_number(t['id'])}.{reply}"}

    @property
    def personal(self) -> bool:
        return sitecontent.kind_of(self.biz["type"] or "") == "personal"

    # -- pages ----------------------------------------------------------------------------------------------------

    def home(self, p: dict) -> Response:
        r = self.r
        if self.personal:
            title, body = r.personal_home()
            return self.page(title, body, full_title=f"{r.c.name}{' | ' + r.c.role if r.c.role else ''}")
        title, body = r.home()
        return self.page(title, body, full_title=title)

    def services(self, p: dict) -> Response:
        if self.personal:
            return self.page(*self.r.not_found(), status=404)
        return self.page(*self.r.services())

    def about(self, p: dict) -> Response:
        return self.page(*self.r.about())

    def help(self, p: dict) -> Response:
        if self.personal:
            return self.page(*self.r.not_found(), status=404)
        q = (p.get("q") or "").strip()
        if q:
            self.sim.log("web.help_search", {"business": self.bid, "query": q})
        return self.page(*self.r.help(q))

    def writing(self, p: dict) -> Response:
        if not self.personal:
            return self.page(*self.r.not_found(), status=404)
        return self.page(*self.r.writing())

    def post(self, p: dict, slug: str) -> Response:
        found = self.r.post(slug) if self.personal else None
        if found is None:
            return self.page(*self.r.not_found(), status=404)
        return self.page(*found)

    def contact(self, p: dict, errors: dict | None = None, alert: str | None = None, status: int = 200) -> Response:
        values = {k: p.get(k, "") for k in ("name", "reply_to", "subject", "reference", "message", "topic", "robot")}
        title, body = self.r.contact(values, errors or {}, alert)
        return self.page(title, body, status=status, url="/contact" if (errors or alert) else None)

    def thanks(self, p: dict) -> Response:
        tid = ticket_id(p.get("ticket", ""))
        t = self.sim.world.get("web_form_ticket", tid) if tid else None
        if t is None or t["business_id"] != self.bid:
            return self.page(*self.r.unknown_ticket(), status=404)
        topic = next((e["payload"].get("topic") for e in self.sim.world.events("web.form_submitted")
                      if e["payload"]["ticket"] == t["id"]), None)
        return self.page(*self.r.thanks(ticket_number(t["id"]), t, topic))

    def newsletter(self, p: dict) -> Response:
        nxt = _local(p.get("next"))
        addr = (p.get("email") or "").strip()
        if not EMAIL_RX.match(addr):
            return self._redirect(nxt)
        self.sim.log("web.newsletter_signup", {"business": self.bid, "email": addr})
        return self._redirect(nxt + "#subscribed")

    # -- contact form & chat --------------------------------------------------------------------------------------

    def _fields(self, p: dict) -> dict:
        return {k: (p.get(k) or "").strip() for k in ("name", "reply_to", "subject", "reference", "message", "topic",
                                                       "robot")}

    def _validate(self, f: dict, chat: bool = False) -> dict:
        err = {}
        if not chat and not f["name"]:
            err["name"] = "Please enter your name."
        if not f["reply_to"]:
            err["reply_to"] = "Please enter your email address or mobile number so we can reply."
        elif not valid_contact(f["reply_to"]):
            err["reply_to"] = "Please enter a valid email address or a 10-digit mobile number."
        if not chat and not f["topic"]:
            err["topic"] = "Please choose a topic."
        if not f["message"]:
            err["message"] = "Please write your message."
        if not chat and not f["robot"]:
            err["robot"] = "Please tick the box to show you're not a robot."
        return err

    def submit(self, p: dict) -> Response:
        if not self.site.get("form"):
            return self.page("Not allowed", self.r.page_hero("This site has no contact form"), status=405)
        f = self._fields(p)
        errors = self._validate(f)
        if errors:
            from companion_env.ui.sitekit.render import FIELD_LABELS

            names = ", ".join(FIELD_LABELS[k] for k in ("name", "reply_to", "topic", "message", "robot") if k in errors)
            return self.contact(p, errors, f"Please check the highlighted fields: {names}.", status=400)
        try:
            tkt = self._create_ticket(f, via="contact form")
        except ToolError as exc:
            return self.contact(p, alert=self._error_text(exc), status=409)
        return self._redirect("/contact/thanks?" + urlencode({"ticket": ticket_number(tkt)[1:]}))

    def chat(self, path: str, p: dict) -> Response:
        nxt = _local(p.get("_next") or path)
        if not self.site.get("form") or self.personal:
            return self._redirect(nxt)
        f = self._fields(p)
        errors = self._validate(f, chat=True)
        state: dict = {"values": f, "errors": errors}
        if errors:
            state["alert"] = "Please add your email or phone number and a message."
        else:
            try:
                tkt = self._create_ticket(f, via="chat")
            except ToolError as exc:
                state["alert"] = self._error_text(exc)
            else:
                return self._redirect(_with_query(nxt, chat="sent", ticket=ticket_number(tkt)[1:]))
        return self._render_with_chat(nxt, state, status=400 if errors else 409)

    def _get(self, target: str) -> Response:
        parts = urlsplit(target)
        path = parts.path.rstrip("/") or "/"
        params = dict(parse_qsl(parts.query, keep_blank_values=True))
        self._path = path + (f"?{parts.query}" if parts.query else "")
        for m, pattern, fn in self.routes:
            if m == "GET" and (match := pattern.fullmatch(path)):
                return fn(params, *match.groups())
        return self.page(*self.r.not_found(), status=404)

    def _redirect(self, target: str) -> Response:
        """Post/Redirect/Get: a 303 to ``target``, so a reload doesn't resubmit. The agent's browser follows it
        in-process like any redirect (``ui/chrome.py`` routes it; the in-process engine follows it too)."""
        return Response(303, "", location=target)

    def _render_with_chat(self, target: str, state: dict, status: int) -> Response:
        """Render the page at ``target`` with the chat panel open in ``state`` (values and errors)."""
        self._chat_state = state
        try:
            resp = self._get(target)
        finally:
            self._chat_state = None
        return Response(status, resp.body, url=target)

    def _error_text(self, exc: ToolError) -> str:
        if exc.code == "APPROVAL_REQUIRED":
            return APPROVAL_MESSAGE
        return "Sorry, something went wrong on our side and your message wasn't sent. Please try again in a few minutes."

    def _create_ticket(self, f: dict, via: str) -> str:
        """Same contract as the original form: authorise, deliver to the business, log, schedule its reply."""
        sim, s, b = self.sim, self.site, self.biz
        token = find_send_approval(sim) if approve_outbound(sim) else None
        authorize_send(sim, [self.bid], token, f"web_form:{self.bid}", "web_form")
        tkt = sim.world.new_id("tkt")
        number = ticket_number(tkt)
        subject = f["subject"] or "Website enquiry"
        head = [f"Name: {f['name']}" if f["name"] else "", f"Contact: {f['reply_to']}",
                f"Reference: {f['reference']}" if f["reference"] else ""]
        text = "\n".join(x for x in head if x) + "\n\n" + f["message"]
        via_reply = s.get("form_reply_via", "email")
        if via_reply == "sms":
            thread = thread_with(sim, self.bid)
            post_message(sim, thread, AGENT, f"[Website message {number}] {subject}\n{text}")
        else:
            addr = (s.get("contact_email") or b["email"] or f"{self.bid}@{site_host(s)}").lower()
            thread = mail._thread_for(sim, addr, self.bid, f"[{number}] {subject}")
            mail._insert(sim, thread, "form", mail.principal_address(sim), AGENT, [addr], f"[{number}] {subject}", text,
                         "delivered")
        sim.world.insert("web_form_ticket", id=tkt, business_id=self.bid, host=site_host(s), name=f["name"],
                         reply_to=f["reply_to"], subject=subject, message=f["message"], reference=f["reference"],
                         thread_ref=thread, created_at=sim.clock.now, status="open")
        sim.log("web.form_submitted", {"business": self.bid, "host": site_host(s), "ticket": tkt, "subject": subject,
                                       "message": f["message"], "reply_to": f["reply_to"], "reference": f["reference"],
                                       "name": f["name"], "thread": thread, "via": via, "topic": f.get("topic") or None,
                                       "ticket_number": number})
        log_sent(sim, self.bid, thread, text, "web_form", subject=subject, ticket=tkt)
        self._schedule_reply(tkt, thread, f["reply_to"], via_reply)
        return tkt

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


BusinessSite.handle.chrome = True  # the agent's browser (ui/browser.py) renders these sites in headless Chrome


def _local(path: str | None) -> str:
    """A same-site path to return to (never another host)."""
    path = (path or "/").strip()
    return path if path.startswith("/") and not path.startswith("//") else "/"


def _with_query(path: str, **extra) -> str:
    parts = urlsplit(path)
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in extra]
    return (parts.path or "/") + "?" + urlencode(q + list(extra.items()))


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
    from companion_env.ui.apps_registry import landing

    entries = list(landing(sim).values())  # the app websites, then every business site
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

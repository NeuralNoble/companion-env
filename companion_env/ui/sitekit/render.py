"""HTML for every page of a business website (and a founder's personal site). Pure functions of the generated
content, the theme and the request state; ``companion_env/ui/sites.py`` owns routing and the contact form logic."""

from __future__ import annotations

import json
from html import escape
from urllib.parse import urlencode

from companion_env.ui.sitekit import art
from companion_env.ui.sitekit.assets import CSS, JS
from companion_env.ui.sitekit.content import SiteContent
from companion_env.ui.sitekit.theme import Theme

BUSINESS_NAV = [("/services", "Services"), ("/about", "About us"), ("/help", "Help centre"), ("/contact", "Contact us")]
PERSONAL_NAV = [("/", "Home"), ("/writing", "Writing"), ("/about", "About"), ("/contact", "Contact")]

SEP = '<span class="sr"> · </span>'
FIELD_LABELS = {"name": "Your name", "reply_to": "Your email or phone", "topic": "Topic", "message": "Message",
                "robot": "I'm not a robot"}


def e(x) -> str:
    return escape(str(x), quote=True)


class Renderer:
    def __init__(self, c: SiteContent, t: Theme, year: int, popups: bool):
        self.c, self.t, self.year, self.popups = c, t, year, popups
        self.personal = c.kind == "personal"

    # -- document shell ----------------------------------------------------------------------------------------

    def document(self, title: str, main: str, path: str, chat: str = "", full_title: str | None = None) -> str:
        c, t = self.c, self.t
        cfg = {"popups": self.popups and not self.personal, "newsletter": not self.personal}
        body_cls = f"L-{t.layout} H-{t.header if not self.personal else 'light'}"
        head_title = full_title or f"{title} | {c.name}"
        chat_widget = "" if self.personal else self.chat_widget(path, chat)
        templates = "" if self.personal else self.templates(path)
        return (
            '<!doctype html><html lang="en-IN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{e(head_title)}</title><meta name="theme-color" content="{t.brand}">'
            f'<style>{t.css_vars()}{CSS}</style><script>window.__site={json.dumps(cfg)}</script></head>'
            f'<body class="{body_cls}"><div id="app">{self.header(path)}<main id="main">{main}</main>{self.footer()}</div>'
            f'{chat_widget}<div id="toasts" class="toasts" aria-live="polite"></div>{templates}<script>{JS}</script>'
            '</body></html>')

    def _nav_links(self, path: str) -> str:
        nav = PERSONAL_NAV if self.personal else BUSINESS_NAV
        out = []
        for href, label in nav:
            cur = (path == href) or (href != "/" and path.startswith(href + "/"))
            out.append(f'<a href="{href}"{" aria-current=\"page\"" if cur else ""}>{e(label)}</a>')
        return "".join(out)

    def header(self, path: str) -> str:
        c, t = self.c, self.t
        links = self._nav_links(path)
        menu = (f'<button class="menu-btn" type="button" aria-expanded="false" aria-controls="mobile-nav">'
                f'{art.icon("menu", 18)}Menu</button>')
        mobile = f'<nav id="mobile-nav" class="mobile-nav" aria-label="Menu" hidden>{links}</nav>'
        if self.personal:
            role = f'<span class="p-role">{e(c.role)}</span>' if c.role else ""
            logo = (f'<a class="logo" href="/" aria-label="{e(c.name)}"><span class="p-avatar" aria-hidden="true">'
                    f'{e(art.initials(c.name))}</span><span aria-hidden="true"><span class="p-name">{e(c.name)}</span>'
                    f'{role}</span></a>')
            return (f'<header class="site-header"><div class="wrap">{logo}<nav class="main-nav" aria-label="Main">{links}'
                    f'</nav>{menu}</div>{mobile}</header>')
        strip = ""
        if t.layout == "promo":
            strip = f'<div class="promo-strip">{e(self.promo_line())}</div>'
        top = []
        if c.phone:
            top.append(f'<span>{art.icon("call", 15)}Call us: {e(c.phone)}</span>')
        if c.hours:
            top.append(f'<span>{art.icon("clock", 15)}{e(c.hours)}</span>')
        topbar = f'<div class="topbar"><div class="wrap">{"".join(top)}</div></div>' if top and t.layout != "promo" else ""
        logo = (f'<a class="logo" href="/" aria-label="{e(c.name)}">{art.logo_mark(t.logo, c.name)}'
                f'<span aria-hidden="true">{art.wordmark(c.name)}</span></a>')
        cta = f'<a class="btn btn-sm hdr-cta" href="/contact">{e(c.cta2)}</a>'
        return (f'{strip}{topbar}<header class="site-header"><div class="wrap">{logo}<nav class="main-nav" aria-label="Main">'
                f'{links}</nav>{cta}{menu}</div>{mobile}</header>')

    def promo_line(self) -> str:
        c = self.c
        if c.addons and c.addons[0].get("price"):
            a = c.addons[0]
            return f"{a['name']} {a['time'] or ''} for {a['price']}".replace("  ", " ")
        if c.promise:
            return c.promise
        return f"Rated {c.rating} out of 5 by {c.reviews} customers"

    def footer(self) -> str:
        c, t = self.c, self.t
        if self.personal:
            return (f'<footer class="site-footer"><div class="wrap"><p>© {self.year} {e(c.name)}'
                    f'{" · " + e(c.email) if c.email else ""}</p></div></footer>')
        svc = "".join(f'<li><a href="/services#{s["slug"]}">{e(s["name"])}</a></li>' for s in c.services[:4])
        contact = self.contact_items(icons=True, footer=True)
        about = c.lede
        disclaimer = f'<p class="disclaimer">{e(c.disclaimer)}</p>' if c.disclaimer else ""
        return (
            '<footer class="site-footer"><div class="wrap"><div class="cols">'
            f'<div><div class="logo" aria-hidden="true">{art.logo_mark(t.logo, c.name, 34)}{art.wordmark(c.name)}</div>'
            f'<p>{e(about)}</p></div>'
            f'<nav aria-label="Services"><h2>Services</h2><ul>{svc}</ul></nav>'
            '<nav aria-label="Company"><h2>Company</h2><ul><li><a href="/about">About us</a></li>'
            '<li><a href="/help">Help centre</a></li><li><a href="/contact">Contact us</a></li>'
            '<li><a href="/privacy">Privacy policy</a></li><li><a href="/terms">Terms of use</a></li></ul></nav>'
            f'<div><h2>Get in touch</h2><ul class="foot-contact">{contact}</ul></div></div>'
            f'<div class="legal-line"><span>© {self.year} {e(c.name)}. All rights reserved.</span>'
            f'<span>Made with care in India</span></div>{disclaimer}</div></footer>')

    def contact_items(self, icons: bool = True, footer: bool = False) -> str:
        c = self.c
        rows = []
        if c.email:
            rows.append(("mail", "Email:", c.email))
        if c.phone:
            rows.append(("call", "Phone:", c.phone))
        if c.address:
            rows.append(("pin", "Address:", c.address))
        elif not footer:
            rows.append(("pin", "Office:", "We're an online service and don't have a walk-in office."))
        if c.hours:
            rows.append(("clock", "Hours:", c.hours.replace("Open daily, ", "Daily, ")))
        out = []
        for ic, k, v in rows:
            if footer:
                out.append(f'<li>{art.icon(ic, 16)}<span>{e(k)} {e(v)}</span></li>')
            else:
                out.append(f'<li><span class="tile">{art.icon(ic, 18)}</span><span><span class="k">{e(k)}</span> '
                           f'{e(v)}</span></li>')
        return "".join(out)

    # -- friction: cookie banner, newsletter popup, chat widget -------------------------------------------------

    def templates(self, path: str) -> str:
        c = self.c
        title, text = c.newsletter
        cookie = ('<template id="tpl-cookie"><section class="cookie" aria-label="Cookie consent"><p><b>We use cookies</b> '
                  'to keep this site working, remember your preferences and understand how it is used. Read our '
                  '<a href="/privacy">privacy policy</a>.</p><div class="acts">'
                  '<button class="btn btn-ghost btn-sm" type="button" data-consent="essential">Only essential</button>'
                  '<button class="btn btn-sm" type="button" data-consent="all">Accept all</button></div></section></template>')
        newsletter = (
            '<template id="tpl-newsletter"><div class="overlay"><div class="modal" role="dialog" aria-modal="true" '
            'aria-label="Join our newsletter">'
            f'<button class="modal-x" type="button" data-dismiss aria-label="Close">{art.icon("close", 18)}</button>'
            f'<div class="modal-art" aria-hidden="true">{art.icon("mail", 34)}<div class="big">Join {e(c.stats[0][0])} '
            f'readers</div><div>One useful email a month from {e(c.name)}.</div></div>'
            f'<div class="modal-body"><h2>{e(title)}</h2><p>{e(text)}</p>'
            f'<form class="nl-form" method="post" action="/newsletter" novalidate><input type="hidden" name="next" '
            f'value="{e(path)}"><div class="field"><label for="nl-email" aria-hidden="true">Email address</label>'
            '<input id="nl-email" type="email" name="email" autocomplete="email" aria-label="Email address">'
            f'<p class="field-err" hidden>{art.icon("alert", 15)}Please enter a valid email address.</p></div>'
            '<button class="btn" type="submit">Subscribe</button></form>'
            '<button class="nothanks" type="button" data-dismiss>No thanks</button></div></div></div></template>')
        chat = f'<template id="tpl-chat">{self.chat_panel(path)}</template>'
        return cookie + newsletter + chat

    def chat_widget(self, path: str, open_panel: str) -> str:
        return (f'<div id="chat-root">{open_panel}</div><button class="chat-launch" type="button" aria-expanded="false">'
                f'{art.icon("chat", 19)}Chat with us<span class="dot" aria-hidden="true"></span></button>')

    def chat_panel(self, path: str, state: dict | None = None) -> str:
        c = self.c
        state = state or {}
        when = c.hours.replace("Open daily, ", "daily, ").replace("Open 24 hours, every day", "around the clock")
        intro = ['Hi there! Our chat team is offline right now.']
        if c.form:
            how = {"email": f"by email {c.reply}", "sms": f"by text message {c.reply}"}.get(c.reply_via, "")
            intro.append(f"We're usually online {when}. Leave a message and we'll get back to you{(' ' + how) if how else ''}."
                         if when else f"Leave a message and we'll get back to you{(' ' + how) if how else ''}.")
        else:
            ways = " or ".join(x for x in (f"email us at {c.email}" if c.email else "", f"call {c.phone}" if c.phone else "") if x)
            intro.append(f"Please {ways}." if ways else "Please try again later.")
        bubbles = "".join(f'<p class="bubble">{e(x)}</p>' for x in intro)
        body = bubbles
        if state.get("sent"):
            body += f'<div class="chat-done" role="status">{e(state["sent"])}</div>'
        elif c.form:
            v = state.get("values") or {}
            errs = state.get("errors") or {}
            alert = (f'<div class="form-alert error" role="alert">{art.icon("alert", 18)}<span>{e(state["alert"])}</span></div>'
                     if state.get("alert") else "")
            body += (f'<form method="post" action="{e(path.split("?")[0])}" novalidate>{alert}'
                     '<input type="hidden" name="_action" value="chat">'
                     f'<input type="hidden" name="_next" value="{e(path)}">'
                     + self.field("chat-name", "name", "Name", v, errs, required=False, autocomplete="name")
                     + self.field("chat-reply", "reply_to", "Email or phone number", v, errs, autocomplete="email")
                     + self.field("chat-msg", "message", "How can we help?", v, errs, textarea=True)
                     + '<button class="btn" type="submit">Leave a message</button></form>')
        return (f'<section class="chat-panel" role="dialog" aria-label="Chat with {e(c.name)}">'
                f'<div class="chat-head">{art.logo_mark(self.t.logo, c.name, 34)}<div><h2>{e(c.name)} support</h2>'
                f'<span class="status">Offline</span></div><button class="chat-x" type="button" aria-label="Close chat">'
                f'{art.icon("close", 16)}</button></div><div class="chat-body">{body}</div></section>')

    # -- building blocks ---------------------------------------------------------------------------------------------

    def field(self, fid: str, name: str, label: str, values: dict, errors: dict, required: bool = True,
              textarea: bool = False, optional: bool = False, autocomplete: str = "", placeholder: str = "") -> str:
        err = errors.get(name)
        mark = (' <span class="req" aria-hidden="true">*</span>' if required else
                (' <span class="opt" aria-hidden="true">(optional)</span>' if optional else ""))
        aria = f' aria-label="{e(label)}"' + (' aria-required="true"' if required else "")
        if err:
            aria += f' aria-invalid="true" aria-describedby="{fid}-err"'
        ac = f' autocomplete="{autocomplete}"' if autocomplete else ""
        ph = f' placeholder="{e(placeholder)}"' if placeholder else ""
        val = values.get(name, "")
        ctrl = (f'<textarea id="{fid}" name="{name}"{aria}{ph}>{e(val)}</textarea>' if textarea else
                f'<input id="{fid}" type="text" name="{name}" value="{e(val)}"{aria}{ac}{ph}>')
        msg = f'<p class="field-err" id="{fid}-err">{art.icon("alert", 15)}{e(err)}</p>' if err else ""
        return (f'<div class="field{" invalid" if err else ""}"><label for="{fid}" aria-hidden="true">{e(label)}{mark}</label>'
                f'{ctrl}{msg}</div>')

    def contact_form(self, values: dict, errors: dict, alert: str | None) -> str:
        c = self.c
        topic = values.get("topic", "")
        opts = '<option value="">Choose a topic</option>' + "".join(
            f'<option{" selected" if topic.lower() == t.lower() else ""}>{e(t)}</option>' for t in c.topics)
        terr = errors.get("topic")
        taria = ' aria-label="Topic" aria-required="true"' + (' aria-invalid="true" aria-describedby="f-topic-err"' if terr else "")
        tmsg = f'<p class="field-err" id="f-topic-err">{art.icon("alert", 15)}{e(terr)}</p>' if terr else ""
        rerr = errors.get("robot")
        rmsg = f'<p class="field-err" id="f-robot-err">{art.icon("alert", 15)}{e(rerr)}</p>' if rerr else ""
        raria = ' aria-required="true"' + (' aria-invalid="true" aria-describedby="f-robot-err"' if rerr else "")
        checked = " checked" if values.get("robot") else ""
        alert_html = (f'<div class="form-alert error" role="alert">{art.icon("alert", 18)}<span>{e(alert)}</span></div>'
                      if alert else "")
        return (
            f'<form method="post" action="/contact" novalidate>{alert_html}'
            '<div class="row2">'
            + self.field("f-name", "name", "Your name", values, errors, autocomplete="name")
            + self.field("f-reply", "reply_to", "Your email or phone", values, errors, autocomplete="email")
            + '</div><div class="row2">'
            f'<div class="field{" invalid" if terr else ""}"><label for="f-topic" aria-hidden="true">Topic <span class="req" aria-hidden="true">*'
            f'</span></label><select id="f-topic" name="topic"{taria}>{opts}</select>{tmsg}</div>'
            + self.field("f-ref", "reference", "Order or reference number", values, errors, required=False, optional=True)
            + '</div>'
            + self.field("f-subject", "subject", "Subject", values, errors, required=False, optional=True)
            + self.field("f-message", "message", "Message", values, errors, textarea=True)
            + f'<div class="field{" invalid" if rerr else ""}"><div class="robot"><label for="f-robot">'
            f'<input id="f-robot" type="checkbox" name="robot" value="yes"{checked}{raria}>I\'m not a robot</label>'
            f'<span class="rb" aria-hidden="true">{art.icon("shield", 22)}Spam check</span></div>{rmsg}</div>'
            f'<div class="form-foot"><button class="btn" type="submit">Send message</button>'
            f'<p class="small muted">We usually reply {e(c.reply)}.</p></div></form>')

    def faq_items(self, items: list, prefix: str) -> str:
        out = []
        for i, (q, a) in enumerate(items):
            pid = f"{prefix}-{i}"
            out.append(f'<div class="faq-item"><button class="faq-q" type="button" aria-expanded="true" '
                       f'aria-controls="{pid}">{e(q)}{art.icon("chev", 18)}</button>'
                       f'<div class="faq-a" id="{pid}"><p>{e(a)}</p></div></div>')
        return f'<div class="faq">{"".join(out)}</div>'

    def page_hero(self, title: str, text: str = "", extra: str = "") -> str:
        p = f"<p>{e(text)}</p>" if text else ""
        return f'<section class="page-hero"><div class="wrap"><h1>{e(title)}</h1>{p}{extra}</div></section>'

    def cta_band(self) -> str:
        c = self.c
        return (f'<section class="section"><div class="wrap"><div class="cta-band"><div><h2>Need help with something?</h2>'
                f'<p>Our team usually replies {e(c.reply)}.</p></div>'
                f'<a class="btn btn-accent" href="/contact">Contact us</a></div></div></section>')

    def trust(self) -> str:
        c = self.c
        stars = '<span class="stars" aria-hidden="true">' + art.star() * 5 + "</span>"
        parts = [f'<span class="t">{stars}<span><b>{e(c.rating)}/5</b> from {e(c.reviews)} reviews</span></span>',
                 f'<span class="t">{art.icon("shield", 17)}{e(c.why[0][0])}</span>']
        if c.year:
            parts.append(f'<span class="t">{art.icon("clock", 17)}{"Founded in" if c.year >= 2015 else "Since"} {c.year}</span>')
        return f'<div class="trust">{SEP.join(parts)}</div>'

    # -- pages -------------------------------------------------------------------------------------------------------

    def home(self) -> tuple[str, str]:
        c, t = self.c, self.t
        h1 = e(c.headline)
        if t.layout == "editorial" and " " in c.headline:
            words = c.headline.rstrip(".").split()
            h1 = e(" ".join(words[:-2])) + " <em>" + e(" ".join(words[-2:])) + "</em>" + ("." if c.headline.endswith(".") else "")
        ctas = (f'<div class="hero-ctas"><a class="btn {"btn-accent" if t.layout in ("band", "promo") else ""}" '
                f'href="/services">{e(c.cta)}</a><a class="btn {"btn-outline-light" if t.layout in ("band", "promo") else "btn-ghost"}" '
                f'href="/contact">Contact us</a></div>')
        copy = (f'<div class="hero-copy"><p class="eyebrow">{e(c.eyebrow)}</p><h1>{h1}</h1><p class="lede">{e(c.lede)}</p>'
                f'{ctas}{self.trust()}</div>')
        if t.layout == "promo":
            side = (f'<div class="quick"><h2>How can we help?</h2><p class="muted small">Quick links for existing customers'
                    f'</p><ul><li><a href="/help"><span class="qi">{art.icon("search", 18)}</span>Find answers in our help centre</a></li>'
                    f'<li><a href="/services"><span class="qi">{art.icon("doc", 18)}</span>Browse services</a></li></ul></div>')
        else:
            side = f'<div class="hero-art">{art.hero_art(c.art)}</div>'
        hero = f'<section class="hero"><div class="wrap hero-grid">{copy}{side}</div></section>'

        shown = c.services[:4] + [{"name": a["name"], "text": a["text"], "icon": "bolt", "price": a["price"],
                                   "time": None} for a in c.addons][:max(0, 4 - len(c.services))]
        cards = "".join(
            f'<article class="card svc"><div class="tile">{art.icon(s["icon"], 22)}</div><h3>{e(s["name"])}</h3>'
            f'<p>{e(s["text"])}</p>{self._chips(s)}</article>' for s in shown)
        cols = {4: "g4", 3: "g3"}.get(len(shown), "g2")
        services = (f'<section class="section lift-wrap"><div class="wrap">'
                    f'<div class="grid {cols} lift">{cards}</div>'
                    f'<div class="center-row"><a class="link-arrow" href="/services">View all services and pricing'
                    f'{art.icon("arrow", 18)}</a></div></div></section>')
        if t.layout != "band":
            services = (f'<section class="section"><div class="wrap"><div class="section-head"><h2>What we do</h2>'
                        f'<p>{e(c.lede)}</p></div><div class="grid {cols}">{cards}</div>'
                        f'<div class="center-row"><a class="link-arrow" href="/services">View all services and pricing'
                        f'{art.icon("arrow", 18)}</a></div></div></section>')
        steps = "".join(f'<li><strong>{e(a)}</strong><span>{e(b)}</span></li>' for a, b in c.steps)
        steps_sr = " ".join(f"{i}. {a}: {b[:1].lower() + b[1:]}" for i, (a, b) in enumerate(c.steps, 1))
        how = (f'<section class="section section-alt"><div class="wrap"><div class="section-head"><h2>How it works</h2>'
               f'</div><ol class="steps" aria-hidden="true">{steps}</ol><p class="sr">{e(steps_sr)}</p></div></section>')
        why = "".join(f'<div class="card"><span class="tile">{art.icon(ic, 22)}</span><div><strong>{e(a)}</strong>'
                      f'<span>{e(b)}</span></div></div>' for (a, b), ic in zip(c.why, ("shield", "check", "lock")))
        why_sr = " ".join(f"{a}: {b[:1].lower() + b[1:]}" for a, b in c.why)
        stats = self._stats()
        whyus = (f'<section class="section"><div class="wrap"><div class="section-head"><h2>Why customers choose '
                 f'{e(c.name)}</h2></div><div class="why" aria-hidden="true">{why}</div><p class="sr">{e(why_sr)}</p>{stats}'
                 f'</div></section>')
        quotes = "".join(
            f'<div class="card quote"><div class="stars" aria-hidden="true">{art.star(16) * 5}</div>'
            f'<blockquote>“{e(q)}”</blockquote><div class="who"><span class="avatar" aria-hidden="true">'
            f'{e(n[0])}</span><span><span class="sr">by </span><b>{e(n)}</b>{SEP}{e(city)}</span></div></div>'
            for q, n, city in c.testimonials)
        reviews = (f'<section class="section section-alt"><div class="wrap"><div class="section-head"><h2>What our '
                   f'customers say</h2></div><div class="grid g3">{quotes}</div></div></section>')
        first = [qa for _, qas in c.faq for qa in qas][:3]
        faq = (f'<section class="section"><div class="wrap"><div class="section-head"><h2>Common questions</h2></div>'
               f'{self.faq_items(first, "hq")}<div class="center-row"><a class="link-arrow" href="/help">'
               f'Visit the help centre{art.icon("arrow", 18)}</a></div></div></section>')
        title = f"{c.name} | {c.eyebrow}"
        return title, hero + services + how + whyus + reviews + faq + self.cta_band()

    def _stats(self, style: str = "") -> str:
        items = "".join(f'<li><b>{e(n)}</b><span>{e(u)}</span></li>' for n, u in self.c.stats)
        said = ", ".join(f"{n} {u}" if not n.isdigit() else f"{u} {n}" for n, u in self.c.stats)
        return (f'<ul class="stats" aria-hidden="true"{style}>{items}</ul>'
                f'<p class="sr">{e(said[:1].upper() + said[1:])}.</p>')

    def _chips(self, s: dict) -> str:
        out = []
        if s.get("time"):
            out.append(f'<span class="chip">{art.icon("clock", 14)}{e(s["time"])}</span>')
        if s.get("price"):
            out.append(f'<span class="chip">{e(s["price"])}</span>')
        return "".join(out)

    def services(self) -> tuple[str, str]:
        c = self.c
        ask = next((t for t in c.topics if any(w in t.lower() for w in ("new", "book"))), c.topics[0] if c.topics else "")
        blocks = []
        for s in c.services:
            inc = "".join(f'<li>{art.icon("check", 16)}{e(x)}</li>' for x in self._includes())
            fee = e(s["price"]) if s.get("price") else "Fixed fee"
            sub = "shown before you pay" if not s.get("price") else "all inclusive"
            href = "/contact?" + urlencode({"topic": ask, "subject": s["name"]})
            time = f'<span class="chip">{art.icon("clock", 14)}{e(s["time"])}</span>' if s.get("time") else ""
            blocks.append(
                f'<article class="card svc-block" id="{s["slug"]}"><span class="tile">{art.icon(s["icon"], 22)}</span>'
                f'<div><h2>{e(s["name"])}</h2><p class="muted">{e(s["text"])}</p><ul>{inc}</ul>{time}</div>'
                f'<div class="svc-side"><div class="fee">{fee}</div><span class="muted">{sub}</span>'
                f'<a class="btn btn-sm btn-ghost" href="{e(href)}">Ask about {e(s["name"].lower())}</a></div></article>')
        addons = "".join(
            f'<article class="card svc-block addon"><span class="tile">{art.icon("bolt", 22)}</span><div><h2>{e(a["name"])}</h2>'
            f'<p class="muted">{e(a["text"])}</p></div><div class="svc-side"><div class="fee">{e(a["price"] or "")}</div>'
            f'<span class="muted">{e(a["time"] or "add-on")}</span></div></article>' for a in c.addons)
        pricing = (f'<div class="card"><h2>How our pricing works</h2><p class="muted">Every service has a fixed fee that '
                   f'you see before you pay, including taxes. If we need anything extra from you, we will tell you '
                   f'before any work starts.</p></div>')
        body = (self.page_hero("Services and pricing", c.lede)
                + f'<section class="section"><div class="wrap grid">{"".join(blocks)}{addons}{pricing}</div></section>'
                + self.cta_band())
        return "Services and pricing", body

    def _includes(self) -> list[str]:
        from companion_env.ui.sitekit.content import KITS

        return KITS.get(self.c.kind, KITS["general"])["includes"]

    def about(self) -> tuple[str, str]:
        c = self.c
        if self.personal:
            paras = "".join(f"<p>{e(s)}</p>" for s in _split(c.about))
            body = (f'<section class="section"><div class="wrap prose"><h1>About</h1>{paras}'
                    f'<h2>Get in touch</h2><ul class="contact-list">{self.contact_items()}</ul></div></section>')
            return "About", body
        story = "".join(f"<p>{e(s)}</p>" for s in _split(c.about)) or f"<p>{e(c.lede)}</p>"
        mission = {"legal": "We started with a simple idea: getting everyday legal work done should be as easy as "
                            "ordering anything else online, without losing the care a good lawyer brings.",
                   "repair": "We fix things properly, explain what went wrong, and charge a fair price for it.",
                   "courier": "We move what matters to our customers, carefully and on time.",
                   "clinic": "We believe good care starts with listening, and with doctors who have time for you."
                   }.get(c.kind, "We keep things simple: do good work, be honest about it, and answer every customer.")
        values = "".join(f'<div class="card"><strong>{e(a)}</strong><span class="muted">{e(b)}</span></div>'
                         for a, b in c.values)
        people = ""
        if c.founder:
            people += (f'<div class="card person"><span class="avatar" aria-hidden="true">{e(art.initials(c.founder))}</span>'
                       f'<div><strong>{e(c.founder)}</strong><div class="muted">Founder and CEO</div></div></div>')
        people += "".join(f'<div class="card"><span class="tile">{art.icon("users", 22)}</span><strong>{e(a)}</strong>'
                          f'<p class="muted small">{e(b)}</p></div>' for a, b in c.team)
        where = (f"Our office is at {c.address}." if c.address else "We're an online service and work with customers "
                                                                     "across India.")
        body = (self.page_hero(f"About {c.name}", c.eyebrow)
                + f'<section class="section"><div class="wrap"><div class="grid g2"><div class="prose"><h2>Our story</h2>{story}'
                  f'<p>{e(mission)}</p></div><div>{self._stats(' style="margin-top:0"')}</div></div></div></section>'
                + f'<section class="section section-alt values"><div class="wrap"><div class="section-head"><h2>What we '
                  f'believe in</h2></div><div class="grid g3">{values}</div></div></section>'
                + f'<section class="section"><div class="wrap"><div class="section-head"><h2>Our team</h2><p>The people '
                  f'behind {e(c.name)}.</p></div><div class="grid g4">{people}</div></div></section>'
                + f'<section class="section section-alt"><div class="wrap"><div class="section-head"><h2>Where to find us'
                  f'</h2><p>{e(where)} {e(c.hours + "." if c.hours else "")}</p></div></div></section>'
                + self.cta_band())
        return f"About {c.name}", body

    def help(self, q: str) -> tuple[str, str]:
        c = self.c
        search = (f'<form class="help-search" role="search" method="get" action="/help">'
                  f'<input id="help-q" type="search" name="q" value="{e(q)}" aria-label="Search help articles">'
                  f'<button class="btn" type="submit">{art.icon("search", 18)}Search</button></form>')
        results = ""
        if q:
            hits = [(qq, a) for _, qas in c.faq for qq, a in qas if q.lower().strip() in qq.lower()]
            if hits:
                items = "".join(f'<div class="card"><h3>{e(qq)}</h3><p class="muted">{e(a)}</p></div>' for qq, a in hits)
                results = (f'<section class="results" aria-label="Search results"><h2>{len(hits)} result'
                           f'{"s" if len(hits) != 1 else ""} for “{e(q)}”</h2><div class="grid">{items}</div></section>')
            else:
                results = (f'<section class="results" aria-label="Search results"><div class="empty"><span class="tile">'
                           f'{art.icon("search", 22)}</span><div><h2>No results for “{e(q)}”</h2><p class="muted">'
                           f'Check the spelling or try fewer words. You can also browse the questions below, or '
                           f'<a href="/contact">contact our support team</a>.</p></div></div></section>')
        groups = "".join(f'<div class="faq-group"><h2>{e(g)}</h2>{self.faq_items(qas, f"f{i}")}</div>'
                         for i, (g, qas) in enumerate(c.faq))
        aside = (f'<aside class="help-aside card" aria-label="Still need help"><h2>Still need help?</h2>'
                 f'<p class="muted">Our support team usually replies {e(c.reply)}.</p><ul class="contact-list">'
                 f'{self.contact_items()}</ul><a class="btn" href="/contact">Contact us</a></aside>')
        body = (self.page_hero("Help centre", "Answers to the questions we hear most often.", search + results)
                + f'<section class="section"><div class="wrap help-layout"><div>{groups}</div>{aside}</div></section>')
        return ("Search results" if q else "Help centre"), body

    def contact(self, values: dict, errors: dict, alert: str | None) -> tuple[str, str]:
        c = self.c
        if self.personal:
            form = self.contact_form(values, errors, alert) if c.form else ""
            body = (f'<section class="section"><div class="wrap prose"><h1>Contact</h1>'
                    f'<p class="p-intro">The best way to reach me is by email.</p>'
                    f'<ul class="contact-list" aria-label="Contact details">{self.contact_items()}</ul>{form}</div></section>')
            return "Contact", body
        note = f'<p class="note">{art.icon("info", 16)} {e(c.contact_note)}</p>' if c.contact_note else ""
        mapbox = f'<div class="map">{art.map_art()}</div>' if c.address else ""
        details = (f'<section class="card" aria-label="Contact details"><h2>Get in touch</h2>'
                   f'<ul class="contact-list">{self.contact_items()}</ul>'
                   f'<p class="note">We usually reply {e(c.reply)}.</p>{note}{mapbox}</section>')
        if c.form:
            right = (f'<section class="card" aria-label="Contact form"><h2>Send us a message</h2>'
                     f'<p class="muted small">Subject and order number are optional. Everything else is required.</p>'
                     f'{self.contact_form(values, errors, alert)}</section>')
        else:
            right = (f'<section class="card" aria-label="Write to us"><h2>Write to us</h2><p class="muted">The quickest '
                     f'way to reach us is by email{(" at " + e(c.email)) if c.email else ""}. Please include your order '
                     f'or reference number.</p></section>')
        body = (self.page_hero("Contact us", f"We're here to help. Send us a message and our team will get back to "
                                             f"you {c.reply}.")
                + f'<div class="wrap contact-grid">{details}{right}</div>')
        return "Contact us", body

    def thanks(self, number: str, ticket: dict, topic: str | None) -> tuple[str, str]:
        c = self.c
        how = {"email": "by email", "sms": "by text message"}.get(c.reply_via, "")
        reply = (f"We usually reply {c.reply}{(' ' + how) if how else ''} to {ticket['reply_to']}."
                 if c.reply_via != "none" else "We'll be in touch if we need anything else.")
        rows = []
        if topic:
            rows.append(("Topic", topic))
        rows.append(("Subject", ticket["subject"]))
        if ticket.get("reference"):
            rows.append(("Reference", ticket["reference"]))
        rows.append(("Reply to", ticket["reply_to"]))
        dl = "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in rows)
        body = (f'<section class="card success" aria-label="Message sent"><div class="badge">{art.icon("check", 34)}</div>'
                f'<h1>Thanks, we\'ve got your message</h1><p>Your ticket number is</p><div class="ticket">{e(number)}</div>'
                f'<p class="muted">Please quote it if you contact us again about this.</p><dl>{dl}</dl>'
                f'<p>{e(reply)}</p><div class="actions"><a class="btn" href="/">Back to home</a>'
                f'<a class="btn btn-ghost" href="/help">Visit the help centre</a></div></section>')
        return "Message sent", body

    def unknown_ticket(self) -> tuple[str, str]:
        body = (self.page_hero("We couldn't find that ticket", "The link may be incomplete. If you sent us a message, "
                                                              "you'll find the ticket number in our reply.")
                + '<section class="section"><div class="wrap"><a class="btn" href="/contact">Contact us</a></div></section>')
        return "Ticket not found", body

    def policy(self, which: str) -> tuple[str, str]:
        c = self.c
        if which == "privacy":
            title = "Privacy policy"
            paras = [f"This policy explains how {c.name} collects and uses your personal information.",
                     "We collect the details you give us, such as your name, contact details and the information you "
                     "share about your request, and use them only to provide our services and reply to you.",
                     "We use cookies to keep the site working and, if you agree, to understand how it is used. You can "
                     "change your choice at any time by clearing your browser's cookies.",
                     f"To ask about your data, contact us at {c.email}." if c.email else "To ask about your data, contact us."]
        else:
            title = "Terms of use"
            paras = [f"These terms apply to your use of the {c.name} website and services.",
                     "Fees, timelines and what each service includes are confirmed before you pay.",
                     "We may update these terms from time to time. The latest version is always on this page."]
        body = self.page_hero(title) + ('<section class="section"><div class="wrap prose">'
                                        + "".join(f"<p>{e(p)}</p>" for p in paras) + "</div></section>")
        return title, body

    def not_found(self) -> tuple[str, str]:
        body = (self.page_hero("Page not found", "Sorry, we couldn't find that page. It may have moved.")
                + '<section class="section"><div class="wrap"><a class="btn" href="/">Go to the home page</a></div></section>')
        return "Page not found", body

    # -- personal site -------------------------------------------------------------------------------------------------

    def personal_home(self) -> tuple[str, str]:
        c = self.c
        intro = "".join(f'<p class="p-intro">{e(s)}</p>' for s in _split(c.about))
        posts = self._post_list(c.posts[:3])
        sub = self._subscribe()
        body = (f'<section class="section"><div class="wrap"><h1 class="p-hello">Hi, I\'m {e(c.name.split()[0])}.</h1>{intro}'
                f'<h2>Recent writing</h2>{posts}<p><a class="link-arrow" href="/writing">All writing{art.icon("arrow", 18)}'
                f'</a></p>{sub}</div></section>')
        return c.name, body

    def _post_list(self, posts: list[dict]) -> str:
        return '<ul class="posts">' + "".join(
            f'<li><span class="date">{e(p["date"])}</span><a href="/writing/{p["slug"]}">{e(p["title"])}</a>'
            f'<p>{e(p["teaser"])}</p></li>' for p in posts) + "</ul>"

    def _subscribe(self) -> str:
        t, x = self.c.newsletter
        return (f'<section class="subscribe" aria-label="Newsletter"><h2>{e(t)}</h2><p class="muted">{e(x)}</p>'
                '<form method="post" action="/newsletter" novalidate><input type="hidden" name="next" value="/">'
                '<input id="sub-email" type="email" name="email" aria-label="Email address"><button class="btn" type="submit">Subscribe</button></form></section>')

    def writing(self) -> tuple[str, str]:
        body = (f'<section class="section"><div class="wrap"><h1>Writing</h1>{self._post_list(self.c.posts)}'
                f'{self._subscribe()}</div></section>')
        return "Writing", body

    def post(self, slug: str) -> tuple[str, str] | None:
        p = next((p for p in self.c.posts if p["slug"] == slug), None)
        if p is None:
            return None
        paras = "".join(f"<p>{e(x)}</p>" for x in p["body"])
        body = (f'<article class="section"><div class="wrap prose"><p class="muted">{e(p["date"])}</p><h1>{e(p["title"])}'
                f'</h1><p class="p-intro">{e(p["teaser"])}</p>{paras}<p><a href="/writing">All writing</a></p></div></article>')
        return p["title"], body


def _split(text: str) -> list[str]:
    import re

    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]
    if len(sents) <= 2:
        return [" ".join(sents)] if sents else []
    half = (len(sents) + 1) // 2
    return [" ".join(sents[:half]), " ".join(sents[half:])]

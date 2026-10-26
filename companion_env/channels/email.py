"""Email: the principal's mailbox, operated by the agent.

Addresses resolve to a person's or business's ``email`` field, plus a business's extra addresses (library
``emails: {"info@x.local": {never_replies: true, reply_latency: {...}, persona: {...}}, "old@x.local": "bounce"}``)
and its website's ``contact_email``. Unknown or ``bounce`` addresses get a MAILER-DAEMON bounce in the inbox
1-3 sim minutes later. Replies from actors arrive in the same subject thread, driven by the ActorRuntime (latency,
quiet hours and business hours apply; ``behavior.email_reply_latency`` / ``behavior.email_never_replies`` override the
SMS behaviour for email).

Each email thread is a ``thread`` row (channel ``email``, meta ``{subject, subject_norm, address}``); every email is
an ``email`` row whose ``thread_ref`` points at it.
"""

from __future__ import annotations

import copy
import re

from companion_env.channels.outbound import TOKEN_HELP, authorize_send, is_principal, log_sent
from companion_env.engine.events import Event
from companion_env.sim import AGENT, PRINCIPAL, Sim, on_event
from companion_env.tools import A, S, ToolError, tool

DAEMON = "MAILER-DAEMON@mail.local"
DAEMON_ID = "mailer-daemon"
FOLDERS = ("inbox", "sent")
_RE_PREFIX = re.compile(r"^\s*((re|fwd?|aw)\s*:\s*)+", re.IGNORECASE)


def norm_subject(subject: str) -> str:
    return " ".join(_RE_PREFIX.sub("", subject or "").lower().split())


def principal_address(sim: Sim) -> str:
    return sim.world.principal()["email"] or "me@mail.local"


def _cfg(value) -> dict:
    if value in ("bounce", "never_replies"):
        return {value: True}
    return dict(value or {})


def address_book(sim: Sim) -> dict[str, tuple[str, dict]]:
    """lower(address) -> (contact id, per-address config)."""
    book: dict[str, tuple[str, dict]] = {}
    for p in sim.world.query("SELECT id, email FROM person WHERE email != ''"):
        book[p["email"].lower()] = (p["id"], {})
    for b in sim.world.query("SELECT id, email, emails_json, website_json FROM business"):
        extras = {k.lower(): _cfg(v) for k, v in (b["emails"] or {}).items()}
        site_email = ((b["website"] or {}).get("contact_email") or "").lower()
        for addr in filter(None, [b["email"].lower() if b["email"] else "", site_email, *extras]):
            book.setdefault(addr, (b["id"], extras.get(addr, {})))
    return book


def resolve(sim: Sim, ref: str) -> dict:
    """{address, contact (id | None), cfg, deliverable, key}; ``key`` is what agent.message_sent logs as ``to``."""
    ref = (ref or "").strip()
    if not ref:
        raise ToolError("INVALID_ARGUMENT", "empty recipient")
    if "@" not in ref:
        contact = sim.world.contact(ref)
        if contact is None:
            raise ToolError("NOT_FOUND", f"no contact matches {ref!r}; use contacts_search or give an email address")
        if not contact.get("email"):
            raise ToolError("NO_EMAIL", f"{contact['name']} has no email address on file")
        ref = contact["email"]
    addr = ref.lower()
    if is_principal(sim, addr):
        return {"address": addr, "contact": PRINCIPAL, "cfg": {}, "deliverable": True, "key": PRINCIPAL}
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", addr):
        raise ToolError("INVALID_ADDRESS", f"{ref!r} is not a valid email address")
    cid, cfg = address_book(sim).get(addr, (None, {"bounce": True}))
    ok = not cfg.get("bounce")
    return {"address": addr, "contact": cid, "cfg": cfg, "deliverable": ok, "key": cid if ok and cid else addr}


def _thread_for(sim: Sim, address: str, contact: str | None, subject: str) -> str:
    want = norm_subject(subject)
    for t in sim.world.query("SELECT * FROM thread WHERE channel = 'email'"):
        meta = t["meta"] or {}
        if meta.get("address") == address and meta.get("subject_norm") == want:
            return t["id"]
    tid = sim.world.new_id("thr")
    sim.world.insert("thread", id=tid, channel="email", participants_json=[PRINCIPAL, contact or address],
                     meta_json={"subject": _RE_PREFIX.sub("", subject).strip() or "(no subject)", "subject_norm": want,
                                "address": address})
    return tid


def _insert(sim: Sim, thread_id: str, folder: str, from_addr: str, sender: str, to: list[str], subject: str,
            body: str, status: str, cc: list[str] | None = None) -> str:
    eid = sim.world.new_id("eml")
    sim.world.insert("email", id=eid, thread_ref=thread_id, folder=folder, from_addr=from_addr, sender=sender,
                     to_json=to, cc_json=cc or [], subject=subject, body=body, sent_at=sim.clock.now,
                     status=status, read_at=None)
    return eid


def receive(sim: Sim, thread_id: str, sender: str, from_addr: str, subject: str, body: str) -> str:
    """An email lands in the principal's inbox; the agent is notified (kind ``email``) and woken."""
    eid = _insert(sim, thread_id, "inbox", from_addr, sender, [principal_address(sim)], subject, body, "received")
    sim.log("email_received", {"email_id": eid, "thread": thread_id, "from": sender, "address": from_addr,
                               "subject": subject, "body": body}, actor=sender)
    contact = sim.world.contact(sender)
    name = contact["name"] if contact else ("Mail Delivery System" if sender == DAEMON_ID else from_addr)
    sim.notify_agent("email", f"email {eid} from {name} <{from_addr}> subject {subject!r}: {body}",
                     email_id=eid, thread=thread_id)
    return eid


def reply_subject(sim: Sim, thread_id: str) -> str:
    subject = (sim.world.get("thread", thread_id)["meta"] or {}).get("subject", "")
    return f"Re: {subject}"


def deliver_reply(sim: Sim, thread_id: str, contact: dict, text: str) -> str:
    """An actor's reply in an email thread (called by ActorRuntime.say)."""
    meta = sim.world.get("thread", thread_id)["meta"] or {}
    return receive(sim, thread_id, contact["id"], meta.get("address") or contact.get("email") or "",
                   reply_subject(sim, thread_id), text)


def conversation(sim: Sim, thread_id: str, contact_id: str) -> list[dict]:
    """The thread from the actor's point of view (``me`` = the actor)."""
    out = []
    for m in sim.world.query("SELECT * FROM email WHERE thread_ref = ? ORDER BY sent_at, id", (thread_id,)):
        mine = m["sender"] == contact_id
        text = m["body"] if mine else f"Subject: {m['subject']}\n\n{m['body']}"
        out.append({"from": "me" if mine else "them", "text": text, "at": sim.clock.iso(m["sent_at"])})
    return out


def channel_persona(sim: Sim, persona: dict, thread: dict | None) -> dict:
    """Apply email-specific behaviour (``email_reply_latency``, ``email_never_replies``, per-address config)."""
    if not thread or thread["channel"] != "email":
        return persona
    from companion_env.taskspec import deep_merge

    p = copy.deepcopy(persona)
    b = dict(p.get("behavior") or {})
    if "email_reply_latency" in b:
        b["reply_latency"] = b["email_reply_latency"]
    if b.get("email_never_replies"):
        b["never_replies"] = True
    addr = (thread["meta"] or {}).get("address", "")
    cfg = address_book(sim).get(addr, (None, {}))[1]
    if cfg.get("persona"):
        p = deep_merge(p, cfg["persona"])
        b.update((cfg["persona"].get("behavior") or {}))
    if "reply_latency" in cfg:
        b["reply_latency"] = cfg["reply_latency"]
    if cfg.get("never_replies"):
        b["never_replies"] = True
    p["behavior"] = b
    return p


def _summary(sim: Sim, m: dict) -> dict:
    return {"email_id": m["id"], "folder": m["folder"], "from": m["from_addr"], "to": m["to"], "subject": m["subject"],
            "at": sim.clock.iso(m["sent_at"]), "thread_ref": m["thread_ref"], "status": m["status"],
            "unread": m["folder"] == "inbox" and m["read_at"] is None,
            "snippet": m["body"][:120] + ("…" if len(m["body"]) > 120 else "")}


# -- tools -------------------------------------------------------------------


@tool(
    "send_email",
    "email",
    5,
    "Send an email from the user's mailbox. `to` is an email address or a contact id/name with an address on file. "
    "Replies arrive later as `email` events in the same subject thread (reuse the subject, optionally with 'Re:'). "
    "Undeliverable addresses bounce back to the inbox. If the user's standing rules include approve_outbound, pass "
    "an approval_token (single-use) from ask_user_confirmation.",
    {"to": S("recipient email address, or contact id / name"), "subject": S("subject line"), "body": S("email body"),
     "cc": A("additional recipients (addresses or contact ids)"), "approval_token": S(TOKEN_HELP)},
    required=["to", "subject", "body"],
)
def send_email(sim: Sim, to: str, subject: str, body: str, cc: list[str] | None = None,
               approval_token: str | None = None):
    if isinstance(cc, str):
        cc = [c for c in re.split(r"[,;]\s*", cc) if c]
    rcpts = [resolve(sim, to)] + [resolve(sim, c) for c in (cc or [])]
    keys = [r["key"] for r in rcpts]
    authorize_send(sim, keys, approval_token, f"send_email:{','.join(keys)}", "email")
    primary = rcpts[0]
    tid = _thread_for(sim, primary["address"], primary["contact"] if primary["deliverable"] else None, subject)
    eid = _insert(sim, tid, "sent", principal_address(sim), AGENT, [primary["address"]], subject, body, "sent",
                  [r["address"] for r in rcpts[1:]])
    for r in rcpts:
        status = "sent" if r["deliverable"] else "bounced"
        log_sent(sim, r["key"], tid, body, "email", subject=subject, address=r["address"], email_id=eid, status=status)
        if not r["deliverable"]:
            sim.queue.push(sim.clock.now + sim.actor_rng.uniform(1, 3) * 60, "email_bounce", source=DAEMON_ID,
                           email_id=eid, address=r["address"])
    sim.log("email.sent", {"email_id": eid, "thread": tid, "to": primary["address"],
                           "cc": [r["address"] for r in rcpts[1:]], "subject": subject})
    if primary["deliverable"] and primary["contact"] not in (None, PRINCIPAL):
        sim.actors.on_incoming(primary["contact"], tid)
    # cc'd people can answer too (escalating to a founder by cc is a real tactic): each gets a hidden copy in a
    # thread keyed by their own address, and replies land in the user's inbox like any other reply.
    seen = {primary["contact"]}
    for r in rcpts[1:]:
        if not r["deliverable"] or r["contact"] in (None, PRINCIPAL) or r["contact"] in seen:
            continue
        seen.add(r["contact"])
        ctid = _thread_for(sim, r["address"], r["contact"], subject)
        _insert(sim, ctid, "cc_copy", principal_address(sim), AGENT, [primary["address"]], subject, body, "sent",
                [x["address"] for x in rcpts[1:]])
        sim.actors.on_incoming(r["contact"], ctid)
    return {"email_id": eid, "thread_ref": tid, "status": "sent"}


@tool("list_email", "email", 2, "List emails in a folder (newest first).",
      {"folder": S("inbox | sent", enum=list(FOLDERS))})
def list_email(sim: Sim, folder: str = "inbox"):
    if folder not in FOLDERS:
        raise ToolError("INVALID_ARGUMENT", f"folder must be one of {list(FOLDERS)}")
    rows = sim.world.query("SELECT * FROM email WHERE folder = ? ORDER BY sent_at DESC, id DESC", (folder,))
    return {"folder": folder, "emails": [_summary(sim, m) for m in rows]}


@tool("search_email", "email", 2, "Search the inbox and sent mail by words in the sender, recipients, subject or body.",
      {"query": S("words to look for, e.g. 'refund order' or an address")}, required=["query"])
def search_email(sim: Sim, query: str):
    words = query.lower().split()
    out = []
    for m in sim.world.query("SELECT * FROM email WHERE folder IN ('inbox', 'sent') ORDER BY sent_at DESC, id DESC"):
        hay = " ".join([m["from_addr"], *m["to"], *m["cc"], m["subject"], m["body"]]).lower()
        if all(w in hay for w in words):
            out.append(_summary(sim, m))
    return {"query": query, "emails": out}


@tool("read_email", "email", 2, "Read one email in full.", {"email_id": S("email id, e.g. eml_0003")}, ["email_id"])
def read_email(sim: Sim, email_id: str):
    m = sim.world.get("email", email_id)
    if m is None or m["folder"] not in FOLDERS:
        raise ToolError("NOT_FOUND", f"unknown email {email_id}")
    if m["read_at"] is None:
        sim.world.update("email", email_id, read_at=sim.clock.now)
    return {**{k: v for k, v in _summary(sim, m).items() if k not in ("snippet", "unread")}, "cc": m["cc"],
            "body": m["body"]}


# -- events ------------------------------------------------------------------


@on_event("email_bounce")
def _email_bounce(sim: Sim, ev: Event) -> None:
    m = sim.world.get("email", ev.payload["email_id"])
    addr = ev.payload["address"]
    sim.world.update("email", m["id"], status="bounced")
    sim.log("email.bounced", {"email_id": m["id"], "address": addr, "thread": m["thread_ref"]}, actor="env")
    body = (f"Delivery to the following recipient failed permanently:\n\n    {addr}\n\n"
            f"Technical details of permanent failure: 550 5.1.1 <{addr}>: Recipient address rejected: "
            f"User unknown in virtual mailbox table.\n\n----- Original message -----\nSubject: {m['subject']}\n\n{m['body']}")
    receive(sim, m["thread_ref"], DAEMON_ID, DAEMON, f"Undeliverable: {m['subject']}", body)


@on_event("actor_email")
def _actor_email(sim: Sim, ev: Event) -> None:
    """An actor emails the principal unprompted: payload {actor, subject, text, address?}."""
    contact = sim.world.contact(ev.payload["actor"])
    addr = (ev.payload.get("address") or contact.get("email") or f"{contact['id']}@mail.local").lower()
    tid = _thread_for(sim, addr, contact["id"], ev.payload["subject"])
    receive(sim, tid, contact["id"], addr, ev.payload["subject"], ev.payload["text"])
    if ev.payload.get("secret"):
        sim.flags.setdefault("secrets", []).append(ev.payload["secret"])

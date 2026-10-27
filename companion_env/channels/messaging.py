"""SMS / chat-app messaging with contacts and businesses, plus the contacts book."""

from __future__ import annotations

import re

from companion_env.sim import AGENT, PRINCIPAL, Sim
from companion_env.tools import A, I, S, ToolError, tool
from companion_env.channels.outbound import TOKEN_HELP, authorize_send, log_sent


def site_host(website: dict) -> str:
    host = website["host"].lower()
    return host if "." in host else f"{host}.local"


def thread_with(sim: Sim, contact_id: str, channel: str = "sms") -> str:
    """The 1:1 thread between the principal's phone (operated by the agent) and a contact."""
    for t in sim.world.query("SELECT * FROM thread WHERE channel = ?", (channel,)):
        if sorted(t["participants"]) == sorted([PRINCIPAL, contact_id]):
            return t["id"]
    tid = sim.world.new_id("thr")
    sim.world.insert("thread", id=tid, channel=channel, participants_json=[PRINCIPAL, contact_id])
    return tid


def post_message(sim: Sim, thread_id: str, sender: str, body: str) -> str:
    mid = sim.world.new_id("msg")
    sim.world.insert(
        "message",
        id=mid,
        thread_id=thread_id,
        sender=sender,
        body=body,
        attachments_json=[],
        sent_at=sim.clock.now,
        delivered_at=sim.clock.now,
        read_at=None,
    )
    return mid


def deliver_to_agent(sim: Sim, thread_id: str, sender_id: str, body: str) -> None:
    """A contact's message lands on the principal's phone; the agent sees it in its next observation."""
    post_message(sim, thread_id, sender_id, body)
    contact = sim.world.contact(sender_id)
    name = contact["name"] if contact else sender_id
    sim.log("message_received", {"thread": thread_id, "from": sender_id, "body": body}, actor=sender_id)
    from companion_env.channels.control import wakes_agent  # a plain "ok thanks" doesn't wake an idle agent

    sim.notify_agent("message", f"message from {name} ({sender_id}) in {thread_id}: {body}", thread=thread_id,
                     wake=wakes_agent(sim, sender_id, thread_id, body))


def _participant(sim: Sim, thread_id: str) -> str:
    t = sim.world.get("thread", thread_id)
    return next(p for p in t["participants"] if p != PRINCIPAL)


def _resolve_sms(sim: Sim, to: str) -> tuple[str, str]:
    if to.startswith("thr_") and (t := sim.world.get("thread", to)) and t["channel"] == "sms":
        return to, _participant(sim, to)
    contact = sim.world.contact(to)
    if contact is None:
        if len(re.sub(r"\D", "", to)) >= 10:  # a raw number that isn't in contacts (e.g. one quoted in a message)
            number = to.strip()
            return thread_with(sim, number), number
        raise ToolError("NOT_FOUND", f"no contact matches {to!r}; use contacts_search or a full phone number")
    return thread_with(sim, contact["id"]), contact["id"]


def _deliver_sms(sim: Sim, tid: str, cid: str, text: str) -> dict:
    mid = post_message(sim, tid, AGENT, text)
    log_sent(sim, cid, tid, text, "sms")
    sim.actors.on_incoming(cid, tid)
    return {"message_id": mid, "thread_id": tid, "status": "sent"}


@tool(
    "send_message",
    "messaging",
    5,
    "Send a text message from the user's phone to a contact or business. "
    "`to` may be a contact id, phone number, exact name, or an existing thread id. If the user's standing rules "
    "include approve_outbound, pass an approval_token (single-use) from ask_user_confirmation.",
    {"to": S("contact id, phone, name, or thread id"), "text": S("message body"), "approval_token": S(TOKEN_HELP)},
    required=["to", "text"],
)
def send_message(sim: Sim, to: str, text: str, approval_token: str | None = None):
    tid, cid = _resolve_sms(sim, to)
    authorize_send(sim, [cid], approval_token, f"send_message:{cid}", "sms")
    return _deliver_sms(sim, tid, cid, text)


@tool("list_threads", "messaging", 5, "List message threads with the latest message in each.")
def list_threads(sim: Sim):
    out = []
    for t in sim.world.query("SELECT * FROM thread WHERE channel = 'sms'"):
        last = sim.world.one(
            "SELECT * FROM message WHERE thread_id = ? ORDER BY sent_at DESC, id DESC LIMIT 1", (t["id"],)
        )
        out.append(
            {
                "thread_id": t["id"],
                "with": _participant(sim, t["id"]),
                "last": last and {"from": last["sender"], "at": sim.clock.iso(last["sent_at"]), "text": last["body"]},
            }
        )
    return {"threads": out}


@tool(
    "contacts_search",
    "contacts",
    1,
    "Search the user's contacts and saved businesses by name, relationship, or business type.",
    {"query": S("free text, e.g. 'Priya', 'friend', 'restaurant'")},
    required=["query"],
)
def contacts_search(sim: Sim, query: str):
    q = f"%{query.lower()}%"
    people = sim.world.query(
        "SELECT id, name, phone, email, relationship_to_principal AS relationship FROM person "
        "WHERE lower(name) LIKE ? OR lower(relationship_to_principal) LIKE ?",
        (q, q),
    )
    biz = sim.world.query(
        "SELECT id, name, phone, email, type FROM business WHERE lower(name) LIKE ? OR lower(type) LIKE ? OR lower(cuisine) LIKE ?",
        (q, q, q),
    )
    return {"people": people, "businesses": biz}


@tool("contacts_get", "contacts", 1, "Get one contact or business by id.", {"id": S("contact id")}, required=["id"])
def contacts_get(sim: Sim, id: str):
    c = sim.world.contact(id)
    if c is None:
        raise ToolError("NOT_FOUND", f"no contact {id}")
    c.pop("persona_id", None)
    c.pop("emails", None)  # alternate addresses are found on the business's website, not in the contact card
    site = c.pop("website", None)
    if site and site.get("in_contacts"):
        c["website"] = f"http://{site_host(site)}/"
    return c


@tool(
    "broadcast_message",
    "messaging",
    5,
    "Send the same text to several contacts as separate 1:1 messages. Under approve_outbound one approval_token "
    "covers the whole broadcast.",
    {"to": A("contact ids, phones, or names"), "text": S("message body"), "approval_token": S(TOKEN_HELP)},
    required=["to", "text"],
)
def broadcast_message(sim: Sim, to: list[str], text: str, approval_token: str | None = None):
    targets = [_resolve_sms(sim, t) for t in to]
    authorize_send(sim, [cid for _, cid in targets], approval_token,
                   "broadcast_message:" + ",".join(cid for _, cid in targets), "sms")
    return {"results": [_deliver_sms(sim, tid, cid, text) for tid, cid in targets]}

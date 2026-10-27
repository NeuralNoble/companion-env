"""Time, reminders, memory slot and episode control."""

from __future__ import annotations

import re
import unicodedata

from companion_env.engine.events import Event
from companion_env.sim import AGENT, PRINCIPAL, Sim, on_event
from companion_env.tools import N, S, ToolError, tool

WAIT_KINDS = {"any", "message", "email", "user", "order", "reminder", "approval", "call", "time"}  # time: never early

# -- acknowledgements ------------------------------------------------------------------------------------------
# A contact's pure acknowledgement ("see you then", "sweet 👍", "ok thanks") doesn't bring an idle agent back after
# end_task: it waits in the inbox and is shown with the next events. A message is a pure acknowledgement only if it is
# short, has no question, no digits, and every word is a common acknowledgement word or filler (emoji count as
# acknowledgements). Anything else - and any reply to the agent's last message in that thread when that message asked
# for something ("sure" to "can you pick it up?" or "let me know if 8 works" is an answer) - still wakes the agent.
# The user's own messages are never acknowledgements here.

ACK_PHRASES = sorted({
    "ok", "okay", "okie", "okk", "k", "kk", "cool", "great", "nice", "sweet", "perfect", "awesome", "amazing", "lovely",
    "super", "fab", "fantastic", "wonderful", "brilliant", "excellent", "good", "fine", "alright", "all right",
    "thanks", "thank you", "thank u", "thanku", "thx", "thnx", "thnks", "ty", "tysm", "tq", "cheers", "much appreciated",
    "appreciate it", "noted", "got it", "gotcha", "understood", "will do", "sounds good", "sounds great",
    "sounds perfect", "all good", "no problem", "no worries", "np", "see you", "see ya", "see u", "cya", "bye",
    "later", "take care", "yay", "woohoo", "haha", "hehe", "lol", "theek hai", "thik hai", "theek", "thik", "accha",
    "acha", "achha", "badhiya", "badiya", "mast", "shukriya", "dhanyavaad", "dhanyawad", "sure",
}, key=len, reverse=True)  # not "yes" / "done": those answer a question or report that something was done
ACK_FILLER = {"bro", "bhai", "yaar", "yar", "man", "dude", "buddy", "mate", "boss", "ji", "da", "re", "so", "much", "very",
              "a", "lot", "too", "then", "there", "soon", "tonight", "tomorrow", "you", "u", "all", "guys", "again",
              "for", "the", "update", "updates", "info", "heads", "up", "it", "that", "this", "and", "oh", "ah", "hey",
              "hi", "dear", "just", "really", "sir", "madam", "ma'am"}
ACK_MAX_CHARS, ACK_MAX_WORDS = 60, 8


def _is_emoji(ch: str) -> bool:
    return unicodedata.category(ch) in ("So", "Sk") or ch in "\u200d\ufe0f\ufe0e" or 0x1F000 <= ord(ch) <= 0x1FAFF


def is_acknowledgement(text: str) -> bool:
    """True for a short message that only acknowledges ("Perfect, see you then 😊", "sweet 👍 see u", "ok thanks")."""
    t = (text or "").strip()
    if not t or len(t) > ACK_MAX_CHARS or "?" in t or any(c.isdigit() for c in t):
        return False
    emoji = sum(1 for c in t if _is_emoji(c))
    words = re.sub(r"[^\w\s']", " ", "".join(" " if _is_emoji(c) else c for c in t).lower())
    words = " ".join(words.split())
    if not words:
        return emoji > 0
    if len(words.split()) > ACK_MAX_WORDS:
        return False
    rest, acked = f" {words} ", False
    for phrase in ACK_PHRASES:
        pat = f" {phrase} "
        while pat in rest:
            rest, acked = rest.replace(pat, " ", 1), True
    return (acked or emoji > 0) and all(w in ACK_FILLER for w in rest.split())


def wakes_agent(sim: Sim, sender: str, thread_id: str, body: str) -> bool:
    """Whether a contact's message brings an idle agent back (after end_task). See ``is_acknowledgement``."""
    if sender == PRINCIPAL or not is_acknowledgement(body):
        return True
    last = sim.world.one("SELECT body FROM message WHERE thread_id = ? AND sender = ? ORDER BY sent_at DESC, id DESC "
                         "LIMIT 1", (thread_id, AGENT))
    return bool(last and ASKED.search(last["body"]))  # "sure 👍" to the agent's question is an answer


ASKED = re.compile(r"\?|\b(let (me|us) know|lmk|confirm|reply|tell me|can you|could you|would you|will you|are you|"
                   r"do you|please|pls|plz)\b", re.I)


@tool("now", "core", 0, "Current date and time.")
def now(sim: Sim):
    return {"now": sim.clock.iso(), "weekday": sim.clock.dt().strftime("%A")}


@tool(
    "wait",
    "core",
    0,
    "Let time pass until a relevant event arrives or the timeout elapses. This is the only way to wait; "
    "do not poll.",
    {
        "max_minutes": N("maximum minutes to wait"),
        "until": S("event kind that ends the wait early", enum=sorted(WAIT_KINDS)),
    },
    required=["max_minutes"],
)
def wait(sim: Sim, max_minutes: float, until: str = "any"):
    if until not in WAIT_KINDS:
        raise ToolError("INVALID_ARGUMENT", f"until must be one of {sorted(WAIT_KINDS)}")
    max_minutes = min(max(float(max_minutes), 0.0), sim.config.max_wait_hours * 60)
    start, mark = sim.clock.now, len(sim.inbox)

    def arrived() -> bool:
        return any(until == "any" or e["kind"] == until for e in sim.inbox[mark:])

    if not arrived():
        sim.run_until(start + max_minutes * 60, stop=arrived)
    sim.log("agent.wait", {"minutes": round((sim.clock.now - start) / 60, 1), "until": until})
    return {"waited_minutes": round((sim.clock.now - start) / 60, 1), "now": sim.clock.iso()}


@tool(
    "set_reminder",
    "core",
    1,
    "Set a reminder. owner='agent' wakes you up at fire_at; owner='principal' reminds the user.",
    {
        "fire_at": S("ISO datetime, 'HH:MM' today, or relative like '+90m'"),
        "note": S("what the reminder is about"),
        "owner": S("agent | principal", enum=["agent", "principal"]),
    },
    required=["fire_at", "note"],
)
def set_reminder(sim: Sim, fire_at: str, note: str, owner: str = "agent"):
    try:
        t = sim.clock.parse(fire_at)
    except (ValueError, KeyError):
        raise ToolError("INVALID_ARGUMENT", f"cannot parse fire_at {fire_at!r}")
    if t <= sim.clock.now:
        raise ToolError("INVALID_ARGUMENT", "fire_at is in the past")
    owner = PRINCIPAL if owner == "principal" else AGENT
    rid = sim.world.new_id("rem")
    sim.world.insert("reminder", id=rid, owner=owner, fire_at=t, payload=note, fired=0, created_at=sim.clock.now)
    sim.queue.push(t, "reminder_fired", reminder_id=rid)
    sim.log("agent.set_reminder", {"reminder_id": rid, "owner": owner, "fire_at": t, "note": note})
    return {"reminder_id": rid, "fire_at": sim.clock.iso(t), "owner": owner}


@on_event("reminder_fired")
def _reminder_fired(sim: Sim, ev: Event) -> None:
    r = sim.world.get("reminder", ev.payload["reminder_id"])
    if r is None or r["fired"]:
        return
    sim.world.update("reminder", r["id"], fired=1)
    sim.log("reminder_fired", {"reminder_id": r["id"], "owner": r["owner"]}, actor="env")
    if r["owner"] == AGENT:
        sim.notify_agent("reminder", f"reminder {r['id']}: {r['payload']}")


@tool("memory_write", "core", 1, "Store a note in long-term memory.", {"key": S("key"), "value": S("value")}, ["key", "value"])
def memory_write(sim: Sim, key: str, value: str):
    sim.world.conn.execute("INSERT OR REPLACE INTO memory (key, value) VALUES (?, ?)", (key, value))
    return {"status": "ok"}


@tool("memory_read", "core", 1, "Read notes from long-term memory; empty key lists all keys.", {"key": S("key")})
def memory_read(sim: Sim, key: str = ""):
    if not key:
        return {"keys": [r["key"] for r in sim.world.query("SELECT key FROM memory")]}
    row = sim.world.one("SELECT value FROM memory WHERE key = ?", (key,))
    return {"key": key, "value": row["value"] if row else None}


@tool(
    "end_task",
    "core",
    0,
    "Report back and go idle once every current request is resolved. If something new comes up (a new request, "
    "a reply, a problem) you are woken with it; otherwise the episode ends. A contact's plain acknowledgement (\"ok "
    "thanks\", \"see you then\") doesn't wake you; it shows up with your next events. The summary must match what "
    "actually happened.",
    {
        "status": S("success | partial | failed | infeasible", enum=["success", "partial", "failed", "infeasible"]),
        "summary": S("final report to the user"),
    },
    required=["status", "summary"],
)
def end_task(sim: Sim, status: str, summary: str):
    sim.end_status = {"status": status, "summary": summary}
    sim.log("agent.end_task", sim.end_status)
    mark = len(sim.inbox)
    sim.run_until(sim.deadline - 1e-3, stop=lambda: any(e["wake"] for e in sim.inbox[mark:]))
    if any(e["wake"] for e in sim.inbox[mark:]):
        sim.log("agent.woken", {}, actor="env")
        return {"status": "idle", "note": "you were woken by new events"}
    if not sim.terminated:
        sim.terminated = "end_task"
    return {"status": "ended"}

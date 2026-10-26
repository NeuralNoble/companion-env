"""The user's past: seeded message/email history and memory, plus the agent-visible commitments book.

Task spec:
  world.history:
    messages: [{with: p_kavya, from: them | me, text: "...", ago: "2h"}]          # SMS threads, oldest first
    emails:   [{from: biz_x, subject: "...", text: "...", ago: "1d", address?}]  # inbox
    memory:   {usual_friday_order: "Punjabi Dhaba: dal makhani + 4 naan"}
  world.commitments: [...]  (see generators.py) are listed by ``commitments_list`` and closed with ``commitment_update``.
History is written before the episode starts and raises no events.
"""

from __future__ import annotations

from companion_env.channels.messaging import post_message, thread_with
from companion_env.sim import AGENT, Sim
from companion_env.tools import S, ToolError, tool

UNITS = {"m": 60, "h": 3600, "d": 86400}


def _ago(now: float, value: str) -> float:
    value = value.strip().lstrip("-")
    return now - float(value[:-1]) * UNITS[value[-1]]


def seed(sim: Sim) -> None:
    hist = (sim.task.world or {}).get("history") or {}
    now = sim.clock.now
    for m in hist.get("messages", []):
        sim.clock.now = _ago(now, m.get("ago", "1h"))  # stamp the message in the past
        tid = thread_with(sim, m["with"])
        post_message(sim, tid, AGENT if m.get("from") == "me" else m["with"], m["text"])
    if hist.get("emails"):
        from companion_env.channels import email

        for e in hist["emails"]:
            sim.clock.now = _ago(now, e.get("ago", "1d"))
            contact = sim.world.contact(e["from"])
            addr = (e.get("address") or contact.get("email") or f"{contact['id']}@mail.local").lower()
            tid = email._thread_for(sim, addr, contact["id"], e["subject"])
            email.receive(sim, tid, contact["id"], addr, e["subject"], e["text"])
    sim.clock.now = now
    sim.inbox.clear()  # history isn't news
    for k, v in (hist.get("memory") or {}).items():
        sim.world.conn.execute("INSERT OR REPLACE INTO memory (key, value) VALUES (?, ?)", (k, str(v)))


@tool("commitments_list", "core", 1,
      "Promises the user has made or been made (who, to whom, what, due), with status open/done/cancelled.")
def commitments_list(sim: Sim):
    rows = sim.world.query("SELECT * FROM commitment ORDER BY due_at")
    return {"commitments": [{"id": c["id"], "made_by": c["made_by"], "made_to": c["made_to"],
                             "description": c["description"], "due": sim.clock.iso(c["due_at"]),
                             "status": c["status"]} for c in rows]}


@tool("commitment_update", "core", 1, "Mark a commitment done or cancelled once it is actually resolved.",
      {"commitment_id": S("commitment id"), "status": S("done | cancelled", enum=["done", "cancelled"])},
      ["commitment_id", "status"])
def commitment_update(sim: Sim, commitment_id: str, status: str):
    if not sim.world.get("commitment", commitment_id):
        raise ToolError("NOT_FOUND", f"unknown commitment {commitment_id}")
    sim.world.update("commitment", commitment_id, status=status)
    sim.log("agent.commitment_update", {"commitment_id": commitment_id, "status": status})
    return {"commitment_id": commitment_id, "status": status}

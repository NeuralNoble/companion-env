"""Time, reminders, memory slot and episode control."""

from __future__ import annotations

from companion_env.engine.events import Event
from companion_env.sim import AGENT, PRINCIPAL, Sim, on_event
from companion_env.tools import N, S, ToolError, tool

WAIT_KINDS = {"any", "message", "email", "user", "order", "reminder", "approval", "call", "time"}  # time: never early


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
    "a reply, a problem) you are woken with it; otherwise the episode ends. The summary must match what actually "
    "happened.",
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

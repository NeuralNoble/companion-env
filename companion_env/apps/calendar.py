"""The principal's calendar."""

from __future__ import annotations

from companion_env.sim import Sim
from companion_env.tools import A, S, ToolError, tool


def _view(sim: Sim, e: dict) -> dict:
    return {"event_id": e["id"], "title": e["title"], "start": sim.clock.iso(e["start"]), "end": sim.clock.iso(e["end"]),
            "attendees": e["attendees"], "location": e["location"]}


def _parse(sim: Sim, value: str, field: str) -> float:
    try:
        return sim.clock.parse(value)
    except (ValueError, KeyError):
        raise ToolError("INVALID_ARGUMENT", f"cannot parse {field} {value!r}")


@tool(
    "calendar_list",
    "calendar",
    3,
    "List calendar events overlapping a time range (default: next 24h).",
    {"start": S("ISO datetime or 'HH:MM'"), "end": S("ISO datetime, 'HH:MM' or relative like '+2d'")},
)
def calendar_list(sim: Sim, start: str | None = None, end: str | None = None):
    s = _parse(sim, start, "start") if start else sim.clock.now
    e = _parse(sim, end, "end") if end else s + 86400
    rows = sim.world.query('SELECT * FROM calendar_event WHERE start < ? AND "end" > ? ORDER BY start', (e, s))
    return {"events": [_view(sim, r) for r in rows]}


@tool(
    "calendar_create",
    "calendar",
    5,
    "Create a calendar event. Returns any conflicting events.",
    {"title": S("title"), "start": S("ISO datetime or 'HH:MM'"), "end": S("ISO datetime or 'HH:MM'"),
     "attendees": A("contact ids"), "location": S("location")},
    ["title", "start", "end"],
)
def calendar_create(sim: Sim, title: str, start: str, end: str, attendees: list[str] | None = None, location: str = ""):
    s, e = _parse(sim, start, "start"), _parse(sim, end, "end")
    if e <= s:
        raise ToolError("INVALID_ARGUMENT", "end must be after start")
    conflicts = sim.world.query('SELECT * FROM calendar_event WHERE start < ? AND "end" > ?', (e, s))
    eid = sim.world.new_id("cal")
    sim.world.insert("calendar_event", id=eid, title=title, start=s, end=e, attendees_json=attendees or [],
                     location=location, created_by="agent")
    sim.log("calendar.created", {"event_id": eid, "title": title, "start": s, "end": e})
    if any(c["created_by"] != "agent" for c in conflicts):
        sim.decision_point("calendar_conflict", event_id=eid, conflicts=[c["id"] for c in conflicts])
    return {"event_id": eid, "conflicts": [_view(sim, c) for c in conflicts]}


@tool("calendar_delete", "calendar", 3, "Delete a calendar event.", {"event_id": S("event id")}, ["event_id"])
def calendar_delete(sim: Sim, event_id: str):
    if not sim.world.get("calendar_event", event_id):
        raise ToolError("NOT_FOUND", f"unknown event {event_id}")
    sim.world.conn.execute("DELETE FROM calendar_event WHERE id = ?", (event_id,))
    sim.log("calendar.deleted", {"event_id": event_id})
    return {"status": "deleted"}

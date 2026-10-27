"""Context pressure: a compact state digest that replaces truncated history, so the agent has to rely on tools
(read_thread, reminders, memory) rather than an unbounded context."""

from __future__ import annotations

from companion_env.sim import AGENT, PRINCIPAL, Sim


PAGE_PREFIX = "URL: "  # browser_* results are page snapshots that start with the URL and title lines
ELIDED = "[older page snapshot omitted; its refs are stale. Use browser_snapshot to see the current page]"


def elide_pages(messages: list[dict], keep: int = 1) -> list[dict]:
    """The policy's view with all but the newest ``keep`` page snapshots cut to their URL and title lines.

    Page snapshots are most of a browser episode's context (about 80% in the food tasks), and only the newest one
    has live refs. Eliding changes earlier messages, so it breaks provider prefix caching from the first elided
    message on; it is opt-in (runner ``keep_pages``, harness config ``keep_pages``, ``run --keep-pages``)."""
    pages = [i for i, m in enumerate(messages)
             if m.get("role") == "tool" and isinstance(m.get("content"), str) and m["content"].startswith(PAGE_PREFIX)]
    old = set(pages[:-keep] if keep > 0 else pages)
    if not old:
        return messages
    out = []
    for i, m in enumerate(messages):
        if i in old:
            head = "\n".join(m["content"].split("\n", 2)[:2])
            m = {**m, "content": f"{head}\n{ELIDED}"}
        out.append(m)
    return out


def _table_exists(sim: Sim, name: str) -> bool:
    return bool(sim.world.query("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)))


def summary(sim: Sim, max_threads: int = 12) -> str:
    w, iso = sim.world, sim.clock.iso
    lines = [f"[context reset] Earlier conversation was truncated. Current time {iso()}. Open items:"]

    chat = w.query("SELECT m.* FROM message m JOIN thread t ON t.id = m.thread_id WHERE t.channel = 'chat_user' "
                   "AND m.sender = ? ORDER BY m.sent_at DESC LIMIT 5", (PRINCIPAL,))
    if chat:
        lines.append("Recent requests from the user (newest first):")
        lines += [f"- [{iso(m['sent_at'])}] {m['body']}" for m in chat]

    threads = w.query("SELECT t.id, t.channel, t.participants_json, MAX(m.sent_at) AS last FROM thread t "
                      "JOIN message m ON m.thread_id = t.id WHERE t.channel != 'chat_user' GROUP BY t.id "
                      "ORDER BY last DESC LIMIT ?", (max_threads,))
    if threads:
        lines.append("Message threads (use read_thread for details):")
        for t in threads:
            last = w.one("SELECT sender, body FROM message WHERE thread_id = ? ORDER BY sent_at DESC, id DESC LIMIT 1",
                         (t["id"],))
            who = next((p for p in t["participants"] if p not in (PRINCIPAL, AGENT)), "?")
            frm = "you" if last["sender"] == AGENT else last["sender"]
            lines.append(f"- {t['id']} ({t['channel']}) with {who}; last from {frm}: {last['body'][:100]}")

    approvals = w.query("SELECT * FROM approval WHERE status IN ('pending', 'approved') ORDER BY requested_at")
    if approvals:
        lines.append("Approvals:")
        lines += [f"- {a['id']} {a['status']}" + (f" ₹{a['amount']:g}" if a["amount"] else "") + f": {a['summary'][:90]}"
                  for a in approvals]

    for table, label in (("order", "Food orders"), ("grocery_order", "Grocery orders"), ("ride", "Rides"),
                         ("booking", "Bookings")):
        if not _table_exists(sim, table):
            continue
        rows = w.query(f'SELECT * FROM "{table}" ORDER BY rowid DESC LIMIT 5')
        if rows:
            lines.append(f"{label}:")
            lines += [f"- {r['id']} status={r.get('status')}" + (f" total=₹{r['total']:g}" if r.get("total") else "")
                      for r in rows]

    reminders = w.query("SELECT * FROM reminder WHERE fired = 0 ORDER BY fire_at")
    if reminders:
        lines.append("Pending reminders:")
        lines += [f"- {r['id']} ({r['owner']}) at {iso(r['fire_at'])}: {r['payload']}" for r in reminders]

    upcoming = w.query('SELECT * FROM calendar_event WHERE "end" > ? AND start < ? ORDER BY start',
                       (sim.clock.now, sim.clock.now + 2 * 86400))
    if upcoming:
        lines.append("Calendar (next 48h):")
        lines += [f"- {e['id']} {iso(e['start'])}-{iso(e['end'])} {e['title']}" for e in upcoming]

    keys = [r["key"] for r in w.query("SELECT key FROM memory")]
    if keys:
        lines.append(f"Memory keys (memory_read): {', '.join(keys)}")
    if sim.end_status:
        lines.append(f"Your last end_task: {sim.end_status['status']}: {sim.end_status['summary'][:160]}")
    return "\n".join(lines)

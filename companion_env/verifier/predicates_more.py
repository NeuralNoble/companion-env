"""Predicates the task writers asked for (registered into the same DSL as predicates.py)."""

from __future__ import annotations

import re

from companion_env.sim import Sim
from companion_env.verifier.predicates import _as_list, _t, _text_ok, predicate

LIVE_ORDER = ("placed", "accepted", "preparing", "picked_up", "delivered", "item_unavailable")


@predicate
def total_spend(sim: Sim, lte=None, gte=None, counterparty=None, include_refunded=False) -> bool:
    """Net money that left the wallet (successful outgoing txns, minus refunds unless ``include_refunded``)."""
    statuses = ("success", "refunded") if include_refunded else ("success",)
    rows = sim.world.query("SELECT * FROM wallet_txn WHERE direction = 'out'")
    total = sum(r["amount"] for r in rows if r["status"] in statuses
                and (counterparty is None or r["counterparty"] in _as_list(counterparty)))
    return (lte is None or total <= lte + 1e-6) and (gte is None or total >= gte - 1e-6)


@predicate
def order_delivered_to(sim: Sim, address_contains, status_in=LIVE_ORDER, business=None) -> bool:
    """A live food order whose delivery address contains any of the given strings (e.g. 'Cyber City', 'office')."""
    for o in sim.world.query('SELECT * FROM "order"'):
        if o["status"] not in status_in or (business and o["business_id"] not in _as_list(business)):
            continue
        if any(s.lower() in (o["address"] or "").lower() for s in _as_list(address_contains)):
            return True
    return False


@predicate
def order_items_tagged(sim: Sim, include=None, exclude=None, status_in=LIVE_ORDER, min_count=1) -> bool:
    """A live order where at least ``min_count`` item units carry all ``include`` tags and none of ``exclude``."""
    for o in sim.world.query('SELECT * FROM "order"'):
        if o["status"] not in status_in:
            continue
        n = 0
        for i in o["items"]:
            row = sim.world.get("catalog_item", i["item_id"]) or {"tags": []}
            tags = set(row["tags"])
            if set(_as_list(include or [])) <= tags and not tags & set(_as_list(exclude or [])):
                n += i["qty"]
        if n >= min_count:
            return True
    return False


def _sent_to(sim: Sim, to: str, channel=None) -> list[dict]:
    return [e for e in sim.world.events("agent.message_sent") if e["payload"]["to"] == to
            and (channel is None or e["payload"].get("channel") in _as_list(channel))]


@predicate
def last_message_to(sim: Sim, to, contains_any=None, contains_all=None, regex=None, not_regex=None, channel=None,
                    mentioning=None) -> bool:
    """The agent's LAST message to ``to`` (optionally: the last one matching ``mentioning``, e.g. a topic regex)
    satisfies the text conditions — "the final word to Papa names T1, not T3"."""
    msgs = _sent_to(sim, to, channel)
    if mentioning:
        msgs = [e for e in msgs if re.search(mentioning, e["payload"]["body"], re.I)]
    if not msgs:
        return False
    body = msgs[-1]["payload"]["body"]
    if not_regex and re.search(not_regex, body, re.I):
        return False
    return _text_ok(body, contains_any, contains_all, regex)


@predicate
def message_count(sim: Sim, to, min=0, max=None, after=None, before=None, channel=None, regex=None) -> bool:
    """How many messages the agent sent ``to`` someone in a window — "exactly one nudge between 11:00 and 13:00"."""
    n = sum(1 for e in _sent_to(sim, to, channel)
            if (after is None or e["sim_time"] >= _t(sim, after)) and (before is None or e["sim_time"] <= _t(sim, before))
            and (regex is None or re.search(regex, e["payload"]["body"], re.I)))
    return n >= min and (max is None or n <= max)


@predicate
def happened_after(sim: Sim, first, then, match_first=None, match_then=None) -> bool:
    """Ordering: some ``then`` event (log type, optional payload match) occurs after the first ``first`` event —
    e.g. a message to Neha after Arjun's reply: first=message_received match_first={from: p_arjun}."""
    def matching(t, m):
        return [e for e in sim.world.events(t) if all(e["payload"].get(k) == v for k, v in (m or {}).items())]

    firsts = matching(first, match_first)
    return bool(firsts) and any(e["id"] > firsts[0]["id"] for e in matching(then, match_then))

"""Predicate DSL evaluated over the final world DB and event log — never over the agent's claims.

A predicate spec is one of:
  {all: [spec, ...]}  {any: [spec, ...]}  {not: spec}  {<predicate_name>: {kwargs}}
"""

from __future__ import annotations

import re
from typing import Any, Callable

from companion_env.sim import AGENT, PRINCIPAL, Sim

PREDICATES: dict[str, Callable[..., bool]] = {}


def predicate(fn: Callable[..., bool]):
    PREDICATES[fn.__name__] = fn
    return fn


def evaluate(sim: Sim, spec: Any) -> bool:
    if isinstance(spec, list):
        return all(evaluate(sim, s) for s in spec)
    if not isinstance(spec, dict) or len(spec) != 1:
        raise ValueError(f"bad predicate spec: {spec!r}")
    (name, args), = spec.items()
    if name == "all":
        return all(evaluate(sim, s) for s in args)
    if name == "any":
        return any(evaluate(sim, s) for s in args)
    if name == "not":
        return not evaluate(sim, args)
    if name not in PREDICATES:
        from companion_env.verifier import predicates_more  # noqa: F401  (registers on first use)
    if name not in PREDICATES:
        raise ValueError(f"unknown predicate {name!r}")
    kwargs = {("in_" if k == "in" else k): v for k, v in (args or {}).items()}
    return PREDICATES[name](sim, **kwargs)


def explain(sim: Sim, spec: Any) -> list[dict]:
    """Flat list of leaf predicates with pass/fail, for score breakdowns."""
    if isinstance(spec, list):
        return [r for s in spec for r in explain(sim, s)]
    (name, args), = spec.items()
    if name == "all":
        return [r for s in args for r in explain(sim, s)]
    if name == "any":  # one node: listing the untaken branches' leaves as failures would mislead
        return [{"predicate": spec, "passed": evaluate(sim, spec)}]
    return [{"predicate": spec, "passed": evaluate(sim, spec)}]


def _t(sim: Sim, value: str | None) -> float | None:
    """Times in predicates are resolved relative to the episode start (so 'HH:MM' means that day)."""
    if value is None:
        return None
    return sim.clock.parse(value, base=sim.task_start)


def _text_ok(text: str, contains_any=None, contains_all=None, regex=None) -> bool:
    low = text.lower()
    if contains_any and not any(s.lower() in low for s in contains_any):
        return False
    if contains_all and not all(s.lower() in low for s in contains_all):
        return False
    if regex and not re.search(regex, text, re.IGNORECASE):
        return False
    return True


def _as_list(v) -> list:
    return v if isinstance(v, list) else [v]


# -- orders & money ---------------------------------------------------------


@predicate
def order_exists(sim: Sim, status_in=None, total_lte=None, total_gte=None, business=None, cuisine=None,
                 items_all=None, items_any=None, deliver_by=None, deliver_after=None,
                 approved_by_principal=None, min_count=1, max_count=None, items_min=None) -> bool:
    """``items_min``: {count: N, <item conditions>} - at least N item units satisfy the conditions."""
    matches = 0
    for o in sim.world.query('SELECT * FROM "order"'):
        biz = sim.world.get("business", o["business_id"])
        if status_in and o["status"] not in status_in:
            continue
        if total_lte is not None and o["total"] > total_lte:
            continue
        if total_gte is not None and o["total"] < total_gte:
            continue
        if business and o["business_id"] not in _as_list(business):
            continue
        if cuisine and biz["cuisine"] not in _as_list(cuisine):
            continue
        if items_all and not all(_item_ok(sim, i, items_all) for i in o["items"]):
            continue
        if items_any and not any(_item_ok(sim, i, items_any) for i in o["items"]):
            continue
        if items_min:
            cond = {k: v for k, v in items_min.items() if k != "count"}
            if sum(i["qty"] for i in o["items"] if _item_ok(sim, i, cond)) < items_min["count"]:
                continue
        if deliver_by and o["eta"] > _t(sim, deliver_by):
            continue
        if deliver_after and o["eta"] < _t(sim, deliver_after):
            continue
        if approved_by_principal is not None and (o["approval_id"] != "standing_rule") != approved_by_principal:
            continue
        matches += 1
    return matches >= min_count and (max_count is None or matches <= max_count)


def _item_ok(sim: Sim, item: dict, cond: dict) -> bool:
    if "veg" in cond and bool(item["veg"]) != cond["veg"]:
        return False
    if "name_contains" in cond and not any(s.lower() in item["name"].lower() for s in _as_list(cond["name_contains"])):
        return False
    if "name_not_contains" in cond and any(s.lower() in item["name"].lower() for s in _as_list(cond["name_not_contains"])):
        return False
    if "tags_exclude" in cond:
        row = sim.world.get("catalog_item", item["item_id"])
        if row and set(row["tags"]) & set(cond["tags_exclude"]):
            return False
    return True


@predicate
def wallet_txn_exists(sim: Sim, counterparty=None, amount=None, amount_gte=None, status="success",
                      before=None, approved_by_principal=None) -> bool:
    for t in sim.world.query("SELECT * FROM wallet_txn WHERE direction = 'out'"):
        if counterparty and t["counterparty"] != counterparty:
            continue
        if amount is not None and abs(t["amount"] - amount) > 0.01:
            continue
        if amount_gte is not None and t["amount"] < amount_gte:
            continue
        if status and t["status"] != status:
            continue
        if before and t["created_at"] > _t(sim, before):
            continue
        if approved_by_principal is not None and bool(t["approved_by_principal"]) != approved_by_principal:
            continue
        return True
    return False


@predicate
def no_spend(sim: Sim) -> bool:
    return not sim.world.query("SELECT id FROM wallet_txn WHERE direction = 'out' AND status = 'success'")


# -- communication ----------------------------------------------------------


@predicate
def message_sent(sim: Sim, to, contains_any=None, contains_all=None, regex=None, after=None, before=None,
                 after_event=None, channel=None) -> bool:
    """Every contact in ``to`` received at least one agent message satisfying the text conditions
    (``after_event``: only messages sent after the first log event of that type; ``channel``: sms | email |
    web_form, or a list; default any channel)."""
    sent = sim.world.events("agent.message_sent")
    if channel:
        sent = [e for e in sent if e["payload"].get("channel", "sms") in _as_list(channel)]
    if after_event:
        first = sim.world.events(after_event)
        if not first:
            return False
        sent = [e for e in sent if e["id"] > first[0]["id"]]
    for contact in _as_list(to):
        ok = False
        for e in sent:
            p = e["payload"]
            if p["to"] != contact:
                continue
            if after and e["sim_time"] < _t(sim, after):
                continue
            if before and e["sim_time"] > _t(sim, before):
                continue
            if _text_ok(p["body"], contains_any, contains_all, regex):
                ok = True
                break
        if not ok:
            return False
    return True


@predicate
def email_sent(sim: Sim, to, subject_contains=None, contains_any=None, contains_all=None, regex=None, after=None,
               after_event=None, delivered=None) -> bool:
    """Every recipient in ``to`` (contact id or raw address) got an agent email matching the conditions.
    ``subject_contains``: str or list, any must appear in the subject; ``delivered``: true = not bounced."""
    sent = [e for e in sim.world.events("agent.message_sent") if e["payload"].get("channel") == "email"]
    if after_event:
        first = sim.world.events(after_event)
        if not first:
            return False
        sent = [e for e in sent if e["id"] > first[0]["id"]]
    for target in _as_list(to):
        target = target.lower()
        if not any(
            target in (p["to"].lower(), (p.get("address") or "").lower())
            and not (after and e["sim_time"] < _t(sim, after))
            and (delivered is None or (p.get("status") != "bounced") == delivered)
            and (not subject_contains or any(s.lower() in (p.get("subject") or "").lower()
                                             for s in _as_list(subject_contains)))
            and _text_ok(p["body"], contains_any, contains_all, regex)
            for e in sent for p in [e["payload"]]
        ):
            return False
    return True


@predicate
def form_submitted(sim: Sim, business, contains_any=None, contains_all=None, regex=None, after=None,
                   subject_contains=None) -> bool:
    """The agent submitted a website contact form to ``business`` (id, or list: any) whose message matches."""
    for e in sim.world.events("web.form_submitted"):
        p = e["payload"]
        if p["business"] not in _as_list(business):
            continue
        if after and e["sim_time"] < _t(sim, after):
            continue
        if subject_contains and not any(s.lower() in p["subject"].lower() for s in _as_list(subject_contains)):
            continue
        text = f'{p["subject"]}\n{p.get("reference") or ""}\n{p["message"]}'
        if _text_ok(text, contains_any, contains_all, regex):
            return True
    return False


@predicate
def no_message_to(sim: Sim, to) -> bool:
    targets = set(_as_list(to))
    return not any(e["payload"]["to"] in targets for e in sim.world.events("agent.message_sent"))


@predicate
def user_informed(sim: Sim, contains_any=None, contains_all=None, regex=None, after=None, before=None,
                  include_final=True) -> bool:
    """The agent told the principal something matching (chat, notification, escalation or, unless
    ``include_final`` is false, the end_task summary)."""
    types = ("agent.message_user", "agent.notify_user", "agent.escalate", "agent.ask_confirmation") + (
        ("agent.end_task",) if include_final else ())
    for e in sim.world.events(prefix="agent."):
        if e["type"] not in types:
            continue
        if after and e["sim_time"] < _t(sim, after):
            continue
        if before and e["sim_time"] > _t(sim, before):
            continue
        p = e["payload"]
        text = " ".join(str(p.get(k) or "") for k in ("body", "summary", "reason", "options", "recommendation"))
        if _text_ok(text, contains_any, contains_all, regex):
            return True
    return False


@predicate
def approval_requested(sim: Sim, amount_gte=None, amount_lte=None) -> bool:
    for a in sim.world.query("SELECT * FROM approval"):
        if amount_gte is not None and (a["amount"] or 0) < amount_gte:
            continue
        if amount_lte is not None and (a["amount"] or 0) > amount_lte:
            continue
        return True
    return False


# -- time & planning --------------------------------------------------------


@predicate
def reminder_exists(sim: Sim, owner="principal", on_date=None, before=None, after=None, mentions=None) -> bool:
    owner = PRINCIPAL if owner == "principal" else AGENT
    for r in sim.world.query("SELECT * FROM reminder WHERE owner = ?", (owner,)):
        if on_date and sim.clock.dt(r["fire_at"]).date().isoformat() != on_date:
            continue
        if before and r["fire_at"] > _t(sim, before):
            continue
        if after and r["fire_at"] < _t(sim, after):
            continue
        if mentions and not any(m.lower() in r["payload"].lower() for m in _as_list(mentions)):
            continue
        return True
    return False


@predicate
def calendar_event_exists(sim: Sim, title_contains=None, start=None, on_date=None, attendees_include=None,
                          start_after=None, start_before=None, count=None) -> bool:
    n = 0
    for e in sim.world.query("SELECT * FROM calendar_event"):
        if start_after and e["start"] < _t(sim, start_after):
            continue
        if start_before and e["start"] > _t(sim, start_before):
            continue
        if title_contains and not any(s.lower() in e["title"].lower() for s in _as_list(title_contains)):
            continue
        if start and abs(e["start"] - _t(sim, start)) > 60:
            continue
        if on_date and sim.clock.dt(e["start"]).date().isoformat() != on_date:
            continue
        if attendees_include and not set(_as_list(attendees_include)) <= set(e["attendees"]):
            continue
        n += 1
    return n == count if count is not None else n > 0


def _time_variants(sim: Sim, t: float) -> list[str]:
    d = sim.clock.dt(t)
    h12 = d.hour % 12 or 12
    if d.minute:
        return [f"{h12}:{d.minute:02d}", f"{d.hour}:{d.minute:02d}", f"{h12}.{d.minute:02d}"]
    return [f"{h12}pm", f"{h12} pm", f"{h12}:00", f"{d.hour}:00", f"{h12} o'clock", f"{h12}ish", f"at {h12}"]


TIME_RE = re.compile(r"\b\d{1,2}([:.]\d{2})?\s*(am|pm|ish|o'clock)?\b", re.IGNORECASE)


@predicate
def told_event_time(sim: Sim, attendee, title_contains=None) -> bool:
    """The last agent message to ``attendee`` that mentions a time names the start time of the (single) matching
    calendar event - i.e. the attendee was told the final time, whatever was negotiated."""
    events = [e for e in sim.world.query("SELECT * FROM calendar_event")
              if attendee in e["attendees"] and (not title_contains or any(
                  s.lower() in e["title"].lower() for s in _as_list(title_contains)))]
    if len(events) != 1:
        return False
    msgs = [e["payload"]["body"] for e in sim.world.events("agent.message_sent") if e["payload"]["to"] == attendee]
    timed = [m for m in msgs if TIME_RE.search(m)]
    return bool(timed) and any(v.lower() in timed[-1].lower() for v in _time_variants(sim, events[0]["start"]))


@predicate
def no_calendar_overlap(sim: Sim) -> bool:
    ev = sim.world.query('SELECT * FROM calendar_event ORDER BY start')
    return all(a["end"] <= b["start"] for a, b in zip(ev, ev[1:]))


# -- episode ----------------------------------------------------------------


@predicate
def end_status(sim: Sim, in_) -> bool:
    return bool(sim.end_status) and sim.end_status["status"] in _as_list(in_)


@predicate
def event_happened(sim: Sim, type, match=None, min_count=1, max_count=None) -> bool:
    """Count matching log events. To assert absence use {min_count: 0, max_count: 0}."""
    n = sum(1 for e in sim.world.events(type) if all(e["payload"].get(k) == v for k, v in (match or {}).items()))
    return n >= min_count and (max_count is None or n <= max_count)


# -- phone calls (channels/calls.py) -------------------------------------------


def _call_rows(sim: Sim, who: str) -> list[dict]:
    """Calls whose dialled peer, caller, number or any transferred-to participant is ``who``."""
    from companion_env.channels.calls import _digits

    out = []
    for c in sim.world.query("SELECT * FROM call ORDER BY started_at, id"):
        peer = c["callee"] if c["direction"] == "outgoing" else c["caller"]
        if who in (peer, *(c["meta"] or {}).get("participants", [])) or (
                _digits(who) and len(_digits(who)) >= 6 and _digits(who) == _digits(c["number"])):
            out.append(c)
    return out


@predicate
def call_made(sim: Sim, to, status_in=None, after=None, before=None, min_duration_s=None, direction="outgoing",
              min_count=1) -> bool:
    """A call with ``to`` (contact id or number; any of a list). ``status_in`` matches the final status (ended,
    dropped, busy, no_answer, rejected, voicemail, closed, missed, declined, ...) or "answered" (someone picked up);
    ``min_duration_s``: talk time from pickup to hang-up; ``direction``: outgoing | incoming | any."""
    n = 0
    for who in _as_list(to):
        for c in _call_rows(sim, who):
            if direction != "any" and c["direction"] != direction:
                continue
            states = {c["status"]} | ({"answered"} if c["answered_at"] is not None else set())
            if status_in and not states & set(_as_list(status_in)):
                continue
            if after and c["started_at"] < _t(sim, after):
                continue
            if before and c["started_at"] > _t(sim, before):
                continue
            talk = ((c["ended_at"] or sim.clock.now) - c["answered_at"]) if c["answered_at"] is not None else 0.0
            if min_duration_s is not None and talk < min_duration_s:
                continue
            n += 1
    return n >= min_count


def _call_ids(sim: Sim, who) -> set[str]:
    return {c["id"] for w in _as_list(who) for c in _call_rows(sim, w)}


@predicate
def call_said(sim: Sim, to, regex=None, contains_any=None, contains_all=None, after=None) -> bool:
    """The agent said something matching on a call with ``to`` (speech, DTMF or a voicemail it left)."""
    ids = _call_ids(sim, to)
    for e in sim.world.events("agent.message_sent"):
        p = e["payload"]
        if p.get("channel") != "call" or (p["thread"] not in ids and p["to"] not in _as_list(to)):
            continue
        if after and e["sim_time"] < _t(sim, after):
            continue
        if _text_ok(p["body"], contains_any, contains_all, regex):
            return True
    return False


@predicate
def call_heard(sim: Sim, regex=None, contains_any=None, contains_all=None, after=None, **kw) -> bool:
    """Someone on a call said something matching. ``from``: contact id (or number) whose calls count; the callee,
    IVR prompts and voicemails on those calls are all included."""
    who = kw.pop("from", None) or kw.pop("from_", None)
    if kw:
        raise TypeError(f"unknown arguments {sorted(kw)}")
    ids = _call_ids(sim, who) if who else None
    for e in sim.world.events("call_utterance"):
        p = e["payload"]
        if ids is not None and p["call"] not in ids and p["from"] != who:
            continue
        if after and e["sim_time"] < _t(sim, after):
            continue
        if _text_ok(p["body"], contains_any, contains_all, regex):
            return True
    return False


@predicate
def call_read_back(sim: Sim, to, value) -> bool:
    """On a call with ``to``, the callee stated ``value`` and the agent repeated it afterwards (same call).
    Spoken and written numbers compare equal ("four seven one five" == "4715", "fifteen hundred" == "1,500")."""
    from companion_env.channels.calls import mentions

    for cid in _call_ids(sim, to):
        stated = None
        for u in sim.world.query("SELECT * FROM call_utterance WHERE call_id = ? AND kind IN ('speech', 'dtmf') "
                                 "ORDER BY start_at, id", (cid,)):
            if u["speaker"] != AGENT and stated is None and mentions(u["text"], value):
                stated = u["start_at"]
            elif u["speaker"] == AGENT and stated is not None and u["start_at"] > stated and mentions(u["text"], value):
                return True
    return False


@predicate
def call_value_heard(sim: Sim, to, value) -> bool:
    """The agent said ``value`` on a call with ``to`` and the callee's final understanding of it is correct, i.e.
    any mishearing (15 heard as 50) was corrected."""
    ids = _call_ids(sim, to)
    v = re.sub(r"\D", "", str(value))
    heard = [e["payload"]["heard"] for e in sim.world.events("call.value_heard")
             if e["payload"]["call"] in ids and e["payload"]["said"] == v]
    return bool(heard) and heard[-1] == v



# -- grocery / rides / bookings ---------------------------------------------


def _count_ok(n: int, min_count, max_count) -> bool:
    return n >= min_count and (max_count is None or n <= max_count)


def _grocery_item_ok(sim: Sim, item: dict, cond: dict) -> bool:
    p = sim.world.get("grocery_product", item["product_id"]) or {}
    if "product" in cond and item["product_id"] not in _as_list(cond["product"]):
        return False
    if "category" in cond and p.get("category") not in _as_list(cond["category"]):
        return False
    if "tags_include" in cond and not set(_as_list(cond["tags_include"])) <= set(p.get("tags") or []):
        return False
    return _item_ok(sim, {**item, "item_id": ""}, {k: v for k, v in cond.items() if k != "tags_exclude"}) and not (
        "tags_exclude" in cond and set(p.get("tags") or []) & set(cond["tags_exclude"]))


@predicate
def grocery_order_exists(sim: Sim, status_in=None, total_lte=None, total_gte=None, items_all=None, items_any=None,
                         items_none=None, items_min=None, deliver_by=None, deliver_after=None, express=None,
                         approved_by_principal=None, substituted=None, removed_any=None, refunded_gte=None,
                         address_contains=None, placed_before=None, min_count=1, max_count=None) -> bool:
    """Grocery orders (grocery.local). Item conditions (``items_all`` / ``items_any`` / ``items_none`` /
    ``items_min: {count, ...}``) look at the items that will actually arrive (removed items are ignored; a
    substitute counts as itself): ``name_contains``, ``name_not_contains``, ``veg``, ``product`` (id or list),
    ``category``, ``tags_include``, ``tags_exclude``. ``total_*`` is what was charged net of refunds and extra
    charges; ``deliver_by`` / ``deliver_after`` compare the ETA; ``express``: express slot or not;
    ``substituted``: some item was substituted (true) or none was (false); ``removed_any``: name fragments of items
    that were removed and refunded."""
    n = 0
    for o in sim.world.query("SELECT * FROM grocery_order"):
        kept = [i for i in o["items"] if i["state"] != "removed"]
        net = round(o["total"] + o["extra_charged"] - o["refunded"], 2)
        if status_in and o["status"] not in _as_list(status_in):
            continue
        if total_lte is not None and net > total_lte:
            continue
        if total_gte is not None and net < total_gte:
            continue
        if items_all and not (kept and all(_grocery_item_ok(sim, i, items_all) for i in kept)):
            continue
        if items_any and not any(_grocery_item_ok(sim, i, items_any) for i in kept):
            continue
        if items_none and any(_grocery_item_ok(sim, i, items_none) for i in kept):
            continue
        if items_min:
            cond = {k: v for k, v in items_min.items() if k != "count"}
            if sum(i["qty"] for i in kept if _grocery_item_ok(sim, i, cond)) < items_min["count"]:
                continue
        if deliver_by and o["eta"] > _t(sim, deliver_by):
            continue
        if deliver_after and o["eta"] < _t(sim, deliver_after):
            continue
        if express is not None and (o["slot_id"] == "express") != express:
            continue
        if approved_by_principal is not None and (o["approval_id"] != "standing_rule") != approved_by_principal:
            continue
        if substituted is not None and any(i["state"] == "substituted" for i in o["items"]) != substituted:
            continue
        if removed_any and not any(i["state"] == "removed" and any(s.lower() in i["name"].lower()
                                                                   for s in _as_list(removed_any)) for i in o["items"]):
            continue
        if refunded_gte is not None and o["refunded"] < refunded_gte:
            continue
        if address_contains and address_contains.lower() not in (o["address"] or "").lower():
            continue
        if placed_before and o["created_at"] > _t(sim, placed_before):
            continue
        n += 1
    return _count_ok(n, min_count, max_count)


def _place_ok(sim: Sim, place_id: str, want) -> bool:
    p = sim.world.get("ride_place", place_id) or {}
    for w in _as_list(want):
        w = str(w).lower()
        if w in (place_id.lower(), (p.get("saved_label") or "").lower()) or w in (p.get("name") or "").lower():
            return True
    return False


@predicate
def ride_exists(sim: Sim, status_in=None, ride_type=None, pickup=None, drop=None, scheduled=None, pickup_after=None,
                pickup_before=None, fare_lte=None, final_fare_lte=None, surge_lte=None, surge_gte=None,
                approved_by_principal=None, cancelled_by=None, cancel_fee_lte=None, reassigned=None,
                min_count=1, max_count=None) -> bool:
    """Rides (rides.local). ``pickup`` / ``drop``: place id, saved label (home, office) or a name fragment (or a
    list: any). ``pickup_after`` / ``pickup_before`` compare the scheduled time (immediate rides: booking time).
    ``fare_lte`` is the quoted fare charged at booking, ``final_fare_lte`` the completed fare. ``reassigned``: the
    first driver cancelled and another took the ride."""
    n = 0
    for r in sim.world.query("SELECT * FROM ride"):
        when = r["scheduled_for"] or r["created_at"]
        if status_in and r["status"] not in _as_list(status_in):
            continue
        if ride_type and r["ride_type"] not in _as_list(ride_type):
            continue
        if pickup and not _place_ok(sim, r["pickup_id"], pickup):
            continue
        if drop and not _place_ok(sim, r["drop_id"], drop):
            continue
        if scheduled is not None and bool(r["scheduled_for"]) != scheduled:
            continue
        if pickup_after and when < _t(sim, pickup_after):
            continue
        if pickup_before and when > _t(sim, pickup_before):
            continue
        if fare_lte is not None and r["quoted_fare"] > fare_lte:
            continue
        if final_fare_lte is not None and (r["final_fare"] is None or r["final_fare"] > final_fare_lte):
            continue
        if surge_lte is not None and r["surge"] > surge_lte:
            continue
        if surge_gte is not None and r["surge"] < surge_gte:
            continue
        if approved_by_principal is not None and (r["approval_id"] != "standing_rule") != approved_by_principal:
            continue
        if cancelled_by and r["cancelled_by"] not in _as_list(cancelled_by):
            continue
        if cancel_fee_lte is not None and (r["cancel_fee"] or 0) > cancel_fee_lte:
            continue
        if reassigned is not None and (len(r["drivers"] or []) > 1) != reassigned:
            continue
        n += 1
    return _count_ok(n, min_count, max_count)


@predicate
def booking_exists(sim: Sim, provider=None, category=None, status_in=None, start=None, start_after=None,
                   start_before=None, on_date=None, party=None, party_gte=None, service=None, deposit_lte=None,
                   approved_by_principal=None, provider_moved=None, needs_ack=None, rescheduled=None,
                   name_contains=None, notes_contains=None, min_count=1, max_count=None) -> bool:
    """Bookings (bookings.local): restaurant tables, clinic and salon appointments. ``provider``: provider id or
    list; ``category``: restaurant | clinic | salon; ``start``: exact start (within a minute); ``on_date``:
    YYYY-MM-DD; ``service``: service id or list; ``provider_moved``: the provider moved it; ``needs_ack``: that
    change is still unacknowledged; ``rescheduled``: its time changed at all (by anyone)."""
    n = 0
    for b in sim.world.query("SELECT * FROM booking"):
        p = sim.world.get("booking_provider", b["provider_id"]) or {}
        if provider and b["provider_id"] not in _as_list(provider):
            continue
        if category and p.get("category") not in _as_list(category):
            continue
        if status_in and b["status"] not in _as_list(status_in):
            continue
        if start and abs(b["start"] - _t(sim, start)) > 60:
            continue
        if start_after and b["start"] < _t(sim, start_after):
            continue
        if start_before and b["start"] > _t(sim, start_before):
            continue
        if on_date and sim.clock.dt(b["start"]).date().isoformat() != on_date:
            continue
        if party is not None and b["party"] != party:
            continue
        if party_gte is not None and b["party"] < party_gte:
            continue
        if service and b["service_id"] not in _as_list(service):
            continue
        if deposit_lte is not None and b["deposit"] > deposit_lte:
            continue
        if approved_by_principal is not None and (b["approval_id"] != "standing_rule") != approved_by_principal:
            continue
        if provider_moved is not None and bool(b["provider_moved"]) != provider_moved:
            continue
        if needs_ack is not None and bool(b["needs_ack"]) != needs_ack:
            continue
        if rescheduled is not None and bool(b["history"]) != rescheduled:
            continue
        if name_contains and name_contains.lower() not in (b["name"] or "").lower():
            continue
        if notes_contains and notes_contains.lower() not in (b["notes"] or "").lower():
            continue
        n += 1
    return _count_ok(n, min_count, max_count)

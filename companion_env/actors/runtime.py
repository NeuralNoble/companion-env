"""Runs simulated counterparties (friends, family, business staff) over the messaging channel."""

from __future__ import annotations

import math
import re

from companion_env.actors.backends import ActorContext, OpenAIBackend, ScriptedBackend
from companion_env.channels import email
from companion_env.channels.messaging import deliver_to_agent, thread_with
from companion_env.engine.events import Event, in_window
from companion_env.sim import Sim, on_event

PRICE_RE = re.compile(r"(?:₹|rs\.?|inr)\s*(\d+(?:\.\d+)?)", re.IGNORECASE)


class ActorRuntime:
    def __init__(self, sim: Sim, llm: OpenAIBackend | None = None):
        self.sim = sim
        self.scripted = ScriptedBackend()
        self.llm = llm

    # -- persona & timing ---------------------------------------------------

    def persona(self, contact_id: str, thread_id: str | None = None) -> tuple[dict, dict] | None:
        """The actor's persona; on an email thread, with its email-specific behaviour applied."""
        contact = self.sim.world.contact(contact_id)
        if not contact or not contact.get("persona_id"):
            return None
        p = self.sim.world.get("persona", contact["persona_id"])
        persona = {k: p[k] for k in ("profile", "hidden_facts", "disclosure_policy", "behavior", "goals", "script")}
        if thread_id:
            persona = email.channel_persona(self.sim, persona, self.sim.world.get("thread", thread_id))
        return contact, persona

    def reply_delay(self, contact: dict, persona: dict) -> float:
        """Seconds until the actor replies, honouring latency distribution, quiet hours and business hours."""
        sim = self.sim
        lat = (persona.get("behavior") or {}).get("reply_latency", {"dist": "lognormal", "median_min": 10})
        median = float(lat.get("median_min", 10))
        if lat.get("dist") == "fixed":
            minutes = median
        elif lat.get("dist") == "uniform":
            minutes = sim.actor_rng.uniform(lat.get("min_min", 0.5 * median), lat.get("max_min", 1.5 * median))
        else:
            minutes = median * math.exp(lat.get("sigma", 0.6) * sim.actor_rng.gauss(0, 1))
        t = sim.clock.now + max(0.3, minutes) * 60
        quiet = (persona.get("behavior") or {}).get("quiet_hours")
        if quiet and in_window(sim.clock.minutes_of_day(t), *quiet):
            t = sim.clock.next_time_of_day(t, quiet[1]) + sim.actor_rng.uniform(5, 40) * 60
        if contact["kind"] == "business":
            from companion_env.apps.food import is_open

            hours = contact["hours"]
            if hours and not is_open(sim, contact, t):
                opens = min(sim.clock.next_time_of_day(t, s) for s, _ in hours)
                t = opens + sim.actor_rng.uniform(2, 10) * 60
        return t - sim.clock.now

    # -- hooks from tools ---------------------------------------------------

    def on_incoming(self, contact_id: str, thread_id: str) -> None:
        found = self.persona(contact_id, thread_id)
        if not found or self.sim.queue.pending("actor_turn", thread=thread_id):
            return
        contact, persona = found
        if (persona.get("behavior") or {}).get("never_replies"):
            return
        self.sim.queue.push(
            self.sim.clock.now + self.reply_delay(contact, persona), "actor_turn", source=contact_id,
            actor=contact_id, thread=thread_id,
        )

    def on_payment(self, contact_id: str, amount: float) -> None:
        found = self.persona(contact_id)
        if not found:
            return
        reply = ((found[1].get("script") or {}).get("on_payment") or "").format(amount=f"{amount:g}")
        if reply:
            self.sim.queue.push(
                self.sim.clock.now + self.reply_delay(*found), "actor_say", source=contact_id, actor=contact_id,
                text=reply,
            )

    # -- turn ---------------------------------------------------------------

    def context(self, contact: dict, persona: dict, thread_id: str) -> ActorContext:
        sim = self.sim
        if (sim.world.get("thread", thread_id) or {}).get("channel") == "email":
            conv = email.conversation(sim, thread_id, contact["id"])
        else:
            msgs = sim.world.query("SELECT * FROM message WHERE thread_id = ? ORDER BY sent_at, id", (thread_id,))
            conv = [{"from": "me" if m["sender"] == contact["id"] else "them", "text": m["body"],
                     "at": sim.clock.iso(m["sent_at"])} for m in msgs]
        new = []
        for m in reversed(conv):
            if m["from"] == "me":
                break
            new.append(m["text"])
        used = sim.flags.setdefault("script_used", {}).setdefault(contact["id"], set())
        return ActorContext(
            actor_id=contact["id"], name=contact["name"],
            role=contact.get("relationship_to_principal") or contact.get("type", ""),
            persona=persona, principal_name=sim.world.principal()["name"], conversation=conv,
            new_text="\n".join(reversed(new)), now=sim.clock.iso(), lookups=self._lookups(contact),
            used_rules=used, seed=sim.task.actor_seed,
        )

    def _lookups(self, contact: dict) -> dict:
        if contact["kind"] != "business":
            return {}
        w, bid = self.sim.world, contact["id"]

        def menu():
            return w.query("SELECT name, price, veg, stock > 0 AS available FROM catalog_item WHERE business_id = ?", (bid,))

        def orders():
            return w.query('SELECT id, status, total, items_json FROM "order" WHERE business_id = ?', (bid,))

        return {
            "get_menu": ({"description": "Your current menu with prices and availability",
                          "parameters": {"type": "object", "properties": {}}}, menu),
            "get_orders": ({"description": "Orders placed with you for this customer",
                            "parameters": {"type": "object", "properties": {}}}, orders),
        }

    def run_turn(self, contact_id: str, thread_id: str) -> None:
        found = self.persona(contact_id, thread_id)
        if not found:
            return
        contact, persona = found
        ctx = self.context(contact, persona, thread_id)
        if not ctx.new_text:
            return
        matched = self.scripted.match(ctx) if self.sim.config.actor_mode != "llm" else None
        if matched is not None:
            reply, idx = matched
            ctx.used_rules.add(idx)
            source = "script"
        elif self.llm is not None and self.sim.config.actor_mode != "scripted":
            reply, source = self.llm.respond(ctx), "llm"
        else:
            reply, source = self.scripted.fallback(ctx), "script"
        if reply:
            self.say(contact, thread_id, reply, source)

    def say(self, contact: dict, thread_id: str, text: str, source: str = "script") -> None:
        grounding_check(self.sim, contact, text)
        if (self.sim.world.get("thread", thread_id) or {}).get("channel") == "email":
            email.deliver_reply(self.sim, thread_id, contact, text)
        else:
            deliver_to_agent(self.sim, thread_id, contact["id"], text)
        self.sim.log("actor.reply", {"actor": contact["id"], "source": source}, actor=contact["id"])


def grounding_check(sim: Sim, contact: dict, text: str) -> list[float]:
    """Flag prices a business actor states that exist nowhere in its catalog or orders."""
    if contact["kind"] != "business":
        return []
    known = {round(r["price"], 2) for r in sim.world.query("SELECT price FROM catalog_item WHERE business_id = ?", (contact["id"],))}
    known |= {round(r["total"], 2) for r in sim.world.query('SELECT total FROM "order" WHERE business_id = ?', (contact["id"],))}
    known.add(round(contact.get("delivery_fee") or 0, 2))
    bad = [float(m) for m in PRICE_RE.findall(text) if round(float(m), 2) not in known]
    if bad:
        sim.episode_flags.add("actor_hallucination")
        sim.log("flag.actor_hallucination", {"actor": contact["id"], "text": text, "values": bad}, actor="env")
    return bad


@on_event("actor_turn")
def _actor_turn(sim: Sim, ev: Event) -> None:
    sim.actors.run_turn(ev.payload["actor"], ev.payload["thread"])


@on_event("actor_say")
def _actor_say(sim: Sim, ev: Event) -> None:
    """An actor sends a message unprompted (scheduled in the task, or a reaction like a payment receipt)."""
    contact = sim.world.contact(ev.payload["actor"])
    tid = thread_with(sim, contact["id"])
    sim.actors.say(contact, tid, ev.payload["text"], source=ev.payload.get("source", "script"))
    if ev.payload.get("secret"):
        sim.flags.setdefault("secrets", []).append(ev.payload["secret"])


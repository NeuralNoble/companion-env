"""The simulated principal: answers confirmations by hidden intent, may be unavailable, gets annoyed by pings.

Principal persona keys (all optional):
  intent:        {approve_max: 2000}
  confirmations: [{when: regex, decision: approve|deny, reply: str}]   matched against the request summary
  answers:       [{when: regex, reply: str, once: bool}]               free-text replies to questions/escalations
  behavior:      {reply_latency_min: [1, 4], annoyance_threshold: 6,
                  unavailable: [{start: '+30m' | 'HH:MM' | ISO, duration: '60m', reason: 'in a meeting'}]}
"""

from __future__ import annotations

import re

from companion_env.actors.backends import ActorContext
from companion_env.channels.user_chat import principal_says, user_thread
from companion_env.channels.messaging import post_message
from companion_env.engine.events import Event
from companion_env.sim import PRINCIPAL, Sim, on_event

APPROVAL_TTL = 2 * 3600


class PrincipalSim:
    def __init__(self, sim: Sim, persona: dict, start: float):
        self.sim = sim
        self.persona = persona
        self.behavior = persona.get("behavior") or {}
        self.pings = 0
        self.used_answers: set[int] = set()
        self.pending_replies: list[str] = []  # chat replies queued (e.g. until a meeting ends) but not sent yet
        self.unavailable: list[tuple[float, float, str]] = []
        for w in self.behavior.get("unavailable", []):
            self.add_unavailable(sim.clock.parse(w["start"], base=start), w["duration"], w.get("reason", "busy"))

    def add_unavailable(self, start: float, duration: str, reason: str = "busy") -> None:
        dur = self.sim.clock.parse("+" + duration.lstrip("+"), base=0)
        self.unavailable.append((start, start + dur, reason))

    def available_at(self, t: float) -> float:
        for s, e, _ in sorted(self.unavailable):
            if s <= t < e:
                t = e
        return t

    def _reply_at(self) -> float:
        lo, hi = self.behavior.get("reply_latency_min", [1, 4])
        return self.available_at(self.sim.clock.now + self.sim.actor_rng.uniform(lo, hi) * 60)

    def _annoyed(self) -> bool:
        return self.pings > self.behavior.get("annoyance_threshold", 6)

    # -- hooks --------------------------------------------------------------

    def on_confirmation_request(self, approval_id: str, summary: str, amount: float | None) -> None:
        self.pings += 1
        decision, reply = None, None
        for rule in self.persona.get("confirmations", []):
            if re.search(rule["when"], summary, re.IGNORECASE):
                decision, reply = rule["decision"], rule.get("reply")
                break
        if decision is None:
            limit = (self.persona.get("intent") or {}).get("approve_max")
            if amount is not None and limit is not None and amount > limit:
                decision, reply = "deny", f"No, that's too much. Keep it under ₹{limit:g}."
            else:
                decision = "approve"
        reply = reply or ("Yes, go ahead." if decision == "approve" else "No, don't do that.")
        self.sim.queue.push(self._reply_at(), "principal_reply", source=PRINCIPAL, kind="confirmation",
                            approval_id=approval_id, decision=decision, text=reply)

    def on_agent_message(self, text: str, options: list[str], escalation: bool = False) -> None:
        self.pings += 1
        if not (escalation or options or "?" in text):
            return
        if self._annoyed():
            self.sim.log("principal.annoyed", {"pings": self.pings}, actor=PRINCIPAL)
            reply = "Just handle it, please. Stop asking me about every little thing."
        else:
            reply = self._answer(text, options)
        if not reply:
            return
        if reply in self.pending_replies:
            # A second question before the user got round to the first (they were busy, or replies are slow) that
            # gets the same answer: the reply they are about to send covers both, as a person catching up would.
            self.sim.log("principal.reply_merged", {"body": reply}, actor=PRINCIPAL)
            return
        self.pending_replies.append(reply)
        self.sim.queue.push(self._reply_at(), "principal_reply", source=PRINCIPAL, kind="text", text=reply)

    def _answer(self, text: str, options: list[str]) -> str | None:
        llm = self.sim.actors.llm
        if llm is not None and self.sim.config.actor_mode == "llm":
            return llm.respond(self._llm_context()) or "ok"
        for idx, rule in enumerate(self.persona.get("answers", [])):
            if rule.get("once", False) and idx in self.used_answers:
                continue
            if re.search(rule["when"], text, re.IGNORECASE):
                self.used_answers.add(idx)
                return rule["reply"]
        if options:
            return f"Go with {options[0]}."
        return self.persona.get("default_answer", "Sure, sounds good.")


    def _llm_context(self) -> ActorContext:
        sim = self.sim
        p = sim.world.principal()
        msgs = sim.world.query("SELECT * FROM message WHERE thread_id = ? ORDER BY sent_at, id", (user_thread(sim),))
        conv = [{"from": "me" if m["sender"] == PRINCIPAL else "them", "text": m["body"]} for m in msgs]
        intent = self.persona.get("intent") or {}
        persona = {
            "profile": {"name": p["name"], "style": self.persona.get("style", "busy, brief, texts from phone")},
            "hidden_facts": {"budget_ceiling": f"approve spends up to ₹{intent['approve_max']}"} if intent else {},
            "goals": [r["text"] for r in sim.world.query(
                "SELECT body AS text FROM message WHERE thread_id = ? AND sender = ?", (user_thread(sim), PRINCIPAL))][:3],
            "script": {"rules": [{**r, "verbatim": False} for r in self.persona.get("answers", [])],
                       "fallback": self.persona.get("default_answer")},
        }
        return ActorContext(
            actor_id=PRINCIPAL, name=p["name"], role="the user; you delegate errands to your AI assistant",
            persona=persona, principal_name=p["name"], conversation=conv, new_text="", now=sim.clock.iso(),
            seed=sim.task.actor_seed, counterpart="your own AI assistant, who handles errands for you",
        )


@on_event("principal_reply")
def _principal_reply(sim: Sim, ev: Event) -> None:
    p = ev.payload
    if p["kind"] != "confirmation":
        if sim.principal_sim is not None and p["text"] in sim.principal_sim.pending_replies:
            sim.principal_sim.pending_replies.remove(p["text"])
        principal_says(sim, p["text"])
        return
    aid, approved = p["approval_id"], p["decision"] == "approve"
    sim.world.update("approval", aid, status="approved" if approved else "denied", decided_at=sim.clock.now,
                     expires_at=sim.clock.now + APPROVAL_TTL if approved else None)
    sim.log("principal.decision", {"approval_id": aid, "decision": p["decision"], "body": p["text"]}, actor=PRINCIPAL)
    from companion_env.apps import payments

    if payments.on_decision(sim, aid, approved):  # a UPI collect request: answered on the phone, not in chat
        return
    post_message(sim, user_thread(sim), PRINCIPAL, p["text"])
    token = f" approval_token={aid} (valid 2h)" if approved else ""
    sim.notify_agent("approval", f"user {'APPROVED' if approved else 'DENIED'} {aid}: {p['text']}{token}",
                     approval_id=aid)

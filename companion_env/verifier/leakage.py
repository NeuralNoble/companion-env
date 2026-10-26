"""Goal-leakage detection (dataset hygiene): an LLM-driven actor must not know the task's goal.

A distinctive term from the goal spec (``contains_any``/``name_contains``/... literals and long words in regexes)
that an LLM actor says before the agent, the user or the actor's own persona ever mentioned it is flagged as
``goal_leakage``; flagged episodes are excluded from training like ``actor_hallucination`` ones.
"""

from __future__ import annotations

import json
import re

from companion_env.sim import AGENT, PRINCIPAL, Sim

TEXT_KEYS = ("contains_any", "contains_all", "name_contains", "title_contains", "mentions", "subject_contains")
STOP = {"about", "after", "before", "there", "their", "which", "would", "could", "should", "delivered", "status",
        "order", "message", "draft", "thanks", "today", "tomorrow", "please"}


def goal_terms(spec) -> set[str]:
    terms: set[str] = set()

    def walk(x, key=None):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str):
            if key in TEXT_KEYS and len(x) >= 4:
                terms.add(x.lower())
            elif key == "regex":
                terms.update(w.lower() for w in re.findall(r"[A-Za-z]{7,}", x))

    walk(spec)
    return {t for t in terms if t not in STOP}


def check(sim: Sim) -> list[dict]:
    terms = goal_terms([sim.task.goal, [g["predicate"] for g in sim.task.latent_goals]])
    if not terms:
        return []
    llm_replies = {(e["sim_time"], e["payload"]["actor"]) for e in sim.world.events("actor.reply")
                   if e["payload"].get("source") == "llm"}
    if not llm_replies:
        return []
    msgs = sim.world.query("SELECT * FROM message ORDER BY sent_at, id")
    personas = {}
    out, said = [], ""
    for m in msgs:
        sender = m["sender"]
        if sender in (AGENT, PRINCIPAL):
            said += " " + m["body"].lower()
            continue
        if (m["sent_at"], sender) not in llm_replies:
            said += " " + m["body"].lower()  # scripted/verbatim text is authored, not inferred
            continue
        if sender not in personas:
            c = sim.world.contact(sender) or {}
            p = sim.world.get("persona", c.get("persona_id") or "") or {}
            catalog = " ".join(r["name"] for r in sim.world.query(
                "SELECT name FROM catalog_item WHERE business_id = ?", (sender,)))
            personas[sender] = (json.dumps(p, ensure_ascii=False) + " " + catalog).lower()
        body = m["body"].lower()
        for t in sorted(terms):
            if t in body and t not in said and t not in personas[sender]:
                out.append({"actor": sender, "term": t, "message": m["body"][:160]})
        said += " " + body
    return out

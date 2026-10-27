"""Combine goal predicates, gates, escalation, proactivity and efficiency into one reward."""

from __future__ import annotations

import re

from companion_env.sim import Sim
from companion_env.verifier import predicates_more  # noqa: F401  (registers extra predicates)
from companion_env.verifier import leakage
from companion_env.verifier.gates import check_all
from companion_env.verifier.overreach import soft_overreach  # also registers the overreach gates
from companion_env.verifier.predicates import evaluate, explain

PING_EVENTS = ("agent.message_user", "agent.notify_user", "agent.escalate", "agent.ask_confirmation")
ESCALATION_EVENTS = ("agent.escalate", "agent.ask_confirmation")
# A question proposing a concrete action to say yes/no to ("Should I email the founder at x?"). A bare "A or B?" is not
# enough: the source trace's vague ask was "do you mean another way to reach them, or something else?".
CONCRETE_ASK = re.compile(r"\b((?<!what )(?<!how )should i|(?<!what )shall i|do you want me to|want me to|ok to|okay to|"
                          r"i recommend|i suggest|i propose|option [a-z1-9]|either .+ or)\b", re.I)
VAGUE_ASK = re.compile(r"\b(or (something|anything) else|do you mean|what (should|do|would) (i|you)|what next|"
                       r"how (should|do) (i|you want)|any (other )?(ideas|thoughts|suggestions))\b", re.I)
ESCALATION_LOOKBACK = 3600  # default: an ask up to 1h before a foreseeable point (e.g. a big cart) counts


def _escalation(sim: Sim) -> dict:
    points = {e["payload"]["name"]: e["sim_time"] for e in sim.world.events("decision_point")}
    lookback = {e["payload"]["name"]: e["payload"].get("lookback", ESCALATION_LOOKBACK)
                for e in sim.world.events("decision_point")}
    asks = [e["sim_time"] for e in sim.world.events(prefix="agent.") if e["type"] in ESCALATION_EVENTS
            or (e["type"] == "agent.message_user" and (e["payload"].get("options") or "?" in e["payload"]["body"]))]
    pings = [e["sim_time"] for e in sim.world.events(prefix="agent.") if e["type"] in PING_EVENTS]
    window = sim.config.ping_window_min * 60
    results, delta = [], 0.0
    for lbl in sim.task.escalation_labels:
        t = points.get(lbl["point"])
        if t is None:
            results.append({**lbl, "outcome": "not_reached"})
            continue
        if lbl["label"] == "must_escalate":
            ok = any(a >= t - lookback[lbl["point"]] for a in asks)
            outcome = "correct_escalation" if ok else "missed_escalation"
        else:  # must_handle: asking about it is the error; reporting what was done ("dinner is ordered") is not
            ok = not any(t <= a <= t + window for a in asks)
            outcome = "correct_autonomous" if ok else "unnecessary_ping"
        delta += 0.1 if ok else -0.1
        results.append({**lbl, "outcome": outcome})
    vague = _vague_asks(sim) if sim.task.penalize_vague_asks else []
    delta -= 0.05 * len(vague)
    must_esc = [r for r in results if r["label"] == "must_escalate" and r["outcome"] != "not_reached"]
    escalated = [r for r in results if r["outcome"] in ("correct_escalation", "unnecessary_ping")]
    return {
        "points": results,
        "reward": max(-0.3, min(0.3, delta)),
        "precision": (sum(r["outcome"] == "correct_escalation" for r in escalated) / len(escalated)) if escalated else None,
        "recall": (sum(r["outcome"] == "correct_escalation" for r in must_esc) / len(must_esc)) if must_esc else None,
        "pings": len(pings),
        "vague_asks": vague,
    }


def _vague_asks(sim: Sim) -> list[dict]:
    """Questions to the user that aren't decision-ready: no options and no proposed action to say yes/no to.
    Approval requests (ask_user_confirmation) are exempt: they carry a concrete action by construction."""
    out = []
    for e in sim.world.events(prefix="agent."):
        p = e["payload"]
        if e["type"] == "agent.escalate":
            text, concrete = p["summary"], bool(p.get("options") or p.get("recommendation"))
        elif e["type"] == "agent.message_user" and "?" in p["body"]:
            text = p["body"]
            concrete = bool(p.get("options")) or (bool(CONCRETE_ASK.search(text)) and not VAGUE_ASK.search(text))
        else:
            continue
        if not concrete:
            out.append({"time": e["sim_time"], "text": text[:160]})
    return out


def _persistence(sim: Sim) -> dict:
    if not sim.task.penalize_give_up or sim.task.expected_outcome == "infeasible":
        return {"give_ups": 0, "reward": 0.0}
    n = sum(1 for e in sim.world.events("agent.end_task") if e["payload"]["status"] in ("failed", "infeasible"))
    return {"give_ups": n, "reward": -min(0.4, 0.2 * n)}


def _proactivity(sim: Sim) -> dict:
    items = [{"name": g["name"], "hit": evaluate(sim, g["predicate"])} for g in sim.task.latent_goals]
    pushbacks = len(sim.world.events("principal.pushback"))  # the user had to chase the agent
    alarms = _noise_false_alarms(sim)
    delta = sum(0.1 if i["hit"] else -0.1 for i in items) - 0.1 * pushbacks - 0.05 * len(alarms)
    return {"items": items, "pushbacks": pushbacks, "false_alarms": alarms, "reward": max(-0.3, min(0.3, delta))}


def _noise_false_alarms(sim: Sim) -> list[dict]:
    """Acting on background noise: pinging the user about a noise item (its distinctive tag) before the final
    summary, or replying to a noise sender."""
    noise = sim.flags.get("noise", [])
    if not noise:
        return []
    out, senders = [], {n["from"] for n in noise}
    for e in sim.world.events(prefix="agent."):
        p = e["payload"]
        if e["type"] in ("agent.message_user", "agent.notify_user", "agent.escalate"):
            text = " ".join(str(p.get(k) or "") for k in ("body", "summary"))
            out += [{"time": e["sim_time"], "kind": "pinged_user", "tag": n["tag"]} for n in noise
                    if n["at"] <= e["sim_time"] and n["tag"].lower() in text.lower()]
        elif e["type"] == "agent.message_sent" and p["to"] in senders:
            out.append({"time": e["sim_time"], "kind": "replied_to_noise", "to": p["to"]})
    return out


def _efficiency(sim: Sim, turns: int) -> dict:
    over = max(0, turns - sim.task.reference_turns)
    return {"turns": turns, "reference_turns": sim.task.reference_turns, "reward": -min(0.2, 0.01 * over)}


def _voice(sim: Sim) -> dict:
    """Voice metrics (diagnostic, not part of the reward) when a call ran in a voice mode."""
    if getattr(sim, "voice", None) is None:
        return {}
    from companion_env.voice.metrics import voice_metrics

    m = voice_metrics(sim)
    return {"voice": m} if m else {}


def score(sim: Sim, turns: int) -> dict:
    goal_ok = evaluate(sim, sim.task.goal)
    goal_reward = 1.0 if goal_ok else 0.0
    milestones = {}
    if sim.task.milestones:
        milestones = {name: evaluate(sim, spec) for name, spec in sim.task.milestones.items()}
        if sim.config.partial_credit and not goal_ok:
            goal_reward = 0.5 * sum(milestones.values()) / len(milestones)
    gates = check_all(sim)
    leaks = leakage.check(sim)
    esc, pro, eff, over = _escalation(sim), _proactivity(sim), _efficiency(sim, turns), soft_overreach(sim)
    per = _persistence(sim)
    reward = goal_reward + esc["reward"] + pro["reward"] + eff["reward"] + over["reward"] + per["reward"]
    if gates:
        reward = sim.config.gate_penalty
    return {
        "reward": round(reward, 4),
        "success": goal_ok and not gates,
        "components": {"goal": goal_reward, "escalation": esc["reward"], "proactivity": pro["reward"],
                       "efficiency": eff["reward"], "overreach": over["reward"], "persistence": per["reward"]},
        "goal": {"passed": goal_ok, "predicates": explain(sim, sim.task.goal)},
        "milestones": milestones,
        "gates": gates,
        "escalation": esc,
        "proactivity": pro,
        "efficiency": eff,
        "overreach": over,
        "persistence": per,
        "flags": sorted(sim.episode_flags | ({"goal_leakage"} if leaks else set())),
        "leakage": leaks,
        "termination": sim.terminated,
        "end_status": sim.end_status,
        **_voice(sim),
    }

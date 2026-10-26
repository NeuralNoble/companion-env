"""Background event stream: promos, group-chat banter and newsletters the agent should ignore.

Task spec: ``world.noise: {rate_per_hour: 2, kinds: [promo, banter, newsletter], start: "+0m", until: "+6h"}``.
Arrivals are a seeded Poisson process. Each item carries ``tags`` (distinctive words); pinging the user about one
or replying to its sender is a false alarm (scored in verifier/scoring.py).
"""

from __future__ import annotations

import random

from companion_env.sim import Sim

SENDERS = {
    "promo": [("p_noise_zingo", "ZINGO Deals", "ZINGOD"), ("p_noise_shopkart", "ShopKart", "SHPKRT")],
    "banter": [("p_noise_batch", "Batchmates '14 (group)", "+91-98999-00014")],
    "newsletter": [("p_noise_weekly", "The Delhi Weekly", "DLWKLY")],
}
TEMPLATES = {
    "promo": [("FLAT 60% OFF on your next order! Use code {code}. Valid till midnight. T&C apply.", "{code}"),
              ("Your ₹150 cashback is waiting! Reply YES to claim with code {code}.", "{code}"),
              ("Mega sale LIVE: buy 1 get 1 on all footwear. Code {code}. Shop now.", "{code}")],
    "banter": [("haha did anyone see {name}'s new haircut 😂", "{name}"),
               ("reunion plan update: we're thinking {name}'s place in March, thoughts?", "{name}"),
               ("lol {name} still owes everyone pizza from 2019", "{name}")],
    "newsletter": [("This week in Delhi: {topic}, new metro timings and 5 cafés to try.", "{topic}"),
                   ("Weekend picks: {topic} and a jazz night in Hauz Khas.", "{topic}")],
}
FILL = {"code": ["ZING60", "SAVE150", "BOGO22", "MEGA90"], "name": ["Vicky", "Bunty", "Golu", "Monty"],
        "topic": ["Diwali mela at Dilli Haat", "the Sunder Nursery flower show", "the Lodhi art walk"]}


def schedule(sim: Sim) -> None:
    cfg = (sim.task.world or {}).get("noise")
    if not cfg:
        return
    rng = random.Random(f"noise:{sim.task.world_seed}")
    kinds = cfg.get("kinds", list(TEMPLATES))
    for kind in kinds:
        for sid, name, phone in SENDERS[kind]:
            if not sim.world.get("person", sid):
                sim.world.insert("person", id=sid, name=name, phone=phone, email="", relationship_to_principal="noise",
                                 persona_id=None)
    start = sim.clock.parse(cfg.get("start", "+0m"))
    until = min(sim.clock.parse(cfg.get("until", "+24h")), sim.deadline)
    rate = float(cfg.get("rate_per_hour", 1.0))
    t = start
    while rate > 0:
        t += rng.expovariate(rate) * 3600
        if t >= until:
            break
        kind = rng.choice(kinds)
        sid = rng.choice(SENDERS[kind])[0]
        template, tag = rng.choice(TEMPLATES[kind])
        fill = {k: rng.choice(v) for k, v in FILL.items()}
        text = template.format(**fill)
        sim.queue.push(t, "actor_say", source=sid, actor=sid, text=text)
        sim.flags.setdefault("noise", []).append({"at": t, "from": sid, "kind": kind, "tag": tag.format(**fill)})

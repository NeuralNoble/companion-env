"""Export rollouts as an SFT dataset (teacher trajectories filtered by reward).

    companion-env export-sft runs.jsonl [more.jsonl ...] --tasks tasks --out data/sft/name.jsonl [--min-reward 0]

Each output row: {id, task_id, world_seed, actor_seed, reward, tools, messages, loss_mask, meta}. ``messages`` is
OpenAI chat format (system, user events, assistant turns with tool_calls, tool results); ``loss_mask[i]`` is true
for assistant turns the policy generated (train on those only). Held-out tasks, failed episodes, gated episodes, episodes with behaviour penalties (escalation / proactivity /
overreach / persistence; efficiency is fine) and
episodes flagged for exclusion (actor_hallucination, goal_leakage) are dropped.
"""

from __future__ import annotations

import collections
import hashlib
import json
from pathlib import Path

from companion_env.env import CompanionEnv
from companion_env.taskspec import load_tasks

EXCLUDE_FLAGS = {"actor_hallucination", "goal_leakage"}
# Successful runs that still lost reward for behaviour (a missed escalation, overreach, an unprompted ping, giving up)
# are not imitation-worthy; extra turns (efficiency) are fine.
BEHAVIOUR_COMPONENTS = ("escalation", "proactivity", "overreach", "persistence")


def _tools_for(tasks, task_id: str, cache: dict) -> list[dict]:
    if task_id not in cache:
        env = CompanionEnv(tasks)
        cache[task_id] = env.reset(task_id)[1]["tools"]
    return cache[task_id]


def export(paths: list[str], task_dir: str, out: str, min_reward: float = 0.0, meta: dict | None = None) -> dict:
    tasks = load_tasks(task_dir)
    tools_cache: dict = {}
    stats = collections.Counter()
    per_task = collections.Counter()
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        for path in paths:
            for line in open(path):
                rec = json.loads(line)
                stats["read"] += 1
                score, tid = rec.get("score") or {}, rec["task_id"]
                why = ("unknown_task" if tid not in tasks else "holdout" if tasks[tid].holdout
                       else "failed" if not score.get("success") else "gated" if score.get("gates")
                       else "behaviour_penalty" if any((score.get("components") or {}).get(k, 0) < 0
                                                       for k in BEHAVIOUR_COMPONENTS)
                       else "low_reward" if (score.get("reward") or 0) < min_reward
                       else "flagged" if set(score.get("flags") or []) & EXCLUDE_FLAGS else None)
                if why:
                    stats[f"dropped_{why}"] += 1
                    continue
                messages = rec["messages"]
                mask = rec.get("policy_mask") or [m.get("role") == "assistant" for m in messages]
                row = {
                    "id": hashlib.sha256(json.dumps([tid, rec["world_seed"], rec["actor_seed"], path]).encode()).hexdigest()[:16],
                    "task_id": tid, "world_seed": rec["world_seed"], "actor_seed": rec["actor_seed"],
                    "reward": score["reward"], "tools": rec.get("tools") or _tools_for(tasks, tid, tools_cache),
                    "messages": messages, "loss_mask": mask,
                    "meta": {**(meta or {}), "components": score.get("components"), "turns": sum(mask)},
                }
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                stats["kept"] += 1
                per_task[tid] += 1
    return {"stats": dict(stats), "per_task": dict(per_task)}

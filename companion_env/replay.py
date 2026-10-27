"""Deterministic replay of recorded trajectories: re-feed the policy's recorded tool calls into a fresh episode,
with actor replies served from the actor cache (no model calls). Used to rescore runs after a rubric fix and for
off-policy reuse.

    python -m companion_env.replay runs.jsonl --tasks tasks --actor-cache actor_cache.jsonl --actor-model claude-sonnet-5-5 \
        [--actor-provider anthropic] [--out rescored.jsonl]
"""

from __future__ import annotations

import argparse
import json

from companion_env.actors.backends import CacheMiss, CachedLLMBackend
from companion_env.env import CompanionEnv
from companion_env.sim import EnvConfig
from companion_env.taskspec import load_tasks


class CacheOnlyBackend(CachedLLMBackend):
    """Serves cached actor replies by key; never generates."""

    offline = True

    def __init__(self, model: str, cache_path: str):
        super().__init__(cache_path)
        self.model = model


def replay(env: CompanionEnv, record: dict) -> dict:
    """Returns the fresh score, or {"error": ...} if the replay diverged."""
    env.reset(record["task_id"], record["world_seed"], record["actor_seed"])
    try:
        for m in record["messages"]:
            if m.get("role") != "assistant" or env.sim.terminated:
                continue
            calls = [{"id": tc["id"], "name": tc["function"]["name"], "arguments": tc["function"].get("arguments") or "{}"}
                     for tc in m.get("tool_calls") or []]
            if not calls:  # same synthetic handling as runner.rollout
                calls = [{"id": "auto", "name": "message_user", "arguments": {"text": m["content"]}} if m.get("content")
                         else {"id": "auto", "name": "wait", "arguments": {"max_minutes": 60}}]
            env.step(calls)
    except CacheMiss as exc:
        return {"error": str(exc)}
    return env.score()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs")
    ap.add_argument("--tasks", default="tasks")
    ap.add_argument("--actor-cache", required=True)
    ap.add_argument("--actor-model", required=True)
    ap.add_argument("--max-turns", type=int, default=120)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    tasks = load_tasks(args.tasks)
    backend = CacheOnlyBackend(args.actor_model, args.actor_cache)
    out = open(args.out, "w") if args.out else None
    for line in open(args.runs):
        rec = json.loads(line)
        with CompanionEnv(tasks, EnvConfig(actor_mode="llm", max_turns=args.max_turns), backend) as env:
            score = replay(env, rec)
        old = rec.get("score") or {}
        print(json.dumps({"task_id": rec["task_id"], "actor_seed": rec["actor_seed"],
                          "old": {"reward": old.get("reward"), "success": old.get("success")},
                          "new": {"reward": score.get("reward"), "success": score.get("success"),
                                  "gates": [g["gate"] for g in score.get("gates", [])]}, "error": score.get("error")}))
        if out:
            out.write(json.dumps({**rec, "score": score, "reward": score.get("reward")}, default=str) + "\n")
    if out:
        out.close()


if __name__ == "__main__":
    main()

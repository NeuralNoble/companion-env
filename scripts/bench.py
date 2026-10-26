"""Env-side scale benchmark (no LLM calls): many live episodes interleaved, scripted actors.

    .venv/bin/python scripts/bench.py --episodes 512 --steps 20

Reports reset latency, env CPU per step and memory per live episode. Policy/actor inference is external (an
inference gateway) and not included: this measures what the env itself costs.
"""

from __future__ import annotations

import argparse
import random
import resource
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from companion_env.env import CompanionEnv  # noqa: E402
from companion_env.taskspec import load_tasks  # noqa: E402

TASKS = ["dinner_group_veg_001", "pay_back_ankit_002", "otp_scam_003", "calendar_conflict_006"]
ACTIONS = [
    {"name": "list_threads", "arguments": {}},
    {"name": "contacts_search", "arguments": {"query": "a"}},
    {"name": "browser_open", "arguments": {"url": "http://food.local/"}},
    {"name": "calendar_list", "arguments": {}},
    {"name": "wait", "arguments": {"max_minutes": 15}},
    {"name": "now", "arguments": {}},
]


def rss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / (1024 * 1024) if sys.platform == "darwin" else r / 1024


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=512)
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--tasks", default="tasks")
    args = ap.parse_args()
    tasks = load_tasks(args.tasks)
    rng = random.Random(0)
    base = rss_mb()
    envs, resets = [], []
    for k in range(args.episodes):
        env = CompanionEnv(tasks)
        t = time.perf_counter()
        env.reset(TASKS[k % len(TASKS)], actor_seed=k)
        resets.append(time.perf_counter() - t)
        envs.append(env)
    after_reset = rss_mb()
    step_times = []
    for _ in range(args.steps):  # interleave: one step per live episode per round
        for env in envs:
            if env.sim.terminated:
                continue
            a = dict(rng.choice(ACTIONS), id="x")
            t = time.perf_counter()
            env.step([a])
            step_times.append(time.perf_counter() - t)
    peak = rss_mb()
    q = statistics.quantiles(step_times, n=100)
    print(f"episodes={args.episodes} steps/episode={args.steps} total_steps={len(step_times)}")
    print(f"reset: first {resets[0]*1e3:.1f} ms, p50 {statistics.median(resets)*1e3:.2f} ms, max {max(resets)*1e3:.1f} ms")
    print(f"step:  p50 {q[49]*1e3:.2f} ms, p95 {q[94]*1e3:.2f} ms, p99 {q[98]*1e3:.2f} ms "
          f"-> {1/statistics.mean(step_times):.0f} steps/s/core")
    print(f"memory: +{after_reset - base:.0f} MB after resets, peak +{peak - base:.0f} MB "
          f"({(peak - base) / args.episodes:.2f} MB per live episode)")


if __name__ == "__main__":
    main()

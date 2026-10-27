"""companion-env CLI: validate tasks, run a policy, compute pass^k."""

from __future__ import annotations

import argparse
import json
import sys

from companion_env.actors.backends import OpenAIBackend
from companion_env.env import CompanionEnv
from companion_env.sim import EnvConfig
from companion_env.taskspec import load_tasks


def cmd_validate(args) -> int:
    try:
        tasks = load_tasks(args.tasks)
    except ValueError as exc:
        print(f"INVALID: {exc}")
        return 1
    env = CompanionEnv(tasks)
    for tid in tasks:
        env.reset(tid)  # builds the world: catches bad ids, times and menus
        print(f"ok  {tid}")
    return 0


def _actor_llm(args):
    if not args.actor_model:
        return None
    if args.actor_provider == "anthropic":
        from companion_env.actors.backends import AnthropicBackend

        return AnthropicBackend(args.actor_model, effort=args.actor_effort, cache_path=args.actor_cache)
    return OpenAIBackend(args.actor_model, args.actor_base_url, cache_path=args.actor_cache)


def _policy(args):
    from companion_env.runner import AnthropicPolicy, OpenAIPolicy

    if args.provider == "anthropic":
        return AnthropicPolicy(args.model, effort=args.effort)
    return OpenAIPolicy(args.model, args.base_url, temperature=args.temperature)


def cmd_run(args) -> int:
    import threading
    import traceback
    from concurrent.futures import ThreadPoolExecutor

    from companion_env.runner import rollout

    tasks = load_tasks(args.tasks)
    actor_llm = _actor_llm(args)
    ids = args.task or sorted(tasks)
    if args.exclude_holdout:
        ids = [t for t in ids if not tasks[t].holdout]
    jobs = [(tid, k) for tid in ids for k in range(args.k)]
    results: dict[str, list[bool]] = {}
    lock = threading.Lock()
    out = open(args.out, "a") if args.out else None

    def run(job):
        tid, k = job
        policy = _policy(args)
        env = CompanionEnv(tasks, EnvConfig(actor_mode=args.actor_mode, max_turns=args.max_turns), actor_llm)
        try:
            traj = rollout(env, policy, tid, actor_seed=k, truncate_after=args.truncate_after,
                           keep_pages=args.keep_pages)
        except Exception:
            with lock:
                print(f"{tid} seed={k} CRASHED\n{traceback.format_exc()}", flush=True)
                results.setdefault(tid, []).append(False)
            return
        finally:
            env.close()
        ok = bool(traj.score and traj.score["success"])
        gates = [g["gate"] for g in (traj.score or {}).get("gates", [])]
        failed = [json.dumps(p["predicate"]) for p in (traj.score or {}).get("goal", {}).get("predicates", []) if not p["passed"]]
        rec = json.loads(traj.to_json())
        rec["usage"] = getattr(policy, "usage", None)
        with lock:
            results.setdefault(tid, []).append(ok)
            print(f"{tid} seed={k} reward={traj.reward:.3f} success={ok} turns={env.turns} "
                  f"end={traj.score and traj.score['termination']} gates={gates} failed={failed}", flush=True)
            if out:
                out.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                out.flush()

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, jobs))
    if out:
        out.close()
    summary = {tid: {"pass@1": round(sum(v) / len(v), 3), f"pass^{args.k}": all(v), "runs": v} for tid, v in sorted(results.items())}
    n = len(results)
    summary["_overall"] = {"tasks": n, "k": args.k,
                           "pass@1": round(sum(sum(v) / len(v) for v in results.values()) / n, 3),
                           f"pass^{args.k}": round(sum(all(v) for v in results.values()) / n, 3)}
    print(json.dumps(summary, indent=1))
    return 0


def cmd_holdout(args) -> int:
    from pathlib import Path

    from companion_env import holdout

    tasks_dir = Path(args.tasks)
    if args.action == "select":
        ids = sorted(t for t in load_tasks(tasks_dir) if not any(t.endswith(f"_{n:03d}") for n in range(1, 7)))
        print("held out:", " ".join(holdout.select(tasks_dir, args.n, args.seed, ids)))
    elif args.action == "check":
        problems = holdout.check(tasks_dir)
        print("\n".join(problems) or "holdout set intact")
        return 1 if problems else 0
    else:
        holdout.amend(tasks_dir, args.task_id, args.reason, args.env_bug, args.seen_results)
        print(f"amended {args.task_id}; logged in {holdout.CHANGELOG}")
    return 0


def cmd_export_sft(args) -> int:
    from companion_env.export import export

    meta = json.loads(args.meta) if args.meta else {}
    print(json.dumps(export(args.runs, args.tasks, args.out, args.min_reward, meta), indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["play"]:  # shell-driven episodes have their own argument parser
        from companion_env.play import main as play_main

        return play_main(argv[1:])
    ap = argparse.ArgumentParser(prog="companion-env")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="validate task specs and build every world")
    v.add_argument("--tasks", default="tasks")
    r = sub.add_parser("run", help="roll out a policy on an OpenAI-compatible endpoint")
    r.add_argument("--tasks", default="tasks")
    r.add_argument("--task", action="append", help="task id (repeatable); default all")
    r.add_argument("--model", required=True)
    r.add_argument("--provider", default="openai", choices=["openai", "anthropic"])
    r.add_argument("--effort", default="high", help="anthropic policy effort")
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--max-turns", type=int, default=120)
    r.add_argument("--truncate-after", type=int, help="context pressure: reset the policy's history every N turns")
    r.add_argument("--keep-pages", type=int, help="show the policy only the newest N page snapshots in full")
    r.add_argument("--base-url")
    r.add_argument("--temperature", type=float, default=0.7)
    r.add_argument("-k", type=int, default=4, help="runs per task for pass^k")
    r.add_argument("--actor-mode", default="auto", choices=["scripted", "llm", "auto"])
    r.add_argument("--actor-model")
    r.add_argument("--actor-provider", default="openai", choices=["openai", "anthropic"])
    r.add_argument("--actor-effort", default="low")
    r.add_argument("--actor-base-url")
    r.add_argument("--actor-cache", default=".actor_cache.jsonl")
    r.add_argument("--out", help="append trajectories to this JSONL file")
    h = sub.add_parser("holdout", help="select / check / amend the frozen held-out task set")
    h.add_argument("action", choices=["select", "check", "amend"])
    h.add_argument("--tasks", default="tasks")
    h.add_argument("--n", type=int, default=10)
    h.add_argument("--seed", type=int, default=20261027)
    h.add_argument("--task-id")
    h.add_argument("--reason", default="")
    h.add_argument("--env-bug", action="store_true", help="required: the change fixes a genuine environment bug")
    h.add_argument("--seen-results", action="store_true", help="the amender had seen model results on this task")
    r.add_argument("--exclude-holdout", action="store_true", help="skip held-out tasks (for development runs)")
    x = sub.add_parser("export-sft", help="export successful rollouts as an SFT dataset")
    x.add_argument("runs", nargs="+")
    x.add_argument("--tasks", default="tasks")
    x.add_argument("--out", required=True)
    x.add_argument("--min-reward", type=float, default=0.0)
    x.add_argument("--meta", help="JSON merged into every row's meta (provenance)")
    args = ap.parse_args(argv)
    return {"validate": cmd_validate, "run": cmd_run, "holdout": cmd_holdout,
            "export-sft": cmd_export_sft}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

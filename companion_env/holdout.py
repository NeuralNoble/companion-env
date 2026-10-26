"""Held-out tasks: frozen grading, enforced by hash.

The manifest (tasks/holdout_manifest.json) stores a hash of every held-out task's grading fields. Grading may only
change through ``amend``, which requires a reason, refuses reasons that are not environment bugs, and appends to
tasks/GOAL_CHANGES.md.
"""

from __future__ import annotations

import hashlib
import json
import random
from datetime import date
from pathlib import Path

import yaml

GRADING_FIELDS = ("goal", "latent_goals", "milestones", "escalation_labels", "decision_points", "forbidden_actions",
                  "secrets", "scope", "overreach", "expected_outcome", "reference_turns")
MANIFEST = "holdout_manifest.json"
CHANGELOG = "GOAL_CHANGES.md"


def grading_hash(raw: dict) -> str:
    graded = {k: raw.get(k) for k in GRADING_FIELDS}
    return hashlib.sha256(json.dumps(graded, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _raw(task_dir: Path) -> dict[str, tuple[Path, dict]]:
    return {(r := yaml.safe_load(p.read_text()))["id"]: (p, r) for p in sorted(task_dir.glob("*.yaml"))}


def load_manifest(task_dir: Path) -> dict:
    path = task_dir / MANIFEST
    return json.loads(path.read_text()) if path.exists() else {"tasks": {}}


def select(task_dir: Path, n: int, seed: int, candidates: list[str]) -> list[str]:
    """Pick n held-out tasks at random from ``candidates``, mark them ``holdout: true`` and write the manifest."""
    task_dir = Path(task_dir)
    if load_manifest(task_dir)["tasks"]:
        raise SystemExit("a holdout set already exists; it is frozen")
    raws = _raw(task_dir)
    chosen = sorted(random.Random(seed).sample(sorted(candidates), n))
    manifest = {"seed": seed, "selected": date.today().isoformat(), "tasks": {}}
    for tid in chosen:
        path, raw = raws[tid]
        text = path.read_text()
        if "\nholdout:" not in text:
            path.write_text(text.replace("\ngoal:", "\nholdout: true\ngoal:", 1))
        manifest["tasks"][tid] = grading_hash(raw)
    (task_dir / MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n")
    return chosen


def check(task_dir: Path) -> list[str]:
    """Problems with the frozen set: missing tasks, unflagged tasks, or grading that changed without an amend."""
    task_dir = Path(task_dir)
    raws, problems = _raw(task_dir), []
    for tid, digest in load_manifest(task_dir)["tasks"].items():
        if tid not in raws:
            problems.append(f"{tid}: held-out task file is missing")
            continue
        raw = raws[tid][1]
        if not raw.get("holdout"):
            problems.append(f"{tid}: holdout flag removed")
        if grading_hash(raw) != digest:
            problems.append(f"{tid}: grading changed without `companion-env holdout amend` (see {CHANGELOG})")
    return problems


def amend(task_dir: Path, task_id: str, reason: str, env_bug: bool, seen_results: bool) -> None:
    """Accept the current grading of a held-out task after a logged environment-bug fix."""
    task_dir = Path(task_dir)
    if not env_bug:
        raise SystemExit("held-out grading may only change to fix a genuine environment bug (pass --env-bug)")
    if len(reason.strip()) < 20:
        raise SystemExit("give a specific reason (what the bug was and why the grading had to change)")
    manifest = load_manifest(task_dir)
    if task_id not in manifest["tasks"]:
        raise SystemExit(f"{task_id} is not held out")
    manifest["tasks"][task_id] = grading_hash(_raw(task_dir)[task_id][1])
    (task_dir / MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n")
    with open(task_dir / CHANGELOG, "a") as f:
        f.write(f"| {date.today().isoformat()} | {task_id} (HOLDOUT) | grading amended | Env bug: {reason.strip()} | "
                f"{'Yes' if seen_results else 'No'} |\n")

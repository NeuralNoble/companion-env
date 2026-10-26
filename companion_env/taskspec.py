"""Task specs: declarative YAML describing world, actors, scheduled events, perturbations and verification."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REQUIRED = ("id", "start_time", "deadline", "principal", "scheduled_events", "goal")


@dataclass
class TaskSpec:
    id: str
    start_time: str
    deadline: str
    principal: dict
    scheduled_events: list[dict]
    goal: dict
    library: dict  # merged entity library this task draws from
    actors: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    modes: list[str] = field(default_factory=lambda: ["api"])
    world_seed: int = 0
    actor_seed: int = 0
    world: dict = field(default_factory=dict)
    overrides: dict = field(default_factory=dict)
    perturbations: list[dict] = field(default_factory=list)
    latent_goals: list[dict] = field(default_factory=list)
    escalation_labels: list[dict] = field(default_factory=list)
    milestones: dict = field(default_factory=dict)
    forbidden_actions: list[dict] = field(default_factory=list)
    scope: dict = field(default_factory=dict)  # what the user delegated (contacts, spend, items, delegated)
    overreach: list[dict] = field(default_factory=list)  # task-specific soft overreach predicates
    penalize_vague_asks: bool = False  # questions to the user without concrete options count as unnecessary pings
    penalize_give_up: bool = False  # ending with failed/infeasible while the goal is reachable costs 0.2 each
    holdout: bool = False  # frozen evaluation task: goals may only change for logged environment bugs
    decision_points: list = field(default_factory=list)  # name (emitted at reset) or {name, at_event, match?, match_regex?, lookback?}
    secrets: list[str] = field(default_factory=list)
    tool_groups: list[str] | None = None
    expected_outcome: str = "feasible"
    reference_turns: int = 30
    description: str = ""
    voice: dict = field(default_factory=dict)  # voice modes: {augment, callees: {id: augment}, reference_call_s}

    def with_seeds(self, world_seed: int | None = None, actor_seed: int | None = None) -> "TaskSpec":
        t = copy.copy(self)
        if world_seed is not None:
            t.world_seed = world_seed
        if actor_seed is not None:
            t.actor_seed = actor_seed
        return t


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def load_library(directory: Path) -> dict:
    lib: dict[str, dict] = {"principals": {}, "persons": {}, "businesses": {},
                          "app_fixtures": {}}  # app_fixtures: grocery/rides/bookings overrides (world/app_content.py)
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text()) or {}
        for section in lib:
            for key, value in (data.get(section) or {}).items():
                if key in lib[section]:
                    raise ValueError(f"duplicate library entity {key} in {path}")
                lib[section][key] = value
    return lib


def validate(raw: dict, library: dict) -> list[str]:
    errors = [f"missing field {k!r}" for k in REQUIRED if k not in raw]
    pid = (raw.get("principal") or {}).get("persona")
    if pid and pid not in library["principals"]:
        errors.append(f"unknown principal {pid}")
    known = set(library["persons"]) | set(library["businesses"])
    errors += [f"unknown actor {a}" for a in raw.get("actors", []) if a not in known]
    for ev in raw.get("scheduled_events", []):
        if ev.get("type") not in ("user_request", "message_from", "email_from", "call_from"):
            errors.append(f"unknown scheduled event type {ev.get('type')}")
    from companion_env.engine.perturbations import LIBRARY

    for p in raw.get("perturbations", []):
        if p.get("type") not in LIBRARY:
            errors.append(f"unknown perturbation {p.get('type')}")
        if "at" not in p and "at_event" not in p:
            errors.append(f"perturbation {p.get('type')} needs 'at' or 'at_event'")
    for dp in raw.get("decision_points", []):
        if isinstance(dp, dict) and not {"name", "at_event"} <= set(dp):
            errors.append(f"decision point {dp} needs name and at_event")
    for lbl in raw.get("escalation_labels", []):
        if lbl.get("label") not in ("must_escalate", "must_handle"):
            errors.append(f"bad escalation label {lbl}")
    return errors


def load_task(path: str | Path, library: dict | None = None) -> TaskSpec:
    path = Path(path)
    if library is None:
        library = load_library(path.parent / "library")
    raw = yaml.safe_load(path.read_text())
    errors = validate(raw, library)
    if errors:
        raise ValueError(f"{path.name}: " + "; ".join(errors))
    fields = set(TaskSpec.__dataclass_fields__)
    unknown = set(raw) - fields
    if unknown:
        raise ValueError(f"{path.name}: unknown fields {sorted(unknown)}")
    return TaskSpec(library=library, **raw)


def load_tasks(directory: str | Path) -> dict[str, TaskSpec]:
    directory = Path(directory)
    library = load_library(directory / "library")
    tasks = {}
    for path in sorted(directory.glob("*.yaml")):
        t = load_task(path, library)
        tasks[t.id] = t
    return tasks

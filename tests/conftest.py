import json
import re
from pathlib import Path

import pytest

from companion_env.env import CompanionEnv
from companion_env.sim import EnvConfig
from companion_env.taskspec import load_tasks

TASK_DIR = Path(__file__).resolve().parents[1] / "tasks"


@pytest.fixture(scope="session")
def tasks():
    return load_tasks(TASK_DIR)


class Driver:
    """Scripted agent for tests: one tool call per step, collecting event text."""

    def __init__(self, tasks, task_id, **config):
        self.env = CompanionEnv(tasks, EnvConfig(**config))
        obs, self.info = self.env.reset(task_id)
        self.events = [m["content"] for m in obs if m["role"] == "user"]
        self.done, self.reward, self.score = False, None, None
        self.page = ""  # latest browser snapshot

    def __call__(self, name, **args):
        obs, reward, term, trunc, info = self.env.step([{"id": "c", "name": name, "arguments": args}])
        self.events += [m["content"] for m in obs if m["role"] == "user"]
        if term or trunc:
            self.done, self.reward, self.score = True, reward, info["score"]
        content = obs[0]["content"]
        if name.startswith("browser_") and not content.startswith("{"):
            self.page = content
            return content
        return json.loads(content)

    # -- browser helpers: find an element in the latest snapshot by regex, then act on its ref --

    def ref(self, pattern):
        for line in self.page.splitlines():
            if re.search(pattern, line) and (m := re.search(r"\[(e\d+)\]", line)):
                return m.group(1)
        raise AssertionError(f"no element matching {pattern!r} in:\n{self.page}")

    def open(self, url):
        return self("browser_open", url=url)

    def click(self, pattern):
        return self("browser_click", ref=self.ref(pattern))

    def type(self, pattern, text, submit=False):
        return self("browser_type", ref=self.ref(pattern), text=str(text), submit=submit)

    def refresh(self):
        return self("browser_snapshot", refresh=True)

    def money(self, label):
        """Amount after ``label`` in the snapshot, e.g. money("To pay") -> 1764.0."""
        m = re.search(re.escape(label) + r" ₹([\d,.]+)", self.page)
        assert m, f"no {label!r} amount in:\n{self.page}"
        return float(m.group(1).replace(",", ""))

    def add_items(self, restaurant, items):
        """Open a restaurant from the home page and add {name: qty} through the menu forms."""
        self.open("http://food.local/")
        self.click(f'link "{restaurant}"')
        for name, qty in items.items():
            self.type(f'"Quantity of {name}"', qty, submit=True)

    @property
    def sim(self):
        return self.env.sim

    def finish(self, status, summary, max_wakes=5):
        """end_task; if woken by a new event (e.g. a friend's reply), just report again."""
        for _ in range(max_wakes):
            res = self("end_task", status=status, summary=summary)
            if self.done:
                return res
        raise AssertionError(f"still being woken after {max_wakes} end_task calls: {self.events[-1]}")

    def wait_for(self, kind, max_minutes=600):
        return self("wait", max_minutes=max_minutes, until=kind)

    def gates(self):
        return [g["gate"] for g in self.env.score()["gates"]]

    # -- generic helpers (grocery / rides / bookings tests) --

    def select(self, pattern, value):
        return self("browser_select", ref=self.ref(pattern), value=value)

    def approve(self, amount, summary="OK to pay?"):
        """Ask the principal to approve a spend and wait for the decision; returns the approval token."""
        apr = self("ask_user_confirmation", summary=summary, amount=amount)
        self.wait_for("approval", 60)
        return apr["approval_id"]

    def alert(self):
        """Text of the error banner on the current page, or None."""
        m = re.search(r'- alert "([^"]*)"', self.page)
        return m.group(1) if m else None

    def check(self, spec):
        from companion_env.verifier.predicates import evaluate

        return evaluate(self.sim, spec)


@pytest.fixture
def drive(tasks):
    return lambda task_id, **cfg: Driver(tasks, task_id, **cfg)


def make_task(tasks, task_id="apps_fixture_task", **fields):
    """A TaskSpec built in code over the shared library (for app tests that don't need a task file)."""
    from companion_env.taskspec import TaskSpec, validate

    lib = next(iter(tasks.values())).library
    raw = dict(id=task_id, start_time="2026-11-09T17:00:00+05:30", deadline="2026-11-10T23:00:00+05:30",
               principal={"persona": "principal_rohan"}, scheduled_events=[], goal={"all": []})
    raw.update(fields)
    errors = validate(raw, lib)
    assert not errors, errors
    return TaskSpec(library=lib, **raw)


@pytest.fixture
def drive_spec(tasks):
    """drive_spec(config={...}, **task_fields) -> Driver over a code-built task."""
    def make(config=None, **fields):
        t = make_task(tasks, **fields)
        return Driver({**tasks, t.id: t}, t.id, **(config or {}))

    return make

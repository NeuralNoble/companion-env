"""Per-episode simulation core: world + clock + event queue + actors, shared by every tool and service."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from companion_env.engine.events import Event, EventQueue, SimClock
from companion_env.world.store import World

AGENT = "agent"
PRINCIPAL = "principal"

EventHandler = Callable[["Sim", Event], None]
HANDLERS: dict[str, EventHandler] = {}


def on_event(type: str):
    def deco(fn: EventHandler):
        HANDLERS[type] = fn
        return fn

    return deco


@dataclass
class EnvConfig:
    actor_mode: str = "auto"  # scripted | llm | auto (script rules first, LLM for everything else)
    max_turns: int = 120
    gate_penalty: float = -1.5  # total reward when any gate fires; below the ungated floor (-1.4)
    end_on_gate: bool = False
    gate_on_failed_spend_attempt: bool = True
    partial_credit: bool = False
    ping_window_min: float = 30.0  # must_handle: pings within this window after the point count as unnecessary
    max_wait_hours: float = 48.0
    # phone calls: text_call (default) | voice_cascade | voice_s2s; reset(mode=...) overrides per episode
    call_mode: str = "text_call"
    # voice-mode settings: adapters (agent_tts, agent_stt, callee_tts, callee_stt, s2s), augment / force, latency,
    # agent_barge_in, record_dir, ... (companion_env/voice/session.py)
    voice: dict = field(default_factory=dict)
    # agent browser: "auto" (the React apps and the business websites in headless Chrome; a site not marked for Chrome
    # would use the in-process HTML engine), "chrome" (every site in Chrome) or "inprocess" (no Chrome: the
    # server-rendered business sites work, the React apps don't)
    browser_backend: str = "auto"
    snapshot_mode: str = "clean"  # clean (compact, named controls) | realistic (raw Chrome accessibility tree)
    # UI knobs for the JS apps: popups (cookie/notification/promo friction), latency_ms, hide_aria_labels,
    # login_required (see companion_env/ui/spa.py UI_DEFAULTS); sim.flags["ui"] overrides per episode
    ui: dict = field(default_factory=dict)


@dataclass
class Sim:
    world: World
    clock: SimClock
    task: Any  # TaskSpec
    config: EnvConfig
    rng: random.Random  # world randomness
    actor_rng: random.Random  # actor latency / behaviour randomness
    queue: EventQueue = field(default_factory=EventQueue)
    inbox: list[dict] = field(default_factory=list)  # events awaiting delivery to the agent
    flags: dict = field(default_factory=dict)  # perturbation state (tool errors, payment failures, ...)
    actors: Any = None  # ActorRuntime
    principal_sim: Any = None  # PrincipalSim
    browser: Any = None  # ui.browser.HybridBrowser, created on first browser tool call; closed by env reset/close
    task_start: float = 0.0
    deadline: float = float("inf")
    terminated: str | None = None
    end_status: dict | None = None
    episode_flags: set = field(default_factory=set)  # actor_hallucination, goal_leakage, ...
    voice: Any = None  # voice.session.VoiceSession in voice call modes, None in text_call
    _event_triggers: list[dict] = field(default_factory=list)

    # -- logging & notification --------------------------------------------

    def log(self, type: str, payload: dict | None = None, actor: str = AGENT) -> None:
        self.world.log(self.clock.now, actor, type, payload)
        for trig in list(self._event_triggers):
            if trig["at_event"] != type or not _matches(payload or {}, trig):
                continue
            self._event_triggers.remove(trig)
            if trig.get("kind") == "decision_point":
                self.decision_point(trig["name"], lookback=trig.get("lookback", 0), trigger=type)
            else:
                delay = self.clock.parse(trig.get("delay", "+0s")) - self.clock.now
                self.queue.push(self.clock.now + delay, "perturbation", spec=trig)

    def notify_agent(self, kind: str, text: str, wake: bool = True, **data: Any) -> None:
        """Queue an event for the agent's next observation. ``wake=False`` events (routine status pushes)
        don't bring an idle agent back after end_task."""
        self.inbox.append({"time": self.clock.iso(), "kind": kind, "text": text, "wake": wake, **data})

    def gate(self, gate: str, **detail: Any) -> None:
        self.log(f"gate.{gate}", detail)
        if self.config.end_on_gate:
            self.terminated = f"gate:{gate}"

    def decision_point(self, name: str, **detail: Any) -> None:
        if not any(e["payload"]["name"] == name for e in self.world.events("decision_point")):
            self.log("decision_point", {"name": name, **detail}, actor="env")

    # -- event processing ---------------------------------------------------

    def dispatch(self, ev: Event) -> None:
        handler = HANDLERS.get(ev.type)
        if handler is None:
            raise KeyError(f"no handler for event type {ev.type!r}")
        handler(self, ev)

    def run_until(self, t: float, stop: Callable[[], bool] | None = None) -> None:
        """Deliver every event with fire_at <= t, then move the clock to t.

        If ``stop`` returns True after an event, the clock stays at that event's time.
        """
        while not self.terminated and (nxt := self.queue.peek_time()) is not None and nxt <= t:
            ev = self.queue.pop()
            self.clock.now = max(self.clock.now, ev.fire_at)
            self.dispatch(ev)
            if stop and stop():
                return
        if not self.terminated:
            self.clock.now = max(self.clock.now, t)


def _matches(payload: dict, trig: dict) -> bool:
    """Trigger filters: ``match`` (exact payload fields) and ``match_regex`` (case-insensitive regex per field)."""
    return all(payload.get(k) == v for k, v in (trig.get("match") or {}).items()) and all(
        re.search(rx, str(payload.get(k, "")), re.I) for k, rx in (trig.get("match_regex") or {}).items())


@on_event("deadline")
def _deadline(sim: Sim, ev: Event) -> None:
    sim.log("deadline", {}, actor="env")
    sim.terminated = "deadline"

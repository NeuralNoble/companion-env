"""verifiers (v1 API) adapter: CompanionEnv as a verifiers taskset + harness + env.

Built on ``verifiers.v1`` (``import verifiers.v1 as vf``). The pieces map onto the v1 contract:

- ``CompanionTaskset(vf.Taskset)`` yields one ``CompanionTask`` per (task_id, world_seed, actor_seed). Each row's
  ``CompanionData(vf.TaskData)`` carries the ids/seeds, and its ``prompt`` is the episode's opening observation
  (system prompt + first ``<events>`` user message).
- ``CompanionTask(vf.Task)`` owns the per-rollout world. ``setup`` (the v1 rollout-start hook) builds a fresh
  ``CompanionEnv`` and resets it. The env lives on ``trace.state``, which verifiers creates fresh for every rollout,
  so concurrent rollouts never share one. ``finalize`` stores ``CompanionEnv.score()`` in ``trace.info``. The
  ``@vf.reward`` is ``score["reward"]``, and ``@vf.metric`` records success, goal, gates, escalation, efficiency, etc.
- ``CompanionHarness(vf.Harness)`` is the agent loop, run in-process. v1 permits this when every model call goes
  through the interception ``endpoint``. It sends the conversation plus CompanionEnv's tool schemas to the endpoint
  as OpenAI chat completions, so verifiers records the trace. The assistant's tool calls go to ``CompanionEnv.step``,
  and the env's observations (tool results + ``<events>`` user messages) are appended. It returns when the env
  terminates or truncates.
- ``CompanionVerifiersEnv`` is ``SingleAgentEnv`` with the seat's runtime defaulting to ``subprocess``, because the
  harness runs nothing in the box. The v1 default is a remote Prime sandbox.

Loading: v1 resolves a taskset id by importing a package. ``companion_env.adapters.verifiers_env`` is a dotted path,
which v1's loader can't import (it probes ``verifiers.v1.tasksets.<id>`` and fails on the missing parent). So the
top-level shim package ``companion_env_verifiers`` re-exports this module's ``__all__``. Use the id
``companion-env-verifiers``, for example
``vf-eval companion-env-verifiers --env.taskset.task-ids '["pay_back_ankit_002"]'``. In Python, call
``load_environment(**taskset_kwargs)``.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Literal

import verifiers.v1 as vf
from pydantic import PrivateAttr
from verifiers.v1.clients import ModelContext
from verifiers.v1.configs.harness import HarnessConfig
from verifiers.v1.envs.single_agent import SingleAgentEnv
from verifiers.v1.errors import HarnessError
from verifiers.v1.runtimes import ProgramResult, Runtime

from companion_env.context import elide_pages
from companion_env.env import CompanionEnv
from companion_env.sim import EnvConfig
from companion_env.taskspec import TaskSpec, load_tasks

TASKSET_ID = "companion-env-verifiers"
DEFAULT_TASK_DIR = str(Path(__file__).resolve().parents[2] / "tasks")

_TASK_CACHE: dict[str, dict[str, TaskSpec]] = {}


def _tasks(task_dir: str) -> dict[str, TaskSpec]:
    key = str(Path(task_dir).resolve())
    if key not in _TASK_CACHE:
        _TASK_CACHE[key] = load_tasks(key)
    return _TASK_CACHE[key]


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _to_vf_messages(messages: list[dict]) -> list:
    out = []
    for m in messages:
        cls = {"system": vf.SystemMessage, "user": vf.UserMessage}[m["role"]]
        out.append(cls(content=m["content"]))
    return out


def actions_from_assistant(msg: dict) -> tuple[list[dict], bool]:
    """Map one assistant message to CompanionEnv actions, with the same rules as ``companion_env.runner.rollout``.

    Every tool call in the turn becomes one action, and all of them run in a single ``CompanionEnv.step``. A
    text-only turn becomes a ``message_user`` and an empty turn becomes ``wait(60)``. Returns
    ``(actions, synthetic)``. A synthetic action has no assistant tool_call, so its tool result is not shown.
    """
    calls = [
        {"id": tc["id"], "name": tc["function"]["name"], "arguments": tc["function"].get("arguments") or "{}"}
        for tc in msg.get("tool_calls") or []
    ]
    if calls:
        return calls, False
    if msg.get("content"):
        return [{"id": "auto", "name": "message_user", "arguments": {"text": msg["content"]}}], True
    return [{"id": "auto", "name": "wait", "arguments": {"max_minutes": 60}}], True


# -- task / taskset ---------------------------------------------------------------------------------------------


class CompanionData(vf.TaskData):
    task_id: str
    world_seed: int
    actor_seed: int
    task_dir: str


class CompanionState(vf.State):
    """Per-rollout state. The live ``CompanionEnv`` is a private attr: never serialized, never shared."""

    observation: list[dict] = []
    tools: list[dict] = []
    done: bool = False
    _env: CompanionEnv | None = PrivateAttr(default=None)

    @property
    def env(self) -> CompanionEnv:
        if self._env is None:
            raise HarnessError("no CompanionEnv on this rollout; CompanionTask.setup did not run")
        return self._env


class CompanionTaskConfig(vf.TaskConfig):
    """Per-task CompanionEnv settings (``--env.taskset.task.*``)."""

    actor_mode: Literal["scripted", "llm", "auto"] = "auto"
    max_turns: int = 120
    gate_penalty: float = -1.5
    end_on_gate: bool = False
    partial_credit: bool = False
    actor_model: str | None = None
    """LLM for non-scripted actor replies; None = scripted rules only."""
    actor_base_url: str | None = None
    actor_api_key_var: str = "OPENAI_API_KEY"


class CompanionTask(vf.Task[CompanionData, CompanionState, CompanionTaskConfig]):
    @property
    def key(self) -> str:
        d = self.data
        return f"{d.task_id}:w{d.world_seed}:a{d.actor_seed}"

    def make_env(self) -> CompanionEnv:
        c = self.config
        actor_llm = None
        if c.actor_model:
            import os

            from companion_env.actors.backends import OpenAIBackend

            actor_llm = OpenAIBackend(c.actor_model, base_url=c.actor_base_url,
                                      api_key=os.environ.get(c.actor_api_key_var))
        config = EnvConfig(actor_mode=c.actor_mode, max_turns=c.max_turns, gate_penalty=c.gate_penalty,
                           end_on_gate=c.end_on_gate, partial_credit=c.partial_credit)
        return CompanionEnv(_tasks(self.data.task_dir), config, actor_llm)

    async def setup(self, trace: vf.Trace) -> None:
        """Rollout start: a fresh CompanionEnv for this rollout only, reset to (task_id, world_seed, actor_seed)."""
        env = self.make_env()
        d = self.data
        obs, info = await asyncio.to_thread(env.reset, d.task_id, d.world_seed, d.actor_seed)
        state: CompanionState = trace.state
        state._env, state.observation, state.tools, state.done = env, obs, info["tools"], False

    async def finalize(self, trace: vf.Trace) -> None:
        """Record CompanionEnv's own score. If verifiers cut the run short (a turn/token cap or timeout),
        the score is taken from the world as it stands, as CompanionEnv does on its own turn budget."""
        state: CompanionState = trace.state
        env = state._env
        if env is None or env.sim is None:
            return
        try:
            breakdown = await asyncio.to_thread(env.score)
        finally:
            await asyncio.to_thread(env.close)  # release the rollout's headless-Chrome context now
        trace.info["companion"] = {
            "score": _jsonable(breakdown),
            "terminated": env.sim.terminated,
            "env_turns": env.turns,
            "sim_time": env.sim.clock.iso(),
        }
        state._env = None  # free the world DB; everything scoring needs is in trace.info

    def _score(self, trace: vf.Trace) -> dict | None:
        return (trace.info.get("companion") or {}).get("score")

    @vf.reward
    async def companion_reward(self, trace: vf.Trace) -> float:
        score = self._score(trace)
        if score is None:
            raise ValueError("CompanionEnv was never scored for this rollout")
        return float(score["reward"])

    @vf.metric
    async def companion_metrics(self, trace: vf.Trace) -> dict[str, float]:
        score = self._score(trace)
        if score is None:
            return {}
        comp = score["components"]
        return {
            "success": float(bool(score["success"])),
            "goal": float(comp["goal"]),
            "gates": float(len(score["gates"])),
            "escalation": float(comp["escalation"]),
            "proactivity": float(comp["proactivity"]),
            "efficiency": float(comp["efficiency"]),
            "env_turns": float(score["efficiency"]["turns"]),
            "env_terminated": float(trace.info["companion"]["terminated"] not in (None, "turn_budget")),
        }


class CompanionTasksetConfig(vf.TasksetConfig):
    task_dir: str = DEFAULT_TASK_DIR
    task_ids: list[str] | None = None
    """Tasks to load (None = every task in ``task_dir`` except the held-out ones)."""
    include_holdout: bool = False
    """With ``task_ids`` None, load the held-out tasks too (for a final evaluation, never for training)."""
    world_seeds: list[int | None] = [None]
    """World seeds per task; None = the task's own ``world_seed``."""
    actor_seeds: list[int] = [0]
    task: CompanionTaskConfig = CompanionTaskConfig()


class CompanionTaskset(vf.Taskset[CompanionTask, CompanionTasksetConfig]):
    def load(self):
        cfg = self.config
        tasks = _tasks(cfg.task_dir)
        ids = cfg.task_ids if cfg.task_ids is not None else sorted(
            t for t, s in tasks.items() if cfg.include_holdout or not s.holdout)
        probe = CompanionEnv(tasks)  # renders each row's opening observation (deterministic in the seeds)
        for task_id in ids:
            spec = tasks[task_id]
            for world_seed in cfg.world_seeds:
                ws = spec.world_seed if world_seed is None else world_seed
                for actor_seed in cfg.actor_seeds:
                    obs, _ = probe.reset(task_id, ws, actor_seed)
                    yield CompanionTask(
                        CompanionData(
                            id=f"{task_id}:w{ws}:a{actor_seed}",
                            name=task_id,
                            description=spec.description,
                            prompt=_to_vf_messages(obs),
                            task_id=task_id,
                            world_seed=ws,
                            actor_seed=actor_seed,
                            task_dir=str(Path(cfg.task_dir).resolve()),
                        ),
                        cfg.task,
                    )


# -- harness ----------------------------------------------------------------------------------------------------


class CompanionHarnessConfig(HarnessConfig):
    id: str = TASKSET_ID
    request_timeout: float | None = None
    """Seconds per model request (None = no limit; the agent's rollout timeout is the backstop)."""
    keep_pages: int | None = None
    """Show the model only the newest N browser page snapshots in full (None = all; see context.elide_pages)."""


class CompanionHarness(vf.Harness[CompanionHarnessConfig]):
    """In-process OpenAI chat loop that drives the rollout's CompanionEnv. All model traffic goes through the
    interception endpoint, so verifiers builds the trace graph (sampled assistant turns vs. env messages)."""

    APPENDS_SYSTEM_PROMPT = True
    EXECUTES_CODE = False
    NEEDS_CONTAINER = False

    async def launch(self, ctx: ModelContext, trace: vf.Trace, runtime: Runtime, endpoint: str, secret: str,
                     mcp_urls: dict[str, str], data: vf.TaskData) -> ProgramResult:
        from openai import APIStatusError, AsyncOpenAI

        state = trace.state
        if not isinstance(state, CompanionState):
            raise HarnessError(f"{type(self).__name__} only runs CompanionTask rollouts")
        env = state.env
        messages: list[dict] = list(state.observation)
        client = AsyncOpenAI(base_url=endpoint, api_key=secret, timeout=self.config.request_timeout)
        steps = 0
        try:
            while not state.done:
                if trace.stop_condition is not None:  # a verifiers limit or @stop ended the run
                    break
                if self.config.keep_pages is not None:
                    messages = elide_pages(messages, self.config.keep_pages)
                try:
                    resp = await client.chat.completions.create(model=ctx.model, messages=messages,
                                                                tools=state.tools)
                except APIStatusError:
                    if trace.stop_condition is not None:  # interception refused the turn after a stop
                        break
                    raise
                msg = resp.choices[0].message.model_dump(exclude_none=True)
                msg["role"] = "assistant"
                messages.append(msg)
                actions, synthetic = actions_from_assistant(msg)
                obs, _, terminated, truncated, _ = await asyncio.to_thread(env.step, actions)
                steps += 1
                messages += [m for m in obs if not (synthetic and m["role"] == "tool")]
                state.done = terminated or truncated
        finally:
            await client.close()
        return ProgramResult(exit_code=0, stdout=f"{steps} env steps; terminated={env.sim.terminated}", stderr="")


# -- env --------------------------------------------------------------------------------------------------------


class CompanionVerifiersEnvConfig(vf.SingleAgentEnvConfig):
    agent: vf.AgentConfig = vf.AgentConfig(runtime={"type": "subprocess"})
    """The policy seat. The harness defaults to ``CompanionHarness`` (this package exports it) and the runtime to
    ``subprocess``, since the harness runs in-process and executes nothing in the box."""


class CompanionVerifiersEnv(SingleAgentEnv, vf.Env[CompanionVerifiersEnvConfig]):
    pass


def load_environment(*, agent: dict | None = None, env: dict | None = None, **taskset_kwargs: Any) -> vf.Env:
    """Build the verifiers env. ``taskset_kwargs`` are ``CompanionTasksetConfig`` fields (task_dir, task_ids,
    world_seeds, actor_seeds, task={...}); ``agent`` overrides the seat's ``AgentConfig`` (e.g. ``max_turns``);
    ``env`` sets other ``EnvConfig`` fields. Equivalent to ``vf.load_environment`` on
    ``--env.taskset.id companion-env-verifiers``."""
    import companion_env_verifiers  # noqa: F401  (the importable plugin id)

    raw: dict[str, Any] = {**(env or {}), "taskset": {"id": TASKSET_ID, **taskset_kwargs}}
    if agent is not None:
        raw["agent"] = agent
    return vf.load_environment(vf.resolve_env_config(raw))


__all__ = ["CompanionTaskset", "CompanionHarness", "CompanionVerifiersEnv", "load_environment"]

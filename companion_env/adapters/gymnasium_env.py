"""Gymnasium wrapper. Observations and actions are JSON strings (chat messages / tool-call lists)."""

from __future__ import annotations

import json

import gymnasium as gym

from companion_env.env import CompanionEnv
from companion_env.sim import EnvConfig
from companion_env.taskspec import load_tasks


class CompanionGymEnv(gym.Env):
    """``reset(options={'task_id': ...})``; ``step(action)`` where action is a JSON list of
    ``{"id", "name", "arguments"}`` tool calls, or a JSON string for a plain message to the user.

    Without a ``task_id`` a task is sampled from the non-held-out ones; ``include_holdout=True`` adds the held-out
    tasks (for a final evaluation, never for training). A held-out task named in ``options`` always runs."""

    metadata = {"render_modes": []}

    def __init__(self, task_dir: str = "tasks", config: EnvConfig | None = None, actor_llm=None,
                 include_holdout: bool = False):
        self.env = CompanionEnv(load_tasks(task_dir), config, actor_llm)
        self.observation_space = gym.spaces.Text(max_length=1_000_000)
        self.action_space = gym.spaces.Text(max_length=1_000_000)
        self._task_ids = sorted(t for t, s in self.env.tasks.items() if include_holdout or not s.holdout)

    def reset(self, *, seed: int | None = None, options: dict | None = None):
        super().reset(seed=seed)
        options = options or {}
        task_id = options.get("task_id") or self._task_ids[self.np_random.integers(len(self._task_ids))]
        obs, info = self.env.reset(task_id, options.get("world_seed"), options.get("actor_seed", seed))
        return json.dumps(obs, ensure_ascii=False), info

    def step(self, action: str):
        parsed = json.loads(action)
        if isinstance(parsed, str):
            obs, reward, terminated, truncated, info = self.env.step([], text=parsed)
        else:
            obs, reward, terminated, truncated, info = self.env.step(parsed)
        return json.dumps(obs, ensure_ascii=False), reward, terminated, truncated, info

    def close(self):
        self.env.close()  # release the episode's headless-Chrome context

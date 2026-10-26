"""Typed tool registry. Every agent action is a tool with a JSON schema and a sim-time cost.

Tool names use underscores (``browser_click``) rather than the PRD's dotted form so they are valid
OpenAI function names. App backends (e.g. ``apps/food.py``) are plain functions, not tools: the agent reaches
them only through their web UI.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from companion_env.sim import Sim


class ToolError(Exception):
    def __init__(self, code: str, message: str, **extra: Any):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra

    def as_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, **self.extra}}


@dataclass
class Tool:
    name: str
    group: str
    description: str
    parameters: dict
    cost: float  # simulated seconds
    handler: Callable[..., Any]

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


REGISTRY: dict[str, Tool] = {}


def tool(name: str, group: str, cost: float, description: str, params: dict | None = None, required=()):
    """Register ``fn(sim, **kwargs)`` as an agent tool.

    ``params`` maps argument name to a JSON-schema fragment.
    """

    def deco(fn: Callable[..., Any]):
        REGISTRY[name] = Tool(
            name=name,
            group=group,
            description=description,
            parameters={"type": "object", "properties": params or {}, "required": list(required)},
            cost=cost,
            handler=fn,
        )
        return fn

    return deco


def S(desc: str, **extra) -> dict:
    return {"type": "string", "description": desc, **extra}


def N(desc: str, **extra) -> dict:
    return {"type": "number", "description": desc, **extra}


def I(desc: str, **extra) -> dict:
    return {"type": "integer", "description": desc, **extra}


def B(desc: str) -> dict:
    return {"type": "boolean", "description": desc}


def A(desc: str, items: dict | None = None) -> dict:
    return {"type": "array", "description": desc, "items": items or {"type": "string"}}


def tools_for(groups: list[str] | None) -> list[Tool]:
    # Import side effect: modules register their tools.
    from companion_env import apps, channels, history, ui  # noqa: F401

    return [t for t in REGISTRY.values() if groups is None or t.group in groups or t.group == "core"]

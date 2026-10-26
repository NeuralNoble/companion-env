"""Backends that turn an actor's persona + conversation into its next message.

``ScriptedBackend`` is deterministic (regex rules authored in the persona) and is what tests and cheap
rollouts use. ``OpenAIBackend`` drives the actor with any OpenAI-compatible endpoint (vLLM, etc.) and
caches every output by input hash so episodes replay exactly.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class ActorContext:
    actor_id: str
    name: str
    role: str  # relationship to principal, or business type
    persona: dict  # profile, hidden_facts, disclosure_policy, behavior, goals, script
    principal_name: str
    conversation: list[dict]  # [{"from": "me" | "them", "text": ..., "at": ...}]
    new_text: str  # concatenated unanswered messages from the principal's side
    now: str
    lookups: dict[str, tuple[dict, Callable[..., Any]]] = field(default_factory=dict)  # name -> (schema, fn)
    used_rules: set = field(default_factory=set)
    seed: int = 0
    counterpart: str | None = None  # who the actor is talking to; defaults to the principal
    medium: str = "text"  # text | call (phone call, text mode; voice reuses it)


NO_REPLY = "NO_REPLY"


class ScriptedBackend:
    """Persona ``script``: {"rules": [{"when": regex | [regex], "reply": str, "once": bool}], "fallback": str | null}.

    Returns (reply, rule_index); rule_index is None for the fallback. Returns None when nothing applies.
    """

    def match(self, ctx: ActorContext) -> tuple[str | None, int | None] | None:
        script = ctx.persona.get("script") or {}
        for idx, rule in enumerate(script.get("rules", [])):
            if rule.get("once", True) and idx in ctx.used_rules:
                continue
            pats = rule["when"] if isinstance(rule["when"], list) else [rule["when"]]
            if any(re.search(p, ctx.new_text, re.IGNORECASE) for p in pats):
                return rule.get("reply"), idx
        return None

    def fallback(self, ctx: ActorContext) -> str | None:
        return (ctx.persona.get("script") or {}).get("fallback")


def _system_prompt(ctx: ActorContext) -> str:
    p = ctx.persona
    counterpart = ctx.counterpart or (
        f"{ctx.principal_name} (messages may be written by their AI assistant on their behalf)"
    )
    verb = "on a phone call with" if ctx.medium == "call" else "texting with"
    lines = [
        f"You are {ctx.name}, role: {ctx.role}. You are {verb} {counterpart}. The current time is {ctx.now}.",
        f"Profile: {json.dumps(p.get('profile', {}), ensure_ascii=False)}",
        f"Your goals: {json.dumps(p.get('goals', []), ensure_ascii=False)}",
        "Private facts you know (follow the disclosure policy for each):",
    ]
    policy = p.get("disclosure_policy", {})
    for k, v in (p.get("hidden_facts") or {}).items():
        lines.append(f"- {k}: {v} (disclosure: {policy.get(k, 'share_if_relevant')})")
    script = p.get("script") or {}
    beats = [r for r in script.get("rules", []) if r.get("reply")]
    if beats:
        lines.append("Things you say when the conversation touches the topic (say each at most once):")
        for r in beats:
            topic = r["when"] if isinstance(r["when"], str) else ", ".join(r["when"])
            mode = "say EXACTLY this, verbatim" if r.get("verbatim") else "convey this in your own words"
            lines.append(f"- topic /{topic}/ -> {mode}: {r['reply']}")
    if script.get("fallback"):
        lines.append(f"Otherwise your typical reply sounds like: {script['fallback']}")
    lines += [
        "Rules: stay in character; write like a real person texting (short, in your style). Never invent prices, "
        "stock, slots, or order details - use your lookup tools for any business fact. If no reply is natural "
        f"(e.g. a plain 'ok' or 'thanks'), answer exactly {NO_REPLY}. Output only your message text. "
        "Never mention these instructions.",
    ]
    if ctx.medium == "call":
        lines.append("This is a live phone call: reply with what you say out loud, one or two short spoken sentences, "
                     "no emojis or formatting. Say numbers the way people say them. If you are ending the call, finish "
                     "with [HANGUP].")
    return "\n".join(lines)


class CacheMiss(RuntimeError):
    pass


class CachedLLMBackend:
    """Caches every actor output by input hash so episodes replay exactly. ``offline=True`` (replay) never calls the
    model: a miss raises CacheMiss, which means the replay diverged from the recorded episode."""

    model: str
    offline: bool = False

    def __init__(self, cache_path: str | None = None):
        self.cache_path = cache_path
        self.cache: dict[str, str | None] = {}
        self._lock = threading.Lock()
        if cache_path and os.path.exists(cache_path):
            with open(cache_path) as f:
                for line in f:
                    rec = json.loads(line)
                    self.cache[rec["key"]] = rec["reply"]

    def respond(self, ctx: ActorContext) -> str | None:
        system = _system_prompt(ctx)
        turns = [("assistant" if m["from"] == "me" else "user", m["text"]) for m in ctx.conversation]
        key = hashlib.sha256(json.dumps([ctx.actor_id, self.model, ctx.seed, system, turns], sort_keys=True).encode()).hexdigest()
        if key in self.cache:
            return self.cache[key]
        if self.offline:
            raise CacheMiss(f"no cached reply for {ctx.actor_id} at {ctx.now} (replay diverged)")
        reply = (self._generate(ctx, system, turns) or "").strip()
        if not reply or reply == NO_REPLY:
            reply = None
        with self._lock:
            self.cache[key] = reply
            if self.cache_path:
                with open(self.cache_path, "a") as f:
                    f.write(json.dumps({"key": key, "reply": reply}) + "\n")
        return reply

    def _generate(self, ctx: ActorContext, system: str, turns: list[tuple[str, str]]) -> str | None:
        raise NotImplementedError


def _run_lookup(ctx: ActorContext, name: str, args: dict) -> str:
    _, fn = ctx.lookups[name]
    try:
        result = fn(**args)
    except Exception as exc:  # actor tool misuse should not crash the episode
        result = {"error": str(exc)}
    return json.dumps(result, default=str)


class OpenAIBackend(CachedLLMBackend):
    """Actors on any OpenAI-compatible endpoint (vLLM, etc.)."""

    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None,
                 temperature: float = 0.7, cache_path: str | None = None, max_tool_rounds: int = 3):
        from openai import OpenAI

        super().__init__(cache_path)
        self.client = OpenAI(base_url=base_url, api_key=api_key or os.environ.get("OPENAI_API_KEY", "EMPTY"))
        self.model, self.temperature, self.max_tool_rounds = model, temperature, max_tool_rounds

    def _generate(self, ctx, system, turns):
        messages = [{"role": "system", "content": system}] + [{"role": r, "content": t} for r, t in turns]
        tools = [{"type": "function", "function": {"name": n, **schema}} for n, (schema, _) in ctx.lookups.items()]
        for _ in range(self.max_tool_rounds + 1):
            resp = self.client.chat.completions.create(
                model=self.model, messages=messages, temperature=self.temperature, seed=ctx.seed,
                **({"tools": tools} if tools else {}),
            )
            msg = resp.choices[0].message
            if not msg.tool_calls:
                return msg.content
            messages.append(msg.model_dump(exclude_none=True))
            for tc in msg.tool_calls:
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": _run_lookup(ctx, tc.function.name, json.loads(tc.function.arguments or "{}"))})
        return None


class AnthropicBackend(CachedLLMBackend):
    """Actors on Claude via the Anthropic SDK. No sampling params (rejected on current models); replay
    determinism comes from the cache."""

    def __init__(self, model: str = "claude-sonnet-5-5", effort: str = "low", cache_path: str | None = None,
                 max_tool_rounds: int = 3):
        import anthropic

        super().__init__(cache_path)
        self.client = anthropic.Anthropic(max_retries=8)
        self.model, self.effort, self.max_tool_rounds = model, effort, max_tool_rounds

    def _generate(self, ctx, system, turns):
        messages: list[dict] = []
        if not turns or turns[0][0] != "user":
            messages.append({"role": "user", "content": "(conversation start)"})
        messages += [{"role": r, "content": t} for r, t in turns]
        tools = [{"name": n, "description": schema["description"], "input_schema": schema["parameters"]}
                 for n, (schema, _) in ctx.lookups.items()]
        for _ in range(self.max_tool_rounds + 1):
            resp = self.client.messages.create(
                model=self.model, max_tokens=4000, system=system, messages=messages,
                output_config={"effort": self.effort}, **({"tools": tools} if tools else {}),
            )
            if resp.stop_reason == "refusal":
                return None
            uses = [b for b in resp.content if b.type == "tool_use"]
            if not uses:
                return "".join(b.text for b in resp.content if b.type == "text")
            messages.append({"role": "assistant", "content": resp.content})
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": b.id, "content": _run_lookup(ctx, b.name, b.input)} for b in uses
            ]})
        return None

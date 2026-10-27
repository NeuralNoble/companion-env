"""HTTP env server: many concurrent episodes behind reset / step / state / score (stdlib only).

    python -m companion_env.server --tasks tasks --port 8100 [--actor-model ... --actor-provider anthropic]

POST /reset   {task_id, world_seed?, actor_seed?, mode?}        -> {episode_id, observation, info}
POST /step    {episode_id, actions: [{id, name, arguments}], text?} -> {observation, reward, terminated, truncated, info}
GET  /state?episode_id=...                                       -> {sim_time, terminated, turns, event_log}
GET  /score?episode_id=...                                       -> full score breakdown
     (with --grader-key, /state and /score need the header X-Grader-Key, so the policy can't read grading;
      /step then also drops the score breakdown from info and returns only the reward)
POST /close   {episode_id}                                       -> frees the episode
GET  /tasks                                                      -> task ids (held-out tasks flagged)
GET  /health
Each episode owns its own CompanionEnv and lock, so requests for different episodes run in parallel.
"""

from __future__ import annotations

import argparse
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from companion_env.env import CompanionEnv
from companion_env.sim import EnvConfig
from companion_env.taskspec import TaskSpec, load_tasks


class EpisodeStore:
    def __init__(self, tasks: dict[str, TaskSpec], config: EnvConfig | None = None, actor_llm=None,
                 max_episodes: int = 1024):
        self.tasks, self.config, self.actor_llm, self.max_episodes = tasks, config or EnvConfig(), actor_llm, max_episodes
        self.episodes: dict[str, tuple[CompanionEnv, threading.Lock]] = {}
        self._lock = threading.Lock()

    def reset(self, task_id: str, world_seed=None, actor_seed=None, mode="api") -> dict:
        if task_id not in self.tasks:
            raise KeyError(f"unknown task {task_id!r}")
        with self._lock:
            if len(self.episodes) >= self.max_episodes:
                raise OverflowError(f"episode limit {self.max_episodes} reached; close finished episodes")
            eid = uuid.uuid4().hex[:12]
            env = CompanionEnv(self.tasks, self.config, self.actor_llm)
            self.episodes[eid] = (env, threading.Lock())
        env, lock = self.episodes[eid]
        with lock:
            obs, info = env.reset(task_id, world_seed, actor_seed, mode)
        return {"episode_id": eid, "observation": obs, "info": info}

    def get(self, eid: str) -> tuple[CompanionEnv, threading.Lock]:
        if eid not in self.episodes:
            raise KeyError(f"unknown episode {eid!r}")
        return self.episodes[eid]

    def step(self, eid: str, actions: list[dict], text: str | None = None) -> dict:
        env, lock = self.get(eid)
        with lock:
            obs, reward, term, trunc, info = env.step(actions, text=text)
        return {"observation": obs, "reward": reward, "terminated": term, "truncated": trunc, "info": info}

    def state(self, eid: str) -> dict:
        env, lock = self.get(eid)
        with lock:
            return env.state()

    def score(self, eid: str) -> dict:
        env, lock = self.get(eid)
        with lock:
            return env.score()

    def close(self, eid: str) -> dict:
        with self._lock:
            entry = self.episodes.pop(eid, None)
        if entry is not None:
            env, lock = entry
            with lock:
                env.close()  # release its headless-Chrome context now
        return {"closed": eid}


def make_handler(store: EpisodeStore, grader_key: str | None = None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def _send(self, status: int, payload) -> None:
            body = json.dumps(payload, ensure_ascii=False, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _dispatch(self, fn) -> None:
            try:
                self._send(200, fn())
            except KeyError as exc:
                self._send(404, {"error": str(exc).strip("'\"")})
            except OverflowError as exc:
                self._send(429, {"error": str(exc)})
            except (ValueError, TypeError, RuntimeError, NotImplementedError) as exc:
                self._send(400, {"error": str(exc)})

        def do_GET(self) -> None:
            url = urlparse(self.path)
            eid = (parse_qs(url.query).get("episode_id") or [""])[0]
            if grader_key and url.path in ("/state", "/score") and self.headers.get("X-Grader-Key") != grader_key:
                return self._send(403, {"error": "grading endpoints are closed to the policy"})
            routes = {
                "/health": lambda: {"ok": True, "episodes": len(store.episodes)},
                "/tasks": lambda: {"tasks": [{"id": t.id, "holdout": t.holdout} for t in store.tasks.values()]},
                "/state": lambda: store.state(eid),
                "/score": lambda: store.score(eid),
            }
            if url.path not in routes:
                return self._send(404, {"error": f"no route {url.path}"})
            self._dispatch(routes[url.path])

        def do_POST(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"error": "body is not valid JSON"})
            routes = {
                "/reset": lambda: store.reset(body["task_id"], body.get("world_seed"), body.get("actor_seed"),
                                              body.get("mode", "api")),
                "/step": lambda: _policy_view(store.step(body["episode_id"], body.get("actions") or [], body.get("text"))),
                "/close": lambda: store.close(body["episode_id"]),
            }
            if self.path not in routes:
                return self._send(404, {"error": f"no route {self.path}"})
            self._dispatch(routes[self.path])

    def _policy_view(res: dict) -> dict:
        if grader_key:
            res["info"].pop("score", None)
        return res

    return Handler


def serve(store: EpisodeStore, host: str = "127.0.0.1", port: int = 8100,
          grader_key: str | None = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(store, grader_key))
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="CompanionEnv HTTP server")
    ap.add_argument("--tasks", default="tasks")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--actor-mode", default="auto", choices=["scripted", "llm", "auto"])
    ap.add_argument("--actor-provider", default="openai", choices=["openai", "anthropic"])
    ap.add_argument("--actor-model")
    ap.add_argument("--actor-base-url")
    ap.add_argument("--actor-cache", default=".actor_cache.jsonl")
    ap.add_argument("--max-episodes", type=int, default=1024)
    ap.add_argument("--grader-key", help="require this X-Grader-Key header on /state and /score")
    args = ap.parse_args(argv)
    from companion_env.cli import _actor_llm

    store = EpisodeStore(load_tasks(args.tasks), EnvConfig(actor_mode=args.actor_mode), _actor_llm(args),
                         args.max_episodes)
    server = serve(store, args.host, args.port, args.grader_key)
    print(f"companion-env server on http://{args.host}:{args.port} ({len(store.tasks)} tasks)")
    server.serve_forever()


if __name__ == "__main__":
    main()

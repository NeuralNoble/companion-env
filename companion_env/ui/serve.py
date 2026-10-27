"""Serve the food app (zomito), the grocery app (blinkly), the rides/bookings apps and every business website of a
freshly reset episode to a real browser (debugging / play).

    python -m companion_env.ui.serve --task dinner_group_veg_001 [--port 8000] [--advance 5]

The food app is on --port; each business site, then grocery.local, rides.local and bookings.local, gets the next
port up (printed at start). Each page load advances sim time by ``--advance`` seconds (API calls don't); events
meant for the agent are printed to the console. The JS apps also expose ``/__state`` (graded world state as JSON)
here, for debugging graders - never in the agent's browser.
"""

from __future__ import annotations

import argparse
import threading
from http import HTTPStatus
from wsgiref.simple_server import make_server

from companion_env.env import CompanionEnv
from companion_env.sim import Sim
from companion_env.taskspec import load_tasks
from companion_env.ui.app import FoodApp
from companion_env.ui.http import parse_body
from companion_env.ui.sites import business_sites


def make_wsgi(sim: Sim, advance: float = 5.0, handle=None):
    handle = handle or FoodApp(sim, debug=True).handle

    def wsgi(environ, start_response):
        method = environ["REQUEST_METHOD"]
        target = environ.get("PATH_INFO", "/") + (f"?{q}" if (q := environ.get("QUERY_STRING")) else "")
        form = None
        if method == "POST":
            size = int(environ.get("CONTENT_LENGTH") or 0)
            form = parse_body(environ["wsgi.input"].read(size), environ.get("CONTENT_TYPE")) or {}
        resp = handle(method, target, form)
        page_load = method == "GET" and not target.startswith(("/api/", "/static/", "/img/", "/fonts/", "/favicon"))
        if advance and (page_load or method != "GET"):
            sim.clock.advance(advance)
            sim.run_until(sim.clock.now)
        for ev in sim.inbox:
            print(f"[{ev['time']}] {ev['text']}", flush=True)
        sim.inbox.clear()
        if resp.location:
            start_response("303 See Other", [("Location", resp.location), ("Content-Length", "0")])
            return [b""]
        body = resp.bytes()
        start_response(f"{resp.status} {HTTPStatus(resp.status).phrase}",
                       [("Content-Type", resp.content_type), ("Content-Length", str(len(body))),
                        *[(k, v) for k, v in (resp.headers or {}).items()]])
        return [body]

    return wsgi


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--task", required=True)
    ap.add_argument("--tasks", default="tasks")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--advance", type=float, default=5.0, help="sim seconds per request")
    args = ap.parse_args(argv)
    env = CompanionEnv(load_tasks(args.tasks))
    env.reset(args.task)
    print(f"{args.task} at sim time {env.sim.clock.iso()}", flush=True)
    print(f"  food.local -> http://{args.host}:{args.port}/", flush=True)
    servers = [make_server(args.host, args.port, make_wsgi(env.sim, args.advance))]
    for i, (host, handle) in enumerate(sorted(business_sites(env.sim).items()), start=1):
        servers.append(make_server(args.host, args.port + i, make_wsgi(env.sim, args.advance, handle)))
        print(f"  {host} -> http://{args.host}:{args.port + i}/", flush=True)
    from companion_env.ui.apps_registry import app_sites

    base = args.port + len(servers)
    for i, (host, handle) in enumerate(app_sites(env.sim, debug=True).items()):
        servers.append(make_server(args.host, base + i, make_wsgi(env.sim, args.advance, handle)))
        print(f"  {host} -> http://{args.host}:{base + i}/", flush=True)
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    with servers[0]:
        servers[0].serve_forever()


if __name__ == "__main__":
    main()

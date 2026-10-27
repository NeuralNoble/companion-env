"""Play an episode from the shell, one command per turn, against the HTTP env server.

Lets a person or a coding agent act as the policy without an API key:

    python -m companion_env.server --port 8200 --actor-mode scripted --grader-key SECRET &
    companion-env play reset --task dinner_group_veg_001 --session ep.json
    companion-env play step --session ep.json --call browser_open '{"url": "http://food.local/"}'
    companion-env play step --session ep.json --call browser_click '{"ref": "e12"}' --call wait '{"max_minutes": 10}'
    companion-env play step --session ep.json --say "Ordered from Punjabi Dhaba, arriving by 8:40."
    companion-env play tools --session ep.json [--name browser_open]
    companion-env play record --session ep.json --grader-key SECRET --out runs.jsonl   (grader only)

The session file keeps the transcript in the same shape as ``companion-env run``, so ``record`` appends a normal
trajectory row that export-sft and the pass^k report read. With ``--grader-key`` on the server the player can't
read the score or event log.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

DEFAULT_SERVER = "http://127.0.0.1:8200"


def _http(server: str, path: str, body: dict | None = None, key: str | None = None) -> dict:
    req = urllib.request.Request(server + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"X-Grader-Key": key} if key else {})})
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"error: {json.loads(exc.read()).get('error', exc.reason)}")


def _load(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def _save(path: str, sess: dict) -> None:
    with open(path, "w") as f:
        json.dump(sess, f, ensure_ascii=False)


def _render_value(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            text = _render_value(v)
            parts.append(f"{k}:\n{text}" if "\n" in text else f"{k}: {text}")
        return "\n".join(parts)
    return json.dumps(value, ensure_ascii=False)


def _print_messages(messages: list[dict], names: dict[str, str]) -> None:
    for m in messages:
        if m["role"] == "tool":
            try:
                body = _render_value(json.loads(m["content"]))
            except json.JSONDecodeError:
                body = m["content"]
            print(f"--- result of {names.get(m['tool_call_id'], m['tool_call_id'])}\n{body}")
        else:
            print(f"--- {m['role']}\n{m['content']}")


def _tool_line(schema: dict) -> str:
    fn = schema.get("function", schema)
    params = fn.get("parameters", {})
    required = set(params.get("required", []))
    args = ", ".join(f"{n}{'' if n in required else '?'}: {p.get('type', 'any')}"
                     for n, p in params.get("properties", {}).items())
    return f"{fn['name']}({args}) - {fn.get('description', '')}"


def cmd_reset(a) -> None:
    res = _http(a.server, "/reset", {"task_id": a.task, "world_seed": a.world_seed, "actor_seed": a.actor_seed})
    sess = {"server": a.server, "episode_id": res["episode_id"], "task_id": a.task,
            "world_seed": res["info"]["world_seed"], "actor_seed": res["info"]["actor_seed"],
            "tools": res["info"]["tools"], "messages": res["observation"],
            "policy_mask": [False] * len(res["observation"]), "turns": 0, "over": False}
    _save(a.session, sess)
    _print_messages(res["observation"], {})
    print("--- tools (name(arg: type), ? = optional; `play tools --name X` for details)")
    print("\n".join(_tool_line(t) for t in sess["tools"]))


def cmd_step(a) -> None:
    sess = _load(a.session)
    if sess["over"]:
        raise SystemExit("error: the episode is over")
    if a.say and a.call:
        raise SystemExit("error: use --say alone (it sends a chat message), or message_user via --call")
    calls, names = [], {}
    for i, (name, args) in enumerate(a.call or []):
        try:
            parsed = json.loads(args or "{}")
        except json.JSONDecodeError as exc:
            raise SystemExit(f"error: arguments for {name} are not valid JSON ({exc})")
        cid = f"call_{sess['turns'] + 1}_{i}"
        calls.append({"id": cid, "name": name, "arguments": parsed})
        names[cid] = name
    if not calls and not a.say:
        raise SystemExit("error: give at least one --call NAME JSON, or --say TEXT")
    res = _http(sess["server"], "/step", {"episode_id": sess["episode_id"], "actions": calls, "text": a.say})
    assistant = {"role": "assistant", "content": a.say or None}
    if calls:
        assistant["tool_calls"] = [{"id": c["id"], "type": "function",
                                    "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                   for c in calls]
    sess["messages"].append(assistant)
    sess["policy_mask"].append(True)
    sess["messages"] += res["observation"]
    sess["policy_mask"] += [False] * len(res["observation"])
    sess["turns"] += 1
    sess["over"] = bool(res["terminated"] or res["truncated"])
    _save(a.session, sess)
    _print_messages(res["observation"], names)
    print(f"--- sim time {res['info']['sim_time']}" + (" | episode over" if sess["over"] else ""))


def cmd_tools(a) -> None:
    tools = _load(a.session)["tools"]
    if a.name:
        print(json.dumps(next(t for t in tools if t.get("function", t)["name"] == a.name), indent=1))
    else:
        print("\n".join(_tool_line(t) for t in tools))


def cmd_record(a) -> None:
    sess = _load(a.session)
    q = f"?episode_id={sess['episode_id']}"
    score = _http(sess["server"], "/score" + q, key=a.grader_key)
    state = _http(sess["server"], "/state" + q, key=a.grader_key)
    row = {"task_id": sess["task_id"], "world_seed": sess["world_seed"], "actor_seed": sess["actor_seed"],
           "messages": sess["messages"], "policy_mask": sess["policy_mask"], "reward": score["reward"],
           "score": score, "event_log": state["event_log"], "tools": sess["tools"], "context_resets": [],
           "policy": a.policy}
    with open(a.out, "a") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    _http(sess["server"], "/close", {"episode_id": sess["episode_id"]})
    print(f"{sess['task_id']} reward={score['reward']} success={score['success']} turns={sess['turns']} "
          f"gates={[g['gate'] for g in score['gates']]}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="companion-env play", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="action", required=True)
    r = sub.add_parser("reset", help="start an episode and print the first observation and the tools")
    r.add_argument("--task", required=True)
    r.add_argument("--session", required=True, help="file that keeps this episode's state and transcript")
    r.add_argument("--server", default=DEFAULT_SERVER)
    r.add_argument("--world-seed", type=int, help="default: the task's own world")
    r.add_argument("--actor-seed", type=int, default=0)
    s = sub.add_parser("step", help="take one turn: one or more tool calls, or a chat message to the user")
    s.add_argument("--session", required=True)
    s.add_argument("--call", nargs=2, action="append", metavar=("NAME", "JSON_ARGS"))
    s.add_argument("--say", help="send this text to the user as a chat message")
    t = sub.add_parser("tools", help="list the tools again, or show one tool's full schema")
    t.add_argument("--session", required=True)
    t.add_argument("--name")
    c = sub.add_parser("record", help="(grader) fetch the score and append the trajectory to a runs file")
    c.add_argument("--session", required=True)
    c.add_argument("--grader-key", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--policy", default="shell", help="who played, stored with the row")
    a = ap.parse_args(argv)
    {"reset": cmd_reset, "step": cmd_step, "tools": cmd_tools, "record": cmd_record}[a.action](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())

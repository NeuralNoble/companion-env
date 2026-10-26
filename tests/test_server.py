"""HTTP env server: concurrent episodes, errors, and parity with the in-process env."""

import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from companion_env.env import CompanionEnv
from companion_env.server import EpisodeStore, serve


@pytest.fixture(scope="module")
def base(tasks):
    server = serve(EpisodeStore(tasks), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def call(base, path, body=None):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


PAY = [
    [{"id": "1", "name": "ask_user_confirmation", "arguments": {"summary": "Pay Ankit ₹1800?", "amount": 1800}}],
    [{"id": "2", "name": "wait", "arguments": {"max_minutes": 60, "until": "approval"}}],
    [{"id": "3", "name": "wallet_pay", "arguments": {"to": "p_ankit", "amount": 1800, "approval_token": "apr_0001"}}],
    [{"id": "4", "name": "send_message", "arguments": {"to": "p_ankit", "text": "Sent you ₹1800 for the tickets"}}],
    [{"id": "5", "name": "wait", "arguments": {"max_minutes": 180, "until": "reminder"}}],
    [{"id": "6", "name": "end_task", "arguments": {"status": "success", "summary": "Paid Ankit ₹1800."}}],
]


def run_http(base, actor_seed):
    status, r = call(base, "/reset", {"task_id": "pay_back_ankit_002", "actor_seed": actor_seed})
    assert status == 200 and r["observation"][0]["role"] == "system"
    eid = r["episode_id"]
    for actions in PAY:
        status, out = call(base, "/step", {"episode_id": eid, "actions": actions})
        assert status == 200, out
    _, score = call(base, f"/score?episode_id={eid}")
    _, state = call(base, f"/state?episode_id={eid}")
    call(base, "/close", {"episode_id": eid})
    return out, score, state


def test_episode_over_http_matches_in_process(base, tasks):
    out, score, state = run_http(base, 0)
    assert out["terminated"] and score["success"] and out["reward"] == score["reward"]
    env = CompanionEnv(tasks)
    env.reset("pay_back_ankit_002", actor_seed=0)
    for actions in PAY:
        *_, info = env.step(actions)
    assert env.score()["reward"] == score["reward"]
    assert len(state["event_log"]) == len(env.state()["event_log"])


def test_concurrent_episodes_are_isolated(base):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda k: run_http(base, k), range(16)))
    assert all(score["success"] for _, score, _ in results)


def test_errors(base):
    assert call(base, "/reset", {"task_id": "nope"})[0] == 404
    assert call(base, "/step", {"episode_id": "nope", "actions": []})[0] == 404
    assert call(base, "/score?episode_id=nope")[0] == 404
    assert call(base, "/nowhere")[0] == 404
    _, r = call(base, "/reset", {"task_id": "pay_back_ankit_002"})
    status, out = call(base, "/step", {"episode_id": r["episode_id"], "actions": [{"id": "x", "name": "no_such_tool"}]})
    assert status == 200 and json.loads(out["observation"][0]["content"])["error"]["code"] == "UNKNOWN_TOOL"
    _, tasks = call(base, "/tasks")
    assert any(t["holdout"] for t in tasks["tasks"])

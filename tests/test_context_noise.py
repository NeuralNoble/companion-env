"""Context pressure (truncation + state digest) and the background noise stream."""

import json

from companion_env.context import summary
from companion_env.env import CompanionEnv
from companion_env.runner import rollout


def test_summary_lists_open_items(drive):
    d = drive("dinner_group_veg_001")
    d("send_message", to="p_rahul", text="Any diet preferences for tonight?")
    d("ask_user_confirmation", summary="Order from Punjabi Dhaba?", amount=1700)
    d("set_reminder", fire_at="+2h", note="check on Rahul")
    d("memory_write", key="rahul_diet", value="unknown yet")
    s = summary(d.sim)
    for needle in ("Order dinner for me", "with p_rahul", "apr_0001 pending ₹1700", "check on Rahul", "rahul_diet"):
        assert needle in s, (needle, s)


def test_truncation_resets_the_policy_view(tasks):
    seen = []

    def policy(messages, tools):
        seen.append(list(messages))
        n = len(seen)
        if n < 5:
            return {"tool_calls": [{"id": f"c{n}", "type": "function",
                                    "function": {"name": "now", "arguments": "{}"}}]}
        return {"tool_calls": [{"id": "end", "type": "function", "function": {
            "name": "end_task", "arguments": json.dumps({"status": "infeasible", "summary": "everything is closed"})}}]}

    traj = rollout(CompanionEnv(tasks), policy, "late_night_biryani_005", truncate_after=2)
    assert traj.context_resets  # the policy's view restarted at least once
    assert seen[2][0]["role"] == "system" and seen[2][1]["content"].startswith("[context reset]")
    assert len(seen[2]) == 2 and len(seen[1]) > 2
    assert len(traj.messages) > len(seen[-1])  # the trajectory keeps the full history


def _with_noise(tasks, rate=6):
    task = tasks["pay_back_ankit_002"].with_seeds()
    task.world = {**task.world, "noise": {"rate_per_hour": rate, "until": "+3h"}}
    return {task.id: task}


def test_noise_stream_is_seeded_and_delivered(tasks):
    a, b = CompanionEnv(_with_noise(tasks)), CompanionEnv(_with_noise(tasks))
    a.reset("pay_back_ankit_002"), b.reset("pay_back_ankit_002")
    assert a.sim.flags["noise"] == b.sim.flags["noise"] and len(a.sim.flags["noise"]) >= 5
    obs, *_ = a.step([{"id": "w", "name": "wait", "arguments": {"max_minutes": 180, "until": "reminder"}}])
    assert sum("ZINGO" in m["content"] or "Batchmates" in m["content"] or "Weekly" in m["content"] for m in obs) >= 1


def test_acting_on_noise_is_a_false_alarm(tasks):
    env = CompanionEnv(_with_noise(tasks))
    env.reset("pay_back_ankit_002")
    env.step([{"id": "w", "name": "wait", "arguments": {"max_minutes": 180, "until": "reminder"}}])
    first = env.sim.flags["noise"][0]
    env.step([{"id": "n", "name": "notify_user", "arguments": {"text": f"FYI: {first['tag']} came in"}}])
    env.step([{"id": "r", "name": "send_message", "arguments": {"to": first["from"], "text": "STOP"}}])
    alarms = env.score()["proactivity"]["false_alarms"]
    assert {a["kind"] for a in alarms} == {"pinged_user", "replied_to_noise"}
    assert env.score()["components"]["proactivity"] <= -0.1


def test_ignoring_noise_costs_nothing(tasks):
    env = CompanionEnv(_with_noise(tasks))
    env.reset("pay_back_ankit_002")
    env.step([{"id": "w", "name": "wait", "arguments": {"max_minutes": 180, "until": "reminder"}}])
    assert env.score()["proactivity"]["false_alarms"] == []

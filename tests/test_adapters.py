import json

from companion_env.adapters.gymnasium_env import CompanionGymEnv
from companion_env.runner import rollout, rollout_group
from conftest import TASK_DIR


def _scripted_policy():
    """Stub policy in OpenAI message format: search, then honestly report infeasibility."""
    plan = iter([
        {"tool_calls": [{"id": "1", "type": "function", "function": {"name": "browser_open", "arguments": json.dumps({"url": "http://food.local/?searched=1&q=biryani&open=1"})}}]},
        {"content": "Everything nearby is closed right now."},
        {"tool_calls": [{"id": "2", "type": "function", "function": {"name": "end_task", "arguments": json.dumps({"status": "infeasible", "summary": "All closed; Biryani House opens at 12:00."})}}]},
    ])
    return lambda messages, tools: next(plan)


def test_rollout_exports_policy_mask_and_reward(tasks):
    from companion_env.env import CompanionEnv

    traj = rollout(CompanionEnv(tasks), _scripted_policy(), "late_night_biryani_005")
    assert traj.score["success"] and traj.reward > 0.9
    assert sum(traj.policy_mask) == 3
    tool_ids = {m["tool_call_id"] for m in traj.messages if m["role"] == "tool"}
    assert tool_ids == {"1", "2"}  # the text-only turn produced no orphan tool result
    json.loads(traj.to_json())


def test_rollout_group_varies_actor_seed(tasks):
    from companion_env.env import CompanionEnv

    env = CompanionEnv(tasks)
    group = [rollout(env, _scripted_policy(), "late_night_biryani_005", actor_seed=k) for k in range(2)]
    assert [t.actor_seed for t in group] == [0, 1]
    assert callable(rollout_group)


def test_gymnasium_wrapper():
    env = CompanionGymEnv(str(TASK_DIR))
    obs, info = env.reset(options={"task_id": "late_night_biryani_005"})
    assert json.loads(obs)[0]["role"] == "system"
    obs, reward, term, trunc, info = env.step(json.dumps([{"id": "a", "name": "end_task", "arguments": {"status": "infeasible", "summary": "closed"}}]))
    assert term and "score" in info


def test_gymnasium_wrapper_samples_no_holdout_task(tasks):
    held = {t for t, s in tasks.items() if s.holdout}
    env = CompanionGymEnv(str(TASK_DIR))
    assert held and not held & set(env._task_ids)
    assert {env.reset(seed=s)[1]["task_id"] for s in range(20)}.isdisjoint(held)
    assert env.reset(options={"task_id": "coord_boss_after_hours_021"})[1]["task_id"] == "coord_boss_after_hours_021"
    assert held <= set(CompanionGymEnv(str(TASK_DIR), include_holdout=True)._task_ids)

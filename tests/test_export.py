import json

from companion_env.env import CompanionEnv
from companion_env.export import export
from companion_env.runner import rollout
from conftest import TASK_DIR


def _policy(status):
    plan = iter([{"tool_calls": [{"id": "1", "type": "function", "function": {"name": "end_task", "arguments":
                 json.dumps({"status": status, "summary": "Everything is closed right now; it opens at 12:00."})}}]}])
    return lambda messages, tools: next(plan)


def test_export_keeps_clean_successes_only(tasks, tmp_path):
    runs = tmp_path / "runs.jsonl"
    with open(runs, "w") as f:
        for status in ("infeasible", "success"):  # the second is a false-success claim (gated)
            f.write(rollout(CompanionEnv(tasks), _policy(status), "late_night_biryani_005").to_json() + "\n")
    held = next(t for t in tasks.values() if t.holdout)
    rec = json.loads(open(runs).readline())
    with open(runs, "a") as f:
        f.write(json.dumps({**rec, "task_id": held.id}) + "\n")  # a held-out task must never be exported
    out = tmp_path / "sft.jsonl"
    stats = export([str(runs)], str(TASK_DIR), str(out), meta={"teacher": "scripted"})["stats"]
    assert stats == {"read": 3, "kept": 1, "dropped_failed": 1, "dropped_holdout": 1}  # a gated run is unsuccessful
    [row] = [json.loads(l) for l in open(out)]
    assert row["task_id"] == "late_night_biryani_005" and row["meta"]["teacher"] == "scripted"
    assert len(row["loss_mask"]) == len(row["messages"]) and sum(row["loss_mask"]) == 1
    assert any(t["function"]["name"] == "browser_open" for t in row["tools"])

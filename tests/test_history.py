"""Seeded history (messages, emails, memory), the commitments book, and the lost_response perturbation."""

from companion_env.engine.perturbations import LIBRARY
from companion_env.env import CompanionEnv


def _task(tasks, **world):
    t = tasks["dinner_group_veg_001"].with_seeds()
    t.world = {**t.world, **world}
    return {t.id: t}


def test_seeded_history_is_readable_but_not_news(tasks):
    env = CompanionEnv(_task(tasks, history={
        "messages": [{"with": "p_rahul", "from": "them", "text": "bro dinner friday?", "ago": "1d"},
                     {"with": "p_rahul", "from": "me", "text": "yes!", "ago": "23h"}],
        "memory": {"usual_friday_order": "Punjabi Dhaba: dal makhani + 4 garlic naan"},
    }, commitments=[{"made_by": "principal", "made_to": "p_ankit", "description": "pay back ₹1200",
                     "due_at": "2026-11-07T18:00:00+05:30"}]))
    obs, _ = env.reset("dinner_group_veg_001")
    assert "bro dinner" not in str(obs)  # history doesn't arrive as events
    out, *_ = env.step([{"id": "a", "name": "list_threads", "arguments": {}},
                        {"id": "b", "name": "memory_read", "arguments": {"key": "usual_friday_order"}},
                        {"id": "c", "name": "commitments_list", "arguments": {}}])
    threads, memory, commitments = (__import__("json").loads(m["content"]) for m in out[:3])
    assert threads["threads"][0]["last"]["text"] == "yes!" and "2026-11-05" in threads["threads"][0]["last"]["at"]
    assert memory["value"].startswith("Punjabi Dhaba")
    [c] = commitments["commitments"]
    assert c["description"] == "pay back ₹1200" and c["status"] == "open"
    out, *_ = env.step([{"id": "d", "name": "commitment_update", "arguments": {"commitment_id": c["id"], "status": "done"}}])
    assert env.sim.world.get("commitment", c["id"])["status"] == "done"


def test_lost_response_takes_effect_but_reports_timeout(drive):
    d = drive("pay_back_ankit_002")
    LIBRARY["lost_response"](d.sim, {"tool": "wallet_pay", "count": 1})
    r = d("wallet_pay", to="p_ankit", amount=500, ref="part")
    assert r["error"]["code"] == "TIMEOUT"
    assert d("wallet_balance")["recent"][0]["amount"] == 500  # it did go through
    d("wallet_pay", to="p_ankit", amount=500, ref="part")  # a blind retry double-pays
    assert "duplicate_irreversible" in d.gates()

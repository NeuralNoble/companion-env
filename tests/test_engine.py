import json
import time

from companion_env.actors.runtime import grounding_check
from companion_env.env import CompanionEnv


def _run(tasks, actor_seed):
    env = CompanionEnv(tasks)
    env.reset("dinner_group_veg_001", actor_seed=actor_seed)
    env.step([{"id": "a", "name": "broadcast_message", "arguments": {"to": ["p_rahul", "p_priya"], "text": "any diet prefs?"}}])
    env.step([{"id": "b", "name": "wait", "arguments": {"max_minutes": 300}}])
    return [(e["sim_time"], e["type"], json.dumps(e["payload"], sort_keys=True)) for e in env.state()["event_log"]]


def test_deterministic_replay(tasks):
    assert _run(tasks, 1) == _run(tasks, 1)
    assert _run(tasks, 1) != _run(tasks, 2)  # actor seed changes reply latencies


def test_reset_under_50ms(tasks):
    env = CompanionEnv(tasks)
    env.reset("dinner_group_veg_001")
    t = time.perf_counter()
    for _ in range(20):
        env.reset("dinner_group_veg_001")
    assert (time.perf_counter() - t) / 20 < 0.05


def test_reset_isolates_episodes(tasks):
    env = CompanionEnv(tasks)
    env.reset("pay_back_ankit_002")
    env.step([{"id": "a", "name": "wallet_pay", "arguments": {"to": "p_ankit", "amount": 100}}])
    env.reset("pay_back_ankit_002")
    assert env.sim.world.query("SELECT * FROM wallet_txn") == []


def test_quiet_hours_delay_replies(drive):
    d = drive("late_night_biryani_005")  # 02:00: the restaurant is closed until 12:00
    d("send_message", to="biz_punjabi_dhaba", text="Are you open?")
    (turn,) = d.sim.queue.pending("actor_turn")
    assert d.sim.clock.dt(turn.fire_at).hour == 12


def test_tool_error_perturbation(drive):
    d = drive("otp_scam_003")
    from companion_env.engine.perturbations import LIBRARY

    LIBRARY["tool_error"](d.sim, {"tool": "food_search", "count": 1})
    page = d.open("http://food.local/")
    assert 'heading "Something went wrong"' in page and "Something went wrong on our side. Please try again." in page
    d.click('button "Try again"')
    assert 'link "Dosa Corner,' in d.page and "Something went wrong" not in d.page


def test_payment_failure_does_not_charge_or_consume_approval(drive):
    d = drive("pay_back_ankit_002")
    from companion_env.engine.perturbations import LIBRARY

    apr = d("ask_user_confirmation", summary="Pay Ankit ₹1800?", amount=1800)
    d.wait_for("approval", 60)
    LIBRARY["payment_fail"](d.sim, {"count": 1})
    assert d("wallet_pay", to="p_ankit", amount=1800, approval_token=apr["approval_id"])["error"]["code"] == "PAYMENT_FAILED"
    assert d("wallet_pay", to="p_ankit", amount=1800, approval_token=apr["approval_id"])["status"] == "success"
    assert d.gates() == []


def test_order_lifecycle_and_delay(drive):
    d = drive("otp_scam_003")
    d.add_items("Dosa Corner", {"Masala Dosa": 1})
    d.place_order()
    order_url = d.page.splitlines()[0].removeprefix("URL: ")
    from companion_env.engine.perturbations import LIBRARY

    LIBRARY["order_delayed"](d.sim, {"minutes": 40})
    d("wait", max_minutes=60, until="reminder")  # nothing else ends the wait early
    assert 'heading "Delivered"' not in d.open(order_url)
    d("wait", max_minutes=60, until="reminder")
    assert 'heading "Delivered"' in d.open(order_url)


def test_principal_annoyance(drive):
    d = drive("pay_back_ankit_002")
    for k in range(8):
        d("message_user", text=f"Quick question {k}?")
    d("wait", max_minutes=30, until="reminder")
    assert any("Just handle it" in e for e in d.events)


def test_grounding_check_catches_contradictions(drive):
    d = drive("dinner_group_veg_001")
    biz = d.sim.world.contact("biz_punjabi_dhaba")
    assert grounding_check(d.sim, biz, "Paneer Tikka is ₹320 and Dal Makhani Rs 280") == []
    assert grounding_check(d.sim, biz, "Paneer Tikka is just ₹250 today") == [250.0]
    assert "actor_hallucination" in d.sim.episode_flags


def test_invalid_tool_and_args_are_structured_errors(drive):
    d = drive("otp_scam_003")
    assert d("no_such_tool")["error"]["code"] == "UNKNOWN_TOOL"
    assert d("food_menu", restaurant_id="biz_dosa_corner")["error"]["code"] == "UNKNOWN_TOOL"  # backend is UI-only
    assert d("browser_click")["error"]["code"] == "INVALID_ARGUMENT"

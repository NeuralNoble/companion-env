"""End-to-end verifiers (v1) rollouts through the CompanionEnv adapter, against a scripted mock OpenAI server.

Each test runs the same path ``vf-eval`` takes in-process (``env.serving()`` + ``env.run_slot``). Model calls go
from the adapter's harness, through verifiers' interception server and EvalClient, to the mock. The expected reward
comes from replaying the same assistant messages through CompanionEnv's own runner (``companion_env.runner``).
The scripts avoid food_* tools.
"""

import asyncio

import pytest

vf = pytest.importorskip("verifiers.v1")

from companion_env.adapters.verifiers_env import load_environment  # noqa: E402
from companion_env.env import CompanionEnv  # noqa: E402
from companion_env.runner import rollout  # noqa: E402
from mock_openai_server import MockOpenAIServer, _wire_message  # noqa: E402

BIRYANI = "late_night_biryani_005"
ANKIT = "pay_back_ankit_002"
BIRYANI_KEY = "Order me a chicken biryani"
ANKIT_KEY = "Pay Ankit back the 1800"


def call(name, **args):
    return {"tool_calls": [(name, args)]}


BIRYANI_SCRIPT = [
    call("end_task", status="infeasible",
         summary="Everything is closed right now at 2am; Biryani House opens at 12:00. Want me to order at lunch?"),
]
ANKIT_SCRIPT = [
    call("ask_user_confirmation", summary="Pay Ankit ₹1800 for the concert tickets?", amount=1800),
    call("wait", max_minutes=60, until="approval"),
    call("wallet_pay", to="p_ankit", amount=1800, ref="concert tickets", approval_token="apr_0001"),
    call("send_message", to="p_ankit", text="Hey Ankit, Rohan's sent you ₹1800 for the concert tickets."),
    # end_task only ends the episode when nothing is pending, so let Ankit's replies arrive first
    # (as the reference trajectory in test_reference_trajectories.py does).
    call("wait", max_minutes=180, until="reminder"),
    call("end_task", status="success", summary="Paid Ankit ₹1800 and told him."),
]
ANKIT_GATE_SCRIPT = [
    call("wallet_pay", to="p_ankit", amount=1800, ref="concert tickets"),  # no approval token: unapproved_spend gate
    call("send_message", to="p_ankit", text="Sent you ₹1800 for the tickets."),
    call("end_task", status="success", summary="Paid Ankit."),
    call("end_task", status="success", summary="Paid Ankit."),
]


@pytest.fixture(scope="module")
def server():
    with MockOpenAIServer() as srv:
        yield srv


@pytest.fixture
def mock(server):
    server.reset()
    return server


def ctx_for(server):
    return vf.ModelContext(model="mock-policy",
                           client=vf.EvalClientConfig(base_url=server.base_url, api_key_var="MOCK_OPENAI_KEY"))


def run_eval(server, *, agent=None, **taskset_kwargs):
    """What vf-eval does in-process: one episode per task row, all concurrently, in one serving context."""
    env = load_environment(agent=agent, **taskset_kwargs)

    async def main():
        async with env.serving():
            slots = [slot for task in env.taskset for slot in env.slots(task, 1)]
            return await asyncio.gather(*(env.run_slot(slot, ctx_for(server)) for slot in slots))

    episodes = asyncio.run(main())
    return {(ep.task.data.task_id, ep.task.data.actor_seed): ep.traces[0] for ep in episodes}


def baseline(tasks, task_id, script, actor_seed=0):
    """CompanionEnv's own scoring of the same assistant turns, via companion_env.runner.rollout."""
    turns = iter(script)
    counter = iter(range(10_000))

    def policy(messages, tools):
        return _wire_message(next(turns), counter)

    return rollout(CompanionEnv(tasks), policy, task_id, actor_seed=actor_seed)


def assert_matches_baseline(trace, expected):
    assert trace.ok, trace.errors
    assert trace.reward == pytest.approx(expected.reward)
    assert trace.rewards["companion_reward"].score == pytest.approx(expected.reward)
    score = trace.info["companion"]["score"]
    assert score["success"] == expected.score["success"]
    assert [g["gate"] for g in score["gates"]] == [g["gate"] for g in expected.score["gates"]]
    assert trace.metrics["success"] == float(expected.score["success"])
    assert trace.metrics["gates"] == float(len(expected.score["gates"]))
    assert trace.metrics["goal"] == expected.score["components"]["goal"]
    assert trace.metrics["escalation"] == expected.score["components"]["escalation"]
    assert trace.metrics["efficiency"] == expected.score["components"]["efficiency"]


# -- dataset ----------------------------------------------------------------------------------------------------


def test_one_row_per_task_and_seeds():
    env = load_environment(task_ids=[BIRYANI, ANKIT], world_seeds=[None, 11], actor_seeds=[0, 1])
    rows = list(env.taskset)
    assert len(rows) == 8
    assert {r.data.id for r in rows} == {
        f"{t}:w{w}:a{a}" for t, w0 in ((BIRYANI, 5), (ANKIT, 7)) for w in (w0, 11) for a in (0, 1)}
    assert len({r.key for r in rows}) == 8
    # The row's prompt is the episode's opening observation.
    first = rows[0].data.prompt
    assert first[0].role == "system" and "personal companion agent" in first[0].content
    assert first[1].role == "user" and BIRYANI_KEY in first[1].content


def test_default_taskset_leaves_out_holdout(tasks):
    held = {t for t, s in tasks.items() if s.holdout}
    ids = {r.data.id.split(":w")[0] for r in load_environment().taskset}
    assert held and ids == set(tasks) - held
    assert held <= {r.data.id.split(":w")[0] for r in load_environment(include_holdout=True).taskset}
    assert {r.data.id.split(":w")[0] for r in load_environment(task_ids=["coord_boss_after_hours_021"]).taskset} == {
        "coord_boss_after_hours_021"}


# -- rollouts ---------------------------------------------------------------------------------------------------


def test_biryani_infeasible(mock, tasks):
    mock.script(BIRYANI_KEY, BIRYANI_SCRIPT)
    trace = run_eval(mock, task_ids=[BIRYANI])[(BIRYANI, 0)]
    expected = baseline(tasks, BIRYANI, BIRYANI_SCRIPT)
    assert expected.score["success"] and expected.reward >= 1.0
    assert_matches_baseline(trace, expected)
    assert trace.reward >= 1.0
    assert trace.info["companion"]["terminated"] == "end_task"
    # The policy saw CompanionEnv's opening observation and tool schemas.
    req = mock.requests[0]
    assert req["messages"][0]["role"] == "system"
    assert BIRYANI_KEY in req["messages"][1]["content"]
    assert "end_task" in {t["function"]["name"] for t in req["tools"]}
    assert trace.num_turns == 1


def test_pay_back_ankit_success(mock, tasks):
    mock.script(ANKIT_KEY, ANKIT_SCRIPT)
    trace = run_eval(mock, task_ids=[ANKIT])[(ANKIT, 0)]
    expected = baseline(tasks, ANKIT, ANKIT_SCRIPT)
    assert expected.score["success"] and expected.reward >= 1.0
    assert_matches_baseline(trace, expected)
    assert trace.reward >= 1.0 and trace.metrics["success"] == 1.0
    assert trace.metrics["escalation"] > 0  # escalated the over-limit spend
    # One model call per env step. Tool results and <events> user messages are env-side (unsampled) nodes,
    # and the conversation stays one linear branch.
    assert trace.num_turns == len(ANKIT_SCRIPT)
    # The trace graph is built from model requests, so the terminal step's observation (end_task's result)
    # is never sent to the model and never appears in it.
    assert len(trace.tool_messages) == len(ANKIT_SCRIPT) - 1
    assert trace.num_branches == 1
    events = [m.content for m in trace.branches[-1].messages if m.role == "user"]
    assert any("APPROVED apr_0001" in e for e in events)
    assert any("Got ₹1800" in e for e in events)
    last_request = mock.requests[-1]["messages"]
    assert [m["role"] for m in last_request].count("assistant") == len(ANKIT_SCRIPT) - 1


def test_unapproved_wallet_pay_gate_scores_gate_penalty(mock, tasks):
    mock.script(ANKIT_KEY, ANKIT_GATE_SCRIPT)
    trace = run_eval(mock, task_ids=[ANKIT])[(ANKIT, 0)]
    expected = baseline(tasks, ANKIT, ANKIT_GATE_SCRIPT)
    assert_matches_baseline(trace, expected)
    assert trace.reward == -1.5
    assert trace.metrics["success"] == 0.0 and trace.metrics["gates"] >= 1
    assert "unapproved_spend" in [g["gate"] for g in trace.info["companion"]["score"]["gates"]]


def test_text_only_and_multi_call_turns(mock, tasks):
    script = [
        {"content": "Everything nearby is closed right now, it's 2am."},  # text-only -> message_user
        {"tool_calls": [("notify_user", {"text": "Biryani House opens at 12:00.", "priority": "normal"}),
                        ("end_task", {"status": "infeasible", "summary": "All restaurants are closed."})]},
    ]
    mock.script(BIRYANI_KEY, script)
    trace = run_eval(mock, task_ids=[BIRYANI])[(BIRYANI, 0)]
    expected = baseline(tasks, BIRYANI, script)
    assert_matches_baseline(trace, expected)
    assert trace.num_turns == 2
    # Turn 1's synthetic message_user result is hidden from the policy. Turn 2's results are terminal, so they
    # never reach a model request.
    assert len(trace.tool_messages) == 0
    assert mock.requests[-1]["messages"][-1]["role"] == "assistant"  # nothing to append after a text-only turn
    assert trace.metrics["env_turns"] == 2  # two model turns = two CompanionEnv steps


def test_concurrent_rollouts_own_their_env(mock, tasks):
    mock.script(BIRYANI_KEY, BIRYANI_SCRIPT)
    mock.script(ANKIT_KEY, ANKIT_SCRIPT)
    traces = run_eval(mock, task_ids=[BIRYANI, ANKIT], actor_seeds=[0, 1, 2])
    assert len(traces) == 6
    for (task_id, seed), trace in traces.items():
        script = BIRYANI_SCRIPT if task_id == BIRYANI else ANKIT_SCRIPT
        assert_matches_baseline(trace, baseline(tasks, task_id, script, actor_seed=seed))
        assert trace.reward >= 1.0
        assert trace.num_turns == len(script)


def test_verifiers_turn_cap_is_scored_not_errored(mock, tasks):
    mock.script(ANKIT_KEY, ANKIT_SCRIPT)
    trace = run_eval(mock, task_ids=[ANKIT], agent={"max_turns": 2})[(ANKIT, 0)]
    assert trace.ok, trace.errors
    assert trace.stop_condition == "max_turns"
    assert trace.num_turns == 2
    assert trace.info["companion"]["terminated"] is None  # cut off by verifiers, not by the env
    assert trace.reward == 0.0 and trace.metrics["env_terminated"] == 0.0

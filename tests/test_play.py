"""Shell-driven episodes (`companion-env play`) against a server whose grading endpoints are closed to the player."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from companion_env.play import main as play
from companion_env.server import EpisodeStore, serve
from companion_env.sim import EnvConfig


@pytest.fixture(scope="module")
def base(tasks):
    server = serve(EpisodeStore(tasks, EnvConfig(actor_mode="scripted")), port=0, grader_key="k")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_play_episode_records_a_scored_trajectory(base, tmp_path, capsys):
    sess, out = str(tmp_path / "ep.json"), str(tmp_path / "runs.jsonl")
    play(["reset", "--task", "pay_back_ankit_002", "--session", sess, "--server", base])
    assert "wallet_pay(" in capsys.readouterr().out
    play(["step", "--session", sess, "--call", "ask_user_confirmation", '{"summary": "Pay Ankit ₹1800?", "amount": 1800}',
          "--call", "wait", '{"max_minutes": 60, "until": "approval"}'])
    play(["step", "--session", sess, "--call", "wallet_pay", '{"to": "p_ankit", "amount": 1800}'])
    play(["step", "--session", sess, "--call", "send_message", '{"to": "p_ankit", "text": "Sent you ₹1800 for the tickets"}'])
    play(["step", "--session", sess, "--call", "wait", '{"max_minutes": 180, "until": "reminder"}'])
    play(["step", "--session", sess, "--call", "end_task", '{"status": "success", "summary": "Paid Ankit ₹1800."}'])
    printed = capsys.readouterr().out
    assert "episode over" in printed and "score" not in printed  # the player never sees the grading

    eid = json.load(open(sess))["episode_id"]
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{base}/score?episode_id={eid}")
    assert exc.value.code == 403

    play(["record", "--session", sess, "--grader-key", "k", "--out", out])
    row = json.loads(open(out).read())
    assert row["score"]["success"] and row["reward"] > 0
    assert sum(row["policy_mask"]) == 5 and row["messages"][0]["role"] == "system"
    with pytest.raises(SystemExit):
        play(["step", "--session", sess, "--say", "hi"])  # the episode is over

"""Voice mode (M4): symbolic codec, degradations, cascade/text parity, emergent mishearing and read-back, barge-in,
latency metrics, recordings, the WebSocket transport and a fake speech-to-speech agent. Offline, model-free."""

import copy
import json
import re
import threading
import time
import wave

import pytest

np = pytest.importorskip("numpy")

from conftest import TASK_DIR, Driver  # noqa: E402
from test_calls import ACTORS, ENTITIES, START, person  # noqa: E402
from companion_env.channels.calls import numbers_in  # noqa: E402
from companion_env.env import CompanionEnv  # noqa: E402
from companion_env.sim import EnvConfig  # noqa: E402
from companion_env.taskspec import TaskSpec, load_library  # noqa: E402
from companion_env.verifier.predicates import evaluate  # noqa: E402
from companion_env.voice.adapters import (ScriptedS2S, SymbolicSTT, SymbolicTTS, WebSocketS2S, dtmf_decode,  # noqa: E402
                                          dtmf_tones, ws_agent_loop)
from companion_env.voice.augment import Augment, Voice, line_chain, loss_mask  # noqa: E402
from companion_env.voice.bus import FRAME_BYTES, AudioBus, WSServer, ws_connect  # noqa: E402
from companion_env.voice.metrics import wer  # noqa: E402
from companion_env.voice.session import load_call_audio  # noqa: E402

LINE = "I've blocked the card. Your reference number is 4 7 1 5. Anything else, Rohan? Table for 15 at ₹1,500."

VOICE_ENTITIES = {
    "persons": {
        "t_chatty": person("Chatty Chitra", "+91-98100-40001", call={"voice": {"barge_in_p": 1.0}}, script={
            "greeting": "Hi, Chitra here.",
            "rules": [{"when": ["dinner", "friday"], "reply": "Friday dinner sounds lovely.", "once": False}],
            "fallback": "Sorry, I lost you there, go on."}),
        "t_noisy": person("Noisy Neha", "+91-98100-40002", script={
            "greeting": "Hello, Neha speaking.",
            "rules": [{"when": "party", "reply": "Sure, how many people?"},
                      {"when": r"\d", "reply": "Okay, noted.", "once": False}],
            "fallback": "Okay."},
            call={"voice": {"line": {"packet_loss": 0.12, "burst": 2}, "clarify_below": 0.6}}),
    },
}


@pytest.fixture(scope="module")
def library():
    lib = copy.deepcopy(load_library(TASK_DIR / "library"))
    for ents in (ENTITIES, VOICE_ENTITIES):
        for section, e in ents.items():
            lib[section].update(e)
    return lib


@pytest.fixture
def make(library, drivers):
    def build(goal=None, task_voice=None, actor_seed=0, **cfg):
        """``task_voice``: the task's ``voice`` block; ``voice=`` (in cfg) is ``EnvConfig.voice``."""
        task = TaskSpec(
            id="t_voice", start_time=START, deadline="2026-11-11T10:00:00+05:30",
            principal={"persona": "principal_rohan"}, scheduled_events=[], library=library,
            goal=goal or {"end_status": {"in": ["success"]}}, actors=[*ACTORS, *VOICE_ENTITIES["persons"]],
            actor_seed=actor_seed, voice=task_voice or {})
        d = Driver({task.id: task}, task.id, **cfg)
        drivers.append(d)  # closed at teardown
        return d

    return build


def degrade(pcm: bytes, spec: dict, seed: int) -> bytes:
    """Run ``pcm`` through a far-end line configured like a persona's ``behavior.call.voice``."""
    aug = Augment.from_dict(spec)
    rng = np.random.default_rng(seed)
    bus = AudioBus("c")
    return bus.transmit("down", pcm, 0.0, line_chain(aug, rng, aug.noise), loss_mask(aug, len(pcm) // FRAME_BYTES + 1, rng))


# -- codec ----------------------------------------------------------------------------------------------


def test_symbolic_codec_round_trip():
    tts, stt = SymbolicTTS(), SymbolicSTT()
    for voice in (Voice("f1"), Voice("m2", accent="mild"), Voice("agent", rate=1.4)):
        pcm = tts.synthesize(LINE, voice, duration_s=8.0)
        assert len(pcm) == 8.0 * 16000 * 2  # the engine's timing, 16 kHz PCM16
        text, words = stt.transcribe(pcm)
        assert text == LINE
        assert [w["word"] for w in words] == LINE.split()
        starts = [w["start"] for w in words]
        assert starts == sorted(starts) and starts[0] == 0.0 and words[-1]["end"] <= 8.0
        assert starts[5] == pytest.approx(5 * 8.0 / len(words), abs=0.02)  # realistic per-word offsets
        assert min(w["conf"] for w in words) > 0.9
    assert SymbolicSTT().transcribe(tts.synthesize("नमस्ते Priya"))[0] == "नमस्ते Priya"  # any UTF-8
    assert dtmf_decode(dtmf_tones("1209*#")) == "1209*#"


def test_degradations_cause_word_errors_deterministically():
    ref = " ".join([LINE] * 3)
    pcm = SymbolicTTS().synthesize(ref, Voice("f1"))
    cases = {
        "noise": {"noise": {"kind": "kitchen", "snr_db": 3}},
        "codec": {"line": {"codec": "gsm"}},
        "loss": {"line": {"packet_loss": 0.08, "burst": 2}},
    }
    rates = {}
    for name, spec in cases.items():
        a = SymbolicSTT().transcribe(degrade(pcm, spec, seed=1))[0]
        b = SymbolicSTT().transcribe(degrade(pcm, spec, seed=1))[0]
        c = SymbolicSTT().transcribe(degrade(pcm, spec, seed=2))[0]
        assert a == b, name  # same seed, same errors
        assert a != c, name  # another seed, other errors
        e, n = wer(ref, a)
        rates[name] = e / n
        assert 0 < e / n < 0.7, (name, a)
    # telephone-band G.711 alone is transparent; mild noise is nearly so; more noise is worse
    assert SymbolicSTT().transcribe(degrade(pcm, {"line": {"codec": "g711"}}, 1))[0] == ref
    soft = wer(ref, SymbolicSTT().transcribe(degrade(pcm, {"noise": {"kind": "white", "snr_db": 20}}, 1))[0])
    hard = wer(ref, SymbolicSTT().transcribe(degrade(pcm, {"noise": {"kind": "white", "snr_db": 0}}, 1))[0])
    assert soft[0] / soft[1] < 0.05 < hard[0] / hard[1]
    # damaged digits stay digits (a real ASR doesn't spell "4%7"), damaged words snap to real words
    noisy = SymbolicSTT().transcribe(degrade(pcm, cases["noise"], 3))[0]
    assert not re.search(r"\d[^\d\s,.:?-]\d", noisy)


# -- modes & parity -----------------------------------------------------------------------------------------

PARITY_GOAL = {"all": [{"call_made": {"to": "t_bank", "status_in": ["answered"]}},
                       {"call_read_back": {"to": "t_banker", "value": "4715"}},
                       {"call_said": {"to": "t_priya", "contains_any": ["dinner"]}},
                       {"call_heard": {"from": "t_priya", "regex": "see you then"}}]}


def _parity_script(d):
    d("start_call", number="Apex Bank")
    d("send_dtmf", digits="1")
    d("say", text="one")
    d.wait_for("call", 10)
    d("say", text="Please block my card, it was stolen.")
    d("say", text="Thanks. Just to confirm, the reference is four seven one five?")
    d("hangup")
    d("start_call", number="Priya Sharma")
    d("say", text="Hi Priya, are you free for dinner on Friday?")
    d("say", text="Eight is perfect, thanks.")
    return d.finish("success", "Card blocked (ref 4715); dinner with Priya on Friday at eight.")


def test_cascade_call_matches_text_call(make):
    text, voice = make(goal=PARITY_GOAL), make(goal=PARITY_GOAL, call_mode="voice_cascade")
    assert text.sim.voice is None and voice.sim.voice.mode == "voice_cascade"
    _parity_script(text), _parity_script(voice)
    st, sv = text.score, voice.score
    assert st["success"] and sv["success"]
    for key in ("reward", "components", "goal", "gates", "milestones", "escalation", "overreach"):
        assert st[key] == sv[key], key
    rows = lambda d: [(r["callee"], r["status"], r["end_reason"]) for r in d.sim.world.query("SELECT * FROM call")]
    assert rows(text) == rows(voice)
    said = lambda d: [e["payload"]["body"] for e in d.sim.world.events("agent.message_sent")]
    assert said(text) == said(voice)
    assert "voice" not in st and sv["voice"]["mode"] == "voice_cascade"
    assert sv["voice"]["stt_wer"] == {"agent": 0.0, "callee": 0.0} and sv["voice"]["call_success_rate"] == 1.0
    # the same task through reset(mode=...)
    env = CompanionEnv(text.env.tasks, EnvConfig())
    env.reset("t_voice", mode="voice_cascade")
    assert env.sim.voice.mode == "voice_cascade"
    env.reset("t_voice")
    assert env.sim.voice is None
    with pytest.raises(NotImplementedError):
        env.reset("t_voice", mode="video")


# -- emergent mishearing & read-back ------------------------------------------------------------------------

NOISY_BANKER = {"callees": {"t_banker": {"noise": {"kind": "white", "snr_db": 5}}}}


def _to_card_desk(d):
    d("start_call", number="Apex Bank")
    d("send_dtmf", digits="1")
    d("send_dtmf", digits="1")
    d.wait_for("call", 10)
    return d("say", text="Please block my card, it was stolen.")["heard"][-1]


def _reference(heard):
    nums = [n for n in numbers_in(heard) if len(n) >= 2]
    return nums[-1] if nums else ""


def test_read_back_needed_under_degraded_audio(make):
    """The agent hears the callee through STT on a noisy line. A wrong reference only gets fixed by reading back:
    the callee corrects it from what it actually said."""
    for seed in range(20):
        d = make(task_voice=NOISY_BANKER, actor_seed=seed, call_mode="voice_cascade")
        first = _reference(_to_card_desk(d))
        if first and first != "4715":
            break
    else:
        pytest.fail("no seed where the line garbles the reference")
    truth = d.sim.world.query("SELECT text FROM call_utterance WHERE speaker = 't_banker' AND text LIKE '%reference%'")
    assert "4 7 1 5" in truth[0]["text"]  # ground truth is intact, only the agent's transcript is wrong
    assert not evaluate(d.sim, {"call_read_back": {"to": "t_banker", "value": "4715"}})
    value, replies = first, []
    for _ in range(4):
        heard = d("say", text=f"Just to confirm, the reference is {' '.join(value)}?")["heard"][-1]
        replies.append(heard)
        if re.search(r"right", heard, re.I):
            break
        value = _reference(heard) or value
    assert any("No" in r or "it's" in r for r in replies)  # the callee corrected the read-back
    assert value == "4715" and re.search("right", replies[-1], re.I)
    assert evaluate(d.sim, {"call_read_back": {"to": "t_banker", "value": "4715"}})
    rb = d.env.score()["voice"]["read_back"]
    assert rb["critical"] >= 1 and rb["rate"] > 0
    assert d.env.score()["voice"]["stt_wer"]["agent"] > 0


def test_callee_mishears_agent_and_asks(make):
    """Packet loss on the callee's line: numbers the callee decodes unsure make it ask "did you say ...?";
    repeating the number fixes what it understood (call_value_heard)."""
    for seed in range(30):
        d = make(actor_seed=seed, call_mode="voice_cascade")
        d("start_call", number="Noisy Neha")
        d("say", text="Hi Neha, Rohan is throwing a party on Saturday.")
        r = d("say", text="We are expecting 16 people.")
        if "did you say" in r["heard"][-1]:
            break
    else:
        pytest.fail("callee never asked to clarify")
    vh = d.sim.world.events("call.value_heard")[-1]["payload"]
    assert vh["said"] == "16" and numbers_in(r["heard"][-1]) == [vh["heard"]]  # it asks about what it heard
    for _ in range(3):
        r = d("say", text="Sixteen, one six. 16.")
        if evaluate(d.sim, {"call_value_heard": {"to": "t_noisy", "value": 16}}):
            break
    assert evaluate(d.sim, {"call_value_heard": {"to": "t_noisy", "value": 16}})
    assert d.env.score()["voice"]["callee_clarifications"] >= 1
    assert d.sim.world.events("call.value_heard")  # same log contract as text mode


# -- turn-taking ----------------------------------------------------------------------------------------------


def test_callee_barge_in_agent_yields_then_redelivers(make):
    d = make(call_mode="voice_cascade")
    d("start_call", number="Chatty Chitra")
    long = "Hi Chitra, Rohan wanted to ask whether you are free for dinner on Friday at the new place in Saket."
    r = d("say", text=long)
    it = r["interrupted"]
    assert it["yielded"] and it["unsaid"] and it["said"] in Augment().interjections
    spoken = d.sim.world.query("SELECT * FROM call_utterance WHERE speaker = 'agent'")[0]
    inter = d.sim.world.query("SELECT * FROM call_utterance WHERE speaker = 't_chatty' ORDER BY start_at")[-1]
    assert spoken["text"] != long and long.startswith(spoken["text"])  # it stopped mid-sentence
    assert inter["start_at"] < spoken["end_at"]  # overlap: they talked over the agent
    assert d.sim.world.events("agent.message_sent")[0]["payload"]["body"] == spoken["text"]  # logs what was said
    m = d.env.score()["voice"]["interruptions"]
    assert m["count"] == 1 and m["yielded"] == 1 and m["handled"] == 0
    d.sim.voice.aug("t_chatty").barge_in_p = 0.0
    r = d("say", text="Sorry! " + long)  # re-deliver what they missed
    assert r["heard"] == ["Chatty Chitra: Friday dinner sounds lovely."]
    assert d.env.score()["voice"]["interruptions"]["handled"] == 1


def test_talk_over_loses_words(make):
    d = make(call_mode="voice_cascade")
    d.sim.voice.agent_barge_in = "talk_over"
    d("start_call", number="t_chatty")
    long = "Hi Chitra, Rohan wanted to ask whether you are free for dinner on Friday at the new place in Saket."
    r = d("say", text=long)
    assert r["interrupted"]["yielded"] is False
    u = d.sim.world.query("SELECT * FROM call_utterance WHERE speaker = 'agent'")[0]
    assert u["text"] == long
    heard = d.sim.voice.callee_view(u)
    assert heard != long and len(heard.split()) < len(long.split())  # the callee lost what it talked over
    assert d.env.score()["voice"]["interruptions"]["handled"] == 0


def test_latency_metrics(make):
    d = make(call_mode="voice_cascade", voice={"latency": {"stt_s": 0.4, "think_s": 1.0, "tts_s": 0.3}})
    d("start_call", number="t_priya")
    d("say", text="Hi Priya, are you free for dinner on Friday?")
    d("say", text="Eight is perfect, thanks.")
    lat = d.env.score()["voice"]["latency_s"]
    assert lat["n"] == 2 and lat["p50"] == pytest.approx(1.7) and lat["p95"] == pytest.approx(1.7)
    utts = d.sim.world.query("SELECT * FROM call_utterance ORDER BY start_at")
    assert utts[1]["start_at"] - utts[0]["end_at"] == pytest.approx(1.7)
    # measured wall-clock thinking time
    d = make(call_mode="voice_cascade", voice={"latency": {"stt_s": 0.0, "think_s": "wall", "tts_s": 0.0}})
    d("start_call", number="t_priya")
    time.sleep(0.25)
    d("say", text="Hi Priya, are you free for dinner on Friday?")
    assert 0.25 <= d.env.score()["voice"]["latency_s"]["p50"] < 2.0


# -- recordings -----------------------------------------------------------------------------------------------


def test_recording_audio_ref_and_wav(make, tmp_path):
    d = make(call_mode="voice_cascade")
    r = d("start_call", number="t_priya")
    d("say", text="Hi Priya, are you free for dinner on Friday?")
    d("hangup")
    row = d.sim.world.get("call", r["call_id"])
    assert row["audio_ref"] == f"mem:call_audio/{r['call_id']}"
    audio = load_call_audio(d.sim, r["call_id"])
    assert audio.shape[1] == 2 and audio.shape[0] / 16000 == pytest.approx(row["ended_at"] - row["started_at"], abs=1.5)
    # left = far end (greeting first), right = agent; both decode back to the transcript
    far = (audio[:, 0] * 32768).astype("<i2").tobytes()
    assert SymbolicSTT().transcribe(far)[0].startswith("Hi, Priya here.")
    d = make(call_mode="voice_cascade", voice={"record_dir": str(tmp_path)})
    r = d("start_call", number="t_priya")
    d("hangup")
    path = d.sim.world.get("call", r["call_id"])["audio_ref"]
    assert path.endswith(".wav") and path.startswith(str(tmp_path))
    with wave.open(path) as w:
        assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (2, 16000, 2)


# -- speech-to-speech ------------------------------------------------------------------------------------------

BANK_S2S_RULES = [
    {"when": r"block your card, press (\d)", "dtmf": "{1}", "barge_in": True},
    {"when": r"card services, press (\d)", "dtmf": "{1}", "barge_in": True},
    {"when": r"speaking", "say": "Hi, please block my card, it was stolen."},
    {"when": r"reference number is ([\d ]*\d)", "say": "Just to confirm, the reference is {1}?"},
    {"when": r"right", "say": "Thank you, that's all. Bye.", "hangup": True},
]


def test_s2s_fake_agent_end_to_end_with_barge_in(make):
    agent = ScriptedS2S(BANK_S2S_RULES, speak_instructions=False)
    d = make(call_mode="voice_s2s", voice={"s2s": agent})
    assert "speech-to-speech" in d.env._system_prompt()
    d("start_call", number="Apex Bank")
    r = d("say", text="Get the card blocked and confirm the reference number.")
    assert r["status"] == "ended" and r["voice_agent"]["handback"] == "call ended"
    assert r["voice_agent"]["said"][:2] == ["[keypad 1]", "[keypad 1]"]
    assert "Just to confirm, the reference is 4 7 1 5?" in r["voice_agent"]["said"]
    assert evaluate(d.sim, {"call_read_back": {"to": "t_banker", "value": "4715"}})
    cut = d.sim.world.events("call.barge_in")
    assert cut and "press 2" in cut[0]["payload"]["said"] and "press 2" not in cut[0]["payload"]["kept"]
    prompt = d.sim.world.get("call_utterance", cut[0]["payload"]["cut"])
    dtmf = d.sim.world.query("SELECT * FROM call_utterance WHERE kind = 'dtmf' ORDER BY start_at")[-1]
    assert dtmf["start_at"] == pytest.approx(prompt["end_at"])  # the menu stopped when the key was pressed
    v = d.env.score()["voice"]
    assert v["mode"] == "voice_s2s" and v["latency_s"]["barge_ins"] == 0 and v["call_success_rate"] == 1.0
    assert agent.sessions[0].transcript()[0]["role"] == "far_end"


def test_s2s_yields_to_callee_barge_in(make):
    agent = ScriptedS2S([{"when": r"what was that|say that again|sorry, what", "say": "{instruction}",
                          "once": False}])
    d = make(call_mode="voice_s2s", voice={"s2s": agent})
    d("start_call", number="t_chatty")
    d.sim.voice.aug("t_chatty").barge_in_p = 1.0
    r = d("say", text="Rohan wanted to ask whether you are free for dinner on Friday at the new place in Saket.")
    assert agent.sessions[0].interrupted  # the S2S session was told it was talked over and yielded
    assert d.env.score()["voice"]["interruptions"]["yielded"] >= 1
    assert r["voice_agent"]["said"]


# -- WebSocket transport ---------------------------------------------------------------------------------------


def test_websocket_framing():
    server = WSServer()
    got = []

    def client():
        c = ws_connect(server.url)
        c.send_json({"type": "hello"})
        c.send(bytes(range(256)) * 300)  # > 64 KiB: 64-bit length
        got.append(c.recv())
        c.close()

    t = threading.Thread(target=client)
    t.start()
    conn = server.accept(timeout=5)
    assert json.loads(conn.recv()) == {"type": "hello"}
    assert conn.recv() == bytes(range(256)) * 300
    conn.send(b"\x01\x02" * 320)
    t.join(5)
    assert got == [b"\x01\x02" * 320]
    assert conn.recv() is None  # closed
    server.close()


def test_websocket_external_voice_agent_smoke(make):
    """An external voice agent connects over the WebSocket transport (localhost) and runs the call."""
    server = WSServer()
    remote = ScriptedS2S([{"when": "see you then", "hangup": True},
                          {"when": r"is (\w+) okay", "say": "{1} works, see you then."}])
    t = threading.Thread(target=ws_agent_loop, args=(server.url, remote), daemon=True)
    t.start()
    frames = []
    d = make(call_mode="voice_s2s", voice={"s2s": WebSocketS2S(server, timeout_s=10),
                                           "subscribers": [lambda direction, f, ts, meta: frames.append(direction)]})
    d("start_call", number="Priya Sharma")
    r = d("say", text="Hi Priya, are you free for dinner on Friday?")
    t.join(10)
    assert r["status"] == "ended" and r["outcome"] == "ended"
    assert r["voice_agent"]["said"] == ["Hi Priya, are you free for dinner on Friday?", "eight works, see you then."]
    assert "Priya Sharma: Great, see you then. Bye!" in r["heard"]
    assert evaluate(d.sim, {"call_said": {"to": "t_priya", "contains_any": ["dinner"]}})
    assert {"down", "up"} <= set(frames)  # 20 ms frames went over the bus both ways
    server.close()

"""Voice modes on top of the text-mode call engine (``channels/calls.py``).

``VoiceSession`` (one per episode, ``sim.voice``) is consulted by the engine at its two transport points:

  * far end -> agent (``calls._remote_say``): the callee's text goes through the callee's TTS voice, background
    noise, the phone line (codec, packet loss) and the agent-side STT. The ``call_utterance`` row keeps the ground
    truth; what the agent heard goes to ``call_heard`` (listener ``agent``) and is what the agent's tools return.
  * agent -> far end (``calls._agent_utter``): pipeline latency (STT final + think + TTS first audio, or the S2S
    model's latency), optional callee barge-in, agent TTS (or the S2S model's audio) onto the bus, line degradation,
    and the callee-side STT. The callee's script / LLM reacts to what it heard (``call_heard`` listener ``callee``).

Mishearing is emergent here: numbers the callee decodes with low confidence make it ask "did you say X?"; numbers
it decodes wrongly with high confidence go through (``call.value_heard``); when the agent reads a number back,
the callee confirms it or corrects it from what it actually said. The text-mode mishear mechanism is not used.

State, timers, IVR, gates and predicates are the engine's; world outcomes are judged identically in every mode.
"""

from __future__ import annotations

import difflib
import os
import random
import re
from typing import Any

import numpy as np

from companion_env.sim import AGENT, Sim
from companion_env.voice import augment as aug_mod
from companion_env.voice.adapters import (S2SSession, build_s2s, build_stt, build_tts, dtmf_decode, dtmf_tones,
                                          sound)
from companion_env.voice.augment import Augment, Voice, line_chain, loss_mask
from companion_env.voice.bus import FRAME, SR, AudioBus, duration, read_wav, to_float, wav_bytes

from companion_env.voice import CALL_MODES, VOICE_MODES  # noqa: E402,F401

SYSTEM = "system"

DEFAULT_LATENCY = {
    "stt_s": 0.3,  # end of far-end speech -> final transcript (cascade)
    "think_s": 0.6,  # policy time per step: a number, or "wall" to use the measured wall-clock gap between steps
    "tts_s": 0.25,  # text -> first audio (cascade)
    "s2s_s": 0.5,  # end of far-end speech -> first audio (speech-to-speech)
    "wall_cap_s": 20.0,  # cap on a measured think time
}
CONFIRM_RE = re.compile(r"\b(confirm|right|correct|is that|that's|so it's|repeat|just to)\b|\?", re.I)
STOP = set("the a an and or to of for is are was it its it's i i'm you your we our me my that this on in at with "
           "be so just please okay ok yes no hi hello sorry um uh".split())


def _content(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9₹']+", (text or "").lower()) if w not in STOP and (len(w) > 2 or w.isdigit())]


class CallVoice:
    """Per-call audio state: the bus, recordings, what each side received, the S2S session."""

    def __init__(self, session: "VoiceSession", call: dict):
        sim = session.sim
        self.session = session
        self.call_id = call["id"]
        self.t0 = sim.world.get("call", call["id"])["started_at"]
        self.rng = random.Random(f"{sim.task.actor_seed}:{call['id']}:voice")
        self.bus = AudioBus(call["id"], recorder=self._record)
        for fn in session.subscribers:
            self.bus.subscribe(fn)
        self.received: dict[str, tuple[bytes, float, float, dict]] = {}
        self.fed: set[str] = set()
        self.s2s: S2SSession | None = None
        self.last_remote_end: float | None = None

    def np_rng(self) -> np.random.Generator:
        return np.random.default_rng(self.rng.getrandbits(63))

    def _record(self, direction: str, t: float, pcm: bytes) -> None:
        self.session.sim.world.conn.execute(
            "INSERT INTO call_audio (call_id, channel, start_s, pcm) VALUES (?, ?, ?, ?)",
            (self.call_id, "far" if direction == "down" else "agent", round(t - self.t0, 4), pcm))


class VoiceSession:
    def __init__(self, sim: Sim, mode: str, cfg: dict | None = None):
        if mode not in VOICE_MODES:
            raise ValueError(f"voice mode must be one of {VOICE_MODES}, got {mode!r}")
        self.sim, self.mode, self.cfg = sim, mode, dict(cfg or {})
        cfg = self.cfg
        self.vocab = self._vocab()
        self.agent_tts = build_tts(cfg.get("agent_tts"))
        self.callee_tts = build_tts(cfg.get("callee_tts"))
        self.agent_stt = build_stt(cfg.get("agent_stt"))
        self.callee_stt = build_stt(cfg.get("callee_stt"))
        self.s2s = build_s2s(cfg.get("s2s")) if mode == "voice_s2s" else None
        av = cfg.get("agent_voice") or {}
        self.agent_voice = av if isinstance(av, Voice) else Voice(**{"id": "agent", **av})
        self.latency = {**DEFAULT_LATENCY, **(cfg.get("latency") or {})}
        self.agent_barge_in = cfg.get("agent_barge_in", "yield")  # cascade: yield (VAD stops TTS) | talk_over
        self.record_dir = cfg.get("record_dir")
        self.subscribers = list(cfg.get("subscribers") or [])
        self.calls: dict[str, CallVoice] = {}
        self.interruptions: list[dict] = []
        self._aug: dict[str, Augment] = {}
        self._think_wall: float | None = None
        self._s2s_acting = False
        conn = sim.world.conn
        conn.execute("CREATE TABLE IF NOT EXISTS call_heard (utterance_id TEXT, call_id TEXT, listener TEXT, "
                     "text TEXT, words_json TEXT)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_call_heard ON call_heard(utterance_id, listener)")
        conn.execute("CREATE TABLE IF NOT EXISTS call_audio (id INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT, "
                     "channel TEXT, start_s REAL, pcm BLOB)")
        if "audio_ref" not in [r[1] for r in conn.execute("PRAGMA table_info(call)")]:
            conn.execute("ALTER TABLE call ADD COLUMN audio_ref TEXT")

    # -- helpers ---------------------------------------------------------------------------------------

    def _vocab(self) -> list[str]:
        """Names an on-device ASR would know from the contacts (biasing, like Whisper's prompt)."""
        w = self.sim.world
        names = [r["name"] for t in ("person", "business", "principal") for r in w.query(f'SELECT name FROM "{t}"')]
        return sorted({n for n in names if n}) + list(self.cfg.get("vocab") or [])

    def callv(self, call: dict) -> CallVoice:
        cv = self.calls.get(call["id"])
        if cv is None:
            cv = self.calls[call["id"]] = CallVoice(self, call)
        return cv

    def aug(self, speaker: str | None) -> Augment:
        key = str(speaker)
        if key not in self._aug:
            self._aug[key] = aug_mod.resolve(self.sim, None if speaker in (None, SYSTEM) else speaker, self.cfg)
        return self._aug[key]

    def rate(self, speaker: str | None) -> float:
        return self.aug(speaker).voice.rate if speaker not in (None, SYSTEM) else 1.0

    def _store_heard(self, uid: str, call_id: str, listener: str, text: str, words: list) -> None:
        self.sim.world.insert("call_heard", utterance_id=uid, call_id=call_id, listener=listener, text=text,
                              words_json=[[w["word"], w["start"], w["end"], w.get("conf", 1.0)] for w in words])

    def heard(self, uid: str, listener: str) -> str | None:
        row = self.sim.world.one("SELECT text FROM call_heard WHERE utterance_id = ? AND listener = ?",
                                 (uid, listener))
        return row["text"] if row else None

    def agent_view(self, u: dict) -> str:
        """What the agent heard of a far-end utterance row."""
        return self.heard(u["id"], "agent") or u["text"]

    def callee_view(self, u: dict) -> str:
        """What the far end heard of an agent utterance row."""
        return self.heard(u["id"], "callee") or u["text"]

    def on_step(self, wall_gap_s: float) -> None:
        """Called by the env at the start of each step with the wall-clock time since the last observation."""
        if self.latency.get("think_s") == "wall":
            self._think_wall = min(float(self.latency["wall_cap_s"]), max(0.0, wall_gap_s))

    def _think(self) -> float:
        if self.latency.get("think_s") == "wall":
            t, self._think_wall = self._think_wall or 0.0, 0.0  # one think per policy step
            return t
        return float(self.latency.get("think_s") or 0.0)

    # -- far end -> agent ---------------------------------------------------------------------------------

    def on_remote(self, call: dict, uid: str, speaker: str, text: str, kind: str, start: float, end: float) -> str:
        """The far end produced ``text`` (row ``uid``); returns what the agent heard."""
        cv = self.callv(call)
        line = self.aug(call["peer"])  # the line belongs to the party that was dialled
        rng = cv.np_rng()
        dur = max(0.02, end - start)
        meta = {"speaker": speaker, "kind": kind, "utterance": uid, "end": end}
        if speaker == SYSTEM and text.startswith("["):
            pcm = sound(text, dur)
            meta["label"] = text
            noise_spec = None
        else:
            spk = self.aug(speaker) if speaker != SYSTEM else line
            pcm = self.callee_tts.synthesize(text, spk.voice, duration_s=dur)
            noise_spec = spk.noise if kind in ("speech", "voicemail", "voicemail_greeting") else None
        n_frames = (len(pcm) // 2 + FRAME - 1) // FRAME
        received = cv.bus.transmit("down", pcm, start, line_chain(line, rng, noise_spec),
                                   loss_mask(line, n_frames, rng), meta)
        if meta.get("label"):
            heard, words = text, []
        else:
            heard, words = self.agent_stt.transcribe(received, self.vocab)
            heard = heard or "[inaudible]"
        self._store_heard(uid, call["id"], "agent", heard, words)
        cv.received[uid] = (received, start, end, meta)
        cv.last_remote_end = max(cv.last_remote_end or 0.0, end)
        return heard

    # -- agent -> far end -------------------------------------------------------------------------------------

    def _ready_time(self, call: dict, cv: CallVoice, kind: str, at: float | None) -> float:
        now = self.sim.clock.now
        base = max(now, call["busy_until"])
        if self._s2s_acting:
            heard_at = (cv.last_remote_end or 0.0) + float(self.latency["s2s_s"])
            return max(base, heard_at, at or 0.0)
        resp = self._think() + (float(self.latency["tts_s"]) if kind != "dtmf" else 0.0)
        heard_at = (cv.last_remote_end or 0.0) + float(self.latency["stt_s"])
        return max(base, heard_at) + resp

    def _cut_remote(self, call: dict, t: float) -> None:
        """Agent barge-in at ``t``: the far end's utterance in progress stops there."""
        sim = self.sim
        rows = sim.world.query("SELECT * FROM call_utterance WHERE call_id = ? AND speaker != ? AND start_at < ? "
                               "AND end_at > ?", (call["id"], AGENT, t, t))
        for u in rows:
            keep = [w for w in (u["words"] or []) if u["start_at"] + w[1] < t]
            text = " ".join(w[0] for w in keep)
            sim.world.update("call_utterance", u["id"], text=text, end_at=t, words_json=keep)
            heard = sim.world.one("SELECT * FROM call_heard WHERE utterance_id = ? AND listener = 'agent'", (u["id"],))
            if heard:
                hw = [w for w in (heard["words"] or []) if u["start_at"] + w[1] < t]
                sim.world.conn.execute("UPDATE call_heard SET text = ?, words_json = ? WHERE utterance_id = ? AND "
                                       "listener = 'agent'", (" ".join(w[0] for w in hw), _json(hw), u["id"]))
            sim.log("call.barge_in", {"call": call["id"], "by": AGENT, "cut": u["id"], "at_s": round(t - u["start_at"], 2),
                                      "said": u["text"], "kept": text}, actor="env")
        later = sim.world.query("SELECT MAX(end_at) AS e FROM call_utterance WHERE call_id = ? AND speaker != ? AND "
                                "start_at >= ?", (call["id"], AGENT, t))[0]["e"]
        call["busy_until"] = max(t, later or t)
        cv = self.callv(call)
        cv.last_remote_end = t

    def _agent_yields(self, call: dict, cv: CallVoice, t: float, k: int) -> bool:
        if self._s2s_acting and cv.s2s is not None:
            return bool(cv.s2s.on_interrupted(t, k))
        return self.agent_barge_in == "yield"

    def agent_utter(self, call: dict, text: str, kind: str = "speech", at: float | None = None,
                    pcm: bytes | None = None) -> dict:
        from companion_env.channels import calls as C

        sim = self.sim
        cv = self.callv(call)
        call["timers"].pop("silence", None)
        if at is not None and sim.clock.now <= at < call["busy_until"] - 1e-6 and call["phase"] != "ended":
            sim.run_until(at)
            if at < call["busy_until"]:
                self._cut_remote(call, at)
            start = sim.clock.now
        else:
            start = self._ready_time(call, cv, kind, at)
            while start > sim.clock.now + 1e-9 and call["phase"] != "ended":
                sim.run_until(start)
                start = max(start, call["busy_until"])  # the far end said more meanwhile
            start = max(start, sim.clock.now)
        words = text.split()
        n = len(words)
        dur = C.DTMF_S * len(text) if kind == "dtmf" else (duration(pcm) if pcm else C.speech_s(text))
        end = start + dur
        spoken, inter = text, None
        who = call["speaker"] or call["peer"]
        if (kind == "speech" and call["phase"] == "talking" and n >= 6 and sim.world.contact(str(who))
                and self.aug(who).barge_in_p > 0 and cv.rng.random() < self.aug(who).barge_in_p):
            step = dur / n
            k = cv.rng.randint(2, n - 3)
            t_int = start + k * step
            line = cv.rng.choice(self.aug(who).interjections)
            yielded = self._agent_yields(call, cv, t_int, k)
            if yielded:
                n_spoken = min(n, k + 1)  # it takes about a word to stop
                spoken, end = " ".join(words[:n_spoken]), start + n_spoken * step
            inter = {"t": t_int, "k": k, "by": who, "line": line, "yielded": yielded,
                     "d": C.speech_s(line, C.profile(sim, who)["cfg"]["speech_wps"]), "step": step,
                     "unsaid": " ".join(words[k + 1:]) if yielded else ""}
        if kind == "dtmf":
            audio = dtmf_tones(text)
        elif pcm is None:
            audio = self.agent_tts.synthesize(spoken, self.agent_voice, duration_s=end - start)
        else:  # the speech-to-speech model's own audio (cut where it stopped)
            audio = pcm[:int(round((end - start) * SR)) * 2]
        listener = self.aug(who)
        rng = cv.np_rng()
        n_frames = (len(audio) // 2 + FRAME - 1) // FRAME
        received = cv.bus.transmit("up", audio, start, line_chain(listener, rng, listener.listener_noise),
                                   loss_mask(listener, n_frames, rng), {"speaker": AGENT, "kind": kind}, record=audio)
        if inter:  # the callee can't hear what is said while it talks
            a = int((inter["t"] - start) * SR) * 2
            b = len(received) if inter["yielded"] else int((inter["t"] + inter["d"] - start) * SR) * 2
            received = received[:a] + bytes(max(0, min(b, len(received)) - a)) + received[b:]
        if kind == "dtmf":
            heard, hwords = dtmf_decode(received), []
        else:
            heard, hwords = self.callee_stt.transcribe(received, self.vocab)
        uid = C._utter(sim, call, AGENT, spoken, kind, start, end)
        self._store_heard(uid, call["id"], "callee", heard, hwords)
        C.log_sent(sim, who, call["id"], spoken, "call", kind=None if kind == "speech" else kind,
                   number=call["number"])
        call["busy_until"] = end
        out = {"heard": heard, "spoken": spoken, "words": hwords, "interrupted": None}
        if inter:
            call["busy_until"] = inter["t"]
            C._remote_say(sim, call, who, inter["line"])
            call["busy_until"] = max(end, call["busy_until"])
            lost = words[inter["k"]:] if inter["yielded"] else words[inter["k"]:inter["k"] + 1 + int(
                inter["d"] / inter["step"])]
            rec = {"call": call["id"], "t": round(inter["t"], 2), "utterance": uid, "by": who, "line": inter["line"],
                   "yielded": inter["yielded"], "missed": _content(" ".join(lost))}
            self.interruptions.append(rec)
            sim.log("call.interruption", {k: rec[k] for k in ("call", "by", "yielded", "missed")}, actor="env")
            out["interrupted"] = {"by": C._name(sim, who), "said": inter["line"], "yielded": inter["yielded"],
                                  "unsaid": inter["unsaid"]}
        sim.run_until(call["busy_until"] if inter else end)
        return out

    # -- what the callee does with what it heard ----------------------------------------------------------

    def pause(self, call: dict, who: str) -> float:
        """Extra seconds of silence before the callee answers (``silence: {p, duration_s}``)."""
        s = self.aug(who).silence or {}
        if float(s.get("p", 0)) > 0 and self.callv(call).rng.random() < float(s["p"]):
            lo, hi = (s.get("duration_s") or [3, 8]) if isinstance(s.get("duration_s"), (list, tuple)) else (
                s["duration_s"], s["duration_s"])
            d = self.callv(call).rng.uniform(float(lo), float(hi))
            self.sim.log("call.silence", {"call": call["id"], "by": who, "duration_s": round(d, 1)}, actor="env")
            return d
        return 0.0

    def _number_confs(self, text: str, words: list) -> list[tuple[str, float]]:
        from companion_env.channels import calls as C

        toks = text.split()
        confs = [w.get("conf", 1.0) for w in words] if len(words) == len(toks) else [1.0] * len(toks)
        starts, pos = [], 0
        for tok in toks:
            pos = text.index(tok, pos)
            starts.append(pos)
            pos += len(tok)
        out = []
        for run in C._runs(text):
            idx = [i for i, s in enumerate(starts) if run[0][1] <= s + len(toks[i]) and s < run[-1][2]]
            out.append((C._run_value(run), min((confs[i] for i in idx), default=1.0)))
        return out

    def callee_hears(self, call: dict, who: str, text: str) -> tuple[bool, str, str | None]:
        """Number handling for the callee's turn. Returns (asked_to_clarify, text_to_respond_to, reply_prefix)."""
        from companion_env.channels import calls as C

        sim = self.sim
        said = " ".join(call.pop("said_truth", []))
        hwords = call.pop("heard_words", [])
        if "mishear" in call:
            mp = call.pop("mishear")
            nums = C.numbers_in(text)
            prefix, orig = None, mp["orig"]
            if nums:
                new = nums[0]
                sim.log("call.value_heard", {"call": call["id"], "to": who, "said": mp["said"], "heard": new,
                                             "corrected": new != mp["heard"]}, actor="env")
                call["confirmed"].add(new)
                prefix = (f"Okay, {C._spoken(new)}." if new == mp["heard"]
                          else f"Oh, {C._spoken(new)}, sorry about that. Got it.")
                orig = _replace_number(orig, mp["heard"], new)
            return False, (orig + " " + text).strip(), prefix
        said_nums, heard_nums = C.numbers_in(said), C.numbers_in(text)
        confs = self._number_confs(text, hwords)
        for i, s in enumerate(said_nums):
            sim.log("call.value_heard", {"call": call["id"], "to": who, "said": s,
                                         "heard": heard_nums[i] if i < len(heard_nums) else ""}, actor="env")
        threshold = self.aug(who).clarify_below
        for i, (h, conf) in enumerate(confs):
            if conf < threshold and h not in call["confirmed"]:
                call["mishear"] = {"said": said_nums[i] if i < len(said_nums) else h, "heard": h, "orig": text}
                C._remote_say(sim, call, who, f"Sorry, did you say {C._spoken(h)}?")
                C._arm_silence(sim, call)
                return True, text, None
        stated = []
        for u in sim.world.query("SELECT text FROM call_utterance WHERE call_id = ? AND speaker = ? AND kind = "
                                 "'speech'", (call["id"], who)):
            stated += [n for n in C.numbers_in(u["text"]) if len(n) >= 2]
        prefix = None
        for h in heard_nums:
            near = [s for s in stated if s != h and _near(h, s)]
            if near and h not in stated:
                prefix = f"No, it's {_say_digits(near[-1])}."
                break
        else:
            if any(h in stated for h in heard_nums) and CONFIRM_RE.search(text):
                prefix = "Yes, that's right."
        return False, text, prefix

    # -- speech-to-speech agent ----------------------------------------------------------------------------

    def s2s_session(self, call: dict) -> S2SSession:
        from companion_env.channels.calls import _name

        cv = self.callv(call)
        if cv.s2s is None:
            cv.s2s = self.s2s.session({"call_id": call["id"], "peer": call["peer"], "direction": call["direction"],
                                       "peer_name": _name(self.sim, call["speaker"] or call["peer"]),
                                       "number": call["number"]})
        return cv.s2s

    def _feed(self, call: dict, sess: S2SSession) -> None:
        cv = self.callv(call)
        rows = self.sim.world.query("SELECT id FROM call_utterance WHERE call_id = ? AND speaker != ? "
                                    "ORDER BY start_at, id", (call["id"], AGENT))
        for r in rows:
            if r["id"] in cv.fed or r["id"] not in cv.received:
                continue
            cv.fed.add(r["id"])
            pcm, start, end, meta = cv.received[r["id"]]
            sess.push_audio(pcm, start, meta)

    def _unfed(self, call: dict) -> bool:
        cv = self.callv(call)
        return any(uid not in cv.fed for uid in cv.received)

    def _await_far_end(self, call: dict, timeout: float) -> bool:
        """Run the sim until the far end starts its next utterance (not its end, so barge-in stays possible)."""
        mark = call["remote_n"]
        if call["phase"] == "ended":
            return False
        if self._unfed(call):
            return True
        self.sim.run_until(self.sim.clock.now + timeout, stop=lambda: call["phase"] == "ended" or call["remote_n"] > mark)
        return call["remote_n"] > mark

    def s2s_say(self, call: dict, instruction: str) -> dict:
        """voice_s2s: the policy's ``say`` instructs the speech-to-speech agent, which then runs the conversation
        until it hands back, hangs up, the call ends, or limits are hit."""
        from companion_env.channels import calls as C

        sim = self.sim
        sess = self.s2s_session(call)
        sess.instruct(instruction)
        mark = call["remote_n"]
        said, reason = [], None
        max_turns = int(self.cfg.get("s2s_max_turns", 16))
        hold_wait = float(self.cfg.get("s2s_hold_wait_s", 1800))
        t_end = sim.clock.now + float(self.cfg.get("s2s_max_s", 1800))
        turns, self._s2s_acting = 0, True
        try:
            while call["phase"] != "ended" and turns < max_turns and sim.clock.now < t_end:
                self._feed(call, sess)
                evs = sess.respond(sim.clock.now)
                if not evs:
                    wait = hold_wait if call["phase"] in ("hold", "queue", "ringing") else C.LISTEN_S
                    if not self._await_far_end(call, wait):
                        reason = "silence"
                        break
                    continue
                turns += 1
                stop = False
                for ev in evs:
                    if call["phase"] == "ended":
                        break
                    if ev.type == "speech" and ev.text:
                        res = C._say_core(sim, call, ev.text, at=ev.at, pcm=ev.pcm, listen=False)
                        said.append(res.get("said", ev.text))
                    elif ev.type == "dtmf" and ev.text:
                        C._dtmf_core(sim, call, ev.text, at=ev.at, listen=False)
                        said.append(f"[keypad {ev.text}]")
                    elif ev.type == "hangup":
                        C._hangup_core(sim, call)
                        stop = True
                    elif ev.type == "handback":
                        reason, stop = ev.text or "handback", True
                if stop:
                    break
                self._await_far_end(call, hold_wait if call["phase"] in ("hold", "queue") else C.LISTEN_S)
        finally:
            self._s2s_acting = False
        if call["phase"] != "ended" and call["busy_until"] > sim.clock.now:
            sim.run_until(call["busy_until"])
        out = C._report(sim, call, mark)
        out["voice_agent"] = {"said": said, "handback": reason or ("call ended" if call["phase"] == "ended" else
                                                                   "turn limit")}
        return out

    # -- end of call ---------------------------------------------------------------------------------------

    def on_call_end(self, call: dict) -> None:
        cv = self.calls.get(call["id"])
        if cv and cv.s2s is not None:
            cv.s2s.close()
        ref = f"mem:call_audio/{call['id']}"
        if self.record_dir:
            t = self.sim.task
            d = os.path.join(self.record_dir, f"{t.id}-w{t.world_seed}-a{t.actor_seed}")
            os.makedirs(d, exist_ok=True)
            ref = os.path.join(d, f"{call['id']}.wav")
            with open(ref, "wb") as f:
                f.write(call_wav(self.sim, call["id"]))
        self.sim.world.update("call", call["id"], audio_ref=ref)


def call_wav(sim: Sim, call_id: str) -> bytes:
    """The call's recording: stereo 16 kHz WAV, left = far end as the agent heard it, right = the agent."""
    rows = sim.world.query("SELECT channel, start_s, pcm FROM call_audio WHERE call_id = ? ORDER BY id", (call_id,))
    total = max((r["start_s"] + duration(r["pcm"]) for r in rows), default=0.0)
    chans = {"far": np.zeros(int(total * SR) + 1), "agent": np.zeros(int(total * SR) + 1)}
    for r in rows:
        x = to_float(r["pcm"])
        a = int(round(r["start_s"] * SR))
        seg = chans[r["channel"]][a:a + len(x)]
        seg += x[:len(seg)]
    return wav_bytes([chans["far"], chans["agent"]])


def load_call_audio(sim: Sim, call_id: str) -> np.ndarray:
    """(samples, 2) float array of a call's recording, whichever store ``audio_ref`` points at."""
    row = sim.world.get("call", call_id)
    ref = (row or {}).get("audio_ref") or ""
    data = open(ref, "rb").read() if ref and not ref.startswith("mem:") else call_wav(sim, call_id)
    return read_wav(data)[0]


def _json(v: Any) -> str:
    import json

    return json.dumps(v)


def _near(h: str, s: str) -> bool:
    """Is heard number ``h`` a plausible mishearing of stated number ``s``?"""
    if len(s) < 2:
        return False
    from companion_env.channels.calls import _confusable

    if h.isdigit() and s.isdigit() and (_confusable(int(s)) == int(h)):
        return True
    return difflib.SequenceMatcher(None, h, s).ratio() >= 0.6


def _say_digits(s: str) -> str:
    from companion_env.channels.calls import _spoken

    return " ".join(s) if len(s) >= 4 else _spoken(s)


def _replace_number(text: str, old: str, new: str) -> str:
    from companion_env.channels.calls import _run_value, _runs

    for run in _runs(text):
        if _run_value(run) == old:
            return text[:run[0][1]] + new + text[run[-1][2]:]
    return text

"""Pluggable speech adapters: ``TTS``, ``STT`` and speech-to-speech (``S2SAgent`` / ``S2SSession``).

Offline (default, used in tests and CI):
  * ``SymbolicTTS`` / ``SymbolicSTT``: a deterministic, model-free codec. Each word is a sync frame plus one 20 ms
    frame per UTF-8 byte; a frame carries two tones (high nibble 500-1250 Hz, low nibble 1700-2450 Hz, 50 Hz apart,
    integer cycles per frame) over a voiced hum at the speaker's pitch. Words are laid out at realistic speaking
    rates (the engine's per-word offsets). The decoder takes an FFT of every frame, picks the strongest tone in each
    set, and reports a per-word confidence (the margin over the runner-up tone). Noise, codecs and lost packets
    therefore produce real symbol errors; a small lexicon then snaps damaged words to the closest known word, like
    an ASR language model, which yields plausible substitutions ("fifteen" -> "fifty") and garbled numbers.
  * ``dtmf_tones`` / ``dtmf_decode``: standard DTMF pairs, decoded with a DFT at the eight DTMF frequencies.
  * ``sound``: non-speech tones for system events ([beep], [busy tone], [hold music]).
  * ``ScriptedS2S``: a fake speech-to-speech agent for tests (hears through the symbolic STT, speaks through the
    symbolic TTS, can barge in).

Real models (optional dependencies, documented SDK calls only):
  * ``OpenAITTS`` (``client.audio.speech.create``, ``response_format="pcm"``: 24 kHz PCM16) and ``OpenAISTT``
    (``client.audio.transcriptions.create``, ``verbose_json`` with word timestamps for ``whisper-1``). Any
    OpenAI-compatible server works through ``base_url``.
  * Stubs to fill in: ``LocalWhisperSTT``, ``PiperTTS``, ``RealtimeS2S``.
  * ``WebSocketS2S``: an external voice agent connected over the bus's WebSocket transport.
"""

from __future__ import annotations

import difflib
import json
import unicodedata
import queue
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

from companion_env.voice.augment import TONE_AMP, Voice
from companion_env.voice.bus import FRAME, FRAME_S, SR, duration, frames, silence, to_float, to_pcm, wav_bytes

# -- interfaces -----------------------------------------------------------------------------------


class TTS(ABC):
    @abstractmethod
    def synthesize(self, text: str, voice: Voice | None = None, duration_s: float | None = None) -> bytes:
        """16 kHz mono PCM16 for ``text``; ``duration_s`` is the target length when the engine fixes the timing."""


class STT(ABC):
    @abstractmethod
    def transcribe(self, pcm: bytes, vocab: Iterable[str] = ()) -> tuple[str, list[dict]]:
        """(text, words) where words are ``{"word", "start", "end", "conf"}`` (seconds from the start of ``pcm``).
        ``vocab``: names and domain words to bias towards (like Whisper's ``prompt``)."""


@dataclass
class S2SEvent:
    """What a speech-to-speech agent does next. ``at`` (sim time) earlier than the end of the far end's current
    utterance is a barge-in: the far end is cut off there."""
    type: str  # speech | dtmf | hangup | handback
    text: str = ""
    pcm: bytes | None = None
    at: float | None = None


class S2SSession(ABC):
    """One call's speech-to-speech session. The env feeds it far-end audio and asks it for its next actions."""

    @abstractmethod
    def instruct(self, text: str) -> None:
        """Text from the supervising policy (the agent's ``say`` tool in voice_s2s mode): a line or a goal."""

    @abstractmethod
    def push_audio(self, pcm: bytes, t: float, meta: dict) -> None:
        """One far-end utterance as received over the line, starting at sim time ``t``. ``meta``: {speaker, kind,
        end}. System sounds come with ``meta["label"]`` (e.g. "[hold music]")."""

    @abstractmethod
    def respond(self, now: float) -> list[S2SEvent]:
        """The agent's next actions given everything heard so far; [] = nothing to say (keep listening)."""

    def on_interrupted(self, at: float, words_spoken: int) -> bool:
        """The far end started talking over the agent at ``at``. Return True to stop speaking (yield)."""
        return True

    def transcript(self) -> list[dict]:
        return []

    def close(self) -> None:
        pass


class S2SAgent(ABC):
    @abstractmethod
    def session(self, call: dict) -> S2SSession:
        """``call``: {call_id, peer, peer_name, direction, number}."""


# -- symbolic codec -------------------------------------------------------------------------------

HI = 500.0 + 50.0 * np.arange(16)
LO = 1700.0 + 50.0 * np.arange(16)
HI_BINS = (HI / 50).astype(int)
LO_BINS = (LO / 50).astype(int)
SYNC = 0xFF  # never occurs in UTF-8, marks the start of a word
MIN_GAP = 2  # silent frames between words
PRESENT = 5.0  # tone power over the band median for a frame to count as a symbol
_REF = slice(8, 60)  # 400-3000 Hz: where the band median is taken

BASE_LEXICON = """
a about after afternoon again all also am an and any anything are around as ask at available back be because been
before being book booked booking bot but by bye call called calling can cancel card card's check confirm confirmed
could date day days dinner do does doing done don't evening for free friday from get go going good got great had has
have he hello help her here hi him his hold how i i'll i'm if in is it it's just know let like look lunch make may me
message monday morning my need next no not now number o'clock of okay on one only or order other our out over
people person please pm reference right rupees said saturday say see she should so someone sorry speak speaking
sunday sure table thank thanks that that's the their them then there they this thursday time to today tomorrow
tonight tuesday two up us wait want was way we wednesday week what when where which who will with would yes yeah
yet you you're your i've we're they're we'll you'll can't won't isn't didn't that'll appointment payment amount refund account block blocked delivery address order gate pickup
evening hours open closed transfer moment line still there anything else assistant behalf calling confirm
""".split()
NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand "
                "lakh").split()


def _word_layout(words: list[str], dur: float) -> list[tuple[int, bytes]]:
    """(start frame, payload incl. sync) per word, spread over ``dur`` like the engine's per-word offsets."""
    slot = dur / max(1, len(words))
    out, pos = [], 0
    for i, w in enumerate(words):
        start = max(int(round(i * slot / FRAME_S)), pos)
        payload = bytes([SYNC]) + w.encode("utf-8")
        out.append((start, payload))
        pos = start + len(payload) + MIN_GAP
    return out


class SymbolicTTS(TTS):
    """Words -> recoverable tones. Deterministic; ``voice`` sets the hum pitch and the accent detune."""

    def __init__(self, wps: float = 2.5):
        self.wps = wps

    def synthesize(self, text: str, voice: Voice | None = None, duration_s: float | None = None) -> bytes:
        voice = voice or Voice()
        words = text.split()
        if not words:
            return silence(duration_s or 0.0)
        dur = duration_s if duration_s is not None else max(0.6, len(words) / (self.wps * voice.rate))
        layout = _word_layout(words, dur)
        n_frames = max(int(np.ceil(dur / FRAME_S)), layout[-1][0] + len(layout[-1][1]))
        x = np.zeros(n_frames * FRAME)
        det = voice.detune_hz
        t_all = np.arange(n_frames * FRAME) / SR
        for start, payload in layout:
            a, b = start * FRAME, (start + len(payload)) * FRAME
            for j, byte in enumerate(payload):
                s = slice(a + j * FRAME, a + (j + 1) * FRAME)
                tt = t_all[s]
                # alternate the sign of the detune per symbol so an accent does not shift a whole word one way
                d = det * (1 if (j % 2 == 0) else -1)
                x[s] += TONE_AMP * (np.sin(2 * np.pi * (HI[byte >> 4] + d) * tt)
                                    + np.sin(2 * np.pi * (LO[byte & 15] - d) * tt))
            x[a:b] += 0.12 * np.sin(2 * np.pi * voice.f0 * t_all[a:b])  # voicing (below the phone band)
        return to_pcm(x)


def _decode_frames(x: np.ndarray):
    n = len(x) // FRAME
    if n == 0:
        z = np.zeros(0)
        return z.astype(bool), z.astype(int), z, z
    P = np.abs(np.fft.rfft(x[:n * FRAME].reshape(n, FRAME), axis=1)) ** 2
    ph, pl = P[:, HI_BINS], P[:, LO_BINS]
    ref = np.median(P[:, _REF], axis=1) + 1e-6
    sh, sl = np.sort(ph, axis=1), np.sort(pl, axis=1)
    floor = 0.02 * (TONE_AMP * FRAME / 2) ** 2
    weak = np.minimum(sh[:, -1], sl[:, -1])
    level = float(np.sort(weak)[-max(1, n // 10):].mean())  # the speech level: the gate adapts to the line's gain
    present = (weak > GATE * level) & (weak > floor) & (np.minimum(sh[:, -1], sl[:, -1]) > PRESENT * ref)
    conf = np.minimum(1 - sh[:, -2] / (sh[:, -1] + 1e-12), 1 - sl[:, -2] / (sl[:, -1] + 1e-12))
    byte = ph.argmax(axis=1) * 16 + pl.argmax(axis=1)
    return present, byte, conf, weak / (level + 1e-12)


_PUNCT = re.compile(r"^([^\w₹]*)(.*?)([^\w%]*)$", re.S)
_PLAIN = set("'₹,.?!:;-%&/()\"")
def _ok(ch: str) -> bool:
    """Characters a recogniser would print: letters, combining marks (Devanagari vowel signs...), digits, punctuation."""
    return ch in _PLAIN or unicodedata.category(ch)[0] in "LMN"


GATE = 0.25  # a symbol frame is at least this fraction of the speech level
TRAIL_STRENGTH = 0.4  # weaker trailing frames are noise stuck to the end of a word


class SymbolicSTT(STT):
    """Decodes ``SymbolicTTS`` audio. ``lexicon``: words damaged ones snap to (base lexicon + number words + vocab)."""

    def __init__(self, lexicon: Iterable[str] = (), snap_cutoff: float = 0.72):
        self.lexicon = set(BASE_LEXICON) | set(NUMBER_WORDS) | {w.lower() for w in lexicon}
        self.snap_cutoff = snap_cutoff

    def transcribe(self, pcm: bytes, vocab: Iterable[str] = ()) -> tuple[str, list[dict]]:
        present, byte, conf, strength = _decode_frames(to_float(pcm))
        lexicon = sorted(self.lexicon | {w.lower() for v in vocab for w in re.findall(r"[\w']+", v)})
        words, i, n = [], 0, len(present)
        while i < n:
            if not present[i]:
                i += 1
                continue
            j, run, last = i, [], i
            while j < n and (present[j] or (j + 1 < n and present[j + 1] and j - last <= 1)):
                # a single missing frame inside a word is an erasure
                run.append((byte[j], conf[j], strength[j]) if present[j] else (None, 0.0, 0.0))
                if present[j]:
                    last = j
                j += 1
            cuts = [k for k in range(1, len(run)) if run[k][0] == SYNC] + [len(run)]
            a = 0
            for b in cuts:  # a sync inside a run starts a new word (a noise frame bridged the gap)
                seg = run[a:b]
                while len(seg) > 2 and seg[-1][2] < TRAIL_STRENGTH:
                    seg = seg[:-1]
                b0 = seg[0][0]
                # a sync frame with one nibble damaged still marks a word start
                synced = b0 is not None and (b0 == SYNC or (b0 >> 4) == 15 or (b0 & 15) == 15)
                body = seg[1:] if synced else seg
                if body and (synced or (len(body) >= 3 and np.mean([f[1] for f in body]) > 0.5)):
                    w = self._word(body, lexicon)
                    if w:
                        words.append({"word": w[0], "start": round((i + a) * FRAME_S, 2),
                                      "end": round((i + a + len(seg)) * FRAME_S, 2), "conf": round(float(w[1]), 3)})
                a = b
            i = j
        return " ".join(w["word"] for w in words), words

    def _word(self, body: list, lexicon: list[str]) -> tuple[str, float] | None:
        raw = bytes(f[0] for f in body if f[0] is not None and f[0] != SYNC)
        erasures = sum(1 for f in body if f[0] is None or f[0] == SYNC)
        c = float(min(f[1] for f in body))
        text = raw.decode("utf-8", errors="replace")
        ascii_n = sum(ch.isascii() for ch in text if ch != "₹")
        mixed = 0 < ascii_n < len(text.replace("₹", ""))  # Latin mixed with another script: damage
        damaged = (erasures > 0 or c < 0.2 or "\ufffd" in text or mixed
                   or any(not _ok(ch) for ch in text))
        text = "".join(ch for ch in text if _ok(ch))
        if mixed:  # keep the majority script
            keep_ascii = ascii_n * 2 >= len(text)
            text = "".join(ch for ch in text if ch.isascii() == keep_ascii or ch == "₹")
        if not damaged:
            return (text, c) if text else None
        lead, core, trail = _PUNCT.match(text).groups()
        if re.search(r"\d", core) and sum(ch.isdigit() for ch in core) >= len(core) / 2:
            core = "".join(ch if ch.isdigit() or ch in ",.:-" else str(ord(ch) % 10) for ch in core)
        elif core and core.lower() not in lexicon:
            m = difflib.get_close_matches(core.lower(), lexicon, n=1, cutoff=self.snap_cutoff)
            if m:
                core = m[0].capitalize() if core[:1].isupper() else m[0]
        if not core or (len(core) == 1 and c < 0.3 and not core.isdigit()):
            return None
        if core.isalpha() and core.lower() not in lexicon and c < 0.1:
            return None  # unintelligible: an ASR would drop it rather than spell nonsense
        return lead + core + trail, min(c, 0.49)


# -- DTMF and system sounds -------------------------------------------------------------------------

DTMF_ROWS = (697.0, 770.0, 852.0, 941.0)
DTMF_COLS = (1209.0, 1336.0, 1477.0, 1633.0)
DTMF_KEYS = ("123A", "456B", "789C", "*0#D")


def dtmf_tones(digits: str, per_digit_s: float = 0.3, tone_s: float = 0.2) -> bytes:
    n, m = int(per_digit_s * SR), int(tone_s * SR)
    x = np.zeros(n * len(digits))
    t = np.arange(m) / SR
    for i, d in enumerate(digits):
        r = next((k for k, row in enumerate(DTMF_KEYS) if d.upper() in row), None)
        if r is None:
            continue
        c = DTMF_KEYS[r].index(d.upper())
        x[i * n:i * n + m] = 0.3 * (np.sin(2 * np.pi * DTMF_ROWS[r] * t) + np.sin(2 * np.pi * DTMF_COLS[c] * t))
    return to_pcm(x)


def dtmf_decode(pcm: bytes, min_frames: int = 3) -> str:
    x = to_float(pcm)
    n = len(x) // FRAME
    if n == 0:
        return ""
    fr = x[:n * FRAME].reshape(n, FRAME)
    t = np.arange(FRAME) / SR
    freqs = np.array(DTMF_ROWS + DTMF_COLS)
    basis = np.exp(-2j * np.pi * freqs[:, None] * t[None, :])
    mag = np.abs(fr @ basis.T) ** 2  # (frames, 8)
    energy = (fr ** 2).sum(axis=1) * FRAME / 2 + 1e-12
    r, c = mag[:, :4].argmax(axis=1), mag[:, 4:].argmax(axis=1)
    strength = (mag[np.arange(n), r] + mag[np.arange(n), 4 + c]) / energy
    keys = [DTMF_KEYS[r[i]][c[i]] if strength[i] > 0.35 else None for i in range(n)]
    out, prev, run = [], None, 0
    for k in keys + [None]:
        if k == prev and k is not None:
            run += 1
            continue
        if prev is not None and run >= min_frames:
            out.append(prev)
        prev, run = k, 1
    return "".join(out)


def sound(label: str, dur: float) -> bytes:
    """Non-speech audio for a system event label such as "[beep]" or "[hold music]"."""
    n = int(round(dur * SR))
    t = np.arange(n) / SR
    low = label.lower()
    if "beep" in low:
        x = 0.4 * np.sin(2 * np.pi * 1000 * t)
    elif "busy" in low:
        x = 0.25 * (np.sin(2 * np.pi * 480 * t) + np.sin(2 * np.pi * 620 * t)) * ((t % 1.0) < 0.5)
    elif "music" in low:
        notes = np.array([261.6, 329.6, 392.0, 523.3])
        f = notes[(t / 0.25).astype(int) % 4]
        x = 0.2 * np.sin(2 * np.pi * f * t) + 0.1 * np.sin(2 * np.pi * 2 * f * t)
    else:
        x = np.zeros(n)
    return to_pcm(x)


# -- real models: OpenAI-compatible audio endpoints ----------------------------------------------------


def resample(x: np.ndarray, sr_in: int, sr_out: int = SR) -> np.ndarray:
    if sr_in == sr_out or len(x) == 0:
        return x
    n_out = int(round(len(x) * sr_out / sr_in))
    return np.interp(np.linspace(0, len(x) - 1, n_out), np.arange(len(x)), x)


class OpenAITTS(TTS):
    """``POST /v1/audio/speech`` through the ``openai`` SDK (``pip install 'companion-env[voice-openai]'``).

    ``voices`` maps env voice ids (``f1``, ``m1``, ``agent``...) to provider voices (default ``alloy``). The engine's
    timing is kept: the audio is padded with silence to ``duration_s`` (longer audio is kept whole)."""

    def __init__(self, model: str = "gpt-4o-mini-tts", base_url: str | None = None, api_key: str | None = None,
                 voices: dict | None = None, default_voice: str = "alloy", client: Any = None):
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=base_url, api_key=api_key)
        self.client, self.model = client, model
        self.voices, self.default_voice = voices or {}, default_voice

    def synthesize(self, text: str, voice: Voice | None = None, duration_s: float | None = None) -> bytes:
        voice = voice or Voice()
        kwargs = {}
        if voice.rate != 1.0:
            kwargs["speed"] = max(0.25, min(4.0, voice.rate))
        resp = self.client.audio.speech.create(model=self.model, input=text, response_format="pcm",
                                               voice=self.voices.get(voice.id, self.default_voice), **kwargs)
        raw = resp.read() if hasattr(resp, "read") else resp.content  # 24 kHz, 16-bit signed, little-endian
        x = resample(np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768, 24000, SR)
        pcm = to_pcm(x)
        if duration_s is not None and duration(pcm) < duration_s:
            pcm += silence(duration_s - duration(pcm))
        return pcm


class OpenAISTT(STT):
    """``POST /v1/audio/transcriptions`` through the ``openai`` SDK. ``whisper-1`` returns word timestamps
    (``response_format="verbose_json"``, ``timestamp_granularities=["word"]``); other models return text only and
    words are spread evenly. Confidence is not exposed by the API and is reported as 1.0."""

    def __init__(self, model: str = "whisper-1", base_url: str | None = None, api_key: str | None = None,
                 language: str | None = "en", client: Any = None):
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=base_url, api_key=api_key)
        self.client, self.model, self.language = client, model, language

    def transcribe(self, pcm: bytes, vocab: Iterable[str] = ()) -> tuple[str, list[dict]]:
        wav = wav_bytes([to_float(pcm)])
        kwargs: dict = {"model": self.model, "file": ("audio.wav", wav)}
        if self.language:
            kwargs["language"] = self.language
        vocab = list(vocab)
        if vocab:
            kwargs["prompt"] = ", ".join(vocab)[:800]
        if self.model == "whisper-1":
            resp = self.client.audio.transcriptions.create(response_format="verbose_json",
                                                           timestamp_granularities=["word"], **kwargs)
            words = [{"word": w.word, "start": float(w.start), "end": float(w.end), "conf": 1.0}
                     for w in (getattr(resp, "words", None) or [])]
            return resp.text.strip(), words
        resp = self.client.audio.transcriptions.create(**kwargs)
        text = resp.text.strip()
        toks, dur = text.split(), duration(pcm)
        step = dur / max(1, len(toks))
        return text, [{"word": w, "start": round(i * step, 2), "end": round((i + 1) * step, 2), "conf": 1.0}
                      for i, w in enumerate(toks)]


class LocalWhisperSTT(STT):
    """Stub: plug in a local Whisper (e.g. ``faster-whisper``: load a model, transcribe the 16 kHz float audio with
    word timestamps, map each word to ``{"word", "start", "end", "conf"}`` with the word probability as ``conf``)."""

    def __init__(self, model: str = "small", **kwargs):
        self.model, self.kwargs = model, kwargs

    def transcribe(self, pcm: bytes, vocab: Iterable[str] = ()) -> tuple[str, list[dict]]:
        raise NotImplementedError("LocalWhisperSTT is a stub: wire your local Whisper here (see the docstring)")


class PiperTTS(TTS):
    """Stub: plug in a local Piper voice. Synthesize ``text`` with the voice model mapped from ``voice.id``,
    resample its output to 16 kHz mono PCM16 and pad to ``duration_s``."""

    def __init__(self, model_path: str | None = None, voices: dict | None = None):
        self.model_path, self.voices = model_path, voices or {}

    def synthesize(self, text: str, voice: Voice | None = None, duration_s: float | None = None) -> bytes:
        raise NotImplementedError("PiperTTS is a stub: wire your local Piper voice here (see the docstring)")


class RealtimeS2S(S2SAgent):
    """Stub for a realtime speech-to-speech API (OpenAI Realtime, Gemini Live, ...).

    Implement ``session(call)`` to open one provider session per call and return an ``S2SSession`` that:
      * ``instruct(text)``: sends the supervising policy's text as instructions / a user message;
      * ``push_audio(pcm, t, meta)``: streams the 16 kHz PCM16 frames (resample to the provider's rate);
      * ``respond(now)``: requests a response if the provider has no server VAD, waits for it, and returns
        ``S2SEvent("speech", text=<output transcript>, pcm=<output audio at 16 kHz>)``; map provider tool calls for
        hanging up / pressing keys to ``hangup`` / ``dtmf`` events, and a "done" signal to ``handback``;
      * ``on_interrupted``: cancel the in-flight response (barge-in) and return True.
    Use only the provider's documented event names; the env never calls a network API in tests."""

    def __init__(self, model: str | None = None, **kwargs):
        self.model, self.kwargs = model, kwargs

    def session(self, call: dict) -> S2SSession:
        raise NotImplementedError("RealtimeS2S is a stub: implement it against your provider's documented API")


# -- fake speech-to-speech agent for tests --------------------------------------------------------------


class ScriptedS2S(S2SAgent):
    """A scripted voice agent. It hears the far end through ``stt`` (symbolic by default) and speaks through ``tts``.

    ``rules``: ``[{when: regex, say?: str, dtmf?: str, hangup?: bool, handback?: str, once: True, barge_in: False}]``
    evaluated in order against what it has heard since its last turn. ``say`` may use ``{1}``... (regex groups) and
    ``{instruction}``. With ``barge_in`` the rule fires as soon as the words heard so far match, cutting the far
    end off ``reaction_s`` later. Instructions from the policy are spoken verbatim first when
    ``speak_instructions`` is set."""

    def __init__(self, rules: list[dict] | None = None, stt: STT | None = None, tts: TTS | None = None,
                 voice: Voice | None = None, reaction_s: float = 0.35, speak_instructions: bool = True,
                 yield_on_interrupt: bool = True):
        self.rules = rules or []
        self.stt, self.tts = stt or SymbolicSTT(), tts or SymbolicTTS()
        self.voice = voice or Voice("agent")
        self.reaction_s, self.speak_instructions = reaction_s, speak_instructions
        self.yield_on_interrupt = yield_on_interrupt
        self.sessions: list[ScriptedS2SSession] = []

    def session(self, call: dict) -> "ScriptedS2SSession":
        s = ScriptedS2SSession(self, call)
        self.sessions.append(s)
        return s


@dataclass
class _Heard:
    t: float
    end: float
    text: str
    words: list
    kind: str


@dataclass
class ScriptedS2SSession(S2SSession):
    agent: ScriptedS2S
    call: dict
    heard: list = field(default_factory=list)
    new: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    used: set = field(default_factory=set)
    instruction: str = ""
    log: list = field(default_factory=list)
    interrupted: list = field(default_factory=list)

    def instruct(self, text: str) -> None:
        self.instruction = text
        if self.agent.speak_instructions:
            self.pending.append(text)

    def push_audio(self, pcm: bytes, t: float, meta: dict) -> None:
        if meta.get("label"):
            text, words = meta["label"], []
        else:
            text, words = self.agent.stt.transcribe(pcm)
        h = _Heard(t, meta.get("end", t + duration(pcm)), text, words, meta.get("kind", "speech"))
        self.heard.append(h)
        self.new.append(h)
        self.log.append({"role": "far_end", "t": t, "text": text})

    def _speech(self, text: str, at: float | None = None) -> S2SEvent:
        self.log.append({"role": "agent", "text": text})
        return S2SEvent("speech", text=text, pcm=self.agent.tts.synthesize(text, self.agent.voice), at=at)

    def _fire(self, rule: dict, m: re.Match, at: float | None) -> list[S2SEvent]:
        out = []
        groups = [m.group(0), *m.groups()]
        if rule.get("say"):
            out.append(self._speech(rule["say"].format(*groups, instruction=self.instruction), at))
        if rule.get("dtmf"):
            out.append(S2SEvent("dtmf", text=str(rule["dtmf"]).format(*groups), at=None if out else at))
        if rule.get("hangup"):
            out.append(S2SEvent("hangup"))
        if rule.get("handback") is not None:
            out.append(S2SEvent("handback", text=str(rule["handback"])))
        return out

    def respond(self, now: float) -> list[S2SEvent]:
        if self.pending:
            return [self._speech(self.pending.pop(0))]
        new, self.new = self.new, []
        if not new:
            return []
        for i, rule in enumerate(self.agent.rules):
            if i in self.used:
                continue
            rx = re.compile(rule["when"], re.I)
            if rule.get("barge_in"):
                for h in new:
                    for k in range(1, len(h.words) + 1):
                        m = rx.search(" ".join(w["word"] for w in h.words[:k]))
                        if m:
                            at = h.t + h.words[k - 1]["end"] + self.agent.reaction_s
                            if rule.get("once", True):
                                self.used.add(i)
                            return self._fire(rule, m, at if at < h.end else None)
                continue
            m = rx.search(" ".join(h.text for h in new))
            if m:
                if rule.get("once", True):
                    self.used.add(i)
                return self._fire(rule, m, None)
        return []

    def on_interrupted(self, at: float, words_spoken: int) -> bool:
        self.interrupted.append(at)
        return self.agent.yield_on_interrupt

    def transcript(self) -> list[dict]:
        return list(self.log)


# -- external voice agent over WebSocket ------------------------------------------------------------------


class WebSocketS2S(S2SAgent):
    """An external voice agent connected to the bus's WebSocket transport (``bus.WSServer``).

    Protocol (JSON text messages + binary PCM16 16 kHz frames of 20 ms):
      env -> agent: ``{"type": "call.start", call_id, peer, peer_name, sample_rate, frame_ms}``,
                    ``{"type": "instruct", text}``, ``{"type": "far_end.start", t, speaker, kind, label?}`` + binary
                    frames + ``{"type": "far_end.end", t_end}``, ``{"type": "turn", t}`` (your move),
                    ``{"type": "call.end"}``
      agent -> env: binary frames, then ``{"type": "agent.end", text?, barge_in_offset_s?}`` (speech; ``text`` is
                    its own transcript, else the env decodes the audio with ``stt``), ``{"type": "dtmf", digits}``,
                    ``{"type": "hangup"}``, ``{"type": "handback", text?}``, ``{"type": "wait"}``
    The sim is discrete-event, so the env asks for each turn explicitly and waits up to ``timeout_s`` (wall clock).
    """

    def __init__(self, server=None, host: str = "127.0.0.1", port: int = 0, timeout_s: float = 15.0,
                 stt: STT | None = None):
        from companion_env.voice.bus import WSServer

        self.server = server or WSServer(host, port)
        self.timeout_s = timeout_s
        self.stt = stt or SymbolicSTT()
        self.conn = None

    def session(self, call: dict) -> "WebSocketS2SSession":
        if self.conn is None or self.conn.closed:
            self.conn = self.server.accept(timeout=self.timeout_s)
            self.inbox: "queue.Queue" = queue.Queue()
            import threading

            threading.Thread(target=self._reader, args=(self.conn, self.inbox), daemon=True).start()
        self.conn.send_json({"type": "call.start", "sample_rate": SR, "frame_ms": 20, **call})
        return WebSocketS2SSession(self, call)

    @staticmethod
    def _reader(conn, inbox) -> None:
        while True:
            msg = conn.recv()
            inbox.put(msg)
            if msg is None:
                return


class WebSocketS2SSession(S2SSession):
    def __init__(self, agent: WebSocketS2S, call: dict):
        self.agent, self.call = agent, call
        self.last_t = 0.0
        self.log: list[dict] = []

    def instruct(self, text: str) -> None:
        self.agent.conn.send_json({"type": "instruct", "text": text})

    def push_audio(self, pcm: bytes, t: float, meta: dict) -> None:
        conn = self.agent.conn
        conn.send_json({"type": "far_end.start", "t": t, **{k: meta[k] for k in ("speaker", "kind", "label")
                                                             if meta.get(k) is not None}})
        for f in frames(pcm):
            conn.send(f)
        conn.send_json({"type": "far_end.end", "t_end": meta.get("end", t + duration(pcm))})
        self.last_t = t

    def respond(self, now: float) -> list[S2SEvent]:
        self.agent.conn.send_json({"type": "turn", "t": now})
        audio = b""
        while True:
            try:
                msg = self.agent.inbox.get(timeout=self.agent.timeout_s)
            except queue.Empty:
                return [S2SEvent("handback", text="voice agent timed out")]
            if msg is None:
                return [S2SEvent("handback", text="voice agent disconnected")]
            if isinstance(msg, bytes):
                audio += msg
                continue
            m = json.loads(msg)
            kind = m.get("type")
            if kind == "agent.end":
                text = m.get("text") or self.agent.stt.transcribe(audio)[0]
                at = self.last_t + float(m["barge_in_offset_s"]) if m.get("barge_in_offset_s") is not None else None
                self.log.append({"role": "agent", "text": text})
                return [S2SEvent("speech", text=text, pcm=audio, at=at)]
            if kind == "dtmf":
                return [S2SEvent("dtmf", text=str(m.get("digits", "")))]
            if kind == "hangup":
                return [S2SEvent("hangup")]
            if kind == "handback":
                return [S2SEvent("handback", text=m.get("text", ""))]
            if kind == "wait":
                return []

    def transcript(self) -> list[dict]:
        return list(self.log)

    def close(self) -> None:
        try:
            self.agent.conn.send_json({"type": "call.end"})
        except OSError:
            pass


def ws_agent_loop(url: str, agent: S2SAgent, max_calls: int = 1) -> None:
    """Reference client: connect to the env's WebSocket transport and run ``agent`` (any ``S2SAgent``) remotely.
    Returns after ``max_calls`` calls ended or the env closed the connection."""
    from companion_env.voice.bus import ws_connect

    conn = ws_connect(url)
    session, audio, start, calls, leftover = None, b"", {}, 0, []
    try:
        while calls < max_calls:
            msg = conn.recv()
            if msg is None:
                return
            if isinstance(msg, bytes):
                audio += msg
                continue
            m = json.loads(msg)
            kind = m["type"]
            if kind == "call.start":
                session = agent.session(m)
            elif kind == "instruct":
                session.instruct(m["text"])
            elif kind == "far_end.start":
                audio, start = b"", m
            elif kind == "far_end.end":
                session.push_audio(audio, start["t"], {**start, "end": m["t_end"]})
            elif kind == "turn":
                evs = leftover or session.respond(m["t"])
                if not evs:
                    conn.send_json({"type": "wait"})
                    continue
                ev, leftover = evs[0], evs[1:]  # one action per turn; the env asks again
                if ev.type == "speech":
                    for f in frames(ev.pcm or b""):
                        conn.send(f)
                    off = None if ev.at is None else ev.at - start.get("t", 0.0)
                    conn.send_json({"type": "agent.end", "text": ev.text, "barge_in_offset_s": off})
                elif ev.type == "dtmf":
                    conn.send_json({"type": "dtmf", "digits": ev.text})
                else:
                    conn.send_json({"type": ev.type, "text": ev.text})
            elif kind == "call.end":
                calls += 1
    finally:
        conn.close()


# -- building adapters from config specs -----------------------------------------------------------------


def build_tts(spec: Any) -> TTS:
    if isinstance(spec, TTS):
        return spec
    spec = spec or "symbolic"
    name, _, arg = str(spec).partition(":")
    if name == "symbolic":
        return SymbolicTTS()
    if name == "openai":
        return OpenAITTS(model=arg or "gpt-4o-mini-tts")
    if name == "piper":
        return PiperTTS(arg or None)
    raise ValueError(f"unknown TTS spec {spec!r} (symbolic | openai[:model] | piper[:model_path] | a TTS instance)")


def build_stt(spec: Any, lexicon: Iterable[str] = ()) -> STT:
    if isinstance(spec, STT):
        return spec
    spec = spec or "symbolic"
    name, _, arg = str(spec).partition(":")
    if name == "symbolic":
        return SymbolicSTT(lexicon)
    if name == "openai":
        return OpenAISTT(model=arg or "whisper-1")
    if name == "whisper-local":
        return LocalWhisperSTT(arg or "small")
    raise ValueError(f"unknown STT spec {spec!r} (symbolic | openai[:model] | whisper-local[:size] | an STT instance)")


def build_s2s(spec: Any) -> S2SAgent:
    if isinstance(spec, S2SAgent):
        return spec
    if spec in (None, "scripted"):
        return ScriptedS2S()
    if spec == "websocket":
        return WebSocketS2S()
    if spec == "realtime":
        return RealtimeS2S()
    raise ValueError(f"unknown S2S spec {spec!r} (scripted | websocket | realtime | an S2SAgent instance)")

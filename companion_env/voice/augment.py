"""Seeded audio realism: callee voice variety, background noise at an SNR, phone-line codecs, packet loss.

Knobs (merged, later wins): built-in defaults < ``EnvConfig.voice["augment"]`` < task ``voice.augment`` <
persona ``behavior.call.voice`` < task ``voice.callees.<id>`` < ``EnvConfig.voice["force"]``::

  voice: f1 | f2 | m1 | m2 | neutral     # timbre (fundamental of the voiced hum under the speech symbols)
  accent: neutral | mild | strong        # detunes the codec tones: harder to decode, more so in noise
  rate: 1.0                              # speaking-rate multiplier on behavior.call.speech_wps (voice modes only)
  noise: {kind: none|white|kitchen|traffic|babble|cafe, snr_db: 15}   # at the callee: the agent hears it
  listener_noise: {kind, snr_db}         # around the callee while listening: degrades what the callee hears
  line: {codec: none|g711|amr_nb|gsm, packet_loss: 0.0, burst: 2.0}   # both directions, independent draws
  barge_in_p: 0.0                        # callee talks over a long agent utterance
  interjections: ["Sorry, what was that?", ...]
  silence: {p: 0.0, duration_s: [3, 8]}  # callee goes quiet before answering
  clarify_below: 0.45                    # callee asks "did you say X?" when a number decodes below this confidence

SNR is measured in the codec's band, per 50 Hz bin of a 20 ms frame (one speech tone's power over the noise power in
a bin), after mapping the nominal value with ``effective_snr`` so that the symbolic codec's word error rate tracks
what a real ASR shows at the same nominal SNR (about 0 at 20 dB, ~5% at 10 dB, most words wrong around 0 dB).
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from companion_env.voice.bus import FRAME, SR

VOICES = {"neutral": 150.0, "agent": 175.0, "f1": 210.0, "f2": 235.0, "m1": 105.0, "m2": 125.0}
ACCENTS = {"neutral": 0.0, "mild": 7.0, "strong": 15.0}  # Hz of tone detune (tones are 50 Hz apart)
NOISE_KINDS = ("none", "white", "kitchen", "traffic", "babble", "cafe")
CODECS = ("none", "g711", "amr_nb", "gsm")

TONE_AMP = 0.28  # amplitude of each of the two tones in a speech symbol (adapters.SymbolicTTS)
BAND = (500.0, 2800.0)  # where the symbolic codec's tones live; SNR is measured here

DEFAULTS: dict[str, Any] = {
    "voice": "neutral", "accent": "neutral", "rate": 1.0,
    "noise": {"kind": "none", "snr_db": 30.0}, "listener_noise": {"kind": "none", "snr_db": 30.0},
    "line": {"codec": "none", "packet_loss": 0.0, "burst": 2.0},
    "barge_in_p": 0.0, "interjections": ["Sorry, what was that?", "Wait, sorry, can you say that again?",
                                         "Hang on, sorry, what?"],
    "silence": {"p": 0.0, "duration_s": [3, 8]}, "clarify_below": 0.45,
}


@dataclass
class Voice:
    """A speaker's voice for TTS: timbre, accent and speaking rate."""
    id: str = "neutral"
    accent: str = "neutral"
    rate: float = 1.0

    @property
    def f0(self) -> float:
        return VOICES.get(self.id, 150.0 + (sum(map(ord, self.id)) % 9) * 12.0)

    @property
    def detune_hz(self) -> float:
        a = self.accent
        return float(a) if isinstance(a, (int, float)) else ACCENTS.get(a, 0.0)


@dataclass
class Augment:
    voice: Voice = field(default_factory=Voice)
    noise: dict = field(default_factory=lambda: dict(DEFAULTS["noise"]))
    listener_noise: dict = field(default_factory=lambda: dict(DEFAULTS["listener_noise"]))
    line: dict = field(default_factory=lambda: dict(DEFAULTS["line"]))
    barge_in_p: float = 0.0
    interjections: list = field(default_factory=lambda: list(DEFAULTS["interjections"]))
    silence: dict = field(default_factory=lambda: dict(DEFAULTS["silence"]))
    clarify_below: float = 0.45

    @classmethod
    def from_dict(cls, d: dict) -> "Augment":
        d = _merge(DEFAULTS, d or {})
        return cls(voice=Voice(str(d["voice"]), d["accent"], float(d["rate"])), noise=_noise(d["noise"]),
                   listener_noise=_noise(d["listener_noise"]), line=dict(d["line"]),
                   barge_in_p=float(d["barge_in_p"]), interjections=list(d["interjections"]),
                   silence=dict(d["silence"]), clarify_below=float(d["clarify_below"]))


def _noise(v) -> dict:
    if isinstance(v, str):
        return {"kind": v, "snr_db": 15.0}
    return {"kind": (v or {}).get("kind", "none"), "snr_db": float((v or {}).get("snr_db", 15.0))}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def resolve(sim, speaker: str | None, cfg: dict) -> Augment:
    """The merged augmentation profile of a far-end speaker (contact id, raw number or None)."""
    from companion_env.channels.calls import profile

    task_voice = getattr(sim.task, "voice", None) or {}
    layers = [cfg.get("augment") or {}, task_voice.get("augment") or {}]
    if speaker and sim.world.contact(speaker):
        layers.append(profile(sim, speaker)["cfg"].get("voice") or {})
    if speaker:
        layers.append((task_voice.get("callees") or {}).get(speaker) or {})
    layers.append(cfg.get("force") or {})
    d: dict = {}
    for layer in layers:
        d = _merge(d, layer)
    return Augment.from_dict(d)


# -- noise -----------------------------------------------------------------------------------------


def _bin_power(x: np.ndarray) -> float:
    """Mean noise power per 50 Hz bin inside BAND over 20 ms frames."""
    n = len(x) // FRAME
    if n == 0:
        return 0.0
    spec = np.abs(np.fft.rfft(x[:n * FRAME].reshape(n, FRAME), axis=1)) ** 2
    lo, hi = int(BAND[0] / 50), int(BAND[1] / 50) + 1
    return float(spec[:, lo:hi].mean())


def tone_bin_power(amp: float = TONE_AMP) -> float:
    return (amp * FRAME / 2) ** 2


def _bursts(n: int, rng: np.random.Generator, rate_hz: float, dur: tuple[float, float]) -> list[tuple[int, int]]:
    out, t = [], 0.0
    total = n / SR
    while True:
        t += rng.exponential(1.0 / rate_hz)
        if t >= total:
            return out
        d = rng.uniform(*dur)
        out.append((int(t * SR), min(n, int((t + d) * SR))))


def _shape(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def noise(kind: str, n: int, rng: np.random.Generator) -> np.ndarray:
    """Unscaled noise of a kind (n samples)."""
    t = np.arange(n) / SR
    if kind == "white" or n == 0:
        return rng.standard_normal(n)
    if kind == "traffic":
        brown = np.cumsum(rng.standard_normal(n))
        brown -= np.convolve(brown, np.ones(801) / 801, mode="same")  # rumble without DC drift
        brown = _shape(brown, 150, 4000)  # the handset's mic rolls off the deepest rumble
        x = brown / (np.std(brown) + 1e-9) + 0.5 * rng.standard_normal(n)
        x += 0.5 * np.sin(2 * np.pi * rng.uniform(150, 220) * t)  # engines
        for a, b in _bursts(n, rng, 0.25, (0.25, 0.8)):  # horns: harmonic tones right in the speech band
            f = rng.uniform(380, 480)
            seg = t[a:b] - t[a]
            x[a:b] += sum(0.6 / k * np.sin(2 * np.pi * f * k * seg) for k in (1, 2, 3))
        return x
    if kind == "kitchen":
        x = _shape(rng.standard_normal(n), 200, 6000) + 0.3 * np.sin(2 * np.pi * 100 * t)
        for a, b in _bursts(n, rng, 1.5, (0.02, 0.08)):  # clatter: decaying broadband bursts
            m = b - a
            x[a:b] += 6 * rng.standard_normal(m) * np.exp(-np.arange(m) / (0.01 * SR))
        for a, b in _bursts(n, rng, 0.3, (0.5, 1.5)):  # sizzle
            x[a:b] += 1.5 * _shape(rng.standard_normal(b - a), 2500, 7000)
        return x
    if kind in ("babble", "cafe"):
        # many talkers: speech-shaped noise with a syllabic envelope, plus a few voices that stand out
        x = _shape(rng.standard_normal(n), 200, 3500) * (1 + 0.6 * np.sin(2 * np.pi * rng.uniform(3, 5) * t))
        for _ in range(4):  # other voices: wandering tone pairs that look like speech to a decoder
            pos = 0
            while pos < n:
                m = int(rng.uniform(0.06, 0.15) * SR)
                seg = np.arange(min(m, n - pos)) / SR
                env = np.sin(np.pi * np.linspace(0, 1, len(seg))) * rng.uniform(0.05, 0.25)
                f1, f2 = rng.uniform(300, 1300), rng.uniform(1300, 3000)
                x[pos:pos + len(seg)] += env * (np.sin(2 * np.pi * f1 * seg) + 0.6 * np.sin(2 * np.pi * f2 * seg))
                pos += len(seg) + int(rng.uniform(0, 0.08) * SR)
        if kind == "cafe":
            x += 0.7 * noise("kitchen", n, rng)
        return x
    raise ValueError(f"unknown noise kind {kind!r} (one of {NOISE_KINDS})")


def effective_snr(snr_db: float) -> float:
    """Nominal SNR -> the codec's per-bin SNR. A tone decoder's error curve is much steeper than an ASR's (it goes
    from clean to garbage within ~6 dB), so nominal SNRs are compressed onto that range: nominal 20 dB ~ 0% WER,
    10 dB ~ 5%, 5 dB ~ 20%, 0 dB ~ 60%, -5 dB ~ 95% (white noise; babble and traffic horns are harder)."""
    return 9.0 + 0.35 * snr_db


def add_noise(x: np.ndarray, kind: str, snr_db: float, rng: np.random.Generator, calibrated: bool = True) -> np.ndarray:
    """Add ``kind`` noise at ``snr_db`` (nominal, see ``effective_snr``; ``calibrated=False``: per-bin SNR as is)."""
    if kind in (None, "none") or len(x) == 0:
        return x
    nz = noise(kind, len(x), rng)
    p = _bin_power(nz)
    if p <= 0:
        return x
    eff = effective_snr(snr_db) if calibrated else snr_db
    target = tone_bin_power() / (10 ** (eff / 10))
    return x + nz * math.sqrt(target / p)


# -- phone line ---------------------------------------------------------------------------------------


def phone_band(x: np.ndarray, lo: float = 300.0, hi: float = 3400.0) -> np.ndarray:
    """Telephone band-pass with gentle skirts (about -12 dB one octave outside the band)."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    g = np.ones_like(f)
    below, above = f < lo, f > hi
    g[below] = (np.maximum(f[below], 1.0) / lo) ** 2
    g[above] = (hi / f[above]) ** 4
    return np.fft.irfft(X * g, len(x))


def mulaw(x: np.ndarray, bits: int = 8, mu: float = 255.0) -> np.ndarray:
    y = np.sign(x) * np.log1p(mu * np.minimum(np.abs(x), 1.0)) / np.log1p(mu)
    levels = 2 ** (bits - 1) - 1
    y = np.round(y * levels) / levels
    return np.sign(y) * np.expm1(np.abs(y) * np.log1p(mu)) / mu


def _narrowband(x: np.ndarray, bits: int) -> np.ndarray:
    y = phone_band(x)[::2]  # 8 kHz
    y = mulaw(y, bits)
    up = np.repeat(y, 2)[:len(x)]
    if len(up) < len(x):
        up = np.pad(up, (0, len(x) - len(up)))
    return phone_band(up)  # removes the imaging above 4 kHz


def codec(x: np.ndarray, name: str, rng: np.random.Generator) -> np.ndarray:
    """Phone-line codec: ``g711`` (8 kHz, 8-bit mu-law), ``amr_nb`` / ``gsm`` (low bit rate: coarser quantisation,
    frame-wise gain wobble that smears 50 Hz neighbours, and coding noise)."""
    if name in (None, "none") or len(x) == 0:
        return x
    if name == "g711":
        return _narrowband(x, 8)
    if name in ("amr_nb", "gsm"):
        bits, coding_snr, wobble = (6, 16.0, 0.25) if name == "amr_nb" else (5, 15.5, 0.35)
        n = len(x) // FRAME * FRAME
        w = 1 - wobble + wobble * np.cos(2 * np.pi * np.arange(FRAME) / FRAME)
        y = x.copy()
        y[:n] = (x[:n].reshape(-1, FRAME) * w).reshape(-1)
        y = add_noise(y, "white", coding_snr, rng, calibrated=False)
        return _narrowband(y, bits)
    raise ValueError(f"unknown codec {name!r} (one of {CODECS})")


def packet_loss(n_frames: int, p: float, burst: float, rng: np.random.Generator) -> np.ndarray:
    """Gilbert-Elliott loss mask: stationary loss rate ``p``, mean burst length ``burst`` frames."""
    if p <= 0 or n_frames == 0:
        return np.zeros(n_frames, dtype=bool)
    p = min(p, 0.95)
    p_bg = 1.0 / max(1.0, burst)
    p_gb = p * p_bg / (1 - p)
    out = np.zeros(n_frames, dtype=bool)
    bad = rng.random() < p
    draws = rng.random(n_frames)
    for i in range(n_frames):
        out[i] = bad
        bad = (draws[i] >= p_bg) if bad else (draws[i] < p_gb)
    return out


def line_chain(aug: Augment, rng: np.random.Generator, noise_spec: dict | None = None):
    """The degradation chain for one utterance: noise at the source, then the line codec."""

    def chain(x: np.ndarray) -> np.ndarray:
        if noise_spec and noise_spec.get("kind") not in (None, "none"):
            x = add_noise(x, noise_spec["kind"], float(noise_spec.get("snr_db", 15)), rng)
        return codec(x, aug.line.get("codec", "none"), rng)

    return chain


def loss_mask(aug: Augment, n_frames: int, rng: np.random.Generator) -> np.ndarray:
    return packet_loss(n_frames, float(aug.line.get("packet_loss", 0.0)), float(aug.line.get("burst", 2.0)), rng)

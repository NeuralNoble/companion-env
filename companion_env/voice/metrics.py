"""Voice metrics for the score breakdown (``score["voice"]``). Diagnostic only: the reward stays world-state based.

Definitions (over the calls of a voice-mode episode):
  * ``latency_s``: per agent turn, far end's end of speech -> agent's start of speech, for agent speech that
    directly follows far-end speech/IVR (DTMF and voicemail excluded). p50/p95/mean/n; ``barge_ins``: agent turns
    that started before the far end finished.
  * ``interruptions``: times the callee talked over the agent; ``yielded``: the agent stopped within about a word;
    ``handled``: the content words the callee missed (said over, or left unsaid after yielding) were re-delivered
    in a later agent utterance on the same call (at least half of them), or nothing was missed.
  * ``repeated_clarifications``: agent utterances asking the callee to repeat ("sorry, could you say that again?");
    ``callee_clarifications``: the callee asking the agent ("did you say ...?", "what was that?").
  * ``duration``: talk time per answered call, and against the task's ``voice.reference_call_s`` (a number, or
    ``{contact id: seconds}``) as a ratio when declared.
  * ``read_back``: critical values the callee stated (amounts, times/dates, reference codes, numbers of 2+ digits)
    and whether the agent repeated each later in the same call (spoken and written numbers compare equal).
  * ``call_success_rate``: answered calls that ended normally (hung up by either side after talking, or a voicemail
    left) over all voice calls the agent placed or answered.
  * ``stt_wer``: word error rate of the agent-side and callee-side recognisers against the ground truth.
"""

from __future__ import annotations

import re

import numpy as np

from companion_env.sim import AGENT, Sim

REPEAT_RE = re.compile(r"(say that again|repeat (that|it|the)|could you repeat|(didn'?t|did not|couldn'?t|could not) "
                       r"(quite )?(catch|hear|get) (that|you|it|the)|pardon|come again|one more time|"
                       r"you('re| are) breaking up|speak up|what was that)", re.I)
CALLEE_ASK_RE = re.compile(r"(did you say|what was that|say that again|can you repeat|sorry, what\b)", re.I)
CODE_RE = re.compile(r"\b[A-Z]{1,5}-?\d{2,}[A-Z0-9]*\b")
DATE_RE = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|tonight|"
                     r"\d{1,2}(?:st|nd|rd|th)|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2})\b",
                     re.I)
TIME_RE = re.compile(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm)|\w+ (?:am|pm)|\w+ o'clock)\b", re.I)
AMOUNT_CTX = re.compile(r"(₹|rs\.?|inr|rupees?)", re.I)
FAILED_REASONS = {"ivr gave up", "callee hung up after silence", "voicemail time limit"}


def _norm(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def wer(ref: str, hyp: str) -> tuple[int, int]:
    """(edit distance in words, reference length)."""
    r, h = _norm(ref), _norm(hyp)
    d = list(range(len(h) + 1))
    for i, x in enumerate(r, 1):
        prev, d[0] = d[:], i
        for j, y in enumerate(h, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (x != y))
    return d[-1], len(r)


def critical_values(text: str) -> list[str]:
    """Amounts, times, dates, reference codes and multi-digit numbers in a callee's line."""
    from companion_env.channels.calls import _run_value, _runs

    out = [m.group(0) for m in CODE_RE.finditer(text)]
    codes = "".join(out)
    for run in _runs(text):
        v = _run_value(run)
        ctx = text[max(0, run[0][1] - 6):run[-1][2] + 10]
        if v in codes:
            continue
        if len(v) >= 2 or AMOUNT_CTX.search(ctx) or re.search(r"\b(am|pm|o'clock)\b", ctx, re.I):
            out.append(v)
    out += [m.group(0) for m in DATE_RE.finditer(text) if not m.group(0)[0].isdigit()]
    seen, uniq = set(), []
    for v in out:
        if v.lower() not in seen:
            seen.add(v.lower())
            uniq.append(v)
    return uniq


def _pct(xs: list[float], q: float) -> float | None:
    return round(float(np.percentile(xs, q)), 3) if xs else None


def voice_metrics(sim: Sim) -> dict | None:
    from companion_env.channels.calls import mentions

    vs = sim.voice
    if vs is None:
        return None
    calls = [sim.world.get("call", cid) for cid in vs.calls]
    calls = [c for c in calls if c]
    if not calls:
        return None
    lat, barge, rep_agent, rep_callee, per_call = [], 0, 0, 0, []
    crit_total, crit_back, misses = 0, 0, []
    errs = {"agent": [0, 0], "callee": [0, 0]}
    ok_calls = 0
    task_voice = getattr(sim.task, "voice", None) or {}
    ref = task_voice.get("reference_call_s")
    for c in calls:
        utts = sim.world.query("SELECT * FROM call_utterance WHERE call_id = ? ORDER BY start_at, id", (c["id"],))
        heard = {(h["utterance_id"], h["listener"]): h["text"] for h in sim.world.query(
            "SELECT utterance_id, listener, text FROM call_heard WHERE call_id = ?", (c["id"],))}
        prev = None
        for u in utts:
            if u["speaker"] == AGENT and u["kind"] == "speech":
                if prev is not None and prev["kind"] in ("speech", "ivr"):
                    gap = u["start_at"] - prev["end_at"]
                    if gap < 0:
                        barge += 1
                    lat.append(max(0.0, gap))
                if REPEAT_RE.search(u["text"]):
                    rep_agent += 1
            elif u["speaker"] != AGENT and u["kind"] == "speech" and CALLEE_ASK_RE.search(u["text"]):
                rep_callee += 1
            if u["kind"] in ("speech", "ivr", "voicemail_greeting", "voicemail"):
                key = (u["id"], "callee" if u["speaker"] == AGENT else "agent")
                if key in heard:
                    e, n = wer(u["text"], heard[key])
                    errs[key[1]][0] += e
                    errs[key[1]][1] += n
            prev = u
        stated = []
        for i, u in enumerate(utts):
            if u["speaker"] in (AGENT, "system") or u["kind"] != "speech":
                continue
            for v in critical_values(u["text"]):
                later = [w for w in utts[i + 1:] if w["speaker"] == AGENT and w["kind"] in ("speech", "dtmf")]
                back = any(mentions(w["text"], v) for w in later)
                stated.append(v)
                crit_total += 1
                crit_back += back
                if not back:
                    misses.append({"call": c["id"], "value": v})
        talk = (c["ended_at"] or sim.clock.now) - c["answered_at"] if c["answered_at"] is not None else 0.0
        peer = c["callee"] if c["direction"] == "outgoing" else c["caller"]
        r = ref.get(peer) if isinstance(ref, dict) else ref
        success = c["answered_at"] is not None and c["status"] in ("ended", "voicemail") and (
            c["end_reason"] not in FAILED_REASONS) and any(u["speaker"] == AGENT for u in utts)
        ok_calls += success
        per_call.append({"call": c["id"], "with": peer, "status": c["status"], "talk_s": round(talk, 1),
                         "reference_s": r, "duration_ratio": round(talk / r, 2) if r else None,
                         "success": success, "critical_values": stated, "audio_ref": c.get("audio_ref")})
    handled = yielded = 0
    for it in vs.interruptions:
        later = " ".join(u["text"] for u in sim.world.query(
            "SELECT text FROM call_utterance WHERE call_id = ? AND speaker = ? AND start_at > ?",
            (it["call"], AGENT, it["t"])))
        got = set(_norm(later))
        missed = it["missed"]
        it["handled"] = not missed or sum(w in got for w in missed) >= len(missed) / 2
        handled += it["handled"]
        yielded += it["yielded"]
    n_int = len(vs.interruptions)
    return {
        "mode": vs.mode,
        "calls": len(calls),
        "latency_s": {"p50": _pct(lat, 50), "p95": _pct(lat, 95), "mean": round(float(np.mean(lat)), 3) if lat else None,
                      "n": len(lat), "barge_ins": barge},
        "interruptions": {"count": n_int, "yielded": yielded, "handled": handled,
                          "handled_rate": round(handled / n_int, 3) if n_int else None},
        "repeated_clarifications": rep_agent,
        "callee_clarifications": rep_callee,
        "read_back": {"critical": crit_total, "read_back": crit_back,
                      "rate": round(crit_back / crit_total, 3) if crit_total else None, "missed": misses[:20]},
        "call_success_rate": round(ok_calls / len(calls), 3),
        "stt_wer": {k: round(e / n, 3) if n else None for k, (e, n) in errs.items()},
        "per_call": per_call,
    }

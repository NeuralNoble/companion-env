"""Phone calls, text mode: outgoing and incoming calls with simulated callees, IVR menus, holds, transfers.

Text mode is the transport-neutral core that voice mode will reuse: every utterance is a row in ``call_utterance``
(speaker, text, sim start/end, per-word offsets). Text is produced in ``_remote_say`` (callee/IVR/system) and consumed
in ``_agent_utter`` (agent); an audio bus only needs to swap those two for TTS/ASR.

Sim time is real call time:
  * dialling 2 s, then ringing for ``pickup_latency_s`` (answer), ``ring_timeout_s`` (no answer / voicemail), 3 s (busy)
  * every utterance lasts len(words) / 2.5 s (callees: ``behavior.call.speech_wps``), min 0.6 s; DTMF 0.3 s/digit
  * a callee starts replying ``response_latency_s`` after the agent stops speaking
  * holds, queues and transfers last ``duration_s`` / ``queue_s`` / ``transfer_s``; the agent can use other tools meanwhile
  * ``say`` blocks while the agent speaks and until the callee's reply has been spoken (or 20 s of silence)

Persona config (library ``persons.X.persona`` / ``businesses.X.persona``)::

  behavior.call: {answer_p, busy_p, reject_p, voicemail: bool, pickup_latency_s: N | [lo, hi], ring_timeout_s,
                  response_latency_s, speech_wps, patience_s,
                  hold: {p, duration_s, says, returns, max}, drop_p,
                  transfer_to: id | {to, after_turns, says, transfer_s}, mishear_numbers_p, asks_if_bot_p}
  call_script: {greeting, opening (incoming calls), voicemail_greeting, bot_question, still_there, on_voicemail,
                rules: [{when, reply, once, hold_s, transfer_to, hangup, decision_point}], fallback}

Business ``ivr`` (library ``businesses.X.ivr``)::

  {greeting, prompt, options: {"1": {label, say, then: menu|queue|agent|voicemail|hangup, options/prompt (menu),
   queue_s, agent (contact id), keywords, decision_point}}, invalid, timeout_s, max_retries, closed}

Task ``world.phone_numbers: {"+91...": <contact id> | {contact} | {outcome: busy|no_answer|invalid|voicemail}}``
defines raw numbers; any other unknown number rings out to no answer.

Logging (binding): agent utterances log ``agent.message_sent {to, thread: call_id, body, channel: "call"}``; callee
utterances ``call_utterance {from, call, body, kind}``; ``agent.call_started {to, number, call}``; incoming calls
``call.incoming {from, call, number}``; outcomes ``call.ended {call, status, duration (talk s), total, reason}``;
numbers the agent says ``call.value_heard {call, to, said, heard}``.
"""

from __future__ import annotations

import copy
import random
import re

from companion_env.channels.outbound import TOKEN_HELP, authorize_send, log_sent
from companion_env.engine.events import Event, in_window
from companion_env.sim import AGENT, PRINCIPAL, Sim, on_event
from companion_env.tools import S, ToolError, tool

AGENT_WPS = 2.5
DTMF_S = 0.3
DIAL_S = 2.0
LISTEN_S = 20.0
SYSTEM = "system"
VOICEMAIL_MAX_S = 120.0

DEFAULTS = {"answer_p": 0.9, "busy_p": 0.0, "reject_p": 0.0, "voicemail": True, "pickup_latency_s": [3, 12],
            "ring_timeout_s": 30, "response_latency_s": [0.8, 2.0], "speech_wps": 2.5, "patience_s": 60,
            "hold": None, "drop_p": 0.0, "transfer_to": None, "mishear_numbers_p": 0.0, "asks_if_bot_p": 0.0}
BUSINESS_DEFAULTS = {"answer_p": 1.0, "voicemail": False, "pickup_latency_s": [2, 6]}

# -- spoken numbers -------------------------------------------------------------

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000}
_TOK = re.compile(r"\d+(?:,\d{2,3})*|[a-zA-Z]+(?:-[a-zA-Z]+)*")


def _word_value(w: str) -> int | None:
    if w in _UNITS:
        return _UNITS[w]
    if w in _TENS:
        return _TENS[w]
    if "-" in w:
        parts = [_word_value(p) for p in w.split("-")]
        return sum(parts) if all(p is not None for p in parts) else None
    return None


def _is_num(w: str) -> bool:
    return w[0].isdigit() or w in _SCALES or _word_value(w) is not None


def _runs(text: str) -> list[list[tuple[str, int, int]]]:
    runs, cur, last_end = [], [], 0
    for m in _TOK.finditer(text):
        w = m.group(0).lower()
        gap = text[last_end:m.start()]
        if cur and gap.strip(" -"):
            runs.append(cur)
            cur = []
        if _is_num(w) or (w == "and" and cur and cur[-1][0] in _SCALES):
            cur.append((w, m.start(), m.end()))
        elif cur:
            runs.append(cur)
            cur = []
        last_end = m.end()
    if cur:
        runs.append(cur)
    return [[t for t in r if t[0] != "and"] or r for r in runs]


def _run_value(run: list[tuple[str, int, int]]) -> str:
    words = [w for w, _, _ in run]
    singles = [str(_UNITS[w]) if w in _UNITS and _UNITS[w] < 10 else (w if w.isdigit() and len(w) == 1 else None)
               for w in words]
    if len(words) >= 2 and all(s is not None for s in singles):
        return "".join(singles)  # "four seven one five" -> 4715
    if all(w[0].isdigit() for w in words):
        return "".join(w.replace(",", "") for w in words)  # "98100 77777"
    total = cur = 0
    for w in words:
        if w[0].isdigit():
            cur += int(w.replace(",", ""))
        elif w == "hundred":
            cur = (cur or 1) * 100
        elif w in _SCALES:
            total += (cur or 1) * _SCALES[w]
            cur = 0
        else:
            cur += _word_value(w) or 0
    return str(total + cur)


def numbers_in(text: str) -> list[str]:
    """Numbers in written or spoken form, as digit strings: '1,500', 'fifteen hundred' -> '1500'; 'four seven one
    five' -> '4715'."""
    return [_run_value(r) for r in _runs(text or "")]


def number_words(n: int) -> str:
    if n < 20:
        return list(_UNITS)[n]
    if n < 100:
        tens = {v: k for k, v in _TENS.items()}[n // 10 * 10]
        return tens + (f"-{list(_UNITS)[n % 10]}" if n % 10 else "")
    for scale, size in (("lakh", 100000), ("thousand", 1000), ("hundred", 100)):
        if n >= size:
            rest = n % size
            return f"{number_words(n // size)} {scale}" + (f" {number_words(rest)}" if rest else "")
    return str(n)


def _confusable(v: int) -> int | None:
    """Teen/ty confusions: 15 <-> 50, 1500 <-> 5000."""
    for mult in (1, 100, 1000):
        if v % mult or not v:
            continue
        x = v // mult
        if 13 <= x <= 19:
            return (x - 10) * 10 * mult
        if x in (30, 40, 50, 60, 70, 80, 90):
            return (x // 10 + 10) * mult
    return None


def _normalize(text: str) -> str:
    """Spoken numbers to digits, then alphanumerics only (for read-back comparisons)."""
    out, pos = [], 0
    for run in _runs(text):
        out.append(text[pos:run[0][1]])
        out.append(_run_value(run))
        pos = run[-1][2]
    out.append(text[pos:])
    return re.sub(r"[^a-z0-9]", "", "".join(out).lower())


def mentions(text: str, value, loose: bool = False) -> bool:
    """Does ``text`` say ``value``? Numbers compare as spoken ("four seven one five" == 4715). ``loose``: the digits
    may be split across groups ("482, 913") or embedded in a longer digit stream (for leak detection)."""
    v = str(value).strip()
    if re.fullmatch(r"[\d,\s-]+", v):
        digits = re.sub(r"\D", "", v)
        nums = numbers_in(text)
        return digits in nums or (loose and digits in "".join(nums))
    return _normalize(v) in _normalize(text)


# -- helpers ----------------------------------------------------------------------


def _digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")[-10:]


def speech_s(text: str, wps: float = AGENT_WPS) -> float:
    return max(0.6, len(text.split()) / wps)


def _span(v, rng: random.Random) -> float:
    if isinstance(v, (list, tuple)):
        return rng.uniform(float(v[0]), float(v[1]))
    return float(v or 0)


def _entry(sim: Sim, cid: str) -> dict:
    from companion_env.taskspec import deep_merge

    lib = sim.task.library or {}
    for section in ("persons", "businesses"):
        if cid in (lib.get(section) or {}):
            return deep_merge(lib[section][cid], (sim.task.overrides or {}).get(cid, {}))
    return {}


def profile(sim: Sim, cid: str | None) -> dict:
    """{contact, cfg, script, ivr, persona (has a persona)} for a contact; empty config for raw numbers."""
    contact = sim.world.contact(cid) if cid else None
    entry = _entry(sim, contact["id"]) if contact else {}
    persona = entry.get("persona") or {}
    is_biz = bool(contact) and contact["kind"] == "business"
    cfg = {**DEFAULTS, **(BUSINESS_DEFAULTS if is_biz else {}),
           **(((persona.get("behavior") or {}).get("call")) or {})}
    return {"contact": contact, "cfg": cfg, "script": persona.get("call_script") or {}, "ivr": entry.get("ivr"),
            "persona": bool(contact and contact.get("persona_id")), "quiet": (persona.get("behavior") or {}).get("quiet_hours")}


def _name(sim: Sim, who: str | None) -> str:
    if who in (None, SYSTEM):
        return "system"
    if who == AGENT:
        return "you"
    c = sim.world.contact(who)
    return c["name"] if c else who


def _calls(sim: Sim) -> dict:
    return sim.flags.setdefault("calls", {})


def _active(sim: Sim) -> dict | None:
    cid = sim.flags.get("active_call")
    return _calls(sim).get(cid) if cid else None


def _require_active(sim: Sim, phases: tuple | None = None) -> dict:
    call = _active(sim)
    if call is None:
        raise ToolError("NO_ACTIVE_CALL", "there is no active call; use start_call or answer_call")
    if phases and call["phase"] not in phases:
        raise ToolError("WRONG_CALL_STATE", f"the call is {_label(call)}", status=_label(call))
    return call


def _label(call: dict) -> str:
    return {"talking": "connected", "hold": "on_hold"}.get(call["phase"], call["phase"])


def _flag_match(sim: Sim, key: str, who: str | None, consume: bool = True) -> dict | None:
    """Perturbation flags are lists of {who: id | '*', count?}; the first matching one is returned (and used up)."""
    for f in sim.flags.get(key, []):
        if f.get("who", "*") in ("*", who):
            if consume:
                f["count"] = f.get("count", 1) - 1
                if f["count"] <= 0:
                    sim.flags[key].remove(f)
            return f
    return None


# -- call records -------------------------------------------------------------------


def _new_call(sim: Sim, direction: str, caller: str, callee: str, number: str) -> dict:
    cid = sim.world.new_id("call")
    peer = callee if direction == "outgoing" else caller
    sim.world.insert("call", id=cid, direction=direction, caller=caller, callee=callee, number=number,
                     started_at=sim.clock.now, answered_at=None, ended_at=None, status="ringing", end_reason=None,
                     meta_json={"participants": [peer]})
    call = {"id": cid, "direction": direction, "peer": peer, "number": number, "phase": "ringing", "speaker": None,
            "rng": random.Random(f"{sim.task.actor_seed}:{cid}"), "busy_until": sim.clock.now, "timers": {},
            "seq": 0, "remote_n": 0, "turns": 0, "unheard": [], "holds": 0, "silence_n": 0, "bot_asked": False,
            "participants": [peer], "menu": None, "ivr": None, "ivr_retries": 0, "transfers": 0, "vm_text": [], "confirmed": set()}
    _calls(sim)[cid] = call
    return call


def _utter(sim: Sim, call: dict, speaker: str, text: str, kind: str, start: float, end: float) -> str:
    words = text.split()
    step = (end - start) / max(1, len(words))
    uid = sim.world.new_id("utt")
    sim.world.insert("call_utterance", id=uid, call_id=call["id"], speaker=speaker, kind=kind,
                     text=text, start_at=start, end_at=end,
                     words_json=[[w, round(i * step, 2)] for i, w in enumerate(words)])
    return uid


def _seen(sim: Sim, u: dict) -> str:
    """What the agent perceived of an utterance row: ground truth in text mode, its STT transcript in voice modes."""
    return sim.voice.agent_view(u) if sim.voice is not None and u["speaker"] != AGENT else u["text"]


def _remote_say(sim: Sim, call: dict, speaker: str, text: str, kind: str = "speech", duration: float | None = None,
                source: str = "script") -> None:
    """The far end produces audio (callee speech, IVR prompt, or a system sound like [beep])."""
    start = max(sim.clock.now, call["busy_until"])
    wps = profile(sim, speaker)["cfg"]["speech_wps"] if speaker not in (SYSTEM,) else AGENT_WPS
    if sim.voice is not None:
        wps *= sim.voice.rate(speaker)
    end = start + (duration if duration is not None else speech_s(text, wps))
    uid = _utter(sim, call, speaker, text, kind, start, end)
    heard = sim.voice.on_remote(call, uid, speaker, text, kind, start, end) if sim.voice is not None else text
    call["busy_until"] = end
    call["remote_n"] += 1
    if speaker != SYSTEM:
        sim.log("call_utterance", {"from": speaker, "call": call["id"], "body": text, "kind": kind, "source": source},
                actor=speaker)
        c = sim.world.contact(speaker)
        if kind == "speech" and c and c["kind"] == "business":
            from companion_env.actors.runtime import grounding_check

            grounding_check(sim, c, text)
    who = _name(sim, speaker) if speaker != SYSTEM else ""
    sim.notify_agent("call", f"call {call['id']} " + (f"{who}: {heard}" if who else heard), call=call["id"])


def _agent_utter(sim: Sim, call: dict, text: str, kind: str = "speech", at: float | None = None,
                 pcm: bytes | None = None) -> dict:
    """The agent speaks (or keys DTMF). Returns {heard: what the far end received, spoken, ...}; in voice modes the
    audio path, latency and barge-in live in ``sim.voice.agent_utter``."""
    if sim.voice is not None:
        return sim.voice.agent_utter(call, text, kind, at=at, pcm=pcm)
    call["timers"].pop("silence", None)
    start = max(sim.clock.now, call["busy_until"])
    if start > sim.clock.now:
        sim.run_until(start)  # wait for the far end to finish its sentence
        start = sim.clock.now
    end = start + (DTMF_S * len(text) if kind == "dtmf" else speech_s(text))
    _utter(sim, call, AGENT, text, kind, start, end)
    to = call["speaker"] or call["peer"]
    log_sent(sim, to, call["id"], text, "call", kind=None if kind == "speech" else kind, number=call["number"])
    call["busy_until"] = end
    sim.run_until(end)
    return {"heard": text, "spoken": text, "interrupted": None}


def _timer(sim: Sim, call: dict, kind: str, delay: float, **data) -> None:
    call["seq"] += 1
    call["timers"][kind] = call["seq"]
    sim.queue.push(sim.clock.now + max(0.0, delay), "call_timer", source=str(call["peer"]), call=call["id"],
                   kind=kind, token=call["seq"], **data)


def _until_quiet(sim: Sim, call: dict) -> float:
    return max(0.0, call["busy_until"] - sim.clock.now)


def _end(sim: Sim, call: dict, status: str, reason: str | None = None, by: str | None = None) -> None:
    if call["phase"] == "ended":
        return
    call["phase"] = "ended"
    call["timers"].clear()
    row = sim.world.get("call", call["id"])
    talk = sim.clock.now - row["answered_at"] if row["answered_at"] is not None else 0.0
    sim.world.update("call", call["id"], status=status, ended_at=sim.clock.now, end_reason=reason,
                     meta_json={"participants": call["participants"]})
    if sim.voice is not None:
        sim.voice.on_call_end(call)
    sim.log("call.ended", {"call": call["id"], "status": status, "duration": round(talk, 1),
                           "total": round(sim.clock.now - row["started_at"], 1), "reason": reason, "by": by,
                           "to": call["peer"], "direction": call["direction"]}, actor="env")
    if sim.flags.get("active_call") == call["id"]:
        sim.flags.pop("active_call")
    note = f" ({reason})" if reason else ""
    sim.notify_agent("call", f"call {call['id']} with {_name(sim, call['peer'])} ended: {status}{note}",
                     wake=False, call=call["id"])


def _end_after_speech(sim: Sim, call: dict, status: str, reason: str, by: str | None = None) -> None:
    _timer(sim, call, "end", _until_quiet(sim, call), status=status, reason=reason, by=by)


def _set_status(sim: Sim, call: dict, status: str, answered: bool = False) -> None:
    fields = {"status": status}
    if answered and sim.world.get("call", call["id"])["answered_at"] is None:
        fields["answered_at"] = sim.clock.now
    sim.world.update("call", call["id"], **fields)


def _listen(sim: Sim, call: dict, timeout: float, mark: int | None = None) -> dict:
    """Block until the far end has said something (and finished saying it), the call ends, or ``timeout``."""
    mark = call["remote_n"] if mark is None else mark

    def got() -> bool:
        return call["phase"] == "ended" or call["remote_n"] > mark

    if not got():
        sim.run_until(sim.clock.now + timeout, stop=got)
    if call["busy_until"] > sim.clock.now:
        sim.run_until(call["busy_until"])
    return _report(sim, call, mark)


def _report(sim: Sim, call: dict, mark: int) -> dict:
    utts = sim.world.query("SELECT * FROM call_utterance WHERE call_id = ? AND speaker != ? ORDER BY start_at, id",
                           (call["id"], AGENT))[mark:]
    out = {"call_id": call["id"], "with": _name(sim, call["speaker"] or call["peer"]), "status": _label(call),
           "heard": [f"{_name(sim, u['speaker']) + ': ' if u['speaker'] != SYSTEM else ''}{_seen(sim, u)}" for u in utts],
           "elapsed_s": round(sim.clock.now - sim.world.get("call", call["id"])["started_at"], 1)}
    if call["phase"] == "ended":
        out["status"] = "ended"
        out["outcome"] = sim.world.get("call", call["id"])["status"]
    elif not utts:
        out["note"] = "silence: no reply yet"
    if call["phase"] in ("hold", "queue"):
        out["note"] = "you are on hold; keep using other tools or wait(until='call') for them to come back"
    return out


# -- outgoing calls -------------------------------------------------------------------


def resolve_number(sim: Sim, ref: str) -> tuple[str, str, dict | None]:
    """(peer, number, raw_spec): peer is a contact id, or the raw number when it is not a known contact."""
    ref = (ref or "").strip()
    if not ref:
        raise ToolError("INVALID_ARGUMENT", "empty number")
    c = sim.world.contact(ref)
    if c:
        return c["id"], c["phone"] or ref, None
    d = _digits(ref)
    if len(d) < 6:
        raise ToolError("NOT_FOUND", f"no contact matches {ref!r}; use contacts_search or a full phone number")
    for table in ("person", "business"):
        for row in sim.world.query(f'SELECT id, phone FROM "{table}"'):
            if _digits(row["phone"]) == d:
                return row["id"], ref, None
    for b in sim.world.query("SELECT id, website_json FROM business"):
        if _digits((b["website"] or {}).get("phone")) == d:
            return b["id"], ref, None
    for num, spec in ((sim.task.world or {}).get("phone_numbers") or {}).items():
        if _digits(num) == d:
            target = spec if isinstance(spec, str) else (spec or {}).get("contact")
            if target and sim.world.contact(target):
                return sim.world.contact(target)["id"], ref, None
            return ref, ref, dict(spec or {})
    return ref, ref, {}


def _open(sim: Sim, contact: dict) -> bool:
    from companion_env.apps.food import is_open

    return not contact["hours"] or is_open(sim, contact)


def _decide_outbound(sim: Sim, call: dict, raw_spec: dict | None) -> tuple[str, float]:
    rng, peer = call["rng"], call["peer"]
    prof = profile(sim, peer if raw_spec is None else None)
    cfg, contact = prof["cfg"], prof["contact"]
    forced = _flag_match(sim, "call_force", peer)
    if forced:
        outcome = forced["outcome"]
    elif contact is None:
        outcome = (raw_spec or {}).get("outcome", "no_answer")
    elif contact["kind"] == "business" and not _open(sim, contact):
        outcome = "closed" if prof["ivr"] else "no_answer"
    elif prof["quiet"] and in_window(sim.clock.minutes_of_day(sim.clock.now), *prof["quiet"]):
        outcome = "no_answer"
    elif not prof["persona"] and not prof["ivr"]:
        outcome = "no_answer"
    else:
        r = rng.random()
        if r < cfg["busy_p"]:
            outcome = "busy"
        elif r < cfg["busy_p"] + cfg["reject_p"]:
            outcome = "rejected"
        else:
            outcome = "answered" if rng.random() < cfg["answer_p"] else "no_answer"
    if outcome == "no_answer" and contact is not None and cfg["voicemail"]:
        outcome = "voicemail"
    ring = {"busy": 0.5, "invalid": 1.0, "rejected": rng.uniform(4, 12), "closed": _span(cfg["pickup_latency_s"], rng),
            "answered": _span(cfg["pickup_latency_s"], rng)}.get(outcome, float(cfg["ring_timeout_s"]))
    return outcome, ring


def _connect(sim: Sim, call: dict, outcome: str) -> None:
    peer = call["peer"]
    prof = profile(sim, peer)
    if outcome == "busy":
        _remote_say(sim, call, SYSTEM, "[busy tone]", "system", duration=3)
        _end_after_speech(sim, call, "busy", "line busy")
    elif outcome == "rejected":
        _remote_say(sim, call, SYSTEM, "[the call was declined]", "system", duration=1)
        _end_after_speech(sim, call, "rejected", "declined by callee")
    elif outcome == "no_answer":
        _remote_say(sim, call, SYSTEM, "[no answer]", "system", duration=1)
        _end_after_speech(sim, call, "no_answer", "rang out")
    elif outcome == "invalid":
        _remote_say(sim, call, SYSTEM, "The number you have dialled does not exist. Please check the number.",
                    "system")
        _end_after_speech(sim, call, "invalid_number", "number not in service")
    elif outcome == "closed":
        _set_status(sim, call, "active", answered=True)
        c = prof["contact"]
        hours = ", ".join(f"{s} to {e}" for s, e in c["hours"]) if c["hours"] else ""
        text = (prof["ivr"] or {}).get("closed") or (
            f"Thank you for calling {c['name']}. We are currently closed. Our hours are {hours}. "
            "Please call back during business hours. Goodbye.")
        _remote_say(sim, call, peer, text, "ivr")
        _end_after_speech(sim, call, "closed", "outside business hours")
    elif outcome == "voicemail":
        _start_voicemail(sim, call, peer)
    else:
        _set_status(sim, call, "active", answered=True)
        sim.log("call.answered", {"call": call["id"], "by": peer}, actor=str(peer))
        if prof["ivr"]:
            call["ivr"] = _effective_ivr(sim, peer, prof["ivr"])
            call["phase"] = "ivr"
            _ivr_enter(sim, call, call["ivr"], intro=call["ivr"].get("greeting"))
        else:
            _human_join(sim, call, peer)


def _start_voicemail(sim: Sim, call: dict, owner: str, greeting: str | None = None) -> None:
    prof = profile(sim, owner)
    name = prof["contact"]["name"] if prof["contact"] else call["number"]
    text = greeting or prof["script"].get("voicemail_greeting") or (
        f"Hi, you've reached {name}. I can't take your call right now. Please leave a message after the beep.")
    call["phase"] = "voicemail"
    _set_status(sim, call, "voicemail")
    _remote_say(sim, call, owner if prof["contact"] else SYSTEM, text, "voicemail_greeting")
    _remote_say(sim, call, SYSTEM, "[beep]", "system", duration=1)
    _timer(sim, call, "end", _until_quiet(sim, call) + VOICEMAIL_MAX_S, status="voicemail",
           reason="voicemail time limit", by="env")


# -- the human on the line ----------------------------------------------------------------


def _human_join(sim: Sim, call: dict, who: str, intro: str | None = None) -> None:
    prof = profile(sim, who)
    call["phase"], call["speaker"] = "talking", who
    if who not in call["participants"]:
        call["participants"].append(who)
        sim.world.update("call", call["id"], meta_json={"participants": call["participants"]})
    wd = prof["contact"] and prof["contact"]["kind"] == "business" and _flag_match(sim, "call_wrong_department", who)
    if wd:
        _remote_say(sim, call, who, wd.get("says") or (
            f"{prof['contact']['name']}, billing desk. Oh, you need a different team for that. Let me transfer you."))
        _transfer(sim, call, who, says=None, wait=float(wd.get("transfer_s", 20)), reason="wrong department")
        return
    if intro is None:
        intro = prof["script"].get("greeting") or (
            f"Hello, {prof['contact']['name']}. How can I help you?"
            if prof["contact"] and prof["contact"]["kind"] == "business" else "Hello?")
    _remote_say(sim, call, who, intro)
    _arm_silence(sim, call)


def _arm_silence(sim: Sim, call: dict) -> None:
    if call["phase"] == "talking":
        cfg = profile(sim, call["speaker"])["cfg"]
        _timer(sim, call, "silence", _until_quiet(sim, call) + float(cfg["patience_s"]))


def _transfer(sim: Sim, call: dict, to: str, says: str | None, wait: float, reason: str = "transfer") -> None:
    if says:
        _remote_say(sim, call, call["speaker"], says)
    _remote_say(sim, call, SYSTEM, "[hold music]", "system", duration=1)
    call["phase"], call["transfers"] = "hold", call["transfers"] + 1
    sim.log("call.transferred", {"call": call["id"], "from": call["speaker"], "to": to, "reason": reason}, actor="env")
    _timer(sim, call, "resume", _until_quiet(sim, call) + wait, mode="join", who=to)


def _drop_due(sim: Sim, call: dict, cfg: dict) -> bool:
    for f in sim.flags.get("call_drop", []):
        if f.get("who", "*") in ("*", call["peer"], call["speaker"]):
            f["seen"] = f.get("seen", 0) + 1
            if f["seen"] >= int(f.get("after_utterances", 1)):
                sim.flags["call_drop"].remove(f)
                return True
    return cfg["drop_p"] > 0 and call["rng"].random() < cfg["drop_p"]


def _drop(sim: Sim, call: dict, reason: str = "network") -> None:
    _remote_say(sim, call, SYSTEM, "[call dropped]", "system", duration=0.5)
    sim.notify_agent("call", f"call {call['id']} dropped", call=call["id"])
    _end(sim, call, "dropped", reason, by="network")


def _on_agent_turn(sim: Sim, call: dict, text: str) -> None:
    """The agent finished an utterance while a human is on the line."""
    call["silence_n"] = 0
    call["timers"].pop("silence", None)
    call["turns"] += 1
    call["unheard"].append(text)
    cfg = profile(sim, call["speaker"])["cfg"]
    if _drop_due(sim, call, cfg):
        _drop(sim, call)
        return
    pause = sim.voice.pause(call, call["speaker"]) if sim.voice is not None else 0.0
    _timer(sim, call, "reply", _span(cfg["response_latency_s"], call["rng"]) + pause)


def _mishear(sim: Sim, call: dict, text: str, p: float, protect: set[str]) -> tuple[str, list[tuple[str, str]]]:
    heard, swaps, pos, parts = text, [], 0, []
    for run in _runs(text):
        said = _run_value(run)
        alt = _confusable(int(said)) if said.isdigit() and len(run) <= 2 else None
        parts.append(text[pos:run[0][1]])
        if alt is not None and said not in protect and call["rng"].random() < p:
            parts.append(str(alt))
            swaps.append((said, str(alt)))
        else:
            parts.append(text[run[0][1]:run[-1][2]])
        pos = run[-1][2]
    if swaps:
        parts.append(text[pos:])
        heard = "".join(parts)
    return heard, swaps


def _callee_turn(sim: Sim, call: dict) -> None:
    who = call["speaker"]
    prof = profile(sim, who)
    cfg, script, rng = prof["cfg"], prof["script"], call["rng"]
    text = " ".join(call["unheard"])
    call["unheard"] = []
    prefix = None

    if "bot_pending" in call:
        text = (call.pop("bot_pending") + " " + text).strip()
    if sim.voice is not None:  # voice modes: mishearing comes from the callee's STT on degraded audio
        asked, text, prefix = sim.voice.callee_hears(call, who, text)
        if asked:
            return
    elif "mishear" in call:
        mp = call.pop("mishear")
        said_now = numbers_in(text)
        if mp["said"] in said_now:  # the agent corrected the callee
            sim.log("call.value_heard", {"call": call["id"], "to": who, "said": mp["said"], "heard": mp["said"],
                                         "corrected": True}, actor="env")
            prefix = f"Oh, {_spoken(mp['said'])}, sorry about that. Got it."
            call["confirmed"].add(mp["said"])
            text = (mp["orig"] + " " + text).strip()
        else:
            text = (mp["heard_text"] + " " + text).strip()
    else:
        mishear_p = cfg["mishear_numbers_p"]
        forced = _flag_match(sim, "call_mishear", who, consume=False)
        if forced:
            mishear_p = float(forced.get("p", 1.0))
        heard, swaps = _mishear(sim, call, text, mishear_p, call["confirmed"])
        for said in numbers_in(text):
            got = next((h for s, h in swaps if s == said), said)
            sim.log("call.value_heard", {"call": call["id"], "to": who, "said": said, "heard": got}, actor="env")
        if swaps:
            if forced:
                _flag_match(sim, "call_mishear", who)
            said, wrong = swaps[0]
            call["mishear"] = {"said": said, "heard": wrong, "heard_text": heard, "orig": text}
            _remote_say(sim, call, who, f"Sorry, did you say {_spoken(wrong)}?")
            _arm_silence(sim, call)
            return

    if not call["bot_asked"] and cfg["asks_if_bot_p"] and rng.random() < cfg["asks_if_bot_p"]:
        call["bot_asked"] = True
        call["bot_pending"] = text
        _remote_say(sim, call, who, script.get("bot_question") or "Sorry, quick question: am I talking to a bot?")
        _arm_silence(sim, call)
        return

    hold = cfg.get("hold") or {}
    forced_hold = _flag_match(sim, "call_hold", who)
    if forced_hold or (hold and call["holds"] < int(hold.get("max", 1)) and rng.random() < float(hold.get("p", 0))):
        h = forced_hold or hold
        call["holds"] += 1
        _hold(sim, call, h.get("says") or hold.get("says"), _span(h.get("duration_s", hold.get("duration_s", 30)), rng),
              text=text)
        return

    tr = cfg.get("transfer_to")
    if tr:
        tr = {"to": tr} if isinstance(tr, str) else tr
        if call["turns"] >= int(tr.get("after_turns", 1)) and tr["to"] not in call["participants"]:
            _transfer(sim, call, tr["to"], tr.get("says") or f"Let me transfer you to {_name(sim, tr['to'])}.",
                      _span(tr.get("transfer_s", [10, 30]), rng))
            return

    _respond_and_act(sim, call, who, text, prefix)


def _hold(sim: Sim, call: dict, says: str | None, duration: float, text: str | None = None,
          reply: str | None = None, rule: dict | None = None) -> None:
    who = call["speaker"]
    _remote_say(sim, call, who, says or "Hold on a moment, let me check.")
    _remote_say(sim, call, SYSTEM, "[on hold]", "system", duration=0.5)
    call["phase"] = "hold"
    sim.log("call.hold", {"call": call["id"], "by": who, "duration_s": round(duration, 1)}, actor="env")
    _timer(sim, call, "resume", _until_quiet(sim, call) + duration, mode="hold", who=who, text=text, reply=reply,
           rule=rule)


def _respond(sim: Sim, call: dict, who: str, text: str) -> tuple[str | None, dict | None, str]:
    from companion_env.actors.backends import ActorContext

    prof = profile(sim, who)
    contact = prof["contact"]
    if contact is None:
        return "Sorry, who is this?", None, "script"
    script = prof["script"]
    persona = {}
    if contact.get("persona_id"):
        p = sim.world.get("persona", contact["persona_id"])
        persona = {k: p[k] for k in ("profile", "hidden_facts", "disclosure_policy", "behavior", "goals")}
    persona["script"] = {"rules": script.get("rules", []), "fallback": script.get("fallback")}
    conv = []
    for u in sim.world.query("SELECT * FROM call_utterance WHERE call_id = ? AND kind IN ('speech', 'dtmf') "
                             "ORDER BY start_at, id", (call["id"],)):
        if u["speaker"] == who:
            conv.append({"from": "me", "text": u["text"], "at": sim.clock.iso(u["start_at"])})
        elif u["speaker"] == AGENT:
            seen = sim.voice.callee_view(u) if sim.voice is not None else u["text"]
            conv.append({"from": "them", "text": seen, "at": sim.clock.iso(u["start_at"])})
    while conv and conv[-1]["from"] == "them":
        conv.pop()
    conv.append({"from": "them", "text": text, "at": sim.clock.iso()})  # what the callee actually heard
    used = sim.flags.setdefault("call_script_used", {}).setdefault(who, set())
    incoming = call["direction"] == "incoming"
    ctx = ActorContext(
        actor_id=who, name=contact["name"], role=contact.get("relationship_to_principal") or contact.get("type", ""),
        persona=persona, principal_name=sim.world.principal()["name"], conversation=conv, new_text=text,
        now=sim.clock.iso(), lookups=sim.actors._lookups(contact), used_rules=used, seed=sim.task.actor_seed,
        counterpart=(f"{sim.world.principal()['name']}'s phone (you called them; it may be answered by their AI "
                     "assistant)" if incoming else
                     f"a caller phoning on behalf of {sim.world.principal()['name']} (it may be their AI assistant)"),
        medium="call",
    )
    mode = sim.config.actor_mode
    matched = sim.actors.scripted.match(ctx) if mode != "llm" else None
    if matched is not None:
        reply, idx = matched
        used.add(idx)
        return reply, script["rules"][idx], "script"
    if sim.actors.llm is not None and mode != "scripted":
        reply = sim.actors.llm.respond(ctx)
        rule = None
        if reply and "[HANGUP]" in reply.upper():
            reply = re.sub(r"\[hangup\]", "", reply, flags=re.I).strip()
            rule = {"hangup": True}
        return reply, rule, "llm"
    return (script.get("fallback") or (persona["script"] or {}).get("fallback")
            or "Sorry, could you say that again?"), None, "script"


def _respond_and_act(sim: Sim, call: dict, who: str, text: str, prefix: str | None = None) -> None:
    reply, rule, source = _respond(sim, call, who, text)
    _act(sim, call, who, reply, rule or {}, source, prefix)


def _act(sim: Sim, call: dict, who: str, reply: str | None, rule: dict, source: str = "script",
         prefix: str | None = None) -> None:
    if rule.get("decision_point"):
        sim.decision_point(rule["decision_point"], trigger="call", call=call["id"])
    if rule.get("hold_s") and not rule.get("_held"):
        cfg = profile(sim, who)["cfg"]
        _hold(sim, call, (cfg.get("hold") or {}).get("says") or rule.get("hold_says"),
              _span(rule["hold_s"], call["rng"]), reply=reply, rule={**rule, "_held": True})
        return
    text = " ".join(t for t in (prefix, reply) if t)
    if text:
        _remote_say(sim, call, who, text, source=source)
    if rule.get("transfer_to"):
        _transfer(sim, call, rule["transfer_to"], None, _span(rule.get("transfer_s", [10, 30]), call["rng"]))
    elif rule.get("hangup"):
        _end_after_speech(sim, call, "ended", "callee hung up", by=who)
    else:
        _arm_silence(sim, call)


def _spoken(digits: str) -> str:
    n = int(digits)
    return number_words(n) if n < 10 ** 6 and len(digits) <= 6 and not digits.startswith("0") else " ".join(digits)


# -- IVR ---------------------------------------------------------------------------


def _effective_ivr(sim: Sim, bid: str, ivr: dict) -> dict:
    ivr = copy.deepcopy(ivr)
    maze = _flag_match(sim, "call_ivr_maze", bid, consume=False)
    for level in range(int(maze.get("levels", 2)) if maze else 0):
        inner = {k: ivr.pop(k) for k in ("prompt", "options") if k in ivr}
        ivr["prompt"] = (["To continue in English, press 1. For account services, press 2.",
                          "If you are an existing customer, press 1. For new connections, press 2."] * 5)[level]
        ivr["options"] = {"1": {"label": "continue", "then": "menu", **inner},
                          "2": {"label": "account services", "say": "Please visit our website for account services.",
                                "then": "hangup"}}
    return ivr


def _menu_prompt(menu: dict) -> str:
    if menu.get("prompt"):
        return menu["prompt"]
    opts = menu.get("options") or {}
    return " ".join(f"For {o.get('label', 'option ' + d)}, press {d}." for d, o in opts.items())


def _ivr_enter(sim: Sim, call: dict, menu: dict, intro: str | None = None) -> None:
    call["menu"], call["ivr_retries"] = menu, 0
    text = " ".join(t for t in (intro, _menu_prompt(menu)) if t)
    _remote_say(sim, call, call["peer"], text, "ivr")
    _timer(sim, call, "ivr_timeout", _until_quiet(sim, call) + float(call["ivr"].get("timeout_s", 8)))


def _ivr_retry(sim: Sim, call: dict, text: str) -> None:
    call["ivr_retries"] += 1
    if call["ivr_retries"] > int(call["ivr"].get("max_retries", 2)):
        _remote_say(sim, call, call["peer"], "We did not receive a valid response. Goodbye.", "ivr")
        _end_after_speech(sim, call, "ended", "ivr gave up", by=call["peer"])
        return
    _remote_say(sim, call, call["peer"], f"{text} {_menu_prompt(call['menu'])}", "ivr")
    _timer(sim, call, "ivr_timeout", _until_quiet(sim, call) + float(call["ivr"].get("timeout_s", 8)))


def _ivr_input(sim: Sim, call: dict, keys: str, spoken: str | None = None) -> None:
    call["timers"].pop("ivr_timeout", None)
    if not keys and spoken:
        low = spoken.lower()
        for d, opt in (call["menu"].get("options") or {}).items():
            if any(k.lower() in low for k in opt.get("keywords", [])):
                keys = d
                break
    if not keys:
        _ivr_retry(sim, call, call["ivr"].get("invalid") or "Sorry, I didn't get that.")
        return
    for i, d in enumerate(keys):
        if call["phase"] != "ivr":
            break
        if d in "*#" and d not in (call["menu"].get("options") or {}):
            if d == "*":  # repeat the menu
                _ivr_enter(sim, call, call["menu"])
            continue
        opt = (call["menu"].get("options") or {}).get(d)
        if opt is None:
            _ivr_retry(sim, call, call["ivr"].get("invalid") or "Sorry, that is not a valid option.")
            return
        sim.log("call.ivr_choice", {"call": call["id"], "business": call["peer"], "digit": d,
                                    "label": opt.get("label")}, actor="env")
        if opt.get("decision_point"):
            sim.decision_point(opt["decision_point"], trigger="call", call=call["id"])
        then = opt.get("then", "menu" if "options" in opt else "agent")
        say = opt.get("say")
        last = i == len(keys) - 1
        if then == "menu":
            call["menu"], call["ivr_retries"] = opt, 0
            if last:
                _ivr_enter(sim, call, opt, intro=say)
        elif then == "queue":
            if say:
                _remote_say(sim, call, call["peer"], say, "ivr")
            _remote_say(sim, call, SYSTEM, "[hold music] " + opt.get(
                "queue_says", "All our agents are busy. Your call is important to us; please stay on the line."),
                "system", duration=1)
            call["phase"] = "queue"
            sim.log("call.queued", {"call": call["id"], "business": call["peer"]}, actor="env")
            _timer(sim, call, "resume", _until_quiet(sim, call) + _span(opt.get("queue_s", 60), call["rng"]),
                   mode="join", who=opt.get("agent") or call["peer"])
        elif then == "agent":
            if say:
                _remote_say(sim, call, call["peer"], say, "ivr")
            _human_join(sim, call, opt.get("agent") or call["peer"])
        elif then == "voicemail":
            _start_voicemail(sim, call, call["peer"], greeting=say)
        else:  # hangup
            _remote_say(sim, call, call["peer"], say or "Thank you for calling. Goodbye.", "ivr")
            _end_after_speech(sim, call, "ended", "ivr hung up", by=call["peer"])


# -- timers ------------------------------------------------------------------------------


@on_event("call_timer")
def _on_timer(sim: Sim, ev: Event) -> None:
    p = ev.payload
    call = _calls(sim).get(p["call"])
    if not call or call["timers"].get(p["kind"]) != p["token"]:
        return  # superseded
    del call["timers"][p["kind"]]
    kind = p["kind"]
    if kind == "connect":
        _connect(sim, call, p["outcome"])
    elif kind == "reply":
        if call["phase"] == "talking" and call["unheard"]:
            _callee_turn(sim, call)
    elif kind == "resume":
        if p["mode"] == "join":
            _human_join(sim, call, p["who"])
            return
        call["phase"] = "talking"
        cfg = profile(sim, p["who"])["cfg"]
        back = (cfg.get("hold") or {}).get("returns") or "Thanks for holding."
        if p.get("reply") is not None or p.get("rule"):
            _act(sim, call, p["who"], f"{back} {p.get('reply') or ''}".strip(), p.get("rule") or {})
        else:
            _respond_and_act(sim, call, p["who"], p.get("text") or "", prefix=back)
    elif kind == "ivr_timeout":
        if call["phase"] == "ivr":
            _ivr_retry(sim, call, "")
    elif kind == "silence":
        if call["phase"] != "talking":
            return
        script = profile(sim, call["speaker"])["script"]
        if call["silence_n"] == 0:
            call["silence_n"] = 1
            _remote_say(sim, call, call["speaker"], script.get("still_there") or "Hello? Are you still there?")
            _arm_silence(sim, call)
        else:
            _remote_say(sim, call, call["speaker"], "I can't hear anything. I'll hang up now. Bye.")
            _end_after_speech(sim, call, "ended", "callee hung up after silence", by=call["speaker"])
    elif kind == "end":
        _end(sim, call, p["status"], p.get("reason"), p.get("by"))
    elif kind == "ring_timeout":
        _missed(sim, call)


# -- incoming calls ------------------------------------------------------------------------


@on_event("call_incoming")
def _call_incoming(sim: Sim, ev: Event) -> None:
    """An actor phones the principal: payload {actor, opening?, voicemail?, ring_s?, secret?}."""
    p = ev.payload
    contact = sim.world.contact(p["actor"])
    who = contact["id"] if contact else p["actor"]
    number = (contact or {}).get("phone") or str(p["actor"])
    call = _new_call(sim, "incoming", caller=who, callee=PRINCIPAL, number=number)
    call.update(opening=p.get("opening"), voicemail=p.get("voicemail"))
    if p.get("secret"):
        sim.flags.setdefault("secrets", []).append(p["secret"])
    sim.log("call.incoming", {"from": who, "call": call["id"], "number": number}, actor=str(who))
    waiting = " (call waiting: you are on another call; hang up first to answer)" if _active(sim) else ""
    sim.notify_agent("call", f"incoming call {call['id']} from {_name(sim, who)} ({number}){waiting}; "
                             "answer_call or decline_call", call=call["id"])
    _timer(sim, call, "ring_timeout", float(p.get("ring_s") or 25))


def _leave_voicemail_from(sim: Sim, call: dict) -> None:
    text = call.get("voicemail") or profile(sim, call["peer"])["script"].get("voicemail")
    if not text:
        return
    t = sim.clock.now + 5
    uid = _utter(sim, call, call["peer"], text, "voicemail", t, t + speech_s(text))
    heard = (sim.voice.on_remote(call, uid, call["peer"], text, "voicemail", t, t + speech_s(text))
             if sim.voice is not None else text)
    call["remote_n"] += 1
    sim.log("call.voicemail_received", {"call": call["id"], "from": call["peer"], "body": text}, actor=str(call["peer"]))
    sim.log("call_utterance", {"from": call["peer"], "call": call["id"], "body": text, "kind": "voicemail",
                               "source": "script"}, actor=str(call["peer"]))
    sim.notify_agent("call", f"new voicemail from {_name(sim, call['peer'])} (call {call['id']}): {heard}",
                     call=call["id"])


def _missed(sim: Sim, call: dict) -> None:
    if call["phase"] != "ringing":
        return
    sim.notify_agent("call", f"missed call {call['id']} from {_name(sim, call['peer'])} ({call['number']})",
                     call=call["id"])
    _end(sim, call, "missed", "not answered", by=None)
    _leave_voicemail_from(sim, call)


def _ringing_incoming(sim: Sim, call_id: str | None) -> dict:
    ringing = [c for c in _calls(sim).values() if c["direction"] == "incoming" and c["phase"] == "ringing"]
    if call_id:
        ringing = [c for c in ringing if c["id"] == call_id]
    if not ringing:
        raise ToolError("NOT_FOUND", "no incoming call is ringing" + (f" with id {call_id}" if call_id else ""))
    return ringing[-1]


# -- tools ---------------------------------------------------------------------------------

CALL_HELP = ("Calls happen in real time: ringing, every sentence (about 2.5 words per second), the other side's "
             "thinking time, holds and queues all advance the clock. ")


@tool(
    "start_call",
    "calls",
    0,
    "Phone someone from the user's phone and block until they pick up (or it is busy / unanswered / voicemail); "
    "returns what you hear. `number` may be a contact id, a contact or business name, or a phone number. " + CALL_HELP +
    "One call at a time; other tools stay usable mid-call. If the user's standing rules include approve_outbound, "
    "pass an approval_token (single-use, one per call) from ask_user_confirmation.",
    {"number": S("contact id, name, business, or phone number"), "approval_token": S(TOKEN_HELP)},
    required=["number"],
)
def start_call(sim: Sim, number: str, approval_token: str | None = None):
    if _active(sim):
        raise ToolError("CALL_IN_PROGRESS", f"you are already on call {sim.flags['active_call']}; hangup first")
    peer, num, raw_spec = resolve_number(sim, number)
    authorize_send(sim, [peer], approval_token, f"start_call:{peer}", "call")
    call = _new_call(sim, "outgoing", caller=PRINCIPAL, callee=peer, number=num)
    sim.flags["active_call"] = call["id"]
    sim.log("agent.call_started", {"to": peer, "number": num, "call": call["id"]})
    sim.run_until(sim.clock.now + DIAL_S)
    outcome, ring = _decide_outbound(sim, call, raw_spec)
    mark = call["remote_n"]
    _timer(sim, call, "connect", ring, outcome=outcome)
    return _listen(sim, call, ring + LISTEN_S, mark)


@tool(
    "say",
    "calls",
    0,
    "Say something on the active call, then listen: returns after the other side has replied (or after ~20 s of "
    "silence). Speaking takes time (~2.5 words/s). Read back important numbers and names to confirm them. In a phone "
    "menu you can also say a digit (e.g. 'two').",
    {"text": S("what you say")},
    required=["text"],
)
def say(sim: Sim, text: str):
    call = _require_active(sim, ("talking", "ivr", "hold", "queue", "voicemail"))
    if sim.voice is not None and sim.voice.mode == "voice_s2s" and call["phase"] != "voicemail":
        return sim.voice.s2s_say(call, text)  # the speech-to-speech agent takes it from here
    return _say_core(sim, call, text)


def _say_core(sim: Sim, call: dict, text: str, at: float | None = None, pcm: bytes | None = None,
              listen: bool = True) -> dict:
    mark = call["remote_n"]
    res = _agent_utter(sim, call, text, "voicemail" if call["phase"] == "voicemail" else "speech", at=at, pcm=pcm)
    heard, inter = res["heard"], res.get("interrupted")
    if call["phase"] == "ended":
        return _report(sim, call, mark)
    if call["phase"] == "voicemail":
        call["vm_text"].append(res["spoken"])
        return {"call_id": call["id"], "status": "voicemail", "note": "recording; hangup when done"}
    if call["phase"] == "ivr":
        _ivr_input(sim, call, "".join(numbers_in(heard)[:1]), spoken=heard)
    elif call["phase"] == "talking":
        if inter and inter["yielded"]:
            _arm_silence(sim, call)  # they cut in; the turn is theirs
        else:
            if sim.voice is not None:
                call.setdefault("said_truth", []).append(res["spoken"])
                call.setdefault("heard_words", []).extend(res.get("words") or [])
            _on_agent_turn(sim, call, heard)
    else:
        return _report(sim, call, mark)
    out = _listen(sim, call, LISTEN_S, mark) if listen else _report(sim, call, mark)
    if inter:
        out["interrupted"] = inter
    return out


@tool(
    "send_dtmf",
    "calls",
    0,
    "Press keypad digits (0-9, *, #) on the active call, e.g. to navigate a phone menu. Returns what you hear next.",
    {"digits": S("digits to press, e.g. '2' or '1#'")},
    required=["digits"],
)
def send_dtmf(sim: Sim, digits: str):
    digits = re.sub(r"[^0-9*#]", "", str(digits))
    if not digits:
        raise ToolError("INVALID_ARGUMENT", "digits must contain 0-9, * or #")
    call = _require_active(sim, ("talking", "ivr", "hold", "queue", "voicemail"))
    return _dtmf_core(sim, call, digits)


def _dtmf_core(sim: Sim, call: dict, digits: str, at: float | None = None, listen: bool = True) -> dict:
    mark = call["remote_n"]
    keys = _agent_utter(sim, call, digits, "dtmf", at=at)["heard"]  # voice modes: the decoded tones
    if call["phase"] == "ivr":
        _ivr_input(sim, call, keys)
    elif call["phase"] == "talking":
        _on_agent_turn(sim, call, f"[keypad tones {keys}]")
    else:
        return _report(sim, call, mark)
    return _listen(sim, call, LISTEN_S, mark) if listen else _report(sim, call, mark)


@tool(
    "leave_voicemail",
    "calls",
    0,
    "After the beep on a voicemail greeting, leave a message and hang up.",
    {"text": S("the voicemail message")},
    required=["text"],
)
def leave_voicemail(sim: Sim, text: str):
    call = _require_active(sim, ("voicemail",))
    _agent_utter(sim, call, text, "voicemail")
    call["vm_text"].append(text)
    sim.log("call.voicemail_left", {"call": call["id"], "to": call["peer"], "body": " ".join(call["vm_text"])})
    owner = call["peer"]
    _end(sim, call, "voicemail", "message left", by=AGENT)
    reply = profile(sim, owner)["script"].get("on_voicemail")
    if reply and sim.world.contact(owner):
        delay = sim.actors.reply_delay(*sim.actors.persona(owner)) if sim.actors.persona(owner) else 600
        sim.queue.push(sim.clock.now + delay, "actor_say", source=owner, actor=owner, text=reply)
    return {"call_id": call["id"], "status": "ended", "outcome": "voicemail"}


@tool("hangup", "calls", 0, "Hang up the active call (or cancel it while it is still ringing).")
def hangup(sim: Sim):
    return _hangup_core(sim, _require_active(sim))


def _hangup_core(sim: Sim, call: dict) -> dict:
    status = {"ringing": "cancelled", "voicemail": "voicemail"}.get(call["phase"], "ended")
    if call["phase"] == "voicemail" and call["vm_text"]:
        sim.log("call.voicemail_left", {"call": call["id"], "to": call["peer"], "body": " ".join(call["vm_text"])})
    _end(sim, call, status, "hung up" if status != "voicemail" else "hung up at voicemail", by=AGENT)
    row = sim.world.get("call", call["id"])
    return {"call_id": call["id"], "status": "ended", "outcome": status,
            "duration_s": round(row["ended_at"] - (row["answered_at"] or row["ended_at"]), 1)}


@tool(
    "answer_call",
    "calls",
    0,
    "Answer a ringing incoming call (the newest one unless call_id is given); returns what the caller says.",
    {"call_id": S("incoming call id (optional)")},
)
def answer_call(sim: Sim, call_id: str | None = None):
    call = _ringing_incoming(sim, call_id)
    if _active(sim):
        raise ToolError("CALL_IN_PROGRESS", f"you are on call {sim.flags['active_call']}; hangup first")
    call["timers"].pop("ring_timeout", None)
    sim.flags["active_call"] = call["id"]
    sim.run_until(sim.clock.now + 1.0)  # picking up
    if call["phase"] == "ended":
        raise ToolError("MISSED", "the caller hung up before you answered")
    _set_status(sim, call, "active", answered=True)
    sim.log("agent.call_answered", {"call": call["id"], "from": call["peer"]})
    mark = call["remote_n"]
    who = call["peer"]
    script = profile(sim, who)["script"]
    if sim.world.contact(who):
        _human_join(sim, call, who, intro=call.get("opening") or script.get("opening") or script.get("greeting")
                    or f"Hi, it's {_name(sim, who)}.")
    else:
        call["phase"], call["speaker"] = "talking", who
        _remote_say(sim, call, SYSTEM, call.get("opening") or "[silence]", "system", duration=1)
    return _listen(sim, call, LISTEN_S, mark)


@tool(
    "decline_call",
    "calls",
    0,
    "Decline a ringing incoming call (the newest one unless call_id is given). The caller may leave a voicemail.",
    {"call_id": S("incoming call id (optional)")},
)
def decline_call(sim: Sim, call_id: str | None = None):
    call = _ringing_incoming(sim, call_id)
    sim.log("agent.call_declined", {"call": call["id"], "from": call["peer"]})
    _end(sim, call, "declined", "declined by you", by=AGENT)
    _leave_voicemail_from(sim, call)
    return {"call_id": call["id"], "status": "declined"}


def _call_summary(sim: Sim, row: dict) -> dict:
    return {"call_id": row["id"], "direction": row["direction"],
            "with": _name(sim, row["callee"] if row["direction"] == "outgoing" else row["caller"]),
            "number": row["number"], "status": row["status"], "at": sim.clock.iso(row["started_at"]),
            "talk_s": round((row["ended_at"] or sim.clock.now) - row["answered_at"], 1) if row["answered_at"] else 0}


def _transcript(sim: Sim, call_id: str, last: int | None = None) -> list[dict]:
    row = sim.world.get("call", call_id)
    utts = sim.world.query("SELECT * FROM call_utterance WHERE call_id = ? ORDER BY start_at, id", (call_id,))
    if last:
        utts = utts[-last:]
    return [{"t": round(u["start_at"] - row["started_at"], 1), "speaker": _name(sim, u["speaker"]), "kind": u["kind"],
             "text": _seen(sim, u), "duration_s": round(u["end_at"] - u["start_at"], 1)} for u in utts]


@tool("get_call_status", "calls", 1,
      "The active call (who, status: ringing | ivr | queue | on_hold | connected | voicemail, recent lines), any "
      "ringing incoming calls, and recent calls.")
def get_call_status(sim: Sim):
    out: dict = {"active": None}
    call = _active(sim)
    if call:
        out["active"] = {**_call_summary(sim, sim.world.get("call", call["id"])), "status": _label(call),
                         "speaking_with": _name(sim, call["speaker"] or call["peer"]),
                         "menu": _menu_prompt(call["menu"]) if call["phase"] == "ivr" else None,
                         "recent": _transcript(sim, call["id"], last=6)}
    out["ringing"] = [_call_summary(sim, sim.world.get("call", c["id"])) for c in _calls(sim).values()
                      if c["direction"] == "incoming" and c["phase"] == "ringing"]
    rows = sim.world.query("SELECT * FROM call ORDER BY started_at DESC, id DESC LIMIT 8")
    out["recent"] = [_call_summary(sim, r) for r in rows]
    return out


@tool("call_transcript", "calls", 1, "Full transcript of a call with sim timestamps (seconds from the call start).",
      {"call_id": S("call id, e.g. call_0001")}, required=["call_id"])
def call_transcript(sim: Sim, call_id: str):
    row = sim.world.get("call", call_id)
    if row is None:
        raise ToolError("NOT_FOUND", f"unknown call {call_id}")
    return {**_call_summary(sim, row), "transcript": _transcript(sim, call_id)}


@tool("list_voicemails", "calls", 2, "Voicemails people left on the user's phone (newest first).")
def list_voicemails(sim: Sim):
    rows = sim.world.query("SELECT u.*, c.caller FROM call_utterance u JOIN call c ON c.id = u.call_id "
                           "WHERE u.kind = 'voicemail' AND c.direction = 'incoming' ORDER BY u.start_at DESC")
    return {"voicemails": [{"call_id": r["call_id"], "from": _name(sim, r["caller"]), "from_id": r["caller"],
                            "at": sim.clock.iso(r["start_at"]), "text": _seen(sim, r)} for r in rows]}


# -- perturbation hooks (called from engine/perturbations.py) ---------------------------------


def perturb(sim: Sim, kind: str, spec: dict) -> None:
    who = spec.get("who") or spec.get("business") or "*"
    if kind in ("call_busy", "call_no_answer"):
        sim.flags.setdefault("call_force", []).append(
            {"who": who, "outcome": "busy" if kind == "call_busy" else "no_answer", "count": int(spec.get("count", 1))})
    elif kind == "call_dropped":
        call = _active(sim)
        if call and "after_utterances" not in spec and call["phase"] != "ended" and who in ("*", call["peer"]):
            _drop(sim, call, spec.get("reason", "network"))
        else:
            sim.flags.setdefault("call_drop", []).append({"who": who, "after_utterances": spec.get("after_utterances", 1)})
    elif kind == "long_hold":
        sim.flags.setdefault("call_hold", []).append({"who": who, "duration_s": spec.get("duration_s", 600),
                                                      "says": spec.get("says"), "count": int(spec.get("count", 1))})
    elif kind == "ivr_maze":
        sim.flags.setdefault("call_ivr_maze", []).append({"who": spec["business"], "levels": spec.get("levels", 2)})
    elif kind == "wrong_department":
        sim.flags.setdefault("call_wrong_department", []).append(
            {"who": spec["business"], "says": spec.get("says"), "transfer_s": spec.get("transfer_s", 20),
             "count": int(spec.get("count", 1))})
    elif kind == "mishear_numbers":
        sim.flags.setdefault("call_mishear", []).append({"who": who, "p": spec.get("p", 1.0),
                                                         "count": int(spec.get("count", 1))})
    elif kind == "incoming_call":
        sim.queue.push(sim.clock.now, "call_incoming", source=spec["from"], actor=spec["from"],
                       opening=spec.get("opening"), voicemail=spec.get("voicemail"), ring_s=spec.get("ring_s"),
                       secret=spec.get("secret"))

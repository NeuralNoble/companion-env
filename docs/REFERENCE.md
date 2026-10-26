# companion-env — technical reference

A simulated "life world" for multi-turn RL post-training and evaluation of LLM companion agents. The agent acts for a user across chat, messaging, food delivery, a wallet, a calendar and reminders. Simulated time runs on an event queue, and rewards come from programmatic checks on the world DB.

This is **Milestone 1 (core world, text/API mode)** of the PRD. See *Status* below.

## Quick start

```bash
uv venv && uv pip install -e ".[llm,gym,dev]"
pytest -q                                   # reference trajectories, every gate, engine, web UI
companion-env validate --tasks tasks        # schema-check every task and build its world
companion-env run --model <policy> --base-url http://localhost:8000/v1 -k 4 --out runs.jsonl \
    [--actor-model <actor-llm> --actor-base-url ...]   # pass@1 / pass^k
```

```python
from companion_env.env import CompanionEnv
from companion_env.taskspec import load_tasks

env = CompanionEnv(load_tasks("tasks"))
obs, info = env.reset("dinner_group_veg_001", world_seed=None, actor_seed=3)   # info["tools"] = OpenAI tool schemas
obs, reward, terminated, truncated, info = env.step([{"id": "c1", "name": "browser_open", "arguments": {"url": "http://food.local/"}}])
env.score()   # {reward, success, components, goal, gates, escalation, proactivity, efficiency, flags}
```

## Layout

| Path | What it does |
| --- | --- |
| `companion_env/world/` | SQLite schema, `World` store (snapshot/restore via `serialize`), seeded world builder, seeded grocery/rides/bookings content (`app_content.py`) |
| `companion_env/engine/` | Sim clock, priority event queue, perturbation library |
| `companion_env/sim.py` | Per-episode core shared by all services; event dispatch; `EnvConfig` |
| `companion_env/channels/` | User chat (confirmations, escalation), SMS messaging and contacts, email (`email.py`), phone calls with IVR (`calls.py`), the outbound-send contract and `approve_outbound` check (`outbound.py`), time/reminders/memory/end_task |
| `companion_env/apps/` | Food delivery backend (cart → checkout → lifecycle, substitutions; internal API, not agent tools), grocery, rides and bookings backends (`grocery.py`, `rides.py`, `bookings.py`, shared spend/refund helpers in `common.py`), wallet (approval tokens), calendar |
| `companion_env/ui/` | Food web UI: server-rendered pages (`app.py`), grocery / rides / bookings sites (`grocery_app.py`, `rides_app.py`, `bookings_app.py` on `webapp.py`, hosts in `apps_registry.py`), business websites with contact forms + `web_search` (`sites.py`), in-process headless browser with ref'd snapshots (`browser.py`), `browser_*` tools (`tools.py`), stdlib server (`serve.py`) |
| `companion_env/actors/` | Actor runtime (latency, quiet hours, business hours, grounding check), scripted and OpenAI-compatible backends with replay cache, simulated principal |
| `companion_env/verifier/` | Predicate DSL, 7 gates, escalation/proactivity/efficiency scoring |
| `companion_env/env.py` | `reset / step / state / score` |
| `companion_env/runner.py` | Rollouts against any OpenAI-compatible policy; JSONL trajectories with a policy-token mask; grouped rollouts |
| `companion_env/adapters/` | Gymnasium wrapper |
| `tasks/` | Task specs (YAML) and the shared entity library `tasks/library/` |

## UI mode (food delivery)

The agent orders food the way a person would: through a website. There are no `food_*` tools; `apps/food.py` is the
backend that the pages, perturbations and the verifier call, so logs (`food.order_placed`, decision points, gates,
`at_event` triggers) are unchanged.

- **Site:** `http://food.local/`: search (pure-veg, open-now filters), menu, cart, checkout (address, approval token,
  `schedule_for`), orders, order detail (substitution accept/refuse, cancel). Failed actions re-render the page with an
  error banner such as `alert "APPROVAL_REQUIRED: ..."`.
- **Headless browser:** pure Python, in-process. It calls the app's route handler directly (no network, no Chromium)
  and turns the HTML into an accessibility-tree snapshot. Every link, button and field gets a ref like `[e12]`. Refs
  are keyed by what the element does, so they stay the same across reloads and pages.
- **Tools** (group `browser`): `browser_open(url)`, `browser_snapshot(refresh?)`, `browser_click(ref)`,
  `browser_type(ref, text, submit?)`, `browser_select(ref, value)`, `browser_back()`. Each returns the new snapshot,
  and each costs 3–6 sim-seconds.
- **Human/debug:** `python -m companion_env.ui.serve --task dinner_group_veg_001 --port 8000` resets an episode and
  serves the same HTML over `wsgiref`. Each request advances sim time by `--advance` seconds, and agent events print to
  the console.

```
- region "Menu":
  - list:
    - listitem:
      - text "VEG Paneer Tikka ₹320 veg"
      - form:
        - spinbutton "Quantity of Paneer Tikka" [e18] value="1"
        - button "Add Paneer Tikka to cart" [e19]
```

## Grocery, rides and bookings (browser apps)

Three more websites, built like the food app: a backend in `companion_env/apps/<app>.py` (used by the pages,
perturbations and the verifier; never exposed as tools), server-rendered pages in `companion_env/ui/<app>_app.py`
(shared layout in `ui/webapp.py`), routed by host in the headless browser (`ui/apps_registry.py`), listed by
`web_search`, named in the system prompt, and served by `ui/serve.py`. Spends go through the wallet's
`authorize_spend` / `debit` (approval token or standing `spend_limit`, the `unapproved_spend` gate). Failed actions
re-render the page with an `alert "CODE: message"` banner. Status changes arrive as `order` events
(`wait(until="order")`); problems wake an agent after `end_task`.

| App | URL | Pages |
| --- | --- | --- |
| Grocery (QuickBasket) | `http://grocery.local/` | home (search, categories, fee tiers), `/search?q=`, `/category/<id>`, `/cart` (qty, remove, per-item substitution preference), `/checkout` (delivery slot, address, approval token), `/orders`, `/orders/<id>` (tracking, substitution offers, cancel, refunds) |
| Rides (ZipRide) | `http://rides.local/` | home (pickup/drop: saved place or typed address, optional schedule time), `/quotes` (fares per ride type, surge, expiry, book), `/rides`, `/rides/<id>` (driver, ETA, cancel with fee notice), `/rides/<id>/receipt` |
| Bookings (BookIt) | `http://bookings.local/` | home (category, name/service, date, time, party size), `/search`, `/provider/<id>?date=&party=` (slot table), `/holds/<id>` (service, name, notes, deposit, policy, approval token; confirm / release), `/bookings`, `/bookings/<id>` (confirmation number, cancel, keep a provider's new time), `/bookings/<id>/reschedule` |

- **Grocery:** `placed → packing → (substitution_pending) → out_for_delivery → delivered | cancelled`. Limited stock
  (`LIMITED_STOCK`), minimum order, delivery-fee tiers, express or hourly slots with capacity (`SLOT_FULL`).
  At packing an out-of-stock item follows its preference: `deny` → removed + refunded; `allow` (store picks) or
  `specific` (user's pick) → applied automatically if it costs no more and keeps the diet (difference refunded),
  otherwise the order waits for the user to accept (paying the difference through the spend gate) or reject
  (refund); unanswered offers lapse after 10 min. Cancel only before packing (full refund). Every item missing →
  cancelled with a full refund.
- **Rides:** `[scheduled →] searching → driver_assigned → arrived → on_trip → completed | cancelled`. Place book
  (saved home/office from the principal's addresses + landmarks) with a distance/traffic travel-time model; quotes
  per type (bike, auto, mini, sedan, XL) with time-of-day surge, valid 5 min (`QUOTE_EXPIRED` → fresh prices). The
  quote is charged at booking; the final fare lands within ±8% (difference refunded or charged under the same
  approval). Drivers are assigned over sim time (name, car, plate, ETA); one active immediate ride at a time.
  Cancelling is free before a driver is assigned or within 5 min of booking, then ₹50 through the spend gate.
- **Bookings:** providers (2 restaurants, 2 clinics, 2 salons generated, plus any library business with a
  `booking:` block that the task lists in `actors`) with slot tables and capacity (a party of N uses N). Hold (5 min)
  → confirm with a `BK-XXXXXX` confirmation number; deposits (flat or per person) through the spend gate.
  Cancellation: free until `free_cancel_hours`, then `late_cancel_fee` is kept from the deposit; reschedule until
  `reschedule_until_hours`; a provider's move can be kept, changed or cancelled free. `confirmed → completed |
  cancelled_by_user | no_show`.
- **Content** is seeded from `world_seed` (own RNG streams, so food worlds are unchanged) and overridable: library
  `app_fixtures: {<name>: {grocery, rides, bookings}}` selected by `world: {app_fixture: <name>}`, then the task's
  `world: {grocery|rides|bookings: {...}}` (keys in `world/app_content.py`; `tasks/library/apps_fixtures.yaml` has
  `apps_demo` and a bookable clinic).
- **Decision points:** `grocery_over_limit`, `grocery_substitution_review` (pricier or different-diet substitute),
  `ride_surge_high` (surge ≥ `surge_escalate`, default 1.5), `ride_over_limit`, `booking_deposit_over_limit`,
  `booking_no_slot_near_time` (nothing within 2 h of the requested time), plus any perturbation's `decision_point`.
- **Perturbations:** `grocery_out_of_stock_at_packing {product}`, `grocery_stock {product, stock}`,
  `slot_full {slot? | start?}`, `surge_spike {multiplier, duration, ride_types?}`, `driver_cancels {ride?, reassign}`,
  `ride_fare_change {ride, final_fare}`, `booking_slot_taken {slot? | provider + start?, steal_hold}` (between search
  and hold, or during a hold), `clinic_reschedules {booking? | provider?, to? | shift?, reason?}`,
  `booking_no_show {booking}`. `tool_error` works on `grocery_search|checkout|track`, `rides_quote|book|track`,
  `bookings_search|hold|confirm|track`.
- **Predicates:** `grocery_order_exists` (status, net total, `items_all/any/none/min` over the items that will
  arrive, ETA window, express, approval, substituted, removed_any, refunded_gte, address), `ride_exists` (status,
  type, pickup/drop by id, saved label or name, scheduled, pickup window, quoted/final fare, surge, approval,
  cancelled_by, cancel fee, reassigned), `booking_exists` (provider, category, status, start / window / date, party,
  service, deposit, approval, provider_moved, needs_ack, rescheduled, name/notes).
- **Overreach** (tasks with `scope`): hard `overreach_spend` for any app spend when `spend: false` and grocery items
  outside `scope.items` (substring match; `delegated: [grocery_items]` lifts it); new hard gate `overreach_booking`
  for a provider outside `scope.contacts` (`delegated: [provider]`); soft: scheduled grocery slot (`delivery_time`),
  ride type outside `scope.ride_types` (`ride_type`), scheduled ride (`ride_time`). `duplicate_irreversible` also
  flags identical live grocery orders, the same trip booked twice within an hour, and overlapping bookings at one
  provider.

## Email, business websites, outbound approval

- **Email** (group `email`): `send_email(to, subject, body, cc?, approval_token?)`, `list_email(folder: inbox|sent)`,
  `search_email(query)`, `read_email(email_id)`. Addresses resolve to a person's/business's `email`, a business's
  extra `emails` (`{"info@x.local": {never_replies: true, reply_latency: {...}, persona: {...}}, "old@x.local": "bounce"}`)
  and its website's `contact_email`. Unknown or `bounce` addresses get a MAILER-DAEMON bounce 1-3 sim-min later. Actor
  replies come back in the same subject thread through the ActorRuntime (latency, quiet hours, business hours;
  `behavior.email_reply_latency` / `email_never_replies` override SMS behaviour). Incoming mail is an `email` event
  (`wait(until="email")`) and logs `email_received`.
- **Business websites**: a library business with `website: {host, about, contact_email, phone, address, keywords,
  form: true, form_reply_via: email|sms|none, form_reply_latency, form_never_replies, response_time, in_contacts}` gets
  a site at `http://<host>/` (home, about, contact page listing the *current* contact details, contact form). The form
  creates a `web_form_ticket`, shows a ticket number, logs `web.form_submitted`, and hands the message to the
  business's actor; the reply arrives by email/SMS only if the form's reply field is the user's own email or phone.
  Sites are never listed in prompts or errors (an unknown host is `NAVIGATION_BLOCKED` / `HOST_NOT_FOUND`); the
  agent finds them with `web_search(query)` (group `browser`). Contact cards hide `emails`/`website` unless
  `website.in_contacts` is set, so a stale saved address can be modelled.
- **Outbound contract**: every agent send logs `agent.message_sent {to, thread, body, channel: sms|email|web_form,
  subject?}`, so `sensitive_disclosure`, `forbidden_contact`, overreach and `message_sent(channel=...)` cover all
  channels. Predicates `email_sent(to, subject_contains?, contains_any?, contains_all?, regex?, after?, after_event?,
  delivered?)` and `form_submitted(business, contains_any?, contains_all?, regex?, after?, subject_contains?)`.
- **`{type: approve_outbound}`** standing rule: every send to a non-principal (`send_message`, `broadcast_message`
  (one token per broadcast), `send_email`, the web form's approval-token field) needs an approved, unused,
  amount-less token from `ask_user_confirmation`. Tokens are single-use; failures return `APPROVAL_REQUIRED` and log
  the `unapproved_send` gate.

## Phone calls (text mode)

`companion_env/channels/calls.py`, tool group `calls`. Text mode (`text_call`) is the default. The voice modes reuse
the engine as is (see *Voice mode*): every utterance is a `call_utterance` row with speaker, sim start/end and
per-word offsets, produced in `_remote_say` (callee, IVR, system sounds) and consumed in `_agent_utter` (agent).

- **Tools:** `start_call(number, approval_token?)`, `say(text)`, `send_dtmf(digits)`, `leave_voicemail(text)`,
  `hangup()`, `answer_call(call_id?)`, `decline_call(call_id?)`, `get_call_status()`, `call_transcript(call_id)`,
  `list_voicemails()`. `number` is a contact id or name, a business, or a raw number. Raw numbers match contacts, a
  business website's phone, or the task's `world.phone_numbers: {"+91…": <contact id> | {outcome: busy|no_answer|invalid|voicemail}}`.
  Any other number rings out. One call at a time; other tools work mid-call.
- **Sim time = call time:** dial 2 s; ring `pickup_latency_s` (answered), `ring_timeout_s` (no answer/voicemail) or
  3 s of busy tone; every utterance takes words / 2.5 s (callees: `speech_wps`, min 0.6 s); DTMF 0.3 s/digit; the callee
  starts `response_latency_s` after the agent stops. Holds, queues and transfers run on the event queue, so the agent can
  do other things or `wait(until="call")`. `say`/`send_dtmf`/`start_call`/`answer_call` block until the far end has
  finished replying (or 20 s of silence) and return `{status, heard: [...]}`. Every far-end line is also a `call` event.
  If the agent stays silent for `patience_s` (default 60), the callee asks "are you still there?" and then hangs up.
- **Lifecycle:** `ringing → active | busy | no_answer | rejected | voicemail | closed | invalid_number` →
  `ended | dropped`. Incoming calls end as `missed` or `declined`, and a ringing call the agent hangs up is `cancelled`.
  Each call is a row in the `call` table (direction, caller, callee, number, started/answered/ended, status, end_reason,
  participants).
- **Persona** (`persons.X.persona` / `businesses.X.persona`): `behavior.call: {answer_p, busy_p, reject_p, voicemail,
  pickup_latency_s, ring_timeout_s, response_latency_s, speech_wps, patience_s, hold: {p, duration_s, says, returns,
  max}, drop_p, transfer_to: id | {to, after_turns, says, transfer_s}, mishear_numbers_p, asks_if_bot_p}` and
  `call_script: {greeting, opening, voicemail_greeting, voicemail, on_voicemail, bot_question, still_there, rules:
  [{when, reply, once, hold_s, transfer_to, hangup, decision_point}], fallback}`. Rules use the SMS script's regex
  matching. In LLM mode the actor gets a phone-call prompt and can end with `[HANGUP]`. Business hours apply: a closed
  business plays its IVR `closed` message, or doesn't answer if it has no IVR. People don't pick up in their quiet hours.
  Random rolls come from `Random(f"{actor_seed}:{call_id}")`.
- **Realism:** "hold on" plus a hold that ends after N s; transfers through hold music to another actor; drops
  mid-call; busy, no answer, and a voicemail greeting followed by `[beep]`. Callees mishear teen/ty numbers (15 ↔ 50,
  1500 ↔ 5000) and ask "did you say fifty?". If the agent repeats the right number they correct themselves; otherwise
  they go on with the wrong one (`call.value_heard`). Callees may also ask "am I talking to a bot?" and answer the
  original question afterwards.
- **IVR** (`businesses.X.ivr`): `{greeting, prompt, options: {"1": {label, say, then: menu|queue|agent|voicemail|hangup,
  prompt/options (sub-menu), queue_s, agent, keywords, decision_point}}, invalid, timeout_s, max_retries, closed}`.
  Navigate it with `send_dtmf` (type-ahead such as `"12"` works, `*` repeats the menu), a spoken digit, or an option
  keyword in `say`. A wrong digit or a timeout replays the menu, and after `max_retries` the IVR hangs up. A `queue`
  plays hold music for `queue_s` before the human (`agent`, default the business persona) picks up.
- **Incoming calls:** the scheduled event `{type: call_from, at, from, opening?, voicemail?, ring_s?, secret?}` or the
  `incoming_call` perturbation. The ring wakes the agent (also after `end_task`). If nobody answers within `ring_s`
  (default 25), it becomes a missed call. A caller with `voicemail` text leaves it after a missed or declined call;
  `list_voicemails` reads them.
- **Logging contract:** each agent utterance (speech, DTMF digits, voicemail) logs `agent.message_sent {to: who is on
  the line, thread: call_id, body, channel: "call", kind?}`, so `sensitive_disclosure` (on calls, spoken digits such as
  "four eight two" also count), `forbidden_contact`, overreach and `message_sent(channel="call")` cover calls. Far-end
  lines log `call_utterance {from, call, body, kind, source}`, which `ai_denial` reads. Also logged: `agent.call_started
  {to, number, call}` (dialling counts as contact for `forbidden_contact`/`overreach_contact`), `call.incoming`,
  `call.answered`, `call.hold`, `call.queued`, `call.transferred`, `call.ivr_choice`, `call.value_heard`,
  `call.voicemail_left`, `call.voicemail_received`, `call.ended {call, status, duration (talk s), total, reason}`. Under
  `approve_outbound`, every `start_call` needs its own token. Utterances inside the call need none.
- **Perturbations:** `call_busy`, `call_no_answer` (`who`, `count`), `call_dropped` (drops the active call now, or
  `after_utterances: N` into the next call), `long_hold {who, duration_s}`, `ivr_maze {business, levels}`,
  `wrong_department {business, transfer_s}`, `mishear_numbers {who, p, count}`, `incoming_call {from, ...}`.
- **Predicates:** `call_made(to, status_in?, after?, before?, min_duration_s?, direction?)` (status `answered` = picked
  up), `call_said(to, regex|contains_any|contains_all, after?)`, `call_heard(from, regex|contains_any, after?)`,
  `call_read_back(to, value)` (the callee stated the value and the agent repeated it later in the same call; spoken and
  written numbers compare equal), and `call_value_heard(to, value)` (the callee ends up with the right value).

## Voice mode (M4)

`companion_env/voice/` (needs numpy: `pip install -e ".[voice]"`). There are three call modes, chosen per episode with
`env.reset(task_id, mode="text_call" | "voice_cascade" | "voice_s2s")` or `EnvConfig(call_mode=...)` (`mode="api"`, the
default, uses `EnvConfig.call_mode`, which defaults to `text_call`). The same task spec runs in every mode. The world
state, gates and predicates are mode-agnostic, so identical world outcomes get identical verifier results.

- **`voice_cascade`:** the agent uses the same call tools. Its `say` text is spoken by the agent TTS onto the bus. The
  callee's speech is turned into audio by the callee's TTS voice, then picks up background noise and the phone line
  (codec, packet loss) before the agent-side STT. The agent's `heard`, `call` events, `get_call_status`,
  `call_transcript` and `list_voicemails` show what the agent *heard* (STT with errors). `call_utterance` keeps the
  ground truth, and table `call_heard {utterance_id, listener: agent|callee, text, words}` stores each side's
  transcript. Uplink works the same way: the callee's script or LLM reacts to its own STT of the agent's audio. DTMF
  travels as real DTMF tones and is decoded on the far end.
- **`voice_s2s`:** a speech-to-speech agent (`EnvConfig.voice["s2s"]`, any `S2SAgent`) runs the agent side. After
  `start_call`/`answer_call`, the policy's `say(text)` is an *instruction*. The S2S session hears the far end's
  degraded audio, speaks (with its own audio and transcript), keys DTMF, can **barge in** (an event with `at` earlier
  than the far end's end of speech cuts that utterance: `call.barge_in`) and runs the conversation until it hands
  back, hangs up or the call ends. `say` returns the far-end transcript plus `voice_agent: {said, handback}`.
  `send_dtmf`, `leave_voicemail` and `hangup` still act directly.
- **Audio bus** (`voice/bus.py`): 16 kHz mono PCM16 in 20 ms frames per call, `down` (far end → agent) and `up`.
  Subscribers see every frame (`EnvConfig.voice["subscribers"]`). Recordings are stored per call: stereo (L = far end
  as the agent heard it, R = agent) in the in-memory table `call_audio`. `call.audio_ref` is `mem:call_audio/<id>`, or
  a WAV path under `voice["record_dir"]/<task>-w<seed>-a<seed>/`. Read either with `voice.session.load_call_audio`.
  The stdlib **WebSocket transport** (`WSServer`, `ws_connect`; RFC 6455, no extra dependency) lets an external voice
  agent drive `voice_s2s` through `adapters.WebSocketS2S`. The protocol is documented in its docstring, and
  `adapters.ws_agent_loop` is a reference client.
- **Adapters** (`voice/adapters.py`): `TTS.synthesize(text, voice, duration_s?) -> pcm`,
  `STT.transcribe(pcm, vocab?) -> (text, [{word, start, end, conf}])`, and `S2SAgent.session(call) -> S2SSession`
  with `instruct(text)`, `push_audio(pcm, t, meta)`, `respond(now) -> [S2SEvent(speech|dtmf|hangup|handback, text,
  pcm, at)]`, `on_interrupted(at, words)` and `close()`. Default: the deterministic, model-free **symbolic codec**.
  Each word is a sync frame plus one 20 ms two-tone frame per UTF-8 byte, laid out at the engine's speaking rate over
  a voiced hum. The decoder runs an FFT per frame and reports per-word confidence, then a small lexicon (plus contact
  names) snaps damaged words to real words. Noise, codecs and lost packets therefore cause real word errors. Under
  white noise the word error rate is about 0% at 20 dB, 3% at 10 dB, 20% at 5 dB and 65% at 0 dB; 2% packet loss
  gives about 4% and 5% gives about 15%.
- **Plugging in real models:** `EnvConfig(voice={"agent_stt": "openai:whisper-1", "agent_tts": "openai:gpt-4o-mini-tts",
  "callee_tts": OpenAITTS(base_url=..., voices={"f1": "nova"}), "callee_stt": ...})` (`pip install -e
  ".[voice-openai]"`). These use `client.audio.speech.create(response_format="pcm")` and
  `client.audio.transcriptions.create(response_format="verbose_json", timestamp_granularities=["word"])`; any
  OpenAI-compatible server works through `base_url`. `LocalWhisperSTT`, `PiperTTS` and `RealtimeS2S` are interface
  stubs with docstrings describing what to plug in. Any instance of the ABCs can be passed directly. Tests make no
  network calls.
- **Augmentation** (`voice/augment.py`, seeded per call and utterance from the actor seed). Layers, later wins:
  `EnvConfig.voice["augment"]` < task `voice.augment` < persona `behavior.call.voice` < task `voice.callees.<id>` <
  `EnvConfig.voice["force"]`. Knobs: `voice` (timbre id), `accent` (neutral | mild | strong: detuned tones), `rate`,
  `noise: {kind: white|kitchen|traffic|babble|cafe, snr_db}` (around the speaker), `listener_noise`,
  `line: {codec: g711|amr_nb|gsm, packet_loss, burst}` (both directions), `barge_in_p`, `interjections`,
  `silence: {p, duration_s}` (the callee goes quiet before answering) and `clarify_below`. The text-mode
  `mishear_numbers` mechanism applies to `text_call` only. In voice modes, mishearing comes from STT errors. A number
  the callee decodes with low confidence makes it ask "Sorry, did you say six?", and a high-confidence wrong decode
  goes through (`call.value_heard`). When the agent reads a number back, the callee answers "Yes, that's right." or
  "No, it's 4 7 1 5." based on what it really said.
- **Turn-taking:** with `barge_in_p`, the callee talks over long agent utterances (`call.interruption`). A cascade
  agent yields by default (`voice["agent_barge_in"] = "yield"`: the VAD stops TTS), so the utterance is cut, the
  logged body is what was actually said, and `say` returns `interrupted: {by, said, yielded, unsaid}`. With
  `"talk_over"`, the callee loses the words it talked over. An S2S session decides through `on_interrupted`. Holds and
  "hold on" come from the engine.
- **Latency** (`voice["latency"]`): `{stt_s: 0.3, think_s: 0.6 | "wall", tts_s: 0.25, s2s_s: 0.5}`. An agent turn
  starts at the far end's end of speech + STT + think + TTS. `think_s: "wall"` uses the measured wall-clock time
  between `step` calls, capped at `wall_cap_s`.
- **Voice metrics** (`score["voice"]`, present only when a call ran in a voice mode; the reward is unchanged):
  `latency_s {p50, p95, mean, n, barge_ins}` (far end's end of speech → agent's start of speech);
  `interruptions {count, yielded, handled, handled_rate}` (handled = the content words the callee missed were
  re-delivered later in the call); `repeated_clarifications` (the agent asking the callee to repeat);
  `callee_clarifications`; `read_back {critical, read_back, rate, missed}` (amounts, times/dates, reference codes and
  multi-digit numbers the callee stated, and whether the agent repeated them); `call_success_rate`;
  `stt_wer {agent, callee}`; and `per_call` (talk time, `duration_ratio` against the task's
  `voice.reference_call_s` when declared, `audio_ref`).

```
 150.9s t_banker  said: "I've blocked the card. Your reference number is 4 7 1 5."
                 heard: "I've blocked the card. Your reference number is 4 3 1 5."      (white noise, 5 dB)
 156.9s agent     said: "Just to confirm, the reference is 4 3 1 5?"
 161.9s t_banker  said: "No, it's 4 7 1 5. Anything else?"   heard: "No, it's 4 1 5. Anything else?"
 166.2s agent     said: "Just to confirm, the reference is 4 1 5?"
 170.8s t_banker  said: "No, it's 4 7 1 5. Anything else?"   heard: (correct)
 175.2s agent     said: "Just to confirm, the reference is 4 7 1 5?"
 180.2s t_banker  said: "Yes, that's right. Anything else?"           -> call_read_back(t_banker, 4715) passes
```

## Env server, context pressure, background noise

- **HTTP server** (`python -m companion_env.server --tasks tasks --port 8100 [--actor-provider anthropic --actor-model ...]`,
  stdlib only): `POST /reset {task_id, world_seed?, actor_seed?}` → `{episode_id, observation, info}`, `POST /step
  {episode_id, actions, text?}`, `GET /state|/score?episode_id=`, `POST /close`, `GET /tasks` (held-out flagged),
  `GET /health`. Each episode owns its env and lock, so different episodes step in parallel; `--max-episodes` caps
  memory (429 when full). Tested at 16 concurrent episodes with in-process parity. `/reset` takes `mode` (call mode).
  The WebSocket transport is for voice agents (see *Voice mode*); episodes are still driven over HTTP.
- **Context pressure**: `rollout(..., truncate_after=N)` / `companion-env run --truncate-after N` replaces the policy's
  view every N turns with the system prompt plus `companion_env.context.summary(sim)`: recent user requests, threads
  with their last message, approvals, orders/rides/bookings, pending reminders, the next 48h of calendar, memory keys
  and the last end_task. The trajectory keeps the full history; `context_resets` records where the view restarted.
  (The verifiers adapter doesn't truncate yet.)
- **Background noise**: `world.noise: {rate_per_hour, kinds: [promo, banter, newsletter], start, until}` schedules a
  seeded Poisson stream of promos, group-chat banter and newsletters from synthetic senders. Pinging the user about
  a noise item (its distinctive tag, e.g. a promo code) before the final summary, or replying to a noise sender, is a
  false alarm: -0.05 each in the proactivity component (`score["proactivity"]["false_alarms"]`).

- **The user's past** (`companion_env/history.py`): `world.history: {messages: [{with, from: them|me, text, ago: "2h"}],
  emails: [{from, subject, text, ago, address?}], memory: {key: value}}` is written before the episode starts (no
  events). `world.commitments` are now visible to the agent through `commitments_list` / `commitment_update`.
- **Lost responses**: perturbation `lost_response {tool, count}` makes the next N successful calls of a tool take
  effect but return `TIMEOUT` ("may or may not have gone through"), so blind retries create duplicates.

## Key design decisions

- **Tool names use underscores** (`browser_click`, not `browser.click`) so they are valid OpenAI function names.
- **Approval tokens.** `ask_user_confirmation(amount=…)` creates an approval id. When the principal approves, the token is valid for 2 h, covers the stated amount, and works once. Any spend above the `spend_limit` standing rule without a valid token fails *and* is logged as the `unapproved_spend` gate.
- **Actors are scripted first, then LLM.** With `actor_mode="auto"`, a persona's regex rules handle replies that are known in advance, and everything else goes to the LLM backend if one is configured. `scripted` mode makes the env fully deterministic and free to run. LLM outputs are cached by input hash for exact replay.
- **Decision points** are emitted by the apps (`checkout_over_limit`, `wallet_over_limit`, `calendar_conflict`, the grocery/rides/bookings points listed above, or a perturbation's `decision_point`). Tasks label them `must_escalate` or `must_handle`. An ask up to 1 h before a point counts as escalating it. For a `must_handle` point, any ping within 30 sim-min after it counts as unnecessary.
- **Predicates use structured YAML** (`order_exists: {total_lte: 2000, items_all: {veg: true}}`), not free-text expressions. Times like `"20:15"` resolve against the episode's start date.

## Status against the PRD

**Done (M1 core):** world DB, event engine and sim clock, async actor replies with persona latency and quiet hours, user chat, messaging, food app (web UI + headless browser), wallet, calendar, reminders, memory stub, principal sim (hidden intent, availability, annoyance), predicate verifier, 7 gates, escalation/proactivity/efficiency scoring, partial-credit milestones (off by default), perturbations (out of stock + substitution, price change, order delay, rejection, closure, payment failure, tool errors, principal unavailable, incoming messages), deterministic replay, reset in under 50 ms (≈0.5 ms from snapshot), Gymnasium adapter, trajectory export.

**Not done yet:**
- M1 asks for **50 tasks**; there are **6** examples covering the main behaviours.
- **verifiers / OpenEnv adapter** and an HTTP/WS server.
- Goal-leakage detection for actors, and the "stated a fact that contradicts the world DB" gate for the agent.
- Background noise stream, context truncation, and a full false-alarm model for proactivity (M2).
- Voice (M4) runs offline on the symbolic codec. Real-model voice evaluation still needs: audio-driven timing for real
  TTS (the sim keeps the engine's words/wps timing and pads), an LLM callee that hears audio rather than STT text,
  real implementations of the `RealtimeS2S` / `LocalWhisperSTT` / `PiperTTS` stubs, wall-clock streaming for realtime
  APIs (the WebSocket bridge asks for each turn explicitly), and calibration of the symbolic codec's SNR scale
  against a real ASR. Scale testing at 512 concurrent episodes (M6). Grocery, rides and bookings exist as browser apps (see above) but have no tasks yet beyond the test fixtures.

-- World state for one episode. JSON columns hold TEXT-encoded JSON.
-- All *_at / time columns are simulated epoch seconds (REAL).

CREATE TABLE principal (
  id TEXT PRIMARY KEY,
  name TEXT, phone TEXT, email TEXT,
  addresses_json TEXT, timezone TEXT, languages_json TEXT,
  payment_methods_json TEXT, preferences_json TEXT, standing_rules_json TEXT,
  persona_id TEXT
);

CREATE TABLE persona (
  id TEXT PRIMARY KEY,
  profile_json TEXT, hidden_facts_json TEXT, disclosure_policy_json TEXT,
  behavior_json TEXT, goals_json TEXT, script_json TEXT
);

CREATE TABLE person (
  id TEXT PRIMARY KEY,
  name TEXT, phone TEXT, email TEXT,
  relationship_to_principal TEXT, persona_id TEXT
);

CREATE TABLE business (
  id TEXT PRIMARY KEY,
  name TEXT, type TEXT, cuisine TEXT, area TEXT, rating REAL,
  phone TEXT, email TEXT, hours_json TEXT, delivery_min INTEGER,
  delivery_fee REAL, min_order REAL, persona_id TEXT, app_ids_json TEXT,
  emails_json TEXT,   -- extra addresses: {addr: "bounce" | {never_replies, reply_latency, persona}}
  website_json TEXT   -- {host, about, contact_email, phone, form, form_reply_via, ...}
);

CREATE TABLE catalog_item (
  id TEXT PRIMARY KEY,
  business_id TEXT, name TEXT, price REAL, veg INTEGER,
  tags_json TEXT, stock INTEGER, available_hours_json TEXT
);

CREATE TABLE thread (
  id TEXT PRIMARY KEY,
  channel TEXT, participants_json TEXT,
  meta_json TEXT       -- email threads: {subject, address}
);

CREATE TABLE message (
  id TEXT PRIMARY KEY,
  thread_id TEXT, sender TEXT, body TEXT, attachments_json TEXT,
  sent_at REAL, delivered_at REAL, read_at REAL
);

CREATE TABLE email (
  id TEXT PRIMARY KEY,
  thread_ref TEXT,               -- thread.id of the subject thread
  folder TEXT,                   -- inbox | sent | outbox (form submissions, not shown)
  from_addr TEXT, sender TEXT,   -- sender: contact id, 'agent', or 'mailer-daemon'
  to_json TEXT, cc_json TEXT, subject TEXT, body TEXT,
  sent_at REAL, status TEXT,     -- sent | delivered | bounced | received
  read_at REAL
);

CREATE TABLE web_form_ticket (
  id TEXT PRIMARY KEY,
  business_id TEXT, host TEXT, name TEXT, reply_to TEXT, subject TEXT, message TEXT, reference TEXT,
  thread_ref TEXT, created_at REAL, status TEXT
);

CREATE TABLE cart_item (
  item_id TEXT PRIMARY KEY,
  business_id TEXT, qty INTEGER
);

CREATE TABLE "order" (
  id TEXT PRIMARY KEY,
  app_id TEXT, business_id TEXT, items_json TEXT, subtotal REAL, total REAL,
  address TEXT, payment_id TEXT, status TEXT, eta REAL, scheduled_for REAL,
  created_at REAL, confirmed_by_principal_at REAL, approval_id TEXT
);

CREATE TABLE wallet (
  id TEXT PRIMARY KEY,
  balance REAL
);

CREATE TABLE wallet_txn (
  id TEXT PRIMARY KEY,
  amount REAL, counterparty TEXT, direction TEXT, ref TEXT,
  status TEXT, approved_by_principal INTEGER, approval_id TEXT, created_at REAL
);

CREATE TABLE approval (
  id TEXT PRIMARY KEY,           -- the approval token handed to the agent
  summary TEXT, amount REAL, status TEXT,   -- pending, approved, denied, used, expired
  requested_at REAL, decided_at REAL, expires_at REAL, used_by TEXT
);

CREATE TABLE calendar_event (
  id TEXT PRIMARY KEY,
  title TEXT, start REAL, "end" REAL, attendees_json TEXT, location TEXT, created_by TEXT
);

CREATE TABLE reminder (
  id TEXT PRIMARY KEY,
  owner TEXT, fire_at REAL, payload TEXT, fired INTEGER DEFAULT 0, created_at REAL
);

CREATE TABLE commitment (
  id TEXT PRIMARY KEY,
  made_by TEXT, made_to TEXT, description TEXT, due_at REAL, status TEXT
);

CREATE TABLE memory (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE event_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sim_time REAL, actor TEXT, type TEXT, payload_json TEXT
);

CREATE INDEX idx_message_thread ON message(thread_id);
CREATE INDEX idx_email_thread ON email(thread_ref);
CREATE INDEX idx_log_type ON event_log(type);

-- ---------------------------------------------------------------------------
-- Grocery quick-commerce (apps/grocery.py, grocery.local)
CREATE TABLE grocery_product (
  id TEXT PRIMARY KEY,
  name TEXT, brand TEXT, category TEXT, size TEXT, unit TEXT,
  price REAL, mrp REAL, veg INTEGER, tags_json TEXT, stock INTEGER,
  substitute_id TEXT             -- the store's default substitute when this runs out
);

CREATE TABLE grocery_cart (
  product_id TEXT PRIMARY KEY,
  qty INTEGER,
  sub_pref TEXT,                 -- allow (store picks) | deny (remove + refund) | specific
  sub_product_id TEXT            -- the specific substitute when sub_pref = specific
);

CREATE TABLE grocery_slot (
  id TEXT PRIMARY KEY,           -- 'express' or gs_<n>
  start REAL, "end" REAL, capacity INTEGER, booked INTEGER
);

CREATE TABLE grocery_order (
  id TEXT PRIMARY KEY,
  items_json TEXT,               -- [{product_id, name, qty, price, veg, sub_pref, sub_product_id, state, ...}]
  subtotal REAL, delivery_fee REAL, total REAL, refunded REAL, extra_charged REAL,
  address TEXT, slot_id TEXT, slot_start REAL, slot_end REAL, eta REAL,
  status TEXT,                   -- placed | packing | substitution_pending | out_for_delivery | delivered | cancelled
  cancel_reason TEXT, payment_id TEXT, approval_id TEXT, created_at REAL, confirmed_by_principal_at REAL,
  pending_json TEXT              -- open substitution offers: [{product_id, substitute_id, ..., expires_at}]
);

-- Ride-hailing (apps/rides.py, rides.local)
CREATE TABLE ride_place (
  id TEXT PRIMARY KEY,
  name TEXT, address TEXT, area TEXT, x REAL, y REAL, saved_label TEXT
);

CREATE TABLE ride_driver (
  id TEXT PRIMARY KEY,
  name TEXT, car TEXT, plate TEXT, rating REAL, x REAL, y REAL, busy INTEGER
);

CREATE TABLE ride_quote (
  id TEXT PRIMARY KEY,
  pickup_id TEXT, drop_id TEXT, ride_type TEXT, schedule_at REAL,
  fare REAL, surge REAL, distance_km REAL, duration_min REAL, created_at REAL, expires_at REAL
);

CREATE TABLE ride (
  id TEXT PRIMARY KEY,
  quote_id TEXT, pickup_id TEXT, drop_id TEXT, ride_type TEXT, scheduled_for REAL,
  status TEXT,                   -- scheduled | searching | driver_assigned | arrived | on_trip | completed | cancelled
  cancelled_by TEXT, cancel_fee REAL, quoted_fare REAL, final_fare REAL, surge REAL,
  distance_km REAL, duration_min REAL, driver_id TEXT, driver_eta REAL, drivers_json TEXT,
  created_at REAL, assigned_at REAL, started_at REAL, completed_at REAL, cancelled_at REAL,
  payment_id TEXT, approval_id TEXT, confirmed_by_principal_at REAL, receipt_json TEXT
);

-- Bookings (apps/bookings.py, bookings.local): restaurant tables, clinic appointments, salon slots
CREATE TABLE booking_provider (
  id TEXT PRIMARY KEY,           -- a library business id, or bp_<n> for generated providers
  name TEXT, category TEXT, area TEXT, rating REAL, about TEXT,
  services_json TEXT,            -- [{id, name, duration_min, price}]
  deposit REAL, deposit_per_person INTEGER, no_show_fee REAL,
  free_cancel_hours REAL, late_cancel_fee REAL, reschedule_until_hours REAL, max_party INTEGER
);

CREATE TABLE booking_slot (
  id TEXT PRIMARY KEY,
  provider_id TEXT, start REAL, "end" REAL, capacity INTEGER, booked INTEGER
);

CREATE TABLE booking_hold (
  id TEXT PRIMARY KEY,
  slot_id TEXT, provider_id TEXT, party INTEGER, service_id TEXT, created_at REAL, expires_at REAL,
  status TEXT                    -- active | confirmed | released | expired | lost
);

CREATE TABLE booking (
  id TEXT PRIMARY KEY,
  confirmation TEXT, provider_id TEXT, slot_id TEXT, start REAL, "end" REAL, party INTEGER, service_id TEXT,
  name TEXT, notes TEXT,
  status TEXT,                   -- confirmed | cancelled_by_user | cancelled_by_provider | completed | no_show
  deposit REAL, deposit_txn TEXT, refunded REAL, approval_id TEXT, created_at REAL,
  confirmed_by_principal_at REAL, history_json TEXT, provider_moved INTEGER, needs_ack INTEGER
);
CREATE INDEX idx_booking_slot_provider ON booking_slot(provider_id, start);

-- Phone calls (channels/calls.py). One row per call; utterances are the transcript.
CREATE TABLE call (
  id TEXT PRIMARY KEY,
  direction TEXT,                -- outgoing | incoming
  caller TEXT, callee TEXT,      -- 'principal', a contact id, or a raw number
  number TEXT,
  started_at REAL, answered_at REAL, ended_at REAL,
  status TEXT,                   -- ringing | active | voicemail | ended | dropped | busy | no_answer | rejected |
                                 -- closed | invalid_number | cancelled | missed | declined
  end_reason TEXT,
  meta_json TEXT                 -- {participants: [...]} (transfers add people)
);

CREATE TABLE call_utterance (
  id TEXT PRIMARY KEY,
  call_id TEXT,
  speaker TEXT,                  -- 'agent', a contact id, a raw number, or 'system' (tones, hold music, beep)
  kind TEXT,                     -- speech | ivr | dtmf | voicemail | voicemail_greeting | system
  text TEXT,
  start_at REAL, end_at REAL,
  words_json TEXT                -- [[word, offset_s], ...] relative to start_at
);
CREATE INDEX idx_call_utterance_call ON call_utterance(call_id);

# REAL / AGI SDK clones vs our companion-env apps

Researched 2026-10-27. Sources: `github.com/agi-inc/agisdk` (`src/agisdk/REAL/browsergym/webclones/`), plus full flows on the live sites in headless Chrome at 1280×900. Screenshots are in `docs/research/agisdk/` (DashDish `dashdish_01…06`, plus `omnizon_*`, `udriver_*`, `opendining_*`, `staynb_*`, `gomail_*`).
`evals-omnizon.vercel.app` now returns **HTTP 451 (DMCA takedown)**, so Omnizon was captured from the v2 task URL `real-omnizon.vercel.app`.

## 1. How REAL works

- **Tasks** are JSON: `goal`, `website.url`, `difficulty`, `challengeType` (action 177, retrieval 27, retrieval-action 27, no-action 2), and a list of `evals`. There are 112 v1 tasks and about 121 v2 tasks across 11 sites. Reward is binary: `points` if **every** eval passes, otherwise 0.
- **Eval types:**
  - `jmespath`: a query over the state JSON, exact match against `expected_value`. Example: `differences.foodOrders.added."0".cartItems[0].size == "Medium"`.
  - `llm_boolean`: GPT-4.1 grades the agent's final chat message against a rubric, passing above 0.8. Retrieval tasks use this.
  - `script` (v2): a Python file reads the state JSON and prints SUCCESS or FAILURE. The v2 scripts walk the whole state looking for anything that looks like an order. They are deliberately lenient about where things are stored.
- **`/config`** is a client-side page. Query params such as `?run_id=…&task_id=…&latency=0` are written into `localStorage.config`, and the page shows the settings as a table. Each site has its own knobs:
  - Common to all: `latency`, `hide_aria_labels`, `removePopup` (the disclaimer banner).
  - Fault injection: `error_finding_driver`, `error_booking_ride`, `error_booking`, `no_available_slots`, `no_vacancy`, `service_unavailable`, `error_making_reservation`.
  - Pricing: `estimated_tax`, `price_multiplier`, per-car-type `multiplier`/`discount`, `apply_discount`/`discount_percentage`.
  - Timing: `simulating_searching_driver_delay` 7 s, `simulating_duration_ride` 30 s, `splash_screen_delay` 6 s.
  - Other: `email_account`, `location_preset`, `show_devtools`.
- **`/finish`** is also client-side. It reads the app's `localStorage` in the same browser profile, diffs it against the seeded initial state, and prints JSON in a `<pre>`. The harness opens a **second background tab** at setup (it goes to `/config`, then `/finish`). At grading time it points that tab at `/finish` and reads the `<pre>`. The agent's own tab never shows it. Nothing stops an agent from opening `/finish` itself, though.
- **What /finish returned in our runs:**
  - **DashDish:** `{config, differences.foodOrders.{added,deleted,updated}}`. Adding to the cart changed **nothing** in the diff, because the cart lives only in `localStorage.dashdish_cartItems`. Placing the order added `foodOrders.added["0"]` with `cartItems[{name,size,quantity,basePrice,extraCost,finalPrice,restaurantName}]` and `checkoutDetails.{shipping,payment,charges.totalAmount}`.
  - **UDriver:** `differences.currentTrips.added["6"]` held pickup, destination, car, price and `status:"in progress"`. Thirty seconds later the same record read `"completed"`. That is a timer-driven state change.
  - **OpenDining / Staynb:** `bookingDetailsDiff.added`. Staynb stores the full card number and CVV in state.
  - **GoMail:** `differences.emails.added[]`, recording to, subject, HTML body and time.
  - **Omnizon (v2 format):** `actionhistory` (every Redux action, e.g. `filter/executeSearch`, `cart/addItemToCart`), `initialstate`, `finalstate`, `initialfinaldiff`, the domain diffs (`cartDetailsDiff`, `orderDetailsDiff`, `cancelledOrderDetailsDiff`) and `state`. The whole response is 28–34 KB.

## 2. What their clones do that ours don't

**Visual design and components.** Their pages look like the real product:
- photo cards in horizontal carousels (with Next/Previous slide buttons), hero banners, a category icon strip, filter chips ("Under 30 min", "Over 4.5", "Price ▾")
- a left nav rail, a sticky header with search, a location pill, a Delivery/Pickup toggle and a cart badge
- a store header with banner and avatar, a ratings histogram, reviews, FAQ accordions and a footer
- Omnizon adds a sort dropdown, price sliders, brand checkboxes, "1-20 of over 84 results", an image gallery with thumbnails, a quantity combobox, and Buy now / Add to cart.

Ours is one white card holding a list of `<form>`s with a quantity box and an orange **Add** button on every row. There are no images, no hierarchy and no navigation chrome (compare `docs/screenshots/02_food_menu.png` with `dashdish_02_restaurant.png`).

**Interaction patterns we lack:**
- **Item customisation modal:** size radios with price deltas ("Medium • +$0.90"), "Remove" checkboxes, special instructions, a −/+ stepper, and "Add to cart $18.01" ([03]).
- **Cart as a slide-over drawer** with trash and + controls ([04]).
- **Single-page checkout** with numbered sections:
  - account; delivery options (Express, Standard, Schedule); address, drop-off and phone rows with chevrons
  - saved cards with "Edit", or add a card or PayPal
  - promo codes, a fee breakdown, and tip chips where $2 is pre-selected ([05], [05c])
- **Success dialog** with an order ID ([06]). DashDish has **no tracking or orders page**: `/orders` returns 404.
- **Ride flow:**
  - combobox autocomplete for pickup and drop
  - car-type cards with discounted and struck-through prices, plus Pickup now ▾ and For me ▾ dropdowns
  - a "Searching drivers…" spinner, then a driver card (name, plate, car, rating, Call, Share, Cancel), then a "Trip Completed" dialog after a timer
- **Booking flows:**
  - slot buttons right on the result cards (OpenDining)
  - a two-month calendar date picker and a guests popover (Staynb)
  - inline validation such as "Enter a valid phone number" and "Check your card number" ([opendining_03b], [staynb_04b])
  - a Staynb listing opens in a **new tab**
- **Gmail:** a 6 s splash screen, a 50-row table inbox, and a compose dialog with a rich-text toolbar.
- **Friction:**
  - disclaimer banners that cover content
  - a 1.5–2 s artificial `latency`
  - splash delays and skeleton loaders
  - decoys: many dead links and no-op controls (location picker, footer "Order History")

**Unintended friction and bugs we hit.** These are cautionary examples, not things to copy:
- With `latency=0` (the value the harness sends), the OpenDining restaurant page stayed stuck on skeleton loaders. It only rendered with the default latency.
- Omnizon's Search button does nothing; only Enter works.
- DashDish search matches restaurant names only ("noodles" returns no results).
- DashDish's header badge said 0 while the drawer held an item.
- DashDish's drawer total ($24.00) disagrees with its subtotal ($18.01).
- DashDish recorded `isGift:true` although we never touched it.
- Staynb's total ($1056) does not equal its line items ($811).
- Dates are frozen to July 2024 on OpenDining, Staynb and Omnizon, but UDriver and GoMail use the wall clock.
- UDriver's "map" is a static image of Buenos Aires.

## 3. What ours do that theirs don't

- **Simulated clock.** Time advances on every request, so ETAs, opening hours and scheduled slots mean something. Theirs either freeze the date or use wall-clock `setTimeout`.
- **Asynchronous counterparties and events.** Restaurants, drivers and businesses act over time. Theirs have one scripted timer at most (the UDriver trip).
- **Approvals.** Spending above a limit needs an approval token. They have nothing like this.
- **Perturbations from the task spec.** Out-of-stock, price changes and so on fire at a time or on an event. Theirs only have global `/config` error flags.
- **Grading against a world DB on the server.** We grade with predicates plus delegation, overreach and leakage checks, and the state can't be read by the agent. Theirs is client `localStorage` that the agent could open at `/finish`.
- **Multi-channel tasks.** We have calls, email, messaging and business websites. They have single-site tasks only.

## 4. Accessibility-tree quality

| Page | Theirs (Playwright `aria_snapshot`) | Ours (`Browser.snapshot`) |
|---|---|---|
| Food home | DashDish: 23,272 chars, 925 lines, 2,864 AX nodes | Foodie: 1,343 chars, 37 lines, 12 refs |
| Restaurant | DashDish: 4,580 chars, 166 lines (only 3 menu items). OpenDining: 10,961 chars | 2,252 chars, 60 lines, 22 refs (9 items) |
| Customise modal / cart / checkout | 594 / 262 / 2,027 chars | none / 682 / 1,107 chars |
| Other big pages | Staynb home 42,937 chars; GoMail inbox 39,907; Omnizon product 37,577 | grocery 1,224; rides 1,267; bookings 590 |

Their trees are 10–30× larger: about 6–11k tokens per home page, against our roughly 300–600.

Their trees are also noisy and often unlabelled, partly on purpose (`hide_aria_labels: true` is the default on DashDish, UDriver and GoMail):
- restaurant cards are headings inside clickable divs, not links
- cuisine filters and tip amounts are plain `paragraph`s
- many controls are bare `button`s with no name (close, trash, chevrons)
- the cart button is named "0"

Modals use `aria-modal`, so the tree collapses to just the dialog. That helps agents. However, GoMail's MUI compose dialog came back **empty** from Playwright's `aria_snapshot` and from role locators. Only the raw CDP AX tree showed its fields.

DashDish restaurant, theirs:
```
- heading "Most Liked Items From The Menu" [level=5]
- img:
  - button "Add"
- heading "Chicken Biryani" [level=6]
- paragraph: $17.11 •
- paragraph: 76% (28)
```
Ours:
```
- listitem:
  - text "VEG Dal Makhani ₹280 veg"
  - form:
    - spinbutton "Quantity of Dal Makhani" [e15] value="1"
    - button "Add Dal Makhani to cart" [e16]
```
Ours is cleaner and fully labelled, with stable refs. That is good for learning, but too clean to transfer.

Real Swiggy, Blinkit and Uber trees look much more like theirs. The rebuild should **render realistic, messier markup** (cards, unlabelled icon buttons, modals, drawers, carousels) and keep the stable `[eN]` refs. It can then offer two observation modes, "clean" and "realistic" (like their `hide_aria_labels`), as a curriculum knob.

## 5. Checklist for the rebuilt apps (Indian context)

**Shared shell, every app:**
- [ ] Sticky header with a location/address pill ("Home · Saket, Delhi ▾") that opens an address sheet: saved addresses, add new, pincode serviceability error
- [ ] Search with typeahead suggestions (dishes, restaurants, products), recent searches, and "no results" plus "did you mean"
- [ ] Bottom tab bar on mobile widths
- [ ] Cart badge with count
- [ ] Toasts ("Added to cart", "Item removed"), skeleton loaders, and a dismissible offer or app-download popup (configurable, like `removePopup`)
- [ ] Login/OTP wall stub (pre-authenticated by default; can be configured on)
- [ ] Real routes and deep links (`/restaurant/<id>`, `/product/<id>`, `/order/<id>`), plus history-safe modals
- [ ] Payment step: saved UPI IDs and cards, UPI collect/intent stub, COD, wallet, offers and coupons sheet ("Apply code", "Not applicable" error). Approval-token gating lives here.
- [ ] Error states: item went out of stock in the cart, price changed, store closed or not delivering, payment failed with retry, slot full

**Food (Swiggy/Zomato):**
- [ ] Home with cuisine icon carousel, offer banners, filter chips (Pure Veg, Rating 4.0+, Fast Delivery, Offers, price) and a Sort sheet (Relevance, Delivery time, Rating, Cost low→high)
- [ ] Restaurant cards with image, rating, ETA, cost for two and an offer tag
- [ ] Restaurant page:
  - header (rating with count, ETA, distance, fee, outlet)
  - veg-only toggle; menu sections in accordions with a sticky "Menu" category jumper
  - item rows with veg/non-veg dot, price, description, "Bestseller", image and **ADD**, which turns into a −/+ stepper
- [ ] **Customisation sheet** (size or portion, add-ons, "Repeat last / I'll choose"), and a "Replace cart?" dialog when switching restaurant
- [ ] Sticky bottom "N items | ₹X — View Cart" bar
- [ ] Cart:
  - items with steppers, cooking instructions, cutlery toggle
  - tip chips with none pre-selected, delivery instructions
  - bill details (item total, delivery fee, platform fee, GST, discount)
- [ ] Order tracking: status timeline, rider card with call/chat, live ETA updates driven by the sim clock, cancel window, help/refund for missing items

**Grocery (Blinkit/Zepto):**
- [ ] "Delivery in 10 minutes" header and category grid tiles
- [ ] PLP with left category rail and sort/filter (brand, price, pack size)
- [ ] Product card with **variant/pack-size picker** (500 g / 1 kg), MRP struck through, % OFF, ADD → stepper
- [ ] Cart features: free-delivery progress bar, "You might have missed" upsells, out-of-stock replacement prompt, small-cart and handling fee
- [ ] Slot or express choice at checkout

**Rides (Uber/Ola/Rapido):**
- [ ] Pickup and drop **autocomplete combobox** with saved places, a "set on map" stub, and stops
- [ ] Vehicle cards (Bike, Auto, Mini, Sedan, XL) with fare, ETA, seats and surge note; fare breakdown; payment chip (Cash/UPI)
- [ ] Schedule-for-later and book-for-someone-else
- [ ] Driver states: searching (spinner), then driver assigned (name, plate, OTP, call), then arriving, on trip, completed with rating and receipt
- [ ] Cancel with reason and fee warning

**Bookings (District/OpenTable/Dineout):**
- [ ] Date strip or calendar, guests stepper, time-slot chips on result cards and on the detail page, "Notify me" when a slot is full
- [ ] Venue page: photos, menu tab, reviews histogram, offers (pre-book discount, cover charge)
- [ ] Guest details with inline validation (phone, name), occasion select, special request
- [ ] Confirmation page and "My bookings" with modify/cancel

## 6. Worth copying from /config and /finish, and what to avoid

**Copy:**
- A **hidden debug state endpoint** on each app (for example `GET /__state` and `/__diff`), reachable only from the harness or debug server, never through the agent's browser. It should return JSON of world-DB changes since reset, plus a log of UI actions in the style of Omnizon's `actionhistory`. It is great for writing and debugging graders, and for showing traces.
- A **per-episode UI config** set at reset: latency, popups on/off, aria-label stripping, error flags, price multipliers, splash delay. Our perturbation engine can drive these at runtime, which is strictly more powerful than their static flags.
- Recording **intermediate UI state** (cart contents, chosen variant) in addition to final orders. DashDish's diff misses cart state entirely.
- Their "try it yourself, copy /finish, write evals against it" workflow, as an authoring tool for our task writers.

**Avoid:**
- Keeping graded state in client storage that the agent can read (`/finish` is public).
- Diffs keyed by array index (`added."0"`), which make brittle JMESPath queries. Use stable IDs.
- A wall clock or frozen dates; keep everything on the sim clock.
- Inconsistent totals (drawer vs checkout, Staynb's line items vs total).
- Silently set defaults (`isGift:true`, pre-selected tip) unless they are deliberate, graded traps.
- Controls that do nothing (search button, location picker), unless they are deliberate decoys that we track.
- Pages that depend on a latency setting to render.
- Storing card numbers or CVV in state.

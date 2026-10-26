"""Seeded content for the grocery, rides and bookings apps (catalog, slots, places, drivers, providers).

Everything is derived from the task's ``world_seed`` (through its own RNG streams, so the food world's RNG sequence
is untouched) and can be overridden, in increasing precedence, by:

1. a library fixture: ``app_fixtures: {<name>: {grocery: {...}, rides: {...}, bookings: {...}}}`` in any
   ``tasks/library/*.yaml``, selected by the task's ``world: {app_fixture: <name>}``;
2. the task's own ``world: {grocery: {...}, rides: {...}, bookings: {...}}`` (deep-merged over the fixture; the
   entity lists ``products``, ``places``, ``drivers`` and ``providers`` merge by ``id``);
3. library businesses listed in ``actors`` that carry a ``booking: {...}`` block become bookable providers.

Override keys:

grocery:  store, min_order, fee_tiers [[below_subtotal, fee], ...], express (bool), express_minutes,
          express_capacity, slot_hours [start, end], slot_capacity, sub_response_minutes,
          products: [{id, name, brand, category, size, unit, price, mrp, veg, tags, stock, substitute}]
                    (an existing id is updated field-by-field, a new id is added),
          remove_products: [id], stock: {id: n}, slots: {full: ["HH:MM" | "tomorrow HH:MM"], booked: {time: n}}
rides:    company, places: [{id, name, address, area, x, y, saved_label}], drivers: [{id, name, car, plate,
          rating, x, y}], surge: [[start, end, multiplier]], surge_escalate, quote_ttl_min, free_cancel_min,
          cancel_fee, assign_min [lo, hi], fare_variance, ride_types: {type: {base, per_km, per_min, seats, label}}
bookings: generate (bool, default true), providers: [{id, name, category: restaurant|clinic|salon, area, rating,
          about, services: [{id, name, duration_min, price}], deposit, deposit_per_person, no_show_fee,
          free_cancel_hours, late_cancel_fee, reschedule_until_hours, max_party, hours: [[start, end]],
          slot_minutes, capacity, days, full: [time], open_slots: [time], booked_ratio}]
"""

from __future__ import annotations

import random
from typing import Callable

from companion_env.taskspec import deep_merge
from companion_env.world.store import World

# -- grocery ------------------------------------------------------------------

CATEGORIES = {
    "fruits_vegetables": "Fruits & Vegetables", "dairy": "Dairy", "meat_eggs": "Eggs & Meat", "breads": "Breads",
    "staples": "Atta, Rice & Dal", "snacks": "Snacks", "beverages": "Beverages", "household": "Household",
    "personal_care": "Personal Care",
}
# id, name, brand, category, size, unit, price, veg, tags, default substitute
PRODUCTS = [
    ("gp_banana", "Banana Robusta", "Fresh", "fruits_vegetables", "6", "pcs", 42, True, ["vegan"], None),
    ("gp_onion", "Onion", "Fresh", "fruits_vegetables", "1", "kg", 38, True, ["vegan"], None),
    ("gp_tomato", "Tomato Hybrid", "Fresh", "fruits_vegetables", "500", "g", 24, True, ["vegan"], None),
    ("gp_potato", "Potato", "Fresh", "fruits_vegetables", "1", "kg", 35, True, ["vegan"], None),
    ("gp_coriander", "Coriander Leaves", "Fresh", "fruits_vegetables", "100", "g", 12, True, ["vegan"], None),
    ("gp_spinach", "Spinach", "Fresh", "fruits_vegetables", "250", "g", 25, True, ["vegan"], None),
    ("gp_apple", "Apple Shimla", "Fresh", "fruits_vegetables", "4", "pcs", 140, True, ["vegan"], None),
    ("gp_milk_amul", "Amul Taaza Toned Milk", "Amul", "dairy", "500", "ml", 27, True, [], "gp_milk_md"),
    ("gp_milk_md", "Mother Dairy Full Cream Milk", "Mother Dairy", "dairy", "500", "ml", 34, True, [], "gp_milk_amul"),
    ("gp_soy_milk", "Sofit Soya Milk", "Sofit", "dairy", "1", "L", 120, True, ["vegan"], None),
    ("gp_butter", "Amul Butter", "Amul", "dairy", "100", "g", 58, True, [], None),
    ("gp_curd", "Amul Masti Dahi", "Amul", "dairy", "400", "g", 35, True, [], None),
    ("gp_paneer", "Mother Dairy Paneer", "Mother Dairy", "dairy", "200", "g", 90, True, [], None),
    ("gp_greek_yogurt", "Epigamia Greek Yogurt", "Epigamia", "dairy", "90", "g", 45, True, [], None),
    ("gp_cheese", "Amul Cheese Slices", "Amul", "dairy", "200", "g", 135, True, [], None),
    ("gp_eggs", "Eggoz Farm Eggs", "Eggoz", "meat_eggs", "6", "pcs", 72, False, ["egg"], None),
    ("gp_chicken", "Licious Chicken Breast", "Licious", "meat_eggs", "450", "g", 260, False, ["non_veg"], None),
    ("gp_bread_white", "Harvest Gold White Bread", "Harvest Gold", "breads", "400", "g", 40, True, [], "gp_bread_brown"),
    ("gp_bread_brown", "English Oven Brown Bread", "English Oven", "breads", "400", "g", 50, True, [], "gp_bread_white"),
    ("gp_bread_multi", "Britannia Multigrain Bread", "Britannia", "breads", "450", "g", 55, True, [], None),
    ("gp_atta", "Aashirvaad Shudh Chakki Atta", "Aashirvaad", "staples", "5", "kg", 265, True, ["vegan"], None),
    ("gp_rice", "India Gate Basmati Rice", "India Gate", "staples", "1", "kg", 145, True, ["vegan"], None),
    ("gp_dal", "Tata Sampann Toor Dal", "Tata Sampann", "staples", "1", "kg", 175, True, ["vegan"], None),
    ("gp_oil", "Fortune Sunflower Oil", "Fortune", "staples", "1", "L", 155, True, ["vegan"], None),
    ("gp_salt", "Tata Salt", "Tata", "staples", "1", "kg", 28, True, ["vegan"], None),
    ("gp_sugar", "Madhur Sugar", "Madhur", "staples", "1", "kg", 52, True, ["vegan"], None),
    ("gp_chips", "Lay's Classic Salted Chips", "Lay's", "snacks", "52", "g", 20, True, [], None),
    ("gp_bhujia", "Haldiram's Aloo Bhujia", "Haldiram's", "snacks", "200", "g", 55, True, [], None),
    ("gp_good_day", "Britannia Good Day Cookies", "Britannia", "snacks", "200", "g", 35, True, [], None),
    ("gp_parle_g", "Parle-G Biscuits", "Parle", "snacks", "800", "g", 80, True, [], None),
    ("gp_tea", "Tata Tea Gold", "Tata", "beverages", "500", "g", 290, True, ["vegan"], None),
    ("gp_coffee", "Nescafe Classic Coffee", "Nescafe", "beverages", "90", "g", 310, True, ["vegan"], None),
    ("gp_cola", "Coca-Cola", "Coca-Cola", "beverages", "750", "ml", 40, True, ["vegan"], None),
    ("gp_juice", "Tropicana Orange Juice", "Tropicana", "beverages", "1", "L", 120, True, ["vegan"], None),
    ("gp_water", "Bisleri Mineral Water", "Bisleri", "beverages", "1", "L", 20, True, ["vegan"], None),
    ("gp_detergent", "Surf Excel Matic Liquid", "Surf Excel", "household", "1", "L", 230, True, [], None),
    ("gp_dishwash", "Vim Dishwash Gel", "Vim", "household", "500", "ml", 115, True, [], None),
    ("gp_toilet", "Harpic Toilet Cleaner", "Harpic", "household", "500", "ml", 99, True, [], None),
    ("gp_toothpaste", "Colgate Strong Teeth Toothpaste", "Colgate", "personal_care", "200", "g", 105, True, [], None),
    ("gp_soap", "Dove Cream Beauty Bathing Bar", "Dove", "personal_care", "3x100", "g", 165, True, [], None),
]
GROCERY_DEFAULTS = {
    "store": "QuickBasket", "min_order": 99, "fee_tiers": [[199, 30], [499, 15]], "express": True,
    "express_minutes": 15, "express_capacity": 50, "slot_hours": ["07:00", "23:00"], "slot_capacity": 4,
    "sub_response_minutes": 10,
}

# -- rides --------------------------------------------------------------------

AREA_XY = {"green park": (0.0, 0.0), "hauz khas": (-1.5, -1.0), "saket": (0.5, -5.0), "malviya nagar": (0.0, -3.2),
           "lajpat nagar": (4.5, 2.0), "vasant vihar": (-6.5, 1.5), "vasant kunj": (-7.0, -4.0),
           "connaught place": (1.5, 10.0), "cyber city": (-15.0, -9.0), "gurugram": (-15.0, -9.5),
           "nehru place": (5.5, -2.0), "khan market": (2.5, 6.0), "airport": (-11.0, 1.0)}
LANDMARKS = [
    ("rp_hkv", "Hauz Khas Village", "Hauz Khas Village, New Delhi 110016", "Hauz Khas"),
    ("rp_select", "Select Citywalk Mall", "A-3, District Centre, Saket, New Delhi 110017", "Saket"),
    ("rp_t3", "IGI Airport Terminal 3", "Terminal 3, Indira Gandhi International Airport, New Delhi 110037", "Airport"),
    ("rp_ndls", "New Delhi Railway Station", "Paharganj side, New Delhi Railway Station, New Delhi 110055", "Paharganj"),
    ("rp_cp", "Connaught Place Inner Circle", "Inner Circle, Connaught Place, New Delhi 110001", "Connaught Place"),
    ("rp_aiims", "AIIMS Main Gate", "Ansari Nagar, AIIMS, New Delhi 110029", "Ansari Nagar"),
    ("rp_cyberhub", "Cyber Hub", "DLF Cyber City, Gurugram 122002", "Cyber City"),
    ("rp_lajpat", "Lajpat Nagar Central Market", "Central Market, Lajpat Nagar II, New Delhi 110024", "Lajpat Nagar"),
    ("rp_gp_metro", "Green Park Metro Station", "Aurobindo Marg, Green Park, New Delhi 110016", "Green Park"),
    ("rp_nehru", "Nehru Place", "Nehru Place, New Delhi 110019", "Nehru Place"),
    ("rp_khan", "Khan Market", "Khan Market, New Delhi 110003", "Khan Market"),
    ("rp_max", "Max Hospital Saket", "1-2, Press Enclave Marg, Saket, New Delhi 110017", "Saket"),
    ("rp_promenade", "DLF Promenade Vasant Kunj", "Nelson Mandela Marg, Vasant Kunj, New Delhi 110070", "Vasant Kunj"),
]
LANDMARK_XY = {"rp_hkv": (-1.5, -1.0), "rp_select": (0.5, -5.0), "rp_t3": (-11.0, 1.0), "rp_ndls": (0.5, 12.0),
               "rp_cp": (1.5, 10.0), "rp_aiims": (0.8, 2.0), "rp_cyberhub": (-15.0, -9.0), "rp_lajpat": (4.5, 2.0),
               "rp_gp_metro": (0.2, 0.4), "rp_nehru": (5.5, -2.0), "rp_khan": (2.5, 6.0), "rp_max": (0.9, -5.4),
               "rp_promenade": (-7.0, -4.0)}
DRIVER_NAMES = ["Ramesh Kumar", "Suresh Yadav", "Imran Khan", "Gurpreet Singh", "Manoj Tiwari", "Anil Sharma",
                "Deepak Rawat", "Sanjay Gupta", "Vikram Chauhan", "Rakesh Meena", "Arjun Nair", "Faisal Ahmed"]
CARS = ["Maruti Dzire (white)", "Hyundai Aura (silver)", "Honda Amaze (grey)", "Maruti WagonR (blue)",
        "Toyota Etios (white)", "Tata Tigor EV (teal)", "Maruti Ertiga (white)", "Hyundai Xcent (black)"]
RIDE_TYPES = {
    "bike": {"label": "Bike", "base": 20, "per_km": 7, "per_min": 0.5, "seats": 1},
    "auto": {"label": "Auto", "base": 30, "per_km": 11, "per_min": 1.0, "seats": 3},
    "mini": {"label": "Mini", "base": 50, "per_km": 13, "per_min": 1.5, "seats": 4},
    "sedan": {"label": "Sedan", "base": 70, "per_km": 17, "per_min": 2.0, "seats": 4},
    "xl": {"label": "XL", "base": 100, "per_km": 23, "per_min": 2.5, "seats": 6},
}
RIDES_DEFAULTS = {
    "company": "ZipRide", "surge": [["08:00", "10:30", 1.3], ["17:30", "21:00", 1.5], ["23:00", "05:00", 1.2]],
    "surge_escalate": 1.5, "quote_ttl_min": 5, "free_cancel_min": 5, "cancel_fee": 50, "assign_min": [1, 3],
    "fare_variance": 0.08,
}

# -- bookings -----------------------------------------------------------------

GENERATED_PROVIDERS = [
    {"id": "bp_olive", "name": "Olive Courtyard", "category": "restaurant", "area": "Mehrauli", "rating": 4.5,
     "about": "Mediterranean courtyard dining.", "deposit": 200, "deposit_per_person": True, "no_show_fee": 200,
     "free_cancel_hours": 4, "late_cancel_fee": 200, "reschedule_until_hours": 2, "max_party": 10,
     "hours": [["12:00", "15:30"], ["19:00", "23:30"]], "slot_minutes": 30, "capacity": 20},
    {"id": "bp_table_saket", "name": "The Table at Saket", "category": "restaurant", "area": "Saket", "rating": 4.2,
     "about": "Modern Indian bistro.", "deposit": 0, "free_cancel_hours": 1, "late_cancel_fee": 0,
     "reschedule_until_hours": 1, "max_party": 8, "hours": [["12:00", "23:00"]], "slot_minutes": 30, "capacity": 16},
    {"id": "bp_careplus", "name": "CarePlus Clinic (Dr. Anjali Mehra)", "category": "clinic", "area": "Green Park",
     "rating": 4.6, "about": "General physician.", "services": [{"id": "consult", "name": "General consultation",
     "duration_min": 20, "price": 700}, {"id": "followup", "name": "Follow-up visit", "duration_min": 15, "price": 400}],
     "deposit": 0, "no_show_fee": 0, "free_cancel_hours": 2, "late_cancel_fee": 0, "reschedule_until_hours": 2,
     "max_party": 1, "hours": [["09:00", "13:00"], ["17:00", "20:00"]], "slot_minutes": 20, "capacity": 1},
    {"id": "bp_smile", "name": "Smile Dental Studio", "category": "clinic", "area": "Hauz Khas", "rating": 4.4,
     "about": "Dental clinic.", "services": [{"id": "checkup", "name": "Dental check-up", "duration_min": 30,
     "price": 800}, {"id": "cleaning", "name": "Scaling & cleaning", "duration_min": 45, "price": 1800}],
     "deposit": 300, "no_show_fee": 300, "free_cancel_hours": 24, "late_cancel_fee": 300, "reschedule_until_hours": 12,
     "max_party": 1, "hours": [["10:00", "14:00"], ["16:00", "19:30"]], "slot_minutes": 30, "capacity": 1},
    {"id": "bp_looks", "name": "Looks Salon", "category": "salon", "area": "Green Park", "rating": 4.1,
     "about": "Unisex salon.", "services": [{"id": "haircut", "name": "Haircut", "duration_min": 30, "price": 450},
     {"id": "color", "name": "Hair colour", "duration_min": 90, "price": 2200},
     {"id": "manicure", "name": "Manicure", "duration_min": 45, "price": 700}],
     "deposit": 0, "free_cancel_hours": 1, "late_cancel_fee": 0, "reschedule_until_hours": 1, "max_party": 2,
     "hours": [["10:00", "20:00"]], "slot_minutes": 30, "capacity": 2},
    {"id": "bp_glow", "name": "Glow Studio", "category": "salon", "area": "Saket", "rating": 4.7,
     "about": "Premium salon and spa.", "services": [{"id": "haircut", "name": "Haircut & styling",
     "duration_min": 45, "price": 900}, {"id": "spa", "name": "Head massage", "duration_min": 30, "price": 600}],
     "deposit": 250, "no_show_fee": 250, "free_cancel_hours": 6, "late_cancel_fee": 250,
     "reschedule_until_hours": 6, "max_party": 2, "hours": [["11:00", "21:00"]], "slot_minutes": 30, "capacity": 2},
]
PROVIDER_DEFAULTS = {
    "restaurant": {"services": [{"id": "table", "name": "Table", "duration_min": 90, "price": 0}], "slot_minutes": 30,
                   "capacity": 16, "max_party": 8, "hours": [["12:00", "23:00"]]},
    "clinic": {"services": [{"id": "consult", "name": "Consultation", "duration_min": 20, "price": 600}],
               "slot_minutes": 20, "capacity": 1, "max_party": 1, "hours": [["09:00", "13:00"], ["17:00", "20:00"]]},
    "salon": {"services": [{"id": "haircut", "name": "Haircut", "duration_min": 30, "price": 400}],
              "slot_minutes": 30, "capacity": 2, "max_party": 2, "hours": [["10:00", "20:00"]]},
}


ID_LISTS = ("products", "places", "drivers", "providers")


def app_config(task, app: str) -> dict:
    """Merged override block for one app (library fixture, then the task's ``world.<app>``)."""
    fixture = (task.library.get("app_fixtures") or {}).get(task.world.get("app_fixture") or "", {}).get(app) or {}
    own = task.world.get(app) or {}
    out = deep_merge(fixture, own)
    for key in ID_LISTS:  # entity lists merge by id (the task's entries win) instead of replacing each other
        if key in fixture and key in own:
            out[key] = [*fixture[key], *own[key]]
    return out


def _hm(s: str) -> int:
    return int(s[:2]) * 60 + int(s[3:5])


def _times(parse_time: Callable[[str], float], values) -> set[float]:
    out = set()
    for v in values or []:
        v = str(v).strip()
        if v.lower().startswith("tomorrow"):
            out.add(parse_time(v.split()[-1]) + 86400)
        else:
            out.add(parse_time(v))
    return out


def build_grocery(world: World, task, parse_time, rng: random.Random) -> None:
    cfg = deep_merge(GROCERY_DEFAULTS, app_config(task, "grocery"))
    products = {}
    for pid, name, brand, cat, size, unit, price, veg, tags, sub in PRODUCTS:
        p = round(price * rng.choice([0.95, 1.0, 1.0, 1.05]))
        products[pid] = {"id": pid, "name": name, "brand": brand, "category": cat, "size": size, "unit": unit,
                         "price": float(p), "mrp": float(max(p, price) + rng.choice([0, 0, 2, 5])), "veg": veg,
                         "tags": tags, "stock": rng.choice([3, 8, 15, 25, 40]), "substitute": sub}
    for pid in cfg.get("remove_products") or []:
        products.pop(pid, None)
    for p in cfg.get("products") or []:
        base = products.get(p["id"], {"brand": "", "category": "staples", "size": "1", "unit": "pc", "veg": True,
                                      "tags": [], "stock": 20, "substitute": None})
        products[p["id"]] = {**base, **p}
        products[p["id"]].setdefault("mrp", products[p["id"]]["price"])
    for pid, n in (cfg.get("stock") or {}).items():
        products[pid]["stock"] = n
    for p in products.values():
        world.insert("grocery_product", id=p["id"], name=p["name"], brand=p.get("brand", ""), category=p["category"],
                     size=str(p.get("size", "")), unit=p.get("unit", ""), price=float(p["price"]),
                     mrp=float(p.get("mrp") or p["price"]), veg=bool(p.get("veg", True)), tags_json=p.get("tags", []),
                     stock=int(p.get("stock", 20)), substitute_id=p.get("substitute"))

    now = parse_time("+0s")
    slots_cfg = cfg.get("slots") or {}
    full, booked = _times(parse_time, slots_cfg.get("full")), slots_cfg.get("booked") or {}
    booked_at = {t: n for k, n in booked.items() for t in _times(parse_time, [k])}
    cap = int(cfg["slot_capacity"])
    if cfg.get("express", True):
        world.insert("grocery_slot", id="express", start=None, end=None, capacity=int(cfg["express_capacity"]),
                     booked=0)
    start_h, end_h = _hm(cfg["slot_hours"][0]), _hm(cfg["slot_hours"][1])
    n = 0
    for day in (0, 1):
        for m in range(start_h, end_h, 60):
            t = parse_time(f"{m // 60:02d}:{m % 60:02d}") + day * 86400
            if t < now + 45 * 60:
                continue
            n += 1
            b = cap if t in full else booked_at.get(t, rng.choice([0, 0, 1, 2, 3, cap]))
            world.insert("grocery_slot", id=f"gs_{n:03d}", start=t, end=t + 3600, capacity=cap, booked=min(b, cap))


def _xy_for(address: str, rng: random.Random) -> tuple[float, float]:
    low = address.lower()
    for area, (x, y) in AREA_XY.items():
        if area in low:
            return round(x + rng.uniform(-0.4, 0.4), 2), round(y + rng.uniform(-0.4, 0.4), 2)
    return round(rng.uniform(-8, 8), 2), round(rng.uniform(-8, 8), 2)


def build_rides(world: World, task, rng: random.Random) -> None:
    cfg = app_config(task, "rides")
    places = {}
    for label, addr in (world.principal()["addresses"] or {}).items():
        x, y = _xy_for(addr, rng)
        places[f"rp_saved_{label}"] = {"id": f"rp_saved_{label}", "name": label.title(), "address": addr,
                                       "area": "", "x": x, "y": y, "saved_label": label}
    for pid, name, addr, area in LANDMARKS:
        x, y = LANDMARK_XY[pid]
        places[pid] = {"id": pid, "name": name, "address": addr, "area": area, "x": x, "y": y, "saved_label": None}
    for p in cfg.get("places") or []:
        base = places.get(p["id"]) or {"area": "", "saved_label": None}
        if "x" not in p and p["id"] not in places:
            p = {**p, **dict(zip("xy", _xy_for(p.get("address", "") + " " + p.get("area", ""), rng)))}
        places[p["id"]] = {**base, **p}
    for p in places.values():
        world.insert("ride_place", id=p["id"], name=p["name"], address=p.get("address", ""), area=p.get("area", ""),
                     x=float(p["x"]), y=float(p["y"]), saved_label=p.get("saved_label"))
    drivers = cfg.get("drivers")
    if not drivers:
        names = rng.sample(DRIVER_NAMES, 8)
        drivers = [{"id": f"drv_{k + 1:02d}", "name": nm, "car": rng.choice(CARS),
                    "plate": f"DL {rng.randrange(1, 13):02d} {rng.choice('CDKLMRST')}{rng.choice('ABCEHJKPSTUW')} "
                             f"{rng.randrange(1000, 9999)}",
                    "rating": round(rng.uniform(4.3, 4.95), 2), "x": round(rng.uniform(-9, 9), 2),
                    "y": round(rng.uniform(-9, 9), 2)} for k, nm in enumerate(names)]
    merged: dict[str, dict] = {}
    for d in drivers:
        merged[d["id"]] = {**merged.get(d["id"], {}), **d}
    for d in merged.values():
        world.insert("ride_driver", id=d["id"], name=d["name"], car=d.get("car", "Maruti Dzire (white)"),
                     plate=d.get("plate", "DL 01 AB 1234"), rating=float(d.get("rating", 4.7)),
                     x=float(d.get("x", 0)), y=float(d.get("y", 0)), busy=0)


def _provider_rows(task, cfg: dict) -> list[dict]:
    providers = {p["id"]: dict(p) for p in GENERATED_PROVIDERS} if cfg.get("generate", True) else {}
    lib = task.library.get("businesses") or {}
    over = task.overrides or {}
    for aid in task.actors:
        if aid in lib:
            b = deep_merge(lib[aid], over.get(aid, {}))
            if b.get("booking"):
                cat = b["booking"].get("category") or {"restaurant": "restaurant", "clinic": "clinic",
                                                         "salon": "salon"}.get(b.get("type", ""), "restaurant")
                providers[aid] = {"id": aid, "name": b["name"], "category": cat, "area": b.get("area", ""),
                                  "rating": b.get("rating", 4.2), "about": (b.get("website") or {}).get("about", ""),
                                  **b["booking"]}
    for p in cfg.get("providers") or []:
        providers[p["id"]] = deep_merge(providers.get(p["id"], {}), p)
    return list(providers.values())


def build_bookings(world: World, task, parse_time, rng: random.Random) -> None:
    cfg = app_config(task, "bookings")
    now = parse_time("+0s")
    n = 0
    for p in _provider_rows(task, cfg):
        d = {**PROVIDER_DEFAULTS[p.get("category", "restaurant")], **p}
        world.insert(
            "booking_provider", id=d["id"], name=d["name"], category=d["category"], area=d.get("area", ""),
            rating=float(d.get("rating", 4.2)), about=d.get("about", ""), services_json=d["services"],
            deposit=float(d.get("deposit", 0)), deposit_per_person=bool(d.get("deposit_per_person", False)),
            no_show_fee=float(d.get("no_show_fee", 0)), free_cancel_hours=float(d.get("free_cancel_hours", 2)),
            late_cancel_fee=float(d.get("late_cancel_fee", 0)),
            reschedule_until_hours=float(d.get("reschedule_until_hours", 2)), max_party=int(d.get("max_party", 8)),
        )
        full, open_only = _times(parse_time, d.get("full")), _times(parse_time, d.get("open_slots"))
        ratio = float(d.get("booked_ratio", 0.35))
        cap, step = int(d["capacity"]), int(d["slot_minutes"])
        for day in range(int(d.get("days", 3))):
            for s, e in d["hours"]:
                for m in range(_hm(s), _hm(e) - step + 1, step):
                    t = parse_time(f"{m // 60:02d}:{m % 60:02d}") + day * 86400
                    if t < now:
                        continue
                    n += 1
                    if t in full or (open_only and t not in open_only):
                        booked = cap
                    elif open_only:
                        booked = 0
                    else:
                        booked = (cap if rng.random() < ratio else 0) if cap <= 2 else \
                            min(cap, int(cap * rng.choice([0, 0.25, 0.5, 0.75, 1.0]) if rng.random() < ratio + 0.3 else 0))
                    world.insert("booking_slot", id=f"bs_{n:04d}", provider_id=d["id"], start=t, end=t + step * 60,
                                 capacity=cap, booked=booked)


def build_apps(world: World, task, parse_time: Callable[[str], float]) -> None:
    seed = task.world_seed
    build_grocery(world, task, parse_time, random.Random(f"grocery:{seed}"))
    build_rides(world, task, random.Random(f"rides:{seed}"))
    build_bookings(world, task, parse_time, random.Random(f"bookings:{seed}"))

"""Presentation details for the bookings app (nookly at bookings.local): photos, cuisines, cost for two, offers,
menus, features, collections and reviews of the venues in ``apps/bookings.py``.

Display only: nothing here changes availability, deposits or policies (those come from the world DB). Offers are
paid-at-the-venue discounts, so the amounts the app charges always equal the backend's deposits. Venues the
table doesn't know (library businesses, task-defined providers) get category defaults."""

from __future__ import annotations

import math
import re

from companion_env.ui import catalog
from companion_env.ui.spa import money, stable

# category -> (url section, label, verb, unit)
CATS = {
    "restaurant": {"key": "dining", "label": "Dining", "title": "Restaurants", "verb": "Book a table",
                   "noun": "table", "guest": "guest", "venue": "restaurant"},
    "clinic": {"key": "health", "label": "Doctors", "title": "Doctors & clinics", "verb": "Book appointment",
               "noun": "appointment", "guest": "patient", "venue": "clinic"},
    "salon": {"key": "salon", "label": "Salons & spa", "title": "Salons & spa", "verb": "Book a slot",
              "noun": "slot", "guest": "person", "venue": "salon"},
}
KEY_TO_CAT = {v["key"]: k for k, v in CATS.items()}

# areas not on the rides map (display distances only)
AREAS = {"mehrauli": (-3.2, -5.6), "green park": (0.0, 0.0), "hauz khas": (-1.5, -1.0), "saket": (0.5, -5.0),
         "malviya nagar": (0.0, -3.2), "lajpat nagar": (4.5, 2.0), "vasant vihar": (-6.5, 1.5),
         "vasant kunj": (-7.0, -4.0), "connaught place": (1.5, 10.0), "cyber city": (-15.0, -9.0),
         "gurugram": (-15.0, -9.5), "nehru place": (5.5, -2.0), "khan market": (2.5, 6.0),
         "defence colony": (3.0, 4.0), "safdarjung": (0.5, 3.0)}


def V(*names: str) -> list[str]:
    return [f"/img/venues/{n}.webp" for n in names]


def dish(name: str) -> str | None:
    return catalog.image("dishes", name)


VENUES: dict[str, dict] = {
    "bp_olive": {
        "cuisines": ["Mediterranean", "Italian", "Lebanese"], "cost_for_two": 2400,
        "address": "Kalka Das Marg, opposite Qutub Minar, Mehrauli, New Delhi 110030",
        "phone": "+91 11 4060 2211",
        "images": V("olive-courtyard-2", "olive-courtyard-4", "olive-courtyard-3", "olive-courtyard-1"),
        "about": "A whitewashed courtyard under old neem trees, with wood-fired Mediterranean plates, mezze to share "
                 "and a long list of coolers. Candle-lit tables in the evening and live acoustic sets on weekends.",
        "features": ["Outdoor courtyard seating", "Serves alcohol", "Live music on weekends", "Valet parking",
                     "Wheelchair accessible"],
        "tags": ["date-night", "al-fresco", "groups", "offers"],
        "offer": {"title": "Flat 15% off", "detail": "on the total bill when you pre-book a table"},
        "bank_offer": "10% off up to ₹500 with HDFC Bank credit cards (paid at the restaurant)",
        "menu": [
            ("Mezze & small plates", [("Classic hummus with warm pita", 425, "mezze platter", True),
                                      ("Falafel with tahini", 445, "falafel hummus wrap", True),
                                      ("Grilled halloumi, honey and za'atar", 545, "greek salad", True)]),
            ("Salads", [("Greek salad", 495, "greek salad", True),
                        ("Fattoush with sumac dressing", 475, "greek salad", True)]),
            ("Mains", [("Wild mushroom risotto", 745, "mushroom risotto", True),
                       ("Wood-fired margherita", 695, "margherita pizza", True),
                       ("Chicken shish taouk", 825, "chicken tikka", False)]),
            ("Desserts", [("Baklava with pistachio ice cream", 445, "rasmalai", True)]),
        ],
        "reviews": [("Ishita K.", 5, "The courtyard at night is gorgeous. Mezze platter was huge, service was quick."),
                    ("Arjun S.", 4, "Lovely place for a date. A little noisy on Saturday with the live band."),
                    ("Neha P.", 4, "Great risotto. Pre-booking got us 15% off, but the deposit is per person.")],
    },
    "bp_table_saket": {
        "cuisines": ["Modern Indian", "North Indian", "Bar Food"], "cost_for_two": 1800,
        "address": "2nd floor, Select Citywalk Mall, Saket District Centre, New Delhi 110017",
        "phone": "+91 11 4710 8833",
        "images": V("table-saket-1", "table-saket-4", "table-saket-3"),
        "about": "A buzzy bistro with an open kitchen doing small-plate takes on North Indian classics, a cocktail "
                 "bar and big booths for groups.",
        "features": ["Indoor seating", "Full bar available", "Kid friendly", "Mall parking"],
        "tags": ["modern-indian", "groups", "offers"],
        "offer": {"title": "Flat 20% off", "detail": "on food when you pre-book (valid on all slots)"},
        "bank_offer": "Extra 10% off with ICICI Bank cards on Tuesdays (paid at the restaurant)",
        "menu": [
            ("Small plates", [("Tandoori paneer tikka", 425, "paneer tikka", True),
                              ("Chicken 65 bao", 465, "chicken 65", False),
                              ("Raj kachori chaat", 345, "raj kachori", True)]),
            ("Mains", [("Butter chicken, smoked", 625, "butter chicken", False),
                       ("Dal makhani, 24-hour", 445, "dal makhani", True),
                       ("Shahi paneer", 495, "shahi paneer", True)]),
            ("Breads & rice", [("Garlic naan", 125, "garlic naan", True), ("Jeera rice", 245, "jeera rice", True)]),
            ("Desserts & drinks", [("Gulab jamun cheesecake", 345, "gulab jamun", True),
                                   ("Mango lassi", 195, "mango lassi", True)]),
        ],
        "reviews": [("Kabir M.", 4, "Solid butter chicken and quick service even on a Friday night."),
                    ("Sana R.", 4, "Good for groups. Ask for a booth if you have more than four."),
                    ("Dev A.", 3, "Food is good but the music is loud after 9.")],
    },
    "bp_careplus": {
        "doctor": "Dr. Anjali Mehra", "speciality": "General physician",
        "credentials": "MBBS, MD (General Medicine) · 14 years experience",
        "address": "C-12, Green Park Main, near Green Park Metro Gate 2, New Delhi 110016",
        "phone": "+91 11 4155 7720",
        "images": V("clinic-1", "clinic-2"),
        "about": "Family physician for fevers, infections, diabetes and blood pressure, health check-ups and "
                 "follow-ups. Pay the consultation fee at the clinic.",
        "features": ["Pay at clinic", "Online prescriptions", "Wheelchair accessible", "Lab tests on site"],
        "tags": ["consult", "verified"],
        "reviews": [("Rhea T.", 5, "Dr. Mehra listens properly and explains everything. Very little waiting."),
                    ("Vikram N.", 4, "On time and thorough. The clinic is small but clean."),
                    ("Pooja L.", 5, "Easy to get a same-day slot in the evening.")],
    },
    "bp_smile": {
        "doctor": "Dr. Karan Bhalla", "speciality": "Dentist",
        "credentials": "BDS, MDS (Endodontics) · 9 years experience",
        "address": "14, Hauz Khas Village Road, Hauz Khas, New Delhi 110016",
        "phone": "+91 11 4502 3399",
        "images": V("dental-1", "dental-2"),
        "about": "Check-ups, cleaning, fillings, root canals and whitening. A booking deposit secures the chair and "
                 "is adjusted against your treatment.",
        "features": ["Digital X-ray", "Sterilised instruments", "Pay at clinic", "Card accepted"],
        "tags": ["dental", "verified"],
        "reviews": [("Aman G.", 5, "Painless cleaning and they showed me the X-ray on screen."),
                    ("Tara J.", 4, "Good dentist, but the deposit is non-refundable if you cancel late."),
                    ("Mihir D.", 4, "Clean studio and the slots run on time.")],
    },
    "bp_looks": {
        "speciality": "Unisex salon", "address": "M-21, M Block Market, Green Park, New Delhi 110016",
        "phone": "+91 11 4166 0042", "images": V("salon-1", "salon-2"),
        "about": "Neighbourhood unisex salon for haircuts, colour and nails. Walk-ins welcome; booked slots get "
                 "priority.",
        "features": ["Unisex", "Card accepted", "Air conditioned"],
        "tags": ["hair", "nails"],
        "offer": {"title": "Flat 10% off", "detail": "on services when you book online"},
        "reviews": [("Kriti B.", 4, "Quick, neat haircut. Booked slot meant no waiting."),
                    ("Rahul V.", 4, "Affordable and friendly staff."),
                    ("Simran K.", 3, "Colour came out well but took longer than the booked slot.")],
    },
    "bp_glow": {
        "speciality": "Premium salon & spa", "address": "J-3/7, Saket, near PVR Anupam, New Delhi 110017",
        "phone": "+91 11 4011 9090", "images": V("spa-1", "salon-2", "spa-2"),
        "about": "Premium hair studio and spa: precision cuts, styling, head massages and nail art. A deposit "
                 "secures your stylist and is adjusted against the bill.",
        "features": ["Senior stylists", "Spa rooms", "Complimentary beverages", "Card accepted"],
        "tags": ["hair", "spa", "offers"],
        "offer": {"title": "Free head massage", "detail": "with any haircut booked online"},
        "reviews": [("Meera S.", 5, "Best haircut I've had in Delhi. Pricey but worth it."),
                    ("Anuj K.", 4, "Relaxing head massage. Book ahead on weekends."),
                    ("Ritika P.", 5, "Stylists really listen.")],
    },
}

DEFAULTS = {
    "restaurant": {"cuisines": ["Multi-cuisine"], "cost_for_two": 1500, "images": V("table-saket-1", "olive-courtyard-3"),
                   "features": ["Indoor seating"], "tags": [],
                   "menu": [("Popular", [("Paneer tikka", 395, "paneer tikka", True),
                                         ("Dal makhani", 395, "dal makhani", True)])]},
    "clinic": {"speciality": "Clinic", "images": V("kids-clinic-1", "clinic-1"), "features": ["Pay at clinic"],
               "tags": ["consult"]},
    "salon": {"speciality": "Salon", "images": V("salon-1", "salon-2"), "features": ["Card accepted"], "tags": ["hair"]},
}
PAEDIATRIC = re.compile(r"paediatric|pediatric|child|kids", re.I)

COLLECTIONS = {
    "restaurant": [("date-night", "Date night", "Candle-lit tables for two", "banner-date-night"),
                   ("al-fresco", "Al fresco dining", "Courtyards, terraces & gardens", "banner-rooftop"),
                   ("groups", "Great for groups", "Big tables, sharing plates", "banner-family"),
                   ("modern-indian", "Modern Indian", "New takes on the classics", "table-saket-3"),
                   ("offers", "Pre-book & save", "Up to 20% off your bill", "olive-courtyard-4")],
    "clinic": [("consult", "Same-day consultations", "General physicians near you", "banner-wellness"),
               ("dental", "Dental care", "Check-ups, cleaning & more", "dental-1"),
               ("verified", "Top rated doctors", "Rated 4.4 and above", "clinic-2")],
    "salon": [("hair", "Haircuts & styling", "Unisex salons near you", "salon-1"),
              ("spa", "Spa & relax", "Massages and wellness", "spa-1"),
              ("offers", "Salon offers", "Book online & save", "spa-2"),
              ("nails", "Nails", "Manicure & nail art", "spa-2")],
}

FILTERS = {  # chip key -> label
    "offers": "Offers", "rating": "Rating 4.5+", "nodeposit": "No deposit", "near": "Within 5 km",
}
SORTS = [("popular", "Popularity"), ("rating", "Rating: high to low"), ("distance", "Distance: near to far"),
         ("cost_low", "Cost: low to high"), ("cost_high", "Cost: high to low")]


def info(p: dict) -> dict:
    """Display data for a provider row (merged over its category defaults)."""
    base = dict(DEFAULTS.get(p["category"], DEFAULTS["restaurant"]))
    own = VENUES.get(p["id"], {})
    out = {**base, **own}
    if p["category"] == "clinic" and not own:
        about = " ".join(s["name"] for s in p["services"] or []) + " " + (p.get("about") or "")
        if PAEDIATRIC.search(about):
            out["speciality"] = "Paediatrician"
            out["images"] = V("kids-clinic-1", "clinic-1")
        else:
            out["images"] = V("clinic-1", "clinic-2")
    if not out.get("address"):
        out["address"] = f"{p['area'] or 'New Delhi'}, New Delhi"
    if not out.get("about"):
        out["about"] = p.get("about") or ""
    return out


def subtitle(p: dict, d: dict) -> str:
    if p["category"] == "restaurant":
        return ", ".join(d.get("cuisines") or [])
    bits = [d.get("speciality") or CATS[p["category"]]["venue"].title()]
    if d.get("doctor") and d["doctor"] not in p["name"]:
        bits.insert(0, d["doctor"])
    return " · ".join(bits)


def cost_label(p: dict, d: dict) -> str:
    prices = [s["price"] for s in p["services"] or [] if s.get("price")]
    if p["category"] == "restaurant":
        return f"{money(d.get('cost_for_two') or 1500)} for two"
    if p["category"] == "clinic":
        return f"Consultation {money(prices[0])}" if prices else "Consultation fee at clinic"
    return f"Services from {money(min(prices))}" if prices else "Prices at the salon"


def cost_value(p: dict, d: dict) -> float:
    if p["category"] == "restaurant":
        return float(d.get("cost_for_two") or 1500)
    prices = [s["price"] for s in p["services"] or [] if s.get("price")]
    return float(min(prices)) if prices else 0.0


def ratings_count(pid: str) -> int:
    return 180 + stable("ratings", pid) % 3400


def count_label(n: int) -> str:
    return f"{n / 1000:.1f}K".replace(".0K", "K") if n >= 1000 else str(n)


def distance_km(user_area: str, venue_area: str, pid: str) -> float:
    def xy(text: str):
        low = (text or "").lower()
        for area, pt in AREAS.items():
            if area in low:
                return pt
        return None

    a, b = xy(user_area), xy(venue_area)
    if a is None or b is None:
        return round(1.2 + (stable("dist", pid, user_area) % 70) / 10, 1)
    return round(max(0.6, math.dist(a, b) * 1.25), 1)


def collections(category: str) -> list[dict]:
    return [{"id": cid, "title": t, "subtitle": s, "image": f"/img/venues/{img}.webp"}
            for cid, t, s, img in COLLECTIONS.get(category, [])]


def menu(p: dict, d: dict) -> list[dict]:
    if p["category"] != "restaurant":
        return [{"section": "Services", "items": [
            {"name": s["name"], "price_label": money(s["price"]) if s.get("price") else "Price at the venue",
             "detail": f"{s['duration_min']} min", "image": None, "veg": None} for s in p["services"] or []]}]
    return [{"section": sec, "items": [{"name": n, "price_label": money(pr), "detail": None, "image": dish(img),
                                        "veg": veg} for n, pr, img, veg in items]}
            for sec, items in d.get("menu") or []]


def reviews(p: dict, d: dict) -> list[dict]:
    rows = d.get("reviews") or [("Verified guest", 4, "Smooth booking and a pleasant visit.")]
    days = [2, 5, 9, 16, 23]
    return [{"name": n, "rating": r, "text": t, "when": f"{days[i % len(days)] + stable('rv', p['id'], i) % 4} days ago"}
            for i, (n, r, t) in enumerate(rows)]

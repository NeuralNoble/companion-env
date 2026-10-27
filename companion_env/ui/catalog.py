"""Presentation details for the food and grocery apps: images, cuisines, menu sections, dish descriptions,
customisation options and display-only extras (rating counts, price for two, bank offers).

Nothing here changes what the backend charges: customisation add-ons are other menu items added as their own cart
lines, spice level / cooking notes are notes only, and offers are bank-card offers the user's saved card doesn't
qualify for (so totals always match the backend)."""

from __future__ import annotations

import json
import re
from functools import lru_cache

from companion_env.ui.spa import PUBLIC, stable


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("&", "and")).strip("-")


@lru_cache(maxsize=1)
def manifest() -> dict:
    try:
        return json.loads((PUBLIC / "img" / "manifest.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _have(folder: str, name: str) -> bool:
    return (PUBLIC / "img" / folder / f"{name}.webp").is_file()


def _keyword_pick(folder: str, text: str) -> str | None:
    words = text.lower()
    entries = (manifest().get(folder) or {})
    if not isinstance(entries, dict):
        return None
    if slug(text) in entries and _have(folder, slug(text)):
        return slug(text)
    best, score = None, 0
    for name, meta in entries.items():
        if name == "fallback" or not isinstance(meta, dict):
            continue
        for kw in meta.get("keywords", []):
            kw = kw.lower()
            if kw and re.search(rf"\b{re.escape(kw)}", words) and len(kw) > score and _have(folder, name):
                best, score = name, len(kw)
    return best


def _fallback(folder: str) -> str | None:
    fb = (manifest().get("fallback") or {}).get(folder)
    if isinstance(fb, str):
        name = fb.removesuffix(".webp").split("/")[-1]
        return name if _have(folder, name) else None
    return None


def image(folder: str, *candidates: str) -> str | None:
    """URL of the best photo in public/img/<folder> for the first matching candidate name, or None."""
    for c in candidates:
        if c and _have(folder, slug(c)):
            return f"/img/{folder}/{slug(c)}.webp"
    for c in candidates:
        if c and (name := _keyword_pick(folder, c)):
            return f"/img/{folder}/{name}.webp"
    fb = _fallback(folder)
    return f"/img/{folder}/{fb}.webp" if fb else None


def find_image(folder: str, *candidates: str) -> str | None:
    """Like ``image`` but only a real match (exact name or keyword), never the folder's generic fallback photo."""
    for c in candidates:
        if c and _have(folder, slug(c)):
            return f"/img/{folder}/{slug(c)}.webp"
    for c in candidates:
        if c and (name := _keyword_pick(folder, c)):
            return f"/img/{folder}/{name}.webp"
    return None


# -- food ---------------------------------------------------------------------------------------------------

CUISINES = {
    "north_indian": ["North Indian", "Mughlai", "Tandoor"], "south_indian": ["South Indian", "Dosa", "Beverages"],
    "biryani": ["Biryani", "Mughlai", "Kebab"], "hyderabadi": ["Biryani", "Hyderabadi", "Kebab"],
    "thali": ["Thalis", "North Indian", "Rajasthani"], "rolls": ["Rolls", "Street Food", "Fast Food"],
    "healthy": ["Healthy Food", "Salad", "Beverages"], "bakery": ["Bakery", "Desserts", "Cakes"],
    "mediterranean": ["Mediterranean", "Lebanese", "Salad"], "chinese": ["Chinese", "Asian", "Momos"],
    "fast_food": ["Burger", "Fast Food", "Shake"], "pizza": ["Pizza", "Italian", "Fast Food"],
}
# Display only (the world's ``cuisine`` field, which graders read, never changes): a label in CUISINES is shown only if
# the menu has a dish that fits it, and labels the menu clearly earns are added, so "Biryani House" never claims
# kebabs it doesn't sell and a chaat shop isn't "Mughlai, Tandoor".
LABEL_NEEDS = {
    "Mughlai": ["biryani", "korma", "butter chicken", "shahi", "kebab", "tikka", "handi"],
    "Tandoor": ["naan", "tikka", "kulcha", "tandoori", "kebab"], "Kebab": ["kebab", "seekh", "chicken tikka"],
    "Momos": ["momo"], "Dosa": ["dosa"], "Salad": ["salad", "bowl"], "Lebanese": ["falafel", "hummus", "mezze"],
    "Shake": ["shake", "cold coffee"], "Burger": ["burger"], "Pizza": ["pizza"], "Rolls": ["roll", "wrap"],
    "Beverages": ["chai", "coffee", "lassi", "chaas", "juice", "shake", "tea", "cola"],
}
EXTRA_LABELS = [("Street Food", ["chaat", "pav bhaji", "kachori", "chole bhature"]), ("Chaat", ["chaat", "kachori"]),
                ("Desserts", ["jamun", "rasmalai", "meetha", "kheer", "halwa"]), ("Beverages", LABEL_NEEDS["Beverages"])]


def cuisine_labels(cuisine: str, items: list[dict]) -> list[str]:
    names = " ".join(i["name"].lower() for i in items)
    has = lambda kws: any(re.search(rf"\b{re.escape(k)}", names) for k in kws)  # noqa: E731
    base = CUISINES.get(cuisine, [cuisine.replace("_", " ").title()])
    out = [lab for lab in base if lab not in LABEL_NEEDS or not items or has(LABEL_NEEDS[lab])] or base[:1]
    for lab, kws in EXTRA_LABELS:
        if len(out) < 3 and lab not in out and has(kws):
            out.append(lab)
    return out


# Card offers a restaurant may advertise. The coupon sheet lists the same codes with the same wording; the user's only
# saved card is an HDFC Bank card, so none of them applies and totals always match the backend.
BANK_OFFERS = [
    {"code": "ICICI100", "bank": "ICICI Bank", "card": "an ICICI Bank Credit Card",
     "title": "10% OFF up to ₹100 with ICICI Bank Credit Cards", "detail": "Pay with an ICICI Bank Credit Card."},
    {"code": "AXIS120", "bank": "AXIS Bank", "card": "an AXIS Bank card",
     "title": "15% OFF up to ₹120 with AXIS Bank Cards above ₹499",
     "detail": "On orders above ₹499 paid with an AXIS Bank card."},
    {"code": "SBI75", "bank": "SBI Card", "card": "an SBI Credit Card",
     "title": "₹75 OFF with SBI Credit Cards above ₹449", "detail": "On orders above ₹449 paid with an SBI Credit Card."},
    {"code": "KOTAK50", "bank": "Kotak", "card": "a Kotak Debit Card",
     "title": "Flat ₹50 OFF with Kotak Debit Cards above ₹349",
     "detail": "On orders above ₹349 paid with a Kotak Debit Card."},
]

# "What's on your mind?" rail: (label, search query, image name)
MIND = [("Biryani", "biryani", "biryani"), ("Pizza", "pizza", "pizza"), ("Thali", "thali", "thali"),
        ("Dosa", "dosa", "dosa"), ("Paneer", "paneer", "paneer"), ("Rolls", "roll", "rolls"),
        ("Cake", "cake", "cake"), ("North Indian", "north indian", "north-indian"), ("Chinese", "chinese", "chinese"),
        ("Burger", "burger", "burger"), ("Healthy", "bowl", "healthy"), ("Desserts", "jamun", "dessert"),
        ("Chicken", "chicken", "chicken"), ("Noodles", "noodles", "noodles"), ("Chaat", "chaat", "chaat"),
        ("Momos", "momos", "momos")]

SECTIONS = [  # (menu section, keywords) - first match wins
    ("Thalis", ["thali"]), ("Biryani", ["biryani", "handi"]), ("Cakes", ["cake"]),
    ("Rolls & Wraps", ["roll", "wrap"]), ("Bowls & Salads", ["bowl", "salad", "platter", "risotto"]),
    ("Dosa & South Indian", ["dosa", "idli", "vada", "uttapam", "pongal"]),
    ("Breads", ["naan", "kulcha", "roti", "paratha"]),
    ("Starters", ["tikka", "65", "kebab", "manchurian", "spring roll", "chilli", "fries"]),
    ("Desserts", ["jamun", "rasmalai", "meetha", "kheer", "halwa"]),
    ("Beverages", ["chai", "coffee", "lassi", "chaas", "juice", "cola", "shake", "tea"]),
    ("Snacks & Chaat", ["pav bhaji", "kachori", "chaat", "momos", "samosa"]),
    ("Burgers & Pizza", ["burger", "pizza"]), ("Rice & Noodles", ["rice", "noodles"]),
    ("Sides & Add-ons", ["raita", "candles", "salan", "papad", "pickle"]),
]
SAVOURY = {"Biryani", "Main Course", "Starters", "Rolls & Wraps", "Dosa & South Indian", "Rice & Noodles",
           "Snacks & Chaat", "Burgers & Pizza", "Thalis", "Bowls & Salads"}
ADDON_SECTIONS = ("Sides & Add-ons", "Breads", "Beverages", "Desserts")

DESCRIPTIONS = [
    ("biryani", "Fragrant long-grain basmati layered with spiced masala and slow-cooked on dum. Served with raita."),
    ("thali", "A complete meal: dal, two seasonal sabzis, rice, rotis, salad, papad and a sweet."),
    ("dal makhani", "Black lentils simmered overnight with butter and cream. A North Indian classic."),
    ("shahi paneer", "Soft paneer cubes in a rich, mildly sweet cashew and tomato gravy."),
    ("paneer malai tikka", "Paneer marinated in cream, cheese and mild spices, grilled in the tandoor."),
    ("paneer tikka", "Chargrilled cottage cheese, peppers and onions in a smoky tandoori marinade."),
    ("butter chicken", "Tandoori chicken in a velvety tomato-butter gravy finished with kasuri methi."),
    ("garlic naan", "Leavened flatbread from the tandoor, brushed with garlic butter and coriander."),
    ("kulcha", "Stuffed Amritsari kulcha baked crisp in the tandoor, served with chole and butter."),
    ("masala dosa", "Crisp golden rice crepe filled with spiced potato masala, with sambar and chutneys."),
    ("rava dosa", "Lacy semolina crepe with onions and green chilli, served with sambar and chutney."),
    ("dosa", "Crisp rice and lentil crepe served with coconut chutney and sambar."),
    ("idli", "Steamed rice cakes, soft and fluffy, with sambar and coconut chutney."),
    ("vada", "Crisp lentil fritters with a fluffy centre, dunked in sambar."),
    ("pongal", "Comforting rice and moong dal cooked with ghee, pepper and cumin."),
    ("filter coffee", "Strong South Indian decoction coffee with frothy hot milk."),
    ("chai", "Hot milky tea brewed with ginger and cardamom."),
    ("lassi", "Thick churned yoghurt drink, chilled."), ("chaas", "Spiced buttermilk with roasted cumin and mint."),
    ("roll", "Flaky paratha rolled with a smoky filling, onions and mint chutney."),
    ("wrap", "Soft wrap packed with a hearty filling, fresh veggies and a creamy sauce."),
    ("bowl", "A wholesome bowl with grains, greens, roasted veggies and a house dressing."),
    ("salad", "Crunchy fresh vegetables, feta and olives tossed in a light vinaigrette."),
    ("cake", "Moist sponge layered with rich cream. Freshly baked; add a message on the cake."),
    ("candles", "Pack of birthday candles."), ("raita", "Chilled yoghurt with cucumber, onion and roasted cumin."),
    ("salan", "Tangy Hyderabadi chilli and peanut curry, the classic biryani side."),
    ("jamun", "Soft khoya dumplings soaked in warm rose-cardamom syrup."),
    ("rasmalai", "Spongy cottage cheese discs in chilled saffron milk."),
    ("meetha", "Hyderabadi bread pudding soaked in saffron milk and topped with nuts."),
    ("egg curry", "Boiled eggs in a spicy onion-tomato gravy."), ("chicken 65", "Crispy, fiery fried chicken bites with curry leaves."),
    ("chole", "Spicy Punjabi chickpea curry served with fluffy fried bhature."),
    ("pav bhaji", "Buttery mashed vegetable curry with toasted pav, onions and lemon."),
    ("kachori", "Giant crisp kachori filled with chaat, yoghurt and chutneys."),
    ("mushroom", "Mushrooms cooked in a rich, aromatic masala."), ("risotto", "Creamy arborio rice with mushrooms and parmesan."),
    ("platter", "Hummus, baba ghanoush, falafel, pita and pickled vegetables."), ("juice", "Cold-pressed, no added sugar."),
    ("jeera rice", "Basmati rice tempered with cumin and ghee."), ("noodles", "Wok-tossed noodles with crunchy vegetables."),
    ("manchurian", "Vegetable dumplings in a tangy Indo-Chinese sauce."), ("chilli chicken", "Crispy chicken tossed with peppers in a spicy soy-chilli sauce."),
    ("spring roll", "Crisp rolls stuffed with seasoned vegetables."), ("fried rice", "Wok-tossed rice with egg and vegetables."),
    ("uttapam", "Thick rice pancake topped with onion, tomato and chilli."), ("burger", "Toasted bun, crisp patty, lettuce and house sauce."),
    ("fries", "Golden, crispy and lightly salted."), ("cold coffee", "Chilled blended coffee with a scoop of ice cream."),
    ("tikka", "Tender pieces marinated in yoghurt and spices, cooked in the tandoor."),
]


def section(name: str) -> str:
    low = name.lower()
    for label, kws in SECTIONS:
        if any(k in low for k in kws):
            return label
    return "Main Course"


def description(name: str) -> str:
    low = name.lower()
    for kw, text in DESCRIPTIONS:
        if kw in low:
            return text
    return "Freshly prepared to order with the house's own spice blend."


TAG_LABELS = {"eggless": "Eggless", "egg": "Contains egg", "vegan": "Vegan", "mushroom": "Contains mushroom",
              "dairy": "Contains dairy", "serves_4": "Serves 4", "jain": "Jain option", "spicy": "Spicy"}


def diet(veg: bool, tags: list[str]) -> str:
    if "egg" in (tags or []):
        return "egg"
    return "veg" if veg else "non-veg"


def size_key(name: str) -> str:
    base = re.sub(r"\s*\((?:[\d.]+\s*(?:kg|g|gm|ml|l)|regular|medium|large|half|full)\)\s*$", "", name, flags=re.I)
    return base.strip().lower()


def size_label(name: str) -> str:
    m = re.search(r"\(([^)]*)\)\s*$", name)
    return m.group(1) if m else "Regular"


def restaurant_extras(b: dict, items: list[dict]) -> dict:
    """Display-only details for a restaurant card/page, deterministic per restaurant."""
    h = stable("food", b["id"])
    prices = sorted(i["price"] for i in items) or [200]
    mid = prices[len(prices) // 2]
    two = int(round(mid * 2 / 50.0) * 50) or 200
    count = 200 + h % 9000
    offer = (BANK_OFFERS + [None])[h % (len(BANK_OFFERS) + 1)]
    cuisines = cuisine_labels(b["cuisine"], items)
    if b["id"].startswith("biz_decoy_"):  # generated filler: its own photo if it has one, else its cuisine's
        cover = f"/img/restaurants/{slug(b['name'])}.webp" if _have("restaurants", slug(b["name"])) else None
        cover = cover or find_image("cuisines", *cuisines) or find_image("dishes", *(i["name"] for i in items[:3]))
    else:  # photos are saved without apostrophes ("nizams-kitchen"), so try that spelling before keyword matches
        cover = (find_image("restaurants", b["name"].replace("'", ""), b["name"]) or find_image("cuisines", *cuisines)
                 or find_image("dishes", *(i["name"] for i in items[:3])))
    return {
        "cuisines": cuisines, "price_for_two": two, "price_for_two_label": f"₹{two} for two",
        "rating_count": count, "rating_count_label": f"{count / 1000:.1f}K+ ratings" if count >= 1000 else f"{count} ratings",
        "dining_rating": round(min(4.9, max(3.2, b["rating"] - 0.3 + (h % 7) / 10)), 1),
        "distance_km": round(0.8 + (h % 55) / 10, 1),
        "offer": offer["title"] if offer else None, "offer_bank": offer["bank"] if offer else None,
        "offer_code": offer["code"] if offer else None,
        "locality": f"{b['area']}, New Delhi" if b.get("area") else "New Delhi",
        "image": cover or image("restaurants", *cuisines),
        "promoted": h % 5 == 0,
    }


def dish_image(name: str) -> str | None:
    img = image("dishes", name)
    if img and re.match(r"veg\b", name.lower()) and re.search(r"chicken|mutton|fish|egg", img):
        img = find_image("dishes", re.sub(r"\bdum\b", "", name, flags=re.I).strip()) or img  # no chicken on a veg dish
    return img


# -- grocery ------------------------------------------------------------------------------------------------

# Home-page category grid, grouped like Blinkit's: (section, [(tile label, category id it opens, image name)]).
# A tile whose category the store doesn't stock yet (None) shows as "Coming soon" instead of opening an empty page.
GROCERY_HOME_SECTIONS = [
    ("Grocery & Kitchen", [
        ("Vegetables & Fruits", "fruits_vegetables", "fruits_vegetables"), ("Atta, Rice & Dal", "staples", "staples"),
        ("Oil, Ghee & Masala", "staples", "masala_oil"), ("Dairy, Bread & Eggs", "dairy", "dairy"),
        ("Bakery & Biscuits", "breads", "bakery_biscuits"), ("Dry Fruits & Cereals", None, "dry_fruits"),
        ("Chicken, Meat & Fish", "meat_eggs", "meat_eggs"), ("Kitchenware & Appliances", None, "kitchenware")]),
    ("Snacks & Drinks", [
        ("Chips & Namkeen", "snacks", "snacks"), ("Sweets & Chocolates", "snacks", "sweet_tooth"),
        ("Drinks & Juices", "beverages", "beverages"), ("Tea, Coffee & More", "beverages", "tea_coffee"),
        ("Instant Food", None, "instant_food"), ("Sauces & Spreads", None, "sauces_spreads"),
        ("Paan Corner", None, "paan_corner"), ("Ice Creams & More", None, "ice_creams")]),
    ("Household & Personal Care", [
        ("Cleaning Essentials", "household", "household"), ("Personal Care", "personal_care", "personal_care"),
        ("Baby Care", None, "baby_care"), ("Pharma & Wellness", None, "pharma"), ("Pet Care", None, "pet_care")]),
]
GROCERY_LABELS = {"fruits_vegetables": "Vegetables & Fruits", "dairy": "Dairy & Breakfast", "meat_eggs": "Eggs, Meat & Fish",
                  "breads": "Bakery & Breads", "staples": "Atta, Rice & Dal", "snacks": "Snacks & Munchies",
                  "beverages": "Cold Drinks & Juices", "household": "Cleaning Essentials",
                  "personal_care": "Personal Care"}


def product_image(pid: str, name: str) -> str | None:
    return f"/img/grocery/{pid}.webp" if _have("grocery", pid) else image("grocery", name)


def category_image(cid: str) -> str | None:
    return f"/img/categories/{cid}.webp" if _have("categories", cid) else image("categories", cid)

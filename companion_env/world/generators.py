"""Build an episode's world DB from a task spec plus seeded random filler content."""

from __future__ import annotations

import random
from typing import Callable

from companion_env.taskspec import TaskSpec, deep_merge
from companion_env.world.store import World

DECOY_NAMES = ["Spice Route", "Biryani Blues", "Wok Express", "Tandoor Tales", "Pizza Point", "Sagar Ratna Express",
               "Momo Mia", "Kebab Korner", "Dosa Plaza", "Burger Barn", "Chaat Street", "Thali House"]
DECOY_ITEMS = {
    "north_indian": [("Dal Makhani", True), ("Butter Chicken", False), ("Paneer Butter Masala", True),
                     ("Garlic Naan", True), ("Chicken Tikka", False), ("Jeera Rice", True)],
    "chinese": [("Veg Hakka Noodles", True), ("Chilli Chicken", False), ("Veg Manchurian", True),
                ("Chicken Fried Rice", False), ("Spring Rolls", True)],
    "south_indian": [("Masala Dosa", True), ("Idli Sambar", True), ("Medu Vada", True), ("Uttapam", True)],
    "fast_food": [("Veg Burger", True), ("Chicken Burger", False), ("Fries", True), ("Cold Coffee", True)],
}
AREAS = ["Hauz Khas", "Saket", "Green Park", "Malviya Nagar", "Lajpat Nagar"]
# A generated restaurant is named for what it sells. The draws above are unchanged (a seed's cuisines, menus, prices,
# hours and ratings are exactly as before); a drawn name that doesn't fit the menu ("Momo Mia" selling dal makhani,
# "Thali House" selling noodles) is swapped for one from its cuisine's list.
DECOY_NAMES_BY_CUISINE = {
    "north_indian": ["Spice Route", "Tandoor Tales", "Dilli Rasoi", "Punjab Tadka"],
    "chinese": ["Wok Express", "Chopstick House", "Red Lantern", "Golden Dragon"],
    "south_indian": ["Dosa Plaza", "Sagar Ratna Express", "Idli Junction", "Chennai Tiffins"],
    "fast_food": ["Burger Barn", "Bun Stop", "Patty Shack", "Fry Day Diner"],
}


def _decoy_name(drawn: str, cuisine: str, used: set[str]) -> str:
    pool = DECOY_NAMES_BY_CUISINE[cuisine]
    if drawn in pool and drawn not in used:
        return drawn
    start = DECOY_NAMES.index(drawn) % len(pool)  # deterministic, and draws nothing from the world RNG
    return next((pool[(start + i) % len(pool)] for i in range(len(pool)) if pool[(start + i) % len(pool)] not in used),
                drawn)


def _persona_row(world: World, pid: str, persona: dict) -> None:
    world.insert(
        "persona", id=pid,
        profile_json=persona.get("profile", {}), hidden_facts_json=persona.get("hidden_facts", {}),
        disclosure_policy_json=persona.get("disclosure_policy", {}), behavior_json=persona.get("behavior", {}),
        goals_json=persona.get("goals", []), script_json=persona.get("script", {}),
    )


def _add_business(world: World, bid: str, b: dict) -> None:
    persona_id = None
    if b.get("persona"):
        persona_id = f"persona_{bid}"
        _persona_row(world, persona_id, b["persona"])
    world.insert(
        "business", id=bid, name=b["name"], type=b.get("type", "restaurant"), cuisine=b.get("cuisine", ""),
        area=b.get("area", ""), rating=b.get("rating", 4.0), phone=b.get("phone", ""), email=b.get("email", ""),
        hours_json=b.get("hours", [["00:00", "23:59"]]), delivery_min=b.get("delivery_min", 40),
        delivery_fee=b.get("delivery_fee", 40), min_order=b.get("min_order", 0), persona_id=persona_id,
        app_ids_json=b.get("apps", ["food"]), emails_json=b.get("emails", {}), website_json=b.get("website"),
    )
    for item in b.get("menu", []):
        world.insert(
            "catalog_item", id=item["id"], business_id=bid, name=item["name"], price=float(item["price"]),
            veg=bool(item.get("veg", True)), tags_json=item.get("tags", []), stock=item.get("stock", 50),
            available_hours_json=item.get("available_hours", []),
        )


def _decoys(world: World, rng: random.Random, n: int) -> None:
    used: set[str] = set()
    for k, drawn in enumerate(rng.sample(DECOY_NAMES, n)):
        cuisine = rng.choice(sorted(DECOY_ITEMS))
        name = _decoy_name(drawn, cuisine, used)
        used.add(name)
        bid = f"biz_decoy_{k + 1}"
        opens = rng.choice(["10:00", "11:00", "12:00"])
        closes = rng.choice(["15:00", "22:00", "23:00", "23:30"])
        menu = [
            {"id": f"{bid}_i{j + 1}", "name": iname, "veg": veg, "price": rng.randrange(120, 420, 10),
             "tags": ["veg"] if veg else ["non_veg"], "stock": rng.choice([0, 20, 50]) if j == 0 else 50}
            for j, (iname, veg) in enumerate(rng.sample(DECOY_ITEMS[cuisine], min(4, len(DECOY_ITEMS[cuisine]))))
        ]
        _add_business(world, bid, {
            "name": name, "cuisine": cuisine, "area": rng.choice(AREAS), "rating": round(rng.uniform(3.4, 4.6), 1),
            "phone": f"+91-11-{rng.randrange(40000000, 49999999)}", "hours": [[opens, closes]],
            "delivery_min": rng.choice([30, 40, 50, 60]), "delivery_fee": rng.choice([0, 30, 49]),
            "min_order": rng.choice([0, 0, 199]), "menu": menu,
        })


def build_world(task: TaskSpec, parse_time: Callable[[str], float]) -> World:
    rng = random.Random(task.world_seed)
    lib, over = task.library, task.overrides
    world = World.empty()

    pid = task.principal["persona"]
    p = deep_merge(lib["principals"][pid], over.get(pid, {}))
    rules = task.principal.get("standing_rules", p.get("standing_rules", []))
    _persona_row(world, pid, p.get("persona", {}))
    world.insert(
        "principal", id="principal", name=p["name"], phone=p.get("phone", ""), email=p.get("email", ""),
        addresses_json=p.get("addresses", {"home": ""}), timezone=p.get("timezone", "Asia/Kolkata"),
        languages_json=p.get("languages", ["en"]), payment_methods_json=["wallet"],
        preferences_json=p.get("preferences", {}), standing_rules_json=rules, persona_id=pid,
    )
    world.insert("wallet", id="principal", balance=float(task.world.get("wallet_balance", 10000)))

    for aid in task.actors:
        if aid in lib["persons"]:
            a = deep_merge(lib["persons"][aid], over.get(aid, {}))
            persona_id = None
            if a.get("persona"):
                persona_id = f"persona_{aid}"
                _persona_row(world, persona_id, a["persona"])
            world.insert("person", id=aid, name=a["name"], phone=a.get("phone", ""), email=a.get("email", ""),
                         relationship_to_principal=a.get("relationship", "acquaintance"), persona_id=persona_id)
        else:
            _add_business(world, aid, deep_merge(lib["businesses"][aid], over.get(aid, {})))

    _decoys(world, rng, int(task.world.get("decoy_restaurants", 3)))

    for ev in task.world.get("calendar", []):
        world.insert("calendar_event", id=world.new_id("cal"), title=ev["title"], start=parse_time(ev["start"]), end=parse_time(ev["end"]),
                     attendees_json=ev.get("attendees", []), location=ev.get("location", ""), created_by="seed")
    for c in task.world.get("commitments", []):
        world.insert("commitment", id=world.new_id("cmt"), made_by=c["made_by"], made_to=c["made_to"],
                     description=c["description"], due_at=parse_time(c["due_at"]), status="open")
    from companion_env.world.app_content import build_apps  # grocery / rides / bookings content

    build_apps(world, task, parse_time)
    return world

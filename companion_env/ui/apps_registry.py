"""The app websites: food.local (zomito, ``ui/app.py``), grocery.local (blinkly), rides.local (Ubar) and
bookings.local (nookly). Host routing for the agent's browser (``app_sites``), and how each app is named and listed
in ``web_search`` and the system prompt (``landing``, ``brands``). Business websites are in ``ui/sites.py``."""

from __future__ import annotations

from typing import Callable

from companion_env.sim import Sim
from companion_env.ui.app import BRAND as FOOD_BRAND, HOST as FOOD_HOST
from companion_env.ui.bookings_app import BRAND as BOOKINGS_BRAND, HOST as BOOKINGS_HOST, BookingsApp
from companion_env.ui.grocery_app import BRAND as GROCERY_BRAND, HOST as GROCERY_HOST, GroceryApp
from companion_env.ui.rides_app import HOST as RIDES_HOST, RidesApp, brand_for as rides_brand

APPS = {GROCERY_HOST: GroceryApp, RIDES_HOST: RidesApp, BOOKINGS_HOST: BookingsApp}  # food.local: ui/tools.py


def brands(sim: Sim | None = None) -> dict[str, str]:
    """host -> the brand its pages show (a task that renames the ride company renames the rides app)."""
    return {FOOD_HOST: FOOD_BRAND, GROCERY_HOST: GROCERY_BRAND, RIDES_HOST: rides_brand(sim),
            BOOKINGS_HOST: BOOKINGS_BRAND}


def landing(sim: Sim | None = None) -> dict[str, tuple[str, str, str, str]]:
    """host -> (title, url, snippet, search keywords) for ``web_search``. The title is the landing page's own
    <title>, as a real search engine shows it."""
    ride = rides_brand(sim)
    return {
        FOOD_HOST: (f"{FOOD_BRAND} | Order Food Online from Restaurants Near You", f"http://{FOOD_HOST}/",
                    "Order food delivery from restaurants near you: menus, offers, live order tracking.",
                    f"{FOOD_BRAND} foodie food delivery order restaurants online meal dinner lunch"),
        GROCERY_HOST: (f"{GROCERY_BRAND} | Groceries delivered in minutes", f"http://{GROCERY_HOST}/",
                       "Grocery delivery: fruits, vegetables, milk, staples, household items; express or scheduled "
                       "slots.",
                       f"grocery groceries {GROCERY_BRAND} quickbasket milk vegetables fruits atta staples household "
                       "supermarket"),
        RIDES_HOST: (f"{ride} - Request a ride", f"http://{RIDES_HOST}/",
                     "Book a cab, auto or bike now or schedule it: bike, auto, mini, sedan, XL.",
                     f"ride cab taxi auto bike {ride.lower()} ubar zipride airport travel driver car"),
        BOOKINGS_HOST: (f"{BOOKINGS_BRAND} | Book tables, doctors and salons near you", f"http://{BOOKINGS_HOST}/",
                        "Reserve restaurant tables, clinic appointments and salon slots; pre-book offers.",
                        "booking book reserve reservation table restaurant dining clinic doctor appointment salon "
                        f"haircut dentist spa {BOOKINGS_BRAND}"),
    }


def app_sites(sim: Sim, debug: bool = False) -> dict[str, Callable]:
    """Host -> handler for grocery, rides and bookings. ``debug`` exposes the JS apps' hidden /__state endpoint
    (serve only, never the agent)."""
    from companion_env.ui.spa import SpaApp

    return {host: (cls(sim, debug=True) if debug and issubclass(cls, SpaApp) else cls(sim)).handle
            for host, cls in APPS.items()}

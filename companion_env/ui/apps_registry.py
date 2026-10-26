"""Host routing for the app websites beyond food: grocery.local, rides.local, bookings.local."""

from __future__ import annotations

from typing import Callable

from companion_env.sim import Sim
from companion_env.ui.bookings_app import HOST as BOOKINGS_HOST, BookingsApp
from companion_env.ui.grocery_app import HOST as GROCERY_HOST, GroceryApp
from companion_env.ui.rides_app import HOST as RIDES_HOST, RidesApp

APPS = {GROCERY_HOST: GroceryApp, RIDES_HOST: RidesApp, BOOKINGS_HOST: BookingsApp}
# (title, url, snippet, search keywords) for web_search and the system prompt
LANDING = {
    GROCERY_HOST: ("QuickBasket: groceries in minutes", f"http://{GROCERY_HOST}/",
                   "Grocery delivery: fruits, vegetables, milk, staples, household items; express or scheduled slots.",
                   "grocery groceries quickbasket milk vegetables fruits atta staples household supermarket"),
    RIDES_HOST: ("ZipRide: book a cab, auto or bike", f"http://{RIDES_HOST}/",
                 "Book rides now or schedule them: bike, auto, mini, sedan, XL.",
                 "ride cab taxi auto bike zipride airport travel driver car"),
    BOOKINGS_HOST: ("BookIt: tables, doctors, salons", f"http://{BOOKINGS_HOST}/",
                    "Reserve restaurant tables, clinic appointments and salon slots.",
                    "booking book reserve reservation table restaurant clinic doctor appointment salon haircut dentist"),
}


def app_sites(sim: Sim) -> dict[str, Callable]:
    return {host: cls(sim).handle for host, cls in APPS.items()}

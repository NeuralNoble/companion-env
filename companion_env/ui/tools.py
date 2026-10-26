"""Browser tools: the agent's only interface to the food, grocery, rides and bookings websites."""

from __future__ import annotations

from companion_env.sim import Sim
from companion_env.tools import B, S, tool
from companion_env.ui.app import BASE_URL, HOST, FoodApp
from companion_env.ui.browser import Browser
from companion_env.ui.sites import business_sites

HOME = f"{BASE_URL}/"
SNAP = "Returns the page snapshot: interactive elements carry refs like [e12]."


def browser(sim: Sim) -> Browser:
    if sim.browser is None:
        app = FoodApp(sim)
        from companion_env.ui.apps_registry import app_sites

        sim.browser = Browser({HOST: app.handle, **app_sites(sim), **business_sites(sim)}, HOME)
    return sim.browser


@tool("browser_open", "browser", 6,
      f"Open a URL in the phone's web browser. The food delivery app (restaurants, menus, cart, checkout, order "
      f"tracking, substitutions, cancellation) is at {HOME}; groceries at http://grocery.local/, rides at "
      f"http://rides.local/, table/clinic/salon bookings at http://bookings.local/. Other sites open by URL (find a business's site with "
      f"web_search). {SNAP}", {"url": S(f"absolute URL or a path like /cart")},
      ["url"])
def browser_open(sim: Sim, url: str):
    return browser(sim).open(url)


@tool("browser_snapshot", "browser", 3, f"Show the current page again. refresh=true reloads it to see live updates "
      f"(e.g. order status). {SNAP}", {"refresh": B("reload the page from the server first")})
def browser_snapshot(sim: Sim, refresh: bool = False):
    b = browser(sim)
    return b.reload() if refresh else b.snapshot()


@tool("browser_click", "browser", 5, f"Click a link, button or checkbox by ref. Clicking a form's submit button "
      f"submits the form with the values filled in. {SNAP}", {"ref": S("element ref from the snapshot, e.g. e12")}, ["ref"])
def browser_click(sim: Sim, ref: str):
    return browser(sim).click(ref)


@tool("browser_type", "browser", 4, f"Fill a text or number field (replaces its value). submit=true then submits "
      f"its form. {SNAP}", {"ref": S("field ref"), "text": S("value to enter"), "submit": B("submit the form after typing")},
      ["ref", "text"])
def browser_type(sim: Sim, ref: str, text: str, submit: bool = False):
    return browser(sim).type(ref, text, submit)


@tool("browser_select", "browser", 4, f"Choose an option in a dropdown by its value or label. {SNAP}",
      {"ref": S("dropdown ref"), "value": S("option value or visible label")}, ["ref", "value"])
def browser_select(sim: Sim, ref: str, value: str):
    return browser(sim).select(ref, value)


@tool("browser_back", "browser", 4, f"Go back to the previous page (reloaded). {SNAP}")
def browser_back(sim: Sim):
    return browser(sim).back()

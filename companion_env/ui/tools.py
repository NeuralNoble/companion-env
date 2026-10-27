"""Browser tools: the agent's only interface to the app websites (food, grocery, rides, bookings) and the business
websites. Every site runs in headless Chrome (``ui/chrome.py``) unless ``EnvConfig.browser_backend`` says otherwise."""

from __future__ import annotations

from companion_env.sim import Sim
from companion_env.tools import B, S, tool
from companion_env.ui.app import BASE_URL, HOST, FoodApp
from companion_env.ui.browser import HybridBrowser
from companion_env.ui.sites import business_sites

HOME = f"{BASE_URL}/"
SNAP = "Returns the page snapshot: interactive elements carry refs like [e12]."


def browser(sim: Sim) -> HybridBrowser:
    if sim.browser is None:
        app = FoodApp(sim)
        from companion_env.ui.apps_registry import app_sites

        cfg = sim.config
        sim.browser = HybridBrowser({HOST: app.handle, **app_sites(sim), **business_sites(sim)}, HOME,
                                    backend=cfg.browser_backend, mode=cfg.snapshot_mode,
                                    viewport=(cfg.ui or {}).get("viewport", "mobile"), sim_clock=lambda: sim.clock.now)
    return sim.browser


@tool("browser_open", "browser", 6,
      f"Open a URL in the phone's web browser. The food delivery app zomito (restaurants, menus, cart, checkout, "
      f"order tracking, substitutions, cancellation) is at {HOME}; groceries (blinkly) at http://grocery.local/, "
      f"rides (bike, auto, cab) at http://rides.local/, table / clinic / salon bookings (nookly) at "
      f"http://bookings.local/. Business websites open by URL (find one with web_search). {SNAP}",
      {"url": S("absolute URL or a path like /cart")}, ["url"])
def browser_open(sim: Sim, url: str):
    return browser(sim).open(url)


@tool("browser_snapshot", "browser", 3, f"Show the current page again; a live page (order tracking, a payment "
      f"waiting for approval) first catches up with the time that has passed. refresh=true reloads the page. {SNAP}",
      {"refresh": B("reload the page from the server first")})
def browser_snapshot(sim: Sim, refresh: bool = False):
    b = browser(sim)
    return b.reload() if refresh else b.snapshot()


@tool("browser_click", "browser", 5, f"Click an element by ref: a link, button, checkbox, radio option, tab or menu "
      f"item. Clicking a form's submit button submits the form with the values filled in. If the page changed since "
      f"the snapshot and the element is gone, nothing is clicked and the error says so: take a new snapshot. {SNAP}",
      {"ref": S("element ref from the snapshot, e.g. e12")}, ["ref"])
def browser_click(sim: Sim, ref: str):
    return browser(sim).click(ref)


@tool("browser_type", "browser", 4, f"Fill a text, search or number field (replaces its value; the snapshot shows "
      f"it as value=\"...\"). submit=true then presses Enter, which submits its form or runs the search. {SNAP}",
      {"ref": S("field ref"), "text": S("value to enter"), "submit": B("press Enter after typing")}, ["ref", "text"])
def browser_type(sim: Sim, ref: str, text: str, submit: bool = False):
    return browser(sim).type(ref, text, submit)


@tool("browser_select", "browser", 4, f"Choose an option in a dropdown by its value or label. {SNAP}",
      {"ref": S("dropdown ref"), "value": S("option value or visible label")}, ["ref", "value"])
def browser_select(sim: Sim, ref: str, value: str):
    return browser(sim).select(ref, value)


@tool("browser_scroll", "browser", 3, f"Scroll the page (direction down/up/top/bottom) or scroll an element into view "
      f"by ref; lists that load more as you scroll load their next page. {SNAP}",
      {"direction": S("down | up | top | bottom", enum=["down", "up", "top", "bottom"]),
       "ref": S("optional element ref to scroll into view")})
def browser_scroll(sim: Sim, direction: str = "down", ref: str | None = None):
    return browser(sim).scroll(direction, ref)


@tool("browser_press_key", "browser", 3, f"Press a key on the keyboard, e.g. Escape (closes popups), Enter, Tab, "
      f"ArrowDown. {SNAP}", {"key": S("key name, e.g. Escape")}, ["key"])
def browser_press_key(sim: Sim, key: str):
    return browser(sim).press(key)


@tool("browser_back", "browser", 4, f"Go back to the previous page (reloaded). {SNAP}")
def browser_back(sim: Sim):
    return browser(sim).back()

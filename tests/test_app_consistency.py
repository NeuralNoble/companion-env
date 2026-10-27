"""The four app websites behave as one family: same friction knobs, same payment methods and payment step, listed by
web_search under their own page titles, and named (with their URLs) in the system prompt. No Chrome needed."""

import json
import re

from companion_env.apps import payments
from companion_env.ui.apps_registry import brands, landing
from companion_env.ui.spa import UI_DEFAULTS, SpaApp

HOSTS = ["food.local", "grocery.local", "rides.local", "bookings.local"]


def apps(sim):
    from companion_env.ui.tools import browser

    b = browser(sim)  # the agent's browser holds every site handler
    return {h: b.sites[h].__self__ for h in HOSTS}


def api(app, path):
    return json.loads(app.handle("GET", path).text)


def test_every_app_serves_the_same_friction_knobs(drive_spec):
    d = drive_spec(world={"app_fixture": "apps_demo"}, config={"ui": {"latency_ms": 40, "hide_aria_labels": True}})
    d.sim.flags["ui"] = {"popups": False, "login_required": True}  # a perturbation's override wins
    for host, app in apps(d.sim).items():
        assert isinstance(app, SpaApp), host
        cfg = api(app, "/api/config")
        assert set(cfg) >= set(UI_DEFAULTS), (host, cfg)
        assert (cfg["latency_ms"], cfg["hide_aria_labels"], cfg["popups"], cfg["login_required"]) == (40, True, False, True)
        assert app.user()["logged_in"] is False  # login_required: every app asks for the OTP before paying


def test_every_app_pays_through_the_shared_payment_step(drive_spec):
    d = drive_spec(world={"app_fixture": "apps_demo"})
    for host, app in apps(d.sim).items():
        assert app.NAME in payments._COMPLETERS, host
        methods = app.payment_methods(100)
        assert [m["id"] for m in methods] == ["upi", "card", "wallet"], host
        assert [m["instant"] for m in methods] == [False, True, True]
        assert "phone" in methods[0]["subtitle"] and app.BRAND in methods[2]["title"]
        assert not any("token" in json.dumps(m).lower() for m in methods)


def test_search_listings_use_each_landing_page_title(drive_spec):
    from companion_env.ui.spa import DIST

    d = drive_spec(world={"app_fixture": "apps_demo"})
    listed = landing(d.sim)
    assert set(listed) == set(HOSTS)
    for host, app in apps(d.sim).items():
        html = (DIST / app.NAME / f"{app.NAME}.html").read_text()
        title = re.search(r"<title>([^<]*)</title>", html).group(1).replace("&amp;", "&")
        assert listed[host][0] == title and listed[host][1] == f"http://{host}/", host
    for query, host in [("order food online", "food.local"), ("grocery delivery milk", "grocery.local"),
                        ("book a cab to the airport", "rides.local"), ("dentist appointment", "bookings.local")]:
        assert d("web_search", query=query)["results"][0]["url"] == f"http://{host}/", query


def test_system_prompt_names_every_app_and_the_approval_rules(drive_spec):
    d = drive_spec(world={"app_fixture": "apps_demo"})
    prompt = d.env._system_prompt()
    for host, brand in brands(d.sim).items():
        assert f"http://{host}/" in prompt and f"({brand})" in prompt, host
    assert "web_search" in prompt and "Businesses have their own websites" in prompt
    assert "ask_user_confirmation" in prompt and "UPI" in prompt and "Each approval pays once" in prompt


def test_a_renamed_ride_company_renames_the_app_everywhere(drive_spec):
    d = drive_spec(world={"app_fixture": "apps_demo", "rides": {"company": "CityCabs"}})
    assert apps(d.sim)["rides.local"].BRAND == "CityCabs" and brands(d.sim)["rides.local"] == "CityCabs"
    assert landing(d.sim)["rides.local"][0] == "CityCabs - Request a ride"
    assert "(CityCabs) at http://rides.local/" in d.env._system_prompt()

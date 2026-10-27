"""The headless-Chrome backend (ui/chrome.py) under the conditions of a long training run: redirects stay inside the
simulated web, typed text shows in snapshots, actions survive a slow machine without repeating a click, and episodes
release their Chrome context (closed, reset or just dropped) so memory stays flat over thousands of episodes."""

import gc
import re
import time

import pytest

from companion_env.tools import ToolError
from companion_env.ui import chrome
from companion_env.ui.chrome import ChromeBrowser, parse_aria
from companion_env.ui.http import Response


def page(title, body):
    return Response(200, f"<!doctype html><html><head><title>{title}</title></head><body>{body}</body></html>")


@pytest.fixture
def tab():
    """A ChromeBrowser over two tiny in-process sites; closed after the test."""
    made = []

    def make(a, b=None):
        c = ChromeBrowser({"a.local": a, **({"b.local": b} if b else {})}, "http://a.local/")
        made.append(c)
        return c

    yield make
    for c in made:
        c.close()


def lines(c):
    return "\n".join(c.snapshot()[1])


def ref(c, role, name=""):
    return next(r for r, n in c.nodes.items() if n.role == role and name in n.name)


# -- redirects ----------------------------------------------------------------------------------------------------


def test_redirects_are_answered_in_process_for_every_host(tab):
    calls = []

    def a(method, target, form):
        calls.append((method, target, form))
        if target.startswith("/send"):
            return Response(303, "", location="/done?ticket=7")
        if target.startswith("/old"):
            return Response(303, "", location="/done?ticket=8")
        if target.startswith("/elsewhere"):
            return Response(303, "", location="http://b.local/landed")
        if target.startswith("/loop"):
            return Response(303, "", location="/loop")
        if target.startswith("/done"):
            return page("Done", f"<h1>Thanks, ticket {target.split('=')[-1]}</h1><a href='/'>Home</a>")
        return page("Form", "<form method=post action='/send'><input name=q aria-label='Question'>"
                            "<button>Send</button></form>")

    c = tab(a, lambda m, t, f: page("B", f"<h1>Landed on B at {t}</h1>"))
    c.navigate("http://a.local/")
    lines(c)
    c.type(ref(c, "textbox", "Question"), "hello")
    c.click(ref(c, "button", "Send"))  # POST -> 303 -> GET, like a browser
    assert c.url == "http://a.local/done?ticket=7" and 'heading "Thanks, ticket 7"' in lines(c)
    assert calls[-2:] == [("POST", "/send", {"q": "hello"}), ("GET", "/done?ticket=7", None)]

    c.navigate("http://a.local/old")  # a redirected page load
    assert c.url == "http://a.local/done?ticket=8" and 'heading "Thanks, ticket 8"' in lines(c)
    c.navigate("http://a.local/elsewhere")  # to another simulated host
    assert c.url == "http://b.local/landed" and 'heading "Landed on B at /landed"' in lines(c)
    c.navigate("http://a.local/loop")
    assert "It redirected you too many times." in lines(c)
    assert not any("DNS" in l or "can’t be reached" in l for l in c.snapshot()[1])


@pytest.mark.parametrize("backend", ["auto", "inprocess"])
def test_business_site_form_redirects_to_its_thanks_page(drive_spec, backend):
    """Business sites answer a form POST with a real 303 (Post/Redirect/Get) and the agent lands on the result page,
    in Chrome and in the in-process engine (the no-Chrome backend, which the server-rendered sites support)."""
    d = drive_spec(config={"browser_backend": backend, "ui": {"popups": False}}, actors=["biz_chase_nyay"])
    d.open("http://nyayfirst.local/contact")
    assert d.page.startswith("URL: http://nyayfirst.local/contact")
    d.type('textbox "Your name"', "Rohan Mehta")
    d.type('textbox "Your email or phone"', "rohan@example.com")
    topics = re.search(r'combobox "Topic"[^\n]*options=\[([^\]]*)\]', d.page).group(1).split(" | ")
    d.select('combobox "Topic"', topics[-1])
    d.type('textbox "Message"', "Hi, my case has had no update for three weeks. Please call me back.")
    d.click('checkbox "I\'m not a robot"')
    d.click('button "Send message"')
    assert re.match(r"URL: http://nyayfirst\.local/contact/thanks\?ticket=\d+", d.page), d.page[:400]
    assert "Title: Message sent" in d.page and "#10001" in d.page and d.sim.world.events("web.form_submitted")


# -- typed text -------------------------------------------------------------------------------------------------


def test_parser_keeps_a_typed_value_next_to_the_placeholder():
    root = parse_aria('- textbox "Email" [ref=e6]:\n  - /placeholder: you@example.com\n  - text: rohan@x.in\n'
                      '- searchbox "Search" [ref=e7]: paneer\n- textbox "Name" [ref=e8]:\n  - /placeholder: Your name')
    email, search, name = root.children
    assert (email.value, email.extra["placeholder"]) == ("rohan@x.in", "you@example.com")
    assert [c.role for c in email.children] == ["/placeholder"]  # the typed text is the value, not a child
    assert search.value == "paneer" and name.value is None and name.extra["placeholder"] == "Your name"


def test_typed_text_shows_in_the_snapshot(tab):
    c = tab(lambda m, t, f: page("F", "<input aria-label='Search' placeholder='Search for dishes'>"
                                      "<label>Email <input type=email placeholder='you@example.com'></label>"
                                      "<textarea placeholder='Message'></textarea>"))
    c.navigate("http://a.local/")
    lines(c)
    for r in list(c.nodes):
        c.type(r, f"typed {r}")
    snap = lines(c)
    for r in c.nodes:
        assert re.search(rf'\[{r}\] value="typed {r}"', snap), snap
    assert "placeholder=" not in snap  # the hint is only shown while a field is empty


@pytest.mark.parametrize("url,field,text", [
    ("http://food.local/", 'searchbox "Search for restaurant', "paneer"),
    ("http://grocery.local/s", 'searchbox "Search for products"', "milk"),
    ("http://rides.local/search", 'textbox "Dropoff location"', "Select Citywalk"),
    ("http://bookings.local/", 'searchbox "Search restaurants', "dentist"),
])
def test_each_app_search_box_shows_what_was_typed(drive_spec, url, field, text):
    d = drive_spec(world={"app_fixture": "apps_demo"})
    d.open(url)
    page = d.type(field, text)
    line = next(l for l in page.splitlines() if re.search(re.escape(field), l))
    assert f'value="{text}"' in line, line


# -- slow machines ----------------------------------------------------------------------------------------------


SLOW = """<button id=late style="display:none" onclick="document.title='clicked late'">Late</button>
<button id=busy onclick="window.n=(window.n||0)+1; const t=performance.now(); while(performance.now()-t<2500){}">Busy</button>
<a href="/gone">Gone soon</a><button onclick="document.body.insertAdjacentHTML('beforeend',
 '<div style=&quot;position:fixed;inset:0;z-index:9;background:#0002&quot;></div>')">Cover</button><a href="/x">Covered</a>"""


def test_actions_wait_for_a_slow_page_and_never_repeat_a_click(tab):
    c = tab(lambda m, t, f: page("Slow", SLOW))
    c.navigate("http://a.local/")
    lines(c)
    assert not any(n.name == "Late" for n in c.nodes.values())  # hidden: not in the snapshot yet
    c.driver.call(lambda: c.page.evaluate("() => { late.style.display = ''; }"))
    lines(c)
    late = ref(c, "button", "Late")
    # it disappears for 1.5 s (a slow re-render on a loaded machine), then is back: the click waits for it
    c.driver.call(lambda: c.page.evaluate("() => { late.style.display = 'none'; "
                                          "setTimeout(() => late.style.display = '', 1500); }"))
    c.click(late)
    assert c.snapshot()[0] == "clicked late"
    # a click whose handler stalls the page well past one wait round must land exactly once
    c.click(ref(c, "button", "Busy"))
    assert c.driver.call(lambda: c.page.evaluate("() => window.n")) == 1


def test_a_vanished_or_covered_element_fails_promptly_with_a_readable_message(tab):
    c = tab(lambda m, t, f: page("Slow", SLOW))
    c.navigate("http://a.local/")
    lines(c)
    gone = ref(c, "link", "Gone soon")
    c.driver.call(lambda: c.page.evaluate("() => document.querySelector('a').remove()"))
    t = time.monotonic()
    with pytest.raises(ToolError) as e:
        c.click(gone)
    assert e.value.code == "ELEMENT_NOT_READY" and time.monotonic() - t < 3
    assert "is no longer on the page" in e.value.message and "Take a new snapshot" in e.value.message
    covered = ref(c, "link", "Covered")
    c.click(ref(c, "button", "Cover"))
    t = time.monotonic()
    with pytest.raises(ToolError) as e:
        c.click(covered)
    assert e.value.code == "ELEMENT_COVERED" and time.monotonic() - t < 10
    assert "close it first" in e.value.message


# -- memory: every episode releases its Chrome context ------------------------------------------------------------


def open_contexts():
    for d in chrome._drivers:  # let queued closes (from finalizers) run first
        d.call(lambda: None)
    return sum(d.contexts for d in chrome._drivers)


def test_close_and_reset_release_the_episode_browser(drive_spec):
    before = open_contexts()
    d = drive_spec(world={"app_fixture": "apps_demo"})
    d.open("http://rides.local/")
    assert open_contexts() == before + 1
    d.env.reset(d.env.sim.task.id)  # the next episode: the previous episode's tab is closed
    assert open_contexts() == before
    d.open("http://grocery.local/")
    d.env.close()
    d.env.close()  # idempotent
    assert open_contexts() == before


def test_a_dropped_env_releases_its_chrome_context(tasks):
    """Training code that drops an env without closing it (a crashed rollout, a forgotten close) must not leak a
    renderer per episode: the context is closed when the env is garbage-collected."""
    from conftest import Driver, make_task

    t = make_task(tasks, world={"app_fixture": "apps_demo"})
    before = open_contexts()
    for _ in range(3):
        d = Driver({**tasks, t.id: t}, t.id)
        d.open("http://food.local/")
        assert open_contexts() == before + 1
        del d
        gc.collect()
        assert open_contexts() == before


def test_a_chrome_that_served_enough_episodes_is_replaced(monkeypatch, tab):
    monkeypatch.setenv("COMPANION_CHROME_RECYCLE", "1")
    site = lambda m, t, f: page("A", "<h1>A</h1>")  # noqa: E731
    first = tab(site)
    first.navigate("http://a.local/")
    first.close()
    second = tab(site)  # the idle Chrome has served its quota: a fresh one takes over
    second.navigate("http://a.local/")
    assert second.driver is not first.driver and first.driver not in chrome._drivers
    first.driver.join(timeout=15)
    assert not first.driver.is_alive()
    assert 'heading "A"' in lines(second)

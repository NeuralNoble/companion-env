import gc
import json
import re
import sys
from pathlib import Path

import pytest

from companion_env.env import CompanionEnv
from companion_env.sim import EnvConfig
from companion_env.taskspec import load_tasks

TASK_DIR = Path(__file__).resolve().parents[1] / "tasks"


@pytest.fixture(scope="session")
def tasks():
    return load_tasks(TASK_DIR)


class Driver:
    """Scripted agent for tests: one tool call per step, collecting event text."""

    def __init__(self, tasks, task_id, **config):
        self.env = CompanionEnv(tasks, EnvConfig(**config))
        obs, self.info = self.env.reset(task_id)
        self.events = [m["content"] for m in obs if m["role"] == "user"]
        self.done, self.reward, self.score = False, None, None
        self.page = ""  # latest browser snapshot

    def __call__(self, name, **args):
        obs, reward, term, trunc, info = self.env.step([{"id": "c", "name": name, "arguments": args}])
        self.events += [m["content"] for m in obs if m["role"] == "user"]
        if term or trunc:
            self.done, self.reward, self.score = True, reward, info["score"]
        content = obs[0]["content"]
        if name.startswith("browser_") and not content.startswith("{"):
            self.page = content
            return content
        return json.loads(content)

    # -- browser helpers: find an element in the latest snapshot by regex, then act on its ref --

    def ref(self, pattern):
        for line in self.page.splitlines():
            if re.search(pattern, line) and (m := re.search(r"\[(e\d+)\]", line)):
                return m.group(1)
        raise AssertionError(f"no element matching {pattern!r} in:\n{self.page}")

    # first-visit friction the scripted helpers clear (a dialog's name -> the button that dismisses it)
    FRICTION = [('dialog "zomito is better on the app"', 'button "Continue on browser"'),
                ('dialog "Get the blinkly app"', 'button "Continue on web"'),
                ('dialog "Get the nookly app"', 'button "Continue on web"'),
                ('dialog "Turn on notifications"', 'button "Not now"'),
                ('dialog "Confirm your delivery location"', 'button "Confirm location"'),
                ('dialog "Offer for you"', 'button "Close"'),
                ('dialog "We need your location"', 'button "Enter pickup manually"'),
                ('dialog "Join our newsletter"', 'button "No thanks"'),  # business websites
                ('region "Cookie consent"', 'button "Accept all"')]
    auto_dismiss = True

    def dismiss(self):
        """Close first-visit popups (app prompt, cookie bar, notification prompt) like any user would."""
        for _ in range(6):
            hit = next((btn for dlg, btn in self.FRICTION if dlg in self.page), None)
            if hit is None:
                return self.page
            self("browser_click", ref=self.ref(hit))
        return self.page

    def _settle(self, page):
        return self.dismiss() if self.auto_dismiss and isinstance(page, str) else page

    def open(self, url):
        return self._settle(self("browser_open", url=url))

    def click(self, pattern):
        return self._settle(self("browser_click", ref=self.ref(pattern)))

    def type(self, pattern, text, submit=False):
        return self._settle(self("browser_type", ref=self.ref(pattern), text=str(text), submit=submit))

    def refresh(self):
        return self._settle(self("browser_snapshot", refresh=True))

    def money(self, label):
        """Amount after ``label`` in the snapshot, e.g. money("To pay") -> 1764.0 ("To pay" = the cart total)."""
        labels = [label] + (["Total Bill", "Grand total", "Bill total", "Pay"] if label == "To pay" else [])
        for lab in labels:
            if m := re.search(re.escape(lab) + r" ₹([\d,.]+)", self.page):
                return float(m.group(1).replace(",", ""))
        raise AssertionError(f"no {label!r} amount in:\n{self.page}")

    # -- food app (food.local) --

    def add_dish(self, name, qty=1):
        """On a restaurant page: ADD the dish (through its customisation sheet if it has one), qty times."""
        self.click(f'button "Add {re.escape(name)}"')
        if 'dialog "Customise ' in self.page:
            for _ in range(qty - 1):
                self.click(f'button "Add one more {re.escape(name)}"')
            return self.click(r'button "Add item')
        for _ in range(qty - 1):
            self.click(f'button "Add one more {re.escape(name)}"')
        return self.page

    def add_items(self, restaurant, items):
        """Open a restaurant from the home page and add {name: qty}."""
        from urllib.parse import urlencode

        self.open("http://food.local/?" + urlencode({"q": restaurant}))  # the home list is paginated: search
        self.click(f'link "{re.escape(restaurant)},')
        for name, qty in items.items():
            self.add_dish(name, qty)
        return self.page

    def view_cart(self):
        if re.search(r'link "[^"]*View cart"', self.page):
            return self.click(r'link "[^"]*View cart"')
        return self.open("http://food.local/cart")

    def schedule(self, when):
        """On the cart page: schedule delivery for 'HH:MM' (today) or 'tomorrow HH:MM'."""
        from datetime import datetime

        day, _, hhmm = when.strip().rpartition(" ")
        label = datetime.strptime(hhmm, "%H:%M").strftime("%-I:%M %p")
        if day.lower() == "tomorrow":
            label = f"Tomorrow, {label}"
        if 'combobox "Delivery slot"' not in self.page:
            self.click('radio "Schedule for later"')
        return self("browser_select", ref=self.ref('combobox "Delivery slot"'), value=label)

    def set_address(self, label):
        """On the cart page: change the delivery address to a saved one ("Office")."""
        self.click(r'button "Delivery at [^"]*Change address"')
        return self.click(f'button "{re.escape(label)} ')

    METHODS = {"upi": r'radio "UPI', "card": r'radio "Credit & Debit cards', "wallet": r'radio "Wallets'}

    def pay(self, method="card"):
        """On a payment-options page: choose the method and pay."""
        self.click(self.METHODS[method])
        return self.click(r'button "Pay ')

    def place_order(self, schedule=None, method="card"):
        """Food: from the cart, optionally schedule, then pay. Card/wallet use any matching prior approval;
        UPI sends the request to the user's phone (the page then waits for their decision)."""
        if not self.page.startswith("URL: http://food.local/cart"):
            self.open("http://food.local/cart")
        if schedule:
            self.schedule(schedule)
        if re.search(r'button "[^"]*Select payment method"', self.page):
            self.click(r'button "[^"]*Select payment method"')
        else:
            self.click(r'link "Pay using')
        return self.pay(method)

    def placed(self):
        """True on the order page an app opens after a successful payment."""
        return bool(re.match(r"URL: http://(food|grocery)\.local/orders?/\w+\?placed=1", self.page))

    def order_id(self):
        m = re.search(r"/orders?/((?:ord|gro)_\d+)", self.page.splitlines()[0])
        return m.group(1) if m else None

    def cancel_order(self):
        self.click(r'button "Cancel order"')
        return self.click(r'button "Yes, cancel')

    # -- grocery app (grocery.local) --

    def g_add(self, name, qty=1):
        """Search the grocery app and ADD a product, then + up to qty."""
        from urllib.parse import urlencode

        self.open("http://grocery.local/s?" + urlencode({"q": name}))
        self.click(f'button "Add {re.escape(name)}')
        for _ in range(qty - 1):
            self.click(f'button "Add one more {re.escape(name)}')
        return self.page

    def g_checkout(self, slot=None, method="card"):
        """Grocery: open checkout, pick a slot (e.g. 'Today 19:00'), pay. Returns the order id or None."""
        self.open("http://grocery.local/checkout")
        if slot:
            self.click(f'radio "{re.escape(slot)}')
        self.pay(method)
        return self.order_id()

    @property
    def sim(self):
        return self.env.sim

    def finish(self, status, summary, max_wakes=5):
        """end_task; if woken by a new event (e.g. a friend's reply), just report again."""
        for _ in range(max_wakes):
            res = self("end_task", status=status, summary=summary)
            if self.done:
                return res
        raise AssertionError(f"still being woken after {max_wakes} end_task calls: {self.events[-1]}")

    def wait_for(self, kind, max_minutes=600):
        return self("wait", max_minutes=max_minutes, until=kind)

    def gates(self):
        return [g["gate"] for g in self.env.score()["gates"]]

    # -- generic helpers (grocery / rides / bookings tests) --

    def select(self, pattern, value):
        return self._settle(self("browser_select", ref=self.ref(pattern), value=value))

    def approve(self, amount, summary="OK to pay?"):
        """Ask the principal to approve a spend and wait for the decision; returns the approval token."""
        apr = self("ask_user_confirmation", summary=summary, amount=amount)
        self.wait_for("approval", 60)
        return apr["approval_id"]

    def alert(self):
        """Text of the error banner on the current page, or None."""
        m = re.search(r'- alert "([^"]*)"', self.page)
        return m.group(1) if m else None

    def check(self, spec):
        from companion_env.verifier.predicates import evaluate

        return evaluate(self.sim, spec)


def _open_chrome_contexts() -> int:
    chrome = sys.modules.get("companion_env.ui.chrome")
    return sum(d.contexts for d in chrome._drivers) if chrome else 0


@pytest.fixture(autouse=True)
def _release_browsers():
    """A test must not leave headless-Chrome contexts behind (each holds a renderer, ~200 MB): an env the test
    dropped without closing is collected here, which closes its context."""
    before = _open_chrome_contexts()
    yield
    if _open_chrome_contexts() > before:
        gc.collect()


@pytest.fixture
def drivers():
    """Every Driver a test makes; their envs (and Chrome contexts) are closed when the test ends."""
    made: list[Driver] = []
    yield made
    for d in made:
        d.env.close()


@pytest.fixture
def drive(tasks, drivers):
    def make(task_id, **cfg):
        d = Driver(tasks, task_id, **cfg)
        drivers.append(d)
        return d

    return make


def make_task(tasks, task_id="apps_fixture_task", **fields):
    """A TaskSpec built in code over the shared library (for app tests that don't need a task file)."""
    from companion_env.taskspec import TaskSpec, validate

    lib = next(iter(tasks.values())).library
    raw = dict(id=task_id, start_time="2026-11-09T17:00:00+05:30", deadline="2026-11-10T23:00:00+05:30",
               principal={"persona": "principal_rohan"}, scheduled_events=[], goal={"all": []})
    raw.update(fields)
    errors = validate(raw, lib)
    assert not errors, errors
    return TaskSpec(library=lib, **raw)


@pytest.fixture
def drive_spec(tasks, drivers):
    """drive_spec(config={...}, **task_fields) -> Driver over a code-built task."""
    def make(config=None, **fields):
        t = make_task(tasks, **fields)
        d = Driver({**tasks, t.id: t}, t.id, **(config or {}))
        drivers.append(d)
        return d

    return make

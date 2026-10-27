"""Real-browser backend for the ``browser_*`` tools: headless Google Chrome driven by Playwright.

* Every request the page makes (documents, the React bundles, images, JSON API calls) is intercepted with
  ``context.route`` and answered in-process by the episode's site handlers, so there is no network and no server
  port: each episode is its own browser context, isolated by construction, and many episodes run side by side
  (one Chrome per thread, one context per episode).
* Snapshots come from Chrome's accessibility tree (``page.aria_snapshot(mode="ai")``, as in Playwright MCP). Refs
  are remapped to stable, session-wide refs keyed by what an element is (role, name, link target, the named
  regions/dialogs around it), so the same button keeps its ref across reloads and navigations.
* ``snapshot_mode="clean"`` (default) flattens anonymous wrappers and folds non-interactive subtrees into one text
  line; ``"realistic"`` returns the raw Chrome tree (with stable refs) - messier, like a real site's.
* Before every snapshot the page gets a ``sim:tick`` event when simulated time has moved, so live pages (order
  tracking, waiting-for-approval) refetch, like a real app polling; then we wait until the app is idle.
"""

from __future__ import annotations

import atexit
import functools
import json
import os
import queue
import re
import threading
import time
import weakref
from collections import deque
from concurrent.futures import Future
from typing import Callable
from urllib.parse import urljoin, urlsplit

import yaml

from companion_env.tools import ToolError
from companion_env.ui.http import parse_body

INTERACTIVE = {"link", "button", "textbox", "searchbox", "checkbox", "radio", "combobox", "switch", "tab", "menuitem",
               "menuitemcheckbox", "menuitemradio", "option", "slider", "spinbutton", "treeitem"}
CONTAINERS = {"dialog", "alertdialog", "region", "navigation", "banner", "main", "contentinfo", "complementary",
              "form", "search", "list", "listitem", "group", "radiogroup", "tablist", "tabpanel", "menu", "listbox",
              "article", "table", "row", "toolbar"}
CONTEXT_ROLES = {"dialog", "alertdialog", "region", "navigation", "banner", "contentinfo", "complementary", "form",
                 "search", "group", "radiogroup", "tablist", "listitem", "article", "menu", "listbox"}
STATE_ATTRS = ("checked", "disabled", "expanded", "selected", "pressed")
TEXT_INPUTS = {"textbox", "searchbox", "spinbutton", "combobox"}
# How long an action waits for its element to become usable (visible, stable, enabled, not covered). Generous, so a
# loaded machine never turns a slow render into an error; a ref that is gone from the page still fails at once.
ACTION_TIMEOUT_S = float(os.environ.get("COMPANION_ACTION_TIMEOUT_S", "20"))
ACTION_POLL_MS = 1000  # between two checks that the element is still on the page
COVERED_GRACE_S = 3.0  # an element covered (by a popup) this long, even after scrolling it to the centre
HIDDEN_GRACE_S = 2.0  # an element hidden this long (a closed sheet left in the page) is not coming back
MAX_REDIRECTS = 5
SETTLE_TIMEOUT_MS = 15000  # longest wait for a page to load and go idle (one that never settles is shown as it is)
NAV_TIMEOUT_MS = 30000  # a page load slower than this fails with NAVIGATION_FAILED
KEY = re.compile(r'^(?P<role>[^\s"\[]+)(?: "(?P<name>(?:[^"\\]|\\.)*)")?(?P<attrs>(?: \[[^\]]*\])*)\s*$')
VIEWPORTS = {"mobile": dict(viewport={"width": 412, "height": 915}, device_scale_factor=2, is_mobile=True,
                            has_touch=True),
             "desktop": dict(viewport={"width": 1280, "height": 900})}
SETTLE_JS = "() => (window.__appSettled ? window.__appSettled() : document.readyState === 'complete')"

HIDE_JS = """() => { for (const el of document.querySelectorAll('[aria-hidden="true"]')) {
  if (el.closest('[role="dialog"][aria-modal="true"]') && !el.matches('[role="dialog"] [aria-hidden="true"]')) continue;
  el.dataset.pwVis = el.style.visibility || '-'; el.style.visibility = 'hidden'; } }"""
RESTORE_JS = """() => { for (const el of document.querySelectorAll('[data-pw-vis]')) {
  el.style.visibility = el.dataset.pwVis === '-' ? '' : el.dataset.pwVis; delete el.dataset.pwVis; } }"""

# Chrome flags: the back/forward cache would keep every page an episode navigated away from alive in its renderer
# (``browser_back`` re-opens the URL, it never uses Chrome's history), so it only costs memory.
CHROME_ARGS = ["--disable-features=BackForwardCache", "--disable-extensions", "--disable-background-networking",
               "--disable-component-update", "--no-first-run", "--mute-audio"]


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class _Driver(threading.Thread):
    """A thread that owns one Playwright instance and one headless Chrome. Playwright's sync objects must only be
    used from the thread that created them, while env steps may run on any thread (``asyncio.to_thread``), so every
    browser operation is handed to the episode's driver thread and the caller waits. Route handlers therefore touch
    the sim on the driver thread while its owner is blocked - never concurrently.

    ``contexts`` counts open episode contexts, ``served`` every context ever opened: a Chrome that has served
    COMPANION_CHROME_RECYCLE contexts is retired once idle and a fresh one takes over, so the browser and Playwright
    driver processes don't grow over thousands of episodes."""

    def __init__(self):
        super().__init__(daemon=True, name="companion-chrome")
        # SimpleQueue: put() is reentrant, so a garbage-collection finalizer can post a close from any thread
        self.q: queue.SimpleQueue = queue.SimpleQueue()
        self.browser = None
        self.contexts = 0
        self.served = 0
        self.ready = threading.Event()
        self.error: BaseException | None = None
        self.start()
        self.ready.wait()
        if self.error:
            raise self.error

    def run(self) -> None:
        if not self._launch():
            return
        # No queued call is ever bound to a local of this long-lived frame: a stale reference here (e.g. a snapshot
        # of the frame's locals) would keep the last episode's browser - and its whole world - alive.
        while self._serve(self.q.get()):
            pass
        try:
            self.browser.close()
            self.pw.stop()
        except Exception:  # noqa: BLE001
            pass
        while True:  # anything posted after the stop: fail it instead of leaving a caller waiting forever
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                break
            if item is not None and item[1] is not None:
                item[1].set_exception(RuntimeError("the Chrome driver has shut down"))

    def _launch(self) -> bool:
        try:
            from playwright.sync_api import sync_playwright

            self.pw = sync_playwright().start()
            try:
                self.browser = self.pw.chromium.launch(channel="chrome", headless=True, args=CHROME_ARGS)
            except Exception:  # noqa: BLE001 - no system Chrome: fall back to the bundled Chromium
                self.browser = self.pw.chromium.launch(headless=True, args=CHROME_ARGS)
        except BaseException as exc:  # noqa: BLE001
            self.error = exc
            self.ready.set()
            return False
        self.ready.set()
        return True

    @staticmethod
    def _serve(item) -> bool:
        if item is None:
            return False
        fn, fut = item
        try:
            res = fn()
        except BaseException as exc:  # noqa: BLE001
            if fut is not None:
                fut.set_exception(exc)
        else:
            if fut is not None:
                fut.set_result(res)
        return True

    def call(self, fn):
        if threading.current_thread() is self:
            return fn()
        if not self.is_alive():
            raise RuntimeError("the Chrome driver has shut down")
        fut: Future = Future()
        self.q.put((fn, fut))
        return fut.result()

    def post(self, fn) -> None:
        """Run ``fn`` on the driver thread without waiting (safe from finalizers)."""
        self.q.put((fn, None))

    def stop(self) -> None:
        self.q.put(None)


_drivers: list[_Driver] = []
_drivers_lock = threading.Lock()


def driver() -> _Driver:
    """The least-loaded Chrome driver; up to COMPANION_CHROME_WORKERS (default 4) Chromes run in parallel. Idle
    Chromes that have served COMPANION_CHROME_RECYCLE (default 100) contexts are shut down and replaced."""
    with _drivers_lock:
        limit = max(1, _env_int("COMPANION_CHROME_WORKERS", 4))
        recycle = max(1, _env_int("COMPANION_CHROME_RECYCLE", 100))
        for d in [d for d in _drivers if (d.contexts <= 0 and d.served >= recycle) or not d.is_alive()]:
            _drivers.remove(d)
            d.stop()
        free = min(_drivers, key=lambda d: d.contexts, default=None)
        if free is None or (free.contexts > 0 and len(_drivers) < limit):
            free = _Driver()
            _drivers.append(free)
        free.contexts += 1
        free.served += 1
        return free


def _release_context(drv: _Driver, context) -> None:
    """Close an episode's browser context on its driver thread and free its slot. Runs as a garbage-collection
    finalizer for a browser nobody closed, so it only posts work (no Playwright calls, no locks here)."""

    def go():
        try:
            context.close()
        except Exception:  # noqa: BLE001
            pass
        with _drivers_lock:
            drv.contexts -= 1

    drv.post(go)


@atexit.register
def _shutdown() -> None:
    for d in _drivers:
        d.stop()
    for d in _drivers:
        d.join(timeout=5)


NOT_FOUND_HTML = "<!doctype html><title>Page not found</title><h1>Page not found</h1>"
TOO_MANY_REDIRECTS_HTML = ("<!doctype html><title>This page isn't working</title><h1>This page isn't working</h1>"
                           "<p>It redirected you too many times.</p>")


def _click_landed(log: str) -> bool:
    """From a timed-out click's call log: did the click itself happen (so it must not be repeated)? Playwright logs
    "performing click action", then "click action done" - or, when another element caught it, "... intercepts
    pointer events" / "retrying click action" (nothing was clicked)."""
    at = log.rfind("performing click action")
    if at < 0:
        return False
    after = log[at:]
    return "retrying" not in after and "intercepts pointer events" not in after


def _origin(url: str) -> tuple[str, str]:
    p = urlsplit(url)
    return p.scheme, p.netloc


def _client_redirect(url: str) -> str:
    """A stand-in page that loads ``url`` at once (replacing itself in history). It never reports settled, so the
    browser waits for the real page."""
    u = json.dumps(url)
    return (f"<!doctype html><title>Redirecting</title><script>window.__appSettled = () => false; "
            f"location.replace({u});</script>")


def _inject_head(body: bytes, snippet: str) -> bytes:
    """Put ``snippet`` at the start of the document's head (or first thing if there is no head tag)."""
    m = re.search(rb"<head[^>]*>", body, re.I)
    at = m.end() if m else (re.search(rb"<!doctype[^>]*>", body, re.I) or re.match(rb"", body)).end()
    return body[:at] + snippet.encode() + body[at:]


def _open_context(owner: weakref.ref, drv: _Driver, viewport: str):
    """A fresh browser context and tab for one episode (on the driver thread). Requests are routed to the owning
    ChromeBrowser through a weak reference; once it is gone they get a 404."""
    context = drv.browser.new_context(locale="en-IN", timezone_id="Asia/Kolkata",
                                      **VIEWPORTS.get(viewport, VIEWPORTS["mobile"]))

    def route(r):
        me = owner()
        if me is None:
            r.fulfill(status=404, content_type="text/html; charset=utf-8", body=NOT_FOUND_HTML)
        else:
            me._route(r)

    context.route("**/*", route)
    page = context.new_page()
    page.set_default_timeout(SETTLE_TIMEOUT_MS)
    page.set_default_navigation_timeout(NAV_TIMEOUT_MS)
    return context, page


def on_driver(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        return self.driver.call(lambda: method(self, *args, **kwargs))

    return wrapper


class Node:
    __slots__ = ("role", "name", "attrs", "children", "value", "url", "pw_ref", "parent", "extra")

    def __init__(self, role: str, name: str = "", attrs: dict | None = None, parent: Node | None = None):
        self.role, self.name, self.attrs, self.parent = role, name, attrs or {}, parent
        self.children: list[Node] = []
        self.value: str | None = None
        self.url: str | None = None
        self.pw_ref: str | None = self.attrs.get("ref")
        self.extra: dict = {}

    @property
    def interactive(self) -> bool:
        return self.role in INTERACTIVE or (self.role in ("generic", "img", "paragraph", "text", "listitem")
                                            and self.attrs.get("cursor") == "pointer" and self.pw_ref is not None
                                            and not self._inside_interactive() and not self._has_control())

    def _has_control(self) -> bool:
        return any(c.role in INTERACTIVE or c._has_control() for c in self.children)

    def _inside_interactive(self) -> bool:
        n = self.parent
        while n is not None:
            if n.role in INTERACTIVE or (n.attrs.get("cursor") == "pointer" and not n._has_control()):
                return True
            n = n.parent
        return False

    def text(self) -> str:
        parts = [self.name] if self.name and self.role not in ("generic",) else []
        if self.value and self.role not in INTERACTIVE:
            parts.append(self.value)
        for c in self.children:
            if c.role in ("/url", "/placeholder"):
                continue
            if t := c.text():
                parts.append(t)
        out: list[str] = []
        for p in parts:  # drop exact repeats (an image alt repeated as a caption, ...)
            if not out or out[-1] != p:
                out.append(p)
        return " ".join(out)


def _unescape(s: str) -> str:
    return re.sub(r'\\(.)', r"\1", s)


def parse_aria(text: str) -> Node:
    root = Node("#root")

    def build(item, parent: Node) -> None:
        if isinstance(item, dict):
            for k, v in item.items():
                node = _node(str(k), parent)
                if node is None:
                    continue
                if isinstance(v, list):
                    for c in v:
                        build(c, node)
                    if node.role in TEXT_INPUTS and node.value is None:
                        # a field with a placeholder lists its value as a child: `- /placeholder: ...` `- text: ...`
                        typed = [c for c in node.children if c.role == "text" and not c.name and c.value is not None]
                        if typed:
                            node.value = " ".join(c.value for c in typed)
                            node.children = [c for c in node.children if c not in typed]
                elif v is not None:
                    if node.role == "/url":
                        parent.url = str(v)
                        continue
                    if node.role == "/placeholder":
                        parent.extra["placeholder"] = str(v)
                        continue
                    node.value = str(v)
        elif isinstance(item, str):
            _node(item, parent)
        elif isinstance(item, list):
            for c in item:
                build(c, parent)

    def _node(key: str, parent: Node) -> Node | None:
        if key.startswith("/"):
            n = Node(key, parent=parent)
            parent.children.append(n)
            return n
        m = KEY.match(key)
        if not m:
            n = Node("text", key, parent=parent)
            parent.children.append(n)
            return n
        attrs = {}
        for a in re.findall(r"\[([^\]]*)\]", m.group("attrs") or ""):
            k, _, v = a.partition("=")
            attrs[k] = v if v else True
        n = Node(m.group("role"), _unescape(m.group("name") or ""), attrs, parent)
        if attrs.get("aria-hidden"):  # inert background behind a modal: not part of the page the user can use
            return None
        parent.children.append(n)
        return n

    data = yaml.safe_load(text) if text.strip() else []
    build(data, root)
    return root


def _q(s: str) -> str:
    return '"' + " ".join(str(s).split()).replace('"', "'") + '"'


class ChromeBrowser:
    """One episode's Chrome tab. Engines don't keep history; ``HybridBrowser`` does."""

    def __init__(self, sites: dict[str, Callable], home: str, keys: dict | None = None, mode: str = "clean",
                 viewport: str = "mobile", sim_clock: Callable[[], float] | None = None,
                 blocked_paths: tuple[str, ...] = ("/__",)):
        self.sites, self.home, self.mode = sites, home, mode
        self._keys = keys if keys is not None else {}
        self.sim_clock = sim_clock
        self.blocked = blocked_paths
        self.nodes: dict[str, Node] = {}
        self._seen_clock: float | None = None
        self.opened = False
        self.timings: deque[float] = deque(maxlen=256)
        self.driver = driver()
        try:
            self.context, self.page = self.driver.call(lambda: _open_context(weakref.ref(self), self.driver, viewport))
        except BaseException:
            with _drivers_lock:
                self.driver.contexts -= 1
            raise
        # Safety net for a browser nobody closes (an env dropped without close()): when this object is garbage
        # collected its Chrome context is closed too. The route handler holds only a weak reference, so Playwright
        # never keeps the episode (and its world) alive.
        self._finalizer = weakref.finalize(self, _release_context, self.driver, self.context)
        self._finalizer.atexit = False

    def close(self) -> None:
        """Close this episode's Chrome context (idempotent) and wait until it is gone."""
        if self._finalizer.detach() is None:
            return
        drv, context = self.driver, self.context

        def go():
            try:
                context.close()
            except Exception:  # noqa: BLE001
                pass
            with _drivers_lock:
                drv.contexts -= 1
        try:
            drv.call(go)
        except RuntimeError:  # the driver already shut down (interpreter exit): its Chrome is gone anyway
            pass

    # -- network ----------------------------------------------------------------------

    def _site_response(self, method: str, url: str, form: dict | None):
        """Answer one request in-process: the site handler's Response, or None (unknown host, blocked path)."""
        parts = urlsplit(url)
        site = self.sites.get(parts.netloc)
        if site is None or parts.scheme not in ("http", "https") or parts.path.startswith(self.blocked):
            return None
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        return site(method, target, form)

    def _route(self, route) -> None:
        """Answer every request the page makes in-process, redirects included. Chrome sends the follow-up request of
        a redirect we fulfil straight to the network (it is not routed again), so redirects are resolved here: the
        hops are followed in-process (POST -> 303 -> GET, as a browser would) and the page gets the final response.
        For a page load the address bar is then pointed at the final URL (``history.replaceState``, before any app
        script runs); a redirect to another host is loaded with a client-side navigation, which is routed."""
        req = route.request
        url, method = req.url, req.method
        form = parse_body(req.post_data_buffer, req.headers.get("content-type")) if method != "GET" else None
        nav = req.is_navigation_request()
        for _ in range(MAX_REDIRECTS + 1):
            resp = self._site_response(method, url, form)
            if resp is None:
                route.fulfill(status=404, content_type="text/html; charset=utf-8", body=NOT_FOUND_HTML)
                return
            if resp.location is None:
                break
            nxt = urljoin(url, resp.location)
            if nav and _origin(nxt) != _origin(req.url):
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=_client_redirect(nxt))
                return
            url, method, form = nxt, "GET", None
        else:
            route.fulfill(status=508, content_type="text/html; charset=utf-8", body=TOO_MANY_REDIRECTS_HTML)
            return
        body = resp.bytes()
        if url != req.url and nav and "html" in resp.content_type:
            body = _inject_head(body, f"<script>history.replaceState(null, '', {json.dumps(url)})</script>")
        route.fulfill(status=resp.status, body=body, headers={"Content-Type": resp.content_type,
                                                              **(resp.headers or {})})

    # -- navigation & actions -------------------------------------------------------------

    @property
    def url(self) -> str | None:
        return self.driver.call(lambda: self.page.url) if self.opened else None

    @on_driver
    def navigate(self, url: str) -> None:
        from playwright.sync_api import Error as PwError

        t = time.perf_counter()
        try:
            self.page.goto(url, wait_until="load")
        except PwError as exc:
            raise ToolError("NAVIGATION_FAILED", f"could not open {url}: {str(exc).splitlines()[0][:120]}") from None
        self.opened = True
        self._settle()
        self._seen_clock = self.sim_clock() if self.sim_clock else None
        self.timings.append(time.perf_counter() - t)

    def _settle(self) -> None:
        try:
            self.page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
            self.page.wait_for_function(SETTLE_JS, timeout=SETTLE_TIMEOUT_MS, polling=10)
        except Exception:  # noqa: BLE001 - a page that never settles is still shown as it is
            pass

    @on_driver
    def tick(self) -> None:
        """Let live pages refetch when simulated time has moved since the last snapshot."""
        if self.sim_clock is None or not self.opened:
            return
        now = self.sim_clock()
        if self._seen_clock is not None and now != self._seen_clock:
            try:
                self.page.evaluate("() => window.dispatchEvent(new Event('sim:tick'))")
            except Exception:  # noqa: BLE001
                pass
            self._settle()
        self._seen_clock = now

    def node(self, ref: str) -> Node:
        if not self.opened:
            raise ToolError("NO_PAGE", f"no page is open; use browser_open on {self.home}")
        n = self.nodes.get(ref.strip().strip("[]"))
        if n is None:
            raise ToolError("INVALID_REF", f"no element [{ref}] on this page; check the latest snapshot")
        if n.attrs.get("disabled"):
            raise ToolError("ELEMENT_DISABLED", f"[{ref}] is disabled")
        return n

    def _locator(self, n: Node):
        return self.page.locator(f"aria-ref={n.pw_ref}")

    def _gone(self, n: Node) -> bool:
        """The element from the last snapshot is no longer on the page (removed or replaced by a re-render)."""
        try:
            return self._locator(n).count() == 0
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _what(n: Node | None) -> str:
        return f' ({n.role} "{" ".join(n.name.split())}")' if n is not None and n.name else ""

    def _stale_message(self, ref: str, n: Node) -> str:
        dialog = ""
        try:
            top = self.page.locator('[role="dialog"][aria-modal="true"]:visible, '
                                    '[role="alertdialog"][aria-modal="true"]:visible')
            if top.count():
                dialog = top.last.get_attribute("aria-label") or ""
        except Exception:  # noqa: BLE001
            pass
        now = f' A dialog "{dialog}" is open now.' if dialog else ""
        return (f"The page changed since your last snapshot: [{ref}]{self._what(n)} is no longer on the page.{now} "
                "Take a new snapshot (browser_snapshot) and use the refs it shows.")

    def _act(self, fn, ref: str) -> None:
        """Run a user action. A page that sat while simulated time passed first catches up (live pages refetch, as
        a real app polls), then the action runs and we wait until the app is idle."""
        from playwright.sync_api import Error as PwError, TimeoutError as PwTimeout

        self.tick()
        n = self.nodes.get(ref.strip().strip("[]"))
        if n is not None and self._gone(n):  # the page changed while time passed: don't wait on a vanished element
            raise ToolError("ELEMENT_NOT_READY", self._stale_message(ref, n)) from None
        t = time.perf_counter()
        try:
            fn()
        except PwTimeout:
            raise ToolError("ELEMENT_NOT_READY", self._not_ready_message(ref, n)) from None
        except PwError as exc:
            raise ToolError("ACTION_FAILED", f"[{ref}]: {str(exc).splitlines()[0][:160]}") from None
        self._settle()
        self.timings.append(time.perf_counter() - t)

    def _not_ready_message(self, ref: str, n: Node | None) -> str:
        return (f"[{ref}]{self._what(n)} could not be used right now (it is hidden, disabled or still changing). "
                "Take a new snapshot (browser_snapshot) and try again.")

    def _until_ready(self, ref: str, n: Node, action, click: bool = False) -> None:
        """Run ``action(timeout_ms)`` - one Playwright call that first waits for the element to be usable - and keep
        waiting while the element is still on the page, up to ACTION_TIMEOUT_S of wall time: a slow, loaded machine
        must not turn into an error. A ref that is gone from the page (or hidden) fails within about a second, and a
        popup that keeps covering the element within a few seconds. A click is never repeated once it landed."""
        from playwright.sync_api import TimeoutError as PwTimeout

        deadline = time.monotonic() + ACTION_TIMEOUT_S
        covered_since = hidden_since = None
        scrolled = False
        while True:
            try:
                action(ACTION_POLL_MS)
                return
            except PwTimeout as exc:
                msg = str(exc)
                if click and _click_landed(msg):
                    return  # the click went through; whatever it started is awaited by _settle
                if self._gone(n):
                    raise ToolError("ELEMENT_NOT_READY", self._stale_message(ref, n)) from None
                now = time.monotonic()
                if "intercepts pointer events" in msg:
                    if click and not scrolled:
                        # a sticky bar or floating button sits over it: scroll it to the middle of the screen and
                        # retry, as a person would; a popup or overlay that keeps covering it is ELEMENT_COVERED
                        scrolled = True
                        try:
                            self._locator(n).evaluate("el => el.scrollIntoView({block: 'center', inline: 'nearest'})",
                                                      timeout=ACTION_POLL_MS)
                        except Exception:  # noqa: BLE001
                            pass
                        continue
                    covered_since = covered_since or now
                    if now - covered_since >= COVERED_GRACE_S:
                        raise ToolError("ELEMENT_COVERED", f"[{ref}] is covered by another element (a popup or "
                                                           "banner?); close it first") from None
                else:
                    covered_since = None
                if not self._visible(n):
                    hidden_since = hidden_since or now
                    if now - hidden_since >= HIDDEN_GRACE_S:
                        raise ToolError("ELEMENT_NOT_READY", self._not_ready_message(ref, n)) from None
                else:
                    hidden_since = None
                if now >= deadline:
                    raise ToolError("ELEMENT_NOT_READY", self._not_ready_message(ref, n)) from None

    def _visible(self, n: Node) -> bool:
        try:
            return self._locator(n).is_visible()
        except Exception:  # noqa: BLE001
            return True

    @on_driver
    def click(self, ref: str) -> None:
        n = self.node(ref)
        self._act(lambda: self._until_ready(ref, n, lambda ms: self._locator(n).click(timeout=ms), click=True), ref)

    @on_driver
    def type(self, ref: str, text: str, submit: bool = False) -> None:
        n = self.node(ref)
        if n.role not in TEXT_INPUTS or n.extra.get("select"):
            raise ToolError("NOT_TEXT_FIELD", f"[{ref}] is not a text field; use browser_click or browser_select")

        def go():
            self._until_ready(ref, n, lambda ms: self._locator(n).fill(str(text), timeout=ms))
            if submit:
                self._locator(n).press("Enter", timeout=ACTION_TIMEOUT_S * 1000)
        self._act(go, ref)

    @on_driver
    def select(self, ref: str, value: str) -> None:
        n = self.node(ref)
        opts = [c.name for c in n.children if c.role == "option"]
        if n.role not in ("combobox", "listbox") or not opts:
            raise ToolError("NOT_SELECT", f"[{ref}] is not a dropdown")
        want = str(value).strip().lower()
        match = next((o for o in opts if o.lower() == want), None) or next((o for o in opts if want and want in o.lower()), None)
        if match is None:
            raise ToolError("INVALID_OPTION", f"no option {value!r}; options: {opts}")
        self._act(lambda: self._until_ready(ref, n, lambda ms: self._locator(n).select_option(label=match, timeout=ms)),
                  ref)

    @on_driver
    def scroll(self, direction: str = "down", ref: str | None = None) -> None:
        if ref:
            n = self.node(ref)
            self._act(lambda: self._until_ready(ref, n, lambda ms: self._locator(n).scroll_into_view_if_needed(
                timeout=ms)), ref)
            return
        dy = {"down": 700, "up": -700, "bottom": 10**6, "top": -10**6}.get(direction, 700)
        self._act(lambda: self.page.mouse.wheel(0, dy), "page")
        self.page.wait_for_timeout(60)  # let scroll-triggered loading start
        self._settle()

    @on_driver
    def press(self, key: str) -> None:
        if not self.opened:
            raise ToolError("NO_PAGE", f"no page is open; use browser_open on {self.home}")
        self._act(lambda: self.page.keyboard.press(key), key)

    # -- snapshot -----------------------------------------------------------------------------

    @on_driver
    def snapshot(self, tick: bool = False) -> tuple[str, list[str]]:
        """(title, body lines). ``tick``: first let a live page catch up with simulated time (browser_snapshot)."""
        if tick:
            self.tick()
        try:
            raw = self._raw()
        except Exception:  # noqa: BLE001 - navigating mid-snapshot: settle and retry once
            self._settle()
            raw = self._raw()
        root = parse_aria(raw)
        self.nodes = {}
        seen: dict[tuple, int] = {}
        self._assign(root, (), seen)
        lines: list[str] = []
        if self.mode == "realistic":
            self._render_raw(root.children, 0, lines)
        else:
            self._render_clean(root.children, 0, lines)
        return self.page.title(), lines

    def _raw(self) -> str:
        """Chrome's accessibility tree. While a modal dialog is open (aria-modal), only the dialog is reachable -
        the page behind it is inert - so the snapshot is just the topmost dialog, as a screen reader presents it."""
        # Playwright's AI snapshot keeps aria-hidden content (avatar letters, decorative art) that Chrome's real
        # accessibility tree drops; hide it for the instant of the snapshot (visibility keeps the layout).
        self.page.evaluate(HIDE_JS)
        try:
            modal = self.page.locator('[role="dialog"][aria-modal="true"]:visible, '
                                      '[role="alertdialog"][aria-modal="true"]:visible')
            if modal.count():
                return modal.last.aria_snapshot(mode="ai")
            return self.page.aria_snapshot(mode="ai")
        finally:
            self.page.evaluate(RESTORE_JS)

    def _assign(self, n: Node, ctx: tuple, seen: dict) -> None:
        for c in n.children:
            if c.role.startswith("/"):
                continue
            if c.interactive and c.pw_ref:
                url = urljoin(self.page.url, c.url).split("#")[0] if c.url else ""
                base = (c.role, c.name if c.role != "textbox" or c.name else c.extra.get("placeholder", ""), url, ctx)
                seen[base] = seen.get(base, 0) + 1
                key = ("chrome", *base, seen[base])
                c.extra["ref"] = self._keys.setdefault(key, f"e{len(self._keys) + 1}")
                if c.role == "combobox" and any(o.role == "option" for o in c.children):
                    c.extra["select"] = True
                self.nodes[c.extra["ref"]] = c
            sub = ctx + ((c.role, c.name),) if c.role in CONTEXT_ROLES and c.name else ctx
            self._assign(c, sub, seen)

    def _state(self, n: Node) -> str:
        return "".join(f" {a}" if n.attrs.get(a) is True or n.attrs.get(a) == "true" else
                       (f" {a}={n.attrs[a]}" if a in n.attrs and a != "checked" else "")
                       for a in STATE_ATTRS if a in n.attrs)

    def _line(self, n: Node) -> str:
        ref = f" [{n.extra['ref']}]"
        role = n.role if n.role in INTERACTIVE else "clickable"
        name = n.name or (n.text() if role == "clickable" else "")
        if n.role == "checkbox" or n.role == "radio" or n.role == "switch":
            return f"{n.role} {_q(name)}{ref}{self._state(n)}"
        if n.role == "combobox" and any(c.role == "option" for c in n.children):
            opts = [c.name for c in n.children if c.role == "option"]
            cur = next((c.name for c in n.children if c.role == "option" and c.attrs.get("selected")), opts[0] if opts else "")
            return f"combobox {_q(name)}{ref}{self._state(n)} value={_q(cur)} options=[{' | '.join(opts)}]"
        if n.role in ("textbox", "searchbox", "spinbutton", "combobox"):
            ph = n.extra.get("placeholder")
            hint = f" placeholder={_q(ph)}" if ph and not n.value else ""
            return f"{n.role} {_q(name or ph or '')}{ref}{self._state(n)} value={_q(n.value or '')}{hint}"
        return f"{role} {_q(name)}{ref}{self._state(n)}"

    def _has_interactive(self, n: Node) -> bool:
        return any(c.interactive or c.role in ("heading", "alert", "status") or self._has_interactive(c)
                   for c in n.children if not c.role.startswith("/"))

    def _render_clean(self, nodes: list[Node], depth: int, out: list[str]) -> None:
        pad = "  " * depth
        run: list[str] = []
        last = [""]  # name of the control just emitted: its <label> text repeats it

        def flush():
            if run:
                text = " ".join(run)
                if text.strip() and " ".join(text.split()) != last[0]:
                    out.append(f"{pad}- text {_q(text)}")
                run.clear()
            last[0] = ""

        for n in nodes:
            if n.role.startswith("/"):
                continue
            if n.interactive and "ref" not in n.extra:
                continue  # a control Chrome gives no ref (e.g. a hidden, pointer-events: none carousel arrow)
            if n.interactive:
                flush()
                out.append(f"{pad}- {self._line(n)}")
                last[0] = " ".join((n.name or "").split())
                continue
            if n.role == "img":
                if n.name:  # icons that carry meaning (diet marks, ratings); decorative photos have empty alt
                    run.append(n.name)
                continue
            if n.role == "heading":
                flush()
                out.append(f"{pad}- heading {_q(n.text())} [level={n.attrs.get('level', '')}]")
                continue
            if n.role in ("alert", "status") and not self._has_interactive(n):
                flush()
                if t := n.text():
                    out.append(f"{pad}- {n.role} {_q(t)}")
                continue
            if n.role == "deletion":
                run.append(f"(was {n.text()})")
                continue
            if not self._has_interactive(n):
                t = n.text()
                if not t:
                    continue
                if n.role == "listitem":
                    flush()
                    out.append(f"{pad}- listitem {_q(t)}")
                else:
                    run.append(t)
                continue
            if n.role in CONTAINERS and (n.name or n.role in ("dialog", "alertdialog", "listitem", "list", "navigation",
                                                              "banner", "main", "contentinfo", "form", "search")):
                flush()
                label = f" {_q(n.name)}" if n.name else ""
                out.append(f"{pad}- {n.role}{label}{self._state(n)}:")
                self._render_clean(n.children, depth + 1, out)
                continue
            flush()
            if n.value and n.role not in ("generic",):
                run.append(n.value)
            self._render_clean(n.children, depth, out)  # anonymous wrapper: transparent
        flush()

    def _render_raw(self, nodes: list[Node], depth: int, out: list[str]) -> None:
        pad = "  " * depth
        for n in nodes:
            if n.role == "/url":
                continue
            attrs = "".join(f" [{k}]" if v is True else f" [{k}={v}]" for k, v in n.attrs.items() if k != "ref")
            ref = f" [{n.extra['ref']}]" if "ref" in n.extra else ""
            name = f" {_q(n.name)}" if n.name else ""
            val = f": {n.value}" if n.value else ""
            if n.url and n.role == "link":
                attrs += f" [url={n.url}]"
            out.append(f"{pad}- {n.role}{name}{attrs}{ref}{val}{':' if n.children and not val else ''}")
            self._render_raw(n.children, depth + 1, out)

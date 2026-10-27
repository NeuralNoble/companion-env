"""The agent's browser. ``HybridBrowser`` (bottom) runs every site in headless Chrome (``ui/chrome.py``) by default;
``Browser`` is the in-process engine used by ``browser_backend="inprocess"`` (no Chrome): it fetches pages from the
WSGI-style site handlers (no network, no Chromium) and renders server-rendered HTML - the business websites - as an
accessibility-tree text snapshot in which every interactive element carries a stable ref like ``[e12]``.

Refs are keyed by what an element does (link target, form action + hidden fields + name/value), so the same
link or button keeps its ref across reloads and navigations within a session.
"""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urlencode, urljoin, urlsplit

from companion_env.tools import ToolError
from companion_env.ui.http import Response

Site = Callable[[str, str, dict | None], Response]  # (method, path?query, form) -> Response

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"script", "style", "head", "template", "noscript"}
INLINE = {"span", "strong", "b", "em", "i", "small", "code", "abbr", "sup", "sub", "label", "#text"}
ROLES = {"header": "banner", "nav": "navigation", "main": "main", "footer": "contentinfo", "form": "form",
         "ul": "list", "ol": "list", "li": "listitem", "section": "region", "article": "article", "aside": "complementary"}
TEXT_BLOCKS = {"p", "div", "td", "th", "dd", "dt", "figcaption", "blockquote", "pre"}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str] | None = None, parent: Node | None = None, text: str = ""):
        self.tag, self.attrs, self.parent, self.text = tag, attrs or {}, parent, text
        self.children: list[Node] = []
        self.ref: str | None = None
        self.value = self.attrs.get("value", "")
        self.checked = "checked" in self.attrs

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def ancestor(self, tag: str) -> Node | None:
        n = self.parent
        while n and n.tag != tag:
            n = n.parent
        return n

    def text_content(self) -> str:
        if self.tag == "#text":
            return self.text
        return " ".join(t for c in self.children if c.tag not in SKIP and (t := c.text_content()))

    @property
    def interactive(self) -> bool:
        if self.tag == "a":
            return "href" in self.attrs
        if self.tag == "input":
            return self.attrs.get("type", "text") != "hidden"
        return self.tag in ("button", "select", "textarea")


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.cur = Node("#document")

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: v if v is not None else "" for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.cur = self.cur.parent

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(Node("#text", parent=self.cur, text=data))


def parse_html(html: str) -> Node:
    p = _Parser()
    p.feed(html)
    p.close()
    return p.root


def _norm(s: str) -> str:
    return " ".join(s.split())


def _quote(s: str) -> str:
    return '"' + _norm(s).replace('"', "'") + '"'


class Browser:
    def __init__(self, sites: dict[str, Site], home: str):
        self.sites, self.home = sites, home
        self.url: str | None = None
        self.root: Node | None = None
        self.status = 0
        self.history: list[str] = []
        self._keys: dict[tuple, str] = {}  # session-wide: element identity -> ref
        self.nodes: dict[str, Node] = {}

    # -- navigation -----------------------------------------------------------

    def open(self, url: str) -> str:
        self._navigate("GET", urljoin(self.url or self.home, url.strip()), None)
        return self.snapshot()

    def back(self) -> str:
        if not self.history:
            raise ToolError("NO_HISTORY", "there is no previous page")
        self._navigate("GET", self.history.pop(), None, push=False)
        return self.snapshot()

    def reload(self) -> str:
        if self.url is None:
            raise ToolError("NO_PAGE", f"no page is open; use browser_open on {self.home}")
        self._navigate("GET", self.url, None, push=False)
        return self.snapshot()

    def _navigate(self, method: str, url: str, form: dict | None, push: bool = True) -> None:
        prev = self.url
        for _ in range(5):
            parts = urlsplit(url)
            site = self.sites.get(parts.netloc)
            if parts.scheme not in ("http", "https"):
                raise ToolError("NAVIGATION_BLOCKED", f"cannot open {url}: only http(s) URLs are supported", url=url)
            if site is None:  # don't list the known sites: the agent has to discover them (web_search, emails, ...)
                raise ToolError("NAVIGATION_BLOCKED", f"could not resolve host {parts.netloc or url!r}",
                                reason="HOST_NOT_FOUND", host=parts.netloc, url=url)
            target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            resp = site(method, target, form)
            if resp.location is None:
                break
            method, form, url = "GET", None, urljoin(url, resp.location)
        else:
            raise ToolError("TOO_MANY_REDIRECTS", url)
        if push and prev:
            self.history.append(prev)
        self.url = urljoin(url, resp.url) if resp.url else url
        self.status = resp.status
        self.root = parse_html(resp.text)
        self._assign_refs()

    def _assign_refs(self) -> None:
        self.nodes, seen = {}, {}
        for n in self.root.walk():
            if not n.interactive:
                continue
            if n.tag == "select":
                opts = [o for o in n.walk() if o.tag == "option"]
                sel = next((o for o in opts if "selected" in o.attrs), opts[0] if opts else None)
                n.value = (sel.attrs.get("value", _norm(sel.text_content())) if sel else "")
            base = self._identity(n)
            seen[base] = seen.get(base, 0) + 1
            key = (*base, seen[base])
            n.ref = self._keys.setdefault(key, f"e{len(self._keys) + 1}")
            self.nodes[n.ref] = n

    def _identity(self, n: Node) -> tuple:
        if n.tag == "a":
            return ("a", urljoin(self.url, n.attrs["href"]).split("#")[0])
        form = n.ancestor("form")
        fkey = ()
        if form:
            hidden = tuple(sorted((h.attrs.get("name", ""), h.attrs.get("value", "")) for h in form.walk()
                                  if h.tag == "input" and h.attrs.get("type") == "hidden"))
            fkey = (form.attrs.get("method", "get").lower(), urljoin(self.url, form.attrs.get("action", "")), hidden)
        name = n.attrs.get("name", "")
        return (n.tag, n.attrs.get("type", ""), fkey, name, n.attrs.get("value", "") if n.tag == "button" else "",
                "" if (form or name) else self._name(n))

    # -- actions --------------------------------------------------------------

    def _node(self, ref: str) -> Node:
        if self.root is None:
            raise ToolError("NO_PAGE", f"no page is open; use browser_open on {self.home}")
        n = self.nodes.get(ref.strip().strip("[]"))
        if n is None:
            raise ToolError("INVALID_REF", f"no element [{ref}] on this page; check the latest snapshot")
        if "disabled" in n.attrs:
            raise ToolError("ELEMENT_DISABLED", f"[{ref}] is disabled")
        return n

    def click(self, ref: str) -> str:
        n = self._node(ref)
        kind = n.attrs.get("type", "text" if n.tag == "input" else "submit")
        if n.tag == "a":
            return self.open(n.attrs["href"])
        if n.tag == "input" and kind in ("checkbox", "radio"):
            if kind == "radio":
                form = n.ancestor("form") or self.root
                for r in form.walk():
                    if r.tag == "input" and r.attrs.get("type") == "radio" and r.attrs.get("name") == n.attrs.get("name"):
                        r.checked = False
            n.checked = not n.checked if kind == "checkbox" else True
            return self.snapshot()
        if (n.tag == "button" and kind == "submit") or (n.tag == "input" and kind in ("submit", "image")):
            return self._submit(n)
        if n.tag in ("input", "textarea", "select"):
            return self.snapshot()  # focusing a field does nothing
        raise ToolError("NOT_CLICKABLE", f"[{ref}] does nothing when clicked")

    def type(self, ref: str, text: str, submit: bool = False) -> str:
        n = self._node(ref)
        if n.tag == "select" or (n.tag == "input" and n.attrs.get("type") in ("checkbox", "radio", "submit", "button")) \
                or n.tag not in ("input", "textarea"):
            raise ToolError("NOT_TEXT_FIELD", f"[{ref}] is not a text field; use browser_click or browser_select")
        n.value = str(text)
        if submit:
            form = n.ancestor("form")
            if form is None:
                raise ToolError("NO_FORM", f"[{ref}] is not inside a form")
            button = next((b for b in form.walk() if b.tag == "button" and b.attrs.get("type", "submit") == "submit"), None)
            return self._submit(button or n, form)
        return self.snapshot()

    def select(self, ref: str, value: str) -> str:
        n = self._node(ref)
        if n.tag != "select":
            raise ToolError("NOT_SELECT", f"[{ref}] is not a dropdown")
        opts = [(o.attrs.get("value", _norm(o.text_content())), _norm(o.text_content())) for o in n.walk() if o.tag == "option"]
        want = str(value).strip().lower()
        match = next((v for v, label in opts if want in (v.lower(), label.lower())), None) or \
            next((v for v, label in opts if want and want in label.lower()), None)
        if match is None:
            raise ToolError("INVALID_OPTION", f"no option {value!r}; options: {[label for _, label in opts]}")
        n.value = match
        return self.snapshot()

    def _submit(self, button: Node, form: Node | None = None) -> str:
        form = form or button.ancestor("form")
        if form is None:
            raise ToolError("NO_FORM", "button is not inside a form")
        fields: dict[str, str] = {}
        for f in form.walk():
            name, kind = f.attrs.get("name"), f.attrs.get("type", "text")
            if not name or "disabled" in f.attrs:
                continue
            if f.tag == "input" and kind in ("checkbox", "radio"):
                if f.checked:
                    fields[name] = f.attrs.get("value", "on")
            elif (f.tag == "input" and kind not in ("submit", "button", "image", "reset")) or f.tag in ("select", "textarea"):
                fields[name] = f.value
        if button.tag in ("button", "input") and button.attrs.get("name"):
            fields[button.attrs["name"]] = button.attrs.get("value", "")
        action = urljoin(self.url, form.attrs.get("action", "") or self.url)
        if form.attrs.get("method", "get").lower() == "post":
            self._navigate("POST", action, fields)
        else:
            self._navigate("GET", action.split("?")[0] + "?" + urlencode(fields), None)
        return self.snapshot()

    # -- snapshot ------------------------------------------------------------

    def snapshot(self) -> str:
        if self.root is None:
            return f"(blank page) open {self.home} to start"
        title = next((_norm(n.text_content()) for n in self.root.walk() if n.tag == "title"), "")
        body = next((n for n in self.root.walk() if n.tag == "body"), self.root)
        lines = [f"URL: {self.url}", f"Title: {title}"]
        if self.status >= 400:
            lines.append(f"HTTP {self.status}")
        self._render(body.children, 0, lines)
        return "\n".join(lines)

    def _name(self, n: Node) -> str:
        if label := n.attrs.get("aria-label"):
            return _norm(label)
        if n.tag in ("input", "select", "textarea"):
            if (lab := n.ancestor("label")) is not None:
                return _norm(" ".join(c.text_content() for c in lab.children if c.tag not in ("select", "option", "textarea")))
            if nid := n.attrs.get("id"):
                lab = next((x for x in self.root.walk() if x.tag == "label" and x.attrs.get("for") == nid), None)
                if lab:
                    return _norm(lab.text_content())
            return n.attrs.get("placeholder") or n.attrs.get("name", "")
        return _norm(n.text_content())

    def _line(self, n: Node) -> str:
        kind = n.attrs.get("type", "text")
        ref = f" [{n.ref}]" + (" disabled" if "disabled" in n.attrs else "")
        if n.tag == "a":
            return f"link {_quote(self._name(n))}{ref}"
        if n.tag == "button" or (n.tag == "input" and kind in ("submit", "button", "reset")):
            return f"button {_quote(self._name(n) or n.attrs.get('value', ''))}{ref}"
        if n.tag == "select":
            opts = [_norm(o.text_content()) for o in n.walk() if o.tag == "option"]
            cur = next((_norm(o.text_content()) for o in n.walk()
                        if o.tag == "option" and o.attrs.get("value", _norm(o.text_content())) == n.value), n.value)
            return f"combobox {_quote(self._name(n))}{ref} value={_quote(cur)} options=[{' | '.join(opts)}]"
        if kind in ("checkbox", "radio"):
            return f"{kind} {_quote(self._name(n))}{ref}" + (" checked" if n.checked else "")
        role = {"number": "spinbutton", "search": "searchbox"}.get(kind, "textbox")
        hint = f" placeholder={_quote(n.attrs['placeholder'])}" if n.attrs.get("placeholder") and not n.value else ""
        return f"{role} {_quote(self._name(n))}{ref} value={_quote(n.value)}{hint}"

    def _render(self, nodes: list[Node], depth: int, out: list[str]) -> None:
        pad = "  " * depth
        run: list[str] = []

        def flush():
            if text := _norm(" ".join(run)):
                out.append(f"{pad}- text {_quote(text)}")
            run.clear()

        for n in nodes:
            if n.tag in SKIP:
                continue
            if n.tag == "#text":
                run.append(n.text)
                continue
            if n.tag == "label" and not any(c.interactive for c in n.walk()):
                run.append(n.text_content())
                continue
            if n.tag in INLINE and not any(c.interactive or c.tag not in INLINE for c in n.walk() if c is not n):
                run.append(n.text_content())
                continue
            flush()
            if n.interactive:
                out.append(f"{pad}- {self._line(n)}")
            elif n.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                out.append(f"{pad}- heading {_quote(n.text_content())} [level={n.tag[1]}]")
            elif n.attrs.get("role") in ("alert", "status") and not any(c.interactive for c in n.walk()):
                out.append(f"{pad}- {n.attrs['role']} {_quote(n.text_content())}")
            elif n.tag == "img":
                out.append(f"{pad}- img {_quote(n.attrs.get('alt', ''))}")
            elif (role := n.attrs.get("role") or ROLES.get(n.tag)) and role not in ("presentation", "none"):
                simple = not any(c.interactive or c.tag in TEXT_BLOCKS or c.tag in ROLES for c in n.walk() if c is not n)
                if n.tag in ("section", "article", "aside") and "aria-label" not in n.attrs:
                    self._render(n.children, depth, out)
                elif simple and role == "listitem":
                    out.append(f"{pad}- listitem {_quote(n.text_content())}")
                else:
                    label = f" {_quote(n.attrs['aria-label'])}" if n.attrs.get("aria-label") else ""
                    out.append(f"{pad}- {role}{label}:")
                    self._render(n.children, depth + 1, out)
            elif n.tag == "label":  # the label text is already the control's accessible name
                self._render([c for c in n.walk() if c.interactive], depth, out)
            else:
                self._render(n.children, depth, out)  # transparent container (div, p, ...)
        flush()


CHROME_HOSTS = {"food.local", "grocery.local", "bookings.local", "rides.local"}  # the React apps


class HybridBrowser:
    """The agent's browser. Picks an engine per site: the React apps and every handler marked ``chrome = True`` (the
    business websites) run in headless Chrome (``ui/chrome.py``); any other site in the in-process ``Browser``.
    ``backend``: ``auto`` | ``chrome`` (everything in Chrome) | ``inprocess`` (no Chrome). Refs are shared across
    engines and stable; history is kept here (``back`` reopens the previous URL, in its engine). ``close()`` releases
    the Chrome context; the env calls it on reset and close."""

    def __init__(self, sites: dict[str, Site], home: str, backend: str = "auto", mode: str = "clean",
                 viewport: str = "mobile", sim_clock: Callable[[], float] | None = None):
        self.sites, self.home, self.backend, self.mode, self.viewport = sites, home, backend, mode, viewport
        self.sim_clock = sim_clock
        self._keys: dict[tuple, str] = {}
        self.inproc = Browser(sites, home)
        self.inproc._keys = self._keys
        self._chrome = None
        self.engine: str | None = None
        self.history: list[tuple[str, str]] = []

    @property
    def chrome(self):
        if self._chrome is None:
            from companion_env.ui.chrome import ChromeBrowser

            self._chrome = ChromeBrowser(self.sites, self.home, keys=self._keys, mode=self.mode,
                                         viewport=self.viewport, sim_clock=self.sim_clock)
        return self._chrome

    def close(self) -> None:
        """Release the Chrome context (idempotent); the browser is then blank, like a fresh one."""
        if self._chrome is not None:
            self._chrome.close()
            self._chrome = None
        if self.engine == "chrome":
            self.engine = None
        self.history.clear()

    @property
    def url(self) -> str | None:
        if self.engine == "chrome":
            return self.chrome.url
        return self.inproc.url

    def _engine_for(self, url: str) -> str:
        if self.backend == "inprocess":
            return "inproc"
        if self.backend == "chrome":
            return "chrome"
        host = urlsplit(url).netloc
        # business websites (ui/sites.py) mark their handlers ``chrome = True``: they run in Chrome like the apps
        return "chrome" if host in CHROME_HOSTS or getattr(self.sites.get(host), "chrome", False) else "inproc"

    def _go(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise ToolError("NAVIGATION_BLOCKED", f"cannot open {url}: only http(s) URLs are supported", url=url)
        if parts.netloc not in self.sites:  # don't list the known sites: the agent has to discover them
            raise ToolError("NAVIGATION_BLOCKED", f"could not resolve host {parts.netloc or url!r}",
                            reason="HOST_NOT_FOUND", host=parts.netloc, url=url)
        eng = self._engine_for(url)
        if eng == "chrome":
            self.chrome.navigate(url)
        else:
            self.inproc._navigate("GET", url, None, push=False)
        self.engine = eng

    def _remember(self, before: tuple[str | None, str | None]) -> None:
        eng, url = before
        if url and url != self.url:
            self.history.append((eng, url))
        if self.engine == "inproc" and self.url and self._engine_for(self.url) == "chrome":
            self.chrome.navigate(self.url)  # a link from a plain site into a JS app: continue in Chrome
            self.engine = "chrome"

    # -- tool surface ---------------------------------------------------------------------------

    def open(self, url: str) -> str:
        before = (self.engine, self.url)
        self._go(urljoin(self.url or self.home, url.strip()))
        if before[1]:
            self.history.append(before)
        return self.snapshot(tick=False)

    def back(self) -> str:
        if not self.history:
            raise ToolError("NO_HISTORY", "there is no previous page")
        _, url = self.history.pop()
        self._go(url)
        return self.snapshot(tick=False)

    def reload(self) -> str:
        if self.url is None:
            raise ToolError("NO_PAGE", f"no page is open; use browser_open on {self.home}")
        self._go(self.url)
        return self.snapshot(tick=False)

    def _do(self, inproc_fn, chrome_fn) -> str:
        if self.engine is None:
            raise ToolError("NO_PAGE", f"no page is open; use browser_open on {self.home}")
        before = (self.engine, self.url)
        if self.engine == "chrome":
            chrome_fn()
        else:
            inproc_fn()
        self._remember(before)
        return self.snapshot(tick=False)

    def click(self, ref: str) -> str:
        return self._do(lambda: self.inproc.click(ref), lambda: self.chrome.click(ref))

    def type(self, ref: str, text: str, submit: bool = False) -> str:
        return self._do(lambda: self.inproc.type(ref, text, submit), lambda: self.chrome.type(ref, text, submit))

    def select(self, ref: str, value: str) -> str:
        return self._do(lambda: self.inproc.select(ref, value), lambda: self.chrome.select(ref, value))

    def scroll(self, direction: str = "down", ref: str | None = None) -> str:
        if ref and self.engine == "inproc":
            self.inproc._node(ref)
        return self._do(lambda: None, lambda: self.chrome.scroll(direction, ref))

    def press(self, key: str) -> str:
        return self._do(lambda: None, lambda: self.chrome.press(key))

    def snapshot(self, tick: bool = True) -> str:
        """The current page. ``tick`` (browser_snapshot): a live JS page first catches up with simulated time."""
        if self.engine is None:
            return f"(blank page) open {self.home} to start"
        if self.engine == "inproc":
            return self.inproc.snapshot()
        title, lines = self.chrome.snapshot(tick=tick)
        return "\n".join([f"URL: {self.chrome.url}", f"Title: {title}", *lines])

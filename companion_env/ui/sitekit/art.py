"""Inline SVG: line icons, a logo mark per business and a hero illustration per kind of business. Colours come from
the theme's CSS variables (classes ``a-*`` in ``assets.CSS``). Every graphic is decorative (``aria-hidden``)."""

from __future__ import annotations

import re
from html import escape

ICON_PATHS = {
    "doc": '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/><path d="M10 13h6M10 17h6"/>',
    "home": '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "stamp": '<path d="M9.5 3h5v5.5l3.5 4.5H6l3.5-4.5z"/><path d="M5 16h14v4H5z"/>',
    "chat": '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9.5h8M8 12.5h5"/>',
    "laptop": '<rect x="5" y="5" width="14" height="10" rx="1.2"/><path d="M3 19h18"/>',
    "phone": '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M11 18h2"/>',
    "bolt": '<path d="M13 2L4.5 14H11l-1 8L19 10h-6.5z"/>',
    "wrench": '<path d="M15 3.5a5 5 0 0 0-5.6 6.7L3.5 16.1l2.4 2.4 5.9-5.9A5 5 0 0 0 18.5 7l-3 3-2.4-.6-.6-2.4z"/>',
    "truck": '<path d="M2.5 6h11v10h-11z"/><path d="M13.5 9.5h4l3 3.5v3h-7"/><circle cx="6.5" cy="17.5" r="2"/><circle cx="17" cy="17.5" r="2"/>',
    "box": '<path d="M3 7.5L12 3l9 4.5-9 4.5z"/><path d="M3 7.5v9L12 21l9-4.5v-9"/><path d="M12 12v9"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "spark": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3.5 7l8.5 6 8.5-6"/>',
    "call": '<path d="M5 3.5h3.5l2 5-2.3 1.4a11 11 0 0 0 5.4 5.4l1.4-2.3 5 2V19a2 2 0 0 1-2 2A16.5 16.5 0 0 1 3 5.5a2 2 0 0 1 2-2z"/>',
    "pin": '<path d="M12 21s-7-6.3-7-11.8a7 7 0 0 1 14 0C19 14.7 12 21 12 21z"/><circle cx="12" cy="9.2" r="2.5"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19.5 7"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.6a5 5 0 0 1 5.5 4.9"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "chev": '<path d="M6 9l6 6 6-6"/>',
    "heart": '<path d="M12 20s-7.5-4.6-9.2-9.3A5 5 0 0 1 12 7a5 5 0 0 1 9.2 3.7C19.5 15.4 12 20 12 20z"/>',
    "scale": '<path d="M12 4v16M7.5 20h9M5 7h14"/><path d="M5 7l-2.8 6a3 3 0 0 0 5.6 0zM19 7l-2.8 6a3 3 0 0 0 5.6 0z"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/>',
    "clock2": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5h4"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    "alert": '<path d="M12 3l9.5 17h-19z"/><path d="M12 10v4.5M12 17.5h.01"/>',
}


def icon(name: str, size: int = 20, cls: str = "ic") -> str:
    return (f'<svg class="{cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
            f'{ICON_PATHS.get(name, ICON_PATHS["spark"])}</svg>')


def star(size: int = 14) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
            '<path class="a-accent" d="M12 2.8l2.8 5.8 6.3.9-4.6 4.4 1.1 6.3L12 17.2l-5.6 3 1.1-6.3L2.9 9.5l6.3-.9z"/></svg>')


def initials(name: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z']*", name) if w.lower() not in ("the", "and", "of")]
    if not words:
        return "•"
    caps = re.findall(r"[A-Z]", words[0])
    if len(caps) >= 2:
        return "".join(caps[:2])
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return words[0][:2].title()


def logo_mark(kind: str, name: str, size: int = 38) -> str:
    ini = escape(initials(name))
    fs = 15 if len(ini) > 1 else 19
    text = (f'<text x="20" y="20" dy="0.36em" text-anchor="middle" class="a-white logo-ini" '
            f'font-size="{fs}">{ini}</text>')
    shapes = {
        "monogram": f'<rect width="40" height="40" rx="10" class="a-brand"/><rect x="26" y="26" width="10" height="10" rx="3" class="a-accent"/>{text}',
        "circle": f'<circle cx="20" cy="20" r="20" class="a-brand"/><circle cx="20" cy="20" r="16.5" fill="none" stroke-width="1.5" class="a-accent-stroke"/>{text}',
        "shield": f'<path d="M20 1.5l16 5.5v11c0 10-6.8 16.6-16 20.5C10.8 34.6 4 28 4 18V7z" class="a-brand"/><path d="M12 31.5h16" stroke-width="2.5" class="a-accent-stroke"/>'
                  f'<text x="20" y="18" dy="0.36em" text-anchor="middle" class="a-white logo-ini" font-size="{fs}">{ini}</text>',
        "spark": '<rect x="2" y="2" width="17" height="17" rx="8.5" class="a-brand"/><rect x="21" y="2" width="17" height="17" rx="4" class="a-accent"/>'
                 '<rect x="2" y="21" width="17" height="17" rx="4" class="a-brand-dark"/><rect x="21" y="21" width="17" height="17" rx="8.5" class="a-brand"/>',
        "stack": '<rect x="3" y="9" width="24" height="24" rx="6" class="a-accent" transform="rotate(-8 15 21)"/>'
                 f'<rect x="12" y="5" width="25" height="25" rx="6" class="a-brand" opacity="0.94"/>'
                 f'<text x="24.5" y="17.5" dy="0.36em" text-anchor="middle" class="a-white logo-ini" font-size="{fs - 2}">{ini}</text>',
    }
    return (f'<svg class="logo-mark" width="{size}" height="{size}" viewBox="0 0 40 40" aria-hidden="true" '
            f'focusable="false">{shapes.get(kind, shapes["monogram"])}</svg>')


def wordmark(name: str) -> str:
    """Brand name as a styled wordmark: CamelCase splits into two tones; extra words become a small tag."""
    words = name.split()
    main, rest = words[0], " ".join(words[1:])
    m = re.match(r"^([A-Z][a-z]+)([A-Z].*)$", main)
    if m:
        main_html = f'<span class="wm-a">{escape(m.group(1))}</span><span class="wm-b">{escape(m.group(2))}</span>'
    else:
        main_html = f'<span class="wm-a">{escape(main)}</span>'
    tag = f'<span class="wm-tag">{escape(rest)}</span>' if rest else ""
    return f'<span class="wordmark">{main_html}{tag}</span>'


def _doc_card(x: int, y: int, w: int, h: int) -> str:
    lines = "".join(f'<rect x="{x + 22}" y="{y + 64 + i * 20}" width="{w - 44 - (i % 3) * 38}" height="7" rx="3.5" class="a-line"/>'
                    for i in range(6))
    return (f'<g filter="url(#sh)"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" class="a-white"/></g>'
            f'<rect x="{x}" y="{y}" width="{w}" height="44" rx="14" class="a-brand"/><rect x="{x}" y="{y + 30}" width="{w}" height="14" class="a-brand"/>'
            f'<rect x="{x + 22}" y="{y + 16}" width="90" height="10" rx="5" class="a-white" opacity=".85"/>{lines}'
            f'<path d="M{x + 24} {y + h - 34} q 14 -18 26 0 t 26 0 t 22 -6" fill="none" stroke-width="2.5" class="a-brand-stroke"/>')


HERO = {
    "legal": lambda: (
        '<circle cx="250" cy="190" r="165" class="a-soft"/>'
        '<circle cx="410" cy="70" r="26" class="a-accent" opacity=".35"/><circle cx="70" cy="300" r="14" class="a-brand" opacity=".25"/>'
        + _doc_card(120, 60, 230, 270)
        + '<g filter="url(#sh)"><circle cx="352" cy="282" r="44" class="a-accent"/></g>'
          '<path d="M332 283l13 13 26-27" fill="none" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" class="a-white-stroke"/>'
          '<g filter="url(#sh)"><rect x="40" y="118" width="128" height="62" rx="14" class="a-white"/></g>'
          '<g transform="translate(56 133) scale(1.35)" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" class="a-brand-stroke">'
        + ICON_PATHS["scale"] + '</g><rect x="98" y="138" width="54" height="8" rx="4" class="a-line"/><rect x="98" y="154" width="36" height="8" rx="4" class="a-line"/>'
    ),
    "repair": lambda: (
        '<circle cx="240" cy="190" r="165" class="a-soft"/><circle cx="415" cy="95" r="22" class="a-accent" opacity=".4"/>'
        '<g filter="url(#sh)"><rect x="95" y="80" width="270" height="175" rx="14" class="a-ink"/></g>'
        '<rect x="109" y="94" width="242" height="147" rx="6" class="a-brand"/>'
        '<rect x="129" y="118" width="120" height="10" rx="5" class="a-white" opacity=".8"/><rect x="129" y="138" width="170" height="8" rx="4" class="a-white" opacity=".45"/>'
        '<rect x="129" y="154" width="140" height="8" rx="4" class="a-white" opacity=".45"/>'
        '<path d="M70 265h340l-24 26H94z" class="a-ink" opacity=".9"/>'
        '<g filter="url(#sh)"><circle cx="352" cy="252" r="46" class="a-accent"/></g>'
        '<g transform="translate(326 226) scale(2.2)" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" class="a-white-stroke">'
        + ICON_PATHS["wrench"] + '</g><circle cx="88" cy="120" r="16" class="a-brand" opacity=".25"/>'
    ),
    "courier": lambda: (
        '<circle cx="240" cy="190" r="165" class="a-soft"/>'
        '<path d="M60 300 C 140 230, 220 330, 300 250 S 420 200, 430 120" fill="none" stroke-width="4" stroke-dasharray="2 12" stroke-linecap="round" class="a-brand-stroke"/>'
        '<g filter="url(#sh)"><path d="M150 140l90-40 90 40v110l-90 40-90-40z" class="a-accent"/></g>'
        '<path d="M150 140l90 40 90-40M240 180v110" fill="none" stroke-width="3" class="a-white-stroke" opacity=".8"/>'
        '<path d="M195 120l90 40" stroke-width="10" class="a-white-stroke" opacity=".55"/>'
        '<g filter="url(#sh)"><circle cx="430" cy="118" r="26" class="a-brand"/></g>'
        '<g transform="translate(416 104) scale(1.15)" fill="none" stroke-width="2" class="a-white-stroke">' + ICON_PATHS["pin"] + '</g>'
        '<g filter="url(#sh)"><rect x="40" y="250" width="120" height="58" rx="14" class="a-white"/></g>'
        '<g transform="translate(54 264) scale(1.25)" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" class="a-brand-stroke">'
        + ICON_PATHS["truck"] + '</g><rect x="94" y="270" width="52" height="8" rx="4" class="a-line"/><rect x="94" y="285" width="34" height="8" rx="4" class="a-line"/>'
    ),
    "clinic": lambda: (
        '<circle cx="240" cy="190" r="165" class="a-soft"/>'
        '<g filter="url(#sh)"><rect x="120" y="70" width="240" height="240" rx="20" class="a-white"/></g>'
        '<path d="M150 210h40l18-46 26 86 20-56 14 16h42" fill="none" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" class="a-brand-stroke"/>'
        '<rect x="150" y="100" width="110" height="10" rx="5" class="a-line"/><rect x="150" y="120" width="70" height="10" rx="5" class="a-line"/>'
        '<g filter="url(#sh)"><circle cx="360" cy="290" r="42" class="a-accent"/></g>'
        '<path d="M360 270v40M340 290h40" stroke-width="9" stroke-linecap="round" class="a-white-stroke"/>'
    ),
    "general": lambda: (
        '<circle cx="240" cy="190" r="165" class="a-soft"/>'
        '<g filter="url(#sh)"><rect x="90" y="90" width="230" height="110" rx="22" class="a-white"/></g>'
        '<rect x="116" y="118" width="150" height="10" rx="5" class="a-line"/><rect x="116" y="140" width="178" height="10" rx="5" class="a-line"/>'
        '<rect x="116" y="162" width="110" height="10" rx="5" class="a-line"/>'
        '<g filter="url(#sh)"><rect x="170" y="215" width="220" height="90" rx="22" class="a-brand"/></g>'
        '<rect x="196" y="243" width="140" height="10" rx="5" class="a-white" opacity=".75"/><rect x="196" y="265" width="96" height="10" rx="5" class="a-white" opacity=".5"/>'
        '<g filter="url(#sh)"><circle cx="390" cy="110" r="34" class="a-accent"/></g>'
        '<path d="M375 111l11 11 20-21" fill="none" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" class="a-white-stroke"/>'
    ),
}


def hero_art(kind: str) -> str:
    body = HERO.get(kind, HERO["general"])()
    return ('<svg class="hero-svg" viewBox="0 0 480 380" aria-hidden="true" focusable="false">'
            '<defs><filter id="sh" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="10" '
            'stdDeviation="12" flood-color="#0b1b33" flood-opacity=".16"/></filter></defs>' + body + '</svg>')


def map_art() -> str:
    """A stylised street map with a pin, for the contact page of a business with an address."""
    roads = "".join(f'<path d="{d}" fill="none" stroke-width="{w}" class="a-road"/>' for d, w in (
        ("M0 120 C120 100 220 160 480 120", 14), ("M140 0 C150 120 120 220 160 320", 12), ("M300 0 L340 320", 9),
        ("M0 230 L480 260", 9), ("M380 0 C360 80 420 160 400 320", 6), ("M0 60 L200 40", 6)))
    return ('<svg class="map-svg" viewBox="0 0 480 320" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">'
            '<rect width="480" height="320" class="a-map"/>'
            '<rect x="180" y="150" width="90" height="60" rx="6" class="a-park"/><rect x="20" y="150" width="90" height="55" rx="6" class="a-block"/>'
            '<rect x="360" y="170" width="100" height="70" rx="6" class="a-block"/>' + roads +
            '<g transform="translate(222 92)"><path d="M18 58S0 38 0 20a18 18 0 0 1 36 0c0 18-18 38-18 38z" class="a-brand"/>'
            '<circle cx="18" cy="20" r="7" class="a-white"/></g></svg>')

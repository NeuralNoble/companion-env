"""A business's visual identity, derived deterministically from its id and name: palette, font pairing, layout,
header style, corner radius and logo mark. ``website.theme`` (optional) can pin any of them:
``{palette: "harbour", fonts: "editorial", layout: "band", logo: "shield"}``."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

# name -> (brand, brand_dark, brand_soft, accent, accent_ink, ink, muted, bg, surface, line)
PALETTES: dict[str, tuple[str, ...]] = {
    "harbour": ("#0f3d6e", "#0a2a4d", "#e8f0f9", "#f5b300", "#1b1400", "#16202c", "#5a6878", "#ffffff", "#f5f8fc", "#dfe6ef"),
    "teal": ("#0d7c74", "#095b55", "#e3f4f1", "#ff8a3d", "#2b1300", "#132423", "#566a68", "#ffffff", "#f3f8f7", "#d9e7e5"),
    "maroon": ("#7b1e2e", "#561420", "#f8ecee", "#c9973b", "#241600", "#2a1c1e", "#6b5b5e", "#fffdfa", "#faf5ef", "#eadfd6"),
    "indigo": ("#3b3fc4", "#2a2d94", "#ecedfd", "#16b67f", "#ffffff", "#161a33", "#5d6280", "#ffffff", "#f6f6fd", "#e1e3f3"),
    "forest": ("#1f6b45", "#144b30", "#e7f3ec", "#e8b931", "#1f1600", "#17251d", "#5b6c62", "#ffffff", "#f4f8f5", "#dbe7df"),
    "ember": ("#d4551b", "#a63e10", "#fdf0e8", "#1d3a5f", "#ffffff", "#24170f", "#6e5c51", "#ffffff", "#fcf7f3", "#efe2d8"),
    "royal": ("#1d4fd8", "#163ca6", "#e9effd", "#ff6b4a", "#ffffff", "#111a33", "#56607a", "#ffffff", "#f5f7fd", "#dfe5f3"),
    "plum": ("#6a2c8f", "#4c1d68", "#f3ebf8", "#f2a541", "#2a1600", "#211727", "#665b6d", "#ffffff", "#faf6fc", "#e8dfee"),
    "graphite": ("#1f2933", "#111820", "#eef1f4", "#2bb673", "#ffffff", "#161c22", "#5f6b76", "#ffffff", "#f6f7f9", "#e1e5ea"),
}

# name -> (display stack, body stack, heading weight, letter-spacing for headings)
FONTS: dict[str, tuple[str, str, int, str]] = {
    "modern": ('"Avenir Next", Avenir, "Segoe UI", "Helvetica Neue", Arial, sans-serif',
               '"Avenir Next", Avenir, "Segoe UI", "Helvetica Neue", Arial, sans-serif', 700, "-0.01em"),
    "editorial": ('"Iowan Old Style", "Palatino Linotype", Palatino, "Book Antiqua", Georgia, serif',
                  '"Helvetica Neue", "Segoe UI", Arial, sans-serif', 600, "-0.005em"),
    "geometric": ('Futura, "Century Gothic", "Trebuchet MS", sans-serif',
                  '"Gill Sans", "Gill Sans MT", Calibri, "Segoe UI", sans-serif', 600, "0"),
    "humanist": ('Optima, Candara, "Segoe UI", "Helvetica Neue", sans-serif',
                 '-apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif', 700, "0"),
    "classic": ('Georgia, "Times New Roman", serif', '"Helvetica Neue", Helvetica, Arial, sans-serif', 700, "-0.01em"),
    "rounded": ('ui-rounded, "SF Pro Rounded", "Arial Rounded MT Bold", "Trebuchet MS", sans-serif',
                '-apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif', 700, "-0.01em"),
}

SALT = 154  # chosen so the businesses in the shipped tasks don't share a layout or palette

LAYOUTS = ("split", "band", "editorial", "promo")
LOGOS = ("monogram", "circle", "shield", "spark", "stack")
RADII = {"sharp": ("4px", "8px"), "soft": ("10px", "18px"), "pill": ("999px", "22px")}


def _h(*key) -> int:
    return int(hashlib.sha256("|".join(map(str, key)).encode()).hexdigest()[:12], 16)


@dataclass(frozen=True)
class Theme:
    palette: str
    fonts: str
    layout: str
    header: str  # light | brand | dark
    radius: str  # sharp | soft | pill
    logo: str

    def css_vars(self) -> str:
        brand, dark, soft, accent, accent_ink, ink, muted, bg, surface, line = PALETTES[self.palette]
        display, body, weight, spacing = FONTS[self.fonts]
        r, rl = RADII[self.radius]
        return (f":root{{--brand:{brand};--brand-dark:{dark};--brand-soft:{soft};--accent:{accent};"
                f"--accent-ink:{accent_ink};--ink:{ink};--muted:{muted};--bg:{bg};--surface:{surface};--line:{line};"
                f"--font-display:{display};--font-body:{body};--h-weight:{weight};--h-spacing:{spacing};"
                f"--radius:{r};--radius-lg:{rl}}}")

    @property
    def brand(self) -> str:
        return PALETTES[self.palette][0]


def theme_for(business: dict, kind: str) -> Theme:
    """Deterministic look for a business. Personal sites always get the quiet personal layout."""
    site = business.get("website") or {}
    pinned = site.get("theme") or {}
    key = (SALT, business["id"], business["name"])
    names = list(PALETTES)
    palette = pinned.get("palette") or names[_h("palette", *key) % len(names)]
    fonts = pinned.get("fonts") or list(FONTS)[_h("fonts", *key) % len(FONTS)]
    if kind == "personal":
        layout = "personal"
    else:
        layout = pinned.get("layout") or LAYOUTS[_h("layout", *key) % len(LAYOUTS)]
    header = pinned.get("header") or ("dark" if layout == "band" else
                                       "brand" if layout == "promo" or _h("header", *key) % 3 == 0 else "light")
    shapes = {"split": ("soft", "pill"), "band": ("soft", "pill", "sharp"), "editorial": ("sharp",),
              "promo": ("pill", "soft"), "personal": ("soft",)}[layout]
    radius = pinned.get("radius") or shapes[_h("radius", *key) % len(shapes)]
    logo = pinned.get("logo") or LOGOS[_h("logo", *key) % len(LOGOS)]
    return Theme(palette if palette in PALETTES else names[0], fonts if fonts in FONTS else "modern", layout, header,
                 radius, logo)

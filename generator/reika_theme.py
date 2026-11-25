# SPDX-FileCopyrightText: 2026 ReikaDE contributors
# SPDX-License-Identifier: MIT
"""Generates Reika DE's installed theme files from the design tokens.

Reads tokens/tokens.json and tokens/contrast.toml, validates both, and writes:

  theme/<id>.toml           one toolkit-neutral file per theme, read at run time
                            by the compositor and Reika.UI
  avalonia/ReikaTokens.axaml an Avalonia resource dictionary (Dark/Light theme
                            dictionaries) for design-time previews and tests

Only the Python standard library is used (3.11 or newer).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

FORMAT_VERSION = 1

# CSS generic font families; kept in the TOML lists, left out of Avalonia's.
GENERIC_FAMILIES = {
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui",
    "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded", "math", "emoji",
}

# Avalonia's FontWeight names for the CSS numeric weights.
AVALONIA_WEIGHTS = {
    100: "Thin", 200: "ExtraLight", 300: "Light", 400: "Normal", 500: "Medium",
    600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black",
}


class TokenError(Exception):
    """The token or contrast file is invalid; the message says where."""


# ---------------------------------------------------------------------------
# Values


@dataclass(frozen=True)
class Color:
    r: int
    g: int
    b: int
    a: float = 1.0

    def hex(self) -> str:
        """CSS order: #rrggbb, or #rrggbbaa when translucent."""
        base = f"#{self.r:02x}{self.g:02x}{self.b:02x}"
        return base if self.a >= 1.0 else base + f"{alpha8(self.a):02x}"

    def avalonia(self) -> str:
        """Avalonia order: #AARRGGBB."""
        return f"#{alpha8(self.a):02X}{self.r:02X}{self.g:02X}{self.b:02X}"

    def over(self, backdrop: Color) -> Color:
        """This color composited over an opaque backdrop (8-bit result)."""
        a = self.a

        def mix(fg: int, bg: int) -> int:
            return round(fg * a + bg * (1 - a))

        return Color(mix(self.r, backdrop.r), mix(self.g, backdrop.g), mix(self.b, backdrop.b))


def alpha8(a: float) -> int:
    return round(a * 255)


_HEX = re.compile(r"#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?")
_RGBA = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*([0-9]*\.?[0-9]+)\s*)?\)"
)


def parse_color(text: str) -> Color:
    text = text.strip()
    if m := _HEX.fullmatch(text):
        rgb = m.group(1)
        a = int(m.group(2), 16) / 255 if m.group(2) else 1.0
        return Color(int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16), a)
    if m := _RGBA.fullmatch(text):
        r, g, b = (int(m.group(i)) for i in (1, 2, 3))
        a = float(m.group(4)) if m.group(4) is not None else 1.0
        if max(r, g, b) > 255 or not 0.0 <= a <= 1.0:
            raise TokenError(f"color out of range: {text!r}")
        return Color(r, g, b, a)
    raise TokenError(f"not a color: {text!r}")


def parse_px(text: str) -> int:
    """A length in whole pixels: "12px" or "0"."""
    text = str(text).strip()
    if text == "0":
        return 0
    if m := re.fullmatch(r"(-?\d+)px", text):
        return int(m.group(1))
    raise TokenError(f"not a whole-pixel length: {text!r}")


def parse_em(text: str) -> float:
    if m := re.fullmatch(r"(-?\d*\.?\d+)em", text.strip()):
        return float(m.group(1))
    raise TokenError(f"not an em length: {text!r}")


def split_top_level(text: str, sep: str = ",") -> list[str]:
    """Splits on sep outside parentheses and quotes."""
    parts, depth, quote, start = [], 0, None, 0
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


@dataclass(frozen=True)
class ShadowLayer:
    """One CSS box-shadow layer. blur is the CSS blur radius; sigma = blur / 2."""

    x: int
    y: int
    blur: int
    spread: int
    color: Color
    inset: bool = False

    @property
    def sigma(self) -> float:
        return self.blur / 2


def parse_shadow(text: str, resolve) -> list[ShadowLayer]:
    layers = []
    for layer in split_top_level(text):
        words = split_top_level(layer, " ")
        inset = "inset" in words
        words = [w for w in words if w != "inset"]
        color_words = [w for w in words if not re.fullmatch(r"-?\d+(px)?", w)]
        lengths = [parse_px(w) for w in words if w not in color_words]
        if len(color_words) != 1 or not 2 <= len(lengths) <= 4:
            raise TokenError(f"unsupported box-shadow layer: {layer!r}")
        x, y, blur, spread = (lengths + [0, 0])[:4]
        if blur < 0:
            raise TokenError(f"negative blur in {layer!r}")
        layers.append(ShadowLayer(x, y, blur, spread, resolve(color_words[0]), inset))
    return layers


def parse_families(text: str) -> list[str]:
    return [f.strip().strip("\"'") for f in split_top_level(text)]


# ---------------------------------------------------------------------------
# Token model


@dataclass
class Theme:
    id: str
    name: str
    colors: dict[str, Color]
    shadows: dict[str, list[ShadowLayer]]

    @property
    def dark(self) -> bool:
        return relative_luminance(self.colors["surface-000"]) < 0.18


@dataclass
class TypeStyle:
    name: str
    family: str
    size: int
    line_height: int
    weight: int
    letter_spacing: float


@dataclass
class Tokens:
    version: int
    themes: list[Theme]
    families: dict[str, list[str]]
    type_styles: list[TypeStyle]
    dimensions: dict[str, dict[str, int]]  # group -> name -> px


def _unique_names(tokens: list[dict], group: str) -> None:
    seen = set()
    for t in tokens:
        name = t.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", name):
            raise TokenError(f"{group}: bad token name {name!r}")
        if name in seen:
            raise TokenError(f"{group}: duplicate token {name!r}")
        seen.add(name)


def load_tokens(data: dict) -> Tokens:
    try:
        return _load_tokens(data)
    except (KeyError, TypeError, ValueError) as e:
        raise TokenError(f"malformed tokens.json: {e!r}") from e


def _load_tokens(data: dict) -> Tokens:
    theme_defs = data["color"]["themes"]
    theme_ids = [t["id"] for t in theme_defs]
    if len(set(theme_ids)) != len(theme_ids) or not theme_ids:
        raise TokenError(f"color.themes: IDs must be unique and present: {theme_ids}")

    color_tokens = data["color"]["tokens"]
    _unique_names(color_tokens, "color")
    raw = {t["name"]: t["value"] for t in color_tokens}

    for name, value in raw.items():
        if not isinstance(value, dict) or set(value) != set(theme_ids):
            raise TokenError(f"color {name!r} must have exactly the themes {theme_ids}")

    themes = []
    for tdef in theme_defs:
        tid = tdef["id"]
        resolved: dict[str, Color] = {}

        def resolve(text: str, chain: tuple[str, ...] = (), tid=tid, resolved=resolved) -> Color:
            text = text.strip()
            if m := re.fullmatch(r"\{([a-z0-9-]+)\}", text):
                ref = m.group(1)
                if ref in chain:
                    raise TokenError(f"reference cycle: {' -> '.join(chain + (ref,))}")
                if ref not in raw:
                    raise TokenError(f"unknown color reference {{{ref}}} ({tid})")
                if ref not in resolved:
                    resolved[ref] = resolve(raw[ref][tid], chain + (ref,))
                return resolved[ref]
            return parse_color(text)

        for name in raw:
            if name not in resolved:
                resolved[name] = resolve(raw[name][tid], (name,))
        colors = {name: resolved[name] for name in raw}

        shadows = {}
        shadow_tokens = data.get("shadow", {}).get("tokens", [])
        _unique_names(shadow_tokens, "shadow")
        for t in shadow_tokens:
            value = t["value"]
            if not isinstance(value, dict) or set(value) != set(theme_ids):
                raise TokenError(f"shadow {t['name']!r} must have exactly the themes {theme_ids}")
            shadows[t["name"]] = parse_shadow(value[tid], resolve)

        themes.append(Theme(tid, tdef["name"], colors, shadows))

    families = {k: parse_families(v) for k, v in data["type"]["families"].items()}
    styles = []
    for group in data["type"]["groups"]:
        family = group["family"]
        if family not in families:
            raise TokenError(f"type group {group['name']!r}: unknown family {family!r}")
        _unique_names(group["styles"], f"type group {group['name']}")
        for s in group["styles"]:
            weight = int(s["fontWeight"])
            if weight not in AVALONIA_WEIGHTS:
                raise TokenError(f"type {s['name']!r}: weight {weight} is not a multiple of 100")
            styles.append(TypeStyle(
                s["name"], family, parse_px(s["fontSize"]), parse_px(s["lineHeight"]), weight,
                parse_em(s["letterSpacing"]) if "letterSpacing" in s else 0.0,
            ))
    if len({s.name for s in styles}) != len(styles):
        raise TokenError("type style names must be unique across groups")

    dimensions = {}
    for group in ("spacing", "radius", "size"):
        tokens = data[group]["tokens"]
        _unique_names(tokens, group)
        dimensions[group] = {t["name"]: parse_px(t["value"]) for t in tokens}

    return Tokens(int(data["version"]), themes, families, styles, dimensions)


# ---------------------------------------------------------------------------
# Contrast


def relative_luminance(c: Color) -> float:
    def channel(v: int) -> float:
        u = v / 255
        return u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b)


def contrast_ratio(a: Color, b: Color) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


@dataclass
class ContrastResult:
    theme: str
    fg: str
    bg: str
    backdrop: str | None
    ratio: float
    minimum: float
    kind: str

    @property
    def ok(self) -> bool:
        # Compare at the precision ratios are quoted in, so 4.5 passes 4.5.
        return round(self.ratio, 2) >= self.minimum

    def describe(self) -> str:
        where = f"{self.bg} over {self.backdrop}" if self.backdrop else self.bg
        return (f"{self.theme}: {self.fg} on {where} = {self.ratio:.2f}:1"
                f" ({self.kind}, needs {self.minimum}:1)")


def check_contrast(tokens: Tokens, pairs: list[dict]) -> list[ContrastResult]:
    theme_ids = {t.id for t in tokens.themes}
    results = []
    for i, pair in enumerate(pairs):
        unknown = set(pair) - {"fg", "bg", "min", "kind", "themes", "over"}
        if unknown:
            raise TokenError(f"contrast pair {i + 1}: unknown keys {sorted(unknown)}")
        kind = pair.get("kind", "text")
        if kind not in ("text", "non-text"):
            raise TokenError(f"contrast pair {i + 1}: kind must be text or non-text")
        minimum = float(pair.get("min", 4.5 if kind == "text" else 3.0))
        wanted = pair.get("themes", sorted(theme_ids))
        if not set(wanted) <= theme_ids:
            raise TokenError(f"contrast pair {i + 1}: unknown themes {sorted(set(wanted) - theme_ids)}")
        backdrops = [parse_color(b) for b in pair.get("over", [])]
        for theme in tokens.themes:
            if theme.id not in wanted:
                continue
            for name in [pair["fg"], *pair["bg"]]:
                if name not in theme.colors:
                    raise TokenError(f"contrast pair {i + 1}: unknown color {name!r}")
            fg = theme.colors[pair["fg"]]
            for bg_name in pair["bg"]:
                bg = theme.colors[bg_name]
                if bg.a < 1.0 and not backdrops:
                    raise TokenError(
                        f"contrast pair {i + 1}: {bg_name} is translucent; give `over` backdrops")
                grounds = [(bg.over(b), b.hex()) for b in backdrops] if backdrops else [(bg, None)]
                for ground, backdrop in grounds:
                    shown_fg = fg.over(ground) if fg.a < 1.0 else fg
                    results.append(ContrastResult(
                        theme.id, pair["fg"], bg_name, backdrop,
                        contrast_ratio(shown_fg, ground), minimum, kind))
    return results


# ---------------------------------------------------------------------------
# Output


def toml_string(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON strings are valid TOML basic strings


def toml_number(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else repr(round(v, 4))


def render_theme_toml(tokens: Tokens, theme: Theme) -> str:
    out = [
        "# Reika DE theme. Generated by reika-theme from its design tokens; do not edit.",
        "# Colors are CSS hex (#rrggbb or #rrggbbaa, straight alpha, sRGB).",
        "# Lengths are logical pixels. Shadow blur is the CSS box-shadow blur radius;",
        "# sigma is the Gaussian standard deviation (blur / 2).",
        f"format = {FORMAT_VERSION}",
        f"tokens-version = {tokens.version}",
        f"id = {toml_string(theme.id)}",
        f"name = {toml_string(theme.name)}",
        f"dark = {'true' if theme.dark else 'false'}",
        "",
        "[color]",
    ]
    out += [f"{name} = {toml_string(c.hex())}" for name, c in theme.colors.items()]
    out += ["", "[shadow]"]
    for name, layers in theme.shadows.items():
        out.append(f"{name} = [")
        for l in layers:
            fields = [f"x = {l.x}", f"y = {l.y}", f"blur = {l.blur}", f"spread = {l.spread}",
                      f"sigma = {toml_number(l.sigma)}", f"color = {toml_string(l.color.hex())}"]
            if l.inset:
                fields.append("inset = true")
            out.append("  { " + ", ".join(fields) + " },")
        out.append("]")
    for group, values in tokens.dimensions.items():
        out += ["", f"[{group}]"]
        out += [f"{name} = {px}" for name, px in values.items()]
    out += ["", "[font]"]
    out += [f"{name} = [{', '.join(toml_string(f) for f in fams)}]"
            for name, fams in tokens.families.items()]
    for s in tokens.type_styles:
        out += ["", f"[type.{s.name}]",
                f"family = {toml_string(s.family)}",
                f"size = {s.size}",
                f"line-height = {s.line_height}",
                f"weight = {s.weight}",
                f"letter-spacing = {toml_number(s.letter_spacing)}"]
    return "\n".join(out) + "\n"


def pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in name.split("-"))


def avalonia_blur(sigma: float) -> float:
    """The BoxShadow blur that gives this Gaussian sigma in Avalonia.

    Avalonia's Skia backend converts a box-shadow blur to sigma as
    0.288675 * blur + 0.5 (SkBlurRadiusToSigma), not CSS's blur / 2, so the CSS
    numbers cannot be copied across: 12 would draw sigma 3.96 instead of 6.
    """
    if sigma <= 0:
        return 0.0
    return round(max(0.0, (sigma - 0.5) / 0.288675), 2)


def render_avalonia(tokens: Tokens) -> str:
    variants = {}
    for theme in tokens.themes:
        variant = "Dark" if theme.dark else "Light"
        if variant in variants:
            raise TokenError(f"two {variant} themes ({variants[variant].id}, {theme.id}); "
                             "the Avalonia dictionary maps one theme to each variant")
        variants[variant] = theme

    lines = [
        "<!-- Reika DE design tokens. Generated by reika-theme; do not edit.",
        "     Shadow blurs are converted so Avalonia draws the same Gaussian as the",
        "     CSS values in the theme files (see avalonia_blur in the generator). -->",
        '<ResourceDictionary xmlns="https://github.com/avaloniaui"',
        '                    xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml">',
        "  <ResourceDictionary.ThemeDictionaries>",
    ]
    for variant, theme in variants.items():
        lines.append(f'    <ResourceDictionary x:Key="{variant}">')
        lines.append(f"      <!-- {escape(theme.name)} -->")
        for name, c in theme.colors.items():
            lines.append(f'      <Color x:Key="Reika.Color.{pascal(name)}">{c.avalonia()}</Color>')
        for name, c in theme.colors.items():
            lines.append(f'      <SolidColorBrush x:Key="Reika.Brush.{pascal(name)}" Color="{c.avalonia()}" />')
        for name, layers in theme.shadows.items():
            text = ", ".join(
                ("inset " if l.inset else "")
                + f"{l.x} {l.y} {toml_number(avalonia_blur(l.sigma))} {l.spread} {l.color.avalonia()}"
                for l in layers)
            lines.append(f'      <BoxShadows x:Key="Reika.Shadow.{pascal(name)}">{text}</BoxShadows>')
        lines.append("    </ResourceDictionary>")
    lines.append("  </ResourceDictionary.ThemeDictionaries>")

    for group, values in tokens.dimensions.items():
        prefix = pascal(group)
        for name, px in values.items():
            lines.append(f'  <x:Double x:Key="Reika.{prefix}.{pascal(name)}">{px}</x:Double>')
    for name, fams in tokens.families.items():
        named = [f for f in fams if f.lower() not in GENERIC_FAMILIES]
        lines.append(f'  <FontFamily x:Key="Reika.Font.{pascal(name)}">{escape(", ".join(named))}</FontFamily>')
    for s in tokens.type_styles:
        key = f"Reika.Type.{pascal(s.name)}"
        lines += [
            f'  <x:Double x:Key="{key}.Size">{s.size}</x:Double>',
            f'  <x:Double x:Key="{key}.LineHeight">{s.line_height}</x:Double>',
            f'  <FontWeight x:Key="{key}.Weight">{AVALONIA_WEIGHTS[s.weight]}</FontWeight>',
            # Avalonia's LetterSpacing is in device-independent pixels.
            f'  <x:Double x:Key="{key}.LetterSpacing">{toml_number(s.letter_spacing * s.size)}</x:Double>',
        ]
    lines.append("</ResourceDictionary>")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Entry point


def generate(tokens_path: Path, contrast_path: Path, out_dir: Path, *, verbose: bool = False) -> int:
    try:
        tokens = load_tokens(json.loads(tokens_path.read_text(encoding="utf-8")))
        pairs = tomllib.loads(contrast_path.read_text(encoding="utf-8")).get("pair", [])
        results = check_contrast(tokens, pairs)
    except (TokenError, json.JSONDecodeError, tomllib.TOMLDecodeError) as e:
        print(f"reika-theme: {e}", file=sys.stderr)
        return 2

    failures = [r for r in results if not r.ok]
    for r in results if verbose else failures:
        print(("FAIL " if not r.ok else "ok   ") + r.describe(), file=sys.stderr if not r.ok else sys.stdout)
    if failures:
        print(f"reika-theme: {len(failures)} of {len(results)} contrast pairs fail", file=sys.stderr)
        return 1

    try:
        avalonia = render_avalonia(tokens)
    except TokenError as e:
        print(f"reika-theme: {e}", file=sys.stderr)
        return 2
    (out_dir / "theme").mkdir(parents=True, exist_ok=True)
    (out_dir / "avalonia").mkdir(parents=True, exist_ok=True)
    for theme in tokens.themes:
        (out_dir / "theme" / f"{theme.id}.toml").write_text(render_theme_toml(tokens, theme), encoding="utf-8")
    (out_dir / "avalonia" / "ReikaTokens.axaml").write_text(avalonia, encoding="utf-8")
    print(f"reika-theme: {len(tokens.themes)} themes, {len(results)} contrast pairs ok -> {out_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tokens", type=Path, default=Path("tokens/tokens.json"))
    parser.add_argument("--contrast", type=Path, default=Path("tokens/contrast.toml"))
    parser.add_argument("--out", type=Path, default=Path("build"))
    parser.add_argument("-v", "--verbose", action="store_true", help="print every contrast pair")
    args = parser.parse_args(argv)
    return generate(args.tokens, args.contrast, args.out, verbose=args.verbose)


if __name__ == "__main__":
    sys.exit(main())

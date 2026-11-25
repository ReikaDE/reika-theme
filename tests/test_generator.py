# SPDX-FileCopyrightText: 2026 ReikaDE contributors
# SPDX-License-Identifier: MIT

import copy
import io
import json
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "generator"))

import reika_theme as rt  # noqa: E402

TOKENS = json.loads((ROOT / "tokens" / "tokens.json").read_text(encoding="utf-8"))
PAIRS = tomllib.loads((ROOT / "tokens" / "contrast.toml").read_text(encoding="utf-8"))["pair"]


def color_token(data, name):
    return next(t for t in data["color"]["tokens"] if t["name"] == name)


class ParsingTests(unittest.TestCase):
    def test_colors(self):
        self.assertEqual(rt.parse_color("#00e5ff"), rt.Color(0, 229, 255))
        self.assertEqual(rt.parse_color("rgba(0, 229, 255, 0.14)").hex(), "#00e5ff24")
        self.assertEqual(rt.parse_color("rgb(1,2,3)").hex(), "#010203")
        self.assertEqual(rt.parse_color("#00e5ff80").avalonia(), "#8000E5FF")
        for bad in ("cyan", "#12345", "rgba(300, 0, 0, 1)", "rgba(0, 0, 0, 2)"):
            with self.assertRaises(rt.TokenError, msg=bad):
                rt.parse_color(bad)

    def test_shadow_layers(self):
        layers = rt.parse_shadow("0 0 0 1px #00e5ff, 0 0 12px rgba(0, 229, 255, 0.45)", rt.parse_color)
        self.assertEqual([(l.x, l.y, l.blur, l.spread) for l in layers], [(0, 0, 0, 1), (0, 0, 12, 0)])
        self.assertEqual(layers[1].sigma, 6)
        self.assertEqual(layers[1].color.hex(), "#00e5ff73")
        inset = rt.parse_shadow("inset 0 2px 4px #000000", rt.parse_color)[0]
        self.assertTrue(inset.inset)
        with self.assertRaises(rt.TokenError):
            rt.parse_shadow("0 0 12px", rt.parse_color)

    def test_families_and_lengths(self):
        self.assertEqual(rt.parse_families('"IBM Plex Mono", "IBM Plex Sans JP", ui-monospace, monospace'),
                         ["IBM Plex Mono", "IBM Plex Sans JP", "ui-monospace", "monospace"])
        self.assertEqual(rt.parse_px("44px"), 44)
        self.assertEqual(rt.parse_px("0"), 0)
        self.assertEqual(rt.parse_em("-0.02em"), -0.02)
        with self.assertRaises(rt.TokenError):
            rt.parse_px("1.5px")

    def test_avalonia_blur_matches_css_sigma(self):
        # Avalonia: sigma = 0.288675 * blur + 0.5; CSS: sigma = blur / 2.
        for css_blur in (10, 12, 56):
            blur = rt.avalonia_blur(css_blur / 2)
            self.assertAlmostEqual(0.288675 * blur + 0.5, css_blur / 2, places=2)
        self.assertEqual(rt.avalonia_blur(0), 0)


class TokenTests(unittest.TestCase):
    def test_design_tokens_load(self):
        tokens = rt.load_tokens(TOKENS)
        self.assertEqual([t.id for t in tokens.themes], ["night", "smog"])
        night, smog = tokens.themes
        self.assertTrue(night.dark)
        self.assertFalse(smog.dark)
        self.assertEqual(night.colors["on-neon"], night.colors["surface-000"])  # {surface-000}
        self.assertEqual(tokens.dimensions["size"]["panel-thickness"], 44)

    def test_missing_theme_value_fails(self):
        data = copy.deepcopy(TOKENS)
        del color_token(data, "cyan")["value"]["smog"]
        with self.assertRaisesRegex(rt.TokenError, "cyan"):
            rt.load_tokens(data)

    def test_unknown_reference_fails(self):
        data = copy.deepcopy(TOKENS)
        color_token(data, "on-neon")["value"]["night"] = "{surface-999}"
        with self.assertRaisesRegex(rt.TokenError, "surface-999"):
            rt.load_tokens(data)

    def test_reference_cycle_fails(self):
        data = copy.deepcopy(TOKENS)
        color_token(data, "ink")["value"]["night"] = "{ink-muted}"
        color_token(data, "ink-muted")["value"]["night"] = "{ink}"
        with self.assertRaisesRegex(rt.TokenError, "cycle"):
            rt.load_tokens(data)

    def test_duplicate_name_fails(self):
        data = copy.deepcopy(TOKENS)
        data["color"]["tokens"].append(copy.deepcopy(color_token(data, "ink")))
        with self.assertRaisesRegex(rt.TokenError, "duplicate"):
            rt.load_tokens(data)


class ContrastTests(unittest.TestCase):
    def test_ratio_reference_values(self):
        white, black = rt.Color(255, 255, 255), rt.Color(0, 0, 0)
        self.assertAlmostEqual(rt.contrast_ratio(white, black), 21.0)
        self.assertAlmostEqual(rt.contrast_ratio(rt.Color(0x76, 0x76, 0x76), white), 4.54, places=2)

    def test_design_tokens_pass(self):
        results = rt.check_contrast(rt.load_tokens(TOKENS), PAIRS)
        self.assertGreater(len(results), 50)
        self.assertEqual([r.describe() for r in results if not r.ok], [])

    def test_weakened_color_fails(self):
        data = copy.deepcopy(TOKENS)
        color_token(data, "ink-muted")["value"]["night"] = "#4a5070"
        failures = [r for r in rt.check_contrast(rt.load_tokens(data), PAIRS) if not r.ok]
        self.assertTrue(failures)
        self.assertTrue(all(r.fg == "ink-muted" and r.theme == "night" for r in failures))

    def test_translucent_ground_needs_backdrops(self):
        with self.assertRaisesRegex(rt.TokenError, "translucent"):
            rt.check_contrast(rt.load_tokens(TOKENS), [{"fg": "ink", "bg": ["plate"]}])

    def test_unknown_key_fails(self):
        with self.assertRaisesRegex(rt.TokenError, "unknown keys"):
            rt.check_contrast(rt.load_tokens(TOKENS), [{"fg": "ink", "bg": ["surface-000"], "minimum": 4}])


class OutputTests(unittest.TestCase):
    def test_generate_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            with redirect_stdout(io.StringIO()):
                code = rt.generate(ROOT / "tokens" / "tokens.json", ROOT / "tokens" / "contrast.toml", out)
            self.assertEqual(code, 0)
            night = tomllib.loads((out / "theme" / "night.toml").read_text(encoding="utf-8"))
            self.assertEqual(night["format"], rt.FORMAT_VERSION)
            self.assertTrue(night["dark"])
            self.assertEqual(night["color"]["cyan-haze"], "#00e5ff24")
            self.assertEqual(night["shadow"]["elevation"][0],
                             {"x": 0, "y": 18, "blur": 56, "spread": 0, "sigma": 28, "color": "#00000099"})
            self.assertEqual(night["type"]["lock-clock"]["letter-spacing"], -0.02)
            self.assertEqual(night["font"]["ui"][:2], ["Chakra Petch", "Noto Sans JP"])
            smog = tomllib.loads((out / "theme" / "smog.toml").read_text(encoding="utf-8"))
            self.assertEqual(set(smog["color"]), set(night["color"]))
            axaml = (out / "avalonia" / "ReikaTokens.axaml").read_text(encoding="utf-8")
            import xml.etree.ElementTree as ET
            ET.fromstring(axaml)  # well-formed
            self.assertIn('x:Key="Dark"', axaml)
            self.assertIn('x:Key="Light"', axaml)

    def test_contrast_failure_writes_nothing(self):
        data = copy.deepcopy(TOKENS)
        color_token(data, "cyan")["value"]["smog"] = "#7fd0dc"
        with tempfile.TemporaryDirectory() as tmp:
            tokens_path = Path(tmp) / "tokens.json"
            tokens_path.write_text(json.dumps(data), encoding="utf-8")
            out = Path(tmp) / "out"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                code = rt.generate(tokens_path, ROOT / "tokens" / "contrast.toml", out)
            self.assertEqual(code, 1)
            self.assertIn("smog: cyan on surface-200", err.getvalue())
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()

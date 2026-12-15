#!/usr/bin/env python3
"""Guardrails for the Editorial Dark @layer CSS Design System (anti-bloat & anti-rot)."""

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parents[2]


class CssDesignSystemGuardTests(unittest.TestCase):
    def setUp(self):
        self.css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        self.html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        self.js = (REPO / 'story_client.js').read_text(encoding='utf-8')

    def test_single_source_layer_architecture_and_braces(self):
        self.assertIn(
            '@layer tokens, base, layout, hud, stage, controls, sheets, themes;',
            self.css,
            'Missing canonical @layer order declaration',
        )
        layers = re.findall(r'^@layer ([a-z]+) \{', self.css, flags=re.M)
        self.assertEqual(
            layers,
            ['tokens', 'base', 'layout', 'hud', 'stage', 'controls', 'sheets', 'themes'],
            f'Each canonical @layer must appear exactly once in order, got: {layers}',
        )
        self.assertEqual(self.css.count('{'), self.css.count('}'), 'Unbalanced CSS braces')

    def test_bloat_and_important_budgets(self):
        line_count = len(self.css.splitlines())
        self.assertLess(
            line_count,
            7500,
            f'story_client.css grew past 7,500-line budget ({line_count} lines) — consolidate into @layer instead of appending patches',
        )
        important_count = self.css.count('!important')
        self.assertLessEqual(
            important_count,
            20,
            f'Too many !important overrides ({important_count} > 20) — use @layer cascade instead',
        )

    def test_zero_chinese_faux_italic_and_low_hardcoded_hex(self):
        self.assertEqual(
            len(re.findall(r'\bitalic\b', self.css)),
            0,
            'Chinese prose/notes must not use faux italic (distorts Android CJK glyphs)',
        )
        tok_end = self.css.find('@layer base')
        self.assertGreater(tok_end, 0)
        outside_tokens = self.css[tok_end:]
        hex_outside = re.findall(r'#[0-9a-fA-F]{6}\b', outside_tokens)
        self.assertLessEqual(
            len(hex_outside),
            20,
            f'Too many hardcoded #hex colors outside @layer tokens ({len(hex_outside)}): {hex_outside[:10]}',
        )

    def test_core_components_not_repeatedly_redefined(self):
        clean = re.sub(r'/\*.*?\*/', '', self.css, flags=re.S)
        for sel in (
            '.topbar',
            '.scene-atmosphere-pills',
            '.stream-aura-ribbon',
            '.disco-check-banner',
            '.game-settlement',
            '.story-option',
            '.game-dock',
        ):
            # Count exact standalone rule headers outside @media/@layer themes
            hits = re.findall(rf'(?m)^  {re.escape(sel)} \{{', clean)
            self.assertLessEqual(
                len(hits),
                1,
                f'Core component {sel} defined {len(hits)} times at layer top-level (must stay single-source)',
            )

    def test_editorial_dark_default_theme_and_zero_lightning_emoji(self):
        self.assertIn('data-theme="noir"', self.html)
        self.assertNotIn('⚡', self.html)
        self.assertNotIn('⚡', self.js)
        self.assertTrue((REPO / 'DESIGN.md').is_file(), 'DESIGN.md design system spec missing')

    def test_composer_decision_deck_is_independently_scrollable(self):
        self.assertRegex(self.css, r'#composer\s*\{[^}]*display:\s*flex[^}]*max-height:')
        self.assertRegex(self.css, r'\.composer-inner\s*\{[^}]*min-height:\s*0[^}]*overflow-y:\s*auto')


if __name__ == '__main__':
    unittest.main()

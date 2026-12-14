#!/usr/bin/env python3
"""Automated regression & contract tests for Mobile Galgame Fluid UI (Wave 1-3)."""

from pathlib import Path
import subprocess
import unittest

REPO = Path(__file__).resolve().parents[2]


class GalgameMobileFluidUITests(unittest.TestCase):
    def setUp(self):
        self.html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        self.css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        self.js = (REPO / 'story_client.js').read_text(encoding='utf-8')

    def test_js_syntax_and_css_braces(self):
        proc = subprocess.run(
            ['node', '--check', str(REPO / 'story_client.js')],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, f'story_client.js syntax error:\n{proc.stderr}')

        # Verify CSS braces stay balanced (ignoring comments/strings)
        depth = 0
        in_comment = False
        i = 0
        s = self.css
        n = len(s)
        while i < n:
            if in_comment:
                if s[i:i + 2] == '*/':
                    in_comment = False
                    i += 2
                    continue
                i += 1
                continue
            if s[i:i + 2] == '/*':
                in_comment = True
                i += 2
                continue
            ch = s[i]
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                self.assertGreaterEqual(depth, 0, f'Unexpected closing brace around char {i}')
            i += 1
        self.assertEqual(depth, 0, f'Unbalanced CSS braces, final depth={depth}')

    def test_html_dual_layer_camera_and_default_data_attrs(self):
        for marker in (
            'data-text-reveal="soft"',
            'data-gal-telemetry="compact"',
            'data-stage-motion="on"',
            'id="galgameHeroAura"',
            'id="galgameVisualCam"',
            'id="galgameHeroImgPrev"',
            'id="galgameHeroImg"',
            'id="galgameBpmPill"',
            'role="button"',
        ):
            self.assertIn(marker, self.html, f'Missing HTML marker: {marker}')

    def test_css_wave1_wave2_wave3_markers(self):
        for marker in (
            '13. Mobile Galgame Fluid Stage, Cinema Subtitles & Unified Velvet Theme',
            '@keyframes sheet-down',
            '.sheet-dialog.is-closing',
            '.sheet-dialog.is-dragging',
            '@keyframes choice-stagger-in',
            '#choices.has-armed .story-option:not(.is-armed)',
            '@keyframes gal-hero-breathe',
            '.galgame-hero-aura',
            '.galgame-visual-cam',
            '#galgameHeroImgPrev.is-prev-slot.is-holding',
            '#galgameHeroImgPrev.is-prev-slot.is-leaving',
            'html[data-stage-mode="galgame"][data-gal-telemetry="compact"]',
            'html[data-stage-mode="galgame"] #messages > .gal-ghost-exit',
            'html[data-stage-mode="galgame"] #messages > .msg.is-gal-current.is-typewriting > .text::after',
            'html[data-theme="neon"] .sheet-dialog',
            'html[data-theme="neon"] .stage-curtain-card',
            'html[data-theme="neon"] .game-dock',
            'html[data-theme="neon"] .story-option.is-armed',
            'html[data-stage-motion="off"] #galgameHeroImg',
        ):
            self.assertIn(marker, self.css, f'Missing CSS marker: {marker}')

    def test_js_fluid_ui_contracts_and_prefs(self):
        for marker in (
            "textReveal: 'soft'",
            "galTelemetry: 'compact'",
            "stageMotion: 'on'",
            'document.documentElement.dataset.textReveal',
            'document.documentElement.dataset.galTelemetry',
            'document.documentElement.dataset.stageMotion',
            'function animateNumberText(',
            'function collectRevealTextNodes(',
            'function isGalTypewriting(',
            'function finishGalTypewriter(',
            'function startGalTypewriter(',
            'function spawnGalGhostExit(',
            'function closeSheetDialog(',
            'function bindSheetSwipeDismiss(',
            "document.body.classList.toggle('is-hero-speaking'",
            "b.style.setProperty('--opt-idx'",
            'if (isGalTypewriting())',
            '文字浮现',
            '状态微标',
            '立绘呼吸',
        ):
            self.assertIn(marker, self.js, f'Missing JS marker: {marker}')

    def test_rich_html_safe_typewriter_and_number_tween_in_node_sandbox(self):
        probe = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const src = fs.readFileSync(process.argv[1], 'utf8');

const start = src.indexOf('  function animateNumberText(');
const end = src.indexOf('  function applyGalgameFocalState(');
assert.ok(start > 0 && end > start, 'Fluid helper bounds not found');

const frames = [];
let nowMs = 1000;
const sandbox = {
  prefs: { textReveal: 'soft', stageMotion: 'on' },
  reducedMotion: () => false,
  isGalgameMobileActive: () => true,
  syncGalMessagesScrollState: () => {},
  node: (tag, cls, txt) => ({ tag, className: cls, textContent: txt || '', setAttribute() {}, remove() {} }),
  numTweenRafs: new WeakMap(),
  galTwRaf: 0,
  galTwState: null,
  window: { innerWidth: 390 },
  performance: { now: () => nowMs },
  requestAnimationFrame: (fn) => { frames.push(fn); return frames.length; },
  cancelAnimationFrame: () => {},
  setTimeout: () => 1,
  Math, Number, String, parseInt, Boolean, RegExp,
};

vm.runInNewContext(
  src.slice(start, end) +
  '\nthis.api = { animateNumberText, collectRevealTextNodes, isGalTypewriting, finishGalTypewriter, startGalTypewriter };',
  sandbox
);

// Build mock rich message DOM with .subtext-ruby (.subtext-surface + .subtext-rt) & .lore-gloss
const mkText = (v) => ({ nodeType: 3, nodeValue: v });
const mkEl = (classes, kids) => ({
  nodeType: 1,
  classList: {
    _s: new Set(classes),
    contains(c) { return this._s.has(c); },
    add(c) { this._s.add(c); },
    remove(c) { this._s.delete(c); },
  },
  childNodes: kids || [],
  querySelector(sel) {
    if (sel === '.text') return this._textEl || null;
    return null;
  },
});

const t1 = mkText('她压低嗓音，');
const tSurface = mkText('没关系');
const tSubtextHidden = mkText('其实很在意');
const tGloss = mkText('徐家主宅');
const tTail = mkText('。');

const subRuby = mkEl(['subtext-ruby'], [
  mkEl(['subtext-surface'], [tSurface]),
  mkEl(['subtext-rt'], [tSubtextHidden]),
]);
const glossEl = mkEl(['lore-gloss'], [tGloss]);
const textDiv = mkEl(['text'], [t1, subRuby, glossEl, tTail]);
const msgEl = mkEl(['msg', 'dialogue', 'is-gal-current'], [textDiv]);
msgEl._textEl = textDiv;

// 1. Start typewriter: visible nodes emptied, hidden .subtext-rt untouched
const started = sandbox.api.startGalTypewriter(msgEl);
assert.strictEqual(started, true, 'Typewriter should start in mobile Galgame mode');
assert.strictEqual(sandbox.api.isGalTypewriting(), true);
assert.strictEqual(msgEl.classList.contains('is-typewriting'), true);
assert.strictEqual(t1.nodeValue, '', 'Visible text should start empty');
assert.strictEqual(tSurface.nodeValue, '', 'Subtext surface should start empty');
assert.strictEqual(tGloss.nodeValue, '', 'Lore gloss should start empty');
assert.strictEqual(tSubtextHidden.nodeValue, '其实很在意', 'Hidden subtext-rt must stay intact');

// 2. Step a couple frames -> partial progressive reveal
nowMs += 60;
frames.shift()(nowMs);
assert.ok(t1.nodeValue.length >= 2 && t1.nodeValue.length < '她压低嗓音，'.length, 'Expected partial reveal: ' + t1.nodeValue);
assert.strictEqual(tSubtextHidden.nodeValue, '其实很在意');

// 3. First-tap instant finish -> restores every single text node losslessly
const finished = sandbox.api.finishGalTypewriter();
assert.strictEqual(finished, true);
assert.strictEqual(sandbox.api.isGalTypewriting(), false);
assert.strictEqual(msgEl.classList.contains('is-typewriting'), false);
assert.strictEqual(t1.nodeValue, '她压低嗓音，');
assert.strictEqual(tSurface.nodeValue, '没关系');
assert.strictEqual(tGloss.nodeValue, '徐家主宅');
assert.strictEqual(tTail.nodeValue, '。');
assert.strictEqual(tSubtextHidden.nodeValue, '其实很在意');

// 4. Number tween smoothly interpolates and lands cleanly on target
const bpmEl = { textContent: '76' };
sandbox.api.animateNumberText(bpmEl, 112);
assert.ok(frames.length > 0, 'Expected rAF scheduled for number tween');
nowMs += 150;
frames.pop()(nowMs);
const mid = parseInt(bpmEl.textContent, 10);
assert.ok(mid > 76 && mid < 112, 'Expected intermediate tween value, got ' + mid);
nowMs += 500;
frames.pop()(nowMs);
assert.strictEqual(bpmEl.textContent, '112');

console.log('FLUID_UI_SANDBOX_OK');
"""
        proc = subprocess.run(
            ['node', '-e', probe, str(REPO / 'story_client.js')],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, f'Node sandbox test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}')
        self.assertIn('FLUID_UI_SANDBOX_OK', proc.stdout)

    def test_refactored_topbar_ribbon_and_immersive_aura_contracts(self):
        for marker in (
            'id="stageSubheadStack"',
            'id="streamAuraRibbon"',
        ):
            self.assertIn(marker, self.html, f'Missing refactored top/aura HTML marker: {marker}')

        for marker in (
            '15. Refactored Top HUD, Matte Theatre Ribbon, Immersive Aura Traces & Plate',
            '.hud-gaze-pill.is-avatar-orb',
            '.scene-ribbon-env',
            '.scene-ribbon-actions',
            '.stream-aura-ribbon',
            '.stream-aura-chip',
            '#galgameBuffPopover:not([hidden])',
            '.cinema-plate-tag.is-char-tag',
        ):
            self.assertIn(marker, self.css, f'Missing refactored top/aura CSS marker: {marker}')

        # Ensure shared buff popover is no longer blocked in stream or wide viewports
        self.assertNotIn('html:not([data-stage-mode="galgame"]) #galgameBuffPopover', self.css)

        for marker in (
            'function stripAuraSymbols(',
            'function formatAuraDuration(',
            'function renderStreamAuraRibbon(',
            'is-avatar-orb',
            '此刻态息 · 场间余韵',
            '炽热焦点',
            '此刻暗涌',
            '长留气韵',
        ):
            self.assertIn(marker, self.js, f'Missing refactored top/aura JS marker: {marker}')

    def test_android_performance_and_display_guardrails(self):
        import re

        # 1. No specificity inversion pinning #galgameBuffPopover to z-index: 9 beneath .topbar (z-index: 12)
        self.assertNotIn(
            'html[data-stage-mode="galgame"] body:not(.mode-empty) #galgameBuffPopover:not([hidden])',
            self.css,
            'Legacy high-specificity #galgameBuffPopover rule must not shadow z-index: 28',
        )
        self.assertIn('#galgameBuffPopover:not([hidden]) {\n  position: fixed;\n  left: 12px;\n  z-index: 28;', self.css)

        # 2. Zero ungated :hover rules outside @media (hover: hover) (prevents Android sticky hover)
        in_hover_media = False
        brace_depth = 0
        media_depth = 0
        ungated = []
        for idx, line in enumerate(self.css.splitlines(), 1):
            if re.search(r'@media[^{]*hover\s*:\s*hover', line, re.I):
                in_hover_media = True
                media_depth = brace_depth
            if ':hover' in line and not line.strip().startswith('/*') and '@media' not in line:
                if not in_hover_media:
                    ungated.append((idx, line.strip()))
            brace_depth += line.count('{') - line.count('}')
            if in_hover_media and brace_depth <= media_depth:
                in_hover_media = False
        self.assertEqual(ungated, [], f'Found ungated :hover rules: {ungated}')

        # 3. Mobile viewport & GPU blur / blend guardrails
        self.assertNotRegex(self.css, r'\b100vh\b', 'Use 100dvh instead of 100vh for mobile sheets')
        self.assertNotIn('mix-blend-mode: overlay', self.css)
        self.assertNotIn('mix-blend-mode: multiply', self.css)
        self.assertIn('html[data-stage-mode="galgame"] body:not(.mode-empty):not(.kb-open) .ambient-stage', self.css)
        self.assertIn('html[data-stage-mode="galgame"] body.is-galgame-gaze .galgame-hero-bg', self.css)
        self.assertIn('.ambient-rain.is-raining .ambient-rain-drop', self.css)
        self.assertIn('html[data-stage-motion="off"] .ambient-stage *', self.css)

        # 4. JS main-thread batching, :root var dedup, and mobile hidden-sidebar short-circuit
        for marker in (
            'function setRootCssVar(',
            'function scheduleSizing(',
            'function scheduleViewport(',
            'if (isMobileViewport()) return;',
            'box.dataset.focusSig',
            'el.dataset.optSig',
            'box.dataset.chipSig',
        ):
            self.assertIn(marker, self.js, f'Missing Android perf JS guardrail: {marker}')

        # 5. Long-session leak guardrails (sliding-window history cap, AudioContext suspend & convolver bypass, observer cleanup)
        for marker in (
            'const LIVE_HISTORY_WINDOW = 14;',
            'const MAX_HISTORY_TURNS = 40;',
            'const maxCacheSize = 24;',
            'function unobservePlateElement(',
            'function suspendInnerVoiceAudioFx(',
            'fx.lp.disconnect(fx.convolver)',
            'scheduleIdleSuspend();',
            'uiSound.suspend();',
            'const wantStreamPlates = Boolean(prefs.cinemaPlates && !galMobNow);',
        ):
            self.assertIn(marker, self.js, f'Missing long-session leak guardrail: {marker}')
        self.assertNotIn('history.flatMap(t => t.messages)', self.js)


if __name__ == '__main__':
    unittest.main()

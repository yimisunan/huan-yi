#!/usr/bin/env python3
"""背景音槽位契约测试：后端递归扫描 + 前端选槽/变体/提示音逻辑（node 抽取函数源码在桩环境下运行）。"""

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

HARNESS = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
function grab(startRe) {
  const m = startRe.exec(src);
  if (!m) throw new Error('missing ' + startRe);
  let i = src.indexOf('{', m.index + m[0].length - 1);
  let depth = 0;
  for (let j = i; j < src.length; j++) {
    if (src[j] === '{') depth++;
    else if (src[j] === '}' && --depth === 0) return src.slice(m.index, j + 1);
  }
  throw new Error('unbalanced ' + startRe);
}
const catalog = /const AMBIENT_CATALOG = \{[\s\S]*?\n  \};\n/.exec(src)[0];
const loopSlots = /const AMBIENT_LOOP_SLOTS = .*;\n/.exec(src)[0];
const allSlots = /const AMBIENT_ALL_SLOTS = .*;\n/.exec(src)[0];
const heroine = /const AMBIENT_HEROINE_THEME = .*;\n/.exec(src)[0];
const fns = [
  /function ambientSlotOf\(key\) \{/, /function ambientVariantKeys\(slot\) \{/, /function peakVigilance\(w\) \{/,
  /function timeOfDay\(timeStr\) \{/, /function chooseAmbientSlot\(w = snapshot\?\.world\) \{/,
  /function resolveAmbientVariant\(slot\) \{/, /function chooseAmbientTrackKey\(w = snapshot\?\.world\) \{/,
].map(grab).join('\n');
const body = `
const PEOPLE = ['沈知韫', '苏婉青', '徐念薇'];
let audioAssets = { ambient: {} };
let snapshot = null;
let ambientSlotPick = { slot: '', key: '' };
const ambientLastVariant = Object.create(null);
let bodyEmpty = false;
const document = { body: { classList: { contains: c => c === 'mode-empty' && bodyEmpty } } };
function deriveAtmosphereMood(w) { return w?.mood || 'calm'; }
function deriveHeroineMindCues(w, name) { return { afterglow: Boolean(w?.afterglow?.[name]) }; }
function parsePanels(p) { return p || {}; }
function getActiveStageContext(w) { return { location: w?.location || '' }; }
${catalog}${loopSlots}${allSlots}${heroine}${fns}
return { set: (a, e) => { audioAssets = { ambient: a }; bodyEmpty = !!e; ambientSlotPick = { slot: '', key: '' }; },
  slot: w => chooseAmbientSlot(w), track: w => chooseAmbientTrackKey(w), slotOf: ambientSlotOf, catalog: AMBIENT_CATALOG };
`;
const api = new Function(body)();
const out = {};
const all = Object.fromEntries(api.catalog.scene.slots.concat(api.catalog.mood.slots, api.catalog.theme.slots, api.catalog.stinger.slots).map(k => [k, '/' + k + '.mp3']));
const w = (o) => Object.assign({ mood: 'calm', cast: [], location: '徐家主宅', progression: { runtime: { clock: { time: '12:00' } } } }, o);
api.set(all, false);
out.office = api.slot(w({ location: '公司' }));
out.studio = api.slot(w({ location: '工作室' }));
out.campus = api.slot(w({ location: '大学' }));
out.penthouseNight = api.slot(w({ location: '市中心顶层公寓', progression: { runtime: { clock: { time: '22:00' } } } }));
out.penthouseDay = api.slot(w({ location: '市中心顶层公寓' }));
out.dawn = api.slot(w({ progression: { runtime: { clock: { time: '07:00' } } } }));
out.night = api.slot(w({ progression: { runtime: { clock: { time: '23:00' } } } }));
out.themeShen = api.slot(w({ cast: ['沈知韫'] }));
out.themeSu = api.slot(w({ cast: ['苏婉青'] }));
out.twoHeroines = api.slot(w({ cast: ['沈知韫', '徐念薇'] }));
out.stealth = api.slot(w({ mood: 'vigilance', vigilance: { targets: [{ vigilance: 60 }] } }));
out.peak = api.slot(w({ mood: 'vigilance', vigilance: { targets: [{ vigilance: 85 }] } }));
out.warm = api.slot(w({ mood: 'intimate', cast: ['沈知韫'], intimate: { scene_active: true }, afterglow: { '沈知韫': true }, panels: { '沈知韫': { stats: { '体力': { num: 60 } } } } }));
out.afterglow = api.slot(w({ mood: 'intimate', cast: ['沈知韫'], intimate: { scene_active: false }, afterglow: { '沈知韫': true }, panels: { '沈知韫': { stats: { '体力': { num: 60 } } } } }));
out.exhausted = api.slot(w({ mood: 'intimate', cast: ['沈知韫'], intimate: { scene_active: true }, panels: { '沈知韫': { stats: { '体力': { num: 10 } } } } }));
api.set(all, true);
out.title = api.slot(w({}));
api.set({ calm_home: '/c.mp3', stinger_alert: '/s.mp3', title_theme: '/t.mp3' }, false);
out.noStrayFallback = api.slot(w({ location: '公司' }));
api.set({ stinger_alert: '/s.mp3', title_theme: '/t.mp3' }, false);
out.onlyNonBeds = api.slot(w({}));
api.set({ calm_home: '/a.mp3', calm_home1: '/b.mp3', calm_home_02: '/c.mp3' }, false);
const seen = new Set();
let first = api.track(w({}));
out.variantStable = [1, 2, 3, 4, 5].every(() => api.track(w({})) === first);
out.variantSlotOf = ['calm_home', 'calm_home1', 'calm_home_02', 'rain_night-3'].map(api.slotOf);
console.log(JSON.stringify(out));
"""


class AmbientBgmCatalogTests(unittest.TestCase):
    def test_backend_scans_subfolders_and_skips_hidden_and_underscore_dirs(self):
        spec = importlib.util.spec_from_file_location('voice_runtime_for_ambient_test', REPO / '语音运行.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tmp = Path(tempfile.mkdtemp())
        try:
            amb = tmp / 'txt文件' / 'audio' / 'ambient'
            for rel in ('scene/calm_home.mp3', 'mood/intimate_warm.ogg', 'stinger/stinger_alert.mp3',
                        '_unused/old.mp3', '.hidden/x.mp3', 'scene/.dot.mp3', 'scene/notes.txt', 'top.mp3'):
                f = amb / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b'x')
            ambient = mod.scan_audio_assets(tmp)['ambient']
            self.assertEqual(set(ambient), {'calm_home', 'intimate_warm', 'stinger_alert', 'top'})
            self.assertTrue(ambient['calm_home'].startswith('/txt文件/audio/ambient/scene/calm_home.mp3'))
            self.assertTrue(ambient['intimate_warm'].startswith('/txt文件/audio/ambient/mood/intimate_warm.ogg'))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_frontend_slot_selection_variants_and_fallbacks(self):
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / 'harness.js'
            script.write_text(HARNESS, encoding='utf-8')
            proc = subprocess.run(['node', str(script), str(REPO / 'story_client.js')],
                                  capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(out['office'], 'office_pressure')
        self.assertEqual(out['studio'], 'studio_turpentine')
        self.assertEqual(out['campus'], 'campus_day')
        self.assertEqual(out['penthouseNight'], 'penthouse_night')
        self.assertEqual(out['penthouseDay'], 'calm_home')
        self.assertEqual(out['dawn'], 'dawn_soft')
        self.assertEqual(out['night'], 'rain_night')
        self.assertEqual(out['themeShen'], 'theme_shen')
        self.assertEqual(out['themeSu'], 'theme_su')
        self.assertEqual(out['twoHeroines'], 'calm_home')
        self.assertEqual(out['stealth'], 'tension_stealth')
        self.assertEqual(out['peak'], 'tension_peak')
        self.assertEqual(out['warm'], 'intimate_warm')
        self.assertEqual(out['afterglow'], 'aftermath_quiet')
        self.assertEqual(out['exhausted'], 'aftermath_quiet')
        self.assertEqual(out['title'], 'title_theme')
        self.assertEqual(out['noStrayFallback'], 'calm_home')
        self.assertEqual(out['onlyNonBeds'], '')
        self.assertTrue(out['variantStable'])
        self.assertEqual(out['variantSlotOf'], ['calm_home', 'calm_home', 'calm_home', 'rain_night'])

    def test_readme_documents_every_catalog_slot(self):
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        readme_path = REPO / 'txt文件' / 'audio' / 'ambient' / 'README.md'
        if not readme_path.exists():
            self.skipTest('README.md lives in a gitignored dir on a fresh checkout without it')
        readme = readme_path.read_text(encoding='utf-8')
        import re
        block = re.search(r'const AMBIENT_CATALOG = \{([\s\S]*?)\n  \};', js).group(1)
        slots = re.findall(r"'([a-z_]+)'", block)
        for slot in slots:
            self.assertIn(slot, readme, f'README 缺少槽位 {slot}')


if __name__ == '__main__':
    unittest.main()

"""Automated verification suite for Concept 4+ Text-First Editorial Cinema & Visual Runtime.
Verifies micro_states/minor_npcs parsing, visual asset auto-discovery & mtime replacement priority,
Flask static image cache headers & dotfile/traversal guards, and frontend DOM-ID/CSS integrity.
"""
import importlib.util
import os
import pathlib
import re
import shutil
import sys
import tempfile
import unittest
import urllib.parse

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import interaction_runtime as ir
import round_runtime as rr
import 存档清理器 as cleaner


def _load_voice_server():
    spec = importlib.util.spec_from_file_location('voice_server_test_mod', REPO / '语音运行.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class VisualRuntimeTests(unittest.TestCase):
    def test_parse_micro_states_normal_and_malformed(self):
        base = ir.parse_micro_states(cleaner.INITIAL_GLOBAL_MEMORY)
        for name in ('沈知韫', '苏婉青', '徐念薇'):
            self.assertIn(name, base)
            self.assertIsInstance(base[name], dict)
            self.assertFalse(any(base[name].values()))

        custom_mem = (
            '【当前激活微状态】\n'
            '▶ 沈知韫\n'
            'residual_tension: true | confusion_debt: false | momentary_ease: false\n'
            '▶ 苏婉青\n'
            'residual_tension: false | confusion_debt: true | momentary_ease: false\n'
            '▶ 徐念薇\n'
            'residual_tension: false | confusion_debt: false | momentary_ease: true\n'
        )
        parsed = ir.parse_micro_states(custom_mem)
        self.assertTrue(parsed['沈知韫']['residual_tension'])
        self.assertFalse(parsed['沈知韫']['confusion_debt'])
        self.assertTrue(parsed['苏婉青']['confusion_debt'])
        self.assertTrue(parsed['徐念薇']['momentary_ease'])

        malformed = '【当前激活微状态】\n▶ 未知角色\nresidual_tension: true\n'
        fallback = ir.parse_micro_states(malformed)
        self.assertEqual(set(fallback.keys()), {'沈知韫', '苏婉青', '徐念薇'})
        self.assertFalse(any(any(v.values()) for v in fallback.values()))

    def test_scan_visual_assets_discovers_repo_scenes_and_characters(self):
        assets = ir.scan_visual_assets(REPO)
        scenes = assets['scenes']
        chars = assets['characters']

        expected_scenes = {
            '徐家主宅': {'night', 'day'},
            '市中心顶层公寓': {'night', 'day'},
            '公司': {'day'},
            '大学': {'day'},
            '工作室': {'night', 'day'},
        }
        for place, slots in expected_scenes.items():
            self.assertIn(place, scenes, f'Missing scene location: {place}')
            for slot in slots:
                self.assertIn(slot, scenes[place], f'Missing slot {slot} for {place}')
                url = scenes[place][slot]
                self.assertTrue(url.startswith('/txt文件/image/scenes/'))
                self.assertRegex(url, r'\?v=\d+$')
                self.assertNotIn('.nomedia', url)

        for hero in ('沈知韫', '苏婉青', '徐念薇'):
            self.assertIn(hero, chars)
            self.assertTrue({'into', 'fullbody', 'fullbody2'}.issubset(chars[hero].keys()))
        self.assertIn('徐志北', chars)
        self.assertIn('into', chars['徐志北'])
        self.assertNotIn('徐承邺', chars)

    def test_scan_visual_assets_prefers_newer_mtime_across_extensions(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix='visual-scan-test-'))
        try:
            scenes_dir = tmp / 'txt文件' / 'image' / 'scenes'
            scenes_dir.mkdir(parents=True)
            (scenes_dir / '.nomedia').write_text('', encoding='utf-8')

            old_webp = scenes_dir / '徐家主宅_night.webp'
            old_webp.write_bytes(b'RIFFxxxxWEBP')
            os.utime(old_webp, (1700000000, 1700000000))

            new_png = scenes_dir / '徐家主宅_night.png'
            new_png.write_bytes(b'\x89PNG\r\n\x1a\n')
            os.utime(new_png, (1700000500, 1700000500))

            # Equal mtime prefers higher extension priority (.webp > .png)
            eq_png = scenes_dir / '公司_day.png'
            eq_webp = scenes_dir / '公司_day.webp'
            eq_png.write_bytes(b'\x89PNG')
            eq_webp.write_bytes(b'RIFF')
            os.utime(eq_png, (1700000200, 1700000200))
            os.utime(eq_webp, (1700000200, 1700000200))

            # User adds optional mood portrait and custom NPC portrait
            shen_dir = tmp / 'txt文件' / 'image' / '沈知韫'
            shen_dir.mkdir(parents=True)
            (shen_dir / 'mood_blush.jpg').write_bytes(b'\xff\xd8\xff')
            xu_dir = tmp / 'txt文件' / 'image' / '徐承邺'
            xu_dir.mkdir(parents=True)
            (xu_dir / 'into.webp').write_bytes(b'RIFF')

            assets = ir.scan_visual_assets(tmp)
            night_url = assets['scenes']['徐家主宅']['night']
            self.assertIn(urllib.parse.quote('徐家主宅_night.png', safe=''), night_url)
            self.assertTrue(night_url.endswith('?v=1700000500'))

            day_url = assets['scenes']['公司']['day']
            self.assertIn(urllib.parse.quote('公司_day.webp', safe=''), day_url)

            self.assertIn('mood_blush', assets['characters']['沈知韫'])
            self.assertIn('into', assets['characters']['徐承邺'])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_view_exposes_visual_runtime_fields(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix='visual-view-test-'))
        try:
            for rel in (
                'save_store.py',
                'injection_core.py',
                'round_runtime.py',
                'interaction_runtime.py',
                'story_progression.py',
                'story_compiler.py',
            ):
                shutil.copy2(REPO / rel, tmp / rel)
            shutil.copytree(REPO / 'txt文件', tmp / 'txt文件')
            for rel, content in cleaner.TEMPLATES.items():
                p = tmp / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding='utf-8')
            (tmp / 'data.json').write_text('{}', encoding='utf-8')

            store = rr.RoundStore(tmp)
            v = ir.view(store)
            self.assertIn('micro_states', v)
            self.assertIn('delivered_items', v)
            self.assertIn('visual_assets', v)
            self.assertIn('徐家主宅', v['visual_assets']['scenes'])
            self.assertIn('沈知韫', v['visual_assets']['characters'])
            self.assertNotIn('_thumbs', v['visual_assets']['characters'])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_flask_image_cache_headers_and_security(self):
        mod = _load_voice_server()
        client = mod.app.test_client()

        with client.get('/txt文件/image/scenes/徐家主宅_night.webp') as resp_img:
            self.assertEqual(resp_img.status_code, 200)
            self.assertEqual(resp_img.headers.get('Cache-Control'), 'public, max-age=86400')
            self.assertTrue(resp_img.data.startswith(b'RIFF'))
            self.assertIn(b'WEBP', resp_img.data[:16])

        with client.get('/txt文件/image/沈知韫/into.png?thumb=avatar') as resp_av:
            self.assertEqual(resp_av.status_code, 200)
            self.assertEqual(resp_av.headers.get('Cache-Control'), 'public, max-age=86400')
            self.assertTrue(resp_av.data.startswith(b'RIFF'))
            self.assertIn(b'WEBP', resp_av.data[:16])
            self.assertLess(len(resp_av.data), 80_000)

        with client.get('/txt文件/image/沈知韫/into.png?thumb=plate') as resp_pl:
            self.assertEqual(resp_pl.status_code, 200)
            self.assertEqual(resp_pl.headers.get('Cache-Control'), 'public, max-age=86400')
            self.assertTrue(resp_pl.data.startswith(b'RIFF'))
            self.assertIn(b'WEBP', resp_pl.data[:16])
            self.assertLess(len(resp_pl.data), 300_000)

        for path in ('/', '/story_client.js', '/story_client.css'):
            with client.get(path) as resp:
                self.assertEqual(resp.status_code, 200, path)
                self.assertEqual(resp.headers.get('Cache-Control'), 'no-cache', path)

        with client.get('/txt文件/image/scenes/.nomedia') as resp_hidden:
            self.assertEqual(resp_hidden.status_code, 404)

        with client.get('/txt文件/image/../../语音运行.py') as resp_trav:
            self.assertEqual(resp_trav.status_code, 404)

    def test_frontend_dom_ids_css_braces_and_contracts(self):
        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')

        self.assertEqual(css.count('{'), css.count('}'))

        html_ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', html))
        dyn_ids = set(re.findall(r'\.id\s*=\s*[\'"]([A-Za-z0-9_-]+)[\'"]', js))
        js_ids = set(re.findall(r'(?<![A-Za-z0-9_])\$\(\s*[\'"]([A-Za-z0-9_-]+)[\'"]\s*\)', js))
        self.assertGreater(len(js_ids), 100)
        self.assertEqual(sorted(js_ids - (html_ids | dyn_ids)), [])

        for required_token in (
            'cinemaPlates',
            'readingDof',
            'topPeekDrawer',
            'gazeLens',
            'sideFocusCard',
            'bracketChips',
            'no-avatar',
            'composerSheet',
            'sheetInput',
            'sheetQuickChips',
            'withThumb',
        ):
            self.assertIn(required_token, js, f'Missing Concept 4+ contract token: {required_token}')

        # User explicitly rejected redundant bubble-style dual switch
        self.assertNotIn('bubbleStyle', js)

    def test_frontend_runtime_renders_real_live_snapshot_without_error(self):
        import json
        import subprocess

        tmp = pathlib.Path(tempfile.mkdtemp(prefix='visual-js-e2e-'))
        try:
            for rel in (
                'save_store.py',
                'injection_core.py',
                'round_runtime.py',
                'interaction_runtime.py',
                'story_progression.py',
                'story_compiler.py',
            ):
                shutil.copy2(REPO / rel, tmp / rel)
            shutil.copytree(REPO / 'txt文件', tmp / 'txt文件')
            for rel, content in cleaner.TEMPLATES.items():
                p = tmp / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding='utf-8')
            (tmp / 'data.json').write_text('{}', encoding='utf-8')

            world = ir.view(rr.RoundStore(tmp))
            self.assertIn('physiology', world)
            self.assertIn('沈知韫', world['physiology'])
            # Simulate active dict buffs (the exact Python shape that broke Array.some) + physiology state
            world['buffs']['沈知韫'] = [{'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'turns': 18, 'effect': '测试效果'}]
            world['physiology']['沈知韫'].update({
                'cycle_phase': '危险期',
                'pregnancy_stage': 'observed',
                'latent_days_left': 2,
                'creampie_count': 1,
                'unrelieved_streak': 1,
                'masturbation_trace': 2,
                'fluid_lock_turns': 18,
                'fluid_lock_floor': 85,
            })
            world['cast'] = ['沈知韫']
            world['panels'] = [
                p.replace('欲望 0', '欲望 85') if isinstance(p, str) and p.startswith('[沈知韫]') else p
                for p in (world.get('panels') or [])
            ]

            live_payload = {
                'revision': 'rev-1',
                'save_epoch': 'epoch-1',
                'world': world,
                'playback': {'segment_id': 'seg-1', 'revealed': 7, 'total': 7, 'completed': True, 'bootstrap': False},
                'history': [
                    {
                        'id': 'seg-1',
                        'location': '徐家主宅',
                        'input': '（轻轻合上书房门）晚上好。',
                        'input_kind': 'action',
                        'selection': {'segment_id': '', 'option_id': 'A'},
                        'messages': [
                            {'kind': 'narration', 'speaker': '', 'text': '壁灯映着雨夜长廊，滚烫的余温里她指尖轻颤。'},
                            {'kind': 'action', 'speaker': '沈知韫', 'text': '她｛表面端庄地合上账册｜腿根却因濡湿而暗暗绷紧｝。'},
                            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[whisper] 这么晚还没睡？'},
                            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[轻声, 停顿] 进来说吧。'},
                            {'kind': 'dialogue', 'speaker': '徐承邺', 'text': '哥，书房的灯怎么还亮着。'},
                            {'kind': 'dialogue', 'speaker': '林秘书', 'text': '沈总，文件已经放桌上了。'},
                            {'kind': 'dialogue', 'speaker': '临时司机', 'text': '车已经停在正门外。'},
                        ],
                        'decision': {
                            'prompt': '此刻你打算？',
                            'options': [
                                {'id': 'A', 'text': '顺口寒暄几句'},
                                {'id': 'B', 'text': '走近沈知韫递茶'},
                                {'id': 'C', 'text': '直接扣住她的手腕'},
                            ],
                        },
                    }
                ],
                'has_older': False,
                'bridge_connected': False,
                'bridge': {},
                'task': None,
            }

            harness = r"""
const fs = require('fs');
const vm = require('vm');

const html = fs.readFileSync(process.argv[2], 'utf8');
const js = fs.readFileSync(process.argv[3], 'utf8');
const payload = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
const voiceJs = fs.readFileSync(process.argv[5], 'utf8');

class ClassList {
  constructor(el) { this.el = el; this.set = new Set(); }
  add(...xs) { xs.forEach(x => x && this.set.add(x)); this._sync(); }
  remove(...xs) { xs.forEach(x => this.set.delete(x)); this._sync(); }
  toggle(x, force) {
    if (force === undefined) { if (this.set.has(x)) this.set.delete(x); else this.set.add(x); }
    else if (force) this.set.add(x);
    else this.set.delete(x);
    this._sync();
  }
  contains(x) { return this.set.has(x); }
  _sync() { this.el._className = [...this.set].join(' '); }
}

class Elem {
  constructor(tag, id = '') {
    this.tagName = String(tag || 'div').toUpperCase();
    this.id = id;
    this.dataset = {};
    this.style = { setProperty() {} };
    this.attributes = {};
    this.children = [];
    this.parentElement = null;
    this.classList = new ClassList(this);
    this.hidden = false;
    this.disabled = false;
    this.open = false;
    this.value = '';
    this.textContent = '';
    this.scrollTop = 0;
    this.scrollHeight = 400;
    this.clientHeight = 400;
    this.listeners = {};
  }
  get className() { return this._className || ''; }
  set className(v) {
    this.classList.set = new Set(String(v || '').split(/\s+/).filter(Boolean));
    this._className = [...this.classList.set].join(' ');
  }
  get childElementCount() { return this.children.length; }
  get options() { return this.children; }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'class') this.className = v; }
  getAttribute(k) { return this.attributes[k] ?? null; }
  removeAttribute(k) { delete this.attributes[k]; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  pause() {}
  play() { return Promise.resolve(); }
  load() {}
  append(...nodes) {
    for (const n of nodes) {
      if (n && typeof n === 'object') { n.parentElement = this; this.children.push(n); }
    }
  }
  insertBefore(n, ref) {
    if (n && typeof n === 'object') { n.parentElement = this; this.children.unshift(n); }
  }
  after(...nodes) {
    if (!this.parentElement) return;
    const idx = this.parentElement.children.indexOf(this);
    const objs = nodes.filter(n => n && typeof n === 'object');
    for (const n of objs) n.parentElement = this.parentElement;
    if (idx >= 0) this.parentElement.children.splice(idx + 1, 0, ...objs);
    else this.parentElement.children.push(...objs);
  }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  remove() {}
  focus() {}
  scrollTo() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  setSelectionRange() {}
  cloneNode() { return new Elem(this.tagName); }
  getBoundingClientRect() { return { top: 0, bottom: 100, height: 100, width: 300, left: 0, right: 300 }; }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  closest() { return this; }
  _walk(pred, out = []) {
    for (const c of this.children) {
      if (pred(c)) out.push(c);
      if (c._walk) c._walk(pred, out);
    }
    return out;
  }
  querySelectorAll(sel) {
    if (sel.startsWith('.')) {
      const cls = sel.slice(1);
      return this._walk(c => c.classList && c.classList.contains(cls));
    }
    if (sel === 'button') return this._walk(c => c.tagName === 'BUTTON');
    return [];
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

const byId = new Map();
for (const m of html.matchAll(/\bid=["']([^"']+)["']/g)) {
  if (!byId.has(m[1])) byId.set(m[1], new Elem('div', m[1]));
}
const docEl = new Elem('html');
const bodyEl = new Elem('body');
const storage = new Map();

const sandbox = {
  console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval: () => {},
  requestAnimationFrame: fn => fn(),
  cancelAnimationFrame: () => {},
  URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} },
  Blob: class {},
  location: { origin: 'http://127.0.0.1:5000', href: 'http://127.0.0.1:5000/' },
  navigator: { vibrate: () => {} },
  innerHeight: 800,
  matchMedia: () => ({ matches: false }),
  addEventListener: () => {},
  removeEventListener: () => {},
  localStorage: {
    getItem: k => storage.has(k) ? storage.get(k) : null,
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: k => storage.delete(k),
  },
  document: {
    hidden: false,
    documentElement: docEl,
    body: bodyEl,
    getElementById: id => byId.get(id) || null,
    createElement: tag => new Elem(tag),
    createElementNS: (_ns, tag) => new Elem(tag),
    createTextNode: txt => ({ nodeType: 3, textContent: String(txt) }),
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener: () => {},
  },
  fetch: async url => {
    if (String(url).startsWith('/api/story/live')) {
      return { ok: true, status: 200, json: async () => payload, text: async () => JSON.stringify(payload) };
    }
    return { ok: true, status: 200, json: async () => ({}), text: async () => '{}' };
  },
  EventSource: undefined,
  AbortController,
  Headers: typeof Headers !== 'undefined' ? Headers : class {},
  Response: typeof Response !== 'undefined' ? Response : class {},
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;

const ctx = vm.createContext(sandbox);
vm.runInContext(voiceJs, ctx);
vm.runInContext(js, ctx);
setTimeout(() => {
  const statusEl = byId.get('status');
  const statusText = (statusEl && statusEl.textContent) || '';
  if (statusEl && statusEl.classList.contains('error')) {
    console.error('RUNTIME_ERROR_IN_STATUS:', statusText);
    process.exit(2);
  }
  const msgs = byId.get('messages').children;
  const plates = msgs.filter(c => c.classList.contains('cinema-plate'));
  const noAvatars = msgs.filter(c => c.classList.contains('no-avatar'));
  const avatarMsgs = msgs.filter(c => c.classList.contains('msg') && !c.classList.contains('no-avatar') && !c.classList.contains('narration'));
  const badImgs = byId.get('cast')._walk(c => c.tagName === 'IMG' && String(c.src || '').includes(encodeURIComponent('徐承邺')));
  if (plates.length < 2) { console.error('EXPECTED_PLATES>=2, got', plates.length); process.exit(3); }
  if (noAvatars.length !== 3) { console.error('EXPECTED_NO_AVATAR=3 (徐承邺/林秘书/临时司机), got', noAvatars.length); process.exit(4); }
  if (avatarMsgs.length < 2) { console.error('EXPECTED_AVATAR_MSGS>=2 (徐志北/沈知韫), got', avatarMsgs.length); process.exit(5); }
  if (badImgs.length !== 0) { console.error('UNEXPECTED_404_IMG_FOR_XUCHENGYE'); process.exit(6); }
  // Exercise Top Peek Drawer toggle & bracket chip insert
  const gazePill = byId.get('hudCast').querySelector('.hud-gaze-pill');
  if (!gazePill || !gazePill.onclick) { console.error('MISSING_HUD_GAZE_PILL'); process.exit(7); }
  gazePill.onclick();
  if (!byId.get('topPeekDrawer').classList.contains('is-open')) { console.error('PEEK_DRAWER_DID_NOT_OPEN'); process.exit(8); }
  gazePill.onclick();
  const chips = byId.get('bracketChips').querySelectorAll('button');
  if (chips.length < 2) { console.error('MISSING_BRACKET_CHIPS'); process.exit(9); }
  const actionChip = chips.find(c => (c.textContent || '').includes('动作') || (c.textContent || '').includes('（）')) || chips[0];
  actionChip.onclick();
  if (!byId.get('input').value.includes('（）')) { console.error('BRACKET_CHIP_FAILED'); process.exit(10); }
  if (docEl.dataset.mood !== 'intimate') { console.error('EXPECTED_INTIMATE_MOOD_FROM_DICT_BUFF, got', docEl.dataset.mood); process.exit(11); }
  const dossierBtn = noAvatars[0].querySelector('.msg-micro-btn');
  if (dossierBtn && dossierBtn.listeners.click && dossierBtn.listeners.click[0]) {
    dossierBtn.listeners.click[0]({ stopPropagation() {} });
    if (!byId.get('gazeLens').classList.contains('is-open')) { console.error('GAZE_LENS_DID_NOT_OPEN_FOR_NPC'); process.exit(12); }
  }
  const fluidSpans = byId.get('messages')._walk(c => c.classList && c.classList.contains('fx-fluid'));
  const spasmSpans = byId.get('messages')._walk(c => c.classList && c.classList.contains('fx-spasm'));
  const rubyNodes = byId.get('messages')._walk(c => c.classList && c.classList.contains('subtext-ruby'));
  const latentChips = byId.get('messages')._walk(c => c.classList && c.classList.contains('is-latent'));
  if (fluidSpans.length < 1) { console.error('EXPECTED_FX_FLUID_SPAN'); process.exit(13); }
  if (spasmSpans.length < 1) { console.error('EXPECTED_FX_SPASM_SPAN'); process.exit(14); }
  if (rubyNodes.length < 1) { console.error('EXPECTED_ACTION_SUBTEXT_RUBY'); process.exit(15); }
  if (latentChips.length < 1) { console.error('EXPECTED_LATENT_PREGNANCY_CHIP'); process.exit(16); }
  // Action vs Dialogue visual separation: non-player .msg.action must NOT render large .avatar, must render .action-mini-avatar
  const npcActionMsgs = msgs.filter(c => c.classList.contains('msg') && c.classList.contains('action') && !c.classList.contains('player'));
  if (npcActionMsgs.length < 1) { console.error('EXPECTED_NPC_ACTION_MSG'); process.exit(17); }
  if (npcActionMsgs.some(m => m.querySelector('.avatar'))) { console.error('UNEXPECTED_LARGE_AVATAR_ON_ACTION'); process.exit(18); }
  if (!npcActionMsgs[0].querySelector('.action-mini-avatar')) { console.error('EXPECTED_ACTION_MINI_AVATAR'); process.exit(19); }
  if (!byId.get('stageCurtain')) { console.error('MISSING_STAGE_CURTAIN'); process.exit(20); }
  if (!byId.get('storySettlementThinkingMode')) { console.error('MISSING_SETTLEMENT_THINKING_MODE'); process.exit(21); }
  // Assert Chinese acoustic tag [轻声, 停顿] is stripped from rendered prose
  const allText = byId.get('messages')._walk(() => true).map(c => c.textContent || '').join(' ');
  if (allText.includes('[轻声') || allText.includes('停顿]')) {
    console.error('CHINESE_VOICE_TAG_LEAKED_INTO_PROSE:', allText);
    process.exit(22);
  }
  // Assert avatars & plates carry thumb query params
  const plateImgs = byId.get('messages')._walk(c => c.tagName === 'IMG' && c.classList.contains('cinema-plate-img'));
  if (!plateImgs.length || !plateImgs.every(im => String(im.src || '').includes('thumb=plate'))) {
    console.error('EXPECTED_PLATE_THUMB_PARAM');
    process.exit(23);
  }
  const avatarImgs = byId.get('messages')._walk(c => c.tagName === 'IMG' && (c.classList.contains('avatar') || c.classList.contains('action-mini-avatar')));
  if (!avatarImgs.length || !avatarImgs.every(im => String(im.src || '').includes('thumb=avatar'))) {
    console.error('EXPECTED_AVATAR_THUMB_PARAM');
    process.exit(24);
  }
  // Exercise #composerSheet open & quick bracket chip insertion
  byId.get('expandComposerBtn').onclick();
  if (byId.get('composerSheet').hidden) { console.error('COMPOSER_SHEET_DID_NOT_OPEN'); process.exit(25); }
  const sheetChips = byId.get('sheetQuickChips').querySelectorAll('button');
  if (sheetChips.length < 2) { console.error('MISSING_SHEET_QUICK_CHIPS'); process.exit(26); }
  const thoughtChip = sheetChips.find(c => (c.textContent || '').includes('内心') || (c.textContent || '').includes('想法')) || sheetChips[1];
  thoughtChip.onclick();
  if (!byId.get('sheetInput').value.includes('心底暗忖：')) { console.error('SHEET_THOUGHT_CHIP_FAILED'); process.exit(27); }
  byId.get('sheetCloseBtn').onclick();
  if (!byId.get('composerSheet').hidden) { console.error('COMPOSER_SHEET_DID_NOT_CLOSE'); process.exit(28); }
  console.log('JS_E2E_OK', JSON.stringify({
    mood: docEl.dataset.mood,
    plates: plates.length,
    noAvatars: noAvatars.length,
    avatarMsgs: avatarMsgs.length,
    npcActionMsgs: npcActionMsgs.length,
    chips: chips.length,
    sheetChips: sheetChips.length,
    fluidSpans: fluidSpans.length,
    spasmSpans: spasmSpans.length,
    rubyNodes: rubyNodes.length,
  }));
}, 80);
"""
            payload_file = tmp / 'live.json'
            payload_file.write_text(json.dumps(live_payload, ensure_ascii=False), encoding='utf-8')
            harness_file = tmp / 'harness.js'
            harness_file.write_text(harness, encoding='utf-8')

            proc = subprocess.run(
                ['node', str(harness_file), str(REPO / 'main_template.html'), str(REPO / 'story_client.js'), str(payload_file), str(REPO / 'voice_client.js')],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, f'Node E2E failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}')
            self.assertIn('JS_E2E_OK', proc.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_ui_sound_engine_procedural_synthesis_and_game_ui_contracts(self):
        import subprocess

        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')

        for marker in ('ambient-grain', 'ambient-mood-rim', 'decision-meta-row', 'decision-eyebrow-label'):
            self.assertIn(marker, html, f'Missing theatrical UI HTML marker: {marker}')
            self.assertIn(marker, css, f'Missing theatrical UI CSS rule: {marker}')
        for css_marker in ('12. Game-Native Theatrical UI Overhaul', '.sfx-demo-btn', '.story-option.is-armed::after'):
            self.assertIn(css_marker, css, f'Missing CSS overhaul marker: {css_marker}')
        self.assertIn('function createUiSoundEngine(', js)
        self.assertIn('function uiCue(', js)
        self.assertNotIn('function playSfx(', js)

        probe = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const src = fs.readFileSync(process.argv[1], 'utf8');
const start = src.indexOf('  function createUiSoundEngine(');
const end = src.indexOf('  const uiSound = createUiSoundEngine(');
assert.ok(start > 0 && end > start, 'createUiSoundEngine bounds not found');

let oscCount = 0, noiseCount = 0, lastGain = 0, resumed = 0, suspended = 0;
class MockParam {
  constructor() { this.value = 0; }
  setValueAtTime(v) { this.value = v; lastGain = v; }
  linearRampToValueAtTime() {}
  exponentialRampToValueAtTime() {}
}
class MockAudioContext {
  constructor() { this.currentTime = 0; this.sampleRate = 44100; this.state = 'suspended'; this.destination = {}; }
  resume() { this.state = 'running'; resumed++; return Promise.resolve(); }
  suspend() { this.state = 'suspended'; suspended++; return Promise.resolve(); }
  createGain() { return { gain: new MockParam(), connect() {} }; }
  createDynamicsCompressor() {
    return { threshold: { value: 0 }, knee: { value: 0 }, ratio: { value: 0 }, attack: { value: 0 }, release: { value: 0 }, connect() {} };
  }
  createBuffer(ch, len, sr) {
    const arr = new Float32Array(len);
    return { sampleRate: sr, getChannelData: () => arr };
  }
  createOscillator() {
    oscCount++;
    return { type: 'sine', frequency: new MockParam(), connect() {}, start() {}, stop() {} };
  }
  createBufferSource() {
    noiseCount++;
    return { buffer: null, connect() {}, start() {}, stop() {} };
  }
  createBiquadFilter() {
    return { type: 'lowpass', frequency: new MockParam(), Q: { value: 1 }, connect() {} };
  }
}

const sandbox = {
  window: { AudioContext: MockAudioContext },
  document: { hidden: false },
  Date, Math, Number, Float32Array,
};
vm.runInNewContext(src.slice(start, end) + '\nthis.createUiSoundEngine = createUiSoundEngine;', sandbox);

const opts = { enabled: true, volume: 0.6, style: 'gilded', speaking: false };
const eng = sandbox.createUiSoundEngine(() => opts);
const cues = ['advance', 'tap', 'tab', 'sheet_open', 'sheet_close', 'choice_arm', 'choice_commit', 'undo', 'settle', 'reward', 'warn', 'curtain_lift'];
for (const k of cues) {
  assert.strictEqual(eng.trigger(k, { force: true }), true, 'Cue failed: ' + k);
}
assert.ok(oscCount >= 18, 'Expected oscillators synthesized, got ' + oscCount);
assert.ok(noiseCount >= 6, 'Expected noise bursts synthesized, got ' + noiseCount);
assert.ok(resumed >= 1, 'AudioContext should auto-resume');

// Test paper style + TTS ducking + mute gating + suspend
opts.style = 'paper';
opts.speaking = true;
assert.strictEqual(eng.trigger('choice_commit', { force: true }), true);
opts.enabled = false;
assert.strictEqual(eng.trigger('tap', { force: true }), false);
eng.suspend();
assert.ok(suspended >= 1, 'AudioContext should suspend cleanly');

// Test graceful degradation without AudioContext
const noAudioBox = { window: {}, document: { hidden: false }, Date, Math, Number };
vm.runInNewContext(src.slice(start, end) + '\nthis.createUiSoundEngine = createUiSoundEngine;', noAudioBox);
const fallbackEng = noAudioBox.createUiSoundEngine(() => ({ enabled: true, volume: 0.5, style: 'gilded', speaking: false }));
assert.strictEqual(fallbackEng.trigger('choice_commit', { force: true }), false);
console.log('UI_SOUND_ENGINE_OK', JSON.stringify({ oscCount, noiseCount, resumed, suspended }));
"""
        proc = subprocess.run(
            ['node', '-e', probe, str(REPO / 'story_client.js')],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 0, f'UI sound probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}')
        self.assertIn('UI_SOUND_ENGINE_OK', proc.stdout)

    def test_staged_reveal_pipeline_contracts_and_state_machine(self):
        import subprocess

        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')

        for dom_id in (
            'bgSettlePill', 'inlineSettleSheet', 'inlineSettleBadge',
            'inlineSettleTitle', 'inlineSettleSub', 'inlineSettleCloseBtn',
            'inlineSettleLogDetails', 'inlineSettleLogPre',
            'inlineSettleRetryBtn', 'inlineSettleFullRetryBtn', 'inlineSettleCopyDiagBtn',
        ):
            self.assertIn(f'id="{dom_id}"', html, f'Missing staged reveal DOM id: {dom_id}')
        for css_marker in (
            '13. Staged Reveal Background Settle Pill & Inline Recovery Sheet',
            '.bg-settle-pill', '.inline-settle-sheet', 'white-space: nowrap',
        ):
            self.assertIn(css_marker, css, f'Missing staged reveal CSS marker: {css_marker}')
        for js_marker in (
            "displayMode: 'staged'",
            'function armStagedReveal(', 'function prewarmFirstLineForCurtain(',
            'function syncBgSettleUI(', 'autoComplete = false',
        ):
            self.assertIn(js_marker, js, f'Missing staged reveal JS marker: {js_marker}')

        probe = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const html = fs.readFileSync(process.argv[1], 'utf8');
const js = fs.readFileSync(process.argv[2], 'utf8');
const voiceJs = fs.readFileSync(process.argv[3], 'utf8');

class ClassList {
  constructor() { this.set = new Set(); }
  add(...xs) { xs.forEach(x => x && this.set.add(x)); }
  remove(...xs) { xs.forEach(x => this.set.delete(x)); }
  toggle(x, force) {
    if (force === undefined) { if (this.set.has(x)) { this.set.delete(x); return false; } this.set.add(x); return true; }
    if (force) this.set.add(x); else this.set.delete(x);
    return !!force;
  }
  contains(x) { return this.set.has(x); }
}
class Elem {
  constructor(tag, id = '') {
    this.tagName = String(tag || 'DIV').toUpperCase();
    this.id = id;
    this.classList = new ClassList();
    this.style = { setProperty() {}, removeProperty() {} };
    this.dataset = {};
    this.attrs = {};
    this.children = [];
    this.parentElement = null;
    this.hidden = false;
    this.disabled = false;
    this.open = false;
    this.value = '';
    this._text = '';
    this.listeners = {};
    this.scrollTop = 0; this.scrollHeight = 400; this.clientHeight = 400;
  }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v ?? ''); }
  get className() { return [...this.classList.set].join(' '); }
  set className(v) { this.classList.set = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
  get childElementCount() { return this.children.length; }
  get options() { return this.children; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'class') this.className = v; }
  getAttribute(k) { return this.attrs[k] ?? null; }
  removeAttribute(k) { delete this.attrs[k]; }
  append(...ns) { ns.forEach(n => { if (n && typeof n === 'object') { n.parentElement = this; this.children.push(n); } }); }
  insertBefore(n, ref) {
    if (!n || typeof n !== 'object') return;
    n.parentElement = this;
    const idx = ref ? this.children.indexOf(ref) : -1;
    if (idx >= 0) this.children.splice(idx, 0, n);
    else this.children.push(n);
  }
  after(...nodes) {
    if (!this.parentElement) return;
    const idx = this.parentElement.children.indexOf(this);
    const objs = nodes.filter(n => n && typeof n === 'object');
    for (const n of objs) n.parentElement = this.parentElement;
    if (idx >= 0) this.parentElement.children.splice(idx + 1, 0, ...objs);
    else this.parentElement.children.push(...objs);
  }
  removeChild(n) { const i = this.children.indexOf(n); if (i >= 0) this.children.splice(i, 1); }
  replaceChildren(...ns) { this.children = []; this.append(...ns); }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  removeEventListener() {}
  querySelectorAll() { return []; }
  querySelector() { return null; }
  closest() { return null; }
  contains() { return false; }
  cloneNode() { return new Elem(this.tagName); }
  setSelectionRange() {}
  getBoundingClientRect() { return { top: 0, bottom: 40, left: 0, right: 320, width: 320, height: 40 }; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  focus() {}
  select() {}
  remove() { if (this.parentElement) this.parentElement.removeChild(this); }
  scrollTo() {}
  load() {}
  pause() {}
  play() { return Promise.resolve(); }
  set src(v) { this._src = v; }
  get src() { return this._src || ''; }
}

const byId = new Map();
for (const m of html.matchAll(/<([a-zA-Z0-9-]+)[^>]*\bid="([^"]+)"/g)) {
  const el = new Elem(m[1], m[2]);
  if (m[2] === 'stageCurtain' || m[2] === 'inlineSettleSheet' || m[2] === 'bgSettlePill') el.hidden = true;
  byId.set(m[2], el);
}

const baseWorld = {
  location: '徐家主宅',
  cast: ['沈知韫'],
  presence: { '徐志北': '徐家主宅', '沈知韫': '徐家主宅' },
  interaction: { count: 1, actions: 1 },
  items: [],
  characters: [],
  host: { name: '徐志北', attributes: {} },
  policy: { locations: ['徐家主宅', '公司'] },
  progression: { stamina: 90, max_stamina: 100, points: 20, item_budget: 2, runtime: { phase: 'day', day: 1, time: '09:00', clock: { day: 1, time: '09:00' } }, costs: { A: 5, B: 10, C: 15 } },
  visual_assets: { scenes: {}, characters: {} },
};

const prevTurn = {
  id: 'seg-1', sequence: 1, action: '进入客厅',
  messages: [{ kind: 'narration', speaker: '', text: '清晨阳光落在窗台。' }],
  decision: { prompt: '下一步？', options: [{ id: 'A', label: 'A', text: '上前打招呼' }] },
};

const newMsgs = [
  { kind: 'narration', speaker: '', text: '茶香在微风里轻轻漾开。' },
  { kind: 'narration', speaker: '', text: '她把温热的瓷杯推到你手边。' },
];

const snapshots = [
  // 0: streaming (curtain MUST stay up)
  {
    interaction_protocol: 3, save_epoch: 'ep-1', revision: 'rev-1', state_version: 1,
    bridge_connected: true, playback: { segment_id: 'seg-1', revealed: 1, total: 1, completed: true },
    history: [prevTurn], world: baseWorld,
    task: { request_id: 'req-1', status: 'generating', action: '上前打招呼', selection: { option_id: 'A' } },
    stream_preview: { request_id: 'req-1', stage: 'streaming', revision: 1, messages: [newMsgs[0]], stage1_ready: false },
  },
  // 1: settling with stage1_ready=false (guardrail blocked -> curtain MUST stay up)
  {
    interaction_protocol: 3, save_epoch: 'ep-1', revision: 'rev-1', state_version: 2,
    bridge_connected: true, playback: { segment_id: 'seg-1', revealed: 1, total: 1, completed: true },
    history: [prevTurn], world: baseWorld,
    task: { request_id: 'req-1', status: 'generating', action: '上前打招呼', selection: { option_id: 'A' } },
    stream_preview: { request_id: 'req-1', stage: 'settling', revision: 2, messages: newMsgs, stage1_ready: false, stage1_guard_error: 'K01泄露' },
  },
  // 2: settling with stage1_ready=true -> curtain lifts, reader sees line 1, pill shows settling
  {
    interaction_protocol: 3, save_epoch: 'ep-1', revision: 'rev-1', state_version: 3,
    bridge_connected: true, playback: { segment_id: 'seg-1', revealed: 1, total: 1, completed: true },
    history: [prevTurn], world: baseWorld,
    task: { request_id: 'req-1', status: 'generating', action: '上前打招呼', selection: { option_id: 'A' } },
    stream_preview: { request_id: 'req-1', stage: 'settling', revision: 3, messages: newMsgs, stage1_ready: true },
  },
  // 3: mid-read Stage-2 failure -> preview retained, NO curtain drop, pill switches to error
  {
    interaction_protocol: 3, save_epoch: 'ep-1', revision: 'rev-1', state_version: 4,
    bridge_connected: true, playback: { segment_id: 'seg-1', revealed: 1, total: 1, completed: true },
    history: [prevTurn], world: baseWorld,
    task: { request_id: 'req-1', status: 'failed', action: '上前打招呼', error: '副模型JSON格式错误', has_stage1_checkpoint: true },
  },
  // 4: after resume_stage2 retry queued/generating -> still no curtain flash
  {
    interaction_protocol: 3, save_epoch: 'ep-1', revision: 'rev-1', state_version: 5,
    bridge_connected: true, playback: { segment_id: 'seg-1', revealed: 1, total: 1, completed: true },
    history: [prevTurn], world: baseWorld,
    task: { request_id: 'req-1', status: 'generating', action: '上前打招呼', resume_stage2: true, has_stage1_checkpoint: true },
    stream_preview: { request_id: 'req-1', stage: 'settling', revision: 4, messages: newMsgs, stage1_ready: true },
  },
  // 5: Stage 2 committed while user waited at chapter end -> triggers two-step catchUpPlayback
  {
    interaction_protocol: 3, save_epoch: 'ep-1', revision: 'rev-2', state_version: 6,
    bridge_connected: true, playback: { segment_id: 'seg-2', revealed: 1, total: 2, completed: false },
    history: [prevTurn, { id: 'seg-2', sequence: 2, action: '上前打招呼', messages: newMsgs, decision: prevTurn.decision }],
    world: baseWorld,
    task: { request_id: 'req-1', status: 'committed', action: '上前打招呼' },
  },
];

let snapIdx = 0;
const progressCalls = [];
const retryCalls = [];
const storage = new Map([['abyss_ui_prefs_v1', JSON.stringify({ displayMode: 'stream' })]]);

const docEl = new Elem('html');
const bodyEl = new Elem('body');
const sandbox = {
  console, setTimeout, clearTimeout, setInterval, clearInterval, URL,
  addEventListener: () => {}, removeEventListener: () => {},
  innerWidth: 390, innerHeight: 844,
  crypto: { randomUUID: () => 'uuid-test-1' },
  navigator: { vibrate: () => {} },
  matchMedia: () => ({ matches: true, addEventListener() {} }),
  requestAnimationFrame: fn => setTimeout(fn, 0),
  cancelAnimationFrame: id => clearTimeout(id),
  localStorage: {
    getItem: k => storage.has(k) ? storage.get(k) : null,
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: k => storage.delete(k),
  },
  document: {
    hidden: false, documentElement: docEl, body: bodyEl,
    getElementById: id => byId.get(id) || null,
    createElement: tag => new Elem(tag),
    createElementNS: (_ns, tag) => new Elem(tag),
    createTextNode: txt => ({ nodeType: 3, textContent: String(txt) }),
    querySelectorAll: () => [], querySelector: () => null, addEventListener: () => {},
  },
  fetch: async (url, init = {}) => {
    const u = String(url);
    if (u.startsWith('/api/story/live/progress')) {
      const body = JSON.parse(init.body || '{}');
      progressCalls.push(body);
      const out = {
        compact: true, save_epoch: 'ep-1', revision: 'rev-2', state_version: 7 + progressCalls.length,
        playback: { segment_id: body.segment_id, revealed: body.revealed, total: 2, completed: !!body.completed },
        history: [{ id: 'seg-2', sequence: 2, action: '上前打招呼', messages: newMsgs, decision: prevTurn.decision }],
        world: baseWorld,
      };
      return { ok: true, status: 200, json: async () => out, text: async () => JSON.stringify(out) };
    }
    if (u.includes('/retry')) {
      retryCalls.push(JSON.parse(init.body || '{}'));
      snapIdx = 4;
      return { ok: true, status: 200, json: async () => ({ task: snapshots[4].task }), text: async () => '{}' };
    }
    if (u.startsWith('/api/story/diagnostics')) {
      const d = { copy_text: '【诊断】副模型JSON格式错误' };
      return { ok: true, status: 200, json: async () => d, text: async () => JSON.stringify(d) };
    }
    if (u.startsWith('/api/story/live')) {
      const s = snapshots[snapIdx];
      return { ok: true, status: 200, json: async () => s, text: async () => JSON.stringify(s) };
    }
    return { ok: true, status: 200, json: async () => ({}), text: async () => '{}' };
  },
  EventSource: undefined, AbortController,
  Headers: typeof Headers !== 'undefined' ? Headers : class {},
  Response: typeof Response !== 'undefined' ? Response : class {},
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(voiceJs, ctx);
vm.runInContext(js, ctx);

const wait = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  await wait(80);
  // Step 0: legacy 'stream' migrated to 'staged'; streaming keeps curtain UP
  assert.strictEqual(byId.get('stageCurtain').hidden, false, 'Curtain must stay UP during streaming');
  // Step 1: stage1_ready=false keeps curtain UP
  snapIdx = 1;
  await byId.get('refresh').onclick();
  await wait(60);
  assert.strictEqual(byId.get('stageCurtain').hidden, false, 'Curtain must stay UP when stage1_ready=false');
  // Step 2: stage1_ready=true lifts curtain (narration has 0ms audio wait) & shows settling pill
  snapIdx = 2;
  await byId.get('refresh').onclick();
  await wait(80);
  assert.strictEqual(byId.get('stageCurtain').hidden, true, 'Curtain must lift after stage1_ready=true');
  assert.strictEqual(byId.get('bgSettlePill').hidden, false, 'bgSettlePill must show while settling');
  assert.ok(byId.get('bgSettlePill').classList.contains('is-settling'), 'bgSettlePill should have is-settling');
  // Step 3: mid-read failure retains preview, keeps curtain HIDDEN, flips pill to is-error
  snapIdx = 3;
  await byId.get('refresh').onclick();
  await wait(60);
  assert.strictEqual(byId.get('stageCurtain').hidden, true, 'Curtain must NOT drop over mid-read error');
  assert.ok(byId.get('bgSettlePill').classList.contains('is-error'), 'bgSettlePill must switch to is-error');
  // Tapping pill opens inlineSettleSheet; clicking retry sends resume_stage2: true
  byId.get('bgSettlePill').onclick();
  assert.strictEqual(byId.get('inlineSettleSheet').hidden, false, 'inlineSettleSheet must open on pill click');
  byId.get('inlineSettleRetryBtn').onclick();
  await wait(90);
  assert.strictEqual(retryCalls.length, 1, 'Retry API should be called once');
  assert.strictEqual(retryCalls[0].resume_stage2, true, 'Inline retry must pass resume_stage2: true');
  assert.strictEqual(byId.get('stageCurtain').hidden, true, 'Stage-2 retry must NOT flash curtain');
  // Advance to last line (line 2) and tap again to set waitingAtPreviewEnd
  await wait(270);
  await byId.get('advance').onclick();
  await wait(270);
  await byId.get('advance').onclick();
  assert.ok(byId.get('advanceLabel').textContent.includes('自动展开抉择'), 'Waiting end label expected');
  // Step 5: Stage 2 commits -> two-step live/progress (catchup=true,completed=false THEN completed=true)
  snapIdx = 5;
  await byId.get('refresh').onclick();
  await wait(120);
  assert.strictEqual(progressCalls.length, 2, 'Expected 2-step catchup+complete calls, got ' + JSON.stringify(progressCalls));
  assert.strictEqual(progressCalls[0].catchup, true);
  assert.strictEqual(progressCalls[0].completed, false);
  assert.strictEqual(progressCalls[0].revealed, 2);
  assert.strictEqual(progressCalls[1].completed, true);
  assert.strictEqual(progressCalls[1].revealed, 2);
  console.log('STAGED_REVEAL_E2E_OK', JSON.stringify({ retryCalls, progressCalls }));
  process.exit(0);
})().catch(err => {
  console.error('STAGED_REVEAL_E2E_FAIL', err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            ['node', '-e', probe, str(REPO / 'main_template.html'), str(REPO / 'story_client.js'), str(REPO / 'voice_client.js')],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 0, f'Staged reveal E2E failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}')
        self.assertIn('STAGED_REVEAL_E2E_OK', proc.stdout)

    def test_shop_balance_and_subtext_flow_layout(self):
        import subprocess
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        # 1. Subtext component must not use native <ruby> layout that overflows narrow viewports
        self.assertNotIn('ruby-position:', css)
        self.assertNotIn('-webkit-ruby-position:', css)
        self.assertIn('.subtext-ruby.is-veiled', css)
        self.assertIn('.subtext-ruby.is-long-subtext.is-decoded > .subtext-rt', css)
        self.assertIn('.shop-balance-acts', css)
        self.assertIn('.shop-balance-acts > .btn-outline', css)

        # 2. Runtime DOM verification for subtext flow layout + shop balance card undo suppression
        probe = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const html = fs.readFileSync(process.argv[1], 'utf8');
const js = fs.readFileSync(process.argv[2], 'utf8');
const voiceJs = fs.readFileSync(process.argv[3], 'utf8');

class Elem {
  constructor(tag = 'div', id = '') {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.children = [];
    this.style = { setProperty() {}, removeProperty() {} };
    this.dataset = {};
    this.attributes = {};
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.open = false;
    this.value = '';
    this.title = '';
    this.tabIndex = 0;
    this.scrollTop = 0;
    this.scrollHeight = 400;
    this.clientHeight = 400;
    this.parentElement = null;
    this._cls = new Set();
    const self = this;
    this.classList = {
      add(...xs) { xs.forEach(x => x && self._cls.add(x)); },
      remove(...xs) { xs.forEach(x => self._cls.delete(x)); },
      toggle(x, f) { if (f === undefined) { if (self._cls.has(x)) { self._cls.delete(x); return false; } self._cls.add(x); return true; } if (f) self._cls.add(x); else self._cls.delete(x); return !!f; },
      contains(x) { return self._cls.has(x); },
    };
  }
  set className(v) { this._cls = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
  get className() { return [...this._cls].join(' '); }
  set textContent(v) { this._txt = String(v ?? ''); this.children = []; }
  get textContent() { return this.children.length ? this.children.map(c => c.textContent || '').join('') : (this._txt || ''); }
  set innerHTML(v) { this._txt = String(v || ''); this.children = []; }
  get innerHTML() { return this._txt || ''; }
  get childElementCount() { return this.children.length; }
  get options() { return this.children; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  pause() {}
  play() { return Promise.resolve(); }
  load() {}
  append(...xs) {
    for (const x of xs) {
      if (x == null) continue;
      if (typeof x === 'string') { this.children.push({ textContent: x, nodeType: 3 }); continue; }
      x.parentElement = this;
      this.children.push(x);
    }
  }
  insertBefore(n) { if (n && typeof n === 'object') { n.parentElement = this; this.children.unshift(n); } }
  after(...nodes) {
    if (!this.parentElement) return;
    const idx = this.parentElement.children.indexOf(this);
    const objs = nodes.filter(n => n && typeof n === 'object');
    for (const n of objs) n.parentElement = this.parentElement;
    if (idx >= 0) this.parentElement.children.splice(idx + 1, 0, ...objs);
    else this.parentElement.children.push(...objs);
  }
  replaceChildren(...xs) { this.children = []; this.append(...xs); }
  remove() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  setSelectionRange() {}
  cloneNode() { return new Elem(this.tagName); }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this.id = String(v); }
  getAttribute(k) { return this.attributes[k] ?? null; }
  removeAttribute(k) { delete this.attributes[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  removeEventListener() {}
  focus() {}
  scrollTo() {}
  scrollIntoView() {}
  closest() { return null; }
  contains() { return false; }
  getBoundingClientRect() { return { top: 0, left: 0, width: 320, height: 44 }; }
  _walk(pred, out = []) {
    for (const c of this.children) {
      if (!c || typeof c !== 'object') continue;
      if (pred(c)) out.push(c);
      if (typeof c._walk === 'function') c._walk(pred, out);
    }
    return out;
  }
  querySelectorAll(sel) {
    if (sel.startsWith('.')) {
      const cls = sel.slice(1);
      return this._walk(c => c.classList && c.classList.contains(cls));
    }
    if (sel === 'button') return this._walk(c => c.tagName === 'BUTTON');
    return [];
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

const byId = new Map();
for (const m of html.matchAll(/\bid=["']([^"']+)["']/g)) {
  if (!byId.has(m[1])) byId.set(m[1], new Elem('div', m[1]));
}
const shopTabBtn = new Elem('button');
shopTabBtn.className = 'hub-tab';
shopTabBtn.dataset.tab = 'shop';
const hostTabBtn = new Elem('button');
hostTabBtn.className = 'hub-tab';
hostTabBtn.dataset.tab = 'host';
const worldTabs = byId.get('worldTabs');
if (worldTabs) worldTabs.append(hostTabBtn, shopTabBtn);

const docEl = new Elem('html');
const bodyEl = new Elem('body');
const storage = new Map();

let shopUndoPayload = {
  available: false,
  reason: '该笔购买之后已有新的剧情、转赠或存档改动，请先撤回相关剧情后再试',
  item_name: '素银茶匙',
  price_paid: 28,
};
let curRev = 'rev-ui-fix-1';

const makeLivePayload = () => ({
  interaction_protocol: 3,
  state_version: curRev === 'rev-ui-fix-1' ? 3 : 4,
  save_epoch: 'ep-ui-fix',
  revision: curRev,
  world: {
    clock: { day: 1, time: '16:40', weekday: '周二' },
    location: '徐家主宅',
    sublocation: '二楼廊口',
    privacy: '半私密',
    cast: ['苏婉青'],
    presence: { '徐志北': '徐家主宅', '苏婉青': '徐家主宅' },
    interaction: { count: 3, actions: 3 },
    panels: ['[系统宿主] 积分 108 | 商业嗅觉 12 | 魅力 70 | 体力 47/100'],
    items: [],
    characters: [],
    host: { name: '徐志北', attributes: {} },
    policy: { locations: ['徐家主宅', '公司'] },
    progression: { stamina: 47, max_stamina: 100, points: 108, item_budget: 2, runtime: { phase: 'day', day: 1, time: '16:40', clock: { day: 1, time: '16:40' } }, costs: { A: 5, B: 10, C: 15 } },
    visual_assets: { scenes: {}, characters: {} },
    buffs: {},
    physiology: {},
  },
  history: [{
    id: 'seg-sub-1',
    sequence: 1,
    location: '徐家主宅',
    messages: [
      {
        kind: 'dialogue',
        speaker: '苏婉青',
        text: '那就劳烦老周了。｛没关系｜其实在意｝｛承邺外头忙着谈事，寄东西回宅里都只顾着撑面子｜接过茶匙时指尖却微微发颤，被你近在咫尺的温热气息笼罩着，心口还扑通跳个不停｝',
      },
    ],
    decision: { prompt: '此刻你打算？', options: [{ id: 'A', text: '继续' }] },
  }],
  playback: { segment_id: 'seg-sub-1', revealed: 1, total: 1, completed: true, bootstrap: false },
  has_older: false,
  bridge_connected: true,
  bridge: {},
  task: null,
});

const makeShopPayload = () => ({
  revision: curRev,
  save_epoch: 'ep-ui-fix',
  points: 108,
  host_biz: 12,
  max_depravity: 10,
  host_charm: 70,
  charm_discount: 1,
  concierge_biz_discount: 1,
  unlocked_grade: 'T2',
  items: [],
  dynamic_items: [],
  dynamic_count: 1,
  dynamic_limit: 30,
  recent: [],
  pending_proposals: [],
  can_transact: true,
  busy: false,
  shop_undo: shopUndoPayload,
});

let shopFetchCount = 0;
const sandbox = {
  console, setTimeout, clearTimeout, setInterval: () => 0, clearInterval: () => {},
  requestAnimationFrame: fn => fn(),
  cancelAnimationFrame: () => {},
  URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} },
  Blob: class {},
  location: { origin: 'http://127.0.0.1:5000', href: 'http://127.0.0.1:5000/' },
  navigator: { vibrate: () => {} },
  innerHeight: 800,
  matchMedia: () => ({ matches: false }),
  addEventListener: () => {},
  removeEventListener: () => {},
  localStorage: {
    getItem: k => storage.has(k) ? storage.get(k) : null,
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: k => storage.delete(k),
  },
  document: {
    hidden: false,
    documentElement: docEl,
    body: bodyEl,
    getElementById: id => byId.get(id) || null,
    createElement: tag => new Elem(tag),
    createElementNS: (_ns, tag) => new Elem(tag),
    createTextNode: txt => ({ nodeType: 3, textContent: String(txt) }),
    querySelectorAll: sel => (sel === '#worldTabs .hub-tab' || sel === '.hub-tab') ? [hostTabBtn, shopTabBtn] : [],
    querySelector: sel => (sel === '#worldTabs .hub-tab' || sel === '.hub-tab') ? shopTabBtn : null,
    addEventListener: () => {},
  },
  fetch: async url => {
    const u = String(url || '');
    const mkHdrs = () => ({ get: k => String(k).toLowerCase() === 'content-type' ? 'application/json' : '' });
    if (u.startsWith('/api/story/live')) {
      const lp = makeLivePayload();
      return { ok: true, status: 200, headers: mkHdrs(), json: async () => lp, text: async () => JSON.stringify(lp) };
    }
    if (u.startsWith('/api/story/shop')) {
      shopFetchCount += 1;
      const sp = makeShopPayload();
      return { ok: true, status: 200, headers: mkHdrs(), json: async () => sp, text: async () => JSON.stringify(sp) };
    }
    return { ok: true, status: 200, headers: mkHdrs(), json: async () => ({}), text: async () => '{}' };
  },
  EventSource: undefined, AbortController,
  Headers: typeof Headers !== 'undefined' ? Headers : class {},
  Response: typeof Response !== 'undefined' ? Response : class {},
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(voiceJs, ctx);
vm.runInContext(js, ctx);

const wait = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  await wait(80);
  // 1. Check subtext nodes: both SPAN (not RUBY/RT), short vs long classification, veil -> decode -> collapse
  const subs = byId.get('messages')._walk(c => c.classList && c.classList.contains('subtext-ruby'));
  assert.strictEqual(subs.length, 2, 'Expected 2 subtext nodes, got ' + subs.length + ' | status=' + byId.get('status').textContent + ' | msgs=' + byId.get('messages').textContent);
  for (const s of subs) {
    assert.strictEqual(s.tagName, 'SPAN', 'Subtext wrapper must be SPAN, got ' + s.tagName);
    const rt = s.querySelector('.subtext-rt');
    assert.ok(rt, 'Missing .subtext-rt child');
    assert.strictEqual(rt.tagName, 'SPAN', 'Subtext inner node must be SPAN, got ' + rt.tagName);
    assert.ok(s.classList.contains('is-veiled'), 'Expected initial veiled state in veil mode');
    assert.strictEqual(s.getAttribute('aria-expanded'), 'false');
  }
  assert.strictEqual(subs[0].classList.contains('is-long-subtext'), false, 'Short subtext must stay inline');
  assert.strictEqual(subs[1].classList.contains('is-long-subtext'), true, 'Long subtext must carry is-long-subtext');
  // Click long subtext to reveal -> then click again to collapse
  subs[1].onclick({ stopPropagation() {} });
  assert.strictEqual(subs[1].classList.contains('is-veiled'), false);
  assert.strictEqual(subs[1].classList.contains('is-decoded'), true);
  assert.strictEqual(subs[1].getAttribute('aria-expanded'), 'true');
  subs[1].onclick({ stopPropagation() {} });
  assert.strictEqual(subs[1].classList.contains('is-decoded'), false);
  assert.strictEqual(subs[1].getAttribute('aria-expanded'), 'false');

  // 2. Open World Hub dialog then switch to Shop tab with available=false + reason -> balance card MUST NOT display the stale reason
  byId.get('world').onclick();
  shopTabBtn.onclick();
  await wait(80);
  const pane = byId.get('worldContent');
  const balCard1 = pane.querySelector('.shop-balance-card');
  assert.ok(balCard1, 'Expected .shop-balance-card rendered');
  assert.strictEqual(shopFetchCount, 1, 'Expected 1 shop fetch before refresh, got ' + shopFetchCount);
  assert.strictEqual(balCard1.textContent.includes('该笔购买之后'), false, 'Stale shop_undo reason must not pollute balance card');
  const acts1 = balCard1.querySelector('.shop-balance-acts');
  assert.ok(acts1, 'Expected .shop-balance-acts wrapper');
  assert.strictEqual(acts1.querySelectorAll('button').length, 1, 'Only 查看行囊 expected when undo unavailable');

  // 3. Switch shop_undo to available=true (bump revision to refresh shop catalog) -> balance card renders undo + 查看行囊
  curRev = 'rev-ui-fix-2';
  shopUndoPayload = { available: true, reason: '', item_name: '素银茶匙', price_paid: 28, purchase_request_id: 'buy-1' };
  await byId.get('refresh').onclick();
  await wait(80);
  assert.ok(shopFetchCount >= 2, 'Expected refreshed shop fetch, got ' + shopFetchCount);
  const balCard2 = pane.querySelector('.shop-balance-card');
  const btns2 = balCard2.querySelector('.shop-balance-acts').querySelectorAll('button');
  assert.strictEqual(btns2.length, 2, 'Expected undo + bag buttons when undo available, got: ' + btns2.map(b => b.textContent).join(','));
  assert.ok(btns2[0].textContent.includes('撤销购买·素银茶匙'));
  console.log('SHOP_AND_SUBTEXT_UI_FIX_OK');
  process.exit(0);
})().catch(err => {
  console.error('SHOP_AND_SUBTEXT_UI_FIX_FAIL', err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            ['node', '-e', probe, str(REPO / 'main_template.html'), str(REPO / 'story_client.js'), str(REPO / 'voice_client.js')],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 0, f'Shop & Subtext UI fix probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}')
        self.assertIn('SHOP_AND_SUBTEXT_UI_FIX_OK', proc.stdout)


if __name__ == '__main__':
    unittest.main()


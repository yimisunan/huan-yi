import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp


def _setup_temp_root():
    tmp = tempfile.TemporaryDirectory(prefix='tmp_stage2_syn-')
    root = Path(tmp.name)
    (root / 'txt文件').symlink_to(ROOT / 'txt文件', target_is_directory=True)
    (root / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
    (root / 'data.json').write_text('{}', encoding='utf-8')
    st = save_store.default_state()
    ly = save_store.default_layers()
    save_store.save_bundle(root, st, ly)
    return tmp, root


def _bind_engine(root: Path):
    prev = (ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
    ic.BASE_DIR = str(root)
    ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
    ic.ITEM_FILE = str(root / save_store.RENDERED_ITEMS_PATH)
    ic.DATA_JSON_FILE = str(root / 'data.json')
    return prev


def _restore_engine(prev):
    ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = prev


def _files_snapshot(root: Path):
    store = rr.RoundStore(root)
    return store._files()


class Stage2SynergyAndTransparencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root = _setup_temp_root()
        self.prev_engine = _bind_engine(self.root)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        _restore_engine(self.prev_engine)
        self.tmp.cleanup()

    def test_01_recent_turns_pulse_and_defearized_stage2_prompt(self):
        history = [
            {
                'input': '替沈知韫送干毛巾和披肩，顺便探听公司并购分歧',
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '雨后阳台上她披肩滑落露出一截雪白香肩，体香扑面而来。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[cool, amused] 哟，志北什么时候也替妈操心公司的事了？'},
                ],
                'decision': {
                    'prompt': '她踩滑失衡朝你栽来，你怎么接？',
                    'options': [
                        {'id': 'A', 'text': '侧身推藤椅让她撑稳'},
                        {'id': 'B', 'text': '伸手扶住她手臂稳住重心'},
                        {'id': 'C', 'text': '顺势把她接进怀里'},
                    ],
                },
            },
            {
                'input': '稳稳托住她手臂，顺手帮她把滑落的披肩拢回肩头',
                'messages': [
                    {'kind': 'action', 'speaker': '沈知韫', 'text': '她耳根泛红微微喘息，低头掩饰方才的狼狈。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[flustered] 行了，扶稳就行，手别老搭在肩上。'},
                ],
                'decision': {'prompt': '气氛微妙拉近，你接下来打算？', 'options': [{'id': 'A', 'text': '进屋泡茶'}]},
            },
        ]
        brief = sc._build_prev_turn_brief(history)
        self.assertIsNotNone(brief)
        self.assertIn('recent_turns', brief)
        self.assertEqual(len(brief['recent_turns']), 2)
        self.assertIn('beat', brief['recent_turns'][0])
        self.assertIn('hook', brief['recent_turns'][0])
        self.assertNotIn('[cool, amused]', brief['recent_turns'][0]['beat'])

        st, _, _ = save_store.load_bundle(self.root)
        mem_txt = (self.root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8')
        spec = sc.build_settlement_spec(
            self.root,
            {'location': '徐家主宅', 'cast': ['沈知韫'], 'intimate': st['intimate'], 'panels': st['panels']},
            {'text': ''},
            '进屋泡茶顺便再探并购底价',
            {'option_id': 'A', 'text': '进屋泡茶'},
            None,
            '',
            {'kind': 'action', 'total': 2},
            {'clock': {'day': 1, 'time': '16:40'}, 'memory_round': 1, 'phase': 'ready'},
            mem_txt,
            sp.resolution_policy('action', 'A', intimate_mode=False),
            {},
            {},
            history=history,
        )
        sys_p = spec['system_prompt']
        self.assertLess(len(sys_p), 12000)
        self.assertIn('分类与事实解耦', sys_p)
        self.assertIn('【三层判标】', sys_p)
        self.assertIn('prev_turn_brief', spec['user_context'])
        self.assertEqual(len(spec['user_context']['prev_turn_brief']['recent_turns']), 2)

    def test_02_intimate_a_allowed_and_fixed_option_soft_downgrade(self):
        # 1. Daily fixed A with C烈度_轻度 is softly downgraded to 心理破冰_暧昧试探 (no RoundError crash!)
        st, ly, _ = save_store.load_bundle(self.root)
        st['panels']['沈知韫']['羞耻'] = 95
        st['intimate']['scene_active'] = False
        save_store.save_bundle(self.root, st, ly)
        files = _files_snapshot(self.root)

        body_daily = {
            'request_id': 'req-soft-daily',
            'selection': {'option_id': 'A', 'segment_id': 's1'},
            'input': '递茶时指尖微顿调侃一句',
            'operation': None,
            'messages': [
                {'kind': 'action', 'speaker': '沈知韫', 'text': '徐志北轻吻沈知韫的唇角，耳根泛红微微一颤。'},
            ],
            'audit': {'reservation': {'status': 'held', 'quote': {'kind': 'action', 'before': 100, 'total': 2}}},
            'resolution': {
                'category': 'A',
                'basis': '日常A档选项但出现香艳失态',
                'clock': {'day': 1, 'time': '16:40', 'basis': '对话推进5分钟'},
                'events': [
                    {'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_轻度'], 'evidence': '徐志北轻吻沈知韫的唇角，耳根泛红微微一颤。'},
                ],
                'memory': {'fact': '阳台上沈知韫踩滑失态。', 'anchor_ops': [], 'chronicle_digest': ''},
                'conditions': {
                    'intensity': 'A', 'effective_progress': True, 'scene': '徐家主宅',
                    'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
                },
                'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                'task': None,
                'items': [],
            },
        }
        parsed_daily = sp.resolution(self.root, files, body_daily)
        self.assertNotIn('沈知韫', parsed_daily['events']['shame_events'])
        self.assertTrue(any('已调整「C烈度_轻度」' in a['text'] for a in parsed_daily['soft_adjustments']))

        # 2. Intimate fixed A allows C烈度_轻度 directly, and softly downgrades C烈度_中度 -> C烈度_轻度
        st['intimate']['scene_active'] = True
        save_store.save_bundle(self.root, st, ly)
        files_int = _files_snapshot(self.root)
        body_int = json.loads(json.dumps(body_daily))
        body_int['resolution']['events'] = [
            {'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_中度'], 'evidence': '徐志北轻吻沈知韫的唇角，耳根泛红微微一颤。'},
        ]
        parsed_int = sp.resolution(self.root, files_int, body_int)
        self.assertEqual(parsed_int['events']['shame_events']['沈知韫'], ['C烈度_轻度'])
        self.assertTrue(any('已调整「C烈度_中度」' in a['text'] for a in parsed_int['soft_adjustments']))

    def test_03_narrowed_orgasm_fallback_and_scoped_body_acts(self):
        # Single DS_04 / mid C without explicit orgasm tag NO LONGER blindly adds orgasm
        st, ly, _ = save_store.load_bundle(self.root)
        st['panels']['苏婉青']['欲望'] = 65
        st['panels']['苏婉青']['高潮'] = 20
        st['panels']['苏婉青']['羞耻'] = 48
        save_store.save_bundle(self.root, st, ly)

        notes_light = []
        res_light = ic.process_desire_stamina_system(
            {'苏婉青': [ic._event_tag('DS_04')]},
            ic.MEMORY_FILE,
            active_cast=['苏婉青'],
            intimate_active=True,
            calc_notes_out=notes_light,
        )
        self.assertEqual(res_light['苏婉青']['高潮'], 20, 'Single DS_04 should NOT blindly inject fallback orgasm')

        # Heavy C without explicit orgasm tag STILL safely triggers fallback (+20 base) AND records calc_note
        notes_heavy = []
        res_heavy = ic.process_desire_stamina_system(
            {},
            ic.MEMORY_FILE,
            active_cast=['苏婉青'],
            shame_events={'苏婉青': [ic._event_tag('SHAME_04')]},
            intimate_active=True,
            calc_notes_out=notes_heavy,
        )
        self.assertGreater(res_heavy['苏婉青']['高潮'], 20)
        self.assertTrue(any('漏标保底' in n['text'] for n in notes_heavy), notes_heavy)

        # Daily non-intimate turn does NOT blindly regex-infer body_acts from light C or prose mention
        prose_foot = '她黑丝勾住鞋尖轻蹭脚踝，白嫩的足弓晃人眼。'
        inferred_daily = ic.infer_body_acts_from_prose(
            prose_foot,
            {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}},
            explicit_acts=None,
            intimate_active=False,
        )
        self.assertEqual(inferred_daily, {})

        # Explicit Stage 2 body_acts is respected when prose names the heroine in a confirmed touch
        prose_foot_named = '沈知韫黑丝勾住鞋尖轻蹭你脚踝，白嫩的足弓晃人眼。'
        inferred_explicit = ic.infer_body_acts_from_prose(
            prose_foot_named,
            {'shame_events': {}, 'ds_events': {}},
            explicit_acts={'沈知韫': ['foot']},
            intimate_active=False,
        )
        self.assertEqual(inferred_explicit, {'沈知韫': ['foot']})

    def test_04_softened_homogeneity_decay_never_zeroes_out(self):
        st, ly, _ = save_store.load_bundle(self.root)
        st['panels']['沈知韫']['羞耻'] = 80
        st['panels']['沈知韫']['堕落'] = 0
        st['panels']['沈知韫']['被动'] = 0
        save_store.save_bundle(self.root, st, ly)

        # Round 2 same-tier C: ×0.7 (SHAME_04 non-first base -4 -> -3)
        notes_r2 = []
        res_r2 = ic.process_shame_system(
            {'沈知韫': [ic._event_tag('SHAME_04'), ic._event_tag('SHAME_15')]},
            ic.MEMORY_FILE,
            calc_notes_out=notes_r2,
        )
        self.assertEqual(res_r2['沈知韫'], 77)
        self.assertTrue(any('×0.7' in n['text'] for n in notes_r2), notes_r2)

        # Round 3+ same-tier C: ×0.4 with floor -1 (NEVER 0!)
        notes_r3 = []
        res_r3 = ic.process_shame_system(
            {'沈知韫': [ic._event_tag('SHAME_01'), ic._event_tag('SHAME_16')]},
            ic.MEMORY_FILE,
            calc_notes_out=notes_r3,
        )
        self.assertEqual(res_r3['沈知韫'], 79, 'Round 3 homogeneity must retain floor -1, never 0')
        self.assertTrue(any('保底-1' in n['text'] for n in notes_r3), notes_r3)

    def test_05_warm_daily_no_silent_aff_and_calc_notes_transparency(self):
        st, ly, _ = save_store.load_bundle(self.root)
        st['panels']['系统宿主']['魅力'] = 95
        st['panels']['系统宿主']['商业嗅觉'] = 100
        st['panels']['沈知韫']['好感'] = 82
        st['panels']['沈知韫']['羞耻'] = 95
        save_store.save_bundle(self.root, st, ly)

        # 1. Warm daily host event WITHOUT affection_events no longer silently adds +1 affection
        ev_meta1 = ic.apply_story_events(
            {'host_events': [ic._event_tag('HOST_05')]},
            None,
            1,
            active_cast=['沈知韫'],
            action_category='A',
            effective_progress=True,
        )
        st1, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st1['panels']['沈知韫']['好感'], 82)
        self.assertTrue(any('日常温馨' in n['text'] for n in ev_meta1['calc_notes']), ev_meta1['calc_notes'])

        # 2. Affection + charm 95 + coy gate rejection + biz overflow all emit structured calc_notes without leaking raw resentment number
        st1['npc_mind']['沈知韫']['resentment'] = 35
        save_store.save_bundle(self.root, st1, ly)
        ev_meta2 = ic.apply_story_events(
            {
                'host_events': [ic._event_tag('HOST_09')],
                'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_03'), ic._event_tag('AFFECTION_12')]},
                'shame_events': {'沈知韫': [ic._event_tag('SHAME_01')]},
            },
            None,
            1,
            active_cast=['沈知韫'],
            action_category='C',
            effective_progress=True,
            initiated=['沈知韫'],
        )
        texts = [n['text'] for n in ev_meta2['calc_notes']]
        self.assertTrue(any('欲拒还迎未生效' in t and '心防芥蒂较深' in t for t in texts), texts)
        self.assertFalse(any('35≥30' in t or '裂痕(' in t for t in texts), texts)
        self.assertTrue(any('深局棋手' in t for t in texts), texts)
        self.assertTrue(any('商业嗅觉满100溢出折算' in t for t in texts), texts)

    def test_06_frontend_client_contains_transparent_receipt_sections(self):
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        css_txt = (ROOT / 'story_client.css').read_text(encoding='utf-8')
        self.assertIn('settlement-events-block', js_txt)
        self.assertIn('settlement-calc-block', js_txt)
        self.assertIn('来源与计算', js_txt)
        self.assertIn('本幕触发', js_txt)
        self.assertIn('.settlement-calc-block', css_txt)
        self.assertIn('.settlement-details p.is-positive', css_txt)


if __name__ == '__main__':
    unittest.main()

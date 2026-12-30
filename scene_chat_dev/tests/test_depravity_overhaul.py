#!/usr/bin/env python3
"""Comprehensive regression suite for 「堕落」属性全链路改造 (P0 + P1 + P2)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'scene_chat_dev/tests') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))

from test_interaction import fixture
import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _bind_engine(root: Path):
    prev = (ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
    ic.BASE_DIR = str(root)
    ic.DATA_DIR = str(root / '存档')
    ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
    ic.ITEM_FILE = str(root / save_store.RENDERED_ITEMS_PATH)
    ic.DATA_JSON_FILE = str(root / 'data.json')
    return prev


def _restore_engine(prev):
    ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = prev


def _files_snapshot(root: Path):
    files = {p: (root / p).read_bytes() for p in rr.FILES if (root / p).is_file()}
    for extra in ('data.json', save_store.SAVE_STATE_PATH, save_store.MEMORY_LAYERS_PATH, save_store.RECENT_PLAYBACK_PATH):
        fp = root / extra
        if fp.is_file():
            files[extra] = fp.read_bytes()
    return files


def _make_facts(messages, cast, *, category='C', intimate=True):
    facts = ic.action_facts(messages, cast)
    sp._relation_facts(messages, cast, cast, facts)
    for row in facts:
        if row.get('kind') == 'touch' and row.get('result') == 'confirmed':
            row['eligible'] = ic.permitted_contact(row, category, intimate)
    return facts


class DepravityOverhaulTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = fixture(Path(self._tmp.name) / 'proj')
        self._prev = _bind_engine(self.root)

    def tearDown(self):
        _restore_engine(self._prev)
        self._tmp.cleanup()

    def _load(self):
        return save_store.load_bundle(self.root)

    def _save(self, st, ly, rc):
        save_store.save_bundle(self.root, st, ly, rc)

    # 1. P0-1: WAL bypass fix + calc_notes + one-shot just_unlocked_depravity_caps lifecycle
    def test_01_wal_isolation_calc_notes_and_oneshot_unlock_transition(self):
        st, ly, rc = self._load()
        st['panels']['沈知韫']['堕落'] = 28
        st['panels']['沈知韫']['羞耻'] = 70
        st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 30
        self._save(st, ly, rc)

        # Direct call WITH caps_out must NOT mutate disk (prevents WAL bypass on outer rollback)
        caps_out = {}
        notes = []
        trans = {}
        out = ic.process_depravity_system(
            {'沈知韫': [ic._event_tag('DEPRAVITY_04')]},
            ic.MEMORY_FILE,
            unlocked_caps={'沈知韫': 30},
            caps_out=caps_out,
            calc_notes_out=notes,
            unlocked_transitions_out=trans,
        )
        self.assertEqual(out.get('沈知韫'), 33)
        self.assertEqual(caps_out.get('沈知韫'), 60)
        self.assertEqual(trans.get('沈知韫'), {'from': 30, 'to': 60})
        self.assertTrue(any('突破 30 阶梯锁' in n['text'] for n in notes))
        st_disk, _, _ = self._load()
        self.assertEqual(
            st_disk['mechanics']['depravity_unlocked_caps']['沈知韫'], 30,
            'passing caps_out must NOT directly write save_bundle to disk!',
        )

        # Cap clamp emits clear calc_note
        clamp_notes = []
        out_clamp = ic.process_depravity_system(
            {'沈知韫': [ic._event_tag('DEPRAVITY_08')]},
            ic.MEMORY_FILE,
            unlocked_caps={'沈知韫': 30},
            caps_out={},
            calc_notes_out=clamp_notes,
        )
        self.assertEqual(out_clamp.get('沈知韫'), 30)
        self.assertTrue(any('30 阶梯死锁上限' in n['text'] for n in clamp_notes))

        # Full apply_story_events persists cap + just_unlocked_depravity_caps, then next paid action clears one-shot
        res1 = ic.apply_story_events(
            {'depravity_events': {'沈知韫': [ic._event_tag('DEPRAVITY_04')]}},
            None, 1,
            active_cast=['沈知韫'],
            action_category='C',
        )
        self.assertTrue(any('突破 30 阶梯锁' in n['text'] for n in res1['calc_notes']))
        st1, _, _ = self._load()
        self.assertEqual(st1['mechanics']['depravity_unlocked_caps']['沈知韫'], 60)
        self.assertEqual(st1['mechanics']['just_unlocked_depravity_caps'].get('沈知韫'), {'from': 30, 'to': 60})
        # Shame clamped immediately to 100 - int(33 * 0.6) = 81 -> 70 stays 70; bump dep=60 test shame clamp below

        # Non-action (category=None/SYSTEM) preserves one-shot transition
        ic.apply_story_events({}, None, 2, active_cast=['沈知韫'], action_category='SYSTEM')
        st_sys, _, _ = self._load()
        self.assertEqual(st_sys['mechanics']['just_unlocked_depravity_caps'].get('沈知韫'), {'from': 30, 'to': 60})

        # Next paid action clears one-shot transition
        ic.apply_story_events({}, None, 3, active_cast=['沈知韫'], action_category='A')
        st2, _, _ = self._load()
        self.assertEqual(st2['mechanics']['just_unlocked_depravity_caps'], {})

    # 2. P0-2: Active breakthrough natural prose positive & strict negative boundary matrix
    def test_02_breakthrough_natural_prose_positive_and_negative_guards(self):
        tag30 = ic._event_tag('DEPRAVITY_04')

        pos_action_cases = [
            ('沈知韫', 'action', '沈知韫主动吻住了徐志北的唇。'),
            ('沈知韫', 'action', '沈知韫反手锁上门，踮脚吻住徐志北的唇。'),
            ('苏婉青', 'action', '苏婉青俯身跨坐到徐志北腿上，握住我的手按向自己胸口。'),
            ('徐念薇', 'action', '徐念薇牵起徐志北的手按向自己发烫的锁骨。'),
            ('沈知韫', 'dialogue', '把门反锁吧，我要你现在就碰我。'),
            ('沈知韫', 'dialogue', '志北，别停，现在就吻我。'),
            ('苏婉青', 'dialogue', '今晚由我来带，你别动。'),
        ]
        for who, kind, txt in pos_action_cases:
            msgs = [{'kind': kind, 'speaker': who, 'text': txt}]
            facts = _make_facts(msgs, [who], category='C', intimate=True)
            admitted = sp._admit_tags(ic, [tag30], who, txt, facts, 'C', True)
            self.assertEqual(admitted, [tag30], f'Expected breakthrough allowed for: {txt} (facts={facts})')

        neg_cases = [
            ('沈知韫', 'action', '沈知韫没有主动吻住徐志北的唇。'),
            ('沈知韫', 'action', '沈知韫主动扣住我的手腕制止我。'),
            ('沈知韫', 'action', '沈知韫脚下一滑没站稳跌进徐志北怀里，急忙扶稳他的手臂。'),
            ('沈知韫', 'action', '我轻吻了沈知韫的唇瓣。'),
            ('沈知韫', 'dialogue', '难道你想让我现在吻你吗？'),
            ('沈知韫', 'dialogue', '我不想吻你，别碰我。'),
            ('沈知韫', 'dialogue', '如果我说我想吻你，你会怎么想。'),
            ('沈知韫', 'dialogue', '下次再说吧，以后会换个节奏。'),
        ]
        for who, kind, txt in neg_cases:
            msgs = [{'kind': kind, 'speaker': who, 'text': txt}]
            facts = _make_facts(msgs, [who], category='C', intimate=True)
            admitted = sp._admit_tags(ic, [tag30], who, txt, facts, 'C', True)
            self.assertEqual(admitted, [], f'Expected breakthrough BLOCKED for: {txt} (facts={facts})')

        # Sobriety (heavy drunk) / fatigue hard gates in _gate_relations still hold; mild tipsy no longer hard-blocks
        st, _, _ = self._load()
        st['panels']['沈知韫']['堕落'] = 28
        txt = '沈知韫主动吻住了徐志北的唇。'
        msgs = [{'kind': 'action', 'speaker': '沈知韫', 'text': txt}]
        facts = _make_facts(msgs, ['沈知韫'], category='C', intimate=True)

        def _make_heavy_drunk(s):
            s['intimate']['tipsy_turns']['沈知韫'] = 3
            s['panels']['沈知韫']['体力'] = 30
            s.setdefault('buffs', {}).setdefault('actors', {})['沈知韫'] = [
                {'name': '烈酒', 'modifier': 'wine', 'turns': 2}
            ]

        for label, mutator in (
            ('heavy_drunk', _make_heavy_drunk),
            ('low_stamina', lambda s: s['panels']['沈知韫'].__setitem__('体力', 15)),
        ):
            st_c = json.loads(json.dumps(st))
            mutator(st_c)
            grp = {'affection_events': {}, 'depravity_events': {'沈知韫': [tag30]}, 'shame_events': {}, 'ds_events': {}}
            sp._gate_relations(ic, grp, facts, st_c, 'C', True, [])
            self.assertNotIn(tag30, grp['depravity_events'].get('沈知韫', []), f'{label} must block breakthrough')

        st_mild = json.loads(json.dumps(st))
        st_mild['intimate']['tipsy_turns']['沈知韫'] = 1
        grp_mild = {'affection_events': {}, 'depravity_events': {'沈知韫': [tag30]}, 'shame_events': {}, 'ds_events': {}}
        sp._gate_relations(ic, grp_mild, facts, st_mild, 'C', True, [])
        self.assertIn(tag30, grp_mild['depravity_events'].get('沈知韫', []), 'mild tipsy without blackout must allow sober breakthrough')

    # 3. P0-2 & P0-3: Tightening DEPRAVITY_01/02/07/08/10 + DEPRAVITY_03 catalog/budget strip + breakthrough priority
    def test_03_tighten_loose_tags_and_budget_priority(self):
        tags5 = [
            ic._event_tag('DEPRAVITY_01'),
            ic._event_tag('DEPRAVITY_02'),
            ic._event_tag('DEPRAVITY_07'),
            ic._event_tag('DEPRAVITY_08'),
            ic._event_tag('DEPRAVITY_10'),
        ]
        # Mundane tea prose MUST reject all 5
        tea = '沈知韫在客厅里喝了一口温茶，平静地翻看文件。'
        facts_tea = _make_facts([{'kind': 'narration', 'speaker': '', 'text': tea}], ['沈知韫'], category='A', intimate=False)
        self.assertEqual(sp._admit_tags(ic, tags5, '沈知韫', tea, facts_tea, 'A', False), [])

        # Solo resting prose MUST reject DEPRAVITY_10 (parity with DS_18)
        solo_calm = '苏婉青独自在卧室里靠着床头缓了口气，整理好裙摆。'
        facts_calm = _make_facts([{'kind': 'narration', 'speaker': '', 'text': solo_calm}], ['苏婉青'], category='A', intimate=False)
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_10')], '苏婉青', solo_calm, facts_calm, 'A', False), [])

        # Real positive evidence admits each of the 5
        t01 = '她无处可躲，滚烫精液灌满口腔，被迫将口中热液一点点吞咽下去。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_01')], '苏婉青', t01, [], 'C', True), [ic._event_tag('DEPRAVITY_01')])
        t01_neg = '她偏过脸把口中白浊吐掉，绝不吞咽。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_01')], '苏婉青', t01_neg, [], 'C', True), [])

        t02 = '徐承邺突然打来查岗视频，苏婉青压着滚烫喘息在阴影下仍任由他继续。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_02')], '苏婉青', t02, [], 'C', True), [ic._event_tag('DEPRAVITY_02')])

        t07 = '沈知韫顺手反锁房门，低声叮嘱这件事绝不能让徐承邺知道。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_07')], '沈知韫', t07, [], 'A', False), [ic._event_tag('DEPRAVITY_07')])

        t08 = '在他的近距离压迫下，沈知韫理智松动，半推半就放弃抵抗软了下来。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_08')], '沈知韫', t08, [], 'C', True), [ic._event_tag('DEPRAVITY_08')])

        t10 = '夜深独处时苏婉青咬着指节，指尖探进裙底抚慰自己直到微微发颤。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_10')], '苏婉青', t10, [], 'A', False), [ic._event_tag('DEPRAVITY_10')])

        # v2 catalog excludes DEPRAVITY_03 (engine-derived)
        cat_v2 = sc.compile_event_catalog(ROOT, live_mode=True, settlement_policy='v2')
        self.assertNotIn(ic._event_tag('DEPRAVITY_03'), cat_v2.get('depravity_events', []))

        # _cap_turn_tags keeps breakthrough ahead of regular tags
        tag30 = ic._event_tag('DEPRAVITY_04')
        grouped = {
            'shame_events': {'沈知韫': ['C烈度_深度', '羞耻_心理破冰']},
            'affection_events': {'沈知韫': ['基础安抚', '情感共振_深度交心']},
            'depravity_events': {'沈知韫': ['堕落_防线失守', '堕落_背德共谋', tag30]},
            'ds_events': {'沈知韫': ['刺激_物理', '高潮_中度累积']},
        }
        grades = {(g, '沈知韫', t): 'A' for g, m in grouped.items() for t in m['沈知韫']}
        sp._cap_turn_tags(ic, grouped, grades, [], limit=6)
        self.assertIn(tag30, grouped['depravity_events']['沈知韫'])

    # 4. P1-4: Stage 1 Zone 2 depth tiers (25 vs 45 vs 65 vs 95), Q2 guardrail, widened near-lock & one-shot cue
    def test_04_stage1_zone2_depth_tiers_q2_lock_near_lock_and_oneshot(self):
        def _brief(dep, cap, aff=75, shame=30, just_unlock=None, intimate=False):
            st, _, _ = self._load()
            st['panels']['沈知韫'].update({'好感': aff, '堕落': dep, '羞耻': shame, '欲望': 40, '体力': 90})
            st['mechanics']['depravity_unlocked_caps']['沈知韫'] = cap
            st['mechanics']['just_unlocked_depravity_caps'] = just_unlock or {}
            st['intimate']['scene_active'] = intimate
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            view = ir.view(rr.RoundStore(self.root))
            view['panels'] = st['panels']
            view['mechanics'] = st['mechanics']
            view['intimate'] = st['intimate']
            view['cast'] = ['沈知韫']
            return sc.compile_state_qualitative_brief(view, '', root=self.root)

        b25 = _brief(25, 30)
        b45 = _brief(45, 60)
        b65 = _brief(65, 90)
        b95 = _brief(95, 100)
        self.assertEqual(len({b25, b45, b65, b95}), 4, '25/45/65/95 Zone 2 briefs MUST all be distinct!')
        self.assertIn('【破一锁·壳裂习性】', b45)
        self.assertIn('【破二锁·深渊成瘾】', b65)
        self.assertIn('【破三锁·终局共毁】', b95)
        # Widened cap-5 near-lock cue visible even in daily non-intimate private scene (no bare digits)
        self.assertIn('阶段临界边缘', b25)
        self.assertNotIn('25/30', b25)
        # Q2 low-affection high-depravity cold guardrail
        b_q2 = _brief(95, 100, aff=30)
        self.assertIn('【低好感沉沦锁】', b_q2)
        # One-shot breakthrough resonance cue
        b_just = _brief(35, 60, just_unlock={'沈知韫': {'from': 30, 'to': 60}})
        self.assertIn('【刚破首道心锁·余震过渡】', b_just)

    # 5. P1-5: Late-game mechanics (60+/90+ habitual seepage, acute_shame transfer, 90+ bt_floor, scale_wager, relation_options)
    def test_05_late_game_mechanics_and_scale_wager_and_relation_options(self):
        # 5a. Habitual seepage at dep>=60 (even with low aff=35) requires real stimulus source
        st, ly, rc = self._load()
        st['panels']['沈知韫'].update({'好感': 35, '羞耻': 60, '堕落': 65, '欲望': 20, '体力': 90})
        st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 90
        self._save(st, ly, rc)
        notes_seep = []
        res_seep = ic.process_desire_stamina_system(
            {'沈知韫': [ic._event_tag('DS_01')]}, ic.MEMORY_FILE,
            privacy='locked_private', active_cast=['沈知韫'], calc_notes_out=notes_seep,
        )
        # DS_01 (+3) + habitual dep>=60 seepage (+2) = 25
        self.assertEqual(res_seep['沈知韫']['欲望'], 25)
        self.assertTrue(any('深渊易感体质' in n['text'] for n in notes_seep))

        # 5b. Acute shame pleasure transfer amplification at dep=95 vs dep=10
        st['panels']['沈知韫'].update({'好感': 40, '羞耻': 40, '堕落': 10, '欲望': 30, '体力': 90})
        self._save(st, ly, rc)
        r_low = ic.process_desire_stamina_system(
            {'沈知韫': [ic._event_tag('DS_01')]}, ic.MEMORY_FILE,
            privacy='locked_private', active_cast=['沈知韫'], acute_shame_map={'沈知韫': 60},
        )['沈知韫']['欲望']
        st['panels']['沈知韫'].update({'堕落': 95, '欲望': 30})
        st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 100
        self._save(st, ly, rc)
        r_high = ic.process_desire_stamina_system(
            {'沈知韫': [ic._event_tag('DS_01')]}, ic.MEMORY_FILE,
            privacy='locked_private', active_cast=['沈知韫'], acute_shame_map={'沈知韫': 60},
        )['沈知韫']['欲望']
        self.assertGreater(r_high, r_low, 'dep=95 must amplify acute_shame desire transfer + habitual seepage')

        # 5c. dep>=90 lowers bt_floor by 5 (normal charm=70 bt_floor 70 -> 65)
        st['panels']['沈知韫'].update({'堕落': 92, '欲望': 66, '体力': 90})
        self._save(st, ly, rc)
        r_bt = ic.process_desire_stamina_system(
            {'沈知韫': [ic._event_tag('DS_01'), ic._event_tag('DS_06')]}, ic.MEMORY_FILE,
            host_charm=70, privacy='locked_private', active_cast=['沈知韫'],
        )['沈知韫']['欲望']
        self.assertEqual(r_bt, 100, 'dep>=90 must lower bt_floor from 70 to 65 so desire=66 breaks through to 100')

        # 5d. scale_wager curve extends smoothly from 48 to 100
        st['panels']['系统宿主']['魅力'] = 70
        st['panels']['沈知韫'].update({'好感': 55, '羞耻': 60, '被动': 0, '欲望': 20})
        st['presence']['沈知韫']['location'] = st['presence']['徐志北']['location']
        st['intimate']['present_actors'] = ['沈知韫']
        scores = {}
        for dv in (48, 64, 96):
            st['panels']['沈知韫']['堕落'] = dv
            st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 100
            ev = sw.build_wager_preview(st, action='强硬施压逼近沈知韫', selection={'option_id': 'C'})
            self.assertTrue(ev.get('triggered'), ev)
            scores[dv] = ev['effective_score']
        self.assertGreater(scores[64], scores[48])
        self.assertGreater(scores[96], scores[64])
        self.assertEqual(scores[96] - scores[48], 6)

        # 5e. relation_options adds break_lock_nudge at cap-5 and keeps revisit/vary/plan/custom keys
        tp = ic.compute_tension_profile('沈知韫', cur_aff=75, cur_shame=40, cur_des=40, cur_dep=26, cur_sta=90, privacy='locked_private', control=20)
        ro = ic.relation_options(
            '沈知韫', tp, affection=75, shame=40, depravity=26, passive=3, energy=90,
            privacy='locked_private', room=['徐志北', '沈知韫'], mind={},
            mechanics={'depravity_unlocked_caps': {'沈知韫': 30}}, intimate={}, desire=40,
        )
        ids = {o['id'] for o in ro['options']}
        self.assertIn('break_lock_nudge', ids)

    # 6. Legacy Schema v4 normalization & malformed just_unlocked_depravity_caps guard
    def test_06_schema_v4_compat_and_sanitization(self):
        st, _, _ = self._load()
        st['mechanics'].pop('just_unlocked_depravity_caps', None)
        norm1 = save_store.normalize_state(st)
        self.assertEqual(norm1['mechanics']['just_unlocked_depravity_caps'], {})

        st['mechanics']['just_unlocked_depravity_caps'] = {
            '沈知韫': {'from': 30, 'to': 60},
            '苏婉青': {'from': 30, 'to': 100},  # invalid skip
            '徐承邺': {'from': 30, 'to': 60},   # invalid actor
        }
        norm2 = save_store.normalize_state(st)
        self.assertEqual(norm2['mechanics']['just_unlocked_depravity_caps'], {'沈知韫': {'from': 30, 'to': 60}})

    # 7. P2-6 & P2-7: World beats (min_depravity 35/65) + Voice Director high-depravity private dual-mask cues
    def test_07_world_beats_and_voice_director_dual_mask(self):
        wb = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        beats = wb.get('beats') or []
        by_id = {b['id']: b for b in beats if isinstance(b, dict) and b.get('id')}
        expected = [
            ('BEAT-T3-EROTIC-SHEN-DEP35-LOCKDOOR', 35),
            ('BEAT-T3-EROTIC-SHEN-DEP65-DUALMASK', 65),
            ('BEAT-T3-EROTIC-SU-DEP35-RINGOFF', 35),
            ('BEAT-T3-EROTIC-SU-DEP65-CALLCOMPLICIT', 65),
            ('BEAT-T3-EROTIC-WEI-DEP35-STUDIOKEY', 35),
            ('BEAT-T3-EROTIC-WEI-DEP65-ABYSSBOUND', 65),
        ]
        for bid, min_dep in expected:
            self.assertIn(bid, by_id)
            self.assertEqual(by_id[bid].get('min_depravity'), min_dep)

        panels = {
            '沈知韫': {'堕落': 68, '体力': 85, '欲望': 30},
            '苏婉青': {'堕落': 95, '体力': 80, '欲望': 20},
            '徐念薇': {'堕落': 92, '体力': 25, '欲望': 20},  # fatigued -> suppressed
        }
        # Open public suppresses dual-mask voice cues
        self.assertEqual(
            vd.build_heroine_depravity_voice_tiers(panels, ['沈知韫', '苏婉青', '徐念薇'], privacy='open_public', intimate_active=False),
            {},
        )
        # Private scene activates 68 (deep) & 95 (terminal), suppresses fatigued 25
        tiers = vd.build_heroine_depravity_voice_tiers(panels, ['沈知韫', '苏婉青', '徐念薇'], privacy='locked_private', intimate_active=False)
        self.assertEqual(tiers['沈知韫']['tier'], 'deep')
        self.assertEqual(tiers['苏婉青']['tier'], 'terminal')
        self.assertNotIn('徐念薇', tiers)
        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '门已经锁上了。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, depravity_tiers=tiers))
        sys_p, user_j = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free', depravity_tiers=tiers)
        user_obj = json.loads(user_j)
        self.assertIn('沈知韫', user_obj.get('depravity_cues', {}))
        self.assertNotIn('68', user_obj['depravity_cues']['沈知韫'])

    # 8. Static prompt headroom check (must stay strictly under guardrails and <= 10,464 Stage 2 baseline)
    def test_08_static_prompt_headroom_no_bloat(self):
        st, _, _ = self._load()
        mem_txt = (self.root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8')
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        z1 = sc.build_zone1_scene(ROOT, {**st, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '公司'},
                                  ['沈知韫', '苏婉青', '徐念薇'], (), mem_txt, mode='dual_stream_v2')
        proj = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        spec = sc.build_settlement_spec(
            ROOT, st, proj, text='测试', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_txt, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        s2_len = len(spec['system_prompt'])
        self.assertLess(len(z0), 8500)
        self.assertLess(len(z1), 6400)
        self.assertLess(s2_len, 10600)
        self.assertLessEqual(s2_len, 10464, f'Stage 2 static prompt grew beyond 10464 baseline: {s2_len}')


if __name__ == '__main__':
    unittest.main(verbosity=2)

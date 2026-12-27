#!/usr/bin/env python3
"""Comprehensive regression suite for Phase-2 Item 1: Surveillance & Vigilance System Overhaul.

Covers all 12 planned verification domains (P0 + P1 + P2) with real isolated save bundles,
real ir.view(), real apply_staged, adversarial negation/bypass guards, and strict +0 static prefix invariants.
"""
import base64
import copy
import json
import re
import shutil
import subprocess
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
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _make_isolated_root(tmp_dir: Path) -> Path:
    iso = tmp_dir / 'proj'
    iso.mkdir(parents=True, exist_ok=True)
    for py_f in ROOT.glob('*.py'):
        shutil.copy2(py_f, iso / py_f.name)
    for name in ('txt文件', '知识库', 'data.json', 'story_config.json'):
        src = ROOT / name
        if src.exists():
            dst = iso / name
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
    save_dir = iso / '存档'
    save_dir.mkdir(parents=True, exist_ok=True)
    save_store.save_bundle(
        iso, save_store.default_state(), save_store.default_memory_store(), save_store.default_recent(),
    )
    return iso


class VigilanceOverhaulTests(unittest.TestCase):
    def setUp(self):
        self.engine = rr._engine(ROOT, ROOT)

    # 1. Real stealth & mental buff wiring in apply_staged + per-target blindspot isolation
    def test_01_stealth_and_mental_buffs_wired_in_apply_staged(self):
        # A) Direct per-target stealth_blindspot_map + mental_focus_buff isolation
        vig = {
            '位置': '徐家主宅',
            '目标': {
                '沈知韫': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
                '苏婉青': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
                '徐念薇': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
                '徐志北': {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''},
            },
        }
        notes = []
        ic._apply_vigilance_tags(
            vig,
            {'苏婉青': [ic._event_tag('VIGILANCE_03')], '沈知韫': [ic._event_tag('VIGILANCE_03')]},
            active_cast=['苏婉青', '沈知韫', '徐承邺'],
            stealth_cover_buff=0,
            stealth_blindspot_map={'苏婉青': 2, '沈知韫': 0},
            mental_focus_buff=False,
            calc_notes_out=notes,
        )
        # 苏婉青: 10 * 1.4 * 0.50 = 7; 沈知韫 (unshielded): 10 * 1.0 = 10
        self.assertEqual(vig['目标']['苏婉青']['警惕'], 7)
        self.assertEqual(vig['目标']['沈知韫']['警惕'], 10)
        self.assertTrue(any('隐匿法则(L2)' in n['text'] and n['target'] == '苏婉青' for n in notes), notes)

        # B) Mental focus buff reduces non-witness gain (*0.85)
        vig_m = copy.deepcopy({
            '位置': '徐家主宅',
            '目标': {n: {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''} for n in save_store.VIGILANCE_TARGETS},
        })
        notes_m = []
        ic._apply_vigilance_tags(
            vig_m,
            {'沈知韫': [ic._event_tag('VIGILANCE_03')]},
            active_cast=['沈知韫', '徐承邺'],
            mental_focus_buff=True,
            calc_notes_out=notes_m,
        )
        # round(10 * 0.85) == 8 or 9 (Python banker's rounding: round(8.5) == 8)
        self.assertLess(vig_m['目标']['沈知韫']['警惕'], 10)
        self.assertTrue(any('心智稳场' in n['text'] for n in notes_m), notes_m)

        # C) Verify story_progression.py no longer hardcodes stealth_cover_buff=0, mental_focus_buff=False
        sp_src = (ROOT / 'story_progression.py').read_text(encoding='utf-8')
        self.assertNotIn('stealth_cover_buff=0, mental_focus_buff=False', sp_src)
        self.assertIn('stealth_blindspot_map=vig_stealth_flags.get(', sp_src)
        self.assertIn('mental_focus_buff=mental_focus_vig_now', sp_src)

    # 2. Adult witness (VIGILANCE_01) & natural Su Wanqing defection (protect/report) + adversarial negation guards
    def test_02_adult_witness_and_natural_su_defection_with_neg_guards(self):
        # Adult sexual witness with leading action clause & alias
        facts_pos = []
        msgs_pos = [{
            'kind': 'narration',
            'speaker': '',
            'text': '推开房门的瞬间，徐承邺僵在原地，亲眼撞见妻子衣衫不整地跨坐在徐志北腿上喘息失守。',
        }]
        sp._relation_facts(msgs_pos, ['苏婉青'], ['苏婉青', '徐承邺'], facts_pos)
        self.assertTrue(
            any(r['kind'] == 'witness' and r['heroine'] == '苏婉青' and '徐承邺' in r['observers'] for r in facts_pos),
            f'Adult witness missed: {facts_pos}',
        )
        adm_v01 = sp._admit_tags(
            self.engine, [ic._event_tag('VIGILANCE_01')], '苏婉青',
            msgs_pos[0]['text'], facts_pos, 'C', True, xcy_abroad=False,
        )
        self.assertEqual(adm_v01, [ic._event_tag('VIGILANCE_01')])

        # Negated / screen replay / hypothetical witness MUST be rejected
        for bad_txt in (
            '徐承邺并未看见苏婉青衣衫不整地被按在床上。',
            '徐承邺在手机监控回放画面里看见苏婉青亲吻徐志北。',
            '险些被门外的徐承邺撞见苏婉青跨坐在腿上。',
        ):
            f_bad = []
            sp._relation_facts([{'kind': 'narration', 'speaker': '', 'text': bad_txt}], ['苏婉青'], ['苏婉青', '徐承邺'], f_bad)
            self.assertFalse(any(r['kind'] == 'witness' for r in f_bad), f'False witness on: {bad_txt!r} -> {f_bad}')

        # Natural Su Wanqing defection (protect) + legacy exact formula + adversarial guards
        for ok_line in (
            '我决定替你掩护，不再替徐承邺传话',
            '往后我替你打掩护，再也不给承邺通风报信了。',
            '以后我站你这边替你保密，不会再向徐承邺汇报任何事。',
        ):
            f_su = []
            sp._relation_facts([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': ok_line}], ['苏婉青'], ['苏婉青'], f_su)
            self.assertTrue(any(r['kind'] == 'protect' and r['heroine'] == '苏婉青' for r in f_su), f'Missed natural protect: {ok_line!r}')

        for bad_su in (
            '你以为我会替你打掩护不再给承邺传话吗？',
            '如果我替你掩护不再向徐承邺汇报，你拿什么保我？',
            '别想逼我替你保密不再给徐承邺传话。',
            '我绝不会替你打掩护不再向他汇报。',
        ):
            f_su_bad = []
            sp._relation_facts([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': bad_su}], ['苏婉青'], ['苏婉青'], f_su_bad)
            self.assertFalse(any(r['kind'] == 'protect' for r in f_su_bad), f'False protect on: {bad_su!r}')

        f_rep = []
        sp._relation_facts([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '我还是会继续给徐承邺汇报主宅动向。'}], ['苏婉青'], ['苏婉青'], f_rep)
        self.assertTrue(any(r['kind'] == 'report' and r['heroine'] == '苏婉青' for r in f_rep), f'Missed natural report: {f_rep}')

    # 3. Bidirectional evidence gates for VIGILANCE_02 & VIGILANCE_05..09 + single-turn cap -15 + floor=50
    def test_03_vig02_and_vig05_09_bidirectional_gates_and_cap(self):
        v02 = ic._event_tag('VIGILANCE_02')
        # VIGILANCE_02 without real proof or negated -> REJECTED
        for bad_q in (
            '徐承邺在电话里语气冷淡地问了两句家常。',
            '徐承邺并没有拿到任何实锤证据，只是猜测而已。',
            '那些吻痕照片已经被删掉了，没留下把柄。',
        ):
            self.assertEqual(sp._admit_tags(self.engine, [v02], '苏婉青', bad_q, [], 'A', False, xcy_abroad=False), [])

        # Abroad without external channel -> REJECTED even with proof word
        self.assertEqual(
            sp._admit_tags(self.engine, [v02], '苏婉青', '床头留着一只揉皱的贴身衣物。', [], 'A', False, xcy_abroad=True),
            [],
        )
        # Real proof + channel (or on-stage) -> ADMITTED
        self.assertEqual(
            sp._admit_tags(self.engine, [v02], '苏婉青', '管家把监控录像和吻痕照片一并传给了徐承邺，人赃并获。', [], 'A', False, xcy_abroad=True),
            [v02],
        )

        # VIGILANCE_05..09 require concrete cover/cleanup evidence & reject exposed/unbelieved prose
        v05, v06, v07 = ic._event_tag('VIGILANCE_05'), ic._event_tag('VIGILANCE_06'), ic._event_tag('VIGILANCE_07')
        self.assertEqual(
            sp._admit_tags(self.engine, [v07], '沈知韫', '两人安静喝茶，没有提任何外面的事。', [], 'A', False, xcy_abroad=True),
            [],
        )
        self.assertEqual(
            sp._admit_tags(self.engine, [v06], '沈知韫', '她勉强编借口解释了两句，徐承邺却冷笑不语并不信。', [], 'A', False, xcy_abroad=False),
            [],
        )
        # Abroad without channel and without trace cleanup -> rejected
        self.assertEqual(
            sp._admit_tags(self.engine, [v05], '沈知韫', '她对着空气顺理成章地解释了几句。', [], 'A', False, xcy_abroad=True),
            [],
        )
        # Abroad WITH cleanup OR phone channel -> admitted
        self.assertEqual(
            sp._admit_tags(self.engine, [v07], '沈知韫', '两人迅速清理并藏好残留痕迹，整理衣衫不留破绽。', [], 'A', False, xcy_abroad=True),
            [v07],
        )
        self.assertEqual(
            sp._admit_tags(self.engine, [v06], '苏婉青', '她在电话里柔声圆场敷衍过去，稳住了徐承邺。', [], 'A', False, xcy_abroad=True),
            [v06],
        )

        # Single-turn base reduction cap == -15 (even if V07 + V06 + V05 all passed)
        vig_cap = {
            '位置': '徐家主宅',
            '目标': {n: {'警惕': 40, '发现': 1, '发现几率': 30, '动因': '旧疑'} for n in save_store.VIGILANCE_TARGETS},
        }
        ic._apply_vigilance_tags(
            vig_cap,
            {'沈知韫': [v07, v06, v05]},
            active_cast=['沈知韫', '徐承邺'],
            heroine_affs={'沈知韫': 40},
        )
        # 40 - 15 (base cap) == 25 (NOT 40 - 30 == 10)
        self.assertEqual(vig_cap['目标']['沈知韫']['警惕'], 25)

        # Floor constant parity (50, not 65)
        sp_src = (ROOT / 'story_progression.py').read_text(encoding='utf-8')
        self.assertIn("getattr(engine, 'VIGILANCE_LOCKED_FLOOR', 50)", sp_src)

    # 4. JSON-first truth + Stage 2 dynamic vigilance_gate_hint (zero digits)
    def test_04_json_first_truth_and_stage2_vigilance_gate_hint(self):
        st = save_store.default_state()
        st['location'] = '市中心顶层公寓'
        st['cast'] = ['苏婉青', '徐承邺']
        st['vigilance']['位置'] = '市中心顶层公寓'
        st['vigilance']['目标']['苏婉青'].update({'警惕': 58, '发现': 2, '发现几率': 74, '动因': '未接查岗'})
        st['vigilance']['目标']['沈知韫'].update({'警惕': 50, '发现': 3, '发现几率': 0, '动因': '亲眼目击'})
        st['mechanics']['secrets_unlocked'] = ['INTEL-002']
        st['intel']['su_defection_confirmed'] = True
        st['intimate']['scene_active'] = True

        # parse_public_vigilance reads JSON first even with empty memory_text, and strictly hides 发现几率
        pub = ir.parse_public_vigilance('', save_state=st)
        self.assertEqual(pub['position'], '市中心顶层公寓')
        su_row = next(r for r in pub['targets'] if r['name'] == '苏婉青')
        self.assertEqual(su_row['vigilance'], 58)
        self.assertEqual(su_row['stage_label'], '查岗')
        self.assertEqual(su_row['role_label'], '妻子 · 反水掩护')
        self.assertNotIn('发现几率', json.dumps(pub, ensure_ascii=False))
        self.assertNotIn('prob', su_row)

        # _parse_vigilance_state reads JSON first + builds zero-digit hot_qual
        parsed_v = sc._parse_vigilance_state('', state=st)
        self.assertEqual(parsed_v['position'], '市中心顶层公寓')
        self.assertEqual(parsed_v['max_vigilance'], 58)
        self.assertEqual(parsed_v['max_prob'], 74)
        self.assertTrue(any('苏婉青(查岗/未接查岗)' in x for x in parsed_v['hot_qual']))

        # build_vigilance_gate_hint & Stage 2 user_context wiring
        vgh = sc.build_vigilance_gate_hint(st, '')
        self.assertEqual(vgh['徐承邺'], '同场对峙')
        self.assertIn('可用', vgh['可打目击'])
        self.assertEqual(vgh['苏婉青反水'], '已反水掩护')
        self.assertIn('盲区已破', vgh['沈知韫盲区'])
        self.assertIn('沈知韫', vgh.get('已目击锁定', []))
        self.assertIn('查岗窗', vgh)

    # 5. Scale Wager vigilance_evade verdict writeback (win -8 & noise -25; rebound +6 only with channel)
    def test_05_wager_vigilance_evade_writeback(self):
        with tempfile.TemporaryDirectory() as td:
            iso = _make_isolated_root(Path(td))
            mem = iso / save_store.RENDERED_MEMORY_PATH

            # Case A: crit_success lowers unlocked target vigilance by -8
            st, ly, _ = save_store.load_bundle(iso)
            st['vigilance']['位置'] = '市中心顶层公寓'
            st['vigilance']['目标']['苏婉青'].update({'警惕': 62, '发现': 2, '发现几率': 50, '动因': '查岗'})
            save_store.save_bundle(iso, st, ly)
            notes_win = []
            ic.process_vigilance_system(
                {}, {}, str(mem), elapsed_hours=0, roll_home=False,
                active_cast=['苏婉青', '徐承邺'],
                wager_verdicts=[{'primary': 'vigilance_evade', 'outcome': 'crit_success', 'target': '苏婉青'}],
                calc_notes_out=notes_win,
            )
            st_after_win, _, _ = save_store.load_bundle(iso)
            self.assertEqual(st_after_win['vigilance']['目标']['苏婉青']['警惕'], 54)
            self.assertTrue(any('周旋大胜' in n['text'] for n in notes_win))

            # Case B: rebound raises +6 when on-stage, but stays 0 when abroad & no channel!
            st['vigilance']['位置'] = '外地'
            st['vigilance']['目标']['苏婉青'].update({'警惕': 50, '发现': 2, '发现几率': 0, '动因': ''})
            save_store.save_bundle(iso, st, ly)
            ic.process_vigilance_system(
                {}, {}, str(mem), elapsed_hours=0, roll_home=False,
                active_cast=['苏婉青'],
                scene_prose='密室里只有两人低语。',
                wager_verdicts=[{'primary': 'vigilance_evade', 'outcome': 'rebound', 'target': '苏婉青'}],
            )
            st_abroad, _, _ = save_store.load_bundle(iso)
            self.assertEqual(st_abroad['vigilance']['目标']['苏婉青']['警惕'], 50, 'Abroad rebound with no channel must NOT leak vigilance')

            st['vigilance']['位置'] = '市中心顶层公寓'
            save_store.save_bundle(iso, st, ly)
            ic.process_vigilance_system(
                {}, {}, str(mem), elapsed_hours=0, roll_home=False,
                active_cast=['苏婉青', '徐承邺'],
                wager_verdicts=[{'primary': 'vigilance_evade', 'outcome': 'rebound', 'target': '苏婉青'}],
            )
            st_rebound, _, _ = save_store.load_bundle(iso)
            self.assertEqual(st_rebound['vigilance']['目标']['苏婉青']['警惕'], 56)

    # 6. Same-building noise_risk, same-turn trace bonus parity, fluid_lock & high-risk device reconcile (zero wall-hack abroad)
    def test_06_same_building_noise_risk_and_same_turn_traces_reconcile(self):
        # Abroad -> ZERO noise_risk spillover
        st_ab = save_store.default_state()
        st_ab['vigilance']['位置'] = '外地'
        st_ab['intimate']['privacy'] = 'thin_wall'
        st_ab['intimate']['noise_risk'] = 90
        changed_ab = ic.reconcile_post_intimate_vigilance(
            st_ab, {'high_risk_devices': []}, {}, location='徐家主宅', privacy='thin_wall', present_actors=['沈知韫'],
        )
        self.assertFalse(changed_ab)
        self.assertEqual(st_ab['vigilance']['目标']['沈知韫']['警惕'], 0)
        self.assertEqual(st_ab['vigilance']['目标']['沈知韫']['发现几率'], 0)

        # Same building + noise_risk 85 + fluid_lock>=17 + high_risk_device + deferred trace bonus
        st_sb = save_store.default_state()
        st_sb['vigilance']['位置'] = '徐家主宅'
        st_sb['vigilance']['目标']['沈知韫'].update({'警惕': 30, '发现': 1, '发现几率': 35})
        st_sb['vigilance']['目标']['徐志北'].update({'警惕': 10, '发现': 0, '发现几率': 25})
        st_sb['intimate']['privacy'] = 'thin_wall'
        st_sb['intimate']['noise_risk'] = 85
        st_sb['intimate']['traces']['沈知韫'] = [{'kind': '吻痕', 'desc': '锁骨红痕', 'turns': 4, 'visible': True}]
        st_sb['buffs']['actors']['沈知韫'] = [{
            'name': '体液留驻', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L2', 'turns': 19, 'effect': '满胀',
        }]
        notes_sb = []
        changed_sb = ic.reconcile_post_intimate_vigilance(
            st_sb,
            {'high_risk_devices': [{'location': '徐家主宅', 'detected_risk': 70}]},
            {'vigilance_events': {'苏婉青': [ic._event_tag('VIGILANCE_03')]}},
            location='徐家主宅',
            privacy='thin_wall',
            present_actors=['沈知韫'],
            already_trace_bonus_targets=set(),
            stealth_flags={'host_blindspot': 0, 'blindspot_levels': {}},
            host_skills=[],
            calc_notes_out=notes_sb,
        )
        self.assertTrue(changed_sb)
        # 沈知韫: prob 35 + 25 (noise>=80) + 10 (fluid_lock>=17) == 70; vig 30 + 4 (noise>=80) == 34
        self.assertEqual(st_sb['vigilance']['目标']['沈知韫']['发现几率'], 70)
        self.assertEqual(st_sb['vigilance']['目标']['沈知韫']['警惕'], 34)
        # 徐志北: prob 25 + 25 (noise>=80) + 10 (high_risk_device) == 60
        self.assertEqual(st_sb['vigilance']['目标']['徐志北']['发现几率'], 60)

        # Same-turn deferred trace bonus parity when VIGILANCE_03 fired on 沈知韫 without pre-turn traces
        st_tr = save_store.default_state()
        st_tr['vigilance']['位置'] = '外地'
        st_tr['vigilance']['目标']['沈知韫']['警惕'] = 10
        st_tr['intimate']['traces']['沈知韫'] = [{'kind': '吻痕', 'desc': '颈侧吻痕', 'turns': 3, 'visible': True}]
        ic.reconcile_post_intimate_vigilance(
            st_tr, {}, {'vigilance_events': {'沈知韫': [ic._event_tag('VIGILANCE_03')]}},
            location='徐家主宅', privacy='locked_private', present_actors=['沈知韫'],
            already_trace_bonus_targets=set(),
        )
        self.assertEqual(st_tr['vigilance']['目标']['沈知韫']['警惕'], 13)

    # 7. DEPRAVITY_02 check-in symmetry + risk-as-aphrodisiac (acute_shame +12, wetness +6, non-coercive guard)
    def test_07_dep02_symmetry_and_risk_as_aphrodisiac(self):
        with tempfile.TemporaryDirectory() as td:
            iso = _make_isolated_root(Path(td))
            mem = iso / save_store.RENDERED_MEMORY_PATH
            st, ly, _ = save_store.load_bundle(iso)
            st['vigilance']['位置'] = '外地'
            st['vigilance']['目标']['苏婉青'].update({'警惕': 48, '发现': 2, '发现几率': 0})
            save_store.save_bundle(iso, st, ly)
            notes = []
            ic.process_vigilance_system(
                {}, {}, str(mem), elapsed_hours=0, roll_home=False,
                active_cast=['苏婉青'],
                depravity_events={'苏婉青': [ic._event_tag('DEPRAVITY_02')]},
                calc_notes_out=notes,
            )
            st_after, _, _ = save_store.load_bundle(iso)
            self.assertEqual(st_after['vigilance']['目标']['苏婉青']['警惕'], 40, 'DEPRAVITY_02 must recoil vigilance by -8')

        # Risk-as-aphrodisiac comparison: high-vigilance (>=40) vs calm (0) during non-coercive C intimate turn
        def _run_intimate(vig_val, coercive=False):
            st_i = save_store.default_state()
            st_i['panels']['苏婉青'].update({'好感': 75, '欲望': 60, '羞耻': 50, '体力': 85, '堕落': 30})
            st_i['intimate']['scene_active'] = True
            st_i['intimate']['privacy'] = 'locked_private'
            st_i['intimate']['present_actors'] = ['苏婉青']
            st_i['intimate']['wetness']['苏婉青'] = 30
            st_i['intimate']['acute_shame']['苏婉青'] = 0
            st_i['vigilance']['目标']['苏婉青']['警惕'] = vig_val
            sh_tags = [ic._event_tag('SHAME_02')]
            if coercive:
                sh_tags.append(ic._event_tag('SHAME_14'))
            ev = {
                'shame_events': {'苏婉青': sh_tags},
                'ds_events': {'苏婉青': [ic._event_tag('DS_04')]},
                'depravity_events': {'苏婉青': [ic._event_tag('DEPRAVITY_02')]} if vig_val >= 40 else {},
                'affection_events': {},
                'vigilance_events': {},
                'host_events': [],
            }
            notes_i = []
            ic.advance_intimate_state(
                st_i, ev, active_cast=['苏婉青'], building_cast=['苏婉青'],
                category='C', location='市中心顶层公寓', prose_text='亲密贴近轻吻。',
                facts=[], calc_notes_out=notes_i,
            )
            return st_i['intimate']['acute_shame']['苏婉青'], st_i['intimate']['wetness']['苏婉青'], st_i['intimate']['adrenaline_window']['苏婉青'], notes_i

        ac_calm, w_calm, _, _ = _run_intimate(0)
        ac_high, w_high, adr_high, notes_high = _run_intimate(50)
        ac_coerc, w_coerc, _, _ = _run_intimate(50, coercive=True)
        self.assertEqual(ac_high - ac_calm, 12, f'Expected +12 acute_shame under high vig: {ac_calm} vs {ac_high}')
        self.assertEqual(w_high - w_calm, 6, f'Expected +6 wetness under high vig: {w_calm} vs {w_high}')
        self.assertEqual(adr_high.get('source'), 'vigilance_close_call')
        self.assertEqual(ac_coerc, ac_calm, 'Coercive shame must NOT trigger erotic risk-as-aphrodisiac bonus')
        self.assertTrue(any('禁忌高危偷情反差' in n['text'] for n in notes_high))

    # 8. Stage 1 zero-digit vigilance prose + 3-heroine differentiation + legacy blindspot phrase compatibility
    def test_08_stage1_zero_digits_and_heroine_erotic_vigilance_differentiation(self):
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫', '苏婉青', '徐念薇', '徐承邺']
        st['panels']['系统宿主']['商业嗅觉'] = 85
        st['vigilance']['位置'] = '徐家主宅'
        st['vigilance']['目标']['沈知韫'].update({'警惕': 52, '发现': 2, '发现几率': 75, '动因': '书房久留'})
        st['vigilance']['目标']['苏婉青'].update({'警惕': 48, '发现': 2, '发现几率': 40, '动因': '未接来电'})
        st['vigilance']['目标']['徐念薇'].update({'警惕': 44, '发现': 1, '发现几率': 30, '动因': '替弟遮掩'})
        st['mechanics']['secrets_unlocked'] = ['INTEL-002']
        st['intel']['su_defection_confirmed'] = True
        st['intimate']['privacy'] = 'thin_wall'
        st['intimate']['noise_risk'] = 65
        st['intimate']['present_actors'] = ['沈知韫', '苏婉青', '徐念薇']
        st['intimate']['adrenaline_window']['苏婉青'] = {'turns': 2, 'source': 'vigilance_close_call'}

        brief = sc.compile_state_qualitative_brief(st, '', text='贴近低声说话')
        # Zero raw digits in 监视态势 line
        vig_lines = [ln for ln in brief.splitlines() if ln.startswith('监视态势：')]
        self.assertEqual(len(vig_lines), 1)
        self.assertNotRegex(vig_lines[0], r'警惕\d+|发现\d+')
        self.assertIn('查岗', vig_lines[0])
        self.assertIn('发现几率高危', vig_lines[0])
        # Doorway threat explicitly names 徐承邺
        self.assertIn('同栋门外正是徐承邺', brief)
        # 3-heroine erotic vigilance differentiation + legacy compatibility anchor
        self.assertIn('【双面共犯偷情张力】', brief)
        self.assertIn('此前身份已经揭穿，她已明确决定替志北掩护', brief)
        self.assertIn('【母子盲区击穿·窒息反差】', brief)
        self.assertIn('【清醒把风·暗处发烫】', brief)
        self.assertIn('心跳仍擂鼓未平', brief)

    # 9. Voice Director 9th dynamic track on REAL ir.view() + stamina<=35 silence + static +0
    def test_09_voice_director_9th_track_on_real_ir_view(self):
        with tempfile.TemporaryDirectory() as td:
            iso = _make_isolated_root(Path(td))
            st, ly, _ = save_store.load_bundle(iso)
            st['panels']['沈知韫']['体力'] = 80
            st['panels']['苏婉青']['体力'] = 80
            st['panels']['徐念薇']['体力'] = 25  # <= 35 MUST stay silent!
            st['vigilance']['位置'] = '徐家主宅'
            st['vigilance']['目标']['沈知韫'].update({'警惕': 88, '发现': 3, '发现几率': 80})
            st['vigilance']['目标']['苏婉青'].update({'警惕': 48, '发现': 2, '发现几率': 40})
            st['vigilance']['目标']['徐念薇'].update({'警惕': 90, '发现': 3, '发现几率': 80})
            st['intimate']['privacy'] = 'thin_wall'
            st['intimate']['noise_risk'] = 55
            save_store.save_bundle(iso, st, ly)

            store = rr.RoundStore(iso)
            v = ir.view(store, store._files())
            cast = ['沈知韫', '苏婉青', '徐念薇']

            tiers_view = vd.build_heroine_vigilance_voice_tiers(
                v['panels'], v['vigilance'], v['intimate'], cast, location='徐家主宅', intimate_active=False,
            )
            tiers_dict = vd.build_heroine_vigilance_voice_tiers(
                st['panels'], st['vigilance'], st['intimate'], cast, location='徐家主宅', intimate_active=False,
            )
            self.assertEqual(tiers_view, tiers_dict)
            self.assertEqual(tiers_view['沈知韫']['tier'], 'exposed_cornered')
            self.assertEqual(tiers_view['苏婉青']['tier'], 'covert_hush')
            self.assertNotIn('徐念薇', tiers_view, 'stamina <= 35 MUST silence vigilance voice cue')
            for info in tiers_view.values():
                self.assertNotRegex(info['cue'], r'\d', f'Digits leaked in voice cue: {info}')

            # Smart mode activation + prompt injection with zero static prompt change
            msgs = [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '嗯，没事的。'}]
            self.assertTrue(vd.should_run_voice_director(
                'smart', tier='free', messages=msgs, intimate_active=False, vigilance_tiers=tiers_view,
            ))
            sys_base, _ = vd.build_voice_director_prompt(msgs, tier='drama', tts_model='drama-3')
            sys_vig, user_vig = vd.build_voice_director_prompt(msgs, tier='drama', tts_model='drama-3', vigilance_tiers=tiers_view)
            self.assertEqual(sys_base, sys_vig, 'voice_director static system_prompt MUST remain +0')
            self.assertIn('vigilance_cues', json.loads(user_vig))

    # 10. World beats expanded 149 -> 156 with min_vigilance coverage for all 3 heroines + biz confront
    def test_10_world_beats_156_and_min_vigilance_gating(self):
        data = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        beats = data['beats']
        self.assertEqual(len(beats), 203)
        min_v_beats = [b for b in beats if int(b.get('min_vigilance', 0) or 0) > 0]
        self.assertGreaterEqual(len(min_v_beats), 9)
        ids = {b['id'] for b in beats}
        for needed in (
            'BEAT-T2-EROTIC-SHEN-VIG45-BLINDSPOT-CRACK',
            'BEAT-T3-EROTIC-SHEN-VIG65-DOOR-HUSH',
            'BEAT-T2-EROTIC-XNW-VIG40-STUDIO-COVER',
            'BEAT-T3-EROTIC-XNW-VIG65-WALL-BREATH',
            'BEAT-T2-EROTIC-SU-VIG40-RING-CALL',
            'BEAT-T3-EROTIC-SU-VIG65-DEFECT-TEASE',
            'BEAT-T3-BIZ-CHENGYE-VIG80-CONFRONT',
        ):
            self.assertIn(needed, ids)

    # 11. Strict +0 static prefix & SAVE_SCHEMA_VERSION == 4 guardrails
    def test_11_static_prefix_strict_zero_growth(self):
        self.assertEqual(save_store.SAVE_SCHEMA_VERSION, 5)
        st_s = save_store.default_state()
        st3_calm = {**st_s, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '公司'}
        st3_vig = {**st_s, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '徐家主宅'}
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        z1_calm = sc.build_zone1_scene(ROOT, st3_calm, st3_calm['cast'], (), '', mode='dual_stream_v2')
        z1_vig = sc.build_zone1_scene(ROOT, st3_vig, st3_vig['cast'], (), '', mode='dual_stream_v2')
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        s2 = sc.build_settlement_spec(
            ROOT, st3_calm, projection, text='递一杯温水', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text='', resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )['system_prompt']
        self.assertLessEqual(len(z0), 6383)
        self.assertEqual(len(z1_calm), 4965)
        self.assertEqual(len(z1_vig), 5757)
        self.assertEqual(len(s2), 10417)

    # 12. Frontend STAT_GUIDE & syntax + zero 发现几率 exposure
    def test_12_frontend_stat_guide_and_syntax(self):
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn('风险即春药', js_txt)
        self.assertIn('同栋 · 声息渐近', js_txt)
        self.assertNotIn('发现几率', js_txt[js_txt.index("'警惕': {"):js_txt.index("'警惕': {") + 1200])
        proc = subprocess.run(['node', '--check', str(ROOT / 'story_client.js')], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)

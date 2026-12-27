#!/usr/bin/env python3
"""Phase 3 Track 1: Comprehensive overhaul & boundary tests for high-erotic hidden interactive states."""

from __future__ import annotations

import copy
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import micro_interaction as mi
import round_runtime as rr
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _make_memory_file(tmp_dir: Path, st: dict) -> Path:
    save_store.save_bundle(tmp_dir, st, save_store.default_layers())
    return tmp_dir / save_store.RENDERED_MEMORY_PATH


class TestHiddenStatesOverhaul(unittest.TestCase):
    def test_01_tension_profile_4_params_and_guards(self):
        """compute_tension_profile activates adrenaline, mild tipsy, withdrawal, and languor while guarding high-wall, blackout, and heavy drunk."""
        base = ic.compute_tension_profile(
            '沈知韫', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=80, privacy='thin_wall',
        )
        adr = ic.compute_tension_profile(
            '沈知韫', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=80, privacy='thin_wall',
            adrenaline_active=True,
        )
        self.assertEqual(adr['approach'] - base['approach'], 8)
        self.assertEqual(adr['inhibition'] - base['inhibition'], -4)

        tipsy_mild = ic.compute_tension_profile(
            '沈知韫', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=80, privacy='thin_wall',
            tipsy_active=True, heavy_drunk=False,
        )
        self.assertEqual(tipsy_mild['inhibition'] - base['inhibition'], -10)
        self.assertFalse(tipsy_mild['heavy_drunk'])

        tipsy_heavy = ic.compute_tension_profile(
            '沈知韫', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=80, privacy='thin_wall',
            tipsy_active=True, heavy_drunk=True,
        )
        self.assertEqual(tipsy_heavy['inhibition'], base['inhibition'])
        self.assertTrue(tipsy_heavy['heavy_drunk'])

        wd = ic.compute_tension_profile(
            '沈知韫', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=80, privacy='locked_private',
            withdrawal_active=True,
        )
        wd_base = ic.compute_tension_profile(
            '沈知韫', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=80, privacy='locked_private',
        )
        self.assertEqual(wd['approach'] - wd_base['approach'], 6)
        self.assertEqual(wd['inhibition'] - wd_base['inhibition'], -6)

        languor = ic.compute_tension_profile(
            '苏婉青', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=25, privacy='thin_wall',
        )
        blackout = ic.compute_tension_profile(
            '苏婉青', cur_aff=70, cur_shame=68, cur_des=45, cur_dep=15, cur_sta=15, privacy='thin_wall',
        )
        self.assertEqual(languor['inhibition'] - base['inhibition'], -8)
        self.assertEqual(blackout['inhibition'], base['inhibition'])

        # High wall (shame>=90 & dep<10) NEVER drops SIS from mild tipsy/languor/withdrawal/adrenaline
        hw_base = ic.compute_tension_profile(
            '沈知韫', cur_aff=60, cur_shame=92, cur_des=30, cur_dep=5, cur_sta=80, privacy='thin_wall',
        )
        hw_all = ic.compute_tension_profile(
            '沈知韫', cur_aff=60, cur_shame=92, cur_des=30, cur_dep=5, cur_sta=25, privacy='thin_wall',
            adrenaline_active=True, tipsy_active=True, withdrawal_active=True,
        )
        self.assertEqual(hw_all['inhibition'], hw_base['inhibition'])

    def test_02_tipsy_option_a_stratification_and_adrenaline_unblock(self):
        """Option A: Mild tipsy unlocks relation_options / AFFECTION_12 / normal consent / director while still blocking depravity lock breaks & lv4; heavy drunk triggers blackout lock."""
        st = save_store.default_state()
        st['panels']['苏婉青'].update(好感=78, 羞耻=55, 欲望=50, 堕落=28, 体力=85, 被动=4)
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['present_actors'] = ['苏婉青']
        st['intimate']['tipsy_turns']['苏婉青'] = 2
        self.assertFalse(ic.is_heavy_drunk(st, '苏婉青'))

        # 1) Mild tipsy relation_options: NOT strained, offers tipsy_tease, still blocks lv4 & break_lock_nudge
        tp_mild = ic.compute_tension_profile(
            '苏婉青', cur_aff=78, cur_shame=55, cur_des=50, cur_dep=28, cur_passive=4, cur_sta=85,
            privacy='locked_private', tipsy_active=True, heavy_drunk=False, control=20,
        )
        ro_mild = ic.relation_options(
            '苏婉青', tp_mild, affection=78, shame=55, depravity=28, passive=4, energy=85,
            privacy='locked_private', room=['苏婉青'], mind=st['npc_mind']['苏婉青'],
            mechanics=st['mechanics'], intimate=st['intimate'], location='市中心顶层公寓',
            desire=50,
        )
        mild_ids = {o['id'] for o in ro_mild['options']}
        self.assertFalse(ro_mild['strained'])
        self.assertTrue(ro_mild['can_suggest'])
        self.assertIn('tipsy_tease', mild_ids)
        self.assertNotIn('lv4', mild_ids)
        self.assertNotIn('break_lock_nudge', mild_ids)

        # 2) Heavy drunk: tipsy_turns=3 + wine buff + sta<35 OR explicit blackout prose
        st_heavy = copy.deepcopy(st)
        st_heavy['intimate']['tipsy_turns']['苏婉青'] = 3
        st_heavy['panels']['苏婉青']['体力'] = 30
        st_heavy['buffs']['actors']['苏婉青'] = [{'name': '窖藏冰酒', 'modifier': 'wine', 'domain': 'sensual', 'tier': 'L2', 'turns': 2}]
        self.assertTrue(ic.is_heavy_drunk(st_heavy, '苏婉青'))
        self.assertTrue(ic.is_heavy_drunk(st, '苏婉青', prose_text='苏婉青喝得烂醉如泥，彻底意识模糊昏睡过去。'))
        self.assertFalse(ic.is_heavy_drunk(st, '苏婉青', prose_text='苏婉青并未醉倒，只是耳尖微微发烫。'))

        tp_heavy = ic.compute_tension_profile(
            '苏婉青', cur_aff=78, cur_shame=55, cur_des=50, cur_dep=28, cur_passive=4, cur_sta=30,
            privacy='locked_private', tipsy_active=True, heavy_drunk=True, control=20,
        )
        ro_heavy = ic.relation_options(
            '苏婉青', tp_heavy, affection=78, shame=55, depravity=28, passive=4, energy=30,
            privacy='locked_private', room=['苏婉青'], mind=st_heavy['npc_mind']['苏婉青'],
            mechanics=st_heavy['mechanics'], intimate=st_heavy['intimate'], location='市中心顶层公寓',
        )
        self.assertTrue(ro_heavy['strained'])
        self.assertIn('酒意过重', ro_heavy['hint'])

        # 3) _gate_relations: mild tipsy allows AFFECTION_12, still blocks DEPRAVITY_04 lock break!
        msgs_coy = [
            {'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青耳尖泛红，身体微微发软却没有推开你。'},
            {'kind': 'narration', 'speaker': '', 'text': '我轻吻苏婉青的唇角。'},
        ]
        fx_coy = ic.action_facts(msgs_coy, ['苏婉青'])
        grouped = {
            'affection_events': {'苏婉青': [ic._event_tag('AFFECTION_12')]},
            'depravity_events': {'苏婉青': [ic._event_tag('DEPRAVITY_04')]},
            'shame_events': {'苏婉青': [ic._event_tag('SHAME_01')]},
            'ds_events': {},
        }
        coy_el = set()
        notes = []
        sp._gate_relations(ic, grouped, fx_coy, st, 'C', True, notes, messages=msgs_coy, coy_eligible_out=coy_el)
        self.assertIn('苏婉青', coy_el)
        self.assertIn(ic._event_tag('AFFECTION_12'), grouped['affection_events'].get('苏婉青', []))
        self.assertNotIn(ic._event_tag('DEPRAVITY_04'), grouped['depravity_events'].get('苏婉青', []))

        # 4) _derive_consent_states: mild tipsy without dialogue is NOT 无意识_断电; heavy drunk IS 无意识_断电
        msgs_touch = [{'kind': 'narration', 'speaker': '', 'text': '我轻轻搂住苏婉青的细腰贴近耳畔。'}]
        fx_touch = ic.action_facts(msgs_touch, ['苏婉青'])
        c_mild = sp._derive_consent_states(ic, fx_touch, msgs_touch, ['苏婉青'], [], st, {'affection_events': {}})
        c_heavy = sp._derive_consent_states(ic, fx_touch, msgs_touch, ['苏婉青'], [], st_heavy, {'affection_events': {}})
        self.assertEqual(c_mild['苏婉青']['state'], '含混承受')
        self.assertEqual(c_heavy['苏婉青']['state'], '无意识_断电')

        # 5) adrenaline_active is NOT restrained / NOT strained and offers adrenaline_push
        st_adr = save_store.default_state()
        st_adr['panels']['沈知韫'].update(好感=75, 羞耻=60, 欲望=40, 堕落=20, 体力=90, 被动=2)
        st_adr['intimate']['adrenaline_window']['沈知韫'] = {'turns': 2, 'source': 'biz_clash'}
        tp_adr = ic.compute_tension_profile(
            '沈知韫', cur_aff=75, cur_shame=60, cur_des=40, cur_dep=20, cur_sta=90,
            privacy='locked_private', adrenaline_active=True,
        )
        ro_adr = ic.relation_options(
            '沈知韫', tp_adr, affection=75, shame=60, depravity=20, passive=2, energy=90,
            privacy='locked_private', room=['沈知韫'], mind=st_adr['npc_mind']['沈知韫'],
            mechanics=st_adr['mechanics'], intimate=st_adr['intimate'], location='徐家主宅',
        )
        self.assertFalse(ro_adr['strained'])
        self.assertIn('adrenaline_push', {o['id'] for o in ro_adr['options']})

    def test_03_masturbation_trace_full_chain_and_perspective_isolation(self):
        """masturbation_trace powers Stage 1 Zone 2 (with perspective guard), shame -1, acute_shame +10, relation_options, and scale_wager +6."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            st = save_store.default_state()
            st['panels']['沈知韫'].update(好感=72, 羞耻=76, 欲望=45, 堕落=15, 体力=90, 被动=1)
            st['mechanics']['masturbation_trace']['沈知韫'] = 2
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            mem_file = _make_memory_file(root, st)
            mem_txt = mem_file.read_text(encoding='utf-8')

            # 1) Stage 1 Zone 2 injection with strict perspective isolation
            view_st = {
                'location': '徐家主宅',
                'cast': ['沈知韫'],
                'panels': [ln for ln in mem_txt.splitlines() if ln.startswith('[') and ']' in ln],
                'presence': st['presence'],
                'intimate': st['intimate'],
                'mechanics': st['mechanics'],
                'npc_mind': st['npc_mind'],
            }
            brief = sc.compile_state_qualitative_brief(view_st, mem_txt)
            self.assertIn('私下暗自纾解后的心虚余韵', brief)
            self.assertIn('知情守卫', brief)

            # 2) process_shame_system: extra -1 on SHAME_19 and on C-tier
            sh_no = ic.process_shame_system(
                {'沈知韫': [ic._event_tag('SHAME_19')]}, str(mem_file),
                privacy='locked_private', masturbation_trace_map={'沈知韫': 0},
            )
            sh_yes = ic.process_shame_system(
                {'沈知韫': [ic._event_tag('SHAME_19')]}, str(mem_file),
                privacy='locked_private', masturbation_trace_map={'沈知韫': 2},
            )
            self.assertEqual(sh_no['沈知韫'] - sh_yes['沈知韫'], 1)

            # 3) advance_intimate_state: +10 acute_shame when probed on lingering turn (no double stack on SHAME_20)
            st_ac = copy.deepcopy(st)
            ic.advance_intimate_state(
                st_ac, {'shame_events': {'沈知韫': [ic._event_tag('SHAME_19')]}, 'ds_events': {}, 'affection_events': {}},
                active_cast=['沈知韫'], category='B',
            )
            self.assertEqual(st_ac['intimate']['acute_shame']['沈知韫'], 10)

            # 4) scale_wager: +6 base score when masturbation_trace > 0
            st_w0 = copy.deepcopy(st)
            st_w0['mechanics']['masturbation_trace']['沈知韫'] = 0
            p0 = sw.build_wager_preview(st_w0, action='贴近试探', selection={'option_id': 'C'})
            p1 = sw.build_wager_preview(st, action='贴近试探', selection={'option_id': 'C'})
            self.assertTrue(p0['triggered'] and p1['triggered'])
            self.assertEqual(p1['effective_score'] - p0['effective_score'], 6)

    def test_04_inter_heroine_bidirectional_verified_and_3_tier_gameplay(self):
        """Option A: inter_heroine_deltas evidence-verified 0<->1->2->3, never downgrades Lv.2, and drives Lv.1/2/3 gameplay."""
        st = save_store.default_state()
        st['panels']['苏婉青'].update(好感=75, 羞耻=50, 欲望=50, 堕落=35, 体力=90, 被动=2)
        st['panels']['沈知韫'].update(好感=75, 羞耻=50, 欲望=40, 堕落=20, 体力=90, 被动=2)
        pair = '沈知韫->苏婉青'

        # 1) Pure speculation blocked (0 -> 0)
        ic.advance_intimate_state(
            st, {}, active_cast=['沈知韫', '苏婉青'], building_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'thin_wall', 'present_actors': ['沈知韫', '苏婉青'], 'inter_heroine_deltas': {pair: 1}},
            prose_text='沈知韫猜测苏婉青和徐志北刚才在屋里聊私事。',
        )
        self.assertEqual(st['intimate']['inter_heroine'][pair], 0)

        # 2) Valid physical/noise cue advances 0 -> 1
        ic.advance_intimate_state(
            st, {}, active_cast=['苏婉青'], building_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'thin_wall', 'present_actors': ['苏婉青'], 'inter_heroine_deltas': {pair: 1}},
            prose_text='沈知韫在门外听见屋里压抑的喘息与低语动静，脚步顿住皱眉。',
        )
        self.assertEqual(st['intimate']['inter_heroine'][pair], 1)

        # 3) Valid excuse clears 1 -> 0
        ic.advance_intimate_state(
            st, {}, active_cast=['沈知韫', '苏婉青'], building_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'open_public', 'present_actors': ['沈知韫', '苏婉青'], 'inter_heroine_deltas': {pair: -1}},
            prose_text='苏婉青从容圆场解释刚才只是碰巧打翻热茶烫到手背，沈知韫松了口气不再多问。',
        )
        self.assertEqual(st['intimate']['inter_heroine'][pair], 0)

        # 4) Advance 0 -> 1 -> 2 -> 3, verifying Lv.2 cannot be downgraded by -1
        st['intimate']['inter_heroine'][pair] = 1
        ic.advance_intimate_state(
            st, {}, active_cast=['沈知韫', '苏婉青'], building_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'semi_open', 'present_actors': ['沈知韫', '苏婉青'], 'inter_heroine_deltas': {pair: 1}},
            prose_text='沈知韫推门进来，当场撞见徐志北正俯身亲吻苏婉青锁骨上的红痕。',
        )
        self.assertEqual(st['intimate']['inter_heroine'][pair], 2)

        ic.advance_intimate_state(
            st, {}, active_cast=['沈知韫', '苏婉青'], building_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'open_public', 'present_actors': ['沈知韫', '苏婉青'], 'inter_heroine_deltas': {pair: -1}},
            prose_text='苏婉青急忙圆场解释只是碰巧看文件，沈知韫不再多问。',
        )
        self.assertEqual(st['intimate']['inter_heroine'][pair], 2)

        # Natural Chinese dialogue complicity cover advances 2 -> 3
        msgs_cov = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '放心，今天的事我替你瞒着，绝不告诉承邺。'}]
        fx_cov = ic.action_facts(msgs_cov, ['沈知韫', '苏婉青'])
        sp._relation_facts(msgs_cov, ['沈知韫', '苏婉青'], ['沈知韫', '苏婉青'], fx_cov)
        ic.advance_intimate_state(
            st, {}, facts=fx_cov, active_cast=['沈知韫', '苏婉青'], building_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'locked_private', 'present_actors': ['沈知韫', '苏婉青'], 'inter_heroine_deltas': {pair: 1}},
            prose_text='沈知韫低声说今天的事我替你瞒着，不告诉承邺。',
        )
        self.assertEqual(st['intimate']['inter_heroine'][pair], 3)

        # 5) Lv.3 complicit exempts public_coy_blocked in process_affection_system & adds complicit_cover_tease in relation_options
        with tempfile.TemporaryDirectory() as td:
            mem = _make_memory_file(Path(td), st)
            coy_out = set()
            ic.process_affection_system(
                {'苏婉青': [ic._event_tag('AFFECTION_12')]},
                {'苏婉青': [ic._event_tag('SHAME_02')]},
                str(mem),
                privacy='open_public',
                active_cast=['沈知韫', '苏婉青'],
                initiated={'苏婉青'},
                coy_eligible={'苏婉青'},
                coy_out=coy_out,
                complicit_exempt_chars={'苏婉青'},
            )
            self.assertIn('苏婉青', coy_out)

        tp_lv3 = ic.compute_tension_profile('苏婉青', cur_aff=75, cur_shame=50, cur_des=50, cur_dep=35, privacy='open_public')
        ro_lv3 = ic.relation_options(
            '苏婉青', tp_lv3, affection=75, shame=50, depravity=35, passive=2, energy=90,
            privacy='open_public', room=['沈知韫', '苏婉青'], mind=st['npc_mind']['苏婉青'],
            mechanics=st['mechanics'], intimate=st['intimate'], location='徐家主宅',
        )
        self.assertIn('complicit_cover_tease', {o['id'] for o in ro_lv3['options']})

    def test_05_keepsakes_tolerant_verification_owner_aware_seed_and_legacy_cap(self):
        """Option A: keepsake tolerant 2-sentence verification, owner_aware writeback, return_secret pending seed, legacy >24 preservation, active 24 limit."""
        # 1) _verified_keepsakes tolerates '忍不住' / '徐志北' / 2-sentence span
        msgs_ks = [{
            'kind': 'narration',
            'speaker': '',
            'text': '沈知韫忍不住轻哼一声靠在床边缓神。徐志北顺手将那条带着体温的黑色蕾丝底裤悄悄收进衣袋里。',
        }]
        v_ks = sp._verified_keepsakes(
            [{'owner': '沈知韫', 'name': '黑色蕾丝底裤', 'kind': 'panties', 'method': 'stolen', 'condition': 'fresh_warm'}],
            msgs_ks, ['沈知韫'],
        )
        self.assertEqual(len(v_ks), 1)
        self.assertFalse(v_ks[0]['owner_aware'])

        # 2) keepsake_updates owner_aware verified writeback + acute_shame +35
        st = save_store.default_state()
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['keepsakes'] = [save_store.normalize_keepsake_dict({
            'id': 'KS-001', 'owner': '沈知韫', 'name': '黑色蕾丝底裤', 'kind': 'panties',
            'method': 'stolen', 'condition': 'fresh_warm', 'owner_aware': False,
        })]
        ic.advance_intimate_state(
            st, {}, active_cast=['沈知韫'],
            scene_state={'keepsake_updates': [{'id': 'KS-001', 'owner_aware': True}]},
            prose_text='徐志北从口袋里抽出那条黑色蕾丝底裤递到她眼前。沈知韫脸色一变，一眼认出那正是自己的贴身衣物，不敢置信地僵住。',
        )
        self.assertTrue(st['intimate']['keepsakes'][0]['owner_aware'])
        self.assertGreaterEqual(st['intimate']['acute_shame']['沈知韫'], 35)

        # 3) return_secret pops keepsake & writes SEED_KS_RETURN_SHEN into director.pending_seeds
        with tempfile.TemporaryDirectory() as td:
            old_base = ic.BASE_DIR
            try:
                ic.BASE_DIR = Path(td)
                save_store.save_bundle(Path(td), st, save_store.default_layers())
                res = ic.apply_interaction_operation(
                    {'code': 'keepsake_action', 'keepsake_id': 'KS-001', 'action_type': 'return_secret'},
                    clock_str='第1天 19:00',
                )
                self.assertEqual(res.get('seed_id'), 'SEED_KS_RETURN_SHEN')
                st_after, _, _ = save_store.load_bundle(Path(td))
                self.assertEqual(st_after['intimate']['keepsakes'], [])
                seeds = st_after['director']['pending_seeds']
                self.assertTrue(any(s.get('seed_id') == 'SEED_KS_RETURN_SHEN' for s in seeds))
                # Zone 2 reflects return seed
                mem_txt = save_store.render_memory_txt(st_after, save_store.default_layers())
                view_ret = {
                    'location': '徐家主宅', 'cast': ['沈知韫'],
                    'panels': [ln for ln in mem_txt.splitlines() if ln.startswith('[') and ']' in ln],
                    'presence': st_after['presence'], 'intimate': st_after['intimate'],
                    'mechanics': st_after['mechanics'], 'npc_mind': st_after['npc_mind'],
                    'director': st_after['director'],
                }
                brief_ret = sc.compile_state_qualitative_brief(view_ret, mem_txt)
                self.assertIn('失物悄然归位悬念', brief_ret)
            finally:
                ic.BASE_DIR = old_base

        # 4) Legacy >24 keepsakes preserved on normalize_state; new add blocked cleanly at 24 active
        st_legacy = save_store.default_state()
        st_legacy['intimate']['keepsakes'] = [
            {'id': f'KS-{i:03d}', 'owner': '沈知韫', 'name': f'珍藏{i}', 'kind': 'panties', 'method': 'stolen', 'condition': 'fresh_warm', 'sealed': False}
            for i in range(1, 27)
        ]
        norm_legacy = save_store.normalize_state(st_legacy)
        self.assertEqual(len(norm_legacy['intimate']['keepsakes']), 26)

        notes_cap = []
        ic.advance_intimate_state(
            norm_legacy, {}, active_cast=['沈知韫'],
            scene_state={'keepsake_adds': [{'owner': '沈知韫', 'name': '新藏品27', 'kind': 'panties', 'method': 'stolen'}]},
            calc_notes_out=notes_cap,
        )
        self.assertEqual(len(norm_legacy['intimate']['keepsakes']), 26)
        self.assertTrue(any('活跃珍藏盒已满 24 件' in n['text'] for n in notes_cap))

    def test_06_privacy_guard_semi_open_public_mask_reunion_knock_withdrawal_and_aftercare(self):
        """Privacy anti-drift, semi_open risk, public_mask delayed reunion, knock 2-turn withdrawal, trace normalization & physical aftercare."""
        # 1) Privacy anti-drift: Xu Chengye in room blocks locked_private
        st_p = save_store.default_state()
        ic.advance_intimate_state(
            st_p, {}, active_cast=['沈知韫', '徐承邺'],
            scene_state={'privacy': 'locked_private', 'sub_location': '客厅', 'present_actors': ['沈知韫', '徐承邺']},
        )
        self.assertNotEqual(st_p['intimate']['privacy'], 'locked_private')

        # 2) semi_open with others in building accumulates 0.6x noise_risk & +16 door-ajar acute_shame
        st_so = save_store.default_state()
        st_so['intimate']['privacy'] = 'semi_open'
        ic.advance_intimate_state(
            st_so, {'shame_events': {'苏婉青': [ic._event_tag('SHAME_03')]}, 'ds_events': {}, 'affection_events': {}},
            active_cast=['苏婉青'], building_cast=['苏婉青', '沈知韫'], category='C',
            scene_state={'privacy': 'semi_open', 'present_actors': ['苏婉青']},
        )
        self.assertEqual(st_so['intimate']['noise_risk'], 12)  # round(20 * 0.6)
        self.assertEqual(st_so['intimate']['acute_shame']['苏婉青'], 48)  # 32 + 16

        # 3) public_mask delayed reunion (aftermath_ttl=2) mounts on next beat reunion in public
        st_pm = save_store.default_state()
        st_pm['intimate'].update(scene_active=True, session_beats=2, session_participants=['苏婉青'], present_actors=['苏婉青'], privacy='locked_private')
        ic.advance_intimate_state(
            st_pm, {}, active_cast=[], building_cast=['苏婉青'],
            scene_state={'intimate_active': False, 'privacy': 'open_public', 'present_actors': [], 'sub_location': '客厅'},
        )
        self.assertEqual(st_pm['intimate']['public_mask']['苏婉青']['turns'], 0)
        self.assertEqual(st_pm['intimate']['public_mask']['苏婉青'].get('aftermath_ttl'), 2)
        ic.advance_intimate_state(
            st_pm, {}, active_cast=['苏婉青'], building_cast=['苏婉青'],
            scene_state={'privacy': 'open_public', 'present_actors': ['苏婉青'], 'sub_location': '客厅'},
        )
        self.assertEqual(st_pm['intimate']['public_mask']['苏婉青']['turns'], 3)

        # 4) knock interruption mounts 2-turn withdrawal_tracker and survives 1 calm beat (2 -> 1)
        st_kn = save_store.default_state()
        st_kn['intimate'].update(scene_active=True, session_beats=2, session_participants=['徐念薇'], present_actors=['徐念薇'], privacy='locked_private')
        meta_kn = ic.advance_intimate_state(
            st_kn, {}, active_cast=['徐念薇'], prose_text='门外突然传来急促的敲门声，两人不得不暂时松开。',
        )
        self.assertEqual(meta_kn['pace'], 'interrupted')
        self.assertEqual(st_kn['intimate']['withdrawal_tracker']['徐念薇'], {'armed': False, 'turns': 2, 'source': 'knock'})
        norm_kn = save_store.normalize_state(st_kn)
        self.assertEqual(norm_kn['intimate']['withdrawal_tracker']['徐念薇']['turns'], 2)
        ic.advance_intimate_state(norm_kn, {}, active_cast=['徐念薇'], prose_text='门外脚步声渐渐远去。')
        self.assertEqual(norm_kn['intimate']['withdrawal_tracker']['徐念薇']['turns'], 1)

        # 5) Pure physical aftercare during afterglow_window triggers aftercare_hit
        st_ag = save_store.default_state()
        st_ag['panels']['苏婉青'].update(好感=60, 体力=70)
        st_ag['intimate']['afterglow_window']['苏婉青'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False}
        st_ag['intimate']['present_actors'] = ['苏婉青']
        msgs_ag = [
            {'kind': 'narration', 'speaker': '', 'text': '我轻轻把苏婉青揽进怀里，轻吻她的额头并顺着后背轻拍安抚。苏婉青闭上眼软软地靠进怀里缓过气。'},
        ]
        fx_ag = ic.action_facts(msgs_ag, ['苏婉青'])
        meta_ag = ic.advance_intimate_state(st_ag, {}, facts=fx_ag, active_cast=['苏婉青'], category='A')
        self.assertTrue(meta_ag['aftercare_triggered'])

        # 6) Trace kind normalization aligns freeform labels with cleanup sets
        self.assertEqual(save_store.normalize_trace_kind('颈侧草莓印'), '吻痕')
        self.assertEqual(save_store.normalize_trace_kind('衬衣领口歪斜'), '衣领凌乱')
        self.assertEqual(save_store.normalize_trace_kind('薄汗'), '汗息')

        # 7) under_cover triggers scale_wager vigilance_evade
        st_uc = save_store.default_state()
        st_uc['intimate']['privacy'] = 'under_cover'
        st_uc['intimate']['present_actors'] = ['苏婉青']
        trig_uc = sw.detect_wager_triggers(st_uc, action='桌下轻触', selection={'option_id': 'C'})
        self.assertTrue(trig_uc['triggered'])
        self.assertEqual(trig_uc['primary'], 'vigilance_evade')

    def test_07_static_prefixes_strictly_zero_and_dynamic_gate_hint(self):
        """Static prefixes remain strictly locked (+0 chars); Stage 1 is de-numericized; Stage 2 dynamic gate_hint exposes hidden states."""
        st = save_store.default_state()
        st['intimate']['present_actors'] = ['沈知韫', '苏婉青', '徐念薇']
        st['intimate']['privacy'] = 'thin_wall'
        st['intimate']['noise_risk'] = 65
        st['intimate']['tipsy_turns']['沈知韫'] = 1
        st['intimate']['adrenaline_window']['沈知韫'] = {'turns': 2, 'source': 'biz_clash'}
        st['intimate']['public_mask']['沈知韫'] = {'turns': 2, 'reason': 'aftermath_reunion'}
        st['mechanics']['masturbation_trace']['沈知韫'] = 2
        st['intimate']['withdrawal_tracker']['沈知韫'] = {'armed': False, 'turns': 2, 'source': 'knock'}
        st['npc_mind']['沈知韫']['aff_delta_last'] = 4
        st['npc_mind']['沈知韫']['resentment'] = 15
        mem_txt = save_store.render_memory_txt(st, save_store.default_layers())

        # Exact static prefix locks (Zone 0 == 6383, Zone 1 calm == 4965, Stage 2 == 10417)
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        self.assertLessEqual(len(z0), 6383)
        state3_calm = {
            'location': '公司', 'cast': ['沈知韫', '苏婉青', '徐念薇'],
            'panels': [ln for ln in mem_txt.splitlines() if ln.startswith('[') and ']' in ln],
            'presence': st['presence'], 'intimate': st['intimate'],
            'mechanics': st['mechanics'], 'npc_mind': st['npc_mind'],
        }
        z1 = sc.build_zone1_scene(ROOT, state3_calm, state3_calm['cast'], (), mem_txt, mode='dual_stream_v2')
        self.assertEqual(len(z1), 4965)
        projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        spec_s2 = sc.build_settlement_spec(
            ROOT, state3_calm, projection, text='继续对话', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_txt, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        self.assertEqual(len(spec_s2['system_prompt']), 10417)

        # Stage 1 Zone 2 de-numericized check
        view_st = {
            'location': '徐家主宅', 'cast': ['沈知韫', '苏婉青', '徐念薇'],
            'panels': [ln for ln in mem_txt.splitlines() if ln.startswith('[') and ']' in ln],
            'presence': st['presence'], 'intimate': st['intimate'],
            'mechanics': st['mechanics'], 'npc_mind': st['npc_mind'],
        }
        brief = sc.compile_state_qualitative_brief(view_st, mem_txt)
        self.assertNotIn('声响暴露压迫=65%', brief)
        self.assertIn('声响极易外泄', brief)
        self.assertNotIn('近期关系变化+4', brief)
        self.assertNotIn('未消芥蒂15', brief)

        # Stage 2 dynamic gate_hint & compact intimate noise_level
        gh = sc.build_gate_hint(view_st, ['沈知韫'])
        self.assertEqual(gh['沈知韫']['微醺'], '轻度微醺')
        self.assertEqual(gh['沈知韫']['激发'], '余波中')
        self.assertEqual(gh['沈知韫']['面具'], '公开面具')
        self.assertEqual(gh['沈知韫']['自渎余韵'], '留痕中')
        self.assertEqual(gh['沈知韫']['打断重燃'], '可重续')
        ci = sc._compact_intimate_for_settlement(st['intimate'], ['沈知韫'])
        self.assertEqual(ci['noise_level'], '高')

    def test_08_voice_director_12th_track_and_world_beats_and_micro_interaction(self):
        """Voice director 12th track hidden_state_cues (static +0, sta<=35 silent), 10 new world beats, and micro_interaction hints."""
        st = save_store.default_state()
        st['panels']['沈知韫']['体力'] = 80
        st['panels']['苏婉青']['体力'] = 30  # stamina <= 35 MUST be silent!
        st['mechanics']['masturbation_trace']['沈知韫'] = 2
        st['mechanics']['masturbation_trace']['苏婉青'] = 2
        st['intimate']['tipsy_turns']['沈知韫'] = 1

        h_tiers = vd.build_heroine_hidden_voice_tiers(
            st['panels'], st['intimate'], st['mechanics'], ['沈知韫', '苏婉青'], privacy='open_public',
        )
        self.assertEqual((h_tiers.get('沈知韫') or {}).get('tier'), 'masturbation_guilt')
        self.assertNotIn('苏婉青', h_tiers)

        i_tiers = vd.build_heroine_item_voice_tiers(st['panels'], st['buffs'], st['intimate'], ['沈知韫'])
        self.assertEqual((i_tiers.get('沈知韫') or {}).get('tier'), 'tipsy_soft')

        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你先坐吧。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, hidden_tiers=h_tiers))
        sys0, usr0 = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro')
        sys1, usr1 = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro', hidden_tiers=h_tiers)
        self.assertEqual(sys0, sys1)
        self.assertIn('hidden_state_cues', json.loads(usr1))
        self.assertNotIn('hidden_state_cues', json.loads(usr0))

        # World beats catalog: 184 beats, all 10 new beats valid & no K01 leak
        wb = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(wb['beats']), 184)
        valid_ch = set((wb.get('channels') or {}).keys())
        new_ids = {
            'BEAT-T3-EROTIC-SHURABA-SHENSU-COLLAR',
            'BEAT-T3-EROTIC-SHURABA-SU-DOORCRACK',
            'BEAT-T3-EROTIC-SHURABA-WEI-RIVAL',
            'BEAT-T2-EROTIC-SEMIOPEN-CORRIDOR',
            'BEAT-T3-EROTIC-UNDERCOVER-TABLE',
            'BEAT-T2-EROTIC-TIPSY-SHEN-WINE',
            'BEAT-T2-EROTIC-TIPSY-SU-APARTMENT',
            'BEAT-T3-EROTIC-TRACE-COLLARBONE-SHEN',
            'BEAT-T3-EROTIC-TRACE-NECK-WEI',
            'BEAT-T3-EROTIC-KS-RETURN-SHEN',
        }
        found = [b for b in wb['beats'] if b.get('id') in new_ids]
        self.assertEqual(len(found), 10)
        for b in found:
            self.assertIn(b.get('channel'), valid_ch)
            self.assertTrue(b.get('motif'))
            self.assertFalse(save_store._K01_SECRET_RE.search(str(b.get('objective_event') or '')))

        # micro_interaction hidden_hints propagation (zero digits, perspective-isolated)
        hints = mi.build_hidden_state_hints(st, ['沈知韫'])
        self.assertIn('轻度微醺', hints['沈知韫'])
        self.assertIn('私下纾解后的心虚余韵', hints['沈知韫'])
        self.assertFalse(re.search(r'\d', hints['沈知韫']))
        _, mb_u = mi.build_micro_beat_prompt(
            ROOT, st, location='徐家主宅', cast=['沈知韫'], recent_lines=[], player_text='端杯茶过去',
            prior_micro_items=[], hidden_hints=hints,
        )
        self.assertIn('hidden_atmosphere', json.loads(mb_u)['defense_and_boundary'])
        _, ph_u = mi.build_phone_reply_prompt(
            '沈知韫', '公司', {'day': 1, 'time': '20:00'}, '今晚回主宅吗', [],
            state=st, hidden_hint=hints['沈知韫'],
        )
        self.assertIn('current_mood_nuance', json.loads(ph_u))


if __name__ == '__main__':
    unittest.main()

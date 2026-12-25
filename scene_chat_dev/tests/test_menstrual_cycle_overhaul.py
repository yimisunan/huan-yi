import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import injection_core as ic
import interaction_runtime as ir
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd

ROOT = Path(__file__).resolve().parents[2]


class MenstrualCycleOverhaulTests(unittest.TestCase):
    def _save_mem(self, td, state):
        mp = Path(td) / '存档' / '全局记忆库.txt'
        mp.parent.mkdir(parents=True, exist_ok=True)
        save_store.save_bundle(Path(td), state, save_store.default_layers())
        return str(mp)

    def _core_fact(self, who):
        return [{
            'order': 0, 'message_index': 0, 'offset': 0, 'evidence': f'指尖探入{who}腿心深处',
            'kind': 'touch', 'heroine': who, 'initiator': '徐志北', 'target': who,
            'region': '腿心', 'zone': 'core', 'observers': [],
            'occurred': True, 'result': 'confirmed', 'eligible': True,
        }]

    def _chest_fact(self, who):
        return [{
            'order': 0, 'message_index': 0, 'offset': 0, 'evidence': f'掌心揉按{who}胸乳',
            'kind': 'touch', 'heroine': who, 'initiator': '徐志北', 'target': who,
            'region': '胸乳', 'zone': 'chest', 'observers': [],
            'occurred': True, 'result': 'confirmed', 'eligible': True,
        }]

    # 1. Pregnant (孕期停经) strictly blocks ovulation wetness/creampie & luteal chest hooks & director beats
    def test_01_pregnant_blocks_all_cycle_hooks_and_director(self):
        st_preg = save_store.default_state()
        st_preg['panels']['沈知韫'].update({'好感': 75, '羞耻': 35, '欲望': 60, '堕落': 50, '体力': 80, '怀孕': True})
        st_norm = copy.deepcopy(st_preg)
        st_norm['panels']['沈知韫']['怀孕'] = False

        phys_ovul = {'沈知韫': ic.determine_cycle_detail('沈知韫', 16)}  # pos=6 排卵高欲期
        phys_lut = {'沈知韫': ic.determine_cycle_detail('沈知韫', 18)}   # pos=8 黄体敏倦期

        # _estimate_turn_wetness blocks fertile x1.30 for pregnant heroine
        w_preg = ic._estimate_turn_wetness(st_preg, {}, {}, {'沈知韫': ['core']}, ['沈知韫'], physiology_map=phys_ovul)['沈知韫']
        w_norm = ic._estimate_turn_wetness(st_norm, {}, {}, {'沈知韫': ['core']}, ['沈知韫'], physiology_map=phys_ovul)['沈知韫']
        self.assertLess(w_preg, w_norm)

        # advance_intimate_state blocks ovulation wetness x1.30 & unprotected creampie (+12 acute_shame / +3 control)
        st_p_cp = copy.deepcopy(st_preg)
        st_n_cp = copy.deepcopy(st_norm)
        notes_p, notes_n = [], []
        cp_ev = {'shame_events': {'沈知韫': [ic._event_tag('SHAME_06')]}}
        ic.advance_intimate_state(
            st_p_cp, cp_ev, active_cast=['沈知韫'], category='C',
            body_acts={'沈知韫': ['core']}, facts=self._core_fact('沈知韫'),
            physiology_map=phys_ovul, calc_notes_out=notes_p,
        )
        ic.advance_intimate_state(
            st_n_cp, cp_ev, active_cast=['沈知韫'], category='C',
            body_acts={'沈知韫': ['core']}, facts=self._core_fact('沈知韫'),
            physiology_map=phys_ovul, calc_notes_out=notes_n,
        )
        self.assertLess(st_p_cp['intimate']['wetness']['沈知韫'], st_n_cp['intimate']['wetness']['沈知韫'])
        self.assertFalse(any('排卵期无护中出' in str(n) for n in notes_p))
        self.assertTrue(any('排卵期无护中出' in str(n) for n in notes_n))
        self.assertLess(st_p_cp['intimate']['control']['沈知韫'], st_n_cp['intimate']['control']['沈知韫'])

        # advance_intimate_state blocks luteal chest x1.15 dev & luteal chest acute_shame for pregnant heroine
        st_p_lut = copy.deepcopy(st_preg)
        st_n_lut = copy.deepcopy(st_norm)
        notes_pl, notes_nl = [], []
        sh3_ev = {'shame_events': {'沈知韫': [ic._event_tag('SHAME_03')]}}
        ic.advance_intimate_state(
            st_p_lut, sh3_ev, active_cast=['沈知韫'], category='C',
            body_acts={'沈知韫': ['chest']}, facts=self._chest_fact('沈知韫'),
            physiology_map=phys_lut, calc_notes_out=notes_pl,
        )
        ic.advance_intimate_state(
            st_n_lut, sh3_ev, active_cast=['沈知韫'], category='C',
            body_acts={'沈知韫': ['chest']}, facts=self._chest_fact('沈知韫'),
            physiology_map=phys_lut, calc_notes_out=notes_nl,
        )
        self.assertLess(st_p_lut['intimate']['body_dev']['沈知韫']['chest'], st_n_lut['intimate']['body_dev']['沈知韫']['chest'])
        self.assertFalse(any('黄体敏倦期胸乳胀敏' in str(n) for n in notes_pl))
        self.assertTrue(any('黄体敏倦期胸乳胀敏' in str(n) for n in notes_nl))

    # 2. Knowledge mask (project_physiology) never penetrates into compiler, gate_hint, or scale_wager
    def test_02_knowledge_mask_zero_penetration(self):
        st = save_store.default_state()
        st['panels']['沈知韫'].update({'好感': 75, '羞耻': 35, '欲望': 60, '堕落': 40, '体力': 85, '怀孕': True})
        st['runtime']['clock'] = {'day': 16, 'time': '20:30'}  # Day 16 would be 排卵高欲期 if recomputed!
        st['mechanics']['physiology_history']['沈知韫'] = [
            {'kind': 'test', 'day': 14, 'round': 3, 'seq': 1, 'viewer': '沈知韫'},
            {'kind': 'tell', 'day': 14, 'round': 4, 'seq': 2, 'viewer': '徐志北'},
        ]
        eff = {
            'cast': ['沈知韫', '徐念薇'],
            'location': '徐家主宅',
            'panels': [
                '[系统宿主] 体力 100 | 积分 0 | 经验值 0 | 商业嗅觉 0 | 魅力 70',
                '[沈知韫] 好感 75 | 羞耻 35 | 欲望 60 | 堕落 40 | 体力 85 | 高潮 0 | 内射 3次 | 怀孕 True | 被动 Lv.2',
                '[徐念薇] 好感 50 | 羞耻 90 | 欲望 0 | 堕落 0 | 体力 95 | 高潮 0 | 内射 0次 | 怀孕 False | 被动 Lv.0',
            ],
            'intimate': copy.deepcopy(st['intimate']),
            'mechanics': copy.deepcopy(st['mechanics']),
            'npc_mind': copy.deepcopy(st['npc_mind']),
            'presence': copy.deepcopy(st['presence']),
            'runtime': copy.deepcopy(st['runtime']),
            'physiology': {
                '沈知韫': {
                    'cycle_phase': '孕期停经',
                    'hormone_phase': '孕期停经',
                    'hormone_short_tag': '孕期',
                    'hormone_hint': '',
                    'cycle_day': 0,
                    'days_to_ovulation': 0,
                    'days_to_next_phase': 0,
                    'next_hormone_phase': '',
                    'pregnancy_stage': 'confirmed',
                },
                '苏婉青': {'cycle_phase': '常规期', 'hormone_phase': '卵泡清醒期', 'pregnancy_stage': 'none'},
                '徐念薇': {'cycle_phase': '常规期', 'hormone_phase': '卵泡清醒期', 'pregnancy_stage': 'none'},
            },
        }
        # 徐念薇 is uninformed -> project_physiology masks 沈知韫's pregnancy & blanks cycle fields
        ir.project_physiology(eff, st, ['沈知韫', '徐念薇'])
        self.assertEqual(eff['physiology']['沈知韫']['cycle_phase'], '')
        self.assertEqual(eff['physiology']['沈知韫']['hormone_phase'], '')
        self.assertEqual(eff['physiology']['沈知韫']['cycle_day'], 0)

        # Stage 1 brief MUST NOT recompute Day 16 back to 排卵高欲期!
        brief = sc.compile_state_qualitative_brief(eff, save_store.render_memory_txt(st, save_store.default_layers()))
        self.assertNotIn('生理节律（高敏躁动）', brief)

        # Stage 2 gate_hint MUST omit 周期相 when masked
        gh = sc.build_gate_hint(eff, ['沈知韫'], runtime=st['runtime'])
        self.assertNotIn('周期相', gh['沈知韫'])

        # scale_wager MUST NOT grant ovulation +3 when masked
        st_w_masked = copy.deepcopy(st)
        st_w_masked['panels']['沈知韫']['怀孕'] = False  # simulate projected view panel without 怀孕 True
        st_w_masked['intimate']['scene_active'] = True
        st_w_masked['intimate']['present_actors'] = ['沈知韫']
        st_w_masked['physiology'] = {'沈知韫': {'cycle_phase': '', 'hormone_phase': ''}}
        st_w_ovul = copy.deepcopy(st_w_masked)
        st_w_ovul['physiology'] = {'沈知韫': {'cycle_phase': '危险期', 'hormone_phase': '排卵高欲期'}}
        ev_m = sw.build_wager_preview(st_w_masked, action='继续深入逼近沈知韫', daily_tactic='bold')
        ev_o = sw.build_wager_preview(st_w_ovul, action='继续深入逼近沈知韫', daily_tactic='bold')
        self.assertGreater(ev_o['effective_score'], ev_m['effective_score'])

    # 3. compute_tension_profile activates hormone_phase while guarding high wall
    def test_03_compute_tension_profile_activates_hormone_phase(self):
        base = ic.compute_tension_profile('苏婉青', cur_aff=65, cur_shame=68, cur_des=45, cur_dep=15, privacy='locked_private', hormone_phase='卵泡清醒期')
        ovul = ic.compute_tension_profile('苏婉青', cur_aff=65, cur_shame=68, cur_des=45, cur_dep=15, privacy='locked_private', hormone_phase='排卵高欲期')
        lut = ic.compute_tension_profile('苏婉青', cur_aff=65, cur_shame=68, cur_des=45, cur_dep=15, privacy='locked_private', hormone_phase='黄体敏倦期')
        self.assertEqual(ovul['approach'] - base['approach'], 5)
        self.assertEqual(base['inhibition'] - ovul['inhibition'], 4)
        self.assertEqual(lut['approach'] - base['approach'], 3)
        self.assertEqual(base['inhibition'] - lut['inhibition'], 2)
        # High wall (shame>=90, dep<10) preserves SIS inhibition floor
        hw_base = ic.compute_tension_profile('沈知韫', cur_aff=50, cur_shame=92, cur_des=20, cur_dep=5, privacy='locked_private', hormone_phase='卵泡清醒期')
        hw_ovul = ic.compute_tension_profile('沈知韫', cur_aff=50, cur_shame=92, cur_des=20, cur_dep=5, privacy='locked_private', hormone_phase='排卵高欲期')
        self.assertEqual(hw_ovul['inhibition'], hw_base['inhibition'])

    # 4. Ovulation desire +2 & scale_wager creampie synergy
    def test_04_ovulation_desire_and_wager_synergy(self):
        with tempfile.TemporaryDirectory() as td:
            st = save_store.default_state()
            st['panels']['苏婉青'].update({'好感': 65, '羞耻': 65, '欲望': 40, '堕落': 20, '体力': 80})
            mp = self._save_mem(td, st)
            phys_ovul = {'苏婉青': ic.determine_cycle_detail('苏婉青', 13)}  # (13+3)%10=6 排卵高欲期
            phys_foll = {'苏婉青': ic.determine_cycle_detail('苏婉青', 10)}  # (10+3)%10=3 卵泡清醒期
            d_o = ic.process_desire_stamina_system({'苏婉青': [ic._event_tag('DS_01')]}, mp, physiology_map=phys_ovul)['苏婉青']['欲望']
            d_f = ic.process_desire_stamina_system({'苏婉青': [ic._event_tag('DS_01')]}, mp, physiology_map=phys_foll)['苏婉青']['欲望']
            self.assertEqual(d_o - d_f, 2)

            # High wall blocks ovulation extra +2 desire
            st['panels']['苏婉青'].update({'羞耻': 95, '堕落': 0})
            mp_hw = self._save_mem(td, st)
            d_o_hw = ic.process_desire_stamina_system({'苏婉青': [ic._event_tag('DS_01')]}, mp_hw, physiology_map=phys_ovul)['苏婉青']['欲望']
            d_f_hw = ic.process_desire_stamina_system({'苏婉青': [ic._event_tag('DS_01')]}, mp_hw, physiology_map=phys_foll)['苏婉青']['欲望']
            self.assertEqual(d_o_hw, d_f_hw)

        # scale_wager: ovulation + creampie>=3 gives extra +2 over ovulation alone
        st_w1 = save_store.default_state()
        st_w1['presence']['苏婉青']['location'] = st_w1['presence']['徐志北']['location']
        st_w1['panels']['苏婉青'].update({'好感': 65, '羞耻': 60, '欲望': 55, '堕落': 20, '内射': 0})
        st_w1['intimate'].update({'scene_active': True, 'present_actors': ['苏婉青'], 'room_confirmed': True})
        st_w1['physiology'] = {'苏婉青': {'cycle_phase': '危险期', 'hormone_phase': '排卵高欲期'}}
        st_w2 = copy.deepcopy(st_w1)
        st_w2['panels']['苏婉青']['内射'] = 3
        p1 = sw.build_wager_preview(st_w1, action='趁着此刻继续深入逼近苏婉青', daily_tactic='bold')
        p2 = sw.build_wager_preview(st_w2, action='趁着此刻继续深入逼近苏婉青', daily_tactic='bold')
        self.assertEqual(p1['target'], '苏婉青')
        self.assertEqual(p2['effective_score'] - p1['effective_score'], 2)

    # 5. Luteal chest desire +2/+3, orgasm mult +0.04/+0.06 (under 1.50 soft cap), acute_shame +4/+6, defense_breach wager +3
    def test_05_luteal_chest_mechanics_and_wager(self):
        with tempfile.TemporaryDirectory() as td:
            st = save_store.default_state()
            st['panels']['苏婉青'].update({'好感': 65, '羞耻': 60, '欲望': 40, '堕落': 20, '体力': 80})
            st['panels']['沈知韫'].update({'好感': 65, '羞耻': 60, '欲望': 40, '堕落': 20, '体力': 80})
            mp = self._save_mem(td, st)
            phys_lut = {'苏婉青': {'hormone_phase': '黄体敏倦期'}, '沈知韫': {'hormone_phase': '黄体敏倦期'}}
            phys_foll = {'苏婉青': {'hormone_phase': '卵泡清醒期'}, '沈知韫': {'hormone_phase': '卵泡清醒期'}}
            su_lut = ic.process_desire_stamina_system({'苏婉青': [ic._event_tag('DS_04')]}, mp, body_acts={'苏婉青': ['chest']}, intimate_active=True, physiology_map=phys_lut)['苏婉青']['欲望']
            su_foll = ic.process_desire_stamina_system({'苏婉青': [ic._event_tag('DS_04')]}, mp, body_acts={'苏婉青': ['chest']}, intimate_active=True, physiology_map=phys_foll)['苏婉青']['欲望']
            self.assertEqual(su_lut - su_foll, 3)

            sh_lut = ic.process_desire_stamina_system({'沈知韫': [ic._event_tag('DS_04')]}, mp, body_acts={'沈知韫': ['chest']}, intimate_active=True, physiology_map=phys_lut)['沈知韫']['欲望']
            sh_foll = ic.process_desire_stamina_system({'沈知韫': [ic._event_tag('DS_04')]}, mp, body_acts={'沈知韫': ['chest']}, intimate_active=True, physiology_map=phys_foll)['沈知韫']['欲望']
            self.assertEqual(sh_lut - sh_foll, 2)

        # Orgasm mult luteal chest bonus (+0.06 Su, +0.04 Shen) still respects standard 1.50 soft cap
        m_su_l, det_su_l = ic._compute_orgasm_mult(50, 20, char_name='苏婉青', body_acts=['chest'], hormone_phase='黄体敏倦期')
        m_su_f, _ = ic._compute_orgasm_mult(50, 20, char_name='苏婉青', body_acts=['chest'], hormone_phase='卵泡清醒期')
        self.assertAlmostEqual(det_su_l['luteal_chest_bonus'], 0.06, places=4)
        self.assertAlmostEqual(m_su_l - m_su_f, 0.06, places=4)
        m_cap, _ = ic._compute_orgasm_mult(100, 100, host_charm=98, char_name='苏婉青', body_acts=['chest'], hormone_phase='黄体敏倦期')
        self.assertLessEqual(m_cap, 1.50)

        # Luteal defense_breach wager +3 (defense_breach is recorded in reasons alongside bold_push)
        st_wl = save_store.default_state()
        st_wl['presence']['苏婉青']['location'] = st_wl['presence']['徐志北']['location']
        st_wl['panels']['苏婉青'].update({'好感': 65, '羞耻': 72, '欲望': 40, '堕落': 15})
        st_wl['intimate'].update({'present_actors': ['苏婉青'], 'room_confirmed': True, 'privacy': 'locked_private'})
        st_wl['physiology'] = {'苏婉青': {'cycle_phase': '常规期', 'hormone_phase': '黄体敏倦期'}}
        st_wf = copy.deepcopy(st_wl)
        st_wf['physiology'] = {'苏婉青': {'cycle_phase': '常规期', 'hormone_phase': '卵泡清醒期'}}
        ev_l = sw.build_wager_preview(st_wl, action='贴近耳侧强硬越界试探苏婉青防线', daily_tactic='bold')
        ev_f = sw.build_wager_preview(st_wf, action='贴近耳侧强硬越界试探苏婉青防线', daily_tactic='bold')
        self.assertTrue(ev_l.get('triggered'))
        self.assertEqual(ev_l.get('target'), '苏婉青')
        self.assertIn('defense_breach', {r['kind'] for r in ev_l.get('reasons') or ()})
        self.assertEqual(ev_l['effective_score'] - ev_f['effective_score'], 3)

    # 6. Warm-rest Plan A: non-core service (+2 desire, -1 shame) + Red Ginseng (SHOP-042) exempts -5 stamina & +6 resentment
    def test_06_warm_rest_noncore_and_red_ginseng_exemption(self):
        with tempfile.TemporaryDirectory() as td:
            st = save_store.default_state()
            st['panels']['沈知韫'].update({'好感': 65, '羞耻': 65, '欲望': 40, '堕落': 15, '体力': 40})
            mp = self._save_mem(td, st)
            phys_warm = {'沈知韫': ic.determine_cycle_detail('沈知韫', 10)}  # 温养休整期
            phys_foll = {'沈知韫': ic.determine_cycle_detail('沈知韫', 12)}  # 卵泡清醒期

            # Non-core hand gives +2 desire and extra -1 shame vs follicular
            d_w_hand = ic.process_desire_stamina_system({'沈知韫': [ic._event_tag('DS_04')]}, mp, body_acts={'沈知韫': ['hand']}, intimate_active=True, physiology_map=phys_warm)['沈知韫']['欲望']
            d_f_hand = ic.process_desire_stamina_system({'沈知韫': [ic._event_tag('DS_04')]}, mp, body_acts={'沈知韫': ['hand']}, intimate_active=True, physiology_map=phys_foll)['沈知韫']['欲望']
            self.assertEqual(d_w_hand - d_f_hand, 2)

            sh_w_hand = ic.process_shame_system({'沈知韫': [ic._event_tag('SHAME_02')]}, mp, body_acts={'沈知韫': ['hand']}, physiology_map=phys_warm)['沈知韫']
            sh_f_hand = ic.process_shame_system({'沈知韫': [ic._event_tag('SHAME_02')]}, mp, body_acts={'沈知韫': ['hand']}, physiology_map=phys_foll)['沈知韫']
            self.assertEqual(sh_f_hand - sh_w_hand, 1)

            # Red-ginseng buff exempts heavy core -5 stamina & +6 resentment
            rg_buff = [{'id': 'b_rg', 'name': '红参温养', 'domain': 'medical', 'tier': 'L2', 'turns': 3, 'source_item_id': 'SHOP-042', 'effect': '温润回气'}]
            self.assertTrue(ic.has_active_red_ginseng_buff(rg_buff))
            sta_no_rg = ic.process_desire_stamina_system(
                {}, mp, active_cast=['沈知韫'], shame_events={'沈知韫': [ic._event_tag('SHAME_04')]},
                body_acts={'沈知韫': ['core']}, physiology_map=phys_warm,
            )['沈知韫']['体力']
            sta_with_rg = ic.process_desire_stamina_system(
                {}, mp, active_cast=['沈知韫'], shame_events={'沈知韫': [ic._event_tag('SHAME_04')]},
                body_acts={'沈知韫': ['core']}, physiology_map=phys_warm, actor_buffs_map={'沈知韫': rg_buff},
            )['沈知韫']['体力']
            self.assertEqual(sta_with_rg - sta_no_rg, 5)

            st_mind = copy.deepcopy(st)
            st_mind['buffs']['actors']['沈知韫'] = list(rg_buff)
            sp.advance_npc_mind(
                st_mind, active_cast=['沈知韫'],
                events={'shame_events': {'沈知韫': [ic._event_tag('SHAME_04')]}, 'affection_events': {}, 'ds_events': {}},
                action_category='C', engine=ic, physiology_map=phys_warm, body_acts={'沈知韫': ['core']},
            )
            self.assertEqual(st_mind['npc_mind']['沈知韫']['resentment'], 0)

    # 7. Follicular Plan A: stamina>=60 natural intimate drain -1 (floor 1), leaves explicit DS_10 & stamina<60 untouched
    def test_07_follicular_stamina_ease_plan_a(self):
        with tempfile.TemporaryDirectory() as td:
            st = save_store.default_state()
            st['panels']['苏婉青'].update({'好感': 65, '羞耻': 55, '欲望': 40, '堕落': 20, '体力': 80})
            mp = self._save_mem(td, st)
            phys_foll = {'苏婉青': {'hormone_phase': '卵泡清醒期'}}
            phys_lut = {'苏婉青': {'hormone_phase': '黄体敏倦期'}}
            sta_f = ic.process_desire_stamina_system(
                {}, mp, active_cast=['苏婉青'], shame_events={'苏婉青': [ic._event_tag('SHAME_03')]},
                body_acts={'苏婉青': ['hand']}, physiology_map=phys_foll,
            )['苏婉青']['体力']
            sta_l = ic.process_desire_stamina_system(
                {}, mp, active_cast=['苏婉青'], shame_events={'苏婉青': [ic._event_tag('SHAME_03')]},
                body_acts={'苏婉青': ['hand']}, physiology_map=phys_lut,
            )['苏婉青']['体力']
            self.assertEqual(sta_f - sta_l, 1)  # -3 vs -4

            # Low stamina (<60) does NOT receive follicular ease
            st['panels']['苏婉青']['体力'] = 50
            mp_low = self._save_mem(td, st)
            sta_f_low = ic.process_desire_stamina_system(
                {}, mp_low, active_cast=['苏婉青'], shame_events={'苏婉青': [ic._event_tag('SHAME_03')]},
                body_acts={'苏婉青': ['hand']}, physiology_map=phys_foll,
            )['苏婉青']['体力']
            sta_l_low = ic.process_desire_stamina_system(
                {}, mp_low, active_cast=['苏婉青'], shame_events={'苏婉青': [ic._event_tag('SHAME_03')]},
                body_acts={'苏婉青': ['hand']}, physiology_map=phys_lut,
            )['苏婉青']['体力']
            self.assertEqual(sta_f_low, sta_l_low)

    # 8. Stage 1 dynamic Zone 2 heroine-differentiated cycle cues + cocoon/red-ginseng synergies + remote/blackout silence
    def test_08_stage1_dynamic_zone2_cycle_cues_and_synergies(self):
        def _brief_for(who, hphase, *, buffs=None, remote=False, sta=85, scene_on=False, des=50):
            st = save_store.default_state()
            st['intimate']['scene_active'] = scene_on
            if buffs:
                st['buffs']['actors'][who] = buffs
            view = {
                'cast': [] if remote else [who],
                'remote_watch_targets': [who] if remote else [],
                'location': '徐家主宅',
                'panels': [
                    '[系统宿主] 体力 100 | 积分 0 | 经验值 0 | 商业嗅觉 0 | 魅力 70',
                    f'[{who}] 好感 70 | 羞耻 55 | 欲望 {des} | 堕落 25 | 体力 {sta} | 高潮 0 | 内射 0次 | 怀孕 False | 被动 Lv.2',
                ],
                'intimate': st['intimate'],
                'buffs': st['buffs'],
                'mechanics': st['mechanics'],
                'npc_mind': st['npc_mind'],
                'presence': st['presence'],
                'physiology': {who: {'cycle_phase': '危险期' if hphase == '排卵高欲期' else ('安全期' if hphase == '温养休整期' else '常规期'), 'hormone_phase': hphase, 'pregnancy_stage': 'none'}},
            }
            return sc.compile_state_qualitative_brief(view, save_store.render_memory_txt(st, save_store.default_layers()))

        b_shen_ov = _brief_for('沈知韫', '排卵高欲期')
        b_su_ov = _brief_for('苏婉青', '排卵高欲期')
        b_xu_ov = _brief_for('徐念薇', '排卵高欲期')
        self.assertIn('生理节律（高敏躁动）', b_shen_ov)
        self.assertIn('婚戒束缚', b_su_ov)
        self.assertIn('冷静旁观', b_xu_ov)

        # Cocoon synergy in ovulation
        b_cocoon = _brief_for('苏婉青', '排卵高欲期', buffs=[{'name': '无形薄茧', 'modifier': 'invisible_cocoon', 'turns': 4}], scene_on=True)
        self.assertIn('无形阻隔', b_cocoon)

        # Warm-rest normal vs red-ginseng synergy (never emits blunt '小腹微凉喜暖')
        b_warm = _brief_for('沈知韫', '温养休整期')
        self.assertIn('生理节律（温养倦软）', b_warm)
        self.assertNotIn('小腹微凉喜暖', b_warm)
        b_warm_rg = _brief_for('沈知韫', '温养休整期', buffs=[{'name': '红参温养', 'domain': 'medical', 'tier': 'L2', 'turns': 3, 'source_item_id': 'SHOP-042'}])
        self.assertIn('生理节律（温养暖融）', b_warm_rg)

        # Luteal chest tenderness
        b_lut = _brief_for('苏婉青', '黄体敏倦期')
        self.assertIn('生理节律（细腻胀敏）', b_lut)
        self.assertIn('胸乳格外胀敏', b_lut)

        # Follicular quiet when ordinary daily (des<45, scene_on=False), active in intimate/high desire
        b_foll_calm = _brief_for('沈知韫', '卵泡清醒期', scene_on=False, des=20)
        b_foll_int = _brief_for('沈知韫', '卵泡清醒期', scene_on=True, des=60)
        self.assertNotIn('生理节律（清朗充沛）', b_foll_calm)
        self.assertIn('生理节律（清朗充沛）', b_foll_int)

        # Remote & blackout silence
        self.assertNotIn('生理节律', _brief_for('沈知韫', '排卵高欲期', remote=True))
        self.assertNotIn('生理节律', _brief_for('沈知韫', '排卵高欲期', sta=10))

    # 9. Stage 2 build_gate_hint emits pure Chinese zero-digit 周期相
    def test_09_stage2_gate_hint_cycle_phase(self):
        st = save_store.default_state()
        st['runtime']['clock'] = {'day': 16, 'time': '20:00'}  # 沈知韫 pos=6 排卵高欲期
        gh = sc.build_gate_hint(st, ['沈知韫', '苏婉青', '徐念薇'], runtime=st['runtime'])
        self.assertEqual(gh['沈知韫']['周期相'], '排卵高欲')
        self.assertEqual(gh['苏婉青']['周期相'], '黄体敏倦')  # (16+3)%10=9
        self.assertEqual(gh['徐念薇']['周期相'], '卵泡清醒')  # (16+6)%10=2

        st['panels']['沈知韫']['怀孕'] = True
        gh_p = sc.build_gate_hint(st, ['沈知韫'], runtime=st['runtime'])
        self.assertEqual(gh_p['沈知韫']['周期相'], '孕期停经')

    # 10. relation_options exposes four-phase editable proposals
    def test_10_relation_options_four_phase_proposals(self):
        st = save_store.default_state()
        prof = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=50, cur_des=45, cur_dep=25, privacy='locked_private')
        res_w = ic.relation_options(
            '沈知韫', prof, affection=70, shame=50, depravity=25, passive=2, energy=80,
            privacy='locked_private', room={'徐志北', '沈知韫'}, mind=st['npc_mind']['沈知韫'],
            mechanics=st['mechanics'], intimate=st['intimate'], hormone_phase='温养休整期', has_tonic_item=True,
        )
        ids_w = {o['id'] for o in res_w['options']}
        self.assertIn('warm_rest_tonic', ids_w)
        self.assertIn('warm_rest_noncore', ids_w)

        res_l = ic.relation_options(
            '苏婉青', prof, affection=70, shame=50, depravity=25, passive=2, energy=80,
            privacy='locked_private', room={'徐志北', '苏婉青'}, mind=st['npc_mind']['苏婉青'],
            mechanics=st['mechanics'], intimate=st['intimate'], hormone_phase='黄体敏倦期',
        )
        self.assertIn('luteal_chest_soothe', {o['id'] for o in res_l['options']})

    # 11. Stage 1.5 Voice Director 11th track (cycle_tiers): static +0, fatigue/pregnant/follicular silence
    def test_11_voice_director_cycle_track_and_static_zero(self):
        panels = {
            '沈知韫': {'体力': 80, '欲望': 50, '好感': 65},
            '苏婉青': {'体力': 30, '欲望': 70, '好感': 75},  # <=35 must stay silent
            '徐念薇': {'体力': 85, '欲望': 40, '好感': 60},
        }
        phys = {
            '沈知韫': {'hormone_phase': '排卵高欲期', 'cycle_phase': '危险期', 'pregnancy_stage': 'none'},
            '苏婉青': {'hormone_phase': '黄体敏倦期', 'cycle_phase': '常规期', 'pregnancy_stage': 'none'},
            '徐念薇': {'hormone_phase': '卵泡清醒期', 'cycle_phase': '常规期', 'pregnancy_stage': 'none'},
        }
        ct = vd.build_heroine_cycle_voice_tiers(panels, phys, {}, ['沈知韫', '苏婉青', '徐念薇'], intimate_active=False)
        self.assertEqual(ct['沈知韫']['tier'], 'ovulation_heat')
        self.assertNotIn('苏婉青', ct)
        self.assertNotIn('徐念薇', ct)

        # Pregnant stays silent
        phys['沈知韫']['pregnancy_stage'] = 'confirmed'
        self.assertNotIn('沈知韫', vd.build_heroine_cycle_voice_tiers(panels, phys, {}, ['沈知韫'], intimate_active=True))

        # Static system prompt identical with or without cycle_tiers; dynamic user_obj contains cycle_cues
        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你凑这么近做什么？'}]
        sys0, usr0 = vd.build_voice_director_prompt(msgs, tier='pro', tts_model='s3-pro')
        sys1, usr1 = vd.build_voice_director_prompt(msgs, tier='pro', tts_model='s3-pro', cycle_tiers=ct)
        self.assertEqual(sys0, sys1)
        self.assertIn('cycle_cues', json.loads(usr1))
        self.assertTrue(vd.should_run_voice_director('smart', tier='pro', messages=msgs, cycle_tiers=ct))

    # 12. World beats 174 (erotic_accident 121), legal 8 channels, requires_hormone_phase gating & pregnant exclusion
    def test_12_world_beats_174_and_hormone_phase_gate(self):
        cat = json.loads((ROOT / 'txt文件' / '世界变故库.json').read_text(encoding='utf-8'))
        beats = cat['beats']
        legal_channels = set((cat.get('channels') or {}).keys())
        self.assertEqual(len(beats), 192)
        self.assertEqual(len({b['id'] for b in beats}), 192)
        self.assertEqual(sum(1 for b in beats if b.get('category') == 'erotic_accident'), 139)
        new_ids = {
            'BEAT-T2-EROTIC-SHEN-OVUL-HEAT', 'BEAT-T2-EROTIC-SHEN-WARM-SOOTHE',
            'BEAT-T2-EROTIC-SU-LUTEAL-CHEST', 'BEAT-T3-EROTIC-SU-OVUL-RING',
            'BEAT-T2-EROTIC-WEI-OVUL-STUDIO', 'BEAT-T2-EROTIC-WEI-WARM-ANKLE',
        }
        by_id = {b['id']: b for b in beats}
        for bid in new_ids:
            self.assertIn(bid, by_id)
            self.assertIn(by_id[bid]['channel'], legal_channels)
            self.assertTrue(by_id[bid].get('requires_hormone_phase'))

        # Verify requires_hormone_phase actually gates beats and blocks pregnant heroines
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫']
        st['intimate']['present_actors'] = ['沈知韫']
        st['panels']['沈知韫'].update({'好感': 70, '羞耻': 60, '欲望': 40, '堕落': 20, '怀孕': True})
        mem = save_store.render_memory_txt(st, save_store.default_layers())
        # Pregnant Shen on Day 16 (would be ovulation) must NEVER roll ovulation beat
        for seed in range(15):
            import random
            res = sp.roll_director_beat(ROOT, st, mem, {'clock': {'day': 16, 'time': '21:00'}}, '周三', rng=random.Random(seed))
            self.assertNotIn(res.get('beat_id'), ('BEAT-T2-EROTIC-SHEN-OVUL-HEAT', 'BEAT-T2-EROTIC-SHEN-WARM-SOOTHE'))

    # 13. Frontend contract & Node sandbox verification for STAT_GUIDE['生理周期'].live & forecast fields
    def test_13_frontend_console_and_stat_guide_live_sandbox(self):
        js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        css_src = (ROOT / 'story_client.css').read_text(encoding='utf-8')
        self.assertIn("const isRedGinsengActive = Boolean(w?.physiology?.[who]?.red_ginseng_active);", js_src)
        self.assertIn("'黄体·胸乳胀敏'", js_src)
        self.assertIn("'✦ 红参护体·温养'", js_src)
        self.assertIn("'温养·宜非核心'", js_src)
        self.assertIn("'清朗·省耗'", js_src)
        self.assertIn('p.hormone_hint', js_src)
        self.assertIn('.ic-vital-pill.is-luteal', css_src)
        self.assertIn('.ic-vital-pill.is-warm-rest', css_src)
        self.assertIn('.ic-vital-pill.is-follicular', css_src)

        # Execute live() in Node sandbox across normal, ovulation, and pregnant states
        node_code = r"""
const fs = require('fs');
const src = fs.readFileSync('story_client.js', 'utf8');
const anchor = src.indexOf("'生理周期': {");
if (anchor < 0) throw new Error('missing 生理周期 entry');
const liveIdx = src.indexOf('live: ctx => {', anchor);
if (liveIdx < 0) throw new Error('missing live fn');
let i = src.indexOf('{', liveIdx), depth = 0;
for (; i < src.length; i++) {
  if (src[i] === '{') depth++;
  else if (src[i] === '}') { depth--; if (depth === 0) break; }
}
const fnSrc = 'const live = ' + src.slice(liveIdx + 6, i + 1) + '; module.exports = live;';
const m = { exports: null };
new Function('module', fnSrc)(m);
const out1 = m.exports({
  isPreg: false,
  phys: {
    cycle_phase: '安全期', hormone_phase: '温养休整期', cycle_day: 2,
    hormone_hint: '受孕低(3%) · 宜温热照料与口/手/胸/足非核心侍奉',
    days_to_ovulation: 5, days_to_next_phase: 1, next_hormone_phase: '卵泡清醒期',
    red_ginseng_active: true, cocoon_active: false,
  }
});
if (!out1.includes('第 2/10 日') || !out1.includes('距下次排卵高欲期还剩 5 天') || !out1.includes('红参温养护体生效中')) {
  throw new Error('unexpected warm-rest live: ' + out1);
}
const outPreg = m.exports({
  isPreg: true,
  phys: { cycle_phase: '孕期停经', hormone_phase: '孕期停经', cycle_day: 0, days_to_ovulation: 0 }
});
if (!outPreg.includes('孕期停经') || outPreg.includes('距下次排卵')) {
  throw new Error('pregnant leaked countdown: ' + outPreg);
}
console.log('STAT_GUIDE_CYCLE_OK');
"""
        proc = subprocess.run(['node', '-e', node_code], cwd=str(ROOT), capture_output=True, text=True, check=True)
        self.assertIn('STAT_GUIDE_CYCLE_OK', proc.stdout)

    # 14. Static prefix strict zero-bloat guardrail + forecast helper accuracy
    def test_14_static_prefix_zero_bloat_and_forecast_math(self):
        # Forecast math verification across all 10 positions for 沈知韫 (offset=0)
        for pos in range(10):
            fc = ic.cycle_forecast_info('沈知韫', 10 + pos)
            self.assertEqual(fc['cycle_day'], pos + 1)
            if pos in (6, 7):
                self.assertEqual(fc['days_to_ovulation'], 0)
            else:
                self.assertEqual(fc['days_to_ovulation'], (6 - pos) % 10)
            self.assertGreater(fc['days_to_next_phase'], 0)

        # Static prefix headroom check
        st = save_store.default_state()
        st['cast'] = ['沈知韫', '苏婉青', '徐念薇']
        st['location'] = '徐家主宅'
        mem_text = save_store.render_memory_txt(st, save_store.default_memory_store())
        proj = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z1 = sc.build_zone1_scene(ROOT, st, st['cast'], (), mem_text, mode='dual_stream_v2')
        s2 = sc.build_settlement_spec(
            ROOT, st, proj, text='喝茶', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_text, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )['system_prompt']
        self.assertLessEqual(len(z0), 6383, f'Zone 0 grew: {len(z0)}')
        self.assertLessEqual(len(z1), 5757, f'Zone 1 grew: {len(z1)}')
        self.assertLessEqual(len(s2), 10417, f'Stage 2 static grew: {len(s2)}')


if __name__ == '__main__':
    unittest.main()

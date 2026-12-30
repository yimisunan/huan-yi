"""Phase 2 Item 2: Passive Tiers, Host Skills, Specializations & Achievements Overhaul (P0-P2) Regression Suite."""
import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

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


class PassiveSkillsGrowthOverhaulTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        ms = save_store.default_memory_store(prologue_active=False)
        save_store.save_bundle(root, st, ms, save_store.default_recent(), data_dict={})
        mem_p = root / '存档' / '全局记忆库.txt'
        return td, root, st, ms, mem_p

    # 1. Lv.2 认知欺诈滤镜: SHAME_19 >55 window (Lv.0/1 stays >70) + stealth/semi-open acute_shame +6
    def test_01_passive_lv2_shame19_window_and_stealth_acute_shame(self):
        td, root, st, ms, mem_p = self._make_stage()
        try:
            # Shame == 65: Lv.0 & Lv.1 blocked (>70), Lv.2 admitted (>55)
            for lv, expected_drop in ((0, 0), (1, 0), (2, 2)):
                st['panels']['沈知韫'].update({'羞耻': 65, '堕落': 0, '被动': lv})
                save_store.save_bundle(root, st, ms, save_store.default_recent())
                notes = []
                res = ic.process_shame_system(
                    {'沈知韫': ['心理破冰_暧昧试探']}, str(mem_p),
                    shame19_last_action={}, current_action=5, calc_notes_out=notes,
                )
                self.assertEqual(65 - res.get('沈知韫', 65), expected_drop, f'lv={lv} res={res}')
                if lv == 2:
                    self.assertTrue(any('认知欺诈滤镜' in n['text'] for n in notes))

            # Stealth/semi-open erotic probe acute_shame +6 for Lv.2 vs Lv.0 (and blocked on coercive/stop)
            def _run_probe(lv, coercive=False):
                st_p = save_store.default_state()
                st_p['panels']['苏婉青'].update({'好感': 70, '羞耻': 55, '堕落': 20, '体力': 90, '被动': lv})
                st_p['intimate']['privacy'] = 'semi_open'
                st_p['intimate']['present_actors'] = ['苏婉青']
                st_p['intimate']['acute_shame']['苏婉青'] = 0
                sh_tags = ['心理破冰_暧昧试探']
                if coercive:
                    sh_tags.append(ic._event_tag('SHAME_14'))
                notes_p = []
                ic.advance_intimate_state(
                    st_p,
                    {'shame_events': {'苏婉青': sh_tags}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                    scene_state={'privacy': 'semi_open', 'present_actors': ['苏婉青']},
                    active_cast=['苏婉青'], category='B', calc_notes_out=notes_p,
                )
                return st_p['intimate']['acute_shame']['苏婉青'], notes_p

            ac0, _ = _run_probe(0)
            ac2, n2 = _run_probe(2)
            ac2_coerc, _ = _run_probe(2, coercive=True)
            self.assertGreaterEqual(ac2 - ac0, 6, f'Expected Lv.2 stealth acute_shame boost: {ac0} vs {ac2}')
            self.assertTrue(any('认知欺诈滤镜' in n['text'] for n in n2))
            self.assertEqual(ac2_coerc, ac0, 'Coercive shame must not grant Lv.2 stealth bonus')
        finally:
            td.cleanup()

    # 2. Lv.3 wardrobe softening (preserving worn_count==0 & boldness=4 iron laws) + Lv.4 direct climax>=65 sync
    def test_02_passive_lv3_lv4_wardrobe_sync_and_micro_defense(self):
        # Lv.3 softens boldness=2/3 in private while preserving direct_allowed=False on worn_count==0 & boldness==4
        st_w0 = save_store.default_state()
        st_w0['panels']['徐念薇'].update({'好感': 50, '羞耻': 65, '堕落': 5, '欲望': 20, '被动': 0})
        st_w3 = copy.deepcopy(st_w0)
        st_w3['panels']['徐念薇']['被动'] = 3
        b2_item = {'wardrobe': {'boldness': 2, 'layer': 'outer', 'public_ok': False}, 'worn_count': 0}
        g0 = ic.evaluate_wardrobe_wear_gate(st_w0, '徐念薇', b2_item, privacy='locked_private')
        g3 = ic.evaluate_wardrobe_wear_gate(st_w3, '徐念薇', b2_item, privacy='locked_private')
        self.assertEqual(g0['story_stance'], 'reluctant_negotiate')
        self.assertEqual(g3['story_stance'], 'flustered_comply')
        self.assertFalse(g3['direct_allowed'], 'worn_count==0 must never bypass direct equip')
        b4_item = {'wardrobe': {'boldness': 4, 'layer': 'outer', 'public_ok': False}, 'worn_count': 2}
        st_w4 = copy.deepcopy(st_w3)
        st_w4['panels']['徐念薇']['被动'] = 4
        self.assertFalse(ic.evaluate_wardrobe_wear_gate(st_w4, '徐念薇', b4_item, privacy='locked_private')['direct_allowed'])

        # Lv.4 natural sync agreement (even without clicking exact lv4_sync snippet) unlocks climax>=65; hesitation stays False
        def _run_sync(lv, reply_text='嗯，听你的，我们一起去吧。'):
            st_s = save_store.default_state()
            st_s['presence']['沈知韫']['location'] = st_s['presence']['徐志北']['location'] = '徐家主宅'
            st_s['panels']['沈知韫'].update({'好感': 80, '羞耻': 35, '堕落': 40, '体力': 85, '被动': lv, '高潮': 95})
            st_s['intimate']['scene_active'] = True
            st_s['intimate']['privacy'] = 'locked_private'
            st_s['intimate']['present_actors'] = ['沈知韫']
            st_s['intimate']['control']['沈知韫'] = 20
            st_s['intimate']['host_phys']['climax'] = 58
            st_s['intimate']['host_phys']['vigor'] = 80
            msgs_s = [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': reply_text},
                {'kind': 'narration', 'speaker': '', 'text': '沈知韫主动握住我的下身直到我射出，沈知韫攀上高潮。'},
            ]
            g_empty = {k: {} for k in ('affection_events', 'ds_events', 'shame_events')}
            facts_s = ic.action_facts(msgs_s, ['沈知韫'], player_input='我们一起同步到顶峰吧')
            sp._passive_facts(ic, st_s, {'input': '我们一起同步到顶峰吧', 'messages': msgs_s}, ['沈知韫'], facts_s, g_empty, 'locked_private', '', {'day': 1, 'time': '22:00'})
            meta = ic.advance_intimate_state(
                st_s,
                {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {'沈知韫': ['触发高潮_绝顶清算']}, 'host_events': []},
                scene_state={'privacy': 'locked_private', 'intimate_active': True, 'present_actors': ['沈知韫']},
                active_cast=['沈知韫'], category='C', facts=facts_s,
            )
            return meta['synced_climax'], meta.get('synced_climax_partners')

        sync0, _ = _run_sync(0)
        sync4_hesitate, _ = _run_sync(4, reply_text='我再想想。')
        sync4, partners4 = _run_sync(4)
        self.assertFalse(sync0, 'Lv.0 at host.climax<75 must require >=75')
        self.assertFalse(sync4_hesitate, 'Lv.4 hesitation must NEVER bypass consent')
        self.assertTrue(sync4, 'Lv.4 natural sync agreement in locked_private must unlock synced climax at >=65')
        self.assertEqual(partners4, ['沈知韫'])

        # Micro-beat & phone Lv.3/Lv.4 defense evaluation wired through single-source evaluate_heroine_defense_state
        svc_src = (ROOT / 'story_service.py').read_text(encoding='utf-8')
        self.assertIn('evaluate_heroine_defense_state', svc_src)
        st_lv3 = save_store.default_state()
        st_lv3['panels']['苏婉青'].update({'被动': 3, '羞耻': 70, '堕落': 0, '好感': 40, '欲望': 10})
        def_lv3 = ic.evaluate_heroine_defense_state(st_lv3, '苏婉青')
        self.assertIn('心防已显松动', def_lv3['micro_hint'])
        self.assertFalse(def_lv3['defense_intact'])
        st_lv4 = save_store.default_state()
        st_lv4['panels']['苏婉青'].update({'被动': 4, '羞耻': 60, '堕落': 0, '好感': 40, '欲望': 10})
        def_lv4 = ic.evaluate_heroine_defense_state(st_lv4, '苏婉青')
        self.assertIn('防线已松动', def_lv4['micro_hint'])
        self.assertFalse(def_lv4['defense_intact'])

    # 3. stealth_cover reduces thin_wall noise_risk by 25% + natural _protect_annotation never clears VIGILANCE_01
    def test_03_stealth_cover_noise_reduction_and_natural_annotation(self):
        def _run_noise(with_skill):
            st_n = save_store.default_state()
            st_n['panels']['苏婉青'].update({'好感': 75, '羞耻': 45, '堕落': 30, '体力': 85})
            st_n['intimate']['privacy'] = 'thin_wall'
            st_n['intimate']['scene_active'] = True
            st_n['intimate']['present_actors'] = ['苏婉青']
            if with_skill:
                st_n['mechanics']['host_skills'] = ['stealth_cover']
            notes = []
            ic.advance_intimate_state(
                st_n,
                {'shame_events': {'苏婉青': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
                scene_state={'privacy': 'thin_wall', 'intimate_active': True, 'present_actors': ['苏婉青']},
                active_cast=['苏婉青'], category='C', calc_notes_out=notes,
            )
            return st_n['intimate']['noise_risk'], notes

        n_base, _ = _run_noise(False)
        n_sk, notes_sk = _run_noise(True)
        self.assertGreater(n_base, 0)
        self.assertLess(n_sk, n_base, f'stealth_cover must reduce thin_wall noise_risk: {n_base} vs {n_sk}')
        self.assertTrue(any('暗线风声掩护' in n['text'] for n in notes_sk))

        # Natural _protect_annotation strips VIGILANCE_03 rumor but NEVER strips VIGILANCE_01 witness
        st_a = save_store.default_state()
        st_a['mechanics']['host_skills'] = ['stealth_cover']
        st_a['intimate'].update(privacy='locked_private', present_actors=['苏婉青'])
        v01 = ic._event_tag('VIGILANCE_01')
        v03 = ic._event_tag('VIGILANCE_03')
        ev_a = {'苏婉青': [v01, v03]}
        notes_a = []
        sp._protect_annotation(
            ic, st_a,
            {'messages': [{'kind': 'narration', 'speaker': '', 'text': '徐志北提前藏好了桌角那张带着痕迹的纸条。'}]},
            ['苏婉青'], 'locked_private', ev_a, {'苏婉青': '门外管家捕风捉影起了疑心。'}, 1, 5, notes_a,
        )
        self.assertEqual(ev_a['苏婉青'], [v01], 'VIGILANCE_03 rumor cleared, VIGILANCE_01 witness MUST remain')
        self.assertTrue(notes_a)

    # 4. social_insight (-25->-18 public ctrl, +6 crowd wager, +3 aftercare res heal), biz_mastery (+4 wager), vitality_pacing (vigor_push 8->6)
    def test_04_social_insight_biz_mastery_vitality_pacing_synergy(self):
        # social_insight public control softening (-25 -> -18)
        tp_base = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=60, privacy='open_public', control=10, has_social_insight=False)
        tp_si = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=60, privacy='open_public', control=10, has_social_insight=True)
        self.assertEqual(tp_base['effective_control'], -15)
        self.assertEqual(tp_si['effective_control'], -8)

        # social_insight aftercare resentment heal (+3)
        def _aftercare(with_si):
            st_af = save_store.default_state()
            st_af['panels']['苏婉青'].update({'好感': 75, '羞耻': 45, '体力': 70})
            st_af['npc_mind']['苏婉青']['resentment'] = 30
            st_af['intimate']['afterglow_window']['苏婉青'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False}
            st_af['intimate']['privacy'] = 'locked_private'
            st_af['intimate']['present_actors'] = ['苏婉青']
            if with_si:
                st_af['mechanics']['host_skills'] = ['social_insight']
            facts = [{'heroine': '苏婉青', 'kind': 'care', 'occurred': True, 'result': 'accepted', 'order': 0, 'message_index': 0}]
            ic.advance_intimate_state(
                st_af, {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private', 'present_actors': ['苏婉青']},
                active_cast=['苏婉青'], category='A', facts=facts,
            )
            return st_af['npc_mind']['苏婉青']['resentment']

        self.assertEqual(_aftercare(False), 20)
        self.assertEqual(_aftercare(True), 17)

        # vitality_pacing vigor_push cost 8 -> 6 in both preview and roll_wager_ticket
        with tempfile.TemporaryDirectory() as td:
            st_v = save_store.default_state()
            st_v['cast'] = ['苏婉青']
            st_v['intimate']['present_actors'] = ['苏婉青']
            st_v['intimate']['host_phys']['vigor'] = 50
            p0 = sw.build_wager_preview(st_v, action='强吻苏婉青', daily_tactic='bold', selected_stakes=['vigor_push'])
            t0 = sw.roll_wager_ticket(td, st_v, save_epoch='e1', base_revision='r1', action_sig='sig1', action='强吻苏婉青', daily_tactic='bold', selected_stakes=['vigor_push'])
            self.assertEqual(t0['stakes_committed']['vigor_cost'], 8)

            st_v['mechanics']['host_skills'] = ['vitality_pacing', 'biz_mastery', 'social_insight']
            p1 = sw.build_wager_preview(st_v, action='强吻苏婉青', daily_tactic='bold', selected_stakes=['vigor_push'])
            t1 = sw.roll_wager_ticket(td, st_v, save_epoch='e1', base_revision='r1', action_sig='sig2', action='强吻苏婉青', daily_tactic='bold', selected_stakes=['vigor_push'])
            self.assertEqual(t1['stakes_committed']['vigor_cost'], 6)
            self.assertGreater(p1['effective_score'], p0['effective_score'])

    # 5. scale_wager tiered passive insight_read (+8/+10/+12/+15) & compare/swap specialization chips
    def test_05_scale_wager_passive_tiered_insight_and_spec_chips(self):
        bonuses = {}
        for lv in (1, 2, 3, 4):
            st_p = save_store.default_state()
            st_p['location'] = '市中心顶层公寓'
            st_p['cast'] = ['苏婉青']
            st_p['presence']['徐志北']['location'] = st_p['presence']['苏婉青']['location'] = '市中心顶层公寓'
            st_p['intimate']['present_actors'] = ['苏婉青']
            st_p['panels']['苏婉青']['被动'] = lv
            prev = sw.build_wager_preview(st_p, action='强势逼近苏婉青', daily_tactic='bold')
            chip = next(s for s in prev['available_stakes'] if s['id'] == 'insight_read')
            bonuses[lv] = chip['bonus']
        self.assertEqual(bonuses, {1: 8, 2: 10, 3: 12, 4: 15})

        # compare & swap active specialization wager chips
        st_sp = save_store.default_state()
        st_sp['location'] = '市中心顶层公寓'
        st_sp['cast'] = ['苏婉青']
        st_sp['presence']['徐志北']['location'] = st_sp['presence']['苏婉青']['location'] = '市中心顶层公寓'
        st_sp['intimate'].update(present_actors=['苏婉青'], privacy='locked_private')
        st_sp['mechanics']['specializations'] = {'owned': ['compare', 'swap'], 'equipped': 'compare', 'tried': True}
        prev_cmp = sw.build_wager_preview(st_sp, action='强势试探苏婉青', daily_tactic='bold')
        self.assertTrue(any(s['id'] == 'spec_compare' and s['bonus'] == 6 for s in prev_cmp['available_stakes']))
        st_sp['mechanics']['specializations']['equipped'] = 'swap'
        prev_swp = sw.build_wager_preview(st_sp, action='强势试探苏婉青', daily_tactic='bold')
        self.assertTrue(any(s['id'] == 'spec_swap' and s['bonus'] == 6 for s in prev_swp['available_stakes']))

    # 6. Specializations hold (relaxed + edging bonus), compare (acute_shame +8), swap (control +2 / des +4 / acute +6)
    def test_06_specializations_hold_compare_swap_real_mechanics(self):
        # 6a. hold works on natural slow/悬停 phrasing without exact 15-char match + adds +5 wet / +5 acute_shame on edging heroine
        st_h = save_store.default_state()
        st_h['panels']['沈知韫'].update({'好感': 80, '羞耻': 45, '堕落': 30, '体力': 85, '高潮': 85})
        st_h['intimate'].update(scene_active=True, privacy='locked_private', present_actors=['沈知韫'])
        st_h['intimate']['wetness']['沈知韫'] = 30
        st_h['intimate']['acute_shame']['沈知韫'] = 0
        st_h['mechanics']['specializations'] = {'owned': ['hold'], 'equipped': 'hold', 'tried': True}
        notes_h = []
        prose_h = '我挺身深插进沈知韫深处，刻意放慢节奏稳在边缘。'
        facts_h = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': prose_h}], ['沈知韫'], player_input='放慢动作稳稳悬停折磨她')
        meta_h = ic.advance_intimate_state(
            st_h, {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'locked_private', 'intimate_active': True, 'present_actors': ['沈知韫']},
            active_cast=['沈知韫'], category='C',
            player_input='放慢动作稳稳悬停折磨她',
            prose_text=prose_h,
            facts=facts_h,
            calc_notes_out=notes_h,
        )
        self.assertEqual(meta_h['spec_triggered'], 'hold')
        self.assertGreaterEqual(st_h['intimate']['acute_shame']['沈知韫'], 5)
        self.assertTrue(any('临界维持专精' in n['text'] for n in notes_h))

        # 6b. compare adds +8 acute_shame on non-coercive probe
        st_c = save_store.default_state()
        st_c['panels']['苏婉青'].update({'好感': 75, '羞耻': 55, '堕落': 20, '体力': 85})
        st_c['intimate'].update(privacy='locked_private', present_actors=['苏婉青'])
        st_c['intimate']['acute_shame']['苏婉青'] = 0
        st_c['mechanics']['specializations'] = {'owned': ['compare'], 'equipped': 'compare', 'tried': True}
        notes_c = []
        meta_c = ic.advance_intimate_state(
            st_c, {'shame_events': {'苏婉青': ['心理破冰_暧昧试探']}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'locked_private', 'present_actors': ['苏婉青']},
            active_cast=['苏婉青'], category='B', calc_notes_out=notes_c,
        )
        self.assertEqual(meta_c['spec_triggered'], 'compare')
        self.assertEqual(st_c['intimate']['acute_shame']['苏婉青'], 8)

        # 6c. swap adds control +2, desire +4, acute_shame +6 on handover/reciprocal in locked private
        st_s = save_store.default_state()
        st_s['panels']['徐念薇'].update({'好感': 75, '羞耻': 50, '堕落': 25, '欲望': 40, '体力': 85})
        st_s['intimate'].update(scene_active=True, privacy='locked_private', present_actors=['徐念薇'])
        st_s['intimate']['control']['徐念薇'] = 0
        st_s['intimate']['acute_shame']['徐念薇'] = 0
        st_s['mechanics']['specializations'] = {'owned': ['swap'], 'equipped': 'swap', 'tried': True}
        facts_s = [{'heroine': '徐念薇', 'kind': 'hand_over', 'occurred': True, 'result': 'confirmed', 'order': 0, 'message_index': 0}]
        notes_s = []
        meta_s = ic.advance_intimate_state(
            st_s, {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'locked_private', 'intimate_active': True, 'present_actors': ['徐念薇']},
            active_cast=['徐念薇'], category='B', facts=facts_s, calc_notes_out=notes_s,
        )
        self.assertEqual(meta_s['spec_triggered'], 'swap')
        self.assertEqual(st_s['intimate']['control']['徐念薇'], 5)  # +3 handover + 2 swap
        self.assertEqual(st_s['panels']['徐念薇']['欲望'], 44)
        self.assertEqual(st_s['intimate']['acute_shame']['徐念薇'], 6)

    # 7. Natural Chinese _passive_facts (misunderstood/clarified/lv4_resume/lv4_sync) + strict negation guards
    def test_07_natural_passive_facts_and_negation_guards(self):
        td, root, st, ms, _ = self._make_stage()
        try:
            h = '苏婉青'
            st['panels'][h].update({'好感': 75, '羞耻': 45, '堕落': 35, '体力': 90, '被动': 4})
            st['presence'][h]['location'] = st['presence']['徐志北']['location'] = '市中心顶层公寓'
            st['intimate'].update(privacy='locked_private', present_actors=[h], room_confirmed=True)
            st['intimate']['control'][h] = 20
            g = {k: {} for k in ('affection_events', 'ds_events', 'shame_events')}

            # Natural misunderstood
            f_mis = []
            sp._passive_facts(ic, st, {'input': '聊聊', 'messages': [{'kind': 'dialogue', 'speaker': h, 'text': '刚才我错怪了你，以为你改了午餐安排。'}]}, [h], f_mis, g, 'locked_private', '', {'day': 1, 'time': '12:00'})
            self.assertTrue(any(r['kind'] == 'misunderstood' and r['topic'] == '午餐' for r in f_mis))

            # Negated misunderstood blocked
            f_mis_neg = []
            sp._passive_facts(ic, st, {'input': '聊聊', 'messages': [{'kind': 'dialogue', 'speaker': h, 'text': '我可没误会你，你是真的爽约改了午餐。'}]}, [h], f_mis_neg, g, 'locked_private', '', {'day': 1, 'time': '12:00'})
            self.assertFalse(any(r['kind'] == 'misunderstood' for r in f_mis_neg))

            # Natural lv4_resume & negation block
            st['mechanics']['passive_events'][h]['arrangement'] = {'round': 1, 'message_index': 0, 'lead': 'host', 'practiced': True}
            st['intimate']['withdrawal_tracker'][h] = {'turns': 1, 'source': 'call'}
            tp = ir._compute_tension_from_bundle(ic, st, h, privacy='locked_private')
            plan = ic.relation_options(h, tp, affection=75, shame=45, depravity=35, passive=4, energy=90, privacy='locked_private', room=[h], mind=st['npc_mind'][h], mechanics=st['mechanics'], intimate=st['intimate'], location='市中心顶层公寓', clock={'day': 1, 'time': '12:10'})
            res_snip = next(o['snippet'] for o in plan['options'] if o['id'] == 'lv4_resume')
            f_res = []
            sp._passive_facts(ic, st, {'input': res_snip, 'messages': [{'kind': 'dialogue', 'speaker': h, 'text': '嗯，听你的，我们接着刚才的节奏继续吧。'}]}, [h], f_res, g, 'locked_private', '', {'day': 1, 'time': '12:15'})
            self.assertTrue(any(r['kind'] == 'resume_agreed' for r in f_res))

            f_res_neg = []
            sp._passive_facts(ic, st, {'input': res_snip, 'messages': [{'kind': 'dialogue', 'speaker': h, 'text': '还是算了吧，改天再继续。'}]}, [h], f_res_neg, g, 'locked_private', '', {'day': 1, 'time': '12:15'})
            self.assertFalse(any(r['kind'] == 'resume_agreed' for r in f_res_neg))
        finally:
            td.cleanup()

    # 8. 12 Achievements auto-triggering + category separation + zero second economic reward
    def test_08_achievements_12_auto_triggers_and_no_second_econ(self):
        self.assertEqual(len(sp.ACHIEVEMENTS), 12)
        import shutil
        td, root, st, ms, _ = self._make_stage()
        try:
            shutil.copy2(ROOT / 'injection_core.py', root / 'injection_core.py')
            (root / 'txt文件').mkdir(exist_ok=True)
            shutil.copy2(ROOT / 'txt文件/互动运行配置.json', root / 'txt文件/互动运行配置.json')
            shutil.copy2(ROOT / 'txt文件/事件注册表.json', root / 'txt文件/事件注册表.json')
            store = rr.RoundStore(root)
            svc = SimpleNamespace(root=root, store=store, start=lambda: None, _save_epoch=lambda: 'ep', _read=lambda: {'jobs': {}}, _expire=lambda _: None)
            st['panels']['系统宿主'].update({'积分': 10, '经验值': 150})
            st['panels']['沈知韫'].update({'被动': 3, '好感': 75, '堕落': 35})
            save_store.save_bundle(root, st, ms, save_store.default_recent())
            req = {'request_id': 'lv4-ach-1', 'save_epoch': 'ep', 'base_revision': rr._revision(store._files()), 'target': '沈知韫'}
            sp.upgrade_passive_skill(svc, req)
            st_after, _, _ = save_store.load_bundle(root)
            self.assertEqual(st_after['panels']['系统宿主']['积分'], 10, 'Achievement must NOT grant second economic reward')
            self.assertEqual(st_after['panels']['系统宿主']['经验值'], 0)
            ach_ids = {r['id'] for r in st_after['mechanics']['achievements']}
            self.assertIn('abyss_mastery', ach_ids)

            # Auto-trigger synced_peak, thrill_escape, triple_sensitive, scare_accomplice, heart_unsealed via settle_growth
            st_after['runtime']['action_index'] = 10
            st_after['intimate'].update(scene_active=True, privacy='locked_private', present_actors=['沈知韫'])
            st_after['intimate']['body_dev']['沈知韫'].update({'foot': 60, 'chest': 55, 'hand': 52})
            st_after['vigilance']['位置'] = '徐家主宅'
            st_after['presence']['徐志北']['location'] = '徐家主宅'
            st_after['mechanics']['physiology_history']['沈知韫'].append({'kind': 'resolve', 'day': 2, 'round': 10, 'source': 'remedy_item'})
            facts_g = [{'heroine': '沈知韫', 'kind': 'touch', 'occurred': True, 'eligible': True, 'order': 0, 'message_index': 0}]
            notes_g = sp.settle_growth(
                st_after, copy.deepcopy(st_after), {'synced_climax_partners': ['沈知韫']},
                facts_g, {'input': '贴近', 'messages': []},
                {'cost': {'kind': 'action'}, 'sleep': {'kind': 'none'}, 'present': ['沈知韫'], 'interruption': ''},
                False,
            )
            ach_ids2 = {r['id'] for r in st_after['mechanics']['achievements']}
            self.assertTrue({'abyss_mastery', 'synced_peak', 'thrill_escape', 'triple_sensitive', 'scare_accomplice', 'heart_unsealed'} <= ach_ids2, ach_ids2)
            gv = sp.growth_view(st_after)
            self.assertTrue(all(r['category'] == 'milestone' for r in gv['records']))
            self.assertTrue(all(c.get('effect') for c in gv['choices']))
            self.assertTrue(notes_g)
        finally:
            td.cleanup()

    # 9. Stage 1/2 dynamic growth cues (zero digits) + strict +0 static prefix verification
    def test_09_stage1_stage2_growth_visibility_zero_digits_and_static_zero(self):
        self.assertEqual(save_store.SAVE_SCHEMA_VERSION, 5)
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫', '苏婉青', '徐念薇']
        st['panels']['沈知韫']['被动'] = 4
        st['panels']['苏婉青']['被动'] = 3
        st['panels']['徐念薇']['被动'] = 2
        st['intimate'].update(privacy='locked_private', present_actors=['沈知韫', '苏婉青', '徐念薇'], scene_active=True)
        st['mechanics']['host_skills'] = ['biz_mastery', 'social_insight', 'stealth_cover', 'vitality_pacing']
        st['mechanics']['specializations'] = {'owned': ['swap'], 'equipped': 'swap', 'tried': True}
        st['mechanics']['achievements'] = [{'id': 'synced_peak', 'actor': '沈知韫', 'goal': 'sync', 'round': 3}]

        brief = sc.compile_state_qualitative_brief(st, '')
        self.assertIn('商战统御', brief)
        self.assertIn('本场蓄势【攻守易形】', brief)
        self.assertIn('深层掌控烙印已成', brief)
        self.assertIn('心防已显瓦解', brief)
        self.assertIn('被精准切中思绪时清冷外壳易现刹那失语', brief)
        self.assertIn('同频失守坠落', brief)

        gh = sc.build_gate_hint(st, ['沈知韫', '苏婉青', '徐念薇'])
        self.assertEqual(gh['沈知韫']['被动段'], '深渊支配')
        self.assertEqual(gh['苏婉青']['被动段'], '瓦解')
        self.assertEqual(gh['徐念薇']['被动段'], '滤镜')
        # Zero digits in all gate_hint & host_gate_hint values
        hgh = sc.build_host_gate_hint(st)
        self.assertEqual(hgh.get('本场专精'), '攻守易形')
        self.assertEqual(set(hgh.get('专长') or ()), {'商战统御', '局势斡旋', '暗线风声掩护', '精力调息统筹'})
        self.assertFalse(re.search(r'\d', json.dumps(gh, ensure_ascii=False)))
        self.assertFalse(re.search(r'\d', json.dumps(hgh, ensure_ascii=False)))

        # Strict +0 static prefix guardrail
        st_base = save_store.default_state()
        st3_calm = {**st_base, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '公司'}
        st3_vig = {**st_base, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '徐家主宅'}
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        z1_calm = sc.build_zone1_scene(ROOT, st3_calm, st3_calm['cast'], (), '', mode='dual_stream_v2')
        z1_vig = sc.build_zone1_scene(ROOT, st3_vig, st3_vig['cast'], (), '', mode='dual_stream_v2')
        proj = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        s2 = sc.build_settlement_spec(
            ROOT, st3_calm, proj, text='喝茶', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text='', resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )['system_prompt']
        self.assertLessEqual(len(z0), 6383)
        self.assertEqual(len(z1_calm), 4965)
        self.assertEqual(len(z1_vig), 5757)
        self.assertEqual(len(s2), 10417)

    # 10. voice_director Lv.4 abyss_reflex on real ir.view() list panels + stamina<=35 silence + static +0
    def test_10_voice_director_lv4_abyss_reflex_and_stamina_guard(self):
        list_panels = [
            '[沈知韫] 好感 80 | 堕落 40 | 欲望 50 | 羞耻 40 | 体力 80 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.4',
            '[苏婉青] 好感 70 | 堕落 20 | 欲望 30 | 羞耻 50 | 体力 35 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.4',
            '[徐念薇] 好感 80 | 堕落 35 | 欲望 40 | 羞耻 40 | 体力 85 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.4',
        ]
        intl = {'scene_active': True, 'privacy': 'locked_private', 'control': {'沈知韫': -30, '苏婉青': 0, '徐念薇': 60}}
        tiers = vd.build_heroine_control_voice_tiers(list_panels, intl, ['沈知韫', '苏婉青', '徐念薇'], intimate_active=True, privacy='locked_private')
        self.assertEqual(tiers['沈知韫']['tier'], 'abyss_reflex')
        self.assertNotIn('苏婉青', tiers, 'stamina <= 35 must stay strictly silent')
        self.assertEqual(tiers['徐念薇']['tier'], 'dominated_yield', '>=+45 must keep priority over abyss_reflex')
        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你又在盘算什么。'}]
        sys_a, _ = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s2-pro')
        sys_b, usr_b = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s2-pro', control_tiers=tiers)
        self.assertEqual(sys_a, sys_b, 'voice_director static system_prompt MUST remain +0')
        self.assertIn('control_cues', json.loads(usr_b))

    # 11. World beats 168 + min_passive gating in roll_director_beat
    def test_11_world_beats_162_min_passive_gating(self):
        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        beats = cat['beats']
        self.assertEqual(len(beats), 203)
        self.assertEqual(sum(1 for b in beats if b.get('category') == 'erotic_accident'), 150)
        channels = set(cat['channels'].keys())
        pas_beats = [b for b in beats if int(b.get('min_passive', 0) or 0) > 0]
        self.assertEqual(len(pas_beats), 9)
        for b in pas_beats:
            self.assertIn(b['channel'], channels)
            self.assertTrue(b.get('motif'))
            self.assertNotIn('系统提示', b.get('objective_event', ''))

        # Verify _parse_director_heroine_stats parses 被动 Lv.N
        mem_txt = '[沈知韫] 好感 75 | 堕落 30 | 欲望 35 | 羞耻 55 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 False | 被动 Lv.4\n'
        parsed_st = sp._parse_director_heroine_stats(mem_txt, {})
        self.assertEqual(parsed_st['沈知韫']['pas'], 4)

    # 12. Frontend hasHoldSpec fix + STAT_GUIDE sync + 场景交流规范.md zero stale lies
    def test_12_frontend_hasHoldSpec_fix_and_rule_ssot_consistency(self):
        res = subprocess.run(['node', '--check', str(ROOT / 'story_client.js')], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn("c.id === 'hold' && c.active && Boolean(c.snippet)", js_src)
        self.assertIn('破冰窗口延至羞耻>55', js_src)
        self.assertIn('横向实战专精', js_src)

        rule_src = (ROOT / 'txt文件/场景交流规范.md').read_text(encoding='utf-8')
        self.assertNotIn('剧烈抗拒体力消耗 ×1.25', rule_src)
        self.assertNotIn('深渊支配侵蚀系数 0.65', rule_src)
        self.assertNotIn('每次解锁同步奖励宿主魅力 +1', rule_src)


if __name__ == '__main__':
    unittest.main()

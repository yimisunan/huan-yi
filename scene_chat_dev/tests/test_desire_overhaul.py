#!/usr/bin/env python3
"""Comprehensive regression suite for P0 + P1 + P2 Desire Attribute Overhaul (玩家与三大女主欲望全链路改造)."""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


class DesireOverhaulTests(unittest.TestCase):
    def _mem_file(self, td, state):
        mp = Path(td) / 'mem.txt'
        mp.write_text(save_store.render_memory_txt(state, save_store.default_memory_store()), encoding='utf-8')
        return str(mp)

    # ── P0-1: Stage 1 Visibility, Anti-Shadowing & 3-Heroine Differentiation ──

    def test_01_stage1_visibility_non_intimate_and_no_shadowing(self):
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫', '苏婉青', '徐念薇']
        st['panels']['沈知韫'].update({'欲望': 88, '高潮': 85, '好感': 72})
        st['panels']['苏婉青'].update({'欲望': 100, '高潮': 0, '好感': 72})
        st['panels']['徐念薇'].update({'欲望': 68, '高潮': 0, '好感': 35})
        st['intimate']['wetness'].update({'沈知韫': 85, '苏婉青': 50, '徐念薇': 20})
        st['intimate']['host_phys'].update({'desire': 95, 'climax': 45, 'vigor': 90, 'edging_streak': 0})

        # 1) Outside scene_active: heroine residual desire (>=50), wetness (>=55/75), host_desire (>=70) are ALL visible
        st['intimate']['scene_active'] = False
        b_out = sc.compile_state_qualitative_brief(st, text='我和沈知韫在客厅喝茶')
        self.assertIn('宿主欲火高炽·控欲边缘', b_out)
        self.assertNotIn('射精临界', b_out)
        self.assertIn('体内残欲暗涌未褪', b_out)
        self.assertIn('小穴深处淫水泛滥湿透滑腻', b_out)

        # 2) Inside scene_active: climax=45 does NOT shadow host_desire=95; orgasm=85 does NOT shadow heroine desire=88
        st['intimate']['scene_active'] = True
        b_in = sc.compile_state_qualitative_brief(st, text='我抱住沈知韫亲吻')
        self.assertIn('宿主快感明显攀升', b_in)
        self.assertIn('宿主欲火高炽·控欲边缘', b_in)
        self.assertIn('逼近高潮顶点', b_in)
        self.assertIn('情欲抵至临界', b_in)
        # 3-heroine differentiated flavors (沈88临界 / 苏100破堤 / 徐68低好感屈辱反差)
        self.assertIn('彻底忘却大嫂礼数与婚戒束缚', b_in)
        self.assertIn('越动情眼神越冷刺防备', b_in)
        self.assertIn('腿心阴唇温热湿润、穴口已泛出明显滑腻透明水光', b_in)

        # 3) High host_desire (95) with low climax (10) MUST NOT emit ejaculation warning
        st['intimate']['host_phys'].update({'desire': 95, 'climax': 10})
        b_no_ejac = sc.compile_state_qualitative_brief(st, text='我抱住沈知韫亲吻')
        self.assertIn('宿主欲火高炽·控欲边缘', b_no_ejac)
        self.assertNotIn('临射', b_no_ejac)
        self.assertNotIn('射精临界', b_no_ejac)

    # ── P0-2: Deterministic Engine Bugs & Semantics Fixes ──

    def test_02_ds17_ds18_never_raise_low_desire(self):
        st = save_store.default_state()
        st['cast'] = ['沈知韫', '苏婉青']
        st['panels']['沈知韫']['欲望'] = 10
        st['panels']['苏婉青']['欲望'] = 80
        with tempfile.TemporaryDirectory() as td:
            mf = self._mem_file(td, st)
            r17 = ic.process_desire_stamina_system(
                {'沈知韫': ['触发高潮_绝顶清算'], '苏婉青': ['触发高潮_绝顶清算']}, mf, active_cast=['沈知韫', '苏婉青']
            )
            self.assertEqual(r17['沈知韫']['欲望'], 10)
            self.assertEqual(r17['苏婉青']['欲望'], 35)
            r18 = ic.process_desire_stamina_system(
                {'沈知韫': ['自慰_暗中纾解'], '苏婉青': ['自慰_暗中纾解']}, mf, active_cast=['沈知韫', '苏婉青']
            )
            self.assertEqual(r18['沈知韫']['欲望'], 10)
            self.assertEqual(r18['苏婉青']['欲望'], 40)

    def test_03_edging_bonus_decoupled_from_host_desire_and_breakthrough_cap_165(self):
        # h_edge >= 3 independently awards +0.15 even when h_des < 85
        m0, _ = ic._compute_orgasm_mult(60, 20, host_desire=60, edging_streak=0)
        m_edge_low_des, d_edge = ic._compute_orgasm_mult(60, 20, host_desire=60, edging_streak=3)
        self.assertAlmostEqual(d_edge['edge_bonus'], 0.15, places=4)
        self.assertAlmostEqual(m_edge_low_des - m0, 0.15, places=4)

        # h_des >= 85 independently awards +0.10 when h_edge < 3
        m_des85, d_des85 = ic._compute_orgasm_mult(60, 20, host_desire=88, edging_streak=0)
        self.assertAlmostEqual(d_des85['edge_bonus'], 0.10, places=4)
        self.assertAlmostEqual(m_des85 - m0, 0.10, places=4)

        # Default cap remains 1.50; breakthrough=True lifts cap to 1.65 with +0.12 surge
        m_std, _ = ic._compute_orgasm_mult(
            100, 70, host_charm=85, body_dev={'沈知韫': {'core': 90}}, char_name='沈知韫',
            body_acts=['core'], host_desire=90, edging_streak=3, session_orgasms=2, breakthrough=False,
        )
        m_bt, d_bt = ic._compute_orgasm_mult(
            100, 70, host_charm=85, body_dev={'沈知韫': {'core': 90}}, char_name='沈知韫',
            body_acts=['core'], host_desire=90, edging_streak=3, session_orgasms=2, breakthrough=True,
        )
        self.assertEqual(m_std, 1.50)
        self.assertEqual(m_bt, 1.65)
        self.assertAlmostEqual(d_bt['breakthrough_bonus'], 0.12, places=4)

    def test_04_withdrawal_reignite_only_on_real_stimulus(self):
        st = save_store.default_state()
        st['cast'] = ['徐念薇']
        st['panels']['徐念薇']['欲望'] = 40
        with tempfile.TemporaryDirectory() as td:
            mf = self._mem_file(td, st)
            # With real stimulus + withdrawal_chars -> +4 extra reignite surge
            base = ic.process_desire_stamina_system({'徐念薇': ['刺激_物理']}, mf, active_cast=['徐念薇'], intimate_active=True)
            reign = ic.process_desire_stamina_system(
                {'徐念薇': ['刺激_物理']}, mf, active_cast=['徐念薇'], intimate_active=True, withdrawal_chars={'徐念薇'}
            )
            self.assertEqual(reign['徐念薇']['欲望'] - base['徐念薇']['欲望'], 4)
            # Without real stimulus -> ZERO auto desire surge
            idle = ic.process_desire_stamina_system(
                {}, mf, active_cast=['徐念薇'], withdrawal_chars={'徐念薇'}
            )
            self.assertEqual(idle.get('徐念薇', {}).get('欲望', 40), 40)

    # ── P0-3: Balanced DS Fact Admission + 3-Axis Budget + Negative Guards ──

    def test_05_proven_sense_allows_host_whisper_and_scent_blocks_polite_and_negation(self):
        # 1) Host ear whisper -> channel 3 admitted
        m1 = [{'kind': 'action', 'speaker': '徐志北', 'text': '我凑到沈知韫耳畔低语，温热喘息扫过她耳垂，她呼吸一滞。'}]
        f1 = ic.action_facts(m1, ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 3 and r['heroine'] == '沈知韫' for r in f1))
        self.assertEqual(sp._admit_tags(ic, ['刺激_听觉'], '沈知韫', m1[0]['text'], f1, 'B', False), ['刺激_听觉'])

        # 2) Narration body scent -> channel 2 admitted
        m2 = [{'kind': 'narration', 'speaker': '', 'text': '门内冷幽幽的幽兰体香扑面而来，沈知韫耳根一红。'}]
        f2 = ic.action_facts(m2, ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 2 and r['heroine'] == '沈知韫' for r in f2))
        self.assertEqual(sp._admit_tags(ic, ['刺激_嗅觉'], '沈知韫', m2[0]['text'], f2, 'B', False), ['刺激_嗅觉'])

        # 3) Heroine visual gaze across comma -> channel 1 admitted
        m3 = [{'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫目光停在他领口，脸热心跳，呼吸一滞。'}]
        f3 = ic.action_facts(m3, ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 1 and r['heroine'] == '沈知韫' for r in f3))

        # 4) Negative cases: polite tea, hearsay, negation, hypothetical MUST all return NO sense
        neg_msgs = [
            [{'kind': 'action', 'speaker': '徐志北', 'text': '我把茶杯递到沈知韫手边，茶香飘起，她心跳平稳地点头。'}],
            [{'kind': 'narration', 'speaker': '', 'text': '听说沈知韫刚才被我耳畔低语弄得耳根一红。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '我凑到沈知韫耳畔低语，她神色如常，并未脸热。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '如果我凑到沈知韫耳畔低语，她一定会呼吸一滞。'}],
        ]
        for nm in neg_msgs:
            nf = ic.action_facts(nm, ['沈知韫'])
            self.assertFalse(any(r['kind'] == 'sense' for r in nf), f'False positive sense on: {nm}')

    def test_06_high_impact_ds_tags_tightened_and_3axis_budget(self):
        # 1) Mild wrist touch (rank=1): DS_16 clamped down to DS_14; DS_06 & DS_07 rejected without pressure/humiliation
        m_wrist = [{'kind': 'action', 'speaker': '徐志北', 'text': '我轻触沈知韫的手腕。'}]
        f_wrist = ic.action_facts(m_wrist, ['沈知韫'])
        for r in f_wrist:
            if r['kind'] == 'touch':
                r['eligible'] = ic.permitted_contact(r, 'C', True)
        admitted = sp._admit_tags(
            ic, ['高潮_重度累积', '临界突破_魅力压迫', '临界突破_心理羞辱'],
            '沈知韫', m_wrist[0]['text'], f_wrist, 'C', True,
        )
        self.assertEqual(admitted, ['高潮_轻度累积'])

        # 2) Real pressure / humiliation wording with eligible touch admits DS_06 / DS_07
        m_bt = [{'kind': 'action', 'speaker': '徐志北', 'text': '我俯身逼近搂住沈知韫的腰吻住她的唇，霸道气场压迫得她彻底软了身子，当众羞辱戳破她的口是心非。'}]
        f_bt = ic.action_facts(m_bt, ['沈知韫'])
        for r in f_bt:
            if r['kind'] == 'touch':
                r['eligible'] = ic.permitted_contact(r, 'C', True)
        admitted_bt = sp._admit_tags(
            ic, ['临界突破_魅力压迫', '临界突破_心理羞辱'], '沈知韫', m_bt[0]['text'], f_bt, 'C', True,
        )
        self.assertEqual(admitted_bt, ['临界突破_魅力压迫', '临界突破_心理羞辱'])

        # 3) Empty-fact DS_18 & DS_05 rejected; genuine evidence admitted
        self.assertEqual(sp._admit_tags(ic, ['场景切换_欲望回落', '自慰_暗中纾解'], '沈知韫', '她在房里独自缓了口气。', [], 'A', False), [])
        self.assertEqual(sp._admit_tags(ic, ['自慰_暗中纾解'], '沈知韫', '她关紧门后独自揉弄私处，压着喘息暗中自慰纾解。', [], 'A', False), ['自慰_暗中纾解'])
        self.assertEqual(sp._admit_tags(ic, ['自慰_暗中纾解'], '沈知韫', '她并未自慰，只是坐着发呆。', [], 'A', False), [])
        self.assertEqual(sp._admit_tags(ic, ['场景切换_欲望回落'], '沈知韫', '两人各自整理衣衫离开房间。', [], 'A', False), ['场景切换_欲望回落'])
        self.assertEqual(sp._admit_tags(ic, ['场景切换_欲望回落'], '沈知韫', '她安静坐着。', [], 'A', False, moved=True), ['场景切换_欲望回落'])

        # 4) 3-axis bucket budget allows Desire + Orgasm + Stamina simultaneously without crowding out
        notes = []
        trimmed = sp._ds_tag_budget_trim(
            ic, '沈知韫',
            ['刺激_物理', '临界突破_魅力压迫', '刺激_听觉', '高潮_中度累积', '消耗_轻微焦虑'],
            notes, axis_limit=2, total_limit=4,
        )
        self.assertEqual(trimmed, ['刺激_物理', '临界突破_魅力压迫', '高潮_中度累积', '消耗_轻微焦虑'])
        self.assertTrue(notes)

    # ── P1: Shame Softening, Wardrobe, Scale Wager, Relation Options & Cluster Scaling ──

    def test_07_desire_softens_shame_wardrobe_wager_and_relation_options(self):
        # 1) process_shame_system: desire>=60 (-1), desire>=90 / breakthrough (-2), still bounded by soft cap
        st = save_store.default_state()
        st['panels']['苏婉青'].update({'羞耻': 65, '堕落': 10, '欲望': 0})
        with tempfile.TemporaryDirectory() as td:
            mf = self._mem_file(td, st)
            s_low = ic.process_shame_system({'苏婉青': ['C烈度_中度']}, mf, desire_map={'苏婉青': 20})['苏婉青']
            s_60 = ic.process_shame_system({'苏婉青': ['C烈度_中度']}, mf, desire_map={'苏婉青': 65})['苏婉青']
            s_bt = ic.process_shame_system({'苏婉青': ['C烈度_中度']}, mf, desire_map={'苏婉青': 80}, breakthrough_targets={'苏婉青'})['苏婉青']
            self.assertEqual(s_low - s_60, 1)
            self.assertEqual(s_low - s_bt, 2)

        # 2) Wardrobe wear gate: private high desire softens boldness=2/3, never breaks public/first-wear gates
        st_w = save_store.default_state()
        st_w['panels']['苏婉青'].update({'好感': 48, '堕落': 0, '欲望': 65})
        wd_b2 = {'wardrobe': {'slot': 'outer', 'boldness': 2, 'layer': 'outer', 'public_ok': False}}
        wd_b3 = {'wardrobe': {'slot': 'outer', 'boldness': 3, 'layer': 'outer', 'public_ok': False}}
        g2_low = ic.evaluate_wardrobe_wear_gate(
            {**st_w, 'panels': {**st_w['panels'], '苏婉青': {**st_w['panels']['苏婉青'], '欲望': 10}}},
            '苏婉青', wd_b2, privacy='locked_private',
        )
        g2_high = ic.evaluate_wardrobe_wear_gate(
            st_w, '苏婉青', wd_b2, privacy='locked_private',
        )
        self.assertEqual(g2_low['story_stance'], 'reluctant_negotiate')
        self.assertEqual(g2_high['story_stance'], 'flustered_comply')
        self.assertFalse(g2_high['direct_allowed'])  # first-wear ironclad!
        g3_pub = ic.evaluate_wardrobe_wear_gate(
            {**st_w, 'panels': {**st_w['panels'], '苏婉青': {'好感': 70, '堕落': 20, '欲望': 90}}},
            '苏婉青', wd_b3, privacy='open_public',
        )
        self.assertEqual(g3_pub['story_stance'], 'refuse')  # public refusal ironclad!
        g3_priv_high = ic.evaluate_wardrobe_wear_gate(
            {**st_w, 'panels': {**st_w['panels'], '苏婉青': {'好感': 68, '堕落': 10, '欲望': 75}}},
            '苏婉青', wd_b3, privacy='locked_private',
        )
        self.assertEqual(g3_priv_high['story_stance'], 'flustered_comply')

        # 3) scale_wager: target high desire bonus + host desire>=85 stake with atomic vigor deduct & refund
        st_sw = save_store.default_state()
        st_sw['location'] = '徐家主宅'
        st_sw['cast'] = ['沈知韫']
        st_sw['panels']['沈知韫'].update({'好感': 60, '羞耻': 75, '欲望': 10})
        st_sw['intimate']['host_phys'].update({'desire': 90, 'vigor': 40})
        st_sw['presence']['徐志北']['location'] = '徐家主宅'
        st_sw['presence']['沈知韫']['location'] = '徐家主宅'
        p_low = sw.build_wager_preview(st_sw, action='强行扣住沈知韫的腰吻上去', selection={'option_id': 'C'})
        st_sw['panels']['沈知韫']['欲望'] = 85
        p_high = sw.build_wager_preview(st_sw, action='强行扣住沈知韫的腰吻上去', selection={'option_id': 'C'})
        self.assertTrue(p_low['triggered'] and p_high['triggered'])
        self.assertEqual(p_high['effective_score'] - p_low['effective_score'], 7)
        stake_ids = [s['id'] for s in p_high['available_stakes']]
        self.assertIn('desire_edge_push', stake_ids)
        with tempfile.TemporaryDirectory() as td:
            ticket = sw.roll_wager_ticket(
                td, st_sw, save_epoch='e1', base_revision='r1', action_sig='sig1',
                action='强行扣住沈知韫的腰吻上去', selection={'option_id': 'C'}, selected_stakes=['desire_edge_push'],
            )
            self.assertEqual(ticket['stakes_committed']['vigor_cost'], 6)
            applied = sw.apply_wager_stakes_to_state(st_sw, ticket['stakes_committed'])
            self.assertEqual(applied['vigor_deducted'], 6)
            self.assertEqual(st_sw['intimate']['host_phys']['vigor'], 34)
            sw.refund_wager_stakes_to_state(st_sw, applied)
            self.assertEqual(st_sw['intimate']['host_phys']['vigor'], 40)

        # 4) relation_options: desire>=60 unlocks desire_tease, desire>=85 unlocks desire_break
        prof = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=50, cur_des=88, cur_dep=25, privacy='locked_private')
        opts = ic.relation_options(
            '沈知韫', prof, affection=70, shame=50, depravity=25, passive=2, energy=80,
            privacy='locked_private', room=['沈知韫', '徐志北'], mind={}, mechanics=st['mechanics'],
            intimate=st['intimate'], location='徐家主宅', desire=88,
        )
        opt_ids = {o['id'] for o in opts['options']}
        self.assertIn('desire_tease', opt_ids)
        self.assertIn('desire_break', opt_ids)

    def test_08_cluster_seal_beat_steps_scaling(self):
        st1 = save_store.default_state()
        st1['intimate']['scene_active'] = True
        st1['panels']['苏婉青']['欲望'] = 60
        st3 = copy.deepcopy(st1)
        ev = {'shame_events': {'苏婉青': ['C烈度_深度']}, 'ds_events': {'苏婉青': ['刺激_物理']}, 'host_events': []}
        prose = '我吻住苏婉青的唇，指尖深入她私处轻柔磨蹭。'
        ic.advance_intimate_state(
            st1, ev, scene_state={'intimate_active': True}, active_cast=['苏婉青'],
            category='C', prose_text=prose, body_acts={'苏婉青': ['core']}, beat_steps=1,
        )
        ic.advance_intimate_state(
            st3, ev, scene_state={'intimate_active': True}, active_cast=['苏婉青'],
            category='C', prose_text=prose, body_acts={'苏婉青': ['core']}, beat_steps=3,
        )
        self.assertGreater(st3['intimate']['host_phys']['desire'], st1['intimate']['host_phys']['desire'])
        self.assertGreater(st3['intimate']['wetness']['苏婉青'], st1['intimate']['wetness']['苏婉青'])

    # ── P2: High-Desire World Beats + Voice Director Tiers + Prompt Headroom ──

    def test_09_world_beats_and_voice_director_desire_tiers(self):
        wb = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        high_des_beats = [b for b in wb['beats'] if int(b.get('min_desire') or 0) >= 50]
        self.assertEqual(len(high_des_beats), 6)
        by_h = {}
        for b in high_des_beats:
            for h in b['required_cast']:
                by_h.setdefault(h, []).append(b['min_desire'])
        for h in save_store.HEROINES:
            self.assertEqual(sorted(by_h[h]), [50, 70])

        # Voice director: high desire injects cue; fatigue <= 35 suppresses cue; smart mode triggers on >=70
        panels = {
            '沈知韫': {'欲望': 92, '体力': 80},
            '苏婉青': {'欲望': 80, '体力': 30},  # fatigued -> suppressed
            '徐念薇': {'欲望': 55, '体力': 90},
        }
        tiers = vd.build_heroine_desire_voice_tiers(panels, ['沈知韫', '苏婉青', '徐念薇'])
        self.assertEqual(tiers['沈知韫']['tier'], 'peak')
        self.assertNotIn('苏婉青', tiers)
        self.assertEqual(tiers['徐念薇']['tier'], 'warm')
        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你先出去。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='pro', messages=msgs, intimate_active=False, desire_tiers=tiers))
        _, user_json = vd.build_voice_director_prompt(msgs, tier='pro', tts_model='s3-pro', desire_tiers=tiers)
        payload = json.loads(user_json)
        self.assertIn('沈知韫', payload.get('desire_cues') or {})
        self.assertNotIn('苏婉青', payload.get('desire_cues') or {})

    def test_10_static_prompt_headroom_strictly_within_guardrails(self):
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫', '苏婉青', '徐念薇']
        mem = save_store.render_memory_txt(st, save_store.default_memory_store())
        z0 = sc.build_zone0_global(ROOT)
        z1 = sc.build_zone1_scene(ROOT, st, st['cast'], (), mem)
        spec = sc.build_settlement_spec(ROOT, st, {}, '测试', {'id': 'A', 'text': '测试'}, None, '', {}, {}, mem, {}, {}, None)
        s2_sys = spec['system_prompt']
        self.assertLess(len(z0), 8500)
        self.assertLess(len(z1), 6400)
        self.assertLess(len(s2_sys), 10600, f'Stage 2 static system_prompt exceeded 10600: {len(s2_sys)}')

    # ── P3: Natural Sensory Prose, Host Desire Independence, Stop/Peak False-Positive Guards & Gentle Low Cooling ──

    def test_11_natural_prose_sensory_and_host_sense_isolation(self):
        # 1) Cross-sentence & cross-message heroine visual + olfactory arousal + host arousal
        msgs_both = [
            {
                'kind': 'action', 'speaker': '苏婉青',
                'text': '刚提上去没多久的浅黄蕾丝细肩带顿时又顺着柔白肩头溜滑开一截，一大片晃眼的奶白上胸与紧挤出来的深邃乳沟在暖黄落地灯下几乎毫无遮拦地晃进你眼底。',
            },
            {
                'kind': 'action', 'speaker': '徐志北',
                'text': '你心口一紧，下腹那股滚烫的燥意几乎直冲脑门，温热的指背刻意避开了她赤裸的柔白肩头，把羊绒开衫轻轻搭上去。',
            },
            {
                'kind': 'action', 'speaker': '苏婉青',
                'text': '骤然拉近的距离让苏婉青呼吸明显一乱。身旁青年身上那股干燥炙热的男人气息沉沉压过来，混着她自己身上甜暖的奶白浴香交织在方寸空气里，叫她后背沁出一层细密薄热。双腿在裙摆下不自觉微微并拢，白嫩脚趾也悄悄蜷紧了几分。',
            },
        ]
        f_both = ic.action_facts(msgs_both, ['苏婉青'])
        self.assertFalse(any(r['kind'] == 'stop' for r in f_both), f'刻意避开肩头不应触发 stop: {f_both}')
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 2 and r['heroine'] == '苏婉青' for r in f_both), f_both)
        self.assertTrue(any(r['kind'] == 'host_sense' and r['channel'] == 1 and r['heroine'] == '苏婉青' for r in f_both), f_both)
        ev_smell = '身旁青年身上那股干燥炙热的男人气息沉沉压过来，混着她自己身上甜暖的奶白浴香交织在方寸空气里，叫她后背沁出一层细密薄热'
        self.assertEqual(sp._admit_tags(ic, ['刺激_嗅觉'], '苏婉青', ev_smell, f_both, 'B', False), ['刺激_嗅觉'])

        # 2) Host-only accidental glimpse (heroine unaware; host masks expression "神色如常") -> host_sense ONLY, NO heroine sense!
        msgs_host_only = [
            {
                'kind': 'action', 'speaker': '徐志北',
                'text': '余光避无可避地撞上针织开衫敞开处那片明晃晃的温软白腻，鼻端又正好掠过她俯身时散开的暖甜浴香。小腹深处骤然涌起一股沉实的燥热，呼吸跟着重了半拍，却迅速移开视线，神色如常地靠回椅背。',
            },
            {
                'kind': 'action', 'speaker': '苏婉青',
                'text': '苏婉青全然没察觉，只顺手捻起一块核桃酥咬了一小口。',
            },
        ]
        f_host = ic.action_facts(msgs_host_only, ['苏婉青'])
        self.assertFalse(any(r['kind'] == 'sense' for r in f_host), f'女主毫无察觉时不应虚涨女主 sense: {f_host}')
        self.assertTrue(any(r['kind'] == 'host_sense' and r['heroine'] == '苏婉青' for r in f_host), f_host)

        # advance_intimate_state independently raises host_phys.desire (+4) via host_sense even when ds_events is empty
        st = save_store.default_state()
        st['intimate']['scene_active'] = False
        st['intimate']['host_phys']['desire'] = 0
        notes_h = []
        ic.advance_intimate_state(
            st, {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            active_cast=['苏婉青'], category='B', facts=f_host, calc_notes_out=notes_h,
        )
        self.assertEqual(st['intimate']['host_phys']['desire'], 4)
        self.assertTrue(any(n.get('scope') == 'host_phys' for n in notes_h), notes_h)

        # 3) Cross-message heroine blush after wardrobe slip + thought corroboration of host arousal
        msgs_cross = [
            {
                'kind': 'action', 'speaker': '苏婉青',
                'text': '薄软蕾丝领口登时向左侧一歪，大片晃眼的奶白上胸肌肤与细腻浅陷的肩窝在暖黄落地灯下直白露进你眼底，连左侧饱满浑圆的胸乳上半截都险些跟着晃出领沿。',
            },
            {
                'kind': 'thought', 'speaker': '徐志北',
                'text': '离我不过半臂远，小腹下头彻底绷得发沉发紧。',
            },
            {
                'kind': 'action', 'speaker': '苏婉青',
                'text': '她白皙的胸口随之急促起伏，慌慌张张攥住滑落臂弯的细肩带往上提拢，脸上红得几乎能滴出血来。',
            },
        ]
        f_cross = ic.action_facts(msgs_cross, ['苏婉青'])
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 1 and r['heroine'] == '苏婉青' for r in f_cross), f_cross)
        self.assertTrue(any(r['kind'] == 'host_sense' and r['heroine'] == '苏婉青' for r in f_cross), f_cross)
        self.assertEqual(
            sp._admit_tags(ic, ['刺激_视觉'], '苏婉青', msgs_cross[0]['text'], f_cross, 'B', False),
            ['刺激_视觉'],
        )
        self.assertEqual(
            sp._admit_tags(ic, ['心理破冰_暧昧试探'], '苏婉青', msgs_cross[2]['text'], f_cross, 'B', False),
            ['心理破冰_暧昧试探'],
        )

        # 4) Negative guards: footsteps / non-sexual belly ache / ungrounded thought MUST NOT emit sense or host_sense
        neg_cases = [
            [{'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青听见你从容走近的脚步声，耳根泛红地抬头。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你喝了半杯冰镇冷饮，小腹深处涌起一阵发紧发胀的不适。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你听完报价气得怒火中烧，小腹发紧，喉结微滚。'}],
            [{'kind': 'thought', 'speaker': '徐志北', 'text': '我只是自己胡思乱想，小腹下头绷得发沉发紧。'}],
        ]
        for nm in neg_cases:
            nf = ic.action_facts(nm, ['苏婉青'])
            self.assertFalse(any(r['kind'] in ('sense', 'host_sense') for r in nf), f'False positive sense/host_sense: {nm} -> {nf}')

    def test_12_stop_and_peak_false_positive_guards(self):
        # 1) Everyday prose that must NEVER emit stop
        non_stop_lines = [
            '厚重的雕花木门被人从外侧轻轻推开。',
            '厚重的入户木门向内推开。',
            '她垂眸避开你近在咫尺的视线。',
            '她轻轻别过半张脸避开你过于专注的目光。',
            '你这会儿回去还能避开晚高峰。',
            '你一路避开走廊里走动的秘书。',
            '她缩回脚避开硬木地板的凉意。',
            '你极有分寸地收回手指。',
            '你顺势收回手靠回椅背。',
            '温热的指背刻意避开了她赤裸的柔白肩头。',
            '刚才那点被她推开的微妙挫败在腹底轻轻一滚。',
        ]
        for line in non_stop_lines:
            f = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': line}], ['苏婉青'])
            self.assertFalse(any(r['kind'] == 'stop' for r in f), f'False stop on: {line} -> {f}')

        # 2) Genuine rejection / boundary MUST still emit stop
        real_stop_lines = [
            ('沈知韫', '她冷着脸一把推开你，厉声喝道别碰我。'),
            ('沈知韫', '沈知韫冷着脸抽回手，退后两步。'),
            ('苏婉青', '苏婉青喊道：停下来，到此为止！'),
        ]
        for spk, line in real_stop_lines:
            f = ic.action_facts([{'kind': 'action', 'speaker': spk, 'text': line}], [spk])
            self.assertTrue(any(r['kind'] == 'stop' and r['heroine'] == spk for r in f), f'Missed real stop: {line}')

        # 3) Non-sexual "泄出/泄了/喷涌而出" MUST NEVER emit peak
        non_peak_lines = [
            '苏婉青轻轻叹气，竟罕见地泄出一丝藏在端庄壳子底下的真情绪。',
            '苏婉青像是泄了气一般靠回沙发。',
            '她眼底泄出一丝委屈与叹息。',
            '泪水瞬间从她眼眶喷涌而出。',
        ]
        for line in non_peak_lines:
            f = ic.action_facts([{'kind': 'action', 'speaker': '苏婉青', 'text': line}], ['苏婉青'])
            self.assertFalse(any(r['kind'] == 'peak' for r in f), f'False peak on: {line} -> {f}')

        # 4) Genuine peak climax MUST still emit peak
        for line in ('沈知韫不受控制地彻底泄了。', '沈知韫腰肢骤绷失控喷水泄出爱液。'):
            f = ic.action_facts([{'kind': 'action', 'speaker': '沈知韫', 'text': line}], ['沈知韫'])
            self.assertTrue(any(r['kind'] == 'peak' and r['heroine'] == '沈知韫' for r in f), f'Missed real peak: {line}')

    def test_13_low_desire_gentle_cooling_preserves_high_desire_contract(self):
        st = save_store.default_state()
        st['cast'] = ['苏婉青']
        st['panels']['苏婉青'].update({'好感': 64, '羞耻': 90, '堕落': 4, '欲望': 6, '体力': 89})
        with tempfile.TemporaryDirectory() as td:
            mf = self._mem_file(td, st)
            # Same-scene low desire (0 < des < 35, 0h): B cools -1, A cools -2, SHAME_19 cools 0
            r_b = ic.process_desire_stamina_system(
                {}, mf, active_cast=['苏婉青'], allow_natural_cooling=True, action_category='B', elapsed_hours=0,
            )['苏婉青']['欲望']
            r_a = ic.process_desire_stamina_system(
                {}, mf, active_cast=['苏婉青'], allow_natural_cooling=True, action_category='A', elapsed_hours=0,
            )['苏婉青']['欲望']
            r_sh19 = ic.process_desire_stamina_system(
                {}, mf, active_cast=['苏婉青'], shame_events={'苏婉青': ['心理破冰_暧昧试探']},
                allow_natural_cooling=True, action_category='B', elapsed_hours=0,
            )['苏婉青']['欲望']
            self.assertEqual(r_b, 5)
            self.assertEqual(r_a, 4)
            self.assertEqual(r_sh19, 6)

            # High desire (>=35) or elapsed_hours >= 1 keeps original full cooling (-5 A / -3 B / -5 per hour)
            st['panels']['苏婉青']['欲望'] = 50
            mf2 = self._mem_file(td, st)
            r_hi_a = ic.process_desire_stamina_system(
                {}, mf2, active_cast=['苏婉青'], allow_natural_cooling=True, action_category='A', elapsed_hours=0,
            )['苏婉青']['欲望']
            self.assertEqual(r_hi_a, 45)

        # Host low desire (<35, same location, 0h) cools gently (-2 on A); >=35 keeps -6 on A
        st_h = save_store.default_state()
        st_h['intimate']['scene_active'] = False
        st_h['intimate']['host_phys']['desire'] = 8
        ic.advance_intimate_state(st_h, {}, active_cast=['苏婉青'], category='A', elapsed_hours=0)
        self.assertEqual(st_h['intimate']['host_phys']['desire'], 6)
        st_h['intimate']['host_phys']['desire'] = 40
        ic.advance_intimate_state(st_h, {}, active_cast=['苏婉青'], category='A', elapsed_hours=0)
        self.assertEqual(st_h['intimate']['host_phys']['desire'], 34)

    # ── P4: Frontstage Early/Mid Single-Slot Anchors, Late Anti-Checklist Compression & Zero-Load Hooks ──

    def test_14_frontstage_early_mid_anchors_and_late_compression(self):
        # 1) Desire 0 / host 0 stays clean with zero desire prose
        st0 = save_store.default_state()
        st0['location'] = '市中心顶层公寓'
        st0['cast'] = ['苏婉青']
        st0['presence']['徐志北']['location'] = '市中心顶层公寓'
        st0['presence']['苏婉青']['location'] = '市中心顶层公寓'
        st0['panels']['苏婉青'].update({'好感': 64, '羞耻': 90, '堕落': 4, '欲望': 0, '体力': 89})
        st0['intimate']['host_phys'].update({'desire': 0, 'climax': 0, 'vigor': 100})
        st0['intimate'].update({'scene_active': False, 'privacy': 'semi_open'})
        b0 = sc.compile_state_qualitative_brief(st0, text='和苏婉青聊天')
        self.assertNotIn('薄羞微热', b0)
        self.assertNotIn('微躁余温', b0)

        # 2) Early daily warmth (desire=25, host_desire=28) surfaces single-slot cues for both host & heroine
        st_early = copy.deepcopy(st0)
        st_early['panels']['苏婉青'].update({'欲望': 25})
        st_early['intimate']['host_phys'].update({'desire': 28})
        b_early = sc.compile_state_qualitative_brief(st_early, text='和苏婉青聊天')
        self.assertIn('微躁余温', b_early)
        self.assertIn('薄羞微热', b_early)
        self.assertNotIn('方才', b_early)

        # 3) Mid daily warmth (desire=38, host_desire=48) + delta pulse across threshold 35 replaces early cue (no stacking)
        st_mid = copy.deepcopy(st0)
        st_mid['panels']['苏婉青'].update({'好感': 72, '羞耻': 65, '堕落': 20, '欲望': 38})
        st_mid['intimate']['host_phys'].update({'desire': 48})
        st_mid['last_settlement'] = {'changes': [{'target': '苏婉青', 'attribute': '欲望', 'before': 33, 'after': 38, 'delta': 5}]}
        b_mid = sc.compile_state_qualitative_brief(st_mid, text='和苏婉青聊天')
        self.assertIn('刚被方才那一瞬勾得升温', b_mid)
        self.assertIn('耳尖与颈侧余热未退', b_mid)
        self.assertIn('目光易在她曲线处多停半拍', b_mid)
        self.assertNotIn('薄羞微热', b_mid)
        self.assertNotIn('微躁余温', b_mid)

        # 4) Late intimate anti-checklist compression: folds 商业外行, deduplicates peak+desire body prose, skips conflicting 卵泡清醒期
        st_late = copy.deepcopy(st0)
        st_late['panels']['苏婉青'].update({'好感': 82, '羞耻': 30, '堕落': 65, '欲望': 92, '高潮': 82, '体力': 40, '内射': 3})
        st_late['intimate']['wetness']['苏婉青'] = 80
        st_late['intimate']['acute_shame']['苏婉青'] = 55
        st_late['intimate']['host_phys'].update({'desire': 90, 'climax': 85, 'vigor': 60, 'edging_streak': 3})
        st_late['intimate'].update({'scene_active': True, 'privacy': 'locked_private'})
        b_late = sc.compile_state_qualitative_brief(st_late, text='抱紧苏婉青')
        self.assertNotIn('商业外行', b_late)
        self.assertNotIn('清朗充沛', b_late)
        self.assertNotIn('沉甸大奶起伏泛红', b_late)
        self.assertIn('逼近高潮顶点', b_late)
        self.assertIn('情欲抵至临界', b_late)
        self.assertIn('宿主欲火高炽·控欲边缘', b_late)
        self.assertLess(len(b_late), 1150, f'Late Zone 2 should stay compressed (<1150), got {len(b_late)}')

    def test_15_midgame_options_wager_voice_phone_and_frontend_hooks(self):
        import micro_interaction as mi

        # 1) relation_options midgame desire_warm_probe (25..59) & host_desire_press (>=40)
        st = save_store.default_state()
        st['intimate']['privacy'] = 'semi_open'
        st['intimate']['host_phys']['desire'] = 45
        prof = ic.compute_tension_profile('苏婉青', cur_aff=64, cur_shame=80, cur_des=30, cur_dep=4, privacy='semi_open')
        ro_warm = ic.relation_options(
            '苏婉青', prof, affection=64, shame=80, depravity=4, passive=1, energy=85,
            privacy='semi_open', room=['苏婉青', '徐志北'], mind={}, mechanics=st['mechanics'],
            intimate=st['intimate'], location='市中心顶层公寓', desire=30,
        )
        self.assertIn('desire_warm_probe', {o['id'] for o in ro_warm['options']})

        ro_host = ic.relation_options(
            '苏婉青', prof, affection=64, shame=80, depravity=4, passive=1, energy=85,
            privacy='semi_open', room=['苏婉青', '徐志北'], mind={}, mechanics=st['mechanics'],
            intimate=st['intimate'], location='市中心顶层公寓', desire=10,
        )
        self.assertIn('host_desire_press', {o['id'] for o in ro_host['options']})

        # 2) scale_wager midgame target_desire 35..59 adds +2 transitional bonus
        st_sw = save_store.default_state()
        st_sw['location'] = '徐家主宅'
        st_sw['cast'] = ['沈知韫']
        st_sw['presence']['徐志北']['location'] = '徐家主宅'
        st_sw['presence']['沈知韫']['location'] = '徐家主宅'
        st_sw['panels']['沈知韫'].update({'好感': 60, '羞耻': 75, '欲望': 10})
        p10 = sw.build_wager_preview(st_sw, action='强行扣住沈知韫的腰吻上去', selection={'option_id': 'C'})
        st_sw['panels']['沈知韫']['欲望'] = 40
        p40 = sw.build_wager_preview(st_sw, action='强行扣住沈知韫的腰吻上去', selection={'option_id': 'C'})
        self.assertEqual(p40['effective_score'] - p10['effective_score'], 2)

        # 3) voice_director mild tier (30..49) populates cue without forcing smart mode activation
        tiers_m = vd.build_heroine_desire_voice_tiers({'苏婉青': {'欲望': 35, '体力': 80}}, ['苏婉青'])
        self.assertEqual(tiers_m['苏婉青']['tier'], 'mild')
        self.assertFalse(vd.should_run_voice_director(
            'smart', tier='pro', messages=[{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '你先坐。'}],
            intimate_active=False, desire_tiers=tiers_m,
        ))

        # 4) micro_interaction phone anchor reflects residual warmth when desire >= 35 & resentment < 30
        st_ph = save_store.default_state()
        st_ph['panels']['苏婉青'].update({'好感': 66, '羞耻': 75, '堕落': 10, '欲望': 40})
        anc_warm = mi._voice_anchor_for_state('苏婉青', st_ph)
        self.assertIn('方才余热未散', anc_warm)
        st_ph['npc_mind']['苏婉青']['resentment'] = 35
        anc_res = mi._voice_anchor_for_state('苏婉青', st_ph)
        self.assertNotIn('方才余热未散', anc_res)

        # 5) Frontend hooks wired & CSS guardrails preserved
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        css_txt = (ROOT / 'story_client.css').read_text(encoding='utf-8')
        self.assertIn("if (attr === '宿主欲望' && Number(c?.delta || 0) > 0) return 12;", js_txt)
        self.assertIn('hasPresentHeroine', js_txt)
        self.assertIn('body:not(.is-intimate-stage):not(.is-vigilant-stage) .ambient-mood-rim', css_txt)
        self.assertIn('body:not(.is-intimate-stage):not(.is-vigilant-stage) .galgame-hero-aura', css_txt)
        self.assertIn('[data-desire-tier="warm"]', css_txt)
        self.assertIn('[data-desire-tier="high"]', css_txt)
        self.assertIn('[data-desire-tier="peak"]', css_txt)
        self.assertLess(len(css_txt.splitlines()), 7500)

    def test_16_adversarial_edge_cases_and_runtime_pulse_wiring(self):
        import json
        import shutil
        import tempfile
        import interaction_runtime as ir
        import micro_interaction as mi
        import story_compiler as sc
        import 存档清理器 as cleaner

        # 1) P0-1: material_delivery_v2 wires data.json last_settlement into Stage 1 user_delta and strips from Stage 2
        with tempfile.TemporaryDirectory() as td:
            from flask import Flask
            import story_service as ss
            dst = Path(td)
            for fn in ('injection_core.py', 'round_runtime.py', 'save_store.py', 'story_compiler.py',
                       'relationship_query.py', 'interaction_runtime.py', 'story_progression.py',
                       'story_service.py', '存档清理器.py'):
                if (ROOT / fn).is_file():
                    shutil.copy2(ROOT / fn, dst / fn)
            shutil.copytree(ROOT / 'txt文件', dst / 'txt文件')
            cache_dir = dst / 'txt文件/.story-reading'
            if cache_dir.exists():
                shutil.rmtree(cache_dir)
            for rel, txt in cleaner._initial_templates().items():
                p = dst / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(txt, encoding='utf-8')
            app = Flask(__name__)
            svc = ss.register_story_routes(app, dst)
            st_iso, layers_iso, _ = save_store.load_bundle(dst, svc.store._files())
            st_iso['panels']['沈知韫'].update({'好感': 62, '羞耻': 70, '堕落': 10, '欲望': 38, '体力': 90})
            st_iso['intimate'].update({'scene_active': False, 'privacy': 'semi_open', 'present_actors': ['沈知韫', '徐志北']})
            save_store.save_bundle(dst, st_iso, layers_iso)
            (dst / 'data.json').write_text(json.dumps({
                'round': 0,
                'sceneTitle': '徐家主宅',
                'storyNodes': [],
                'presence': st_iso['presence'],
                'last_settlement': {
                    'changes': [{'target': '沈知韫', 'attribute': '欲望', 'before': 32, 'after': 38, 'delta': 6}],
                },
                'state_version': 0,
            }, ensure_ascii=False), encoding='utf-8')
            client = app.test_client()
            tok = client.get('/api/story/bridge-info').get_json()['token']
            live = client.get('/api/story/live').get_json()
            created = client.post('/api/story/tasks', headers={'X-Story-Client': '1'}, json={
                'request_id': 'req-des-pulse-1',
                'base_revision': live['revision'],
                'save_epoch': live['save_epoch'],
                'entry_mode': 'live_interaction',
                'action': '继续当前剧情',
                'selection': {'segment_id': '', 'option_id': 'BEGIN'},
            }).get_json()
            self.assertEqual(created['task']['status'], 'queued')
            claimed_resp = client.post('/api/story/worker/claim', headers={'X-Story-Bridge': tok}, json={
                'model': {'key': '["CHAT","p","m"]', 'function_type': 'CHAT', 'provider_id': 'p',
                          'provider_name': 'Prov', 'model_id': 'm', 'pricing_configured': True},
            }).get_json()
            self.assertIn('task', claimed_resp, f'claim failed: {claimed_resp}')
            claimed = claimed_resp['task']
            mat = client.post(f"/api/story/worker/{claimed['request_id']}/material", headers={'X-Story-Bridge': tok}, json={
                'lease': claimed['lease'],
                'chat_id': 'chat-t16',
                'participant_id': 'card-t16',
                'delivery_version': 2,
                'protocol_mode': 'dual_stream_v2',
                'synced_zone0_sha256': '',
                'synced_zone1_sha256': '',
                'last_committed_sequence': 0,
                'is_fresh_session': True,
            }).get_json()
            self.assertIn('刚被方才那一瞬勾得升温', mat.get('input_text', ''))
            self.assertNotIn('last_settlement', json.dumps(mat.get('settlement_spec'), ensure_ascii=False))

        # Stale last_settlement (after != current desire) must NOT falsely fire pulse
        st_stale = save_store.default_state()
        st_stale['location'] = '市中心顶层公寓'
        st_stale['cast'] = ['苏婉青']
        st_stale['presence']['徐志北']['location'] = '市中心顶层公寓'
        st_stale['presence']['苏婉青']['location'] = '市中心顶层公寓'
        st_stale['panels']['苏婉青'].update({'好感': 66, '羞耻': 70, '欲望': 26, '体力': 85})
        st_stale['intimate'].update({'scene_active': False, 'privacy': 'semi_open'})
        st_stale['last_settlement'] = {'changes': [{'target': '苏婉青', 'attribute': '欲望', 'before': 32, 'after': 38, 'delta': 6}]}
        b_stale = sc.compile_state_qualitative_brief(st_stale, text='聊天')
        self.assertNotIn('刚被方才那一瞬勾得升温', b_stale)

        # 2) P1-2: Host desire 45..69 solo / with 徐承邺 never leaks "她曲线"
        st_solo = save_store.default_state()
        st_solo['cast'] = ['徐承邺']
        st_solo['intimate']['present_actors'] = ['徐志北', '徐承邺']
        st_solo['intimate']['host_phys'].update({'desire': 55, 'climax': 0, 'vigor': 100})
        b_solo = sc.compile_state_qualitative_brief(st_solo, text='和徐承邺寒暄')
        self.assertNotIn('她曲线', b_solo)
        self.assertIn('沉闷燥意', b_solo)

        # 3) P1-3: Heroine daily 20..49 respects 徐承邺/open_public mask, contact_stopped, afterglow, pending
        st_pub = copy.deepcopy(st_stale)
        st_pub['panels']['苏婉青'].update({'欲望': 40})
        st_pub['cast'] = ['苏婉青', '徐承邺']
        st_pub['intimate']['present_actors'] = ['苏婉青', '徐承邺', '徐志北']
        st_pub['intimate']['privacy'] = 'open_public'
        b_pub = sc.compile_state_qualitative_brief(st_pub, text='一起喝茶')
        self.assertIn('人前依旧强端端庄体面与分寸', b_pub)
        self.assertNotIn('目光却发软躲闪', b_pub)

        st_stop = copy.deepcopy(st_stale)
        st_stop['panels']['苏婉青'].update({'欲望': 40})
        st_stop['contact_stopped'] = True
        self.assertNotIn('耳尖与颈侧余热未退', sc.compile_state_qualitative_brief(st_stop, text='退开一步'))

        st_ag = copy.deepcopy(st_stale)
        st_ag['panels']['苏婉青'].update({'欲望': 40})
        st_ag['intimate']['afterglow_window']['苏婉青'] = {'turns': 2}
        self.assertNotIn('耳尖与颈侧余热未退', sc.compile_state_qualitative_brief(st_ag, text='休息'))

        st_pend = copy.deepcopy(st_stale)
        st_pend['panels']['苏婉青'].update({'欲望': 40})
        st_pend['npc_mind']['苏婉青']['relations'] = {'pending': {'玩家暂停': 1}, 'shared': {}}
        self.assertNotIn('耳尖与颈侧余热未退', sc.compile_state_qualitative_brief(st_pend, text='说话'))

        # 4) P1-4: relation_options guards (Day-1 沈知韫 glass wall, host_energy=0, pending, desire=65 cliff, public_mask_active)
        st_ro = save_store.default_state()
        st_ro['intimate']['privacy'] = 'semi_open'
        st_ro['intimate']['host_phys']['desire'] = 50
        prof_szy = ic.compute_tension_profile('沈知韫', cur_aff=52, cur_shame=100, cur_des=30, cur_dep=0, privacy='semi_open')
        ro_szy = ic.relation_options(
            '沈知韫', prof_szy, affection=52, shame=100, depravity=0, passive=0, energy=90,
            privacy='semi_open', room=['沈知韫', '徐志北'], mind={}, mechanics=st_ro['mechanics'],
            intimate=st_ro['intimate'], location='徐家主宅', desire=30,
        )
        self.assertNotIn('desire_warm_probe', {o['id'] for o in ro_szy['options']})

        prof_swq = ic.compute_tension_profile('苏婉青', cur_aff=66, cur_shame=75, cur_des=65, cur_dep=10, privacy='semi_open')
        ro_no_he = ic.relation_options(
            '苏婉青', prof_swq, affection=66, shame=75, depravity=10, passive=1, energy=85, host_energy=0,
            privacy='semi_open', room=['苏婉青', '徐志北'], mind={}, mechanics=st_ro['mechanics'],
            intimate=st_ro['intimate'], location='市中心顶层公寓', desire=35,
        )
        self.assertNotIn('desire_warm_probe', {o['id'] for o in ro_no_he['options']})

        ro_pend = ic.relation_options(
            '苏婉青', prof_swq, affection=66, shame=75, depravity=10, passive=1, energy=85,
            privacy='semi_open', room=['苏婉青', '徐志北'],
            mind={'relations': {'pending': {'旧账': 1}, 'shared': {}}}, mechanics=st_ro['mechanics'],
            intimate=st_ro['intimate'], location='市中心顶层公寓', desire=35,
        )
        self.assertNotIn('desire_warm_probe', {o['id'] for o in ro_pend['options']})

        ro_65 = ic.relation_options(
            '苏婉青', prof_swq, affection=66, shame=75, depravity=10, passive=1, energy=85,
            privacy='semi_open', room=['苏婉青', '徐志北'], mind={}, mechanics=st_ro['mechanics'],
            intimate=st_ro['intimate'], location='市中心顶层公寓', desire=65,
        )
        self.assertIn('desire_warm_probe', {o['id'] for o in ro_65['options']})

        prof_pm = ic.compute_tension_profile('苏婉青', cur_aff=66, cur_shame=75, cur_des=35, cur_dep=10,
                                             privacy='semi_open', public_mask_active=True)
        ro_pm = ic.relation_options(
            '苏婉青', prof_pm, affection=66, shame=75, depravity=10, passive=1, energy=85,
            privacy='semi_open', room=['苏婉青', '徐志北'], mind={}, mechanics=st_ro['mechanics'],
            intimate=st_ro['intimate'], location='市中心顶层公寓', desire=35,
        )
        pm_ids = {o['id'] for o in ro_pm['options']}
        self.assertIn('public_mask_whisper', pm_ids)
        self.assertNotIn('desire_warm_probe', pm_ids)

        # 5) P1-5: micro_interaction live channel never leaks 回信措辞; phone channel guards stamina/afterglow/pending
        st_mi = save_store.default_state()
        st_mi['panels']['苏婉青'].update({'好感': 66, '羞耻': 75, '堕落': 10, '欲望': 42, '体力': 80})
        self.assertNotIn('回信措辞', mi._voice_anchor_for_state('苏婉青', st_mi, channel='live'))
        st_mi_low = copy.deepcopy(st_mi)
        st_mi_low['panels']['苏婉青']['体力'] = 10
        self.assertNotIn('方才余热未散', mi._voice_anchor_for_state('苏婉青', st_mi_low, channel='phone'))
        st_mi_ag = copy.deepcopy(st_mi)
        st_mi_ag['intimate']['afterglow_window']['苏婉青'] = {'turns': 1}
        self.assertNotIn('方才余热未散', mi._voice_anchor_for_state('苏婉青', st_mi_ag, channel='phone'))
        st_mi_pd = copy.deepcopy(st_mi)
        st_mi_pd['npc_mind']['苏婉青']['relations'] = {'pending': {'空间': 1}, 'shared': {}}
        self.assertNotIn('方才余热未散', mi._voice_anchor_for_state('苏婉青', st_mi_pd, channel='phone'))

        # 6) P1-6: voice_director mild dropped on intimate_level>=1, pruned on resentful_cold/exposed_cornered, low priority & multi-heroine merge
        msgs_vd = [
            {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '你别靠这么近。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '先坐下说。'},
        ]
        des_both = vd.build_heroine_desire_voice_tiers(
            {'苏婉青': {'欲望': 55, '体力': 80}, '沈知韫': {'欲望': 35, '体力': 80}},
            ['苏婉青', '沈知韫'],
        )
        _, u_int = vd.build_voice_director_prompt(
            msgs_vd, target_indices=[0, 1], tier='pro', tts_model='s2.1-pro', intimate_level=1, desire_tiers=des_both,
        )
        u_int_obj = json.loads(u_int)
        self.assertIn('苏婉青', u_int_obj.get('desire_cues', {}))
        self.assertNotIn('沈知韫', u_int_obj.get('desire_cues', {}))

        _, u_daily = vd.build_voice_director_prompt(
            msgs_vd, target_indices=[0, 1], tier='pro', tts_model='s2.1-pro', intimate_level=0, desire_tiers=des_both,
        )
        u_daily_obj = json.loads(u_daily)
        self.assertIn('苏婉青', u_daily_obj.get('desire_cues', {}))
        self.assertIn('沈知韫', u_daily_obj.get('desire_cues', {}))

        _, u_res = vd.build_voice_director_prompt(
            msgs_vd, target_indices=[0, 1], tier='pro', tts_model='s2.1-pro', intimate_level=0, desire_tiers=des_both,
            hidden_tiers={'苏婉青': {'tier': 'resentful_cold', 'cue': '冷硬克制'}},
            vigilance_tiers={'沈知韫': {'tier': 'exposed_cornered', 'cue': '压低防备'}},
        )
        u_res_obj = json.loads(u_res)
        self.assertNotIn('desire_cues', u_res_obj)

        # 4-cue cap: mild must NOT evict depravity_cues or cycle_cues
        _, u_cap = vd.build_voice_director_prompt(
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '怎么了。'}], target_indices=[0],
            tier='pro', tts_model='s2.1-pro', intimate_level=0,
            shame_tiers={'沈知韫': {'tier': 'shame', 'cue': 's'}},
            control_tiers={'沈知韫': {'tier': 'ctrl', 'cue': 'c'}},
            depravity_tiers={'沈知韫': {'tier': 'deep', 'cue': 'd'}},
            cycle_tiers={'沈知韫': {'tier': 'ovulation_heat', 'cue': 'o'}},
            desire_tiers={'沈知韫': {'tier': 'mild', 'cue': 'm'}},
        )
        u_cap_obj = json.loads(u_cap)
        self.assertIn('depravity_cues', u_cap_obj)
        self.assertIn('cycle_cues', u_cap_obj)
        self.assertNotIn('desire_cues', u_cap_obj)


if __name__ == '__main__':
    unittest.main(verbosity=2)

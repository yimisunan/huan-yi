import copy
import json
import tempfile
import unittest
from pathlib import Path

import injection_core as ic
import interaction_runtime as ir
import save_store
import story_compiler as sc
import story_progression as sp

ROOT = Path(__file__).resolve().parents[2]


class PhysiologyP2CycleAndFingerprintsTests(unittest.TestCase):
    def _make_memory(self, td, state):
        mp = Path(td) / '存档' / '全局记忆库.txt'
        mp.parent.mkdir(parents=True, exist_ok=True)
        save_store.save_bundle(Path(td), state, save_store.default_layers())
        return mp

    def test_01_four_phase_cycle_order_and_legacy_compat(self):
        """10-day HPG cycle follows 温养休整(0,1)→卵泡清醒(2..5)→排卵高欲(6,7)→黄体敏倦(8,9) while preserving 安全期/常规期/危险期."""
        expected_h = {
            0: ('温养休整期', '安全期'),
            1: ('温养休整期', '安全期'),
            2: ('卵泡清醒期', '常规期'),
            3: ('卵泡清醒期', '常规期'),
            4: ('卵泡清醒期', '常规期'),
            5: ('卵泡清醒期', '常规期'),
            6: ('排卵高欲期', '危险期'),
            7: ('排卵高欲期', '危险期'),
            8: ('黄体敏倦期', '常规期'),
            9: ('黄体敏倦期', '常规期'),
        }
        # 沈知韫 offset=0, so day=10..19 covers pos=0..9 cleanly
        for pos, (exp_hp, exp_legacy) in expected_h.items():
            day = 10 + pos
            det = ic.determine_cycle_detail('沈知韫', day)
            self.assertEqual(det['hormone_phase'], exp_hp, f'pos={pos}')
            self.assertEqual(det['phase'], exp_legacy, f'pos={pos}')
            self.assertEqual(ic.determine_cycle_phase('沈知韫', day), exp_legacy, f'legacy pos={pos}')
        info = ic.physiology_cycle_info(16)
        self.assertEqual(info['沈知韫']['hormone_phase'], '排卵高欲期')
        self.assertEqual(info['沈知韫']['phase'], '危险期')

    def test_02_four_phase_gameplay_effects_and_soft_guidance(self):
        """Warm-rest gives gentle care +1 aff / 1.5x healing & soft guidance on heavy core sex; ovulation lowers SIS & boosts wetness; luteal boosts chest dev."""
        with tempfile.TemporaryDirectory() as td:
            st = save_store.default_state()
            st['panels']['沈知韫'].update({'好感': 60, '羞耻': 60, '欲望': 40, '体力': 40})
            mp = self._make_memory(td, st)

            # 1) Warm-rest gentle care gives extra +1 affection vs follicular
            phys_warm = {'沈知韫': ic.determine_cycle_detail('沈知韫', 10)}  # pos=0 温养休整期
            phys_foll = {'沈知韫': ic.determine_cycle_detail('沈知韫', 12)}  # pos=2 卵泡清醒期
            aff_warm = ic.process_affection_system(
                {'沈知韫': [ic._event_tag('AFFECTION_03')]}, {}, str(mp),
                physiology_map=phys_warm, care_targets={'沈知韫'},
            )['沈知韫']
            aff_foll = ic.process_affection_system(
                {'沈知韫': [ic._event_tag('AFFECTION_03')]}, {}, str(mp),
                physiology_map=phys_foll, care_targets={'沈知韫'},
            )['沈知韫']
            self.assertEqual(aff_warm - aff_foll, 1)

            # 2) Warm-rest soft guidance: heavy core sex adds extra -5 stamina and +6 resentment (non-core hand does NOT)
            ds_warm_core = ic.process_desire_stamina_system(
                {}, str(mp), active_cast=['沈知韫'],
                shame_events={'沈知韫': [ic._event_tag('SHAME_04')]},
                body_acts={'沈知韫': ['core']},
                physiology_map=phys_warm,
            )['沈知韫']
            ds_warm_hand = ic.process_desire_stamina_system(
                {}, str(mp), active_cast=['沈知韫'],
                shame_events={'沈知韫': [ic._event_tag('SHAME_04')]},
                body_acts={'沈知韫': ['hand']},
                physiology_map=phys_warm,
            )['沈知韫']
            self.assertEqual(ds_warm_hand['体力'] - ds_warm_core['体力'], 5)

            st_mind_core = copy.deepcopy(st)
            sp.advance_npc_mind(
                st_mind_core, active_cast=['沈知韫'],
                events={'shame_events': {'沈知韫': [ic._event_tag('SHAME_04')]}, 'affection_events': {}, 'ds_events': {}},
                action_category='C', engine=ic, physiology_map=phys_warm, body_acts={'沈知韫': ['core']},
            )
            self.assertEqual(st_mind_core['npc_mind']['沈知韫']['resentment'], 6)

            st_mind_heal = copy.deepcopy(st)
            st_mind_heal['npc_mind']['沈知韫']['resentment'] = 30
            sp.advance_npc_mind(
                st_mind_heal, active_cast=['沈知韫'],
                events={'shame_events': {}, 'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_03')]}, 'ds_events': {}},
                action_category='A', engine=ic, physiology_map=phys_warm,
            )
            # base heal 12 * 1.5 = 18 -> 30 - 18 = 12
            self.assertEqual(st_mind_heal['npc_mind']['沈知韫']['resentment'], 12)

            # 3) Ovulation boosts wetness x1.30 (fertile window multiplier)
            core_fact = [{
                'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '指尖轻触腿心',
                'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫',
                'region': '腿心', 'zone': 'core', 'observers': [],
                'occurred': True, 'result': 'confirmed', 'eligible': True,
            }]
            st_ovul = copy.deepcopy(st)
            st_foll_wet = copy.deepcopy(st)
            ic.advance_intimate_state(
                st_ovul, {}, active_cast=['沈知韫'], category='C',
                body_acts={'沈知韫': ['core']}, facts=[dict(r) for r in core_fact],
                physiology_map={'沈知韫': ic.determine_cycle_detail('沈知韫', 16)},  # pos=6 排卵高欲期
            )
            ic.advance_intimate_state(
                st_foll_wet, {}, active_cast=['沈知韫'], category='C',
                body_acts={'沈知韫': ['core']}, facts=[dict(r) for r in core_fact], physiology_map=phys_foll,
            )
            self.assertGreater(
                st_ovul['intimate']['wetness']['沈知韫'],
                st_foll_wet['intimate']['wetness']['沈知韫'],
            )

            # 4) Luteal boosts chest body_dev +15%
            chest_fact = [{
                'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '掌心轻抚胸口',
                'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫',
                'region': '胸口', 'zone': 'chest', 'observers': [],
                'occurred': True, 'result': 'confirmed', 'eligible': True,
            }]
            st_luteal = copy.deepcopy(st)
            st_foll_bd = copy.deepcopy(st)
            ic.advance_intimate_state(
                st_luteal, {'shame_events': {'沈知韫': [ic._event_tag('SHAME_03')]}},
                active_cast=['沈知韫'], category='C', body_acts={'沈知韫': ['chest']},
                facts=[dict(r) for r in chest_fact],
                physiology_map={'沈知韫': ic.determine_cycle_detail('沈知韫', 18)},  # pos=8 黄体敏倦期
            )
            ic.advance_intimate_state(
                st_foll_bd, {'shame_events': {'沈知韫': [ic._event_tag('SHAME_03')]}},
                active_cast=['沈知韫'], category='C', body_acts={'沈知韫': ['chest']},
                facts=[dict(r) for r in chest_fact], physiology_map=phys_foll,
            )
            self.assertGreater(
                st_luteal['intimate']['body_dev']['沈知韫']['chest'],
                st_foll_bd['intimate']['body_dev']['沈知韫']['chest'],
            )

    def test_03_heroine_phys_fingerprints(self):
        """Each heroine exhibits distinct underwater physiological fingerprint."""
        with tempfile.TemporaryDirectory() as td:
            st = save_store.default_state()
            st['panels']['沈知韫'].update({'好感': 65, '体力': 80, '欲望': 40, '羞耻': 60})
            st['panels']['苏婉青'].update({'好感': 65, '体力': 80, '欲望': 40, '羞耻': 60})
            st['panels']['徐念薇'].update({'好感': 65, '体力': 80, '欲望': 40, '羞耻': 60})
            mp = self._make_memory(td, st)

            # 1) 沈知韫: stamina_drain_mult=0.90 (with physiology_map), aftercare +2 aff, company control rebound -3
            phys_calm = {h: {'phase': '常规期', 'hormone_phase': '卵泡清醒期'} for h in save_store.HEROINES}
            ds_shen = ic.process_desire_stamina_system(
                {'沈知韫': [ic._event_tag('DS_10')]}, str(mp), physiology_map=phys_calm,
            )['沈知韫']
            ds_su = ic.process_desire_stamina_system(
                {'苏婉青': [ic._event_tag('DS_10')]}, str(mp), physiology_map=phys_calm,
            )['苏婉青']
            self.assertGreater(ds_shen['体力'], ds_su['体力'])  # 80-14=66 vs 80-15=65

            st_shen = copy.deepcopy(st)
            st_shen['intimate']['afterglow_window']['沈知韫'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': False}
            st_shen['intimate']['control']['沈知韫'] = -20
            ic.advance_intimate_state(
                st_shen, {}, active_cast=['沈知韫'], category='A',
                location='公司', elapsed_hours=1, physiology_map=phys_calm,
                facts=[{
                    'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '温柔安抚照料',
                    'kind': 'care', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫',
                    'region': '', 'observers': [], 'occurred': True, 'result': 'accepted',
                }],
            )
            self.assertEqual(st_shen['panels']['沈知韫']['好感'], 67)  # 65 + (1 base + 1 Shen bonus)
            self.assertEqual(st_shen['intimate']['control']['沈知韫'], -23)  # -20 - 3 company rebound

            # 2) 苏婉青: acute_shame transfer x1.35, wetness x1.15, coercion resentment x1.20
            ds_su_ac = ic.process_desire_stamina_system(
                {'苏婉青': [ic._event_tag('DS_01')]}, str(mp),
                acute_shame_map={'苏婉青': 80}, physiology_map=phys_calm,
            )['苏婉青']
            ds_shen_ac = ic.process_desire_stamina_system(
                {'沈知韫': [ic._event_tag('DS_01')]}, str(mp),
                acute_shame_map={'沈知韫': 80}, physiology_map=phys_calm,
            )['沈知韫']
            self.assertGreater(ds_su_ac['欲望'], ds_shen_ac['欲望'])

            st_wet_su = copy.deepcopy(st)
            st_wet_shen = copy.deepcopy(st)
            su_core_fact = [{
                'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '指尖轻触腿心',
                'kind': 'touch', 'heroine': '苏婉青', 'initiator': '徐志北', 'target': '苏婉青',
                'region': '腿心', 'zone': 'core', 'observers': [],
                'occurred': True, 'result': 'confirmed', 'eligible': True,
            }]
            shen_core_fact = [{
                'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '指尖轻触腿心',
                'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫',
                'region': '腿心', 'zone': 'core', 'observers': [],
                'occurred': True, 'result': 'confirmed', 'eligible': True,
            }]
            ic.advance_intimate_state(
                st_wet_su, {}, active_cast=['苏婉青'], category='C',
                body_acts={'苏婉青': ['core']}, facts=su_core_fact, physiology_map=phys_calm,
            )
            ic.advance_intimate_state(
                st_wet_shen, {}, active_cast=['沈知韫'], category='C',
                body_acts={'沈知韫': ['core']}, facts=shen_core_fact, physiology_map=phys_calm,
            )
            self.assertGreater(st_wet_su['intimate']['wetness']['苏婉青'], st_wet_shen['intimate']['wetness']['沈知韫'])

            st_res_su = copy.deepcopy(st)
            sp.advance_npc_mind(
                st_res_su, active_cast=['苏婉青'],
                events={'affection_events': {'苏婉青': [ic._event_tag('AFFECTION_01')]}, 'shame_events': {}, 'ds_events': {}},
                action_category='C', engine=ic, physiology_map=phys_calm,
            )
            self.assertEqual(st_res_su['npc_mind']['苏婉青']['resentment'], 14)  # round(12 * 1.20) = 14

            # 3) 徐念薇: red-mark trace +1 turn & acute_shame +8, signature zone orgasm mult +0.04, withdrawal x1.35
            xu_sig = save_store.HEROINE_SIGNATURE_ZONES['徐念薇']
            m_xu_sig, det_xu = ic._compute_orgasm_mult(50, 20, char_name='徐念薇', body_acts=[xu_sig])
            m_shen_same, det_shen = ic._compute_orgasm_mult(50, 20, char_name='沈知韫', body_acts=[xu_sig])
            self.assertAlmostEqual(det_xu['sig_orgasm_bonus'], 0.04, places=4)
            self.assertAlmostEqual(m_xu_sig - m_shen_same, 0.04, places=4)

            st_xu = copy.deepcopy(st)
            st_xu['intimate']['withdrawal_tracker']['徐念薇'] = {'armed': True, 'turns': 0}
            ic.advance_intimate_state(
                st_xu, {},
                scene_state={'trace_adds': {'徐念薇': [{'kind': '腰侧指印', 'desc': '泛红指印', 'turns': 4, 'visible': True}]}},
                active_cast=['徐念薇'], category='B', physiology_map=phys_calm,
            )
            self.assertEqual(st_xu['intimate']['traces']['徐念薇'][0]['turns'], 5)  # 4 + 1
            self.assertGreaterEqual(st_xu['intimate']['acute_shame']['徐念薇'], 8)
            self.assertEqual(st_xu['panels']['徐念薇']['欲望'], 40)  # no desire bonus from armed withdrawal

    def test_04_compiler_cues_and_frontend_hud_cap_guardrails(self):
        """Compiler emits implicit 4-phase somatic cues dynamically; view() exposes semantic hormone fields; story_client.js caps per-heroine HUD chips <= 3 and knowledge base JSON parses cleanly."""
        st = save_store.default_state()
        view_state = {
            'cast': ['沈知韫'],
            'location': '徐家主宅',
            'panels': [
                '[系统宿主] 体力 100 | 积分 0 | 经验值 0 | 商业嗅觉 0 | 魅力 70',
                '[沈知韫] 好感 65 | 羞耻 75 | 欲望 35 | 堕落 0 | 体力 90 | 高潮 0 | 内射 0次 | 怀孕 False | 被动 Lv.1',
            ],
            'intimate': st['intimate'],
            'mechanics': st['mechanics'],
            'npc_mind': st['npc_mind'],
            'presence': st['presence'],
            'physiology': {
                '沈知韫': {
                    'cycle_phase': '安全期',
                    'hormone_phase': '温养休整期',
                    'hormone_short_tag': '温养微倦',
                    'hormone_hint': '小腹微凉喜暖，偏好温热照料与非核心轻抚',
                    'afterglow_turns': 0,
                    'acute_shame_active': False,
                    'pregnancy_stage': 'none',
                }
            },
        }
        brief = sc.compile_state_qualitative_brief(view_state, save_store.render_memory_txt(st, save_store.default_layers()))
        self.assertIn('沈知韫当下心理与边界：体力尚可', brief)

        js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn('const MAX_HERO_STAGE_CHIPS = 3;', js_src)
        self.assertIn("st.phys?.hormone_phase === '温养休整期'", js_src)

        kb = json.loads((ROOT / 'txt文件' / '知识库' / '系统标签类.json').read_text(encoding='utf-8'))
        ds_entry = next(e for e in kb['data']['entries'] if 'sys.ds' in e['name'])
        self.assertNotIn('residual_tension', ds_entry['content'])
        self.assertIn('催产素余温', ds_entry['content'])
        preg_entry = next(e for e in kb['data']['entries'] if 'sys.pregnancy' in e['name'])
        self.assertIn('外射不进入判定', preg_entry['content'])


if __name__ == '__main__':
    unittest.main()

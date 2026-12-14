"""Phase 5 verification: Bidirectional Power Balance (control) & Refactored Lv.3/Lv.4 Passives."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store
import story_compiler as sc
import story_progression as sp


class Phase5PowerBalanceAndPassivesTests(unittest.TestCase):
    def test_01_default_control_values_and_normalize_roundtrip(self):
        st = save_store.default_state()
        ctrl = st['intimate']['control']
        self.assertEqual(ctrl['沈知韫'], -60)
        self.assertEqual(ctrl['徐念薇'], -35)
        self.assertEqual(ctrl['苏婉青'], -15)

        # Clamping & roundtrip
        st['intimate']['control']['沈知韫'] = -150
        st['intimate']['control']['苏婉青'] = 140
        norm = save_store.normalize_state(st)
        self.assertEqual(norm['intimate']['control']['沈知韫'], -100)
        self.assertEqual(norm['intimate']['control']['苏婉青'], 100)
        self.assertEqual(norm['intimate']['control']['徐念薇'], -35)

        self.assertEqual(save_store.control_tier_label(-60), '她稳占上位')
        self.assertEqual(save_store.control_tier_label(-30), '她略占主导')
        self.assertEqual(save_store.control_tier_label(0), '势均力敌·危险拉锯')
        self.assertEqual(save_store.control_tier_label(30), '你渐占上风')
        self.assertEqual(save_store.control_tier_label(70), '你主导节奏')

    def test_02_bidirectional_control_updates_lv3_boost_and_clamp(self):
        st = save_store.default_state()
        st['panels']['沈知韫'].update({'被动': 0, '好感': 80, '羞耻': 60, '欲望': 40})
        st['intimate']['control']['沈知韫'] = -20

        # Positive push without Lv.3: HOST_09 (+4) + AFFECTION_12 (+3) + signature foot (+4) = +11
        notes = []
        ic.advance_intimate_state(
            st,
            {
                'host_events': [ic._event_tag('HOST_09')],
                'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_12')]},
            },
            scene_state={'privacy': 'locked_private'},
            active_cast=['沈知韫'],
            category='B',
            body_acts={'沈知韫': ['foot']},
            calc_notes_out=notes,
        )
        self.assertEqual(st['intimate']['control']['沈知韫'], -9)
        self.assertTrue(any('权力天平' in str(n) for n in notes))

        # Positive push WITH Lv.3: raw +11 boosted x1.35 -> +15 (clamped at +15 max per turn)
        st_lv3 = save_store.default_state()
        st_lv3['panels']['沈知韫'].update({'被动': 3, '好感': 80, '羞耻': 60, '欲望': 40})
        st_lv3['intimate']['control']['沈知韫'] = -20
        ic.advance_intimate_state(
            st_lv3,
            {
                'host_events': [ic._event_tag('HOST_09')],
                'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_12')]},
            },
            scene_state={'privacy': 'locked_private'},
            active_cast=['沈知韫'],
            category='B',
            body_acts={'沈知韫': ['foot']},
        )
        self.assertEqual(st_lv3['intimate']['control']['沈知韫'], -5)  # +15 max clamp

        # Negative pull: AFFECTION_02 (-12) + collapse (-6) -> clamped -15
        st_neg = save_store.default_state()
        st_neg['intimate']['control']['苏婉青'] = 10
        ic.advance_intimate_state(
            st_neg,
            {
                'affection_events': {'苏婉青': [ic._event_tag('AFFECTION_02')]},
            },
            scene_state={'privacy': 'open_public'},
            active_cast=['苏婉青'],
            category='C',
            sleep_kind='collapse',
        )
        self.assertEqual(st_neg['intimate']['control']['苏婉青'], -5)  # clamped -15

    def test_03_public_private_control_split_and_tug_of_war_tension_bonus(self):
        # Private control = 0 -> eff_ctrl = 0 -> in_tug_of_war -> +10 tension
        t_tug = ic.compute_tension_profile(
            '沈知韫',
            cur_shame=75, cur_aff=78, cur_des=55, cur_dep=10,
            privacy='locked_private', control=0,
        )
        t_her = ic.compute_tension_profile(
            '沈知韫',
            cur_shame=75, cur_aff=78, cur_des=55, cur_dep=10,
            privacy='locked_private', control=-60,
        )
        self.assertTrue(t_tug['in_tug_of_war'])
        self.assertFalse(t_her['in_tug_of_war'])
        self.assertEqual(t_tug['effective_control'], 0)
        self.assertGreaterEqual(t_tug['tension'] - t_her['tension'], 10)

        # Public control = +10 -> eff_ctrl = 10 - 25 = -15 (still inside tug-of-war in public)
        t_pub = ic.compute_tension_profile(
            '沈知韫',
            cur_shame=75, cur_aff=78, cur_des=55, cur_dep=10,
            privacy='open_public', control=10,
        )
        self.assertEqual(t_pub['effective_control'], -15)
        self.assertTrue(t_pub['in_tug_of_war'])

        # Public control = -10 -> eff_ctrl = -35 (pushed back to her dominance in public)
        t_pub_her = ic.compute_tension_profile(
            '沈知韫',
            cur_shame=75, cur_aff=78, cur_des=55, cur_dep=10,
            privacy='open_public', control=-10,
        )
        self.assertEqual(t_pub_her['effective_control'], -35)
        self.assertFalse(t_pub_her['in_tug_of_war'])

    def test_04_lv3_lv4_refactored_mechanics(self):
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / 'mem.txt'
            st = save_store.default_state()
            st['panels']['沈知韫'].update({'好感': 75, '羞耻': 90, '堕落': 0, '体力': 90, '被动': 4})
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')

            # Lv.4 no longer adds unconditional -2 flat shame bonus when dep=0
            sh_lv4 = ic.process_shame_system({'沈知韫': ['C烈度_轻度']}, str(mp))['沈知韫']
            st['panels']['沈知韫']['被动'] = 0
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            sh_lv0 = ic.process_shame_system({'沈知韫': ['C烈度_轻度']}, str(mp))['沈知韫']
            self.assertEqual(sh_lv4, sh_lv0)

            # Lv.4 uses 0.65 erosion coefficient (dep=40 -> cap=74 vs Lv.0 cap=76)
            st['panels']['沈知韫'].update({'羞耻': 80, '堕落': 40, '被动': 4})
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            sh_cap_lv4 = ic.process_shame_system({'沈知韫': ['C烈度_轻度']}, str(mp))['沈知韫']
            self.assertEqual(sh_cap_lv4, 74)

            # Lv.3 DS_10 resist stamina multiplier is 1.25 (round(15*1.25)=19 -> 90-19=71)
            st['panels']['沈知韫'].update({'体力': 90, '被动': 3, '堕落': 0})
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')
            ds_lv3 = ic.process_desire_stamina_system({'沈知韫': [ic._event_tag('DS_10')]}, str(mp))['沈知韫']
            self.assertEqual(ds_lv3['体力'], 71)

    def test_05_compiler_power_balance_cues_and_receipt_delta(self):
        st_before = save_store.default_state()
        st_before['intimate']['control']['沈知韫'] = -25
        st_after = copy.deepcopy(st_before)
        st_after['intimate']['control']['沈知韫'] = -10

        extra, notes = sp.collect_state_deltas(st_before, st_after)
        self.assertTrue(any(c['target'] == '沈知韫' and c['attribute'] == '权力天平' and c['delta'] == 15 for c in extra))
        self.assertTrue(any(
            n.get('kind') == 'power_balance' and '她略占主导 → 势均力敌·危险拉锯' in n.get('text', '')
            for n in notes
        ))

        # Compiler dynamic cues: Lv.4 readiness split & power balance phrasing
        view_c = {
            'panels': [
                '[系统宿主] 体力 90 | 魅力 75 | 商业嗅觉 30 | 积分 0 | 经验值 0',
                '[沈知韫] 好感 80 | 羞耻 60 | 欲望 40 | 堕落 10 | 体力 90 | 高潮 0 | 怀孕 False | 被动 Lv.4',
            ],
            'cast': ['沈知韫'],
            'location': '主卧',
            'intimate': {
                'privacy': 'locked_private',
                'control': {'沈知韫': -10, '徐念薇': -35, '苏婉青': -15},
                'wetness': {'沈知韫': 0},
                'body_dev': {'沈知韫': {}},
                'attire': {'沈知韫': {'state': 'neat'}},
                'traces': {'沈知韫': []},
                'adrenaline_window': {},
                'public_mask': {},
            },
            'presence': {'沈知韫': {'location': '主卧', 'building': '徐家主宅'}},
            'vigilance': {'position': '外地', 'targets': []},
        }
        brief_blocked = sc.compile_state_qualitative_brief(view_c)
        self.assertIn('尚未在独处私密场彻底压过她的主导权', brief_blocked)
        self.assertIn('【权力天平·危险拉锯】', brief_blocked)

        view_c['intimate']['control']['沈知韫'] = 25
        brief_ready = sc.compile_state_qualitative_brief(view_c)
        self.assertIn('私密主导权已就绪', brief_ready)
        self.assertIn('【权力天平·私密你反客为主】', brief_ready)


if __name__ == '__main__':
    unittest.main()

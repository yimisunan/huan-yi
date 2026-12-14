"""Phase 6 verification: Heroine Body-Memory Cues (body_cues) replacing decorative host fetishes."""
import copy
import sys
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


class Phase6BodyCuesTests(unittest.TestCase):
    def test_01_unlock_rules_and_normalize_roundtrip(self):
        st = save_store.default_state()
        self.assertNotIn('fetishes', st['intimate']['host_phys'])
        self.assertEqual(st['intimate']['body_cues'], {'沈知韫': [], '苏婉青': [], '徐念薇': []})

        bd = save_store.default_body_dev()
        bd['沈知韫']['foot'] = 49
        self.assertEqual(ic.derive_heroine_body_cues(bd)['沈知韫'], [])

        bd['沈知韫']['foot'] = 50
        bd['苏婉青']['chest'] = 55
        bd['徐念薇']['hand'] = 60
        bd['徐念薇']['core'] = 52
        derived = ic.derive_heroine_body_cues(bd)
        self.assertEqual(derived['沈知韫'], ['shen_foot_echo'])
        self.assertEqual(derived['苏婉青'], ['su_collarbone_breath'])
        self.assertEqual(derived['徐念薇'], ['xu_wrist_interlace', 'xu_nape_press'])

        st['intimate']['body_cues'] = {'沈知韫': ['shen_foot_echo', 'invalid_id'], '苏婉青': [], '徐念薇': []}
        st['intimate']['body_cue_cooldown'] = {'沈知韫': 1, '苏婉青': 5, '徐念薇': -1}
        norm = save_store.normalize_state(st)
        self.assertEqual(norm['intimate']['body_cues']['沈知韫'], ['shen_foot_echo'])
        self.assertEqual(norm['intimate']['body_cue_cooldown']['沈知韫'], 1)
        self.assertEqual(norm['intimate']['body_cue_cooldown']['苏婉青'], 2)
        self.assertEqual(norm['intimate']['body_cue_cooldown']['徐念薇'], 0)

    def test_02_daily_ab_echo_cooldown_and_receipt_notes(self):
        st = save_store.default_state()
        st['panels']['沈知韫'].update({'好感': 82, '羞耻': 70, '欲望': 20, '堕落': 10})
        st['intimate']['body_dev']['沈知韫']['foot'] = 52
        st['intimate']['control']['沈知韫'] = -20
        st_before = copy.deepcopy(st)

        # Turn 1: Daily A-tier conversation mentioning "黑丝脚踝" -> unlocks + triggers conditioned echo
        notes_t1 = []
        meta1 = ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            category='A',
            player_input='（桌下鞋尖轻轻蹭过沈知韫的黑丝脚踝，口中仍谈着报表）',
            calc_notes_out=notes_t1,
        )
        self.assertEqual(st['intimate']['body_cues']['沈知韫'], ['shen_foot_echo'])
        self.assertEqual(len(meta1['body_cues_unlocked']), 1)
        self.assertEqual(len(meta1['cue_triggered']), 1)
        self.assertEqual(meta1['cue_triggered'][0]['id'], 'shen_foot_echo')
        self.assertEqual(st['panels']['沈知韫']['欲望'], 25)      # +5
        self.assertEqual(st['intimate']['wetness']['沈知韫'], 6)  # +6
        self.assertEqual(st['intimate']['control']['沈知韫'], -17) # +3
        self.assertEqual(st['intimate']['body_cue_cooldown']['沈知韫'], 1)

        _, receipt_notes = sp.collect_state_deltas(st_before, st, intimate_meta=meta1)
        kinds = {n.get('kind') for n in receipt_notes}
        self.assertIn('body_cue_unlock', kinds)
        self.assertIn('body_cue', kinds)

        # Turn 2: Immediate repeat blocked by 1-turn cooldown; cooldown clears to 0
        des_before_t2 = st['panels']['沈知韫']['欲望']
        meta2 = ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            category='A',
            player_input='（鞋尖再次碰了碰黑丝脚踝）',
        )
        self.assertEqual(meta2['cue_triggered'], [])
        self.assertEqual(st['panels']['沈知韫']['欲望'], des_before_t2)
        self.assertEqual(st['intimate']['body_cue_cooldown']['沈知韫'], 0)

        # Turn 3: Ready to fire again
        meta3 = ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            category='A',
            player_input='（指尖轻叩高跟鞋尖旁的脚踝）',
        )
        self.assertEqual(len(meta3['cue_triggered']), 1)
        self.assertEqual(st['panels']['沈知韫']['欲望'], des_before_t2 + 5)

    def test_03_compiler_brief_user_delta_and_view_meta(self):
        view_c = {
            'panels': [
                '[系统宿主] 体力 95 | 魅力 75 | 商业嗅觉 30 | 积分 0 | 经验值 0',
                '[沈知韫] 好感 82 | 羞耻 68 | 欲望 30 | 堕落 10 | 体力 90 | 高潮 0 | 怀孕 False | 被动 Lv.1',
            ],
            'cast': ['沈知韫'],
            'location': '书房',
            'intimate': {
                'privacy': 'semi_open',
                'control': {'沈知韫': -20, '徐念薇': -35, '苏婉青': -15},
                'wetness': {'沈知韫': 0},
                'body_dev': {'沈知韫': {'foot': 55}},
                'body_cues': {'沈知韫': ['shen_foot_echo'], '苏婉青': [], '徐念薇': []},
                'body_cue_cooldown': {'沈知韫': 0, '苏婉青': 0, '徐念薇': 0},
                'attire': {'沈知韫': {'state': 'neat'}},
                'traces': {'沈知韫': []},
                'adrenaline_window': {},
                'public_mask': {},
            },
            'presence': {'沈知韫': {'location': '书房', 'building': '徐家主宅'}},
            'vigilance': {'position': '外地', 'targets': []},
        }
        brief = sc.compile_state_qualitative_brief(view_c)
        self.assertNotIn('显露癖好', brief)
        self.assertIn('足尖轻叩·黑丝回响', brief)

        # build_user_delta injects transient body_cue_trigger when off cooldown
        ud_hit = sc.build_user_delta(
            ROOT, view_c, {'text': ''}, [], [],
            '（谈完合同后，桌下鞋尖似无意地轻蹭她的黑丝脚踝）',
            {'id': 'A', 'title': '日常'}, None, {}, {'before': 95}, {'clock': '第1天 15:00'}, '',
        )
        self.assertIn('body_cue_trigger', ud_hit)
        self.assertIn('足尖轻叩·黑丝回响', ud_hit)

        # Cooling down suppresses transient trigger
        view_c['intimate']['body_cue_cooldown']['沈知韫'] = 1
        ud_cd = sc.build_user_delta(
            ROOT, view_c, {'text': ''}, [], [],
            '（再次碰了碰黑丝脚踝）',
            {'id': 'A', 'title': '日常'}, None, {}, {'before': 95}, {'clock': '第1天 15:10'}, '',
        )
        self.assertNotIn('body_cue_trigger', ud_cd)

        # interaction_runtime.view exposes body_cue_meta for all 3 heroines
        v = ir.view(rr.RoundStore(ROOT))
        self.assertIn('body_cue_meta', v)
        for h in save_store.HEROINES:
            self.assertEqual(len(v['body_cue_meta'][h]), 2)


if __name__ == '__main__':
    unittest.main()

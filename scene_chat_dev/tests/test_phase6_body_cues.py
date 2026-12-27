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
        sources = {
            '沈知韫': {'shen_foot_echo': {'round': 1, 'message_index': 0, 'initiator': '徐志北'}},
            '苏婉青': {'su_collarbone_breath': {'round': 1, 'message_index': 0, 'initiator': '徐志北'}},
            '徐念薇': {
                'xu_wrist_interlace': {'round': 1, 'message_index': 0, 'initiator': '徐志北'},
                'xu_nape_press': {'round': 1, 'message_index': 0, 'initiator': '徐志北'},
            },
        }
        self.assertEqual(ic.derive_heroine_body_cues(bd, sources=sources)['沈知韫'], [])

        bd['沈知韫']['foot'] = 50
        bd['苏婉青']['chest'] = 55
        bd['徐念薇']['hand'] = 60
        bd['徐念薇']['core'] = 52
        # Sources are mandatory: body_dev alone cannot unlock a cue
        self.assertEqual(ic.derive_heroine_body_cues(bd)['沈知韫'], [])
        derived = ic.derive_heroine_body_cues(bd, sources=sources)
        self.assertEqual(derived['沈知韫'], ['shen_foot_echo'])
        self.assertEqual(derived['苏婉青'], ['su_collarbone_breath'])
        self.assertEqual(derived['徐念薇'], ['xu_wrist_interlace', 'xu_nape_press'])

        st['intimate']['cue_sources'] = sources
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

        # Turn 1: Real touching interaction unlocks the memory anchor (echo waits for next turn)
        notes_t1 = []
        p1 = '（我在桌下用鞋尖轻轻蹭过沈知韫的黑丝脚踝，口中仍谈着报表）'
        meta1 = ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            category='A',
            player_input=p1,
            prose_text=p1,
            calc_notes_out=notes_t1,
        )
        self.assertEqual(st['intimate']['body_cues']['沈知韫'], ['shen_foot_echo'])
        self.assertIn('shen_foot_echo', st['intimate']['cue_sources']['沈知韫'])
        self.assertEqual(len(meta1['body_cues_unlocked']), 1)
        self.assertEqual(meta1['cue_triggered'], [])
        self.assertEqual(st['panels']['沈知韫']['欲望'], 20)
        self.assertEqual(st['intimate']['wetness']['沈知韫'], 0)
        self.assertEqual(st['intimate']['control']['沈知韫'], -20)
        self.assertEqual(st['intimate']['body_cue_cooldown']['沈知韫'], 0)

        _, receipt_notes = sp.collect_state_deltas(st_before, st, intimate_meta=meta1)
        kinds = {n.get('kind') for n in receipt_notes}
        self.assertIn('body_cue_unlock', kinds)
        self.assertNotIn('body_cue', kinds)

        # Turn 2: Conditioned echo fires: 欲望 +5, 湿润 +6, power control untouched, 1-turn cooldown
        st_before_t2 = copy.deepcopy(st)
        p2 = '（我在桌下用鞋尖再次碰了碰沈知韫的黑丝脚踝）'
        meta2 = ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            category='A',
            player_input=p2,
            prose_text=p2,
        )
        self.assertEqual(len(meta2['cue_triggered']), 1)
        self.assertEqual(meta2['cue_triggered'][0]['id'], 'shen_foot_echo')
        self.assertEqual(st['panels']['沈知韫']['欲望'], 25)
        self.assertEqual(st['intimate']['wetness']['沈知韫'], 6)
        self.assertEqual(st['intimate']['control']['沈知韫'], -20)
        self.assertEqual(st['intimate']['body_cue_cooldown']['沈知韫'], 1)

        _, receipt_notes2 = sp.collect_state_deltas(st_before_t2, st, intimate_meta=meta2)
        kinds2 = {n.get('kind') for n in receipt_notes2}
        self.assertIn('body_cue', kinds2)

        # Turn 3: Immediate repeat blocked by 1-turn cooldown; cooldown clears to 0
        des_before_t3 = st['panels']['沈知韫']['欲望']
        p3 = '（我在桌下用鞋尖再次碰了碰沈知韫的黑丝脚踝）'
        meta3 = ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            category='A',
            player_input=p3,
            prose_text=p3,
        )
        self.assertEqual(meta3['cue_triggered'], [])
        self.assertEqual(st['panels']['沈知韫']['欲望'], des_before_t3)
        self.assertEqual(st['intimate']['body_cue_cooldown']['沈知韫'], 0)

        # Turn 4: Ready to fire again
        p4 = '（我在桌下用鞋尖再次碰了碰沈知韫的黑丝脚踝）'
        meta4 = ic.advance_intimate_state(
            st,
            {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            category='A',
            player_input=p4,
            prose_text=p4,
        )
        self.assertEqual(len(meta4['cue_triggered']), 1)
        self.assertEqual(st['panels']['沈知韫']['欲望'], des_before_t3 + 5)

    def test_03_compiler_brief_user_delta_and_view_meta(self):
        view_c = {
            'panels': [
                '[系统宿主] 体力 95 | 魅力 75 | 商业嗅觉 30 | 积分 0 | 经验值 0',
                '[沈知韫] 好感 82 | 羞耻 68 | 欲望 30 | 堕落 10 | 体力 90 | 高潮 0 | 怀孕 False | 被动 Lv.1',
            ],
            'cast': ['沈知韫'],
            'location': '书房',
            'intimate': {
                'privacy': 'locked_private',
                'control': {'沈知韫': -20, '徐念薇': -35, '苏婉青': -15},
                'wetness': {'沈知韫': 0},
                'body_dev': {'沈知韫': {'foot': 55}},
                'body_cues': {'沈知韫': ['shen_foot_echo'], '苏婉青': [], '徐念薇': []},
                'cue_sources': {
                    '沈知韫': {'shen_foot_echo': {'round': 1, 'message_index': 0, 'initiator': '徐志北'}},
                    '苏婉青': {}, '徐念薇': {},
                },
                'body_cue_cooldown': {'沈知韫': 0, '苏婉青': 0, '徐念薇': 0},
                'attire': {'沈知韫': {'state': 'neat'}},
                'traces': {'沈知韫': []},
                'adrenaline_window': {},
                'public_mask': {},
            },
            'presence': {'沈知韫': {'location': '书房', 'building': '徐家主宅'}},
            'vigilance': {'position': '外地', 'targets': []},
        }
        brief = sc.compile_state_qualitative_brief(view_c, text='（桌下鞋尖轻蹭她的丝袜脚踝）')
        self.assertNotIn('显露癖好', brief)
        self.assertIn('足尖轻叩·黑丝回响', brief)
        # Only surfaced during a physical turn in locked private
        self.assertNotIn('足尖轻叩·黑丝回响', sc.compile_state_qualitative_brief(view_c))

        # build_user_delta embeds the existing memory in qualitative_state, not a transient trigger
        ud_hit = sc.build_user_delta(
            ROOT, view_c, {'text': ''}, [], [],
            '（谈完合同后，桌下鞋尖似无意地轻蹭她的丝袜脚踝）',
            {'id': 'A', 'title': '日常'}, None, {}, {'before': 95},
            {'clock': {'day': 1, 'time': '15:00'}}, '',
        )
        self.assertNotIn('body_cue_trigger', ud_hit)
        self.assertIn('足尖轻叩·黑丝回响', ud_hit)

        # Cooldown gates live echo detection; brief still lists unlocked memory
        view_c['intimate']['body_cue_cooldown']['沈知韫'] = 1
        cues = {'沈知韫': ['shen_foot_echo']}
        touch_prose = '（我在桌下用鞋尖轻轻蹭过沈知韫的丝袜脚踝）'
        self.assertEqual(
            ic.detect_body_cue_triggers(touch_prose, touch_prose, cues, ['沈知韫'], cooldown_map={'沈知韫': 1}),
            [],
        )
        self.assertEqual(
            len(ic.detect_body_cue_triggers(touch_prose, touch_prose, cues, ['沈知韫'], cooldown_map={'沈知韫': 0})),
            1,
        )
        ud_cd = sc.build_user_delta(
            ROOT, view_c, {'text': ''}, [], [],
            '（再次碰了碰丝袜脚踝）',
            {'id': 'A', 'title': '日常'}, None, {}, {'before': 95},
            {'clock': {'day': 1, 'time': '15:10'}}, '',
        )
        self.assertNotIn('body_cue_trigger', ud_cd)

        # interaction_runtime.view exposes body_cue_meta for all 3 heroines (in isolated workspace)
        import tempfile, shutil
        from _workspace_helpers import make_isolated_workspace
        ws_iso = make_isolated_workspace()
        try:
            v = ir.view(rr.RoundStore(ws_iso))
            self.assertIn('body_cue_meta', v)
            for h in save_store.HEROINES:
                self.assertEqual(len(v['body_cue_meta'][h]), 2)
        finally:
            shutil.rmtree(ws_iso, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()

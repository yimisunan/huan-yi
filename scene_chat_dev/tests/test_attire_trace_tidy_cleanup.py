#!/usr/bin/env python3
"""Regression tests for attire tidy/redress/wash cleanup and anti-wetness-overwrite."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import round_runtime as rr
import save_store
import story_compiler as sc


class AttireTraceTidyCleanupTests(unittest.TestCase):
    def _state_with_disheveled(self, heroines=('苏婉青',), attire_state='disheveled', wetness=30):
        st = save_store.default_state()
        st['intimate']['scene_active'] = True
        st['intimate']['present_actors'] = list(heroines)
        for h in heroines:
            st['intimate']['attire'][h]['state'] = attire_state
            st['intimate']['wetness'][h] = wetness
            st['intimate']['traces'][h] = [
                {'kind': '衣领凌乱', 'desc': '衬衫领口歪斜', 'turns': 4, 'visible': True},
                {'kind': '发丝凌乱', 'desc': '鬓发微散', 'turns': 4, 'visible': True},
                {'kind': '吻痕', 'desc': '锁骨下方一枚淡红吻痕', 'turns': 6, 'visible': True},
            ]
        return st

    def test_player_tidy_resets_attire_and_clears_tidy_traces_even_without_stage2_attire_updates(self):
        st = self._state_with_disheveled(('苏婉青',), attire_state='disheveled', wetness=25)
        notes = []
        ic.advance_intimate_state(
            st,
            events={},
            scene_state={},  # Stage 2 forgot attire_updates!
            active_cast=['苏婉青'],
            category='A',
            player_input='伸手帮她整理好凌乱的衣领，扣齐衬衫扣子并理顺散落的发丝',
            prose_text='你替她把歪斜的衣领拉平扣好，指尖顺手帮她拨顺耳畔微乱的发丝。',
            calc_notes_out=notes,
        )
        self.assertEqual(st['intimate']['attire']['苏婉青']['state'], 'neat')
        kinds = [t['kind'] for t in st['intimate']['traces']['苏婉青']]
        self.assertNotIn('衣领凌乱', kinds)
        self.assertNotIn('发丝凌乱', kinds)
        self.assertIn('吻痕', kinds, 'Physical kiss mark should NOT be wiped by simple tidying')
        self.assertTrue(any('衣着整洁' in n['text'] for n in notes))

    def test_high_wetness_does_not_overwrite_freshly_changed_neat_attire_back_to_wet(self):
        st = self._state_with_disheveled(('苏婉青',), attire_state='wet', wetness=86)
        st['panels']['苏婉青']['欲望'] = 72
        ic.advance_intimate_state(
            st,
            events={},
            scene_state={'attire_updates': {'苏婉青': {'state': 'neat'}}},
            active_cast=['苏婉青'],
            category='A',
            player_input='帮她换上一身干爽的家居服',
            prose_text='你帮她换上干爽舒适的家居服。',
        )
        self.assertEqual(st['intimate']['attire']['苏婉青']['state'], 'neat')
        self.assertLess(st['intimate']['wetness']['苏婉青'], 70)

    def test_wash_clean_clears_washoff_traces_and_wetness_while_keeping_kiss_mark(self):
        st = self._state_with_disheveled(('沈知韫',), attire_state='wet', wetness=80)
        st['intimate']['traces']['沈知韫'].append(
            {'kind': '湿润水痕', 'desc': '腿根洇湿', 'turns': 3, 'visible': False}
        )
        ic.advance_intimate_state(
            st,
            events={},
            scene_state={},
            active_cast=['沈知韫'],
            category='A',
            player_input='拿热毛巾帮她擦拭干净，顺带去浴室简单洗漱换身衣服',
            prose_text='用温热毛巾细细擦干汗息与水痕后，她换回干净衣物。',
        )
        self.assertEqual(st['intimate']['attire']['沈知韫']['state'], 'neat')
        self.assertLessEqual(st['intimate']['wetness']['沈知韫'], 50)
        kinds = [t['kind'] for t in st['intimate']['traces']['沈知韫']]
        self.assertNotIn('湿润水痕', kinds)
        self.assertNotIn('衣领凌乱', kinds)
        self.assertIn('吻痕', kinds)

    def test_multi_heroine_tidy_targets_named_heroine_only(self):
        st = self._state_with_disheveled(('沈知韫', '苏婉青'), attire_state='disheveled', wetness=20)
        ic.advance_intimate_state(
            st,
            events={},
            scene_state={},
            active_cast=['沈知韫', '苏婉青'],
            category='A',
            player_input='先帮苏婉青把歪掉的衣领整理好',
            prose_text='你抬手替苏婉青理平衣领，扣好领口纽扣。',
        )
        self.assertEqual(st['intimate']['attire']['苏婉青']['state'], 'neat')
        self.assertEqual(st['intimate']['attire']['沈知韫']['state'], 'disheveled')

    def test_location_change_auto_tidies_disheveled_attire_and_tidy_traces(self):
        st = self._state_with_disheveled(('徐念薇',), attire_state='disheveled', wetness=10)
        ic.advance_intimate_state(
            st,
            events={},
            scene_state={},
            active_cast=['徐念薇'],
            location_changed=True,
            category='A',
            prose_text='两人离开画室前往公司。',
        )
        self.assertEqual(st['intimate']['attire']['徐念薇']['state'], 'neat')
        kinds = [t['kind'] for t in st['intimate']['traces']['徐念薇']]
        self.assertNotIn('发丝凌乱', kinds)
        self.assertIn('吻痕', kinds)

    def test_stage2_trace_clears_validation_and_12k_budget(self):
        ss = rr._validate_scene_state(
            {'attire_updates': {'苏婉青': {'state': 'neat'}}, 'trace_clears': {'苏婉青': ['发丝凌乱', '衣领凌乱']}},
            active_cast=['苏婉青'],
        )
        self.assertEqual(ss['trace_clears'], {'苏婉青': ['发丝凌乱', '衣领凌乱']})

        st = save_store.default_state()
        st['panels'] = []
        spec = sc.build_settlement_spec(
            ROOT, st, {'text': ''}, '帮她整理衣服', None, None, '',
            {'kind': 'action'}, {'clock': {'day': 1, 'time': '12:00'}}, '', {}, {}, None,
        )
        self.assertIn('neat(整理/换衣)', spec['system_prompt'])
        self.assertIn('trace_clears', spec['system_prompt'])
        self.assertLess(len(spec['system_prompt']), 12000, f"Exceeded 12K cap: {len(spec['system_prompt'])}")


if __name__ == '__main__':
    unittest.main()

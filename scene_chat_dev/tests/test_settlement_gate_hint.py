#!/usr/bin/env python3
"""P2-5 / P1-4 回归：gate_hint 分段构建（含羞耻段/防线）、默认开启、off/ab 注入、偏好持久化。"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import interaction_runtime as ir
import round_runtime as rr
import story_compiler as sc


class GateHintTests(unittest.TestCase):
    def _state(self, aff=20, dep=0, res=40, shame=90, des=0, org=0, dep_cap=30,
               sh19_last=None, action_index=None, acute_shame=0,
               afterglow_turns=0, wetness=0, climax_held=False,
               creampie=0, fluid_lock_turns=0, first_triggers=None, body_dev=None, stamina=100):
        st = {
            'panels': {'苏婉青': {'好感': aff, '堕落': dep, '欲望': des, '高潮': org, '羞耻': shame, '体力': stamina, '内射': creampie}},
            'npc_mind': {'苏婉青': {'resentment': res}},
            'mechanics': {
                'depravity_unlocked_caps': {'苏婉青': dep_cap},
                'shame19_last_action': dict(sh19_last or {}),
                'first_triggers': {'苏婉青': list(first_triggers or ())},
            },
            'intimate': {
                'acute_shame': {'苏婉青': acute_shame},
                'afterglow_window': {'苏婉青': {'turns': afterglow_turns}},
                'wetness': {'苏婉青': wetness},
                'body_dev': {'苏婉青': dict(body_dev or {})},
                'climax_held_targets': ['苏婉青'] if climax_held else [],
            },
            'buffs': {
                'actors': {
                    '苏婉青': (
                        [{'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'turns': fluid_lock_turns}]
                        if fluid_lock_turns > 0 else []
                    ),
                },
            },
            'cast': ['苏婉青'],
        }
        if action_index is not None:
            st['runtime'] = {'action_index': action_index}
        return st

    def _spec_args(self, state=None, rnd=1):
        return (ROOT, state or self._state(), {}, '测试', {}, None, '', {}, {'memory_round': rnd},
                '', {}, {}, '')

    def test_01_gate_hint_segments(self):
        h = sc.build_gate_hint(self._state(20, 0, 40, 90, 0, 0, 30), ['苏婉青'])
        self.assertEqual(h['苏婉青'], {
            '好感段': '低', '被动段': '凡人', '体力段': '充沛', '羞耻段': '高', '破冰': '可用', '瞬羞': '平稳',
            '余温': '无', '湿润段': '干爽', '体液锁': '无', '首射': '未破',
            '敏区': '生涩',
            '天平段': '她略占主导',
            '欲望段': '低', '高潮段': '低',
            '堕落段': '初裂', '阶梯锁': '一阶正常',
            '防线': '高墙', '欲拒还迎': '锁定', '合意沉沦': '未达',
            '怨怼档': '显性裂痕',
        })
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, stamina=60), ['苏婉青'])['苏婉青']['体力段'], '充沛')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, stamina=59), ['苏婉青'])['苏婉青']['体力段'], '消耗')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, stamina=34), ['苏婉青'])['苏婉青']['体力段'], '倦怠')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, stamina=15), ['苏婉青'])['苏婉青']['体力段'], '断电')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, stamina=0), ['苏婉青'])['苏婉青']['体力段'], '透支见底')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, body_dev={'chest': 19}), ['苏婉青'])['苏婉青']['敏区'], '生涩')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, body_dev={'chest': 20}), ['苏婉青'])['苏婉青']['敏区'], '开敏')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, body_dev={'chest': 80}), ['苏婉青'])['苏婉青']['敏区'], '极敏')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, fluid_lock_turns=20), ['苏婉青'])['苏婉青']['体液锁'], '满胀')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, fluid_lock_turns=10), ['苏婉青'])['苏婉青']['体液锁'], '余韵')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, creampie=1), ['苏婉青'])['苏婉青']['首射'], '已破')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, first_triggers=['初次内射']), ['苏婉青'])['苏婉青']['首射'], '已破')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, afterglow_turns=2), ['苏婉青'])['苏婉青']['余温'], '余温中')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, wetness=39), ['苏婉青'])['苏婉青']['湿润段'], '干爽')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, wetness=40), ['苏婉青'])['苏婉青']['湿润段'], '濡湿')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, wetness=80), ['苏婉青'])['苏婉青']['湿润段'], '泛滥')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, org=99, climax_held=True), ['苏婉青'])['苏婉青'].get('悬停'), '临界悬停')
        self.assertNotIn('悬停', sc.build_gate_hint(self._state(40, 0, 0, 70, org=99, climax_held=False), ['苏婉青'])['苏婉青'])
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 71, sh19_last={'苏婉青': 3}, action_index=3), ['苏婉青'])['苏婉青']['破冰'], '冷却')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 71, sh19_last={'苏婉青': 3}, action_index=4), ['苏婉青'])['苏婉青']['破冰'], '可用')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, sh19_last={}, action_index=4), ['苏婉青'])['苏婉青']['破冰'], '超窗')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, acute_shame=44), ['苏婉青'])['苏婉青']['瞬羞'], '平稳')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, acute_shame=45), ['苏婉青'])['苏婉青']['瞬羞'], '涌动')
        self.assertEqual(sc.build_gate_hint(self._state(29, 0, 0), ['苏婉青'])['苏婉青']['好感段'], '低')
        self.assertEqual(sc.build_gate_hint(self._state(30, 0, 0), ['苏婉青'])['苏婉青']['好感段'], '中')
        self.assertEqual(sc.build_gate_hint(self._state(59, 0, 0), ['苏婉青'])['苏婉青']['好感段'], '中')
        self.assertEqual(sc.build_gate_hint(self._state(60, 0, 0), ['苏婉青'])['苏婉青']['好感段'], '高')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 71), ['苏婉青'])['苏婉青']['羞耻段'], '高')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70), ['苏婉青'])['苏婉青']['羞耻段'], '中')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 40), ['苏婉青'])['苏婉青']['羞耻段'], '中')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 39), ['苏婉青'])['苏婉青']['羞耻段'], '低')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, 29, 0), ['苏婉青'])['苏婉青']['欲望段'], '低')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, 30, 0), ['苏婉青'])['苏婉青']['欲望段'], '中')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, 60, 0), ['苏婉青'])['苏婉青']['欲望段'], '平台')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, 80, 0), ['苏婉青'])['苏婉青']['欲望段'], '临界')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, 0, 39), ['苏婉青'])['苏婉青']['高潮段'], '低')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, 0, 40), ['苏婉青'])['苏婉青']['高潮段'], '中')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 70, 0, 80), ['苏婉青'])['苏婉青']['高潮段'], '临界')
        # 堕落段 & 阶梯锁（纯中文零数字；临锁窗为 dep >= cap - 8）
        self.assertEqual(sc.build_gate_hint(self._state(40, 21, 0, 70, 0, 0, 30), ['苏婉青'])['苏婉青']['堕落段'], '初裂')
        self.assertEqual(sc.build_gate_hint(self._state(40, 21, 0, 70, 0, 0, 30), ['苏婉青'])['苏婉青']['阶梯锁'], '一阶正常')
        self.assertEqual(sc.build_gate_hint(self._state(40, 22, 0, 70, 0, 0, 30), ['苏婉青'])['苏婉青']['阶梯锁'], '一阶临锁待破')
        self.assertEqual(sc.build_gate_hint(self._state(40, 30, 0, 70, 0, 0, 60), ['苏婉青'])['苏婉青']['堕落段'], '松动')
        self.assertEqual(sc.build_gate_hint(self._state(40, 51, 0, 70, 0, 0, 60), ['苏婉青'])['苏婉青']['阶梯锁'], '二阶正常')
        self.assertEqual(sc.build_gate_hint(self._state(40, 52, 0, 70, 0, 0, 60), ['苏婉青'])['苏婉青']['阶梯锁'], '二阶临锁待破')
        self.assertEqual(sc.build_gate_hint(self._state(40, 60, 0, 70, 0, 0, 90), ['苏婉青'])['苏婉青']['堕落段'], '沉沦')
        self.assertEqual(sc.build_gate_hint(self._state(40, 81, 0, 70, 0, 0, 90), ['苏婉青'])['苏婉青']['阶梯锁'], '三阶正常')
        self.assertEqual(sc.build_gate_hint(self._state(40, 82, 0, 70, 0, 0, 90), ['苏婉青'])['苏婉青']['阶梯锁'], '三阶临锁待破')
        self.assertEqual(sc.build_gate_hint(self._state(40, 90, 0, 70, 0, 0, 100), ['苏婉青'])['苏婉青']['堕落段'], '深渊')
        self.assertEqual(sc.build_gate_hint(self._state(40, 90, 0, 70, 0, 0, 100), ['苏婉青'])['苏婉青']['阶梯锁'], '满顶')
        # 按需破欲闸门（纯中文零数字，随魅力/堕落动态对齐 bt_floor）
        st_bt = self._state(40, 90, 0, 50, 52, 0, 100)
        st_bt['panels'].setdefault('系统宿主', {})['魅力'] = 95
        self.assertEqual(sc.build_gate_hint(st_bt, ['苏婉青'])['苏婉青'].get('破欲'), '魅力压迫可破')
        st_bt_hi = self._state(40, 90, 0, 50, 68, 0, 100)
        st_bt_hi['panels'].setdefault('系统宿主', {})['魅力'] = 95
        self.assertEqual(sc.build_gate_hint(st_bt_hi, ['苏婉青'])['苏婉青'].get('破欲'), '压迫/羞辱皆可')
        self.assertEqual(sc.build_gate_hint(self._state(40, 9, 0, 90), ['苏婉青'])['苏婉青']['防线'], '高墙')
        self.assertEqual(sc.build_gate_hint(self._state(40, 10, 0, 90), ['苏婉青'])['苏婉青']['防线'], '松动')
        self.assertEqual(sc.build_gate_hint(self._state(40, 0, 0, 89), ['苏婉青'])['苏婉青']['防线'], '松动')
        self.assertEqual(sc.build_gate_hint(self._state(60, 0, 29), ['苏婉青'])['苏婉青']['欲拒还迎'], '可过')
        self.assertEqual(sc.build_gate_hint(self._state(60, 0, 30), ['苏婉青'])['苏婉青']['欲拒还迎'], '锁定')
        self.assertEqual(sc.build_gate_hint(self._state(65, 20, 0), ['苏婉青'])['苏婉青']['合意沉沦'], '达标')
        self.assertEqual(sc.build_gate_hint(self._state(75, 15, 0), ['苏婉青'])['苏婉青']['合意沉沦'], '达标')
        self.assertEqual(sc.build_gate_hint(self._state(64, 20, 0), ['苏婉青'])['苏婉青']['合意沉沦'], '未达')
        for dep_v, cap_v in ((0, 30), (25, 30), (55, 60), (85, 90), (95, 100)):
            h_chk = sc.build_gate_hint(self._state(60, dep_v, 0, 50, 40, 20, cap_v), ['苏婉青'])
            for row in h_chk.values():
                for v in row.values():
                    self.assertFalse(any(ch.isdigit() for ch in v), 'gate_hint 不带精确数值: %r' % v)

    def test_02_settlement_spec_default_on_and_explicit_off(self):
        default_spec = sc.build_settlement_spec(*self._spec_args())
        self.assertIn('苏婉青', default_spec['user_context']['gate_hint'])
        self.assertIn('gate_hint_note', default_spec['user_context'])
        on = sc.build_settlement_spec(*self._spec_args(),
                                      settlement_custom_rules={'settlement_gate_hint': 'on'})
        self.assertIn('苏婉青', on['user_context']['gate_hint'])
        self.assertIn('gate_hint_note', on['user_context'])
        off = sc.build_settlement_spec(*self._spec_args(),
                                       settlement_custom_rules={'settlement_gate_hint': 'off'})
        self.assertNotIn('gate_hint', off['user_context'])

    def test_03_ab_alternates_by_round_parity(self):
        for rnd, expect in ((1, True), (2, False), (3, True), (4, False)):
            spec = sc.build_settlement_spec(*self._spec_args(rnd=rnd),
                                            settlement_custom_rules={'settlement_gate_hint': 'ab'})
            self.assertEqual('gate_hint' in spec['user_context'], expect, rnd)

    def test_04_prefs_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(ir.load_story_prefs(td).get('settlement_gate_hint'), 'on')
            ir.save_story_prefs(td, {'settlement_gate_hint': 'off'})
            self.assertEqual(ir.load_story_prefs(td)['settlement_gate_hint'], 'off')
            ir.save_story_prefs(td, {'settlement_gate_hint': 'ab'})
            self.assertEqual(ir.load_story_prefs(td)['settlement_gate_hint'], 'ab')
            with self.assertRaises(rr.RoundError):
                ir.save_story_prefs(td, {'settlement_gate_hint': 'maybe'})


if __name__ == '__main__':
    unittest.main(verbosity=2)

import random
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


class Phase3PacingAndHostPhysTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        layers = save_store.default_layers()
        save_store.save_bundle(root, st, layers)
        mem = root / '存档' / '全局记忆库.txt'
        return td, root, st, layers, mem

    def test_high_shame_soft_cap_is_minus_7_and_mid_shame_keeps_minus_10(self):
        td, root, st, layers, mem = self._make_stage()
        try:
            # High shame (>70) with heavy stack (C烈度_重度 + Lv.4 + charm 95 + L3 + stealth + collar) -> clamped to -7
            st['panels']['沈知韫']['羞耻'] = 82
            st['panels']['沈知韫']['堕落'] = 10
            st['panels']['沈知韫']['被动'] = 4
            save_store.save_bundle(root, st, layers)
            res_hi = ic.process_shame_system(
                {'沈知韫': ['C烈度_重度', '首次']}, str(mem),
                privacy='thin_wall', host_charm=96,
                body_acts={'沈知韫': ['foot']},
                wardrobe_traits_map={'沈知韫': {'collar_leash'}},
            )
            self.assertEqual(res_hi['沈知韫'], 75)  # 82 - 7

            # Mid/low shame (<=70) keeps -10 soft cap
            st['panels']['沈知韫']['羞耻'] = 65
            save_store.save_bundle(root, st, layers)
            res_mid = ic.process_shame_system(
                {'沈知韫': ['C烈度_重度', '首次']}, str(mem),
                privacy='thin_wall', host_charm=96,
                body_acts={'沈知韫': ['foot']},
                wardrobe_traits_map={'沈知韫': {'collar_leash'}},
            )
            self.assertEqual(res_mid['沈知韫'], 55)  # 65 - 10
        finally:
            td.cleanup()

    def test_task_affection_anti_farming_min_step_and_repeat_guard(self):
        td, root, st, layers, mem = self._make_stage()
        old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
        try:
            ic.BASE_DIR, ic.MEMORY_FILE = str(root), str(mem)
            st['tasks']['current'] = None
            st['panels']['苏婉青']['好感'] = 50
            save_store.save_bundle(root, st, layers)
            ic.process_task_system(
                {'title': '小步试探', 'target': '苏婉青', 'attr': '好感', 'value': 52, 'tier': 'small', 'item_name': '白玉簪', 'item_desc': '素雅白玉簪'},
                1, str(mem),
            )
            parsed = ic._parse_task_block(mem.read_text(encoding='utf-8'))
            self.assertEqual(parsed['current']['value'], 55)  # clamped up to +5

            # High affection (>=90) consecutive repeat on same heroine bumps +6 (clamped by cap 100)
            st['panels']['沈知韫']['好感'] = 92
            st['tasks']['current'] = None
            st['tasks']['history'] = ['TASK-005 | 暗潮微澜 | 沈知韫好感达到92 |完成于回合1 |奖励积分+20经验+12道具×1']
            save_store.save_bundle(root, st, layers)
            ic.process_task_system(
                {'title': '连环白刷', 'target': '沈知韫', 'attr': '好感', 'value': 94, 'tier': 'small', 'item_name': '青瓷杯', 'item_desc': '素色青瓷杯'},
                2, str(mem),
            )
            parsed2 = ic._parse_task_block(mem.read_text(encoding='utf-8'))
            self.assertEqual(parsed2['current']['value'], 98)  # 92 + (4 + 2)
        finally:
            ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem
            td.cleanup()

    def test_host_phys_strict_separation_desire_vs_climax_and_no_duplicate_warning(self):
        st = save_store.default_state()
        st['intimate']['scene_active'] = True
        st['intimate']['host_phys']['desire'] = 92
        st['intimate']['host_phys']['climax'] = 20
        st['intimate']['host_phys']['edging_streak'] = 2
        ic.advance_intimate_state(
            st,
            events={'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'locked_private'},
            active_cast=['沈知韫'],
            location='徐家主宅',
            category='A',
        )
        # Desire alone must NOT keep edging_streak climbing when climax < 80
        self.assertEqual(st['intimate']['host_phys']['edging_streak'], 0)

        # Climax >= 80 drives edging_streak & single compiler warning
        st['intimate']['host_phys']['climax'] = 85
        st['intimate']['host_phys']['edging_streak'] = 2
        ic.advance_intimate_state(
            st,
            events={'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'locked_private'},
            active_cast=['沈知韫'],
            location='徐家主宅',
            category='C',
            prose_text='徐志北低头亲吻沈知韫，肉棒顶入深处抽送',
        )
        self.assertEqual(st['intimate']['host_phys']['edging_streak'], 3)

        view = {
            'panels': [
                '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 72',
                '[沈知韫] 好感 80 | 羞耻 65 | 堕落 15 | 欲望 55 | 高潮 0 | 体力 80 | 内射 0次 | 怀孕 False | 被动 Lv.0',
            ],
            'cast': ['沈知韫'],
            'location': '徐家主宅',
            'buffs': st['buffs'],
            'intimate': st['intimate'],
            'npc_mind': st['npc_mind'],
            'mechanics': st['mechanics'],
            'presence': st['presence'],
        }
        brief = sc.compile_state_qualitative_brief(view)
        self.assertIn('宿主极限控场', brief)
        self.assertEqual(brief.count('严禁代打擅自射精'), 1)

        # High desire with low climax must NOT emit ejaculation warning
        st['intimate']['host_phys']['climax'] = 10
        st['intimate']['host_phys']['desire'] = 90
        st['intimate']['host_phys']['edging_streak'] = 0
        brief_des = sc.compile_state_qualitative_brief(view)
        self.assertIn('宿主欲火高炽·控欲边缘', brief_des)
        self.assertNotIn('严禁代打擅自射精', brief_des)

    def test_early_low_vigilance_xcy_clock_gets_shadow_boost(self):
        td, root, st, layers, mem = self._make_stage()
        try:
            st['director']['offstage_clocks']['CLK_XCY'] = {'p': 4, 'ph': 0, 'so': False, 'cd': 0}
            st['director']['global_cooldown'] = 0
            st['director']['turns_since_beat'] = 4
            save_store.save_bundle(root, st, layers)
            mem_txt = mem.read_text(encoding='utf-8')
            roll = sp.roll_director_beat(
                ROOT,
                {'location': '徐家主宅', 'cast': ['沈知韫'], 'intimate': st['intimate'], 'npc_mind': st['npc_mind']},
                mem_txt,
                {'clock': {'day': 1, 'time': '21:00'}},
                '周五',
                rng=random.Random(1),
            )
            self.assertGreaterEqual(roll['probability'], 0.22)
        finally:
            td.cleanup()


if __name__ == '__main__':
    unittest.main()

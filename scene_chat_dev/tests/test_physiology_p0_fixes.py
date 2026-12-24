"""Phase 1 (P0) verification: Bug fixes, dead-code cleanup, and Buff decay baseline corrections."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store
import story_progression as sp


class PhysiologyP0FixesTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        layers = save_store.default_layers()
        save_store.save_bundle(root, st, layers)
        return td, root, st, layers

    def test_01_apply_story_events_reads_host_biz_from_state_and_mitigates_violation(self):
        """Fix #1: host_biz_aff must read from state['panels']['系统宿主'], not empty turn-delta panels."""
        td1, root1, st1, ly1 = self._make_stage()
        td2, root2, st2, ly2 = self._make_stage()
        old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
        try:
            # Baseline: biz=0, C烈度_重度 on aff=50, shame=80 -> raw drop -10
            # 固定 v1：本测试验证 host_biz 读取来源；v2 的单轮上限 6 会把 C重 的减免差异抹平。
            st1['mechanics']['settlement_policy'] = 'v1'
            st1['panels']['系统宿主']['商业嗅觉'] = 0
            st1['panels']['沈知韫'].update({'好感': 50, '羞耻': 80, '堕落': 0, '被动': 0})
            save_store.save_bundle(root1, st1, ly1)
            ic.BASE_DIR = str(root1)
            ic.MEMORY_FILE = str(root1 / '存档' / '全局记忆库.txt')
            ic.apply_story_events(
                {'shame_events': {'沈知韫': ['C烈度_重度']}, 'depravity_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                None, 1, active_cast=['沈知韫'], defer_task=True,
            )
            st1_after, _, _ = save_store.load_bundle(root1)
            aff_biz0 = st1_after['panels']['沈知韫']['好感']

            # With biz=100 (继承者威压 -25%), drop should be strictly lighter (-10 -> -8)
            st2['mechanics']['settlement_policy'] = 'v1'
            st2['panels']['系统宿主']['商业嗅觉'] = 100
            st2['panels']['沈知韫'].update({'好感': 50, '羞耻': 80, '堕落': 0, '被动': 0})
            save_store.save_bundle(root2, st2, ly2)
            ic.BASE_DIR = str(root2)
            ic.MEMORY_FILE = str(root2 / '存档' / '全局记忆库.txt')
            res2 = ic.apply_story_events(
                {'shame_events': {'沈知韫': ['C烈度_重度']}, 'depravity_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                None, 1, active_cast=['沈知韫'], defer_task=True,
            )
            st2_after, _, _ = save_store.load_bundle(root2)
            aff_biz100 = st2_after['panels']['沈知韫']['好感']

            self.assertGreater(aff_biz100, aff_biz0, 'biz=100 must reduce C-tier violation affection drop')
            self.assertEqual(aff_biz0, 40)
            self.assertEqual(aff_biz100, 42)
            self.assertTrue(any('继承者威压' in str(n.get('text', '')) for n in (res2.get('calc_notes') or [])))
        finally:
            ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem
            td1.cleanup()
            td2.cleanup()

    def test_02_lv4_shame_erosion_coeff_unified_at_065_in_depravity_only_path(self):
        """Fix #2: depravity-only clamp uses the unified 0.60 erosion coefficient."""
        td, root, st, ly = self._make_stage()
        old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
        try:
            st['panels']['沈知韫'].update({'被动': 4, '堕落': 95, '羞耻': 60})
            st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 100
            save_store.save_bundle(root, st, ly)
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(root / '存档' / '全局记忆库.txt')
            ic.apply_story_events(
                {'shame_events': {}, 'depravity_events': {'沈知韫': ['被迫吞咽精液']}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                None, 1, active_cast=['沈知韫'], defer_task=True,
            )
            st_after, _, _ = save_store.load_bundle(root)
            # dep=100, unified coeff=0.60 -> shame_cap = 100 - int(100 * 0.60) = 40
            self.assertEqual(st_after['panels']['沈知韫']['堕落'], 100)
            self.assertEqual(st_after['panels']['沈知韫']['羞耻'], 40)
        finally:
            ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem
            td.cleanup()

    def test_03_offstage_buff_carry_minutes_eliminates_remainder_loss(self):
        """Fix #3a: 30m + 30m offstage = 60m -> 1 tick + carry 15m; next +30m = 45m -> 1 tick + carry 0m."""
        st = save_store.default_state()
        ic.upsert_state_buff(
            st, 'actor', '沈知韫',
            {'name': '沉烟惑心', 'domain': 'sensual', 'tier': 'L1', 'turns': 4, 'decay_mode': 'presence_or_clock', 'effect': '暖光微醺'},
            clock={'day': 1, 'time': '10:00'},
        )
        # +30m -> 0 ticks, carry=30
        ic.tick_state_buffs(st, present_actors=['苏婉青'], new_clock={'day': 1, 'time': '10:30'})
        b = st['buffs']['actors']['沈知韫'][0]
        self.assertEqual(b['turns'], 4)
        self.assertEqual(b.get('carry_minutes'), 30)

        # Normalize roundtrip preserves carry_minutes
        st_norm = save_store.normalize_state(st)
        self.assertEqual(st_norm['buffs']['actors']['沈知韫'][0].get('carry_minutes'), 30)

        # +30m -> total 60m -> 1 tick (4->3), carry=15
        ic.tick_state_buffs(st_norm, present_actors=['苏婉青'], new_clock={'day': 1, 'time': '11:00'})
        b2 = st_norm['buffs']['actors']['沈知韫'][0]
        self.assertEqual(b2['turns'], 3)
        self.assertEqual(b2.get('carry_minutes'), 15)

        # +30m -> total 45m -> 1 tick (3->2), carry=0 (omitted)
        ic.tick_state_buffs(st_norm, present_actors=['苏婉青'], new_clock={'day': 1, 'time': '11:30'})
        b3 = st_norm['buffs']['actors']['沈知韫'][0]
        self.assertEqual(b3['turns'], 2)
        self.assertEqual(b3.get('carry_minutes', 0), 0)

    def test_04_bathing_wash_cuts_fluid_lock_and_clears_washable_topical_buffs(self):
        """Fix #3b: bathing reduces 持续_体液锁定 by 8 (floor 4), clears washable topical buffs, keeps non-washable."""
        st = save_store.default_state()
        ic.upsert_state_buff(
            st, 'actor', '苏婉青',
            {'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L3', 'turns': 24, 'decay_mode': 'global_turn', 'effect': '欲望锁底>=85'},
            clock={'day': 1, 'time': '20:00'},
        )
        ic.upsert_state_buff(
            st, 'actor', '苏婉青',
            {'name': '蚀骨温流', 'effect_id': 'topical_oil', 'domain': 'sensual', 'tier': 'L1', 'turns': 3, 'decay_mode': 'presence_or_clock', 'effect': '秘油皮下传导', 'washable': True},
            clock={'day': 1, 'time': '20:00'},
        )
        ic.upsert_state_buff(
            st, 'actor', '苏婉青',
            {'name': '沉烟惑心', 'effect_id': 'room_candle', 'domain': 'sensual', 'tier': 'L1', 'turns': 3, 'decay_mode': 'presence_or_clock', 'effect': '暖光香烛', 'washable': False},
            clock={'day': 1, 'time': '20:00'},
        )
        # Verify explicit washable flag is preserved and non-washable buff is not marked
        by_name = {b['name']: b for b in st['buffs']['actors']['苏婉青']}
        self.assertTrue(by_name['蚀骨温流'].get('washable'))
        self.assertFalse(by_name['沉烟惑心'].get('washable', False))

        st['counters']['空耗_连续未纾解_苏婉青'] = 1
        notes = []
        ic.apply_wash_buff_decay(st, ['苏婉青'], new_clock={'day': 1, 'time': '20:20'}, calc_notes_out=notes)
        after = {b['name']: b for b in st['buffs']['actors']['苏婉青']}
        self.assertNotIn('蚀骨温流', after)
        self.assertIn('沉烟惑心', after)
        self.assertEqual(after['持续_体液锁定']['turns'], 16)
        self.assertIn('66', after['持续_体液锁定']['effect'])
        self.assertEqual(st['counters']['空耗_连续未纾解_苏婉青'], 0)
        self.assertTrue(any('沐浴清洗' in str(n.get('text', '')) for n in notes))

        # Second wash: 16 -> 8; third wash: 8 -> 4 (floor 4); fourth wash: 4 -> 4
        ic.apply_wash_buff_decay(st, ['苏婉青'], new_clock={'day': 1, 'time': '20:30'})
        self.assertEqual({b['name']: b for b in st['buffs']['actors']['苏婉青']}['持续_体液锁定']['turns'], 8)
        ic.apply_wash_buff_decay(st, ['苏婉青'], new_clock={'day': 1, 'time': '20:40'})
        self.assertEqual({b['name']: b for b in st['buffs']['actors']['苏婉青']}['持续_体液锁定']['turns'], 4)
        ic.apply_wash_buff_decay(st, ['苏婉青'], new_clock={'day': 1, 'time': '20:50'})
        self.assertEqual({b['name']: b for b in st['buffs']['actors']['苏婉青']}['持续_体液锁定']['turns'], 4)

        # advance_intimate_state reports washed_heroines when bathing prose occurs
        meta = ic.advance_intimate_state(
            st, {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            active_cast=['苏婉青'], prose_text='苏婉青去浴室彻底冲了个热水澡擦干换好衣服', category='A',
        )
        self.assertIn('苏婉青', meta.get('washed_heroines') or [])

    def test_05_preserve_overnight_keys_protects_bedtime_mounted_buff(self):
        """Fix #3c: buffs mounted in the same overnight turn survive overnight tick while older ones clear."""
        st = save_store.default_state()
        ic.upsert_state_buff(
            st, 'actor', '徐念薇',
            {'name': '旧日香烛', 'domain': 'sensual', 'tier': 'L1', 'turns': 2, 'decay_mode': 'presence_or_clock', 'effect': '旧效果'},
            clock={'day': 1, 'time': '18:00'},
        )
        protected = ic.upsert_state_buff(
            st, 'actor', '徐念薇',
            {'name': '舒缓照料', 'domain': 'medical', 'tier': 'L1', 'turns': 2, 'decay_mode': 'presence_or_clock', 'effect': '睡前热敷'},
            clock={'day': 1, 'time': '23:30'},
        )
        exp = ic.tick_state_buffs(
            st,
            present_actors=[],
            new_clock={'day': 2, 'time': '08:00'},
            overnight=True,
            preserve_overnight_keys={('actor', '徐念薇', save_store.buff_source_key(protected))},
        )
        rem_names = {b['name']: b['turns'] for b in st['buffs']['actors']['徐念薇']}
        self.assertEqual(rem_names, {'舒缓照料': 2})
        self.assertEqual([e['name'] for e in exp], ['旧日香烛'])

    def test_06_dead_micro_state_helpers_removed_and_legacy_compat_preserved(self):
        """Fix #4: zero-caller dead helpers removed from story_progression; legacy MICRO_STATES compat intact."""
        self.assertFalse(hasattr(sp, 'derive_micro_state_changes'))
        self.assertFalse(hasattr(sp, '_MICRO_NOTE_LABELS'))
        self.assertEqual(save_store.MICRO_STATES, ('momentary_ease', 'residual_tension', 'confusion_debt'))


if __name__ == '__main__':
    unittest.main()

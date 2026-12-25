"""End-to-end regression suite for physiological satiety, fluid lock grace, and unrelieved_streak fixes."""
import copy
import sys
import tempfile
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


class SatietyAndUnrelievedFixTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        ly = save_store.default_layers()
        save_store.save_bundle(root, st, ly)
        mem = root / '存档' / '全局记忆库.txt'
        return td, root, st, ly, mem

    def _base_body(self, *, round_no=2, npc='苏婉青', intensity='A', ds_events=None, shame_events=None):
        return {
            'current_round': round_no,
            'memory_deltas': {
                'round_conditions': {
                    'intensity': intensity,
                    'effective_progress': True,
                    'scene': '市中心顶层公寓',
                    'npc': npc,
                    'action_changed': True,
                    'stress_signals': 0,
                    'breakout_triggered': [],
                },
            },
            'micro_state_changes': {},
            'counter_updates': {},
            'system_log': '',
            'shame_events': shame_events or {},
            'depravity_events': {},
            'ds_events': ds_events or {},
            'affection_events': {},
            'host_events': [],
            'vigilance_events': {},
        }

    def test_01_fluid_lock_satiety_window_suspends_rebound_and_prevents_unrelieved_loop(self):
        """After climax under 持续_体液锁定, satiety grace holds desire <=52 and keeps 空耗_连续未纾解 at 0."""
        td, root, st, ly, mem = self._make_stage()
        orig_mem, orig_base = ic.MEMORY_FILE, ic.BASE_DIR
        try:
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(mem)
            st['panels']['苏婉青'].update({'好感': 80, '羞耻': 35, '堕落': 50, '欲望': 52, '体力': 60, '高潮': 0, '内射': 1})
            ic.upsert_state_buff(
                st, 'actor', '苏婉青',
                {'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L3', 'turns': 22, 'decay_mode': 'global_turn', 'effect': '欲望锁底>=78'},
            )
            st['intimate']['afterglow_window']['苏婉青'] = {
                'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False,
            }
            st['counters']['空耗_连续未纾解_苏婉青'] = 1
            save_store.save_bundle(root, st, ly)

            # Calm post-climax turn: satiety grace suspends fluid-lock floor (<=52) and clears unrelieved_streak!
            derived, _, _, counts = rr._derive_lifecycle(
                ic, self._base_body(npc='苏婉青', intensity='A'), st,
                active_cast=['苏婉青'], allow_natural_cooling=True, elapsed_hours=0, action_category='A',
            )
            self.assertEqual(counts['空耗_连续未纾解_苏婉青'], 0)
            self.assertNotIn(ic._event_tag('DS_11'), derived['ds_events'].get('苏婉青', []))

            ds_out = ic.process_desire_stamina_system(
                {'苏婉青': []}, str(mem), active_cast=['苏婉青'],
                actor_buffs_map=st['buffs']['actors'],
                afterglow_map=st['intimate']['afterglow_window'],
                allow_natural_cooling=True, action_category='A',
            )['苏婉青']
            self.assertLessEqual(ds_out['欲望'], 52)
        finally:
            ic.MEMORY_FILE, ic.BASE_DIR = orig_mem, orig_base
            td.cleanup()

    def test_02_aftercare_extends_satiety_once_and_re_arousal_breaks_into_multi_orgasm(self):
        """Route A aftercare extends satiety by +1 turn (max once); active stimulation breaks grace immediately for multi-orgasm."""
        td, root, st, ly, mem = self._make_stage()
        try:
            st['panels']['苏婉青'].update({'好感': 75, '羞耻': 40, '堕落': 40, '欲望': 60, '体力': 65, '高潮': 0})
            st['intimate']['scene_active'] = True
            st['intimate']['session_orgasms']['苏婉青'] = 1
            st['intimate']['afterglow_window']['苏婉青'] = {
                'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False,
            }
            st['counters']['空耗_连续未纾解_苏婉青'] = 1
            save_store.save_bundle(root, st, ly)

            # 1st gentle aftercare: turns stays 2 (extended +1 once), fluid_relief_grace stays True, counter clears to 0
            meta1 = ic.advance_intimate_state(
                st, {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private', 'intimate_active': True},
                active_cast=['苏婉青'], category='A',
                prose_text='徐志北给苏婉青递来温水。苏婉青接过喝下。',
            )
            self.assertTrue(meta1['aftercare_triggered'])
            ag1 = st['intimate']['afterglow_window']['苏婉青']
            self.assertEqual(ag1['turns'], 2)
            self.assertTrue(ag1['fluid_relief_grace'])
            self.assertTrue(ag1['aftercare_extended'])
            self.assertEqual(st['counters']['空耗_连续未纾解_苏婉青'], 0)
            self.assertLessEqual(st['panels']['苏婉青']['欲望'], 52)

            # 2nd gentle aftercare: cannot extend infinitely -> turns decrements 2 -> 1, grace still preserved
            ic.advance_intimate_state(
                st, {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private', 'intimate_active': True},
                active_cast=['苏婉青'], category='A',
                prose_text='徐志北给苏婉青递来温水。苏婉青接过喝下。',
            )
            ag2 = st['intimate']['afterglow_window']['苏婉青']
            self.assertEqual(ag2['turns'], 1)
            self.assertTrue(ag2['fluid_relief_grace'])

            # Active push during remaining satiety window breaks grace immediately & grants multi-orgasm baseline
            st['intimate']['afterglow_window']['苏婉青'] = {
                'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False,
            }
            st['panels']['苏婉青']['欲望'] = 52
            ic.upsert_state_buff(
                st, 'actor', '苏婉青',
                {'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L3', 'turns': 22, 'decay_mode': 'global_turn', 'effect': '欲望锁底>=78'},
            )
            save_store.save_bundle(root, st, ly)
            ds_push = ic.process_desire_stamina_system(
                {'苏婉青': ['刺激_物理', '高潮_轻度累积']}, str(mem),
                active_cast=['苏婉青'], intimate_active=True,
                actor_buffs_map=st['buffs']['actors'],
                afterglow_map=st['intimate']['afterglow_window'],
                session_orgasms_map={'苏婉青': 1},
            )['苏婉青']
            # While satiety grace is active the fluid-lock floor stays suspended: desire rises by DS_04 only (52+10=62).
            self.assertEqual(ds_push['欲望'], 62)
            self.assertGreaterEqual(ds_push['高潮'], 40)

            ic.advance_intimate_state(
                st, {'shame_events': {'苏婉青': ['C烈度_中度']}, 'ds_events': {'苏婉青': ['高潮_轻度累积']}, 'affection_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private', 'intimate_active': True},
                active_cast=['苏婉青'], category='C',
            )
            self.assertFalse(st['intimate']['afterglow_window']['苏婉青']['fluid_relief_grace'])
        finally:
            td.cleanup()

    def test_03_auto_climax_in_derive_lifecycle_clears_unrelieved_without_false_ds11(self):
        """When backend multipliers push orgasm >=100 (auto-climax without explicit DS_17), _derive_lifecycle clears streak & skips DS_11."""
        td, root, st, ly, mem = self._make_stage()
        orig_mem, orig_base = ic.MEMORY_FILE, ic.BASE_DIR
        try:
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(mem)
            st['panels']['沈知韫'].update({'好感': 85, '羞耻': 40, '堕落': 50, '欲望': 90, '体力': 70, '高潮': 85})
            st['counters']['空耗_连续未纾解_沈知韫'] = 1
            st['intimate']['scene_active'] = True
            st['intimate']['body_dev']['沈知韫']['foot'] = 70
            save_store.save_bundle(root, st, ly)

            # High orgasm + DS_14 (no explicit DS_17) triggers auto-climax in preview -> streak resets to 0, NO DS_11!
            derived, _, _, counts = rr._derive_lifecycle(
                ic,
                self._base_body(
                    npc='沈知韫', intensity='C',
                    ds_events={'沈知韫': ['高潮_轻度累积']},
                    shame_events={'沈知韫': ['C烈度_中度']},
                ),
                st,
                active_cast=['沈知韫'],
                allow_natural_cooling=False,
                action_category='C',
                body_acts={'沈知韫': ['foot']},
            )
            self.assertEqual(counts['空耗_连续未纾解_沈知韫'], 0)
            self.assertNotIn(ic._event_tag('DS_11'), derived['ds_events'].get('沈知韫', []))
        finally:
            ic.MEMORY_FILE, ic.BASE_DIR = orig_mem, orig_base
            td.cleanup()

    def test_04_exhaustion_stops_seepage_accelerates_cooling_and_exempts_unrelieved(self):
        """Physiological blackout (stamina <=15) stops good-will seepage, cools desire/orgasm faster, and clears unrelieved_streak."""
        td, root, st, ly, mem = self._make_stage()
        orig_mem, orig_base = ic.MEMORY_FILE, ic.BASE_DIR
        try:
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(mem)
            st['panels']['沈知韫'].update({'好感': 87, '羞耻': 54, '堕落': 56, '欲望': 90, '体力': 0, '高潮': 37})
            st['counters']['空耗_连续未纾解_沈知韫'] = 1
            save_store.save_bundle(root, st, ly)

            # Non-intimate B-tier while exhausted: no seepage, cools desire (-3 B + -10 exhaust = -13) and orgasm (-8 B + -20 exhaust = -28)
            cooled = ic.process_desire_stamina_system(
                {}, str(mem), active_cast=['沈知韫'], intimate_active=False,
                allow_natural_cooling=True, action_category='B', elapsed_hours=0,
            )['沈知韫']
            self.assertEqual(cooled['欲望'], 77)
            self.assertEqual(cooled['高潮'], 9)

            # Even though desire 77 > 70, stamina <= 15 exempts from unrelieved_streak & DS_11
            derived, _, _, counts = rr._derive_lifecycle(
                ic, self._base_body(npc='沈知韫', intensity='B'), st,
                active_cast=['沈知韫'], allow_natural_cooling=True, action_category='B',
            )
            self.assertEqual(counts['空耗_连续未纾解_沈知韫'], 0)
            self.assertNotIn(ic._event_tag('DS_11'), derived['ds_events'].get('沈知韫', []))

            # Healthy heroine seepage caps cleanly at 65 (never runs away to 100)
            st['panels']['沈知韫'].update({'体力': 80, '欲望': 64})
            save_store.save_bundle(root, st, ly)
            seep_cap = ic.process_desire_stamina_system(
                {}, str(mem), active_cast=['沈知韫'], intimate_active=False,
                allow_natural_cooling=False, action_category='B',
                body_acts={'沈知韫': ['hand']},
            )['沈知韫']
            self.assertEqual(seep_cap['欲望'], 65)
        finally:
            ic.MEMORY_FILE, ic.BASE_DIR = orig_mem, orig_base
            td.cleanup()

    def test_05_offstage_unrelieved_streak_preserved_short_gap_and_decays_after_2h(self):
        """Offstage heroine keeps unrelieved_streak over short turns (enabling tier4 solo masturbation catch) and decays on >=2h gaps; DS_11 stays disabled."""
        td, root, st, ly, mem = self._make_stage()
        orig_mem, orig_base = ic.MEMORY_FILE, ic.BASE_DIR
        try:
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(mem)
            st['counters']['空耗_连续未纾解_苏婉青'] = 1
            save_store.save_bundle(root, st, ly)

            # Short offstage gap (0h): preserved at 1, DS_11 never fires.
            derived0, _, _, counts0 = rr._derive_lifecycle(
                ic, self._base_body(npc='沈知韫', intensity='A'), st,
                active_cast=['沈知韫'], elapsed_hours=0,
            )
            self.assertEqual(counts0['空耗_连续未纾解_苏婉青'], 1)
            self.assertNotIn(ic._event_tag('DS_11'), derived0['ds_events'].get('苏婉青', []))

            # Long offstage gap (>=2h): decays naturally 1 -> 0.
            _, _, _, counts2 = rr._derive_lifecycle(
                ic, self._base_body(npc='沈知韫', intensity='A'), st,
                active_cast=['沈知韫'], elapsed_hours=2,
            )
            self.assertEqual(counts2['空耗_连续未纾解_苏婉青'], 0)
        finally:
            ic.MEMORY_FILE, ic.BASE_DIR = orig_mem, orig_base
            td.cleanup()

    def test_06_compiler_and_snapshot_reflect_satiety_without_contradictory_unrelieved_cue(self):
        """Zone 2 brief surfaces satiety-afterglow wording, suspends fluid-lock text, and has no contradictory unrelieved cue."""
        st = save_store.default_state()
        st['panels']['苏婉青'].update({'好感': 80, '羞耻': 36, '堕落': 60, '欲望': 52, '体力': 50, '内射': 1})
        st['counters']['空耗_连续未纾解_苏婉青'] = 1
        st['intimate']['afterglow_window']['苏婉青'] = {
            'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False,
        }
        ic.upsert_state_buff(
            st, 'actor', '苏婉青',
            {'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L3', 'turns': 22, 'decay_mode': 'global_turn', 'effect': '体内精液残留与激素共振，欲望锁底>=78'},
        )
        view = {
            'panels': [
                '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 80',
                '[苏婉青] 好感 80 | 羞耻 36 | 堕落 60 | 欲望 52 | 高潮 0 | 体力 50 | 内射 1次 | 怀孕 False | 被动 Lv.4',
            ],
            'cast': ['苏婉青'],
            'location': '市中心顶层公寓',
            'buffs': {'苏婉青': st['buffs']['actors']['苏婉青']},
            'intimate': st['intimate'],
            'npc_mind': st['npc_mind'],
            'mechanics': st['mechanics'],
            'presence': st['presence'],
            'physiology': {
                '苏婉青': {
                    'unrelieved_streak': 1,
                    'afterglow_turns': 2,
                    'satiated': True,
                    'fluid_lock_suspended': True,
                },
            },
        }
        brief = sc.compile_state_qualitative_brief(view)
        self.assertIn('刚经历绝顶释放，余韵酥软', brief)
        self.assertIn('绝顶余温暂缓中', brief)
        self.assertNotIn('高欲久未纾解', brief)

        # Normalize roundtrip preserves aftercare_extended & turns up to 3
        st['intimate']['afterglow_window']['苏婉青'] = {
            'turns': 3, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': True,
        }
        norm = save_store.normalize_state(st)
        self.assertEqual(norm['intimate']['afterglow_window']['苏婉青']['turns'], 3)
        self.assertTrue(norm['intimate']['afterglow_window']['苏婉青']['aftercare_extended'])


if __name__ == '__main__':
    unittest.main()

"""Phase 2 (P1-A) verification: Acute shame surge, Basson aftercare/multi-orgasm, symmetric cooling & smooth plateau."""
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


class PhysiologyP1ALoopsTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        layers = save_store.default_layers()
        save_store.save_bundle(root, st, layers)
        mem = root / '存档' / '全局记忆库.txt'
        return td, root, st, layers, mem

    def test_01_acute_shame_lifecycle_excitation_transfer_and_late_game_contrast(self):
        """Late-game low-shame heroine still triggers acute_shame surge in stealth/exposed contexts & transfers to SES."""
        td, root, st, ly, mem = self._make_stage()
        try:
            st['panels']['沈知韫'].update({'好感': 90, '羞耻': 25, '堕落': 80, '欲望': 45})
            save_store.save_bundle(root, st, ly)

            # Stealth C-tier + climax spikes acute_shame (28 + 20 = 48 -> >=45; add open_crotch/collar or repeat -> >=50)
            meta1 = ic.advance_intimate_state(
                st,
                {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {'沈知韫': ['触发高潮_绝顶清算']}, 'host_events': []},
                scene_state={'privacy': 'thin_wall', 'intimate_active': True},
                active_cast=['沈知韫'],
                category='C',
            )
            self.assertEqual(st['intimate']['acute_shame']['沈知韫'], 48)
            self.assertEqual(st['intimate']['afterglow_window']['沈知韫']['turns'], 2)

            # Second stealth C push exceeds 50 peak
            meta2 = ic.advance_intimate_state(
                st,
                {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}, 'host_events': []},
                scene_state={'privacy': 'thin_wall', 'intimate_active': True},
                active_cast=['沈知韫'],
                category='C',
            )
            self.assertGreaterEqual(st['intimate']['acute_shame']['沈知韫'], 70)
            self.assertIn('沈知韫', meta2['acute_shame_peaks'])

            # Normalization roundtrip preserves acute_shame & afterglow_window
            norm = save_store.normalize_state(st)
            self.assertEqual(norm['intimate']['acute_shame']['沈知韫'], st['intimate']['acute_shame']['沈知韫'])
            self.assertEqual(norm['intimate']['afterglow_window']['沈知韫']['turns'], 1)

            # Dual-control profile: acute_shame>=30 & shame>=65 feeds SIS inhibition only; approach stays unchanged
            tp_base = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=75, cur_des=50, cur_dep=10, acute_shame=0)
            tp_ac = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=75, cur_des=50, cur_dep=10, acute_shame=64)
            self.assertEqual(tp_ac['approach'], tp_base['approach'])
            self.assertGreater(tp_ac['inhibition'], tp_base['inhibition'])

            # DS engine: acute_shame>=40 amplifies desire & orgasm mult
            st['panels']['沈知韫']['欲望'] = 30
            st['panels']['沈知韫']['高潮'] = 0
            save_store.save_bundle(root, st, ly)
            ds_base = ic.process_desire_stamina_system({'沈知韫': ['刺激_物理', '高潮_中度累积']}, str(mem), intimate_active=True, acute_shame_map={})
            ds_ac = ic.process_desire_stamina_system({'沈知韫': ['刺激_物理', '高潮_中度累积']}, str(mem), intimate_active=True, acute_shame_map={'沈知韫': 60})
            self.assertGreater(ds_ac['沈知韫']['欲望'], ds_base['沈知韫']['欲望'])
            self.assertGreater(ds_ac['沈知韫']['高潮'], ds_base['沈知韫']['高潮'])

            # Calm private A-tier decays acute_shame by 20; overnight clears to 0
            before_ac = st['intimate']['acute_shame']['沈知韫']
            ic.advance_intimate_state(st, {}, scene_state={'privacy': 'locked_private'}, active_cast=['沈知韫'], category='A')
            self.assertEqual(st['intimate']['acute_shame']['沈知韫'], max(0, before_ac - 20))
            ic.advance_intimate_state(st, {}, sleep_kind='overnight')
            self.assertEqual(st['intimate']['acute_shame']['沈知韫'], 0)
            self.assertEqual(st['intimate']['afterglow_window']['沈知韫']['turns'], 0)
        finally:
            td.cleanup()

    def test_02_basson_aftercare_healing_and_multi_orgasm_baseline_and_stepped_stamina(self):
        """Basson loop: Route A aftercare heals resentment/affection/stamina; Route B multi-orgasm starts at 25/35% with 15->22->28 cost."""
        td, root, st, ly, mem = self._make_stage()
        try:
            # Mount afterglow window after 1st climax
            st['panels']['苏婉青'].update({'好感': 70, '羞耻': 45, '堕落': 20, '欲望': 60, '体力': 70, '高潮': 0})
            st['npc_mind']['苏婉青']['resentment'] = 24
            st['intimate']['scene_active'] = True
            st['intimate']['session_orgasms']['苏婉青'] = 1
            st['intimate']['afterglow_window']['苏婉青'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True}
            save_store.save_bundle(root, st, ly)

            # Route A: gentle A-tier aftercare heals resentment -10, aff +1, sta +8 (2 natural + 4 base + 2 苏婉青 aftercare fingerprint)
            st_before = copy.deepcopy(st)
            meta_ac = ic.advance_intimate_state(
                st, {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private'}, active_cast=['苏婉青'], category='A',
                prose_text='徐志北递上温水给她，苏婉青接过喝下。',
            )
            self.assertTrue(meta_ac['aftercare_triggered'])
            self.assertEqual(st['panels']['苏婉青']['好感'], 71)
            self.assertEqual(st['panels']['苏婉青']['体力'], 78)
            self.assertEqual(st['npc_mind']['苏婉青']['resentment'], 14)
            _, notes = sp.collect_state_deltas(st_before, st, intimate_meta=meta_ac)
            self.assertTrue(any(n.get('kind') == 'aftercare' for n in notes))

            # Route B: continuing orgasm stimulation inside afterglow starts from 25% baseline + +0.12 mult
            ds_first = ic.process_desire_stamina_system(
                {'苏婉青': ['高潮_轻度累积']}, str(mem), intimate_active=True,
                afterglow_map={}, session_orgasms_map={'苏婉青': 0},
            )
            ds_chain2 = ic.process_desire_stamina_system(
                {'苏婉青': ['高潮_轻度累积']}, str(mem), intimate_active=True,
                afterglow_map={'苏婉青': {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True}},
                session_orgasms_map={'苏婉青': 1},
            )
            self.assertGreaterEqual(ds_chain2['苏婉青']['高潮'] - ds_first['苏婉青']['高潮'], 25)

            # Stepped climax stamina deduction: 1st -15, 2nd -22, 3rd -28
            st['panels']['苏婉青'].update({'体力': 80, '高潮': 90})
            save_store.save_bundle(root, st, ly)
            c1 = ic.process_desire_stamina_system({'苏婉青': ['触发高潮_绝顶清算']}, str(mem), session_orgasms_map={'苏婉青': 0})['苏婉青']['体力']
            c2 = ic.process_desire_stamina_system({'苏婉青': ['触发高潮_绝顶清算']}, str(mem), session_orgasms_map={'苏婉青': 1})['苏婉青']['体力']
            c3 = ic.process_desire_stamina_system({'苏婉青': ['触发高潮_绝顶清算']}, str(mem), session_orgasms_map={'苏婉青': 2})['苏婉青']['体力']
            self.assertEqual(c1, 65)
            self.assertEqual(c2, 58)
            self.assertEqual(c3, 52)
        finally:
            td.cleanup()

    def test_03_fluid_lock_climax_relief_grace_one_turn_breath(self):
        """Under 24-turn 持续_体液锁定, climax resets desire to 35; passive satiety-grace and post-grace turns cool naturally (52->42) since floor only lifts active restart input."""
        td, root, st, ly, mem = self._make_stage()
        try:
            st['panels']['沈知韫'].update({'欲望': 95, '高潮': 95, '体力': 80})
            ic.upsert_state_buff(
                st, 'actor', '沈知韫',
                {'name': '持续_体液锁定', 'domain': 'physiology', 'tier': 'L3', 'turns': 24, 'decay_mode': 'global_turn', 'effect': '欲望锁底>=78'},
            )
            save_store.save_bundle(root, st, ly)
            climax_res = ic.process_desire_stamina_system(
                {'沈知韫': ['触发高潮_绝顶清算']}, str(mem),
                actor_buffs_map=st['buffs']['actors'],
            )['沈知韫']
            self.assertEqual(climax_res['高潮'], 0)
            self.assertEqual(climax_res['欲望'], 35)

            # While satiety grace is active and no active re-arousal occurs, passive natural cooling still applies
            st['panels']['沈知韫']['欲望'] = 52
            save_store.save_bundle(root, st, ly)
            grace_res = ic.process_desire_stamina_system(
                {'沈知韫': []}, str(mem),
                active_cast=['沈知韫'],
                actor_buffs_map=st['buffs']['actors'],
                afterglow_map={'沈知韫': {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True}},
                allow_natural_cooling=True,
                elapsed_hours=1,
            )['沈知韫']
            self.assertEqual(grace_res['欲望'], 42)

            # Once satiety grace expires, a passive beat still cools naturally instead of lifting to the 78 restart floor
            next_res = ic.process_desire_stamina_system(
                {'沈知韫': []}, str(mem),
                active_cast=['沈知韫'],
                actor_buffs_map=st['buffs']['actors'],
                allow_natural_cooling=True,
                elapsed_hours=1,
            )['沈知韫']
            self.assertEqual(next_res['欲望'], 42)
        finally:
            td.cleanup()

    def test_04_symmetric_female_natural_cooling_smooth_80_plateau_and_seepage_guard(self):
        """Non-intimate turns cool female desire & residual orgasm; high wetness breaks 80 plateau smoothly; crowded public blocks seepage."""
        td, root, st, ly, mem = self._make_stage()
        try:
            # 1. Symmetric natural cooling: non-intimate A-tier + 2h -> des -15, org -65
            st['panels']['徐念薇'].update({'好感': 60, '羞耻': 70, '堕落': 10, '欲望': 60, '高潮': 85, '体力': 90})
            save_store.save_bundle(root, st, ly)
            cooled = ic.process_desire_stamina_system(
                {}, str(mem), active_cast=['徐念薇'], intimate_active=False,
                allow_natural_cooling=True, action_category='A', elapsed_hours=2,
            )['徐念薇']
            self.assertEqual(cooled['欲望'], 45)
            self.assertEqual(cooled['高潮'], 20)

            # 2. Smooth 80 plateau breakthrough when wetness >= 75
            st['panels']['徐念薇'].update({'欲望': 78, '高潮': 0})
            save_store.save_bundle(root, st, ly)
            capped80 = ic.process_desire_stamina_system(
                {'徐念薇': ['刺激_物理']}, str(mem), intimate_active=True, wetness_map={'徐念薇': 30},
            )['徐念薇']['欲望']
            smooth88 = ic.process_desire_stamina_system(
                {'徐念薇': ['刺激_物理']}, str(mem), intimate_active=True, wetness_map={'徐念薇': 80},
            )['徐念薇']['欲望']
            self.assertEqual(capped80, 80)
            self.assertEqual(smooth88, 88)

            # 3. Good-will seepage suppressed in crowded open_public daily turn (2+ heroines, no buff), active when solo
            st['panels']['沈知韫'].update({'好感': 85, '羞耻': 35, '欲望': 20})
            save_store.save_bundle(root, st, ly)
            crowded = ic.process_desire_stamina_system(
                {}, str(mem), active_cast=['沈知韫', '苏婉青'], privacy='open_public',
                intimate_active=False, allow_natural_cooling=True, action_category='B',
                shame_events={'沈知韫': ['C烈度_轻度']},
            )
            solo = ic.process_desire_stamina_system(
                {}, str(mem), active_cast=['沈知韫'], privacy='open_public',
                intimate_active=False, allow_natural_cooling=True, action_category='B',
                shame_events={'沈知韫': ['C烈度_轻度']},
            )
            self.assertEqual(crowded['沈知韫']['欲望'], 20)
            self.assertEqual(solo['沈知韫']['欲望'], 23)
        finally:
            td.cleanup()

    def test_05_compiler_emits_dynamic_zone2_cues_only_when_active(self):
        """Zone 2 dynamic cues appear for acute_shame >= 45 & afterglow_window > 0; zero bloat when inactive."""
        st = save_store.default_state()
        base_view = {
            'panels': [
                '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 72',
                '[沈知韫] 好感 85 | 羞耻 40 | 堕落 50 | 欲望 55 | 高潮 0 | 体力 80 | 内射 0次 | 怀孕 False | 被动 Lv.0',
            ],
            'cast': ['沈知韫'],
            'location': '徐家主宅',
            'buffs': st['buffs'],
            'intimate': copy.deepcopy(st['intimate']),
            'npc_mind': st['npc_mind'],
            'mechanics': st['mechanics'],
            'presence': st['presence'],
        }
        brief_calm = sc.compile_state_qualitative_brief(base_view)
        self.assertNotIn('此刻羞耻与自厌感强烈翻涌', brief_calm)
        self.assertNotIn('方才越界余温未散', brief_calm)

        active_view = copy.deepcopy(base_view)
        active_view['intimate']['acute_shame']['沈知韫'] = 60
        active_view['intimate']['afterglow_window']['沈知韫'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True}
        brief_hot = sc.compile_state_qualitative_brief(active_view)
        self.assertIn('此刻羞耻与自厌感强烈翻涌', brief_hot)
        self.assertIn('方才越界余温未散、呼吸尚轻，身体仍留着失控潮热与伦理回神余悸（刚经历绝顶释放，余韵酥软）', brief_hot)


if __name__ == '__main__':
    unittest.main()

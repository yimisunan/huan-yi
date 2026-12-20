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


class Phase4TensionWindowsTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        layers = save_store.default_layers()
        save_store.save_bundle(root, st, layers)
        mem = root / '存档' / '全局记忆库.txt'
        return td, root, st, layers, mem

    def test_adrenaline_window_triggers_boosts_arousal_and_gentle_bonding_and_roundtrips(self):
        td, root, st, layers, mem = self._make_stage()
        try:
            # 1. Biz clash mounts 2-turn adrenaline window
            meta = ic.advance_intimate_state(
                st,
                events={'shame_events': {}, 'ds_events': {}, 'host_events': ['商业_权力博弈']},
                scene_state={'privacy': 'semi_open'},
                active_cast=['沈知韫'],
                location='公司',
                category='A',
            )
            self.assertEqual(st['intimate']['adrenaline_window']['沈知韫']['turns'], 2)
            self.assertEqual(st['intimate']['adrenaline_window']['沈知韫']['source'], 'biz_clash')
            self.assertTrue(meta['adrenaline_mounted'])

            # Normalization round-trip preserves adrenaline_window
            norm = save_store.normalize_state(st)
            self.assertEqual(norm['intimate']['adrenaline_window']['沈知韫']['turns'], 2)
            self.assertEqual(norm['intimate']['adrenaline_window']['沈知韫']['source'], 'biz_clash')

            # 2. Arousal boost (+20%, min +2) during active adrenaline window
            st['panels']['沈知韫']['欲望'] = 20
            st['panels']['沈知韫']['好感'] = 70
            save_store.save_bundle(root, st, layers)
            ds_plain = ic.process_desire_stamina_system({'沈知韫': ['刺激_物理']}, str(mem), intimate_active=True, adrenaline_chars=set())
            ds_adr = ic.process_desire_stamina_system({'沈知韫': ['刺激_物理']}, str(mem), intimate_active=True, adrenaline_chars={'沈知韫'})
            self.assertEqual(ds_adr['沈知韫']['欲望'], ds_plain['沈知韫']['欲望'] + 2)

            # 3. Warm daily affection is judged by the submodel (no silent backend +1);
            #    active adrenaline window only decays and does not mutate resentment.
            aff_plain = ic.process_affection_system({'沈知韫': ['基础安抚']}, {}, str(mem), adrenaline_chars=set())
            aff_adr = ic.process_affection_system({'沈知韫': ['基础安抚']}, {}, str(mem), adrenaline_chars={'沈知韫'})
            self.assertEqual(aff_adr['沈知韫'], aff_plain['沈知韫'])

            st['npc_mind']['沈知韫']['resentment'] = 10
            ic.advance_intimate_state(
                st,
                events={'shame_events': {}, 'ds_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private'},
                active_cast=['沈知韫'],
                location='徐家主宅',
                category='A',
            )
            self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 10)
            self.assertEqual(st['intimate']['adrenaline_window']['沈知韫']['turns'], 1)

            # 4. Erotic accident director category also mounts adrenaline window
            ic.advance_intimate_state(
                st,
                events={'shame_events': {}, 'ds_events': {}, 'host_events': []},
                scene_state={'privacy': 'semi_open'},
                active_cast=['苏婉青'],
                location='市中心顶层公寓',
                category='A',
                director_category='erotic_accident',
            )
            self.assertEqual(st['intimate']['adrenaline_window']['苏婉青']['source'], 'erotic_accident')
            self.assertEqual(st['intimate']['adrenaline_window']['苏婉青']['turns'], 2)
        finally:
            td.cleanup()

    def test_public_mask_rebounds_mid_late_heroine_back_into_coy_tension_and_drops_in_private(self):
        st = save_store.default_state()
        st['panels']['沈知韫']['好感'] = 88
        st['panels']['沈知韫']['羞耻'] = 44  # normally yielding (inhibition < 60 even in open_public: 44+12=56)
        st['panels']['沈知韫']['欲望'] = 50
        st['panels']['沈知韫']['堕落'] = 25

        # Without public mask -> yielding
        tp_no_mask = ic.compute_tension_profile(
            '沈知韫', cur_aff=88, cur_shame=44, cur_des=50, cur_dep=25, privacy='open_public', public_mask_active=False,
        )
        self.assertEqual(tp_no_mask['quadrant'], 'yielding')

        # With public mask -> inhibition +22 -> back into coy_tension!
        tp_mask = ic.compute_tension_profile(
            '沈知韫', cur_aff=88, cur_shame=44, cur_des=50, cur_dep=25, privacy='open_public', public_mask_active=True,
        )
        self.assertEqual(tp_mask['quadrant'], 'coy_tension')
        self.assertTrue(tp_mask['public_mask_active'])

        # Exiting intimate scene into semi_open mounts 3-turn public_mask
        st_before = copy.deepcopy(st)
        st['intimate']['scene_active'] = True
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['present_actors'] = ['沈知韫']
        meta = ic.advance_intimate_state(
            st,
            events={'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'intimate_active': False, 'privacy': 'semi_open'},
            active_cast=['沈知韫'],
            location='徐家主宅',
            category='A',
        )
        self.assertEqual(st['intimate']['public_mask']['沈知韫']['turns'], 3)
        self.assertTrue(meta['public_mask_mounted'])

        # Receipt notes capture both public_mask and adrenaline activation
        st['intimate']['adrenaline_window']['沈知韫'] = {'turns': 2, 'source': 'biz_clash'}
        _, notes = sp.collect_state_deltas(st_before, st)
        kinds = {n['kind'] for n in notes}
        self.assertIn('public_mask', kinds)
        self.assertIn('adrenaline', kinds)

        # Compiler emits dynamic Zone 2 cues for both windows
        view = {
            'panels': [
                '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 72',
                '[沈知韫] 好感 88 | 羞耻 44 | 堕落 25 | 欲望 50 | 高潮 0 | 体力 80 | 内射 0次 | 怀孕 False | 被动 Lv.0',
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
        self.assertIn('先前压力仍有余波', brief)
        self.assertIn('身处公开视线内', brief)

        # Re-entering locked_private immediately drops public_mask
        ic.advance_intimate_state(
            st,
            events={'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'privacy': 'locked_private'},
            active_cast=['沈知韫'],
            location='徐家主宅',
            category='A',
        )
        self.assertEqual(st['intimate']['public_mask']['沈知韫']['turns'], 0)


if __name__ == '__main__':
    unittest.main()

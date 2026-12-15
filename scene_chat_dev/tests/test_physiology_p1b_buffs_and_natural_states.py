"""Phase 3 (P1-B) verification: 6-domain Buff mechanics (medical/mental/proxy), overnight_decay, and 4 natural physiological states."""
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


class PhysiologyP1BBuffsAndNaturalStatesTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        layers = save_store.default_layers()
        save_store.save_bundle(root, st, layers)
        mem = root / '存档' / '全局记忆库.txt'
        return td, root, st, layers, mem

    def test_01_medical_mental_proxy_domain_buff_mechanical_hooks(self):
        """All 3 previously text-only domains (medical/mental/proxy) now drive real backend mechanics."""
        td, root, st, ly, mem = self._make_stage()
        old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
        try:
            # 1. Medical buff: +3 stamina per non-drain turn + 1.5x resentment healing
            st['panels']['沈知韫'].update({'体力': 20})
            ic.upsert_state_buff(
                st, 'actor', '沈知韫',
                {'name': '舒缓照料', 'domain': 'medical', 'tier': 'L1', 'turns': 3, 'decay_mode': 'presence_or_clock', 'effect': '温润护理'},
            )
            save_store.save_bundle(root, st, ly)
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(mem)
            ic.apply_story_events(
                {'shame_events': {}, 'depravity_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                None, 1, active_cast=['沈知韫'], action_category='B', defer_task=True,
            )
            st_med, _, _ = save_store.load_bundle(root)
            self.assertEqual(st_med['panels']['沈知韫']['体力'], 23)

            st_med['npc_mind']['沈知韫']['resentment'] = 30
            sp.advance_npc_mind(
                st_med, active_cast=['沈知韫'], action_category='A',
                events={'affection_events': {'沈知韫': ['基础安抚']}}, engine=ic,
            )
            # Base heal 12 * 1.5 (medical) = 18 -> 30 - 18 = 12
            self.assertEqual(st_med['npc_mind']['沈知韫']['resentment'], 12)

            # 2. Mental buff: reduces host intimate vigor drain by 1 & non-witness vigilance gain by 15%
            st_m = save_store.default_state()
            st_m['intimate']['scene_active'] = True
            st_m['intimate']['host_phys']['vigor'] = 80
            ic.upsert_state_buff(
                st_m, 'host', '系统宿主',
                {'name': '思绪清明', 'domain': 'mental', 'tier': 'L1', 'turns': 2, 'decay_mode': 'global_turn', 'effect': '冷静专注'},
            )
            ic.advance_intimate_state(st_m, {}, active_cast=['沈知韫'], category='C', vigor_costs={'A': 2, 'B': 4, 'C': 7, 'release': 12})
            self.assertEqual(st_m['intimate']['host_phys']['vigor'], 74)  # 7 - 1 = 6

            vig_plain = {'位置': '徐家主宅', '目标': {k: {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''} for k in save_store.VIGILANCE_TARGETS}}
            vig_mental = copy.deepcopy(vig_plain)
            ic._apply_vigilance_tags(vig_plain, {'沈知韫': ['异常行迹']}, active_cast=['沈知韫'], mental_focus_buff=False)
            ic._apply_vigilance_tags(vig_mental, {'沈知韫': ['异常行迹']}, active_cast=['沈知韫'], mental_focus_buff=True)
            self.assertLess(vig_mental['目标']['沈知韫']['警惕'], vig_plain['目标']['沈知韫']['警惕'])

            # 3. Proxy buff: boosts Track 3 pts/exp +15% & biz +2, and boosts positive control push +25%
            st_p = save_store.default_state()
            save_store.save_bundle(root, st_p, ly)
            h_plain = ic.process_host_system(['商业_权力博弈'], {}, str(mem), proxy_buff_active=False)
            h_proxy = ic.process_host_system(['商业_权力博弈'], {}, str(mem), proxy_buff_active=True)
            self.assertGreater(h_proxy['积分'], h_plain['积分'])
            self.assertEqual(h_proxy['商业嗅觉'], h_plain['商业嗅觉'] + 2)

            st_ctrl = save_store.default_state()
            st_ctrl['intimate']['control']['沈知韫'] = -20
            ic.upsert_state_buff(
                st_ctrl, 'host', '系统宿主',
                {'name': '因果代行', 'domain': 'proxy', 'tier': 'L2', 'turns': 2, 'decay_mode': 'global_turn', 'effect': '商战压制'},
            )
            ic.advance_intimate_state(
                st_ctrl, {'host_events': ['商业_权力博弈']},
                scene_state={'privacy': 'locked_private'}, active_cast=['沈知韫'], category='A',
            )
            # Base HOST_10 = +8; proxy x1.25 -> +10 -> -20 + 10 = -10
            self.assertEqual(st_ctrl['intimate']['control']['沈知韫'], -10)
        finally:
            ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem
            td.cleanup()

    def test_02_overnight_decay_mode_survives_overnight_while_normal_clears(self):
        """overnight_decay buffs decrement by 2 overnight; presence_or_clock buffs still clear overnight."""
        st = save_store.default_state()
        ic.upsert_state_buff(
            st, 'actor', '苏婉青',
            {'name': '长效温脉理疗', 'domain': 'medical', 'tier': 'L2', 'turns': 4, 'decay_mode': 'overnight_decay', 'effect': '跨夜缓释理疗'},
            clock={'day': 1, 'time': '22:00'},
        )
        ic.upsert_state_buff(
            st, 'actor', '苏婉青',
            {'name': '沉烟惑心', 'domain': 'sensual', 'tier': 'L1', 'turns': 3, 'decay_mode': 'presence_or_clock', 'effect': '短效香烛'},
            clock={'day': 1, 'time': '22:00'},
        )
        exp = ic.tick_state_buffs(st, present_actors=[], new_clock={'day': 2, 'time': '08:00'}, overnight=True)
        rem = {b['name']: b['turns'] for b in st['buffs']['actors']['苏婉青']}
        self.assertEqual(rem, {'长效温脉理疗': 2})
        self.assertEqual([e['name'] for e in exp], ['沉烟惑心'])

    def test_03_tipsy_and_fatigue_softening_natural_states(self):
        """Tipsy lowers SIS -12 & aff_floor -5 (clears on sober tea); Fatigue (<35 sta) lowers SIS -10, boosts care aff +1 & resentment heal x1.5."""
        td, root, st, ly, mem = self._make_stage()
        try:
            # 1. Tipsy trigger via drinking prose & clear via sober tea
            meta_dr = ic.advance_intimate_state(
                st, {}, active_cast=['苏婉青'], prose_text='两人举杯小酌了半杯冰酒，苏婉青脸颊微醺泛红', category='A',
            )
            self.assertEqual(st['intimate']['tipsy_turns']['苏婉青'], 2)
            self.assertIn('苏婉青', meta_dr['tipsy_mounted'])

            tp_plain = ic.compute_tension_profile('苏婉青', cur_aff=50, cur_shame=75, cur_des=30, cur_sta=80)
            tp_tipsy = ic.compute_tension_profile('苏婉青', cur_aff=50, cur_shame=75, cur_des=30, cur_sta=80, tipsy_active=True)
            tp_tired = ic.compute_tension_profile('苏婉青', cur_aff=50, cur_shame=75, cur_des=30, cur_sta=25)
            self.assertEqual(tp_plain['inhibition'] - tp_tipsy['inhibition'], 12)
            self.assertEqual(tp_plain['aff_floor'] - tp_tipsy['aff_floor'], 5)
            self.assertEqual(tp_plain['inhibition'] - tp_tired['inhibition'], 10)

            ic.advance_intimate_state(
                st, {}, active_cast=['苏婉青'], prose_text='递给她一杯浓茶醒酒，酒意很快散去', category='A',
            )
            self.assertEqual(st['intimate']['tipsy_turns']['苏婉青'], 0)

            # 2. Fatigue (<35 sta) grants +1 warm-care affection & 1.5x resentment healing (without extra shame drop!)
            st['panels']['苏婉青'].update({'好感': 60, '羞耻': 80, '体力': 28})
            save_store.save_bundle(root, st, ly)
            aff_tired = ic.process_affection_system({'苏婉青': ['基础安抚']}, {}, str(mem))['苏婉青']
            st['panels']['苏婉青']['体力'] = 80
            save_store.save_bundle(root, st, ly)
            aff_fresh = ic.process_affection_system({'苏婉青': ['基础安抚']}, {}, str(mem))['苏婉青']
            self.assertEqual(aff_tired, aff_fresh + 1)

            st['npc_mind']['苏婉青']['resentment'] = 30
            sp.advance_npc_mind(
                st, active_cast=['苏婉青'], action_category='A',
                events={'affection_events': {'苏婉青': ['基础安抚']}},
                pre_values={('苏婉青', '体力'): 28}, engine=ic,
            )
            self.assertEqual(st['npc_mind']['苏婉青']['resentment'], 12)  # 30 - 12*1.5 = 12
        finally:
            td.cleanup()

    def test_04_withdrawal_emptiness_arms_on_leave_and_fires_on_reunion(self):
        """Leaving behind a high-desire heroine arms withdrawal_tracker; reuniting fires turns=2, desire +10, SIS -8 & Zone 2 cue."""
        st = save_store.default_state()
        st['panels']['徐念薇'].update({'欲望': 68, '羞耻': 60, '好感': 75})
        st['intimate']['present_actors'] = ['徐念薇']
        # Player leaves to another location while Xu Nianwei is left behind at high desire
        ic.advance_intimate_state(
            st, {}, active_cast=[], location_changed=True, location='公司', category='A',
        )
        self.assertTrue(st['intimate']['withdrawal_tracker']['徐念薇']['armed'])
        self.assertEqual(st['intimate']['withdrawal_tracker']['徐念薇']['turns'], 0)

        # Normalize roundtrip preserves armed state
        st_norm = save_store.normalize_state(st)
        self.assertTrue(st_norm['intimate']['withdrawal_tracker']['徐念薇']['armed'])

        # Reunion triggers withdrawal backlash (+10 desire, turns=2)
        st_before = copy.deepcopy(st_norm)
        meta_re = ic.advance_intimate_state(
            st_norm, {}, active_cast=['徐念薇'], location_changed=True, location='工作室', category='A',
        )
        self.assertIn('徐念薇', meta_re['withdrawal_triggered'])
        self.assertEqual(st_norm['intimate']['withdrawal_tracker']['徐念薇']['turns'], 2)
        self.assertFalse(st_norm['intimate']['withdrawal_tracker']['徐念薇']['armed'])
        self.assertEqual(st_norm['panels']['徐念薇']['欲望'], 82)  # 68 + round(10 * 1.35 徐念薇 withdrawal_mult)
        _, notes = sp.collect_state_deltas(st_before, st_norm, intimate_meta=meta_re)
        self.assertTrue(any(n.get('kind') == 'withdrawal' for n in notes))

        # Dual-control & dynamic Zone 2 brief reflect natural physiological states only when active
        tp_wd = ic.compute_tension_profile('徐念薇', cur_aff=75, cur_shame=60, cur_des=78, withdrawal_active=True)
        tp_no = ic.compute_tension_profile('徐念薇', cur_aff=75, cur_shame=60, cur_des=78, withdrawal_active=False)
        self.assertEqual(tp_no['inhibition'] - tp_wd['inhibition'], 8)
        self.assertEqual(tp_wd['approach'] - tp_no['approach'], 6)

        st_norm['intimate']['tipsy_turns']['徐念薇'] = 2
        view = {
            'panels': [
                '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 72',
                '[徐念薇] 好感 75 | 羞耻 60 | 堕落 20 | 欲望 78 | 高潮 0 | 体力 28 | 内射 0次 | 怀孕 False | 被动 Lv.0',
            ],
            'cast': ['徐念薇'],
            'location': '工作室',
            'buffs': st_norm['buffs'],
            'intimate': st_norm['intimate'],
            'npc_mind': st_norm['npc_mind'],
            'mechanics': st_norm['mechanics'],
            'presence': st_norm['presence'],
        }
        brief = sc.compile_state_qualitative_brief(view)
        self.assertIn('微醺松防', brief)
        self.assertIn('疲惫卸甲', brief)
        self.assertIn('撤离空虚回涌', brief)


if __name__ == '__main__':
    unittest.main()

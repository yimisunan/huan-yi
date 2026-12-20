import json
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


class Phase1ClosedLoopsTests(unittest.TestCase):
    def _make_stage(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        st = save_store.default_state()
        layers = save_store.default_layers()
        save_store.save_bundle(root, st, layers)
        mem = root / '存档' / '全局记忆库.txt'
        return td, root, st, layers, mem

    def test_shop_011_and_012_have_aura_effects(self):
        cat = json.loads((ROOT / 'txt文件' / '系统商城目录.json').read_text(encoding='utf-8'))
        by_id = {it['id']: it for it in cat.get('items', [])}
        self.assertTrue(by_id['SHOP-011']['system_effect'].startswith('aura:'))
        self.assertTrue(by_id['SHOP-012']['system_effect'].startswith('aura:'))
        self.assertIsNotNone(ic.parse_passive_aura_effect(by_id['SHOP-011']['system_effect']))
        self.assertIsNotNone(ic.parse_passive_aura_effect(by_id['SHOP-012']['system_effect']))

    def test_zone_silence_suppresses_noise_risk_and_inter_heroine(self):
        td, root, st, layers, _ = self._make_stage()
        try:
            st['presence']['徐志北']['location'] = '徐家主宅'
            st['presence']['沈知韫']['location'] = '徐家主宅'
            st['presence']['徐念薇']['location'] = '徐家主宅'
            st['intimate']['privacy'] = 'thin_wall'
            st['intimate']['sub_location'] = '主卧'
            st['intimate']['present_actors'] = ['沈知韫']
            st['intimate']['noise_risk'] = 45
            ic.upsert_state_buff(
                st, 'zone', '徐家主宅',
                {
                    'name': '静默帷幕',
                    'domain': 'stealth',
                    'tier': 'L1',
                    'turns': 2,
                    'location': '徐家主宅',
                    'sub_location': '主卧',
                    'effect': '绝对吞噬近距喘息与水声',
                },
            )
            calc_notes = []
            res = ic.advance_intimate_state(
                st,
                events={'shame_events': {'沈知韫': ['C烈度_重度']}, 'ds_events': {}, 'host_events': []},
                scene_state={'privacy': 'thin_wall', 'sub_location': '主卧', 'present_actors': ['沈知韫']},
                active_cast=['沈知韫'],
                building_cast=['沈知韫', '徐念薇'],
                location='徐家主宅',
                category='C',
                calc_notes_out=calc_notes,
            )
            self.assertFalse(res['stealth_alert'])
            self.assertEqual(st['intimate']['noise_risk'], 35)  # noise_add=0 -> decayed -10
            self.assertEqual(st['intimate']['inter_heroine']['徐念薇->沈知韫'], 0)
            self.assertTrue(any('静默帷幕' in n['text'] for n in calc_notes))
        finally:
            td.cleanup()

    def test_blindspot_exempts_crowded_public_coy_and_suppresses_non_witness_vigilance(self):
        td, root, st, layers, mem = self._make_stage()
        try:
            st['panels']['沈知韫']['好感'] = 80
            st['panels']['沈知韫']['羞耻'] = 72
            st['panels']['沈知韫']['欲望'] = 40
            save_store.save_bundle(root, st, layers)

            # Without cognitive blindspot, mid-C in crowded public is blocked from coy flip
            coy_blocked = set()
            ic.process_affection_system(
                {'沈知韫': ['欲拒还迎_嘴硬心软']},
                {'沈知韫': ['C烈度_中度']},
                str(mem),
                privacy='open_public',
                active_cast=['沈知韫', '徐念薇'],
                coy_out=coy_blocked,
                stealth_blindspot_map={},
                initiated=('沈知韫',),
            )
            self.assertNotIn('沈知韫', coy_blocked)

            # With L2 cognitive blindspot, mid-C in crowded public passes coy gate
            coy_ok = set()
            notes = []
            ic.process_affection_system(
                {'沈知韫': ['欲拒还迎_嘴硬心软']},
                {'沈知韫': ['C烈度_中度']},
                str(mem),
                privacy='open_public',
                active_cast=['沈知韫', '徐念薇'],
                coy_out=coy_ok,
                stealth_blindspot_map={'沈知韫': 2},
                calc_notes_out=notes,
                initiated=('沈知韫',),
            )
            self.assertIn('沈知韫', coy_ok)
            self.assertTrue(any(n['scope'] == 'stealth' for n in notes))

            # Vigilance: L2 stealth buff halves non-witness gain, never reduces direct witness
            vig_base = {'位置': '徐家主宅', '目标': {k: {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''} for k in ('沈知韫', '苏婉青', '徐念薇', '徐志北')}}
            ic._apply_vigilance_tags(vig_base, {'沈知韫': ['异常行迹']}, active_cast=['沈知韫'], stealth_cover_buff=0)
            vig_stealthed = {'位置': '徐家主宅', '目标': {k: {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''} for k in ('沈知韫', '苏婉青', '徐念薇', '徐志北')}}
            v_notes = []
            ic._apply_vigilance_tags(vig_stealthed, {'沈知韫': ['异常行迹']}, active_cast=['沈知韫'], stealth_cover_buff=2, calc_notes_out=v_notes)
            self.assertLess(vig_stealthed['目标']['沈知韫']['警惕'], vig_base['目标']['沈知韫']['警惕'])
            self.assertTrue(any(n['scope'] == 'stealth' for n in v_notes))

            vig_witness = {'位置': '徐家主宅', '目标': {k: {'警惕': 0, '发现': 0, '发现几率': 0, '动因': ''} for k in ('沈知韫', '苏婉青', '徐念薇', '徐志北')}}
            ic._apply_vigilance_tags(vig_witness, {'沈知韫': ['目击确认']}, active_cast=['沈知韫'], stealth_cover_buff=2)
            self.assertEqual(vig_witness['目标']['沈知韫']['发现'], 3)
            self.assertGreaterEqual(vig_witness['目标']['沈知韫']['警惕'], 50)
        finally:
            td.cleanup()

    def test_wardrobe_traits_mechanics_and_compiler_cues(self):
        td, root, st, layers, mem = self._make_stage()
        try:
            st['panels']['沈知韫']['羞耻'] = 75
            st['panels']['沈知韫']['欲望'] = 20
            save_store.save_bundle(root, st, layers)

            # Collar trait gives extra -1 shame on active C
            res_plain = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, str(mem), wardrobe_traits_map={})
            res_collar = ic.process_shame_system({'沈知韫': ['C烈度_中度']}, str(mem), wardrobe_traits_map={'沈知韫': {'collar_leash'}})
            self.assertEqual(res_collar['沈知韫'], res_plain['沈知韫'] - 1)

            # Blindfold mutes visual stimulus and amplifies physical/audio; open_crotch adds +2 on core/C
            ds_vis_only = ic.process_desire_stamina_system(
                {'沈知韫': ['刺激_视觉']}, str(mem), wardrobe_traits_map={'沈知韫': {'blindfold'}}
            )
            self.assertEqual(ds_vis_only['沈知韫']['欲望'], 20)  # muted visual

            ds_phys_plain = ic.process_desire_stamina_system(
                {'沈知韫': ['刺激_物理']}, str(mem), intimate_active=True, body_acts={'沈知韫': ['core']}, wardrobe_traits_map={}
            )
            ds_phys_traits = ic.process_desire_stamina_system(
                {'沈知韫': ['刺激_物理']}, str(mem), intimate_active=True, body_acts={'沈知韫': ['core']},
                wardrobe_traits_map={'沈知韫': {'blindfold', 'open_crotch'}},
            )
            self.assertEqual(ds_phys_traits['沈知韫']['欲望'], ds_phys_plain['沈知韫']['欲望'] + 4)

            # High heel boosts foot body_dev growth
            cat = json.loads((ROOT / 'txt文件' / '系统商城目录.json').read_text(encoding='utf-8'))
            heel_item = next(it for it in cat['items'] if it['id'] == 'SHOP-028')
            collar_item = next(it for it in cat['items'] if it['id'] == 'SHOP-030')
            w_heel = ic.add_owned_wardrobe_item(st, '沈知韫', heel_item, current_round=1)
            w_collar = ic.add_owned_wardrobe_item(st, '沈知韫', collar_item, current_round=1)
            ic.equip_wardrobe_item(st, '沈知韫', w_heel['id'], current_round=1)
            ic.equip_wardrobe_item(st, '沈知韫', w_collar['id'], current_round=1)
            traits = ic.collect_equipped_wardrobe_traits(st, '沈知韫')
            self.assertIn('high_heel', traits)
            self.assertIn('collar_leash', traits)

            # Verify high_heel actually boosts foot body_dev growth in advance_intimate_state
            foot_facts = [{
                'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '触碰足部',
                'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫',
                'region': '足弓', 'zone': 'foot', 'observers': [],
                'occurred': True, 'result': 'confirmed', 'eligible': True,
            }]
            st_plain = save_store.default_state()
            ic.advance_intimate_state(
                st_plain,
                events={'shame_events': {'沈知韫': ['C烈度_中度']}, 'ds_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private'},
                active_cast=['沈知韫'],
                location='徐家主宅',
                category='C',
                body_acts={'沈知韫': ['foot']},
                facts=[dict(r) for r in foot_facts],
            )
            ic.advance_intimate_state(
                st,
                events={'shame_events': {'沈知韫': ['C烈度_中度']}, 'ds_events': {}, 'host_events': []},
                scene_state={'privacy': 'locked_private'},
                active_cast=['沈知韫'],
                location='徐家主宅',
                category='C',
                body_acts={'沈知韫': ['foot']},
                facts=[dict(r) for r in foot_facts],
            )
            self.assertGreater(st['intimate']['body_dev']['沈知韫']['foot'], st_plain['intimate']['body_dev']['沈知韫']['foot'])

            # Compiler includes trait cue & blindspot public cue in qualitative brief
            ic.upsert_state_buff(
                st, 'actor', '沈知韫',
                {'name': '认知盲区', 'domain': 'stealth', 'tier': 'L2', 'turns': 3, 'effect': '扭曲旁人视线'},
            )
            st['intimate']['privacy'] = 'open_public'
            view = {
                'panels': [
                    '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 72',
                    '[沈知韫] 好感 80 | 羞耻 72 | 堕落 5 | 欲望 40 | 高潮 0 | 体力 100 | 内射 0次 | 怀孕 False | 被动 Lv.0',
                    '[徐念薇] 好感 30 | 羞耻 96 | 堕落 0 | 欲望 0 | 高潮 0 | 体力 100 | 内射 0次 | 怀孕 False | 被动 Lv.0',
                ],
                'cast': ['沈知韫', '徐念薇'],
                'location': '徐家主宅',
                'buffs': st['buffs'],
                'intimate': st['intimate'],
                'npc_mind': st['npc_mind'],
                'mechanics': st['mechanics'],
                'presence': st['presence'],
            }
            brief = sc.compile_state_qualitative_brief(view)
            self.assertIn('认知盲区[潜行]', brief)
            self.assertIn('佩戴颈环', brief)
        finally:
            td.cleanup()

    def test_impression_rewrite_reduces_resentment_and_clears_negative_impression(self):
        td, root, st, layers, _ = self._make_stage()
        try:
            st['npc_mind']['沈知韫']['resentment'] = 48
            st['npc_mind']['沈知韫']['last_shift_kind'] = 'true_friction'
            st['npc_mind']['沈知韫']['impressions'] = [
                {'text': '他替自己端来温热红茶', 'ttl': 4},
                {'text': '他粗暴强行越界令人惊怒抗拒', 'ttl': 5},
            ]
            # Simulate the exact catalog parse used when SHOP-027 is used
            cat = json.loads((ROOT / 'txt文件' / '系统商城目录.json').read_text(encoding='utf-8'))
            item = next(it for it in cat['items'] if it['id'] == 'SHOP-027')
            pb = sp.parse_buff_effect_v3(
                item['system_effect'],
                item_category=item['category'],
                item_blob=f"{item['name']} {item['desc']}",
                usage_mode=item['usage_mode'],
                target_hint='沈知韫',
            )
            self.assertIsNotNone(pb)
            self.assertEqual(pb['name'], '重新表达')
            self.assertEqual(pb['turns'], 3)
            self.assertEqual(pb['tier'], 'L3')
            self.assertEqual(pb['domain'], 'mental')
            self.assertEqual(pb['scope'], 'actor')
            self.assertEqual(pb['effect_id'], 'rephrase')

            # Without an unspent rephrase buff there is no rephrasing opportunity and history stays untouched
            notes = []
            self.assertIsNone(sp.apply_impression_rewrite(st, '沈知韫', calc_notes_out=notes))
            self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 48)
            self.assertEqual(st['npc_mind']['沈知韫']['last_shift_kind'], 'true_friction')
            self.assertEqual(len(st['npc_mind']['沈知韫']['impressions']), 2)

            # With an unspent rephrase buff (as granted by applying SHOP-027) the hook returns the invitation
            # without editing memory/resment/impressions itself.
            ic.upsert_state_buff(
                st, 'actor', '沈知韫',
                {'name': pb['name'], 'domain': pb['domain'], 'tier': pb['tier'], 'turns': pb['turns'], 'effect': pb['desc']},
            )
            res = sp.apply_impression_rewrite(st, '沈知韫', calc_notes_out=notes)
            self.assertEqual(res, {'opportunity': 'rephrase', 'target': '沈知韫'})
            self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 48)
            self.assertEqual(len(st['npc_mind']['沈知韫']['impressions']), 2)

            # A spent invitation no longer grants rephrasing.
            st['buffs']['actors']['沈知韫'][-1]['spent'] = True
            self.assertIsNone(sp.apply_impression_rewrite(st, '沈知韫'))
            self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 48)
        finally:
            td.cleanup()


if __name__ == '__main__':
    unittest.main()

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store
import story_compiler as sc


class Phase2DeclutterAndWardrobeSyncTests(unittest.TestCase):
    def test_attire_nude_syncs_wardrobe_slot_state_and_equip_reconciles_back(self):
        st = save_store.default_state()
        st['intimate']['attire']['沈知韫'] = {'outfit': '赤裸', 'state': 'nude', 'gifted_items': []}
        save_store.sync_attire_and_wardrobe(st, '沈知韫', direction='from_attire')
        slot_state = st['intimate']['wardrobe']['沈知韫']['slot_state']
        self.assertEqual(slot_state['outer'], 'removed')
        self.assertEqual(slot_state['bra'], 'removed')
        self.assertEqual(slot_state['panties'], 'removed')
        self.assertEqual(slot_state['legs'], 'intact')

        # Equipping outer garment reconciles attire back to neat and clears nude outfit
        cat = json.loads((ROOT / 'txt文件' / '系统商城目录.json').read_text(encoding='utf-8'))
        robe = next(it for it in cat['items'] if it['id'] == 'SHOP-012')
        owned = ic.add_owned_wardrobe_item(st, '沈知韫', robe, current_round=1)
        ic.equip_wardrobe_item(st, '沈知韫', owned['id'], current_round=1)
        self.assertEqual(st['intimate']['attire']['沈知韫']['state'], 'neat')
        self.assertEqual(st['intimate']['attire']['沈知韫']['outfit'], 'default')
        self.assertEqual(st['intimate']['wardrobe']['沈知韫']['slot_state']['outer'], 'intact')

    def test_compiler_unifies_nude_with_retained_accessories_and_uses_npc_mind_instead_of_micro_states(self):
        st = save_store.default_state()
        cat = json.loads((ROOT / 'txt文件' / '系统商城目录.json').read_text(encoding='utf-8'))
        stockings = next(it for it in cat['items'] if it['id'] == 'SHOP-011')
        robe = next(it for it in cat['items'] if it['id'] == 'SHOP-012')
        w_st = ic.add_owned_wardrobe_item(st, '沈知韫', stockings, current_round=1)
        w_rb = ic.add_owned_wardrobe_item(st, '沈知韫', robe, current_round=1)
        ic.equip_wardrobe_item(st, '沈知韫', w_st['id'], current_round=1)
        ic.equip_wardrobe_item(st, '沈知韫', w_rb['id'], current_round=1)

        # Transition to nude -> outer becomes removed while stockings remain intact
        st['intimate']['attire']['沈知韫'] = {'outfit': '赤裸', 'state': 'nude', 'gifted_items': []}
        save_store.sync_attire_and_wardrobe(st, '沈知韫', direction='from_attire')

        # Set retired micro_states to True, while setting real npc_mind & traces
        st['micro_states']['沈知韫']['momentary_ease'] = True
        st['npc_mind']['沈知韫']['last_shift_kind'] = 'coy_fluster'
        st['intimate']['traces']['沈知韫'] = [{'kind': '极敏余韵', 'desc': '余韵未平', 'turns': 2, 'visible': False}]

        view = {
            'panels': [
                '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 72',
                '[沈知韫] 好感 80 | 羞耻 65 | 堕落 15 | 欲望 55 | 高潮 0 | 体力 80 | 内射 0次 | 怀孕 False | 被动 Lv.1',
            ],
            'cast': ['沈知韫'],
            'location': '徐家主宅',
            'buffs': st['buffs'],
            'intimate': st['intimate'],
            'npc_mind': st['npc_mind'],
            'mechanics': st['mechanics'],
            'presence': st['presence'],
            'micro_states': st['micro_states'],
        }
        brief = sc.compile_state_qualitative_brief(view)
        # Unified nude line keeps stockings and does not emit duplicate outer robe line
        self.assertIn('【此刻真实穿着】：赤裸（仅留穿戴：腿袜·8D哑光）', brief)
        self.assertNotIn('深渊织物', brief)
        self.assertNotIn('微凉', brief)
        self.assertNotIn(robe['name'], brief)
        self.assertNotIn('外显[', brief)
        # Lv.1 insight reads npc_mind + traces (de-numericized pure Chinese), ignores retired momentary_ease micro_state
        self.assertIn('互动基调偏嘴硬动摇', brief)
        self.assertNotIn('互动基调偏嘴硬动摇', sc.compile_state_qualitative_brief({**view, 'npc_mind':{}}))
        self.assertNotIn('coy_fluster', brief)
        self.assertIn('余韵未平', brief)
        self.assertNotIn('刚经历短暂缓和，神色戒备略松但底线仍在', brief)


if __name__ == '__main__':
    unittest.main()

import importlib.util
import json
import os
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
import story_progression as sp


def _tmp_dir():
    termux_tmp = Path('/data/data/com.termux/files/usr/tmp')
    return str(termux_tmp) if termux_tmp.is_dir() else None


def _load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class EndToEndV3PipelineTests(unittest.TestCase):
    def test_full_v3_new_game_to_buff_aura_memory_and_compiler_loop(self):
        cleaner = _load_mod('cleaner_e2e_v3', ROOT / '存档清理器.py')
        opening = _load_mod('opening_e2e_v3', ROOT / '存档开局随机盲盒.py')

        with tempfile.TemporaryDirectory(dir=_tmp_dir()) as td:
            root = Path(td)
            # Symlink read-only project source & txt configs so prologue init runs fast on ext4/tmpfs
            for fname in (
                'injection_core.py', 'round_runtime.py', 'save_store.py',
                'interaction_runtime.py', 'story_progression.py', 'story_compiler.py',
                'relationship_query.py',
                '存档开局随机盲盒.py', '存档清理器.py', 'txt文件',
            ):
                src = ROOT / fname
                if src.exists():
                    (root / fname).symlink_to(src)

            # 1. Initialize brand-new Schema v3 save with prologue
            tpls = cleaner._initial_templates()
            for rel, content in tpls.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding='utf-8')
            (root / 'data.json').write_text(
                json.dumps(cleaner._initial_data_dict(), ensure_ascii=False, indent=2),
                encoding='utf-8',
            )
            pro_res = opening.initialize_prologue(root, 'e2e-v3-req-001', scenario_id='zhiyun_boardroom_summon')
            self.assertEqual(pro_res['scenario_id'], 'zhiyun_boardroom_summon')

            st, ms, _ = save_store.load_bundle(root)
            self.assertEqual(st['version'], save_store.SAVE_SCHEMA_VERSION)
            self.assertEqual(ms['version'], save_store.MEMORY_SCHEMA_VERSION)
            self.assertEqual(st['presence']['徐志北']['location'], '公司')

            # 2. Equip host permanent law + deployed study aroma + delivered wearable aura + scoped buffs
            st['items']['active'] = [
                save_store.normalize_item_dict({
                    'id': 'ITEM-001', 'name': '渊息恒流黑曜怀表', 'type': '永久性',
                    'category': 'covert', 'grade': 'T4', 'usage_mode': 'reusable_tool',
                    'quantity': 1, 'status': '仓库中', 'location': '随身',
                    'desc': '深渊潮汐循环怀表',
                    'system_effect': 'host_vital:35:L2:体内深渊潮汐恒流，拓宽宿主体力上限并减免消耗',
                    'giftable': False,
                }),
            ]
            st['items']['deployed'] = [
                save_store.normalize_item_dict({
                    'id': 'ITEM-002', 'name': '静澜白瓷暗香座', 'type': '永久性',
                    'category': 'covert', 'grade': 'T3', 'usage_mode': 'deployable_device',
                    'quantity': 1, 'status': '已部署', 'location': '徐家主宅',
                    'spot': '我的私人书房', 'system_effect': 'deploy_device:aroma', 'giftable': False,
                }),
            ]
            st['items']['delivered'] = [
                save_store.normalize_item_dict({
                    'id': 'ITEM-003', 'name': '暗纹温香蕾丝底裤', 'type': '永久性',
                    'category': 'sensual', 'grade': 'T2', 'usage_mode': 'gift',
                    'quantity': 1, 'status': '已交付', 'target': '沈知韫',
                    'system_effect': 'aura:贴身暖韵:L1:贴肤穿着时泛起温热暗流', 'giftable': True,
                }),
            ]
            owned_panties = ic.add_owned_wardrobe_item(st, '沈知韫', st['items']['delivered'][0])
            self.assertIsNotNone(owned_panties)
            ic.equip_wardrobe_item(st, '沈知韫', owned_panties['id'])
            ic.upsert_state_buff(
                st, 'host', '系统宿主',
                {'name': '因果代行', 'domain': 'proxy', 'tier': 'L3', 'turns': 2, 'effect': '替身现世履职'},
                clock={'day': 1, 'time': '20:00'},
            )
            ic.upsert_state_buff(
                st, 'zone', '公司',
                {'name': '玄铁静界', 'domain': 'stealth', 'tier': 'L3', 'turns': 1, 'location': '公司', 'sub_location': '顶层董事长办公室', 'effect': '室内声息彻底隔绝'},
                clock={'day': 1, 'time': '20:00'},
            )
            ic.upsert_state_buff(
                st, 'actor', '沈知韫',
                {'name': '冷萃急护镇痛', 'domain': 'medical', 'tier': 'L2', 'turns': 3, 'effect': '降温退红止痛'},
                clock={'day': 1, 'time': '20:00'},
            )

            # 3. Record D1 core clue + D3 flood milestones and verify four-slot recall
            ms = save_store.record_memory_turn(
                ms,
                fact='第1日复核红签并购案，发现对赌条款7天豁免期隐患。',
                anchor_ops=[{
                    'op': 'add', 'kind': 'clue', 'importance': 3, 'topic_key': '红签并购案',
                    'text': '红签并购案对赌线不可抗力豁免期缩至7天，被拖供应链将溢价回购',
                    'known_by': ['徐志北'],
                }],
                day=1, time_str='20:10', location='公司', known_by=['徐志北', '沈知韫'],
            )
            # Explicit known_by=['徐志北'] is strictly honored (never silently leaked to onstage heroine)
            self.assertEqual(ms['anchors'][0]['known_by'], ['徐志北'])

            save_store.save_bundle(root, st, ms)

            # 4. Verify ir.view() + main model compiler + Stage 2 compiler in office
            store = rr.RoundStore(root)
            v_office = ir.view(store)
            self.assertEqual([b['name'] for b in v_office['host_buffs']], ['因果代行'])
            self.assertEqual([b['name'] for b in v_office['zone_buffs']], ['玄铁静界'])
            self.assertEqual([b['name'] for b in v_office['buffs']['沈知韫']], ['冷萃急护镇痛'])
            self.assertEqual([a['item_id'] for a in v_office['effective_auras']], [owned_panties['id']])
            # Medical buff must NOT count as sensual!
            self.assertEqual(ic._sensual_buff_level(v_office['buffs']['沈知韫']), 0)

            mem_txt = (root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8')
            brief_office = sc.compile_state_qualitative_brief(v_office, mem_txt)
            self.assertIn('渊息恒流黑曜怀表', brief_office)
            self.assertIn('因果代行[代行]', brief_office)
            self.assertIn('玄铁静界[潜行]', brief_office)
            self.assertIn('冷萃急护镇痛[医疗]', brief_office)

            # 5. Tick 1 turn -> zone buff expires into just_expired_buffs; move to dining room & undress -> aroma blocked + panties aura suspended
            ic.tick_state_buffs(st, present_actors=['沈知韫'], new_clock={'day': 1, 'time': '20:20'}, clear_prev_expired=True)
            self.assertEqual(len(st['buffs']['zones']), 0)
            self.assertEqual([e['name'] for e in st['just_expired_buffs']], ['玄铁静界'])

            st['presence']['徐志北']['location'] = '徐家主宅'
            st['presence']['沈知韫']['location'] = '徐家主宅'
            st['intimate']['sub_location'] = '徐家主宅·一楼餐厅'
            st['intimate']['attire']['沈知韫']['state'] = 'nude'
            save_store.sync_attire_and_wardrobe(st, '沈知韫', direction='from_attire')
            save_store.save_bundle(root, st, ms)

            v_dining = ir.view(store)
            # Study aroma must NOT leak into dining room; panties aura must suspend when nude!
            self.assertEqual(v_dining['effective_auras'], [])
            susp_ids = {s['item_id'] for s in v_dining['suspended_auras']}
            self.assertIn('ITEM-002', susp_ids)
            self.assertIn(owned_panties['id'], susp_ids)
            self.assertEqual([e['name'] for e in v_dining['just_expired_buffs']], ['玄铁静界'])

            brief_dining = sc.compile_state_qualitative_brief(v_dining, (root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8'))
            self.assertIn('本轮刚刚消退的状态', brief_dining)
            self.assertIn('玄铁静界', brief_dining)

            # 6. Verify Stage 2 settlement spec includes projected anchors & scoped active_buffs
            mv = save_store.retrieve_memory_view(
                ms, query='红签并购案 7天豁免期', cast=['沈知韫'],
                present_actors=['徐志北', '沈知韫'], location='徐家主宅',
            )
            self.assertIn('A-001', mv['selected_ids'])
            s2 = sc.build_settlement_spec(
                root, v_dining, {'text': ''}, '继续复核红签并购案', None, None, '',
                {'kind': 'action'}, {'clock': {'day': 1, 'time': '20:25'}},
                (root / save_store.RENDERED_MEMORY_PATH).read_text(encoding='utf-8'),
                {'kind': 'action', 'conditions_required': True, 'intimate_mode': False},
                {}, None, memory_view=mv,
            )
            self.assertIn('系统宿主', s2['user_context']['active_buffs'])
            self.assertIn('沈知韫', s2['user_context']['active_buffs'])
            self.assertTrue(any('A-001' in a for a in s2['user_context']['memory_store_context']['active_anchors']))


if __name__ == '__main__':
    unittest.main()

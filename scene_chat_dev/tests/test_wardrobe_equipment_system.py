#!/usr/bin/env python3
"""Comprehensive end-to-end tests for the 8-Slot Text-Driven Wardrobe System & AI Wardrobe Forge."""

import copy
import json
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


def _make_base_state():
    st = save_store.default_state()
    st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '居家'}
    st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '在书房处理公务'}
    st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
    st['presence']['徐念薇'] = {'location': '徐家主宅', 'reason': '在画室'}
    st['panels']['沈知韫']['好感'] = 78
    st['panels']['沈知韫']['堕落'] = 28
    st['panels']['沈知韫']['羞耻'] = 72
    st['panels']['沈知韫']['被动'] = 'Lv.2'
    return save_store.normalize_state(st)


def _sample_catalog_item(sid):
    cat = sp.load_shop_catalog(ROOT)
    for it in cat['items']:
        if it['id'] == sid:
            return copy.deepcopy(it)
    raise AssertionError(f'Missing catalog item {sid}')


class WardrobeEquipmentSystemTests(unittest.TestCase):
    def test_01_save_store_schema_and_legacy_migration_idempotent(self):
        st = _make_base_state()
        st['intimate']['attire']['沈知韫']['gifted_items'] = ['触感记忆丝袜（深渊织物）', '黑漆皮红底尖头高跟鞋']
        st['items']['delivered'] = [
            save_store.normalize_item_dict({
                'id': 'ITEM-010',
                'name': '余温贴身真丝睡裙（深渊织物）',
                'target': '沈知韫',
                'status': '已交付',
                'desc': '法式真丝睡裙',
            }),
            save_store.normalize_item_dict({
                'id': 'ITEM-011',
                'name': '单品手冲咖啡豆礼盒',
                'target': '沈知韫',
                'status': '已交付',
                'desc': '埃塞俄比亚浅烘咖啡豆',
            }),
            save_store.normalize_item_dict({
                'id': 'ITEM-017',
                'name': '珍珠丝绒颈链',
                'target': '苏婉青',
                'status': '已交付',
                'desc': '温润淡水珍珠配浅杏丝绒细带，衬得锁骨颈线愈发白腻柔媚。',
            }),
            save_store.normalize_item_dict({
                'id': 'ITEM-018',
                'name': '微颤金丝腕链',
                'target': '沈知韫',
                'status': '已交付',
                'desc': '极简碎金编织的细腕链，贴腕佩戴。',
            }),
        ]
        norm1 = save_store.normalize_state(st)
        wd_shen = norm1['intimate']['wardrobe']['沈知韫']
        names = [x['name'] for x in wd_shen['owned']]
        self.assertIn('触感记忆丝袜（深渊织物）', names)
        self.assertIn('黑漆皮红底尖头高跟鞋', names)
        self.assertIn('余温贴身真丝睡裙（深渊织物）', names)
        self.assertIn('微颤金丝腕链', names)
        # Non-clothing gift must NOT pollute wardrobe
        self.assertNotIn('单品手冲咖啡豆礼盒', names)
        # Verify slot classification
        by_name = {x['name']: x for x in wd_shen['owned']}
        self.assertEqual(by_name['触感记忆丝袜（深渊织物）']['wardrobe']['slot'], 'legs')
        self.assertEqual(by_name['黑漆皮红底尖头高跟鞋']['wardrobe']['slot'], 'feet')
        self.assertEqual(by_name['余温贴身真丝睡裙（深渊织物）']['wardrobe']['slot'], 'outer')
        self.assertEqual(by_name['微颤金丝腕链']['wardrobe']['slot'], 'waist_hand')
        # Verify Su Wanqing's pearl velvet choker/necklace migrates to neck (boldness 1, public_ok)
        wd_su = norm1['intimate']['wardrobe']['苏婉青']
        su_by_name = {x['name']: x for x in wd_su['owned']}
        self.assertIn('珍珠丝绒颈链', su_by_name)
        self.assertEqual(su_by_name['珍珠丝绒颈链']['wardrobe']['slot'], 'neck')
        self.assertEqual(su_by_name['珍珠丝绒颈链']['wardrobe']['boldness'], 1)
        self.assertTrue(su_by_name['珍珠丝绒颈链']['wardrobe']['public_ok'])
        self.assertEqual(save_store.infer_wardrobe_meta('白玉发簪')['slot'], 'head_face')
        self.assertEqual(save_store.infer_wardrobe_meta('银铃脚链')['slot'], 'feet')
        # Second normalization must be strictly idempotent
        norm2 = save_store.normalize_state(norm1)
        self.assertEqual(len(norm2['intimate']['wardrobe']['沈知韫']['owned']), len(wd_shen['owned']))

    def test_02_shop_catalog_wardrobe_coverage_and_13_buff_invariant(self):
        cat = sp.load_shop_catalog(ROOT)
        items = cat['items']
        self.assertGreaterEqual(len(items), 39)
        buff_items = [it for it in items if str(it.get('system_effect') or '').startswith('buff:')]
        self.assertEqual(len(buff_items), 17, 'Must preserve all 13 original + 3 physiology/tonic + 1 T1 micro_tease buff: catalog items')

        by_id = {it['id']: it for it in items}
        self.assertEqual(by_id['SHOP-011']['wardrobe']['slot'], 'legs')
        self.assertEqual(by_id['SHOP-012']['wardrobe']['slot'], 'outer')

        new_ids = [f'SHOP-{i:03d}' for i in range(28, 38)]
        covered_slots = set()
        for sid in new_ids:
            self.assertIn(sid, by_id)
            wd = by_id[sid].get('wardrobe')
            self.assertIsInstance(wd, dict, f'{sid} missing wardrobe metadata')
            covered_slots.add(wd['slot'])
            self.assertEqual(by_id[sid]['usage_mode'], 'gift')
            self.assertTrue(by_id[sid]['giftable'])
        self.assertEqual(covered_slots, set(save_store.WARDROBE_SLOTS))
        self.assertEqual(by_id['SHOP-036']['wardrobe']['occupies'], ['outer', 'bra', 'panties'])
        self.assertIn('hood_muffle', by_id['SHOP-037']['wardrobe']['traits'])

    def test_03_multi_slot_occupies_displacement_preserves_owned(self):
        st = _make_base_state()
        bra = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-031'))
        panties = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-032'))
        bunny = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-036'))

        ic.equip_wardrobe_item(st, '沈知韫', bra['id'])
        ic.equip_wardrobe_item(st, '沈知韫', panties['id'])
        eq = st['intimate']['wardrobe']['沈知韫']['equipped']
        self.assertEqual(eq['bra'], bra['id'])
        self.assertEqual(eq['panties'], panties['id'])

        # Equipping multi-slot bunny suit replaces bra + panties cleanly without losing them from owned
        res = ic.equip_wardrobe_item(st, '沈知韫', bunny['id'])
        self.assertEqual(eq['outer'], bunny['id'])
        self.assertEqual(eq['bra'], bunny['id'])
        self.assertEqual(eq['panties'], bunny['id'])
        self.assertIn(bra['name'], res['replaced'])
        self.assertIn(panties['name'], res['replaced'])
        self.assertEqual(len(st['intimate']['wardrobe']['沈知韫']['owned']), 3)

        # Equipping standalone bra clears all 3 slots held by bunny suit cleanly
        res2 = ic.equip_wardrobe_item(st, '沈知韫', bra['id'])
        self.assertEqual(eq['bra'], bra['id'])
        self.assertEqual(eq['outer'], '')
        self.assertEqual(eq['panties'], '')
        self.assertIn(bunny['name'], res2['replaced'])

    def test_04_dual_track_wear_gate_matrix(self):
        st = _make_base_state()
        heels = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-028'))  # boldness 1
        bunny = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-036'))  # boldness 3 outer
        hood = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-037'))   # boldness 4

        # Boldness 1 -> always direct_allowed & willing
        g1 = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', heels, privacy='open_public')
        self.assertTrue(g1['direct_allowed'])
        self.assertEqual(g1['story_stance'], 'willing')

        # Boldness 3 outer in open_public, never worn -> direct blocked & story refuse
        g3_pub = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', bunny, privacy='open_public')
        self.assertFalse(g3_pub['direct_allowed'])
        self.assertEqual(g3_pub['story_stance'], 'refuse')

        # History alone does not grant permission for another private fitting.
        bunny['worn_count'] = 1
        g3_priv = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', bunny, privacy='private_locked')
        self.assertFalse(g3_priv['direct_allowed'])
        self.assertTrue(ic.evaluate_wardrobe_wear_gate(st, '沈知韫', bunny, privacy='private_locked', explicit_arrangement=True)['direct_allowed'])

        # Boldness 4 with low passive -> direct blocked & refuse
        g4_low = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='private_locked')
        self.assertFalse(g4_low['direct_allowed'])
        self.assertEqual(g4_low['story_stance'], 'refuse')

        # Passive Lv.4 深渊支配 alone MUST NOT bypass first-wear (worn_count==0) for boldness 4!
        st['panels']['沈知韫']['被动'] = 'Lv.4'
        g4_lv4_first = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='private_locked')
        self.assertFalse(g4_lv4_first['direct_allowed'])
        self.assertEqual(g4_lv4_first['story_stance'], 'refuse')

        # With high depravity (>=55) + first wear still requires story enactment (not direct equip), story_stance flustered_comply
        st['panels']['沈知韫']['堕落'] = 60
        g4_dep_first = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='private_locked')
        self.assertFalse(g4_dep_first['direct_allowed'])
        self.assertEqual(g4_dep_first['story_stance'], 'flustered_comply')

        # Prior wear changes stance, but a shortcut requires an explicit private arrangement.
        hood['worn_count'] = 1
        g4_worn_priv = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='private_locked')
        self.assertFalse(g4_worn_priv['direct_allowed'])
        self.assertTrue(ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='private_locked', explicit_arrangement=True)['direct_allowed'])
        self.assertEqual(g4_worn_priv['story_stance'], 'willing')
        g4_worn_pub = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='open_public')
        self.assertFalse(g4_worn_pub['direct_allowed'])
        self.assertEqual(g4_worn_pub['story_stance'], 'refuse')

        # A rewear arrangement cannot substitute for a first try-on.
        hood['worn_count'] = 0
        g4_arr_priv = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='private_locked', explicit_arrangement=True)
        self.assertFalse(g4_arr_priv['direct_allowed'])
        g4_arr_pub = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', hood, privacy='open_public', explicit_arrangement=True)
        self.assertFalse(g4_arr_pub['direct_allowed'])

    def test_05_aura_single_slot_suspension_keeps_stockings_active_when_nude(self):
        st = _make_base_state()
        bra = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-031'))       # aura L1 (bra)
        stockings = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-033'))  # aura L1 (legs)
        ic.equip_wardrobe_item(st, '沈知韫', bra['id'])
        ic.equip_wardrobe_item(st, '沈知韫', stockings['id'])

        # Advance intimate state with attire_updates='nude': bra becomes removed, legs stays intact!
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_亲密接触']}, 'ds_events': {}, 'host_events': []},
            scene_state={'attire_updates': {'沈知韫': {'state': 'nude'}}, 'privacy': 'private_locked', 'intimate_active': True},
            active_cast=['沈知韫'],
            prose_text='她外衣与贴身内衣俱已褪去，腿上却仍留着那双10D暗纹蕾丝吊带黑丝。',
        )
        slot_st = st['intimate']['wardrobe']['沈知韫']['slot_state']
        self.assertEqual(slot_st['bra'], 'removed')
        self.assertEqual(slot_st['legs'], 'intact')

        detail = ic.collect_passive_aura_detail(st, active_cast=['沈知韫'], location='徐家主宅')
        eff_names = [x['name'] for x in detail['items']]
        susp_names = [x['name'] for x in detail['suspended']]
        self.assertIn(stockings['name'], eff_names)
        self.assertIn(bra['name'], susp_names)
        self.assertEqual(detail['levels'].get('沈知韫'), 1)

    def test_06_cross_location_guardrail_and_bracket_override(self):
        st = _make_base_state()
        bunny = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-036'))    # boldness 3 outer, not public_ok
        panties = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-032'))  # boldness 3 under, concealable
        stockings = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-033'))
        ic.equip_wardrobe_item(st, '沈知韫', bunny['id'])
        ic.equip_wardrobe_item(st, '沈知韫', stockings['id'])

        notes = []
        ic.advance_intimate_state(
            st, {}, location_changed=True, active_cast=['沈知韫'],
            player_input='我们去公司开会吧', location='沈氏集团', calc_notes_out=notes,
        )
        eq = st['intimate']['wardrobe']['沈知韫']['equipped']
        self.assertEqual(eq['outer'], '', 'Public-unsafe boldness>=3 outer wear must auto-unequip on location change')
        self.assertEqual(eq['legs'], stockings['id'], 'Concealable inner stockings must be preserved')
        self.assertTrue(any('收起换回常服' in n.get('text', '') for n in notes))

        # Now test concealable boldness-3 open-crotch panties preserved on location change
        ic.equip_wardrobe_item(st, '沈知韫', panties['id'])
        ic.advance_intimate_state(
            st, {}, location_changed=True, active_cast=['沈知韫'],
            player_input='回主宅客厅吧', location='徐家主宅',
        )
        self.assertEqual(eq['panties'], panties['id'], 'Concealable under-layer panties must stay equipped')

        # Now test explicit bracket keep-wearing override preserves bunny suit!
        ic.equip_wardrobe_item(st, '沈知韫', bunny['id'])
        ic.advance_intimate_state(
            st, {}, location_changed=True, active_cast=['沈知韫'],
            player_input='（不许脱，就这样穿着出门上车）', location='沈氏集团',
        )
        self.assertEqual(eq['outer'], bunny['id'], 'Host sovereignty override must preserve outer wear')

    def test_07_wardrobe_forge_validator_accepts_valid_and_blocks_cheats(self):
        cat = sp.load_shop_catalog(ROOT)
        all_by_id = {
            it['id']: {**it, 'base_price': it['price'], 'effective_price': it['price'], 'unlocked': True, 'sold_out': False}
            for it in cat['items']
        }
        um = {'host_biz': 30, 'max_depravity': 35, 'host_charm': 82, 'heroine_affs': {'沈知韫': 80, '苏婉青': 75, '徐念薇': 70}}
        valid_json = json.dumps({
            'scene_diagnosis': '暗金真丝旗袍与沈知韫清冷气场极度反差',
            'existing_recommendations': [{'item_id': 'SHOP-033', 'reason': '可搭配暗纹吊带黑丝叠加视觉反差'}],
            'custom_items': [{
                'name': '墨金暗纹高开叉真丝旗袍',
                'shelf': 'abyss',
                'category': 'sensual',
                'usage_mode': 'gift',
                'giftable': True,
                'grade': 'T2',
                'price': 36,
                'pack_qty': 1,
                'desc': '贴身剪裁的墨金真丝高开叉旗袍，盘扣紧锁纤颈却在大腿外侧开叉直逼腰际，步履微移间春光隐现。',
                'system_effect': 'aura:旗袍余韵:L1:贴身真丝勾勒曲线，落座与靠近时端庄防线悄然松动',
                'preferred_by': ['沈知韫'],
                'tactical_tip': '赠予沈知韫并在书房请她换穿，制造极致的端庄禁欲反差。',
                'wardrobe': {
                    'slot': 'outer',
                    'occupies': ['outer'],
                    'layer': 'outer',
                    'boldness': 2,
                    'concealable': False,
                    'linked_zone': 'chest',
                    'traits': ['tight_fit', 'sheer'],
                    'sensory_tags': ['墨金真丝滑凉', '盘扣紧锁纤颈', '高开叉显腿线'],
                    'public_ok': False,
                    'wear_prompt_hint': '墨金高开叉旗袍紧裹曲线，每走一步裙摆微晃露出白皙腿侧',
                },
            }],
        }, ensure_ascii=False)
        res = sp._validate_custom_shop_forge_output(
            valid_json,
            max_grade='T3',
            preferred_shelf='auto',
            all_catalog_by_id=all_by_id,
            existing_names_set=set(),
            um=um,
            charm_disc=1.0,
            item_kind='wardrobe',
        )
        self.assertEqual(len(res['items']), 1)
        it = res['items'][0]
        self.assertEqual(it['usage_mode'], 'gift')
        self.assertTrue(it['giftable'])
        self.assertEqual(it['wardrobe']['slot'], 'outer')
        self.assertEqual(it['wardrobe']['traits'], ['tight_fit', 'sheer'])

        # Reject buff: on wardrobe forge
        bad_buff_json = json.dumps({
            'scene_diagnosis': '测试',
            'existing_recommendations': [],
            'custom_items': [{
                'name': '作弊蕾丝袜',
                'shelf': 'abyss',
                'category': 'sensual',
                'usage_mode': 'gift',
                'giftable': True,
                'grade': 'T2',
                'price': 30,
                'desc': '一双普通却附带非法短期Buff效果的黑色蕾丝长筒袜，企图绕过衣物规范。',
                'system_effect': 'buff:外挂催情:3:L2:sensual:actor:非法附带buff',
                'wardrobe': {'slot': 'legs', 'occupies': ['legs'], 'layer': 'under', 'boldness': 2},
            }],
        }, ensure_ascii=False)
        with self.assertRaises(rr.RoundError):
            sp._validate_custom_shop_forge_output(
                bad_buff_json,
                max_grade='T3',
                preferred_shelf='auto',
                all_catalog_by_id=all_by_id,
                existing_names_set=set(),
                um=um,
                charm_disc=1.0,
                item_kind='wardrobe',
            )

    def test_08_direct_endpoints_and_move_to_keepsake_2pc(self):
        import story_service as ss
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            # Copy required txt files minimally by pointing service to real ROOT? No—build isolated workspace!
            st = _make_base_state()
            heels = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-028'))
            panties = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-032'))
            st['intimate']['privacy'] = 'private_locked'
            st['intimate']['wetness']['沈知韫'] = 65
            st['panels']['沈知韫']['被动'] = 'Lv.4'
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            (troot / 'injection_core.py').write_bytes((ROOT / 'injection_core.py').read_bytes())
            (troot / 'save_store.py').write_bytes((ROOT / 'save_store.py').read_bytes())
            (troot / 'data.json').write_text(json.dumps({
                'CURRENT_ROUND': 1, 'SCENE_TITLE': '徐家主宅', 'STORY_NODES': [], 'OPTIONS': [],
            }, ensure_ascii=False), encoding='utf-8')
            (troot / 'txt文件').mkdir(exist_ok=True)
            for fn in ('互动运行配置.json', '系统商城目录.json', '事件注册表.json', '商业情报目录.json', '世界变故库.json', '场景交流规范.md'):
                src_f = ROOT / 'txt文件' / fn
                if src_f.exists():
                    (troot / 'txt文件' / fn).write_bytes(src_f.read_bytes())

            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()
            rev0 = rr._revision(svc.store._files())
            # First-wear boldness=3 panties MUST be rejected by direct equip even with Lv.4
            with self.assertRaises(rr.RoundError):
                svc.wardrobe_equip({
                    'request_id': 'req-wd-0-blocked',
                    'base_revision': rev0,
                    'save_epoch': epoch,
                    'heroine': '沈知韫',
                    'item_id': panties['id'],
                })
            # Genuine prior wear, a verified private room and an explicit arrangement.
            st_pre_eq, ly_pre_eq, _ = save_store.load_bundle(troot)
            for wi in st_pre_eq['intimate']['wardrobe']['沈知韫']['owned']:
                if wi['id'] == panties['id']:
                    wi['worn_count'] = 1
                    wi['followup'] = {'arrangement':{'quote':'下次独处我再穿这件', 'context':'private',
                        'known_by':['徐志北','沈知韫'], 'explicit_rewear':True}}
            st_pre_eq['intimate'].update(privacy='locked_private',room_confirmed=True,present_actors=['沈知韫'])
            save_store.save_bundle(troot, st_pre_eq, ly_pre_eq)
            epoch = svc._save_epoch()
            rev0 = rr._revision(svc.store._files())
            r1 = svc.wardrobe_equip({
                'request_id': 'req-wd-1',
                'base_revision': rev0,
                'save_epoch': epoch,
                'heroine': '沈知韫',
                'item_id': panties['id'],
            })
            self.assertEqual(r1['status'], 'committed')
            st_after_eq, _, _ = save_store.load_bundle(troot)
            self.assertEqual(st_after_eq['intimate']['wardrobe']['沈知韫']['equipped']['panties'], panties['id'])
            self.assertEqual(st_after_eq['intimate']['just_equipped_wardrobe'][-1]['name'], panties['name'])

            # Move worn panties to keepsakes
            rev1 = rr._revision(svc.store._files())
            r2 = svc.wardrobe_to_keepsake({
                'request_id': 'req-wd-2',
                'base_revision': rev1,
                'save_epoch': epoch,
                'heroine': '沈知韫',
                'item_id': panties['id'],
            })
            self.assertEqual(r2['status'], 'committed')
            self.assertEqual(r2['receipt']['condition'], 'stained_damp')
            st_after_ks, _, _ = save_store.load_bundle(troot)
            self.assertEqual(st_after_ks['intimate']['wardrobe']['沈知韫']['equipped']['panties'], '')
            ks_list = st_after_ks['intimate']['keepsakes']
            self.assertTrue(any(k['name'] == panties['name'] and k['method'] == 'taken_intimate' for k in ks_list))

            # Equip heels & unequip heels
            rev2 = rr._revision(svc.store._files())
            r3 = svc.wardrobe_equip({
                'request_id': 'req-wd-3',
                'base_revision': rev2,
                'save_epoch': epoch,
                'heroine': '沈知韫',
                'item_id': heels['id'],
            })
            self.assertEqual(r3['status'], 'committed')
            rev3 = rr._revision(svc.store._files())
            r4 = svc.wardrobe_unequip({
                'request_id': 'req-wd-4',
                'base_revision': rev3,
                'save_epoch': epoch,
                'heroine': '沈知韫',
                'slot': 'feet',
            })
            self.assertEqual(r4['status'], 'committed')
            st_final, _, _ = save_store.load_bundle(troot)
            self.assertEqual(st_final['intimate']['wardrobe']['沈知韫']['equipped']['feet'], '')

    def test_09_zone2_hooks_and_zone0_zone1_kv_cache_invariance_and_stage2_budget(self):
        st_empty = _make_base_state()
        st_empty['intimate']['body_dev']['沈知韫']['foot'] = 55  # Lv.2 熟稔敏感
        st_equipped = copy.deepcopy(st_empty)
        panties = ic.add_owned_wardrobe_item(st_equipped, '沈知韫', _sample_catalog_item('SHOP-032'))
        stockings = ic.add_owned_wardrobe_item(st_equipped, '沈知韫', _sample_catalog_item('SHOP-033'))
        hood = ic.add_owned_wardrobe_item(st_equipped, '沈知韫', _sample_catalog_item('SHOP-037'))
        ic.equip_wardrobe_item(st_equipped, '沈知韫', panties['id'])
        ic.equip_wardrobe_item(st_equipped, '沈知韫', stockings['id'])
        ic.equip_wardrobe_item(st_equipped, '沈知韫', hood['id'])

        def _to_view(st_obj):
            return {
                'location': '徐家主宅',
                'cast': ['沈知韫'],
                'presence': st_obj['presence'],
                'panels': [
                    '[系统宿主] 积分 100 | 经验值 80 | 体力 90 | 魅力 82 | 商业嗅觉 30',
                    '[沈知韫] 好感 78 | 堕落 28 | 欲望 35 | 羞耻 72 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 未怀孕 | 被动 Lv.2',
                ],
                'intimate': st_obj['intimate'],
                'buffs': {},
                'host_buffs': [],
                'zone_buffs': [],
                'just_expired_buffs': [],
                'items': [],
                'deployed_items': [],
                'delivered_items': [],
                'progression': {'runtime': {'clock': {'day': 2, 'time': '20:30'}, 'memory_round': 3}},
            }

        v_empty = _to_view(st_empty)
        v_eq = _to_view(st_equipped)

        # 1. Zone 0 and Zone 1 MUST be byte-identical!
        z0_a = sc.build_zone0_global(ROOT)
        z0_b = sc.build_zone0_global(ROOT)
        self.assertEqual(z0_a, z0_b)
        z1_empty = sc.build_zone1_scene(ROOT, v_empty, '')
        z1_eq = sc.build_zone1_scene(ROOT, v_eq, '')
        self.assertEqual(z1_empty, z1_eq, 'Zone 1 KV cache prefix must be invariant to equipped wardrobe')

        # 2. Stage 2 static budget must remain strictly < 12,000 chars!
        proj = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': []}
        s2_spec = sc.build_settlement_spec(
            ROOT, v_eq, proj, '我轻声和沈知韫说话', None, None, {},
            {'kind': 'action'}, {'clock': {'day': 2, 'time': '20:30'}, 'memory_round': 3},
            '', sp.resolution_policy('action', None, intimate_mode=False),
            {}, {},
        )
        s2_prompt = s2_spec['system_prompt']
        self.assertLess(len(s2_prompt), 12000, f'Stage 2 system_prompt exceeded 12K budget: {len(s2_prompt)}')

        # 3. Zone 2 qualitative brief emits real attire override only when equipped
        brief_empty = sc.compile_state_qualitative_brief(v_empty, '')
        brief_eq = sc.compile_state_qualitative_brief(v_eq, '')
        self.assertNotIn('此刻真实穿着', brief_empty)
        self.assertIn('此刻真实穿着', brief_eq)
        self.assertIn('10D暗纹蕾丝吊带黑丝', brief_eq)
        self.assertIn('哑光软皮呼吸孔支配头套', brief_eq)

        # 4. Zone 2 build_user_delta emits all 4 wardrobe hooks + sensitivity synergy
        delta_raw = sc.build_user_delta(
            ROOT, v_eq, proj, [], [],
            '我伸手握住沈知韫穿着丝袜的脚踝轻轻摩挲',
            None, {}, {'kind': 'action'}, '', None, '',
        )
        delta = json.loads(delta_raw) if isinstance(delta_raw, str) else delta_raw
        self.assertIn('wardrobe_just_equipped', delta)
        self.assertIn('wardrobe_concealed_tension', delta)
        self.assertIn('wardrobe_special_traits', delta)
        self.assertIn('发声受阻', delta['wardrobe_special_traits'])
        self.assertIn('眼罩遮挡视线，不能看见', delta['wardrobe_special_traits'])
        self.assertIn('衣物开口，保持穿着位置连续', delta['wardrobe_special_traits'])
        self.assertIn('未接牵引，不限制活动范围', delta['wardrobe_special_traits'])
        self.assertNotIn(panties['name'], delta['wardrobe_concealed_tension'])
        self.assertIn('隔衣联动', delta.get('body_sensitivity_trigger', ''))

    def test_10_equip_wardrobe_operation_context_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            st = _make_base_state()
            stockings = ic.add_owned_wardrobe_item(st, '沈知韫', _sample_catalog_item('SHOP-033'))
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            files = {
                rr.FILES[0]: (troot / rr.FILES[0]).read_bytes(),
                rr.FILES[1]: (troot / rr.FILES[1]).read_bytes(),
                '存档/save_state.json': (troot / '存档/save_state.json').read_bytes(),
                '存档/memory_store.json': (troot / '存档/memory_store.json').read_bytes(),
            }
            op = {'code': 'equip_wardrobe', 'recipient': '沈知韫', 'item_id': stockings['id']}
            ctx = ir._describe_operation_context(op, {'cast': ['沈知韫']}, st, '')
            self.assertEqual(ctx['kind'], 'equip_wardrobe')
            self.assertEqual(ctx['recipient'], '沈知韫')
            self.assertIn(stockings['name'], ctx['instruction'])
            self.assertIn('story_stance', ctx)

    def test_11_frontend_js_wardrobe_contract_and_dom_integrity(self):
        import re
        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        html = (ROOT / 'main_template.html').read_text(encoding='utf-8')
        self.assertNotIn('closeHub(', js, 'Nonexistent closeHub() call would throw ReferenceError')
        self.assertIn('wardrobeBusy,', js)
        self.assertIn('wardrobeSlot: wardrobeSelectedSlot', js)
        self.assertIn('shopForgeKind: shopForgeState.itemKind', js)
        self.assertIn('if (item.wardrobe && item.wardrobe.slot)', js)
        html_ids = set(re.findall(r'id="([^"]+)"', html))
        dyn_ids = set(re.findall(r'\.id\s*=\s*[\'"]([^\'"]+)[\'"]', js))
        used_ids = set(re.findall(r'\$\([\'"]([^\'"]+)[\'"]\)', js))
        self.assertEqual(sorted(used_ids - (html_ids | dyn_ids)), [])


if __name__ == '__main__':
    unittest.main()

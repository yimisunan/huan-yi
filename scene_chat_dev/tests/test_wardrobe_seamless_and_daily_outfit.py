import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic  # noqa: E402
import interaction_runtime as ir  # noqa: E402
import round_runtime as rr  # noqa: E402
import save_store  # noqa: E402
import story_compiler as sc  # noqa: E402
import story_progression as sp  # noqa: E402
import story_service as ss  # noqa: E402
from scene_chat_dev.tests._workspace_helpers import make_isolated_workspace  # noqa: E402


class WardrobeSeamlessAndDailyOutfitTests(unittest.TestCase):
    def test_01_transfer_item_wear_after_one_step_and_graceful_defer(self):
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['presence']['徐志北'] = {'location': '市中心顶层公寓', 'reason': '拜访'}
            st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
            st['panels']['苏婉青']['好感'] = 75
            st['panels']['苏婉青']['羞耻'] = 78
            st['panels']['苏婉青']['堕落'] = 10
            st['intimate']['privacy'] = 'open_public'
            st['items']['active'] = [
                save_store.normalize_item_dict({
                    'id': 'ITEM-050',
                    'name': '珍珠丝绒颈链',
                    'desc': '温润淡水珍珠配浅杏丝绒细带',
                    'giftable': True,
                    'status': '仓库中',
                    'quantity': 1,
                    'usage_mode': 'gift',
                }),
                save_store.normalize_item_dict({
                    'id': 'ITEM-051',
                    'name': '蕾丝情趣开档底裤',
                    'desc': '极薄蕾丝镂空开档底裤',
                    'giftable': True,
                    'status': '仓库中',
                    'quantity': 1,
                    'usage_mode': 'gift',
                    'wardrobe': {
                        'slot': 'panties', 'layer': 'under', 'boldness': 3,
                        'public_ok': False, 'concealable': True, 'traits': ['open_crotch'],
                    },
                }),
            ]
            save_store.save_bundle(ws, st, ly)
            engine = rr._engine(ws, ws)
            files_map = {
                rr.FILES[0]: (ws / rr.FILES[0]).read_bytes(),
                rr.FILES[1]: (ws / rr.FILES[1]).read_bytes(),
                '存档/save_state.json': (ws / '存档/save_state.json').read_bytes(),
            }
            # 0) ir.operation() accepts wear_after both standalone AND inside batch_item_actions
            v_single = ir.operation(
                ws, files_map,
                {'code': 'transfer_item', 'item_id': 'ITEM-050', 'recipient': '苏婉青', 'quantity': 1, 'wear_after': True},
                explicit=True,
            )
            self.assertTrue(v_single.get('wear_after'))
            v_batch = ir.operation(
                ws, files_map,
                {
                    'code': 'batch_item_actions',
                    'actions': [
                        {'code': 'transfer_item', 'item_id': 'ITEM-050', 'recipient': '苏婉青', 'quantity': 1, 'wear_after': True},
                        {'code': 'transfer_item', 'item_id': 'ITEM-051', 'recipient': '苏婉青', 'quantity': 1, 'wear_after': True},
                    ],
                },
                explicit=True,
            )
            self.assertEqual(len(v_batch['actions']), 2)
            self.assertTrue(all(a.get('wear_after') for a in v_batch['actions']))

            # 1) boldness=1 accessory with wear_after=True equips immediately in 1 step!
            res_ok = engine.apply_interaction_operation(
                {'code': 'transfer_item', 'item_id': 'ITEM-050', 'recipient': '苏婉青', 'quantity': 1, 'wear_after': True},
                clock_str='第1天 10:00',
            )
            self.assertTrue(res_ok['wardrobe_added'])
            self.assertTrue(res_ok['wardrobe_equipped'])
            self.assertEqual(res_ok['wardrobe_slot'], 'neck')
            st1, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st1['intimate']['wardrobe']['苏婉青']['equipped']['neck'], res_ok['wardrobe_item_id'])
            self.assertTrue(any(x['name'] == '珍珠丝绒颈链' for x in st1['intimate']['just_equipped_wardrobe']))

            # 2) boldness=3 lingerie in open_public with high shame gracefully defers (no exception, kept in owned)
            res_def = engine.apply_interaction_operation(
                {'code': 'transfer_item', 'item_id': 'ITEM-051', 'recipient': '苏婉青', 'quantity': 1, 'wear_after': True},
                clock_str='第1天 10:05',
            )
            self.assertTrue(res_def['wardrobe_added'])
            self.assertFalse(res_def['wardrobe_equipped'])
            self.assertTrue(bool(res_def['wardrobe_wear_deferred']))
            st2, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st2['intimate']['wardrobe']['苏婉青']['equipped']['panties'], '')
            self.assertTrue(any(x['name'] == '蕾丝情趣开档底裤' for x in st2['intimate']['wardrobe']['苏婉青']['owned']))
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_02_wardrobe_intent_natural_language_and_guards(self):
        st = save_store.default_state()
        ic.add_owned_wardrobe_item(st, '苏婉青', {
            'id': 'ITEM-017', 'name': '珍珠丝绒颈链', 'desc': '温润淡水珍珠配浅杏丝绒细带',
        })
        st['items']['active'].append(save_store.normalize_item_dict({
            'id': 'ITEM-060', 'name': '15D素面哑光黑丝连裤袜', 'desc': '细腻柔雾黑丝', 'giftable': True, 'status': '仓库中', 'quantity': 1,
        }))

        # 1) Owned item auto-attaches equip_wardrobe
        hit1 = ir.wardrobe_intent(ROOT, st, '我伸手把珍珠丝绒颈链轻轻帮苏婉青戴上', cast_here=['苏婉青'])
        self.assertIsNotNone(hit1)
        self.assertEqual(hit1['operation']['code'], 'equip_wardrobe')
        self.assertEqual(hit1['operation']['recipient'], '苏婉青')
        self.assertEqual(hit1['operation']['item_id'], 'WD-ITEM-017')

        # 2) Active wearable gift auto-attaches transfer_item(wear_after=True)
        hit2 = ir.wardrobe_intent(ROOT, st, '把15D素面哑光黑丝连裤袜递给沈知韫请她换上试试', cast_here=['沈知韫'])
        self.assertIsNotNone(hit2)
        self.assertEqual(hit2['operation']['code'], 'transfer_item')
        self.assertEqual(hit2['operation']['item_id'], 'ITEM-060')
        self.assertTrue(hit2['operation']['wear_after'])

        # 3) Negation guard blocks false triggers
        self.assertIsNone(ir.wardrobe_intent(ROOT, st, '先别戴珍珠丝绒颈链，等晚上再说', cast_here=['苏婉青']))
        self.assertIsNone(ir.wardrobe_intent(ROOT, st, '帮苏婉青把珍珠丝绒颈链摘下来放桌上', cast_here=['苏婉青']))

        # 4) Multi-heroine ambiguity guard requires naming target
        self.assertIsNone(ir.wardrobe_intent(ROOT, st, '把珍珠丝绒颈链戴上看看', cast_here=['沈知韫', '苏婉青']))
        hit_named = ir.wardrobe_intent(ROOT, st, '把珍珠丝绒颈链帮嫂子戴上看看', cast_here=['沈知韫', '苏婉青'])
        self.assertIsNotNone(hit_named)
        self.assertEqual(hit_named['operation']['recipient'], '苏婉青')

    def test_03_daily_outfit_rotation_slot_merge_and_anti_checklist(self):
        st = save_store.default_state()
        st['presence']['沈知韫'] = {'location': '公司', 'reason': '处理公务'}
        st['presence']['徐志北'] = {'location': '公司', 'reason': '同行'}

        # Day 1 -> Day 2 -> Day 3 rotation never repeats consecutive days
        r1 = ic.roll_daily_outfits_and_gifted_wear(st, root=ROOT, day=1, rotation_enabled=True, auto_gift_wear_enabled=False)
        r2 = ic.roll_daily_outfits_and_gifted_wear(st, root=ROOT, day=2, rotation_enabled=True, auto_gift_wear_enabled=False)
        r3 = ic.roll_daily_outfits_and_gifted_wear(st, root=ROOT, day=3, rotation_enabled=True, auto_gift_wear_enabled=False)
        self.assertNotEqual(r1['沈知韫']['outer_id'], r2['沈知韫']['outer_id'])
        self.assertNotEqual(r2['沈知韫']['outer_id'], r3['沈知韫']['outer_id'])

        # Slot-level merge: equipping custom legs replaces base legs (no double stockings!)
        st['intimate']['daily_outfit']['沈知韫']['outer_id'] = 'sz_outer_03'
        st['intimate']['daily_outfit']['沈知韫']['announced_key'] = ''
        w_stock = ic.add_owned_wardrobe_item(st, '沈知韫', {
            'id': 'ITEM-006', 'name': '15D素面哑光黑丝连裤袜',
            'wardrobe': {'slot': 'legs', 'layer': 'under', 'boldness': 1, 'public_ok': True, 'sensory_tags': ['15D柔雾']},
        })
        ic.equip_wardrobe_item(st, '沈知韫', w_stock['id'], record_just_equipped=False)
        merged = save_store.resolve_heroine_active_outfit(
            st, '沈知韫', root=ROOT, location='公司', clock={'day': 3, 'time': '10:30'}, daily_rotation_enabled=True,
        )
        self.assertIn('墨黑双排扣掐腰西装', merged['summary_line'])
        self.assertIn('15D素面哑光黑丝连裤袜', merged['summary_line'])
        self.assertNotIn('透肤超薄黑丝', merged['summary_line'], 'Base legs must be cleanly replaced by custom legs')
        self.assertTrue(merged['is_first_sight'])

        # Anti-checklist: build_user_delta emits daily_outfit_first_sight on first sight, silent on second beat
        view_st = {
            'panels': ['[系统宿主] 积分 100 | 经验值 50 | 体力 80 | 魅力 80 | 商业嗅觉 60',
                       '[沈知韫] 好感 80 | 羞耻 45 | 堕落 40 | 欲望 30 | 高潮 0 | 体力 80 | 内射 0次 | 怀孕 False | 被动 Lv.2'],
            'cast': ['沈知韫'], 'location': '公司', 'intimate': st['intimate'],
            'presence': st['presence'], 'buffs': st['buffs'], 'mechanics': st['mechanics'],
            'npc_mind': st['npc_mind'], 'micro_states': st['micro_states'],
        }
        proj = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': []}
        d1 = json.loads(sc.build_user_delta(ROOT, view_st, proj, [], [], '聊聊并购案', None, {}, {'kind': 'action'}, '', {'clock': {'day': 3, 'time': '10:30'}}, ''))
        self.assertIn('daily_outfit_first_sight', d1)
        self.assertIn('严禁开场逐件列清单', d1['daily_outfit_first_sight'])

        # Mark announced -> 2nd beat emits ZERO daily_outfit_first_sight!
        st['intimate']['daily_outfit']['沈知韫']['announced_key'] = merged['announced_key']
        d2 = json.loads(sc.build_user_delta(ROOT, view_st, proj, [], [], '继续看报表', None, {}, {'kind': 'action'}, '', {'clock': {'day': 3, 'time': '10:40'}}, ''))
        self.assertNotIn('daily_outfit_first_sight', d2)

        # Turning daily_rotation_enabled=False falls back strictly to classic #1 outfit
        classic = save_store.resolve_heroine_active_outfit(
            st, '沈知韫', root=ROOT, location='公司', clock={'day': 3, 'time': '10:30'}, daily_rotation_enabled=False,
        )
        self.assertEqual(classic['base_set']['id'], 'sz_outer_01')

    def test_04_cycle_daily_outfit_pin_and_prefs_endpoints(self):
        ws = make_isolated_workspace()
        try:
            svc = ss.StoryService(ws)
            svc.start()
            st, ly, _ = save_store.load_bundle(ws)
            w_neck = ic.add_owned_wardrobe_item(st, '苏婉青', {
                'id': 'ITEM-017', 'name': '珍珠丝绒颈链', 'desc': '温润淡水珍珠配浅杏丝绒细带',
            })
            ic.equip_wardrobe_item(st, '苏婉青', w_neck['id'], record_just_equipped=False)
            save_store.save_bundle(ws, st, ly)

            # 1. Cycle daily outfit (0 stamina)
            snap = svc.interaction_snapshot()
            b0 = snap['world']['intimate']['daily_outfit_summary']['苏婉青']['base_id']
            r_cyc = svc.wardrobe_cycle_daily({
                'request_id': 'cyc-1', 'base_revision': snap['revision'], 'save_epoch': snap['save_epoch'], 'heroine': '苏婉青',
            })
            self.assertEqual(r_cyc['status'], 'committed')
            b1 = r_cyc['snapshot']['world']['intimate']['daily_outfit_summary']['苏婉青']['base_id']
            self.assertNotEqual(b0, b1)

            # 2. Pin wardrobe item -> survives day rollover auto-unequip
            snap2 = r_cyc['snapshot']
            r_pin = svc.wardrobe_pin({
                'request_id': 'pin-1', 'base_revision': snap2['revision'], 'save_epoch': snap2['save_epoch'],
                'heroine': '苏婉青', 'item_id': w_neck['id'],
            })
            self.assertTrue(r_pin['receipt']['pinned'])
            st_p, _, _ = save_store.load_bundle(ws)
            st_p['intimate']['daily_outfit']['苏婉青']['day'] = 1
            st_p['intimate']['daily_outfit']['苏婉青']['auto_gifted_id'] = w_neck['id']
            ic.roll_daily_outfits_and_gifted_wear(st_p, root=ws, day=2, rotation_enabled=True, auto_gift_wear_enabled=True)
            self.assertEqual(st_p['intimate']['wardrobe']['苏婉青']['equipped']['neck'], w_neck['id'], 'Pinned item must never be unequipped on day rollover')

            # 3. Story prefs toggle persists cleanly
            p_off = ir.save_story_prefs(ws, {'daily_outfit_rotation_enabled': False, 'heroine_auto_wear_gifted_enabled': False})
            self.assertFalse(p_off['daily_outfit_rotation_enabled'])
            self.assertFalse(p_off['heroine_auto_wear_gifted_enabled'])
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_05_to_keepsake_removes_from_wardrobe_no_resurrect_and_prose_unequip(self):
        ws = make_isolated_workspace()
        try:
            svc = ss.StoryService(ws)
            svc.start()
            st, ly, _ = save_store.load_bundle(ws)
            deliv = save_store.normalize_item_dict({
                'id': 'ITEM-006', 'name': '15D素面哑光黑丝连裤袜', 'target': '沈知韫', 'status': '已交付',
                'desc': '15D素面哑光黑丝', 'wardrobe': {'slot': 'legs', 'layer': 'under', 'boldness': 1, 'public_ok': True},
            })
            st['items']['delivered'].append(deliv)
            st['intimate']['attire']['沈知韫']['gifted_items'] = ['15D素面哑光黑丝连裤袜']
            w_stk = ic.add_owned_wardrobe_item(st, '沈知韫', deliv)
            ic.equip_wardrobe_item(st, '沈知韫', w_stk['id'], record_just_equipped=False)
            save_store.save_bundle(ws, st, ly)

            # 1) Moving to keepsake removes it from owned AND survives normalize_state without resurrecting
            snap = svc.interaction_snapshot()
            r_ks = svc.wardrobe_to_keepsake({
                'request_id': 'ks-rm-1', 'base_revision': snap['revision'], 'save_epoch': snap['save_epoch'],
                'heroine': '沈知韫', 'item_id': w_stk['id'],
            })
            self.assertEqual(r_ks['status'], 'committed')
            st_after, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_after['intimate']['wardrobe']['沈知韫']['equipped']['legs'], '')
            self.assertEqual(st_after['intimate']['wardrobe']['沈知韫']['owned'], [])
            # Reload through normalize_state must NOT resurrect ITEM-006 from delivered!
            st_renorm = save_store.normalize_state(copy.deepcopy(st_after))
            self.assertEqual(st_renorm['intimate']['wardrobe']['沈知韫']['owned'], [])

            # 2) Prose removal: removing ruined stockings while keeping heels retires stockings & preserves heels
            w_stk2 = ic.add_owned_wardrobe_item(st_renorm, '沈知韫', {
                'id': 'ITEM-099', 'name': '15D素面哑光黑丝连裤袜', 'wardrobe': {'slot': 'legs', 'layer': 'under', 'boldness': 1},
            })
            w_heel = ic.add_owned_wardrobe_item(st_renorm, '沈知韫', {
                'id': 'ITEM-100', 'name': '红底尖头高跟鞋', 'wardrobe': {'slot': 'feet', 'layer': 'accessory', 'boldness': 1},
            })
            ic.equip_wardrobe_item(st_renorm, '沈知韫', w_stk2['id'], record_just_equipped=False)
            ic.equip_wardrobe_item(st_renorm, '沈知韫', w_heel['id'], record_just_equipped=False)
            notes = ic.sync_wardrobe_removal_from_prose(
                st_renorm,
                player_input='脱下被精液灌注的丝袜，替她穿回高跟鞋',
                active_cast=['沈知韫'],
            )
            self.assertTrue(notes)
            self.assertEqual(st_renorm['intimate']['wardrobe']['沈知韫']['equipped']['legs'], '')
            self.assertFalse(any(x['id'] == w_stk2['id'] for x in st_renorm['intimate']['wardrobe']['沈知韫']['owned']))
            self.assertEqual(st_renorm['intimate']['wardrobe']['沈知韫']['equipped']['feet'], w_heel['id'])
        finally:
            shutil.rmtree(ws, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()

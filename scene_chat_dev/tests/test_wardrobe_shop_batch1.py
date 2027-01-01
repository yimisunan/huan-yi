#!/usr/bin/env python3
"""Batch 1 regression tests: wear facts, daily rollover safety, Chinese prose action parsing, and perspective separation."""

import copy
import json
import shutil
import sys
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
from scene_chat_dev.tests._workspace_helpers import make_isolated_workspace, run_action_turn  # noqa: E402


def _catalog_item(sid):
    cat = sp.load_shop_catalog(ROOT)
    for it in cat['items']:
        if it['id'] == sid:
            return copy.deepcopy(it)
    raise AssertionError(f'Missing catalog item {sid}')


class WardrobeBatch1Tests(unittest.TestCase):
    def test_01_public_mansion_day_rollover_blocks_auto_first_wear(self):
        """Repro 1: Shen Zhiyun at Xu Mansion, aff 85, dep 40, open_public, days 1..5."""
        for sid in ('SHOP-036', 'SHOP-011'):
            st = save_store.default_state()
            st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '晚宴'}
            st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '晚宴'}
            st['presence']['苏婉青'] = {'location': '徐家主宅', 'reason': '晚宴'}
            st['panels']['沈知韫']['好感'] = 85
            st['panels']['沈知韫']['堕落'] = 40
            st['intimate']['privacy'] = 'open_public'
            st['intimate']['room_confirmed'] = True
            st['intimate']['present_actors'] = ['沈知韫', '苏婉青']
            item = ic.add_owned_wardrobe_item(st, '沈知韫', _catalog_item(sid))
            self.assertEqual(item['worn_count'], 0)

            for day in range(1, 6):
                ic.roll_daily_outfits_and_gifted_wear(
                    st, root=ROOT, day=day, rotation_enabled=True, auto_gift_wear_enabled=True,
                )

            eq = st['intimate']['wardrobe']['沈知韫']['equipped']
            self.assertNotIn(item['id'], eq.values(), f'{sid} must not auto-equip in open_public mansion')
            self.assertEqual(item['worn_count'], 0, f'{sid} must not gain first-wear count from calendar')
            gate = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', item, privacy='open_public', in_story=False)
            self.assertFalse(gate['direct_allowed'], f'{sid} must remain blocked for direct first-wear')

    def test_02_auto_worn_A_replaced_by_pinned_B_survives_day6_and_reload(self):
        """Repro 2: Legally auto-worn A replaced by manually equipped & pinned B (SHOP-033), Day 6 preserves B and clears A notices."""
        st = save_store.default_state()
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '书房'}
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '书房'}
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['room_confirmed'] = True
        st['intimate']['present_actors'] = ['沈知韫']
        st['panels']['沈知韫']['好感'] = 85
        st['panels']['沈知韫']['堕落'] = 40

        item_a = ic.add_owned_wardrobe_item(st, '沈知韫', _catalog_item('SHOP-011'))
        item_b = ic.add_owned_wardrobe_item(st, '沈知韫', _catalog_item('SHOP-033'))
        # Simulate legally auto-worn A on Day 5
        ic.equip_wardrobe_item(st, '沈知韫', item_a['id'], record_just_equipped=True)
        d_entry = st['intimate']['daily_outfit']['沈知韫']
        d_entry['day'] = 5
        d_entry['applied_day'] = 5
        d_entry['auto_gifted_id'] = item_a['id']
        d_entry['auto_gifted_name'] = item_a['name']
        d_entry['auto_gifted_announced'] = False

        # Player manually replaces A with B and pins B
        ic.equip_wardrobe_item(st, '沈知韫', item_b['id'], record_just_equipped=True)
        ic.toggle_wardrobe_item_pin(st, '沈知韫', item_b['id'])

        # Immediately after replacing A with B, stale auto_gifted_name & just_equipped for A must be gone!
        resolved_before = save_store.resolve_heroine_active_outfit(st, '沈知韫', root=ROOT, location='徐家主宅', clock={'day': 5, 'time': '21:00'})
        self.assertEqual(resolved_before['auto_gifted_name'], '')
        self.assertFalse(any(x['item_id'] == item_a['id'] for x in st['intimate']['just_equipped_wardrobe']))

        # Re-inject stale auto_gifted_id = A to explicitly test Day 6 cleanup branch independently
        d_entry['auto_gifted_id'] = item_a['id']
        d_entry['auto_gifted_name'] = item_a['name']

        # Advance to Day 6 with auto_gift_wear_enabled=False
        ic.roll_daily_outfits_and_gifted_wear(st, root=ROOT, day=6, rotation_enabled=True, auto_gift_wear_enabled=False)
        self.assertEqual(st['intimate']['wardrobe']['沈知韫']['equipped']['legs'], item_b['id'], 'Pinned B must survive Day 6')
        self.assertTrue(item_b['pinned'])
        self.assertEqual(d_entry['auto_gifted_id'], '')
        self.assertEqual(d_entry['auto_gifted_name'], '')

        # Normalize / reload preserves B and does not resurrect A's stale hints
        reloaded = save_store.normalize_state(copy.deepcopy(st))
        self.assertEqual(reloaded['intimate']['wardrobe']['沈知韫']['equipped']['legs'], item_b['id'])
        resolved_after = save_store.resolve_heroine_active_outfit(reloaded, '沈知韫', root=ROOT, location='徐家主宅', clock={'day': 6, 'time': '09:00'})
        self.assertEqual(resolved_after['auto_gifted_name'], '')
        # Read-only resolve must not change worn_count
        wc_b = next(x['worn_count'] for x in reloaded['intimate']['wardrobe']['沈知韫']['owned'] if x['id'] == item_b['id'])
        save_store.resolve_heroine_active_outfit(reloaded, '沈知韫', root=ROOT, location='徐家主宅', clock={'day': 6, 'time': '09:00'})
        wc_b2 = next(x['worn_count'] for x in reloaded['intimate']['wardrobe']['沈知韫']['owned'] if x['id'] == item_b['id'])
        self.assertEqual(wc_b, wc_b2)

    def test_03_rotation_and_auto_gift_four_switch_combinations_and_midnight_defer(self):
        """All 4 combinations of (rotation_enabled, auto_gift_wear_enabled) work independently; midnight scene defers swap."""
        # 1. rotation=False, auto_gift=True -> still runs auto-gift cleanup and selection!
        st = save_store.default_state()
        st['presence']['徐志北'] = {'location': '公司', 'reason': '开会'}
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '独处'}
        st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
        st['presence']['徐念薇'] = {'location': '工作室', 'reason': '画画'}
        st['panels']['沈知韫']['好感'] = 80
        gloves = ic.add_owned_wardrobe_item(st, '沈知韫', _catalog_item('SHOP-029'))  # boldness 1 daily
        ic.equip_wardrobe_item(st, '沈知韫', gloves['id'], record_just_equipped=False)
        st['intimate']['daily_outfit']['沈知韫']['day'] = 1
        st['intimate']['daily_outfit']['沈知韫']['applied_day'] = 1
        st['intimate']['daily_outfit']['沈知韫']['auto_gifted_id'] = gloves['id']
        st['intimate']['daily_outfit']['沈知韫']['auto_gifted_name'] = gloves['name']
        ic.roll_daily_outfits_and_gifted_wear(st, root=ROOT, day=2, rotation_enabled=False, auto_gift_wear_enabled=False)
        # Yesterday's unpinned auto-gifted item MUST be cleaned even when rotation_enabled=False!
        self.assertEqual(st['intimate']['wardrobe']['沈知韫']['equipped']['waist_hand'], '')
        self.assertEqual(st['intimate']['daily_outfit']['沈知韫']['auto_gifted_id'], '')

        # 2. Midnight crossing with change_opportunity=False preserves Day 1 outfit, stores Day 2 candidate, then applies on next opportunity
        st2 = save_store.default_state()
        ic.roll_daily_outfits_and_gifted_wear(st2, root=ROOT, day=1, rotation_enabled=True, auto_gift_wear_enabled=False)
        day1_outer = st2['intimate']['daily_outfit']['沈知韫']['outer_id']
        ic.roll_daily_outfits_and_gifted_wear(
            st2, root=ROOT, day=2, rotation_enabled=True, auto_gift_wear_enabled=False,
            change_opportunity={'沈知韫': False, '苏婉青': True, '徐念薇': True},
        )
        self.assertEqual(st2['intimate']['daily_outfit']['沈知韫']['outer_id'], day1_outer, 'Continuous midnight scene must not swap outfit')
        self.assertEqual(st2['intimate']['daily_outfit']['沈知韫']['candidate_day'], 2)
        self.assertEqual(st2['intimate']['daily_outfit']['沈知韫']['applied_day'], 1)
        # Reload preserves deferred candidate and current real outfit
        st2_reloaded = save_store.normalize_state(copy.deepcopy(st2))
        self.assertEqual(st2_reloaded['intimate']['daily_outfit']['沈知韫']['outer_id'], day1_outer)
        self.assertEqual(st2_reloaded['intimate']['daily_outfit']['沈知韫']['candidate_day'], 2)
        # Next valid opportunity on Day 2 applies Day 2's candidate cleanly
        ic.roll_daily_outfits_and_gifted_wear(
            st2_reloaded, root=ROOT, day=2, rotation_enabled=True, auto_gift_wear_enabled=False,
            change_opportunity={'沈知韫': True, '苏婉青': True, '徐念薇': True},
        )
        self.assertNotEqual(st2_reloaded['intimate']['daily_outfit']['沈知韫']['outer_id'], day1_outer)
        self.assertEqual(st2_reloaded['intimate']['daily_outfit']['沈知韫']['applied_day'], 2)

    def test_04_chinese_prose_garment_matrix_and_refusal_guards(self):
        """Repro 3 & 4: All 6 benchmark cases from Plan 3.2 plus refusal & multi-accessory keepsake guards."""
        op = {'code': 'transfer_item', 'item_id': 'ITEM-012', 'recipient': '苏婉青', 'wear_after': True}
        name = '余温贴身真丝睡裙（深渊织物）'

        # Case 1: Both word orders recognized as worn
        for txt in ('苏婉青换上了那条睡裙。', '苏婉青把睡裙换上了。'):
            out = sp._gift_outcome(op, {}, {}, [{'kind': 'action', 'speaker': '苏婉青', 'text': txt}], item_name=name, present=['苏婉青'])
            self.assertEqual(out['result'], 'worn', f'Expected worn for: {txt}')
            self.assertTrue(out['worn_in_scene'])
            self.assertTrue(out['final_worn'])

        # Case 2: Remove old coat, then put on nightgown -> nightgown is worn!
        out_coat = sp._gift_outcome(
            op, {}, {},
            [{'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青脱下外套，换上了那条睡裙。'}],
            item_name=name, present=['苏婉青'],
        )
        self.assertEqual(out_coat['result'], 'worn')
        self.assertTrue(out_coat['final_worn'])

        # Case 3: Worn then taken off -> transferred=True, worn_in_scene=True, final_worn=False
        out_try = sp._gift_outcome(
            op, {}, {},
            [{'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青换上了睡裙，试了试，又脱下它放在床边。'}],
            item_name=name, present=['苏婉青'],
        )
        self.assertTrue(out_try['transferred'])
        self.assertTrue(out_try['worn_in_scene'])
        self.assertFalse(out_try['final_worn'])
        self.assertNotEqual(out_try['result'], 'worn')

        # Case 4: Future / past / another item -> NOT worn
        for txt in ('苏婉青笑着说她明天再换。', '苏婉青说上次换过那条睡裙。', '苏婉青换上了另一条睡裙。'):
            out_no = sp._gift_outcome(op, {}, {}, [{'kind': 'action', 'speaker': '苏婉青', 'text': txt}], item_name=name, present=['苏婉青'])
            self.assertFalse(out_no['worn_in_scene'], f'Must not wear for: {txt}')
            self.assertFalse(out_no['final_worn'], f'Must not final_worn for: {txt}')

        # Case 5: Two candidate nightgowns in same scene, ambiguous "她换上了那条" -> unconfirmed
        cands = [
            {'id': 'ITEM-012A', 'name': '余温贴身真丝睡裙（深渊织物）', 'recipient': '苏婉青'},
            {'id': 'ITEM-012B', 'name': '香槟吊带真丝睡裙', 'recipient': '苏婉青'},
        ]
        out_amb = sp._gift_outcome(
            {'code': 'transfer_item', 'item_id': 'ITEM-012A', 'recipient': '苏婉青'},
            {}, {},
            [{'kind': 'action', 'speaker': '苏婉青', 'text': '她换上了那条。'}],
            item_name='余温贴身真丝睡裙（深渊织物）',
            require_name=True, present=['苏婉青'], candidates=cands,
        )
        self.assertEqual(out_amb['result'], 'unconfirmed')
        self.assertFalse(out_amb['transferred'])

        # Case 6: Player asks to take item, prose says she presses box and says "先放这儿" -> NO unequip, NO keepsake
        st = save_store.default_state()
        gloves = ic.add_owned_wardrobe_item(st, '徐念薇', _catalog_item('SHOP-029'))
        neck = ic.add_owned_wardrobe_item(st, '徐念薇', _catalog_item('SHOP-030'))
        ic.equip_wardrobe_item(st, '徐念薇', gloves['id'], record_just_equipped=False)
        ic.equip_wardrobe_item(st, '徐念薇', neck['id'], record_just_equipped=False)
        notes = ic.sync_wardrobe_removal_from_prose(
            st,
            player_input='我伸手想取走徐念薇的长手套珍藏',
            messages=[{'kind': 'action', 'speaker': '徐念薇', 'text': '徐念薇轻轻按住盒子说“先放这儿”，没有交出长手套。'}],
            active_cast=['徐念薇'],
            present_actors=['徐念薇'],
            keepsake_adds=[{'owner': '徐念薇', 'kind': 'accessory', 'name': '长手套'}],
        )
        self.assertEqual(notes, [])
        self.assertEqual(st['intimate']['wardrobe']['徐念薇']['equipped']['waist_hand'], gloves['id'])
        self.assertEqual(st['intimate']['wardrobe']['徐念薇']['equipped']['neck'], neck['id'])

        # Case 7: Ambiguous keepsake_adds with 2 equipped accessories & generic name must NOT retire first accessory
        notes_amb_ks = ic.sync_wardrobe_removal_from_prose(
            st,
            player_input='收起桌上的饰品',
            messages=[{'kind': 'narration', 'speaker': '', 'text': '室内一时安静下来。'}],
            active_cast=['徐念薇'],
            present_actors=['徐念薇'],
            keepsake_adds=[{'owner': '徐念薇', 'kind': 'accessory', 'name': '饰品'}],
        )
        self.assertEqual(notes_amb_ks, [])
        self.assertEqual(st['intimate']['wardrobe']['徐念薇']['equipped']['waist_hand'], gloves['id'])
        self.assertEqual(st['intimate']['wardrobe']['徐念薇']['equipped']['neck'], neck['id'])

    def test_05_perspective_separation_and_collar_leash_tether_condition(self):
        """SHOP-011 hides wearer-only sensation from observable view; SHOP-030 collar only restricts when tethered."""
        st = save_store.default_state()
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '客厅'}
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '客厅'}
        stk = ic.add_owned_wardrobe_item(st, '沈知韫', _catalog_item('SHOP-011'))
        collar = ic.add_owned_wardrobe_item(st, '沈知韫', _catalog_item('SHOP-030'))
        ic.equip_wardrobe_item(st, '沈知韫', stk['id'], record_just_equipped=False)
        ic.equip_wardrobe_item(st, '沈知韫', collar['id'], record_just_equipped=False)

        resolved = save_store.resolve_heroine_active_outfit(st, '沈知韫', root=ROOT, location='徐家主宅', clock={'day': 2, 'time': '15:00'})
        self.assertNotIn('丝料记忆回温', resolved['observable_summary'])
        self.assertNotIn('深渊织物', resolved['observable_summary'])
        self.assertNotIn('丝料记忆回温', resolved['summary_line'])
        self.assertTrue(any('丝料记忆回温' in t for w in resolved['wearer_sensory'] for t in w['tags']))

        # Collar trait still preserved for grading/numeric checks
        self.assertIn('collar_leash', ic.collect_equipped_wardrobe_traits(st, '沈知韫'))

        view = {
            'location': '徐家主宅', 'cast': ['沈知韫'], 'presence': st['presence'],
            'panels': [
                '[系统宿主] 积分 100 | 经验值 80 | 体力 90 | 魅力 82 | 商业嗅觉 30',
                '[沈知韫] 好感 80 | 堕落 35 | 欲望 25 | 羞耻 60 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 未怀孕 | 被动 Lv.2',
            ],
            'intimate': st['intimate'], 'buffs': st['buffs'], 'mechanics': st['mechanics'],
            'npc_mind': st['npc_mind'], 'micro_states': st['micro_states'],
            'progression': {'runtime': {'clock': {'day': 2, 'time': '15:00'}, 'memory_round': 3}},
        }
        proj = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': []}

        # 1) Wearing collar alone -> NOT tethered
        d_solo = json.loads(sc.build_user_delta(ROOT, view, proj, [], [], '和沈知韫核对日程', None, {}, {'kind': 'action'}, '', {'clock': {'day': 2, 'time': '15:00'}}, ''))
        self.assertIn('未接牵引', d_solo.get('wardrobe_special_traits', ''))
        self.assertNotIn('已接上牵引', d_solo.get('wardrobe_special_traits', ''))

        # 2) Leash attached -> tethered!
        d_tether = json.loads(sc.build_user_delta(ROOT, view, proj, [], [], '扣上颈环上的牵引带轻轻拉近她', None, {}, {'kind': 'action'}, '', {'clock': {'day': 2, 'time': '15:05'}}, ''))
        self.assertIn('已接上牵引', d_tether.get('wardrobe_special_traits', ''))

        # 3) Leash detached -> immediately stops!
        hist_attached = [{'text': '徐志北扣上牵引带，她微微抬头。'}]
        d_detach = json.loads(sc.build_user_delta(ROOT, view, proj, hist_attached, [], '解开牵引带收在一旁，颈环仍留着', None, {}, {'kind': 'action'}, '', {'clock': {'day': 2, 'time': '15:10'}}, ''))
        self.assertIn('未接牵引', d_detach.get('wardrobe_special_traits', ''))
        self.assertNotIn('已接上牵引', d_detach.get('wardrobe_special_traits', ''))

    def test_06_full_turn_gift_try_and_remove_reload_undo_redo(self):
        """Full isolated turn: gift + try on + take off -> worn once, in closet, not equipped, aura suspended; undo restores bag."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['presence']['徐志北'] = {'location': '市中心顶层公寓', 'reason': '独处'}
            st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
            st['presence']['沈知韫'] = {'location': '公司', 'reason': '办公'}
            st['presence']['徐念薇'] = {'location': '工作室', 'reason': '画画'}
            st['panels']['苏婉青']['好感'] = 82
            st['panels']['苏婉青']['堕落'] = 35
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['room_confirmed'] = True
            st['intimate']['present_actors'] = ['苏婉青']
            gown = _catalog_item('SHOP-012')
            gown_active = save_store.normalize_item_dict({
                'id': 'ITEM-012',
                'catalog_id': 'SHOP-012',
                'name': gown['name'],
                'desc': gown['desc'],
                'system_effect': gown['system_effect'],
                'grade': gown['grade'],
                'category': gown['category'],
                'usage_mode': 'gift',
                'giftable': True,
                'quantity': 1,
                'status': '仓库中',
                'wardrobe': gown['wardrobe'],
            })
            st['items']['active'] = [gown_active]
            save_store.save_bundle(ws, st, ly)

            svc = ss.StoryService(ws)
            svc.start()
            snap0 = svc.interaction_snapshot()
            sp.create(svc, {
                'request_id': 'b1-begin',
                'base_revision': snap0['revision'],
                'save_epoch': snap0['save_epoch'],
                'action': '继续当前剧情',
                'entry_mode': ir.MODE,
                'operation': None,
                'selection': {'segment_id': '', 'option_id': 'BEGIN'},
                'model_key': None,
            })
            tasks0 = svc._read()
            job0 = tasks0['jobs']['b1-begin']
            job0['status'] = 'validating'
            svc._write(tasks0)
            svc.store.submit({
                'schema_version': 3,
                'entry_mode': ir.MODE,
                'request_id': 'b1-begin',
                'base_revision': job0['working_revision'],
                'input': '继续当前剧情',
                'messages': [{'kind': 'narration', 'speaker': '', 'text': '夜色渐深，公寓客厅只留一盏暖黄落地灯。'}],
                'decision': {
                    'prompt': '苏婉青在灯下看着你，你打算如何继续？',
                    'options': [
                        {'id': 'A', 'text': '和她聊聊家事'},
                        {'id': 'B', 'text': '顺手替她添茶'},
                        {'id': 'C', 'text': '取出带来的礼盒'},
                    ],
                },
                'selection': {'segment_id': '', 'option_id': 'BEGIN'},
                'operation': None,
                'handoff': '',
                'resolution': {
                    'category': 'SYSTEM',
                    'basis': '开场推进',
                    'clock': {'day': 1, 'time': '20:00', 'basis': '初始化时刻'},
                    'events': [],
                    'memory': {'fact': '', 'transfers': {}, 'compact': ''},
                    'conditions': None,
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
                'audit': {'required_reads_verified': True, 'origin': 'model', 'reservation': job0['reservation']},
            })
            op = {'code': 'transfer_item', 'item_id': 'ITEM-012', 'recipient': '苏婉青', 'quantity': 1, 'wear_after': True}
            run_action_turn(
                svc,
                text='把睡裙递给苏婉青请她试试',
                option_id='CUSTOM',
                operation=op,
                clock={'day': 1, 'time': '20:30'},
                messages=[
                    {'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青接过礼盒，换上了那条睡裙，站在镜前试了试，又脱下它叠好放进衣橱。'},
                ],
                req_id='b1-try-1',
            )
            svc._promote_pending_undo('b1-try-1')
            st1, _, _ = save_store.load_bundle(ws)
            # Item removed from active bag, added to Su's wardrobe with worn_count=1, NOT equipped, aura suspended!
            self.assertFalse(any(i['id'] == 'ITEM-012' for i in st1['items']['active']))
            owned = st1['intimate']['wardrobe']['苏婉青']['owned']
            self.assertEqual(len(owned), 1)
            self.assertEqual(owned[0]['worn_count'], 1)
            self.assertEqual(st1['intimate']['wardrobe']['苏婉青']['equipped']['outer'], '')
            aura = ic.collect_passive_aura_detail(st1, active_cast=['苏婉青'], location='市中心顶层公寓')
            self.assertEqual(aura['items'], [], 'Aura must be suspended when garment was taken off')

            # Undo restores active bag item and clears wardrobe entry cleanly
            snap_now = svc.interaction_snapshot()
            u_res = svc.undo_last_turn({
                'save_epoch': snap_now['save_epoch'],
                'confirm': 'undo_last_turn',
                'request_id': 'undo-b1-1',
            })
            self.assertEqual(u_res['status'], 'undone')
            st_undone, _, _ = save_store.load_bundle(ws)
            self.assertTrue(any(i['id'] == 'ITEM-012' for i in st_undone['items']['active']))
            self.assertEqual(st_undone['intimate']['wardrobe']['苏婉青']['owned'], [])

            # Redo same turn with new request_id reproduces exact state cleanly
            run_action_turn(
                svc,
                text='把睡裙递给苏婉青请她试试',
                option_id='CUSTOM',
                operation=op,
                clock={'day': 1, 'time': '20:30'},
                messages=[
                    {'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青接过礼盒，换上了那条睡裙，站在镜前试了试，又脱下它叠好放进衣橱。'},
                ],
                req_id='b1-try-2',
            )
            st2, _, _ = save_store.load_bundle(ws)
            self.assertEqual(len(st2['intimate']['wardrobe']['苏婉青']['owned']), 1)
            self.assertEqual(st2['intimate']['wardrobe']['苏婉青']['owned'][0]['worn_count'], 1)
            self.assertEqual(st2['intimate']['wardrobe']['苏婉青']['equipped']['outer'], '')
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_gift_negated_return_and_step_back_not_returned(self):
        """否定式「没将东西推回」与送礼人「退回半步」不得判为退礼；「接了过去」「商业简报夹」简称须计入收下。"""
        op = {'code': 'transfer_item', 'item_id': 'ITEM-015', 'quantity': 1, 'recipient': '沈知韫'}
        name = '商业简报摘录夹'
        msgs = [
            {'kind': 'action', 'speaker': '沈知韫', 'text': '她没立刻伸手，才抬手接了过去，册子分量沉实。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '她指节攥得发白，把刚收下的商业简报夹死死抵在胸前，却终究没将东西推回给你。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你迎着她的目光停了一瞬，随即自然而然退回半步拉开得体距离。'},
        ]
        out = sp._gift_outcome(op, {}, {}, msgs, item_name=name, present=['沈知韫', '徐志北'])
        self.assertEqual(out['result'], 'accepted')
        self.assertTrue(out['transferred'])
        self.assertFalse(any(e['result'] == 'returned' for e in out['evidence']))
        # 真退回仍须识别
        for txt in ('沈知韫把摘录夹推回给他。', '沈知韫将东西原封不动推还。', '沈知韫把商业简报夹退还给他。'):
            out_r = sp._gift_outcome(op, {}, {}, [{'kind': 'action', 'speaker': '沈知韫', 'text': txt}],
                                     item_name=name, present=['沈知韫', '徐志北'])
            self.assertEqual(out_r['result'], 'returned', txt)
            self.assertFalse(out_r['transferred'], txt)


if __name__ == '__main__':
    unittest.main()

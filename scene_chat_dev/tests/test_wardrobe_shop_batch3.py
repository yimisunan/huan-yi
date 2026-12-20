#!/usr/bin/env python3
"""Batch 3 regression tests: wardrobe-shop interoperability, 18pt glove sample order, single-item revision,
same-name instances, 48-item wardrobe cap, 30-item shelf cap, and shared validator parity."""

import copy
import json
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic  # noqa: E402
import interaction_runtime as ir  # noqa: E402
import round_runtime as rr  # noqa: E402
import save_store  # noqa: E402
import story_progression as sp  # noqa: E402
import story_service as ss  # noqa: E402
from scene_chat_dev.tests._workspace_helpers import make_isolated_workspace  # noqa: E402


def _catalog_item(sid):
    cat = sp.load_shop_catalog(ROOT)
    for it in cat['items']:
        if it['id'] == sid:
            return copy.deepcopy(it)
    raise AssertionError(f'Missing catalog item {sid}')


class WardrobeBatch3Tests(unittest.TestCase):
    def test_01_18pt_glove_workshop_sample_order_end_to_end(self):
        """Plan 5.2 sample order: 18pt budget, keep original, 0-cost tip, single-item revise B keeps A identical, list vs buy."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['panels']['系统宿主']['积分'] = 50
            st['panels']['系统宿主']['魅力'] = 70  # 1.0x discount for exact 14/18 check
            st['panels']['系统宿主']['商业嗅觉'] = 0
            st['presence']['徐志北'] = {'location': '工作室', 'reason': '看画'}
            st['presence']['徐念薇'] = {'location': '工作室', 'reason': '作画'}
            gloves = ic.add_owned_wardrobe_item(st, '徐念薇', _catalog_item('SHOP-029'))
            gloves['followup'] = {
                'preference': {'quote': '腕口太长，画画碍事', 'kind': 'shorten', 'known_by': ['徐志北', '徐念薇'], 'day': 1, 'round': 1, 'location': '工作室', 'anchor_id': '', 'resolved': False, 'self_adjusted': False},
            }
            save_store.save_bundle(ws, st, ly)
            svc = ss.StoryService(ws)
            svc.start()
            epoch = svc._save_epoch()

            captured_payloads = []
            draft_initial_resp = json.dumps({
                'scene_diagnosis': '徐念薇喜欢象牙白薄纱但嫌长款腕口碍事，需普通日常短款且实付不超18积分。',
                'existing_recommendations': [],
                'custom_items': [
                    {
                        'name': '象牙白平口短腕薄纱手套',
                        'shelf': 'concierge', 'category': 'daily', 'usage_mode': 'gift', 'giftable': True,
                        'grade': 'T1', 'price': 14,
                        'desc': '沿用象牙白真丝薄纱，剪短至腕骨处窄滚边收口，握笔作画自然利落。',
                        'system_effect': '', 'preferred_by': ['徐念薇'],
                        'tactical_tip': '直接送给徐念薇试戴，与原长款留作对比。',
                        'wardrobe': {
                            'slot': 'waist_hand', 'occupies': ['waist_hand'], 'layer': 'accessory',
                            'boldness': 1, 'concealable': False, 'public_ok': True,
                            'linked_zone': 'hand', 'traits': ['sheer'],
                            'sensory_tags': ['象牙白薄纱', '腕骨窄边'], 'wear_prompt_hint': '短至腕骨的象牙白薄纱手套',
                        },
                    },
                    {
                        'name': '象牙白珍珠扣短腕手套',
                        'shelf': 'concierge', 'category': 'daily', 'usage_mode': 'gift', 'giftable': True,
                        'grade': 'T1', 'price': 18,
                        'desc': '象牙白真丝薄纱裁至腕骨，腕侧留一枚小珍珠扣，便于解扣或帮扣。',
                        'system_effect': '', 'preferred_by': ['徐念薇'],
                        'tactical_tip': '可自然引出帮她系扣或解扣的互动。',
                        'wardrobe': {
                            'slot': 'waist_hand', 'occupies': ['waist_hand'], 'layer': 'accessory',
                            'boldness': 1, 'concealable': False, 'public_ok': True,
                            'linked_zone': 'hand', 'traits': ['sheer'],
                            'sensory_tags': ['象牙白薄纱', '腕侧珍珠扣'], 'wear_prompt_hint': '腕侧带珍珠扣的短腕薄纱手套',
                        },
                    },
                ],
            }, ensure_ascii=False)

            draft_revised_b_resp = json.dumps({
                'scene_diagnosis': '仅将乙款珍珠扣由腕侧移至手背，其余设计与价位保持不变。',
                'existing_recommendations': [],
                'custom_items': [
                    {
                        'name': '象牙白手背扣短腕手套',
                        'shelf': 'concierge', 'category': 'daily', 'usage_mode': 'gift', 'giftable': True,
                        'grade': 'T1', 'price': 18,
                        'desc': '象牙白真丝薄纱裁至腕骨，小珍珠扣移至手背中央，握笔不再硌桌面。',
                        'system_effect': '', 'preferred_by': ['徐念薇'],
                        'tactical_tip': '手背扣位更便于她在画架前抬手示意你帮忙。',
                        'wardrobe': {
                            'slot': 'waist_hand', 'occupies': ['waist_hand'], 'layer': 'accessory',
                            'boldness': 1, 'concealable': False, 'public_ok': True,
                            'linked_zone': 'hand', 'traits': ['sheer'],
                            'sensory_tags': ['象牙白薄纱', '手背珍珠扣'], 'wear_prompt_hint': '手背点缀小珍珠扣的短腕薄纱手套',
                        },
                    },
                ],
            }, ensure_ascii=False)

            def _fake_llm(prompt, user_content, **kwargs):
                captured_payloads.append(json.loads(user_content))
                if len(captured_payloads) == 1:
                    return {'text': draft_initial_resp, 'target': 'secondary', 'model_id': 'mock', 'duration_ms': 120}
                return {'text': draft_revised_b_resp, 'target': 'secondary', 'model_id': 'mock', 'duration_ms': 110}

            with patch.object(svc, 'call_fusion_llm', side_effect=_fake_llm):
                # 1) Initial draft with slot, source_item_id, max_budget=18, no_magic, keep_original
                res1 = sp.preview_custom_shop_draft(svc, {
                    'query': '保留象牙白薄纱，短到腕骨，不加魔法，实付最多 18，原件保留',
                    'item_kind': 'wardrobe',
                    'target_heroine': '徐念薇',
                    'target_slot': 'waist_hand',
                    'source_item_id': gloves['id'],
                    'max_budget': 18,
                    'locked_constraints': {'no_magic': True, 'keep_original': True},
                    'include_scene_context': True,
                    'save_epoch': epoch,
                })
                self.assertEqual(len(res1['items']), 2)
                self.assertTrue(len(res1['owned_alternatives']) >= 1)
                self.assertEqual(res1['owned_alternatives'][0]['cost'], 0)
                # Catalog snippet sent to LLM is compact (<= 8 candidates)
                self.assertLessEqual(len(captured_payloads[0]['existing_catalog']), 8)
                self.assertEqual(captured_payloads[0]['source_item']['id'], gloves['id'])
                draft_a_orig = copy.deepcopy(res1['items'][0])

                # 2) Single-item revision on index 1 ("只把乙的扣子移到手背") -> Draft A untouched!
                res2 = sp.preview_custom_shop_draft(svc, {
                    'query': '只把乙的扣子移到手背',
                    'revise_draft_id': res1['draft_id'],
                    'revise_index': 1,
                    'save_epoch': epoch,
                })
                self.assertEqual(res2['items'][0], draft_a_orig, 'Draft A must remain byte-identical')
                self.assertEqual(res2['items'][1]['name'], '象牙白手背扣短腕手套')
                self.assertEqual(res2['revision_diff']['price_delta'], 0)

            # 3) mode='list' on Draft A -> points stay 50!
            rev0 = rr._revision(svc.store._files())
            r_list = svc.commit_shop_custom({
                'request_id': 'b3-list-a', 'base_revision': rev0, 'save_epoch': epoch,
                'draft_id': res2['draft_id'], 'draft_index': 0, 'mode': 'list',
            })
            self.assertEqual(r_list['status'], 'committed')
            st_l, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_l['panels']['系统宿主']['积分'], 50)

            # 4) mode='buy' on revised Draft B -> deducts 18 pts, adds 1 bag item, original long gloves remain in Xu's closet!
            rev1 = rr._revision(svc.store._files())
            r_buy = svc.commit_shop_custom({
                'request_id': 'b3-buy-b', 'base_revision': rev1, 'save_epoch': epoch,
                'draft_id': res2['draft_id'], 'draft_index': 1, 'mode': 'buy', 'expected_price': 18,
            })
            self.assertEqual(r_buy['status'], 'committed')
            st_b, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_b['panels']['系统宿主']['积分'], 32)
            self.assertEqual(len(st_b['items']['active']), 1)
            self.assertEqual(st_b['items']['active'][0]['name'], '象牙白手背扣短腕手套')
            self.assertEqual(st_b['items']['active'][0]['catalog_id'], r_buy['receipt']['shop_id'])
            # Original long gloves preserved in Xu's wardrobe, short gloves NOT yet in her closet until gifted!
            xu_names = [x['name'] for x in st_b['intimate']['wardrobe']['徐念薇']['owned']]
            self.assertIn(gloves['name'], xu_names)
            self.assertNotIn('象牙白手背扣短腕手套', xu_names)

            # 5) Already-bought Draft B cannot be revised to regain buy eligibility!
            with self.assertRaises(rr.RoundError):
                sp.preview_custom_shop_draft(svc, {
                    'query': '再改一下颜色',
                    'revise_draft_id': res2['draft_id'],
                    'revise_index': 1,
                    'save_epoch': epoch,
                })
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_02_privacy_toggle_budget_lock_and_shared_validator(self):
        """include_scene_context=False strips scene/memory; budget & no_magic locks reject violations; both custom entries align."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['panels']['系统宿主']['魅力'] = 70
            save_store.save_bundle(ws, st, ly)
            svc = ss.StoryService(ws)
            svc.start()
            epoch = svc._save_epoch()

            # Unsupported slot / missing source_item rejected immediately
            with self.assertRaises(rr.RoundError):
                sp.preview_custom_shop_draft(svc, {'query': '做个东西', 'target_slot': 'wings', 'save_epoch': epoch})
            with self.assertRaises(rr.RoundError):
                sp.preview_custom_shop_draft(svc, {'query': '改这件', 'target_heroine': '徐念薇', 'source_item_id': 'WD-NOPE', 'save_epoch': epoch})

            # include_scene_context=False MUST NOT include scene_context in LLM payload; budget conflict rejected
            seen_payloads = []
            magic_resp = json.dumps({
                'scene_diagnosis': '测试',
                'existing_recommendations': [],
                'custom_items': [{
                    'name': '超预算魔法手套', 'shelf': 'abyss', 'category': 'sensual', 'usage_mode': 'gift',
                    'giftable': True, 'grade': 'T2', 'price': 28,
                    'desc': '附带深渊秘术温热回响的薄纱手套，戴上后温差感官倍增。',
                    'system_effect': 'aura:手套温韵:L1:指尖触碰时余温回响',
                    'wardrobe': {'slot': 'waist_hand', 'occupies': ['waist_hand'], 'layer': 'accessory', 'boldness': 2},
                }],
            }, ensure_ascii=False)

            def _fake_magic(prompt, uc, **kw):
                seen_payloads.append(json.loads(uc))
                return {'text': magic_resp, 'target': 'secondary'}

            with patch.object(svc, 'call_fusion_llm', side_effect=_fake_magic):
                with self.assertRaises(rr.RoundError) as ctx:
                    sp.preview_custom_shop_draft(svc, {
                        'query': '只要普通短手套，不加魔法，最多15分',
                        'item_kind': 'wardrobe', 'target_slot': 'waist_hand',
                        'max_budget': 15, 'include_scene_context': False, 'save_epoch': epoch,
                    })
                self.assertIn('锁定条件冲突', str(ctx.exception))
                self.assertNotIn('scene_context', seen_payloads[0])

            # Shared validator parity between validate_dynamic_shop_items (in-story) and _validate_custom_shop_forge_output (workshop)
            glove_entry = {
                'name': '米白细纱短手套', 'shelf': 'concierge', 'category': 'daily', 'usage_mode': 'gift',
                'giftable': True, 'grade': 'T1', 'price': 14,
                'desc': '米白色半透真丝短腕手套，贴合指节且不碍手腕活动。',
                'system_effect': '', 'preferred_by': ['徐念薇'],
                'wardrobe': {
                    'slot': 'waist_hand', 'occupies': ['waist_hand'], 'layer': 'accessory',
                    'boldness': 1, 'concealable': False, 'public_ok': True, 'linked_zone': 'hand',
                    'traits': ['sheer'], 'sensory_tags': ['米白薄纱'],
                },
            }
            v_story = sp.validate_dynamic_shop_items({'shopkeeper_reply': '', 'items': [glove_entry]}, [], 1)
            v_forge = sp._validate_custom_shop_forge_output(
                json.dumps({'scene_diagnosis': '测试', 'existing_recommendations': [], 'custom_items': [glove_entry]}, ensure_ascii=False),
                max_grade='T1', preferred_shelf='auto', all_catalog_by_id={}, existing_names_set=set(),
                um={'host_biz': 0, 'heroine_affs': {'徐念薇': 60}, 'max_depravity': 0, 'host_charm': 70},
                charm_disc=1.0, item_kind='wardrobe',
            )
            self.assertEqual(v_story['items'][0]['usage_mode'], v_forge['items'][0]['usage_mode'])
            self.assertEqual(v_story['items'][0]['grade'], v_forge['items'][0]['grade'])
            self.assertEqual(v_story['items'][0]['wardrobe']['slot'], v_forge['items'][0]['wardrobe']['slot'])
            self.assertEqual(v_story['items'][0]['giftable'], v_forge['items'][0]['giftable'])
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_03_same_name_instances_48_wardrobe_cap_and_30_shelf_overflow(self):
        """Same-name distinct sources survive reload; 48-item wardrobe cap blocks 49th without data loss; full shelf stages proposals."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            # 1) Same name with two distinct source_item_ids survives add & normalize_state without merging!
            g1 = ic.add_owned_wardrobe_item(st, '徐念薇', {
                'id': 'ITEM-001', 'name': '象牙白真丝薄纱长手套', 'desc': '原版',
                'wardrobe': {'slot': 'waist_hand', 'layer': 'accessory', 'boldness': 1},
            })
            g2 = ic.add_owned_wardrobe_item(st, '徐念薇', {
                'id': 'ITEM-002', 'name': '象牙白真丝薄纱长手套', 'desc': '改色版',
                'wardrobe': {'slot': 'waist_hand', 'layer': 'accessory', 'boldness': 1},
            })
            self.assertNotEqual(g1['id'], g2['id'])
            reloaded = save_store.normalize_state(copy.deepcopy(st))
            self.assertEqual(len(reloaded['intimate']['wardrobe']['徐念薇']['owned']), 2)

            # 2) Legacy save with 50 items reloads cleanly with zero silent truncation
            for idx in range(3, 51):
                ic.add_owned_wardrobe_item(st, '沈知韫', {
                    'id': f'ITEM-{idx:03d}', 'name': f'测试丝袜{idx}',
                    'wardrobe': {'slot': 'legs', 'layer': 'under', 'boldness': 1},
                })
            reloaded_50 = save_store.normalize_state(copy.deepcopy(st))
            self.assertEqual(len(reloaded_50['intimate']['wardrobe']['沈知韫']['owned']), 48)
            # Add 2 more to simulate pre-existing 50-item legacy save
            st['intimate']['wardrobe']['沈知韫']['owned'].append(save_store.normalize_wardrobe_owned_item({
                'id': 'WD-LEGACY-49', 'source_item_id': 'ITEM-949', 'name': '旧档第49件丝袜',
                'wardrobe': {'slot': 'legs', 'layer': 'under', 'boldness': 1},
            }))
            reloaded_over = save_store.normalize_state(copy.deepcopy(st))
            self.assertEqual(len(reloaded_over['intimate']['wardrobe']['沈知韫']['owned']), 49, 'Over-limit legacy save must remain lossless')

            # 3) Attempting to gift another wearable when heroine already has 48 items blocks transfer & keeps item in bag!
            st_cap = save_store.default_state()
            st_cap['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '在家'}
            st_cap['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '在家'}
            for idx in range(1, 49):
                ic.add_owned_wardrobe_item(st_cap, '沈知韫', {
                    'id': f'ITEM-C{idx:03d}', 'name': f'存货丝袜{idx}',
                    'wardrobe': {'slot': 'legs', 'layer': 'under', 'boldness': 1},
                })
            st_cap['items']['active'] = [save_store.normalize_item_dict({
                'id': 'ITEM-049', 'name': '第49双丝袜', 'desc': '新买丝袜',
                'giftable': True, 'usage_mode': 'gift', 'quantity': 1, 'status': '仓库中',
                'wardrobe': {'slot': 'legs', 'layer': 'under', 'boldness': 1},
            })]
            save_store.save_bundle(ws, st_cap, ly)
            files_cap = {
                rr.FILES[0]: (ws / rr.FILES[0]).read_bytes(),
                rr.FILES[1]: (ws / rr.FILES[1]).read_bytes(),
                '存档/save_state.json': (ws / '存档/save_state.json').read_bytes(),
            }
            with self.assertRaises(rr.RoundError) as cap_err:
                ir.operation(ws, files_cap, {'code': 'transfer_item', 'item_id': 'ITEM-049', 'recipient': '沈知韫', 'quantity': 1}, explicit=True)
            self.assertIn('私人衣橱已满', str(cap_err.exception))

            engine_cap = rr._engine(ws, ws)
            res_full = engine_cap.apply_interaction_operation({'code': 'transfer_item', 'item_id': 'ITEM-049', 'recipient': '沈知韫', 'quantity': 1})
            self.assertTrue(res_full.get('wardrobe_full'))
            st_after_full, _, _ = save_store.load_bundle(ws)
            self.assertEqual(len(st_after_full['items']['active']), 1, 'Item must stay in bag when closet is full')
            self.assertEqual(len(st_after_full['intimate']['wardrobe']['沈知韫']['owned']), 48)

            # 4) In-story apply_scene_shop_adds when shelf is at 30 items stages overflow as pending_proposals (no silent eviction!)
            st_shelf = save_store.default_state()
            st_shelf['shop']['dynamic_catalog'] = [
                save_store.normalize_dynamic_shop_item({
                    'id': f'DYN-{i:03d}', 'name': f'既有定制商品{i}', 'shelf': 'concierge', 'grade': 'T1',
                    'category': 'daily', 'usage_mode': 'gift', 'price': 10, 'desc': f'既有商品说明第{i}号', 'giftable': True,
                })
                for i in range(1, 31)
            ]
            st_shelf['shop']['next_dyn_seq'] = 31
            sa_res = sp.apply_scene_shop_adds(st_shelf, ws, [{
                'name': '剧情满架新提案手帕', 'shelf': 'concierge', 'grade': 'T1', 'category': 'daily',
                'usage_mode': 'gift', 'price': 12, 'desc': '带着淡淡松木香的浅灰手帕，叠放整洁。', 'giftable': True,
            }], query='定制手帕')
            self.assertEqual(sa_res['added'], [])
            self.assertEqual(len(sa_res['pending_proposals']), 1)
            self.assertEqual(st_shelf['shop']['dynamic_catalog'][0]['name'], '既有定制商品1', 'Full shelf must NOT silently evict in-story')
            self.assertEqual(len(st_shelf['shop']['pending_restock_proposals']), 1)
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_04_frontend_batch3_contract_markers(self):
        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        css = (ROOT / 'story_client.css').read_text(encoding='utf-8')
        for marker in (
            'openShopFromWardrobe', 'returnFromShopContext', 'setWardrobePendingWear',
            'shopEntryContext', 'revise_draft_id', 'expected_price', 'confirm_replace_pinned',
            '手边已有', '另选礼物', '照这件改', '留到下次更衣', '只改这款',
        ):
            self.assertIn(marker, js, f'Missing Batch 3 JS marker: {marker}')
        for css_marker in ('.wardrobe-first-screen', '.shop-context-card', '.shop-revise-row'):
            self.assertIn(css_marker, css, f'Missing Batch 3 CSS marker: {css_marker}')


if __name__ == '__main__':
    unittest.main()

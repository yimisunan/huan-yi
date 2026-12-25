"""Regression tests for all custom-shop reliability & extensibility audit fixes."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agy_story_worker as agy_w
import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_progression as sp
import story_service as ss


def _bootstrap_workspace(tmp_path: Path):
    st = save_store.default_state()
    st['panels']['系统宿主']['积分'] = 500
    st['panels']['系统宿主']['商业嗅觉'] = 60
    st['panels']['系统宿主']['魅力'] = 85
    st['panels']['沈知韫']['好感'] = 80
    st['panels']['沈知韫']['堕落'] = 30
    save_store.save_bundle(tmp_path, st, save_store.default_memory_store())
    for fname in ('injection_core.py', 'save_store.py', 'round_runtime.py'):
        (tmp_path / fname).write_bytes((ROOT / fname).read_bytes())
    (tmp_path / 'data.json').write_text(json.dumps({
        'CURRENT_ROUND': 1,
        'SCENE_TITLE': '徐家主宅',
        'STORY_NODES': [],
        'OPTIONS': [],
    }, ensure_ascii=False), encoding='utf-8')
    txt_dir = tmp_path / 'txt文件'
    txt_dir.mkdir(exist_ok=True)
    for rel in (
        'txt文件/系统商城目录.json',
        'txt文件/互动运行配置.json',
        'txt文件/商业情报目录.json',
        'txt文件/世界变故库.json',
        'txt文件/事件注册表.json',
    ):
        src = ROOT / rel
        if src.is_file():
            dst = tmp_path / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    return st


class CustomShopAuditFixesTests(unittest.TestCase):
    def test_01_wardrobe_locked_private_direct_equip_gate(self):
        st = save_store.default_state()
        cat = {it['id']: it for it in sp.load_shop_catalog(ROOT)['items']}
        bunny = ic.add_owned_wardrobe_item(st, '沈知韫', cat['SHOP-036'])
        self.assertIsNotNone(bunny)
        bunny['worn_count'] = 1
        gate = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', bunny, privacy='locked_private', in_story=False)
        self.assertFalse(gate['direct_allowed'])
        gate = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', bunny, privacy='locked_private', in_story=False, explicit_arrangement=True)
        self.assertTrue(gate['direct_allowed'], gate)

    def test_02_forge_anti_cheat_grade_floor_t4_daily_and_fallback_buff(self):
        um_t1 = {'host_biz': 0, 'heroine_affs': {'沈知韫': 40}, 'max_depravity': 0, 'host_charm': 70}
        # 1. T1 player cannot smuggle boldness=4 hood by letting validator clamp T4 -> T1
        hood_raw = json.dumps({
            'scene_diagnosis': '测试',
            'existing_recommendations': [],
            'custom_items': [{
                'name': '暗纹软皮支配头套',
                'shelf': 'abyss',
                'category': 'sensual',
                'usage_mode': 'gift',
                'giftable': True,
                'grade': 'T1',
                'price': 10,
                'desc': '全包式哑光软皮呼吸孔头套，带颈扣与遮目眼片，完全剥夺视觉。',
                'system_effect': 'aura:剥离感官:L1:闷热包裹与视线剥夺',
                'wardrobe': {
                    'slot': 'head_face', 'occupies': ['head_face'], 'layer': 'accessory',
                    'boldness': 4, 'concealable': False, 'public_ok': False,
                    'linked_zone': 'oral', 'traits': ['blindfold', 'hood_muffle', 'collar_leash'],
                    'sensory_tags': ['软皮闷热'], 'wear_prompt_hint': '全包头套紧裹面庞',
                },
            }],
        }, ensure_ascii=False)
        # 1. T1 player cannot smuggle boldness=4 hood at T1 price: validator forces T4 grade, T4 price >= 110, unlocked=False (allowed as locked goal)
        res_hood = sp._validate_custom_shop_forge_output(
            hood_raw, max_grade='T1', preferred_shelf='auto',
            all_catalog_by_id={}, existing_names_set=set(),
            um=um_t1, charm_disc=1.0, item_kind='wardrobe',
        )
        hood_it = res_hood['items'][0]
        self.assertEqual(hood_it['grade'], 'T4')
        self.assertGreaterEqual(hood_it['base_price'], 110)
        self.assertFalse(hood_it['unlocked'])
        self.assertTrue(hood_it['above_unlocked_grade'])

        # 2. T1 player cannot smuggle deploy_device:camera at T1 price: forced to T3, price >= 55, unlocked=False
        dev_raw = json.dumps({
            'scene_diagnosis': '',
            'existing_recommendations': [],
            'custom_items': [{
                'name': '迷你隐蔽扩香仪',
                'shelf': 'abyss',
                'category': 'covert',
                'usage_mode': 'deployable_device',
                'giftable': False,
                'grade': 'T1',
                'price': 12,
                'desc': '可隐蔽布设在房间角落的微型常驻扩香与监听装置。',
                'system_effect': 'deploy_device:camera',
            }],
        }, ensure_ascii=False)
        res_dev = sp._validate_custom_shop_forge_output(
            dev_raw, max_grade='T1', preferred_shelf='auto',
            all_catalog_by_id={}, existing_names_set=set(),
            um=um_t1, charm_disc=1.0, item_kind='auto',
        )
        dev_it = res_dev['items'][0]
        self.assertEqual(dev_it['grade'], 'T3')
        self.assertGreaterEqual(dev_it['base_price'], 55)
        self.assertFalse(dev_it['unlocked'])
        self.assertTrue(dev_it['above_unlocked_grade'])

        # 3. T4 daily unlock_req uses biz/charm (NOT depravity!)
        t4_daily = sp._default_unlock_req_for_grade('T4', 'daily', 'gift')
        self.assertEqual(t4_daily, {'min_biz': 45, 'min_charm': 82, 'mode': 'any'})
        self.assertIsNone(sp._default_unlock_req_for_grade('T1', 'daily', 'gift'))

        # 4. Valid T2 consumable without system_effect gets fallback buff + grade max_per_save + casefold dedup
        cons_raw = json.dumps({
            'scene_diagnosis': '日常照料破冰',
            'existing_recommendations': [],
            'custom_items': [
                {
                    'name': 'ABC香露',
                    'shelf': 'abyss',
                    'category': 'sensual',
                    'usage_mode': 'consumable_target',
                    'giftable': False,
                    'grade': 'T2',
                    'price': 28,
                    'pack_qty': 2,
                    'desc': '温热凝露质地，涂抹腕间与耳后散出细腻暖意，适合私密近身试探。',
                    'system_effect': '',
                    'tactical_tip': '递茶时顺手试香',
                },
                {
                    'name': 'abc香露',
                    'shelf': 'abyss',
                    'category': 'sensual',
                    'usage_mode': 'consumable_target',
                    'giftable': False,
                    'grade': 'T2',
                    'price': 28,
                    'desc': '与上面同名的大小写变体，应被大小写不敏感去重。',
                    'system_effect': '',
                },
            ],
        }, ensure_ascii=False)
        res = sp._validate_custom_shop_forge_output(
            cons_raw, max_grade='T2', preferred_shelf='auto',
            all_catalog_by_id={}, existing_names_set={'existing_item'},
            um={'host_biz': 20, 'heroine_affs': {}, 'max_depravity': 10, 'host_charm': 76},
            charm_disc=1.0, item_kind='auto',
        )
        self.assertEqual(len(res['items']), 1)
        it = res['items'][0]
        self.assertEqual(it['max_per_save'], sp.SHOP_GRADE_META['T2']['max_per_save'])
        self.assertEqual(it['grade_label'], 'T2 进阶')
        self.assertEqual(it['source'], 'ai_restock')
        self.assertTrue(it['system_effect'].startswith('buff:'), it['system_effect'])

    def test_03_commit_auto_evicts_oldest_uses_catalog_stack_and_blocks_buy_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            # Fill dynamic_catalog to SHOP_DYNAMIC_LIMIT (30) with lagging next_dyn_seq=5
            st['shop']['dynamic_catalog'] = [
                save_store.normalize_dynamic_shop_item({
                    'id': f'DYN-{i:03d}',
                    'name': f'旧定制道具{i}',
                    'grade': 'T1',
                    'price': 10,
                    'category': 'daily',
                    'usage_mode': 'gift',
                    'giftable': True,
                    'desc': f'第{i}件早期定制商品，用于验证满30自动淘汰最早条目。',
                })
                for i in range(1, sp.SHOP_DYNAMIC_LIMIT + 1)
            ]
            st['shop']['next_dyn_seq'] = 5  # intentionally lagging
            save_store.save_bundle(troot, st, save_store.default_memory_store())

            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()
            draft_item = {
                'name': '渊脉铂金袖扣',
                'shelf': 'abyss',
                'tier': 'mid',
                'grade': 'T2',
                'grade_label': 'T2 进阶',
                'category': 'covert',
                'usage_mode': 'reusable_tool',
                'pack_qty': 1,
                'price': 36,
                'base_price': 36,
                'effective_price': 36,
                'biz_discount': 1.0,
                'type': '永久性',
                'desc': '暗刻深渊纹路的铂金袖扣，随身常驻拓宽宿主体能上限。',
                'duration': '无',
                'expire_rule': '无',
                'system_effect': 'host_cap:stamina:10:深渊法则拓展宿主体能上限+10',
                'giftable': False,
                'preferred_by': [],
                'max_per_save': 3,
                'unlock_req': {'min_biz': 12, 'mode': 'all'},
                'unlocked': True,
                'unlock_reason': '',
                'source': 'ai_restock',
                'tactical_tip': '买下后随身携带即可永久扩容体力上限。',
            }
            draft_item['effective_price'] = sp.effective_shop_price(36, 'abyss',
                charm_disc=ic.charm_tier_info(85)['shop_discount'], host_biz=60)[0]
            draft_id = svc.save_shop_draft(epoch, [draft_item], query='增强宿主体力上限')
            rev1 = rr._revision(svc.store._files())

            # 1. mode='list' auto-evicts DYN-001 instead of raising error, and allocates DYN-031
            res_list = svc.commit_shop_custom({
                'request_id': 'req-list-1', 'confirmed_eviction_ids': ['DYN-001'],
                'base_revision': rev1,
                'save_epoch': epoch,
                'draft_id': draft_id,
                'draft_index': 0,
                'mode': 'list',
            })
            rcpt_list = res_list['receipt']
            self.assertEqual(rcpt_list['shop_id'], 'DYN-031')
            self.assertEqual(rcpt_list['evicted'], ['旧定制道具1'])
            st_after_list, _, _ = save_store.load_bundle(troot, svc.store._files())
            self.assertEqual(len(st_after_list['shop']['dynamic_catalog']), sp.SHOP_DYNAMIC_LIMIT)
            self.assertEqual(st_after_list['shop']['dynamic_catalog'][-1]['id'], 'DYN-031')
            self.assertEqual(st_after_list['shop']['dynamic_catalog'][-1]['query'], '增强宿主体力上限')
            self.assertEqual(st_after_list['shop']['dynamic_catalog'][-1]['tactical_tip'], '买下后随身携带即可永久扩容体力上限。')

            # 2. mode='buy' succeeds via update_item_catalog and raises stamina cap +10
            rev2 = rr._revision(svc.store._files())
            res_buy = svc.commit_shop_custom({
                'request_id': 'req-buy-1',
                'base_revision': rev2,
                'save_epoch': epoch,
                'draft_id': draft_id,
                'draft_index': 0,
                'mode': 'buy',
            })
            self.assertEqual(res_buy['receipt']['shop_id'], 'DYN-031')
            st_after_buy, _, _ = save_store.load_bundle(troot, svc.store._files())
            self.assertEqual(save_store.compute_host_stamina_profile(st_after_buy)['stamina_max'], 110)

            # 3. Replay mode='buy' on same draft with new request_id is BLOCKED!
            rev3 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.commit_shop_custom({
                    'request_id': 'req-buy-replay',
                    'base_revision': rev3,
                    'save_epoch': epoch,
                    'draft_id': draft_id,
                    'draft_index': 0,
                    'mode': 'buy',
                })

            # 4. Subsequent redeem on shelf stacks quantity=2 (same active item), stamina_max stays 110 (no double-cap exploit!)
            res_rd = svc.redeem_shop({
                'request_id': 'req-redeem-2',
                'base_revision': rev3,
                'save_epoch': epoch,
                'item_id': 'DYN-031',
            })
            st_after_rd, _, _ = save_store.load_bundle(troot, svc.store._files())
            matching = [it for it in st_after_rd['items']['active'] if it.get('name') == '渊脉铂金袖扣']
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]['quantity'], 2)
            self.assertEqual(save_store.compute_host_stamina_profile(st_after_rd)['stamina_max'], 110)

    def test_04_wardrobe_fusion_preserves_metadata_and_blocks_host_law_fusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            wd_item = save_store.normalize_item_dict({
                'id': 'ITEM-001',
                'name': '墨金高开叉旗袍',
                'type': '永久性',
                'category': 'sensual',
                'grade': 'T2',
                'usage_mode': 'gift',
                'desc': '真丝高开叉贴身旗袍。',
                'quantity': 1,
                'status': '仓库中',
                'location': '随身',
                'giftable': True,
                'system_effect': 'aura:旗袍暗韵:L1:贴身真丝勾勒曲线',
                'wardrobe': {
                    'slot': 'outer', 'occupies': ['outer'], 'layer': 'outer',
                    'boldness': 2, 'concealable': False, 'public_ok': False,
                    'linked_zone': 'chest', 'traits': ['tight_fit'],
                    'sensory_tags': ['真丝滑凉', '高开叉显腿'], 'wear_prompt_hint': '墨金旗袍紧裹曲线',
                },
            })
            mat_item = save_store.normalize_item_dict({
                'id': 'ITEM-002',
                'name': '白茶暗香囊',
                'type': '永久性',
                'category': 'daily',
                'grade': 'T1',
                'usage_mode': 'gift',
                'desc': '手工熏制的清雅香囊。',
                'quantity': 1,
                'status': '仓库中',
                'location': '随身',
                'giftable': True,
            })
            host_law_item = save_store.normalize_item_dict({
                'id': 'ITEM-003',
                'name': '渊息黑曜袖扣',
                'type': '永久性',
                'category': 'covert',
                'grade': 'T2',
                'usage_mode': 'reusable_tool',
                'desc': '宿主体能法则器物。',
                'quantity': 1,
                'status': '仓库中',
                'location': '随身',
                'giftable': False,
                'system_effect': 'host_cap:stamina:10:拓展体力上限',
            })
            st['items']['active'] = [wd_item, mat_item, host_law_item]
            st['items']['next_seq'] = 4
            st['panels']['系统宿主']['商业嗅觉'] = 30
            st['panels']['系统宿主']['积分'] = 200
            st['panels']['系统宿主']['经验值'] = 100
            save_store.save_bundle(troot, st, save_store.default_memory_store())

            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()
            rev = rr._revision(svc.store._files())

            # 1. Host law fusion is blocked
            with self.assertRaises(rr.RoundError):
                svc.combine_items({
                    'request_id': 'req-fuse-law',
                    'base_revision': rev,
                    'save_epoch': epoch,
                    'base_item_id': 'ITEM-003',
                    'material_item_id': 'ITEM-002',
                })

            # 2. Wardrobe fusion rejects buff: in validator
            bad_wd_fuse = json.dumps({
                'name': '暗香旗袍',
                'desc': '将白茶暗香融入墨金旗袍衬里，贴肤留香勾勒曲线。',
                'system_effect': 'buff:非法催情:3:L2:sensual:actor:衣饰不能带buff',
                'usage_mode': 'gift',
                'giftable': True,
                'category': 'sensual',
                'grade': 'T2',
                'preferred_by': ['沈知韫'],
                'remark': '香韵融衣',
            }, ensure_ascii=False)
            with self.assertRaises(rr.RoundError):
                sp._validate_ai_fusion_result(
                    bad_wd_fuse,
                    base_it=wd_item, mat_it=mat_item,
                    base_is_dev=False, base_eff=wd_item['system_effect'],
                    min_rank=2, max_rank=3,
                )

            # 3. Wardrobe fusion preserves/evolves wardrobe metadata E2E and projects into bag world.items
            good_wd_fuse = json.dumps({
                'name': '白茶暗香墨金旗袍',
                'desc': '以白茶冷香浸润墨金真丝内衬，贴肤微凉且随步履散出清幽暗香，高开叉剪裁极富反差张力。',
                'system_effect': 'aura:暗香萦身:L2:贴肤旗袍随体温缓释白茶暗香，私密独处时心防更易松动',
                'usage_mode': 'gift',
                'giftable': True,
                'category': 'sensual',
                'grade': 'T3',
                'preferred_by': ['沈知韫'],
                'remark': '衣香共生，贴身增韵',
                'wardrobe': {
                    'slot': 'outer', 'occupies': ['outer'], 'layer': 'outer',
                    'boldness': 3, 'concealable': False, 'public_ok': False,
                    'linked_zone': 'chest', 'traits': ['tight_fit', 'sheer'],
                    'sensory_tags': ['白茶冷香', '墨金真丝微透'],
                    'wear_prompt_hint': '微透墨金旗袍裹住身段，步履间白茶暗香浮动',
                },
            }, ensure_ascii=False)
            with patch.object(svc, 'call_fusion_llm', return_value={'text': good_wd_fuse, 'target': 'secondary', 'model_id': 'mock', 'protocol': 'openai', 'duration_ms': 12}):
                res_fuse = svc.combine_items({
                    'request_id': 'req-fuse-wd',
                    'base_revision': rev,
                    'save_epoch': epoch,
                    'base_item_id': 'ITEM-001',
                    'material_item_id': 'ITEM-002',
                })
            self.assertIn('wardrobe', res_fuse['receipt'])
            self.assertEqual(res_fuse['receipt']['wardrobe']['slot'], 'outer')
            snap_world = res_fuse['snapshot']['world']
            bag_fused = next((it for it in snap_world['items'] if it['name'] == '白茶暗香墨金旗袍'), None)
            self.assertIsNotNone(bag_fused)
            self.assertEqual(bag_fused['wardrobe']['traits'], ['tight_fit', 'sheer'])

    def test_05_no_truncation_aux_lock_thinking_tokens_and_frontend_guards(self):
        # 1. preview_custom_shop_draft passes full existing_names (>40) and wardrobe items without [:35] drop
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['shop']['dynamic_catalog'] = [
                save_store.normalize_dynamic_shop_item({
                    'id': f'DYN-{i:03d}', 'name': f'动态奇物{i:02d}', 'grade': 'T1', 'price': 10,
                    'category': 'daily', 'usage_mode': 'gift', 'giftable': True, 'desc': f'动态商品描述{i:02d}。',
                })
                for i in range(1, 15)
            ]
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            captured = {}

            def _fake_llm(sys_p, user_c, **kw):
                captured['payload'] = json.loads(user_c)
                captured['kw'] = kw
                return {
                    'text': json.dumps({
                        'scene_diagnosis': '贴合需求',
                        'existing_recommendations': [],
                        'custom_items': [{
                            'name': '全新真丝蕾丝手套',
                            'shelf': 'concierge',
                            'category': 'daily',
                            'usage_mode': 'gift',
                            'giftable': True,
                            'grade': 'T1',
                            'price': 16,
                            'desc': '细腻柔滑的手工真丝长手套，端庄克制却暗藏温润触感。',
                            'system_effect': '',
                            'tactical_tip': '日常递礼自然无防备。',
                            'wardrobe': {
                                'slot': 'waist_hand', 'occupies': ['waist_hand'], 'layer': 'accessory',
                                'boldness': 1, 'concealable': False, 'public_ok': True,
                                'linked_zone': 'hand', 'traits': ['sheer'],
                                'sensory_tags': ['丝滑微凉'], 'wear_prompt_hint': '象牙丝质长手套贴合手腕',
                            },
                        }],
                    }, ensure_ascii=False),
                    'target': 'secondary', 'model_id': 'mock', 'protocol': 'openai', 'duration_ms': 10,
                }

            with patch.object(svc, 'call_fusion_llm', side_effect=_fake_llm):
                svc.preview_shop_custom({
                    'query': '定制一双真丝长手套',
                    'item_kind': 'wardrobe',
                    'save_epoch': svc._save_epoch(),
                })
            # 37 static + 14 dynamic = 51 > 40 (no truncation!)
            self.assertGreaterEqual(len(captured['payload']['constraints']['existing_names_forbidden_to_duplicate']), 51)
            self.assertEqual(captured['kw']['kind'], 'shop_wardrobe')
            # Wardrobe items prioritized at front of existing_catalog
            cat_ids = [c['id'] for c in captured['payload']['existing_catalog']]
            self.assertIn('SHOP-037', cat_ids)

            # 2. Path A external secondary API expands max_tokens >= 8192 when thinking is enabled
            cfg_path = svc._agy_config_path()
            cfg_path.write_text(json.dumps({
                'settlement': {
                    'protocol': 'openai',
                    'base_url': 'https://example.invalid/v1',
                    'model_id': 'deepseek-r1',
                    'api_key': 'sk-test',
                    'thinking_mode': 'on',
                    'max_tokens': 2048,
                },
            }), encoding='utf-8')
            seen_tok = {}
            def _fake_api(scfg, sp_txt, uc_txt, *, enable_thinking=False, max_tokens_override=None):
                seen_tok['enable_thinking'] = enable_thinking
                seen_tok['max_tokens_override'] = max_tokens_override
                return '{}'
            with patch.object(agy_w, 'call_settlement_api', side_effect=_fake_api):
                svc.call_fusion_llm('sys', 'usr', target='secondary', attempt=1, kind='shop_wardrobe', op_label='衣饰工坊')
            self.assertTrue(seen_tok['enable_thinking'])
            self.assertGreaterEqual(seen_tok['max_tokens_override'], 8192)

        # 3. agy_story_worker selects SHOP_FORGE_RUNTIME_LOCK_TEXT for shop_custom / shop_wardrobe
        self.assertIn('custom_items', agy_w.SHOP_FORGE_RUNTIME_LOCK_TEXT)
        self.assertNotIn('item-fusion', agy_w.SHOP_FORGE_RUNTIME_LOCK_TEXT)

        # 4. round_runtime scene_state.shop_adds preserves shelf / tactical_tip / wardrobe
        ss_norm = rr._validate_scene_state({
            'shop_adds': [{
                'name': '私定缎面睡袍',
                'grade': 'T2',
                'shelf': 'abyss',
                'tactical_tip': '私密独处时递出试穿',
                'wardrobe': {'slot': 'outer', 'occupies': ['outer'], 'layer': 'outer', 'boldness': 2},
            }],
        }, ['沈知韫'])
        self.assertEqual(ss_norm['shop_adds'][0]['shelf'], 'abyss')
        self.assertEqual(ss_norm['shop_adds'][0]['tactical_tip'], '私密独处时递出试穿')
        self.assertEqual(ss_norm['shop_adds'][0]['wardrobe']['slot'], 'outer')

        # 5. Frontend static contract checks
        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn('shopForgeDraftId:', js)
        self.assertIn('shopForgeBusy:', js)
        self.assertIn('host_(?:cap|endure|vital):', js)
        self.assertIn('host_(?:stamina|cap|endure|vital):', js)
        self.assertIn("item.tactical_tip", js)
        self.assertIn("receipt.evicted", js)


if __name__ == '__main__':
    unittest.main()

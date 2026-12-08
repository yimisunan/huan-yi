"""End-to-end and unit tests for Main Model item visibility, frontend-backend item ops,
Stage 2 free-text item inference, and custom shop anti-modifier guardrails."""
from pathlib import Path
import copy
import json
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from flask import Flask
import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import story_compiler as sc
import story_progression as sp
import story_service as ss
from test_dual_stage_runtime import _make_workspace, _fg_script, _settlement_payload


def _audit_for(root: Path, delivery: dict, chat_id='chat-item-1', card_id='card-item-1', stamp=200):
    outcome = {
        'type': 'committed',
        'status': 'completed',
        'userMessageTimestamp': stamp,
        'assistant': {'messageTimestamp': stamp + 10},
    }
    return {
        'api': 'Tools.Chat.sendMessageStreaming',
        'chat_id': chat_id,
        'participant_id': card_id,
        'workspace': str(root),
        'outcome': outcome,
        'snapshot_message_timestamp': stamp + 10,
        'started_at': 1000,
        'completed_at': 2000,
        'read_passes': [{
            'outcome': outcome,
            'snapshot_message_timestamp': stamp + 10,
            'tool_start': 0,
            'tool_count': 0,
            'started_at': 1000,
            'completed_at': 2000,
        }],
        'repair_keys': [],
        'tools': [],
        'delivery': {**delivery['delivery'], 'user_message_timestamp': stamp},
        'settlement_audit': {
            'function_type': 'SUMMARY',
            'model_id': 'gemini-flash',
            'fallback': False,
            'attempts': 1,
            'duration_ms': 310,
        },
    }


class ItemVisibilityAndOpsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _make_workspace(self.root)
        app = Flask(__name__)
        self.service = ss.register_story_routes(app, self.root)
        self.store = self.service.store
        self.client = app.test_client()
        self.token = self.client.get('/api/story/bridge-info').get_json()['token']
        self.cli_headers = {'X-Story-Client': '1'}
        self.wrk_headers = {'X-Story-Bridge': self.token}
        self.model = {
            'key': '["CHAT","prov","gemini-4"]',
            'function_type': 'CHAT',
            'provider_id': 'prov',
            'model_id': 'gemini-4',
            'provider_name': 'Prov',
            'pricing_configured': True,
        }
        self._stamp = 100
        self.memory_text = (self.root / rr.FILES[0]).read_text(encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def _set_host_attr(self, attr: str, val: int):
        engine = rr._engine(self.root, self.root)
        path = self.root / rr.FILES[0]
        content = path.read_text(encoding='utf-8')
        updated = engine._simulate_panel(content, {'系统宿主': {attr: val}})
        path.write_text(updated, encoding='utf-8')

    def _set_host_points(self, pts: int):
        self._set_host_attr('积分', pts)

    def _redeem_shop(self, item_id: str):
        live = self.client.get('/api/story/live').get_json()
        self._stamp += 1
        r = self.client.post('/api/story/shop/redeem', headers=self.cli_headers, json={
            'request_id': f'redeem-{self._stamp}',
            'base_revision': live['revision'],
            'save_epoch': live['save_epoch'],
            'item_id': item_id,
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def _call_delta(self, state, text='聊聊近况', *, include_full_anchor=True, prev_state_hashes=None):
        session_out = {}
        raw = sc.build_user_delta(
            self.root,
            state,
            {'text': '', 'current': None, 'index': [], 'transfers': {}, 'limits': {}},
            [],
            [],
            text,
            {'segment_id': '', 'option_id': 'CUSTOM'},
            None,
            {'raw': text, 'brackets': []},
            {'kind': 'action', 'cost': 5},
            {'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'active'},
            self.memory_text,
            include_full_anchor=include_full_anchor,
            mode='dual_stream_v2',
            session_delta_out=session_out,
            prev_state_hashes=prev_state_hashes,
        )
        return json.loads(raw), session_out.get('state_hashes', {})

    def _play_all(self):
        snap = self.service.interaction_snapshot()
        p = snap['playback']
        if not p['segment_id'] or p['completed']:
            return snap
        for step in range(p['revealed'] + 1, p['total'] + 1):
            snap = self.service.playback_progress({
                'save_epoch': snap['save_epoch'],
                'segment_id': p['segment_id'],
                'revealed': step,
                'completed': False,
            })
        return self.service.playback_progress({
            'save_epoch': snap['save_epoch'],
            'segment_id': p['segment_id'],
            'revealed': p['total'],
            'completed': True,
        })

    def _run_dual_turn(self, *, option_id='BEGIN', action='继续当前剧情', operation=None,
                       fg_text=None, settlement_override=None, is_fresh=True,
                       synced_z0='', synced_z1='', last_seq=0):
        live = self.client.get('/api/story/live').get_json()
        seg_id = '' if option_id == 'BEGIN' else live['playback']['segment_id']
        self._stamp += 30
        req_id = f'item-req-{self._stamp}'
        payload = {
            'request_id': req_id,
            'base_revision': live['revision'],
            'save_epoch': live['save_epoch'],
            'entry_mode': 'live_interaction',
            'action': action,
            'selection': {'segment_id': seg_id, 'option_id': option_id},
        }
        if operation is not None:
            payload['operation'] = operation
        cr = self.client.post('/api/story/tasks', headers=self.cli_headers, json=payload)
        self.assertEqual(cr.status_code, 200, cr.get_json())
        claimed = self.client.post('/api/story/worker/claim', headers=self.wrk_headers,
                                   json={'model': self.model}).get_json()['task']
        mat_resp = self.client.post(f"/api/story/worker/{claimed['request_id']}/material",
                                    headers=self.wrk_headers, json={
                                        'lease': claimed['lease'],
                                        'chat_id': 'chat-item-1',
                                        'participant_id': 'card-item-1',
                                        'delivery_version': 2,
                                        'protocol_mode': 'dual_stream_v2',
                                        'synced_zone0_sha256': synced_z0,
                                        'synced_zone1_sha256': synced_z1,
                                        'last_committed_sequence': last_seq,
                                        'is_fresh_session': is_fresh,
                                    })
        self.assertEqual(mat_resp.status_code, 200, mat_resp.get_json())
        mat = mat_resp.get_json()
        fg = fg_text or _fg_script(speaker='沈知韫')
        cat = 'SYSTEM' if option_id == 'BEGIN' else (option_id if option_id in ('A', 'B', 'C') else 'A')
        settle = _settlement_payload(
            category=cat,
            conditions=None if cat == 'SYSTEM' else {
                'intensity': cat,
                'effective_progress': True,
                'scene': live['world']['location'],
                'npc': '沈知韫',
                'action_changed': True,
                'stress_signals': 0,
                'breakout_triggered': [],
            },
            clock_time='09:10' if option_id == 'BEGIN' else '09:25',
        )
        if settlement_override:
            for k, v in settlement_override.items():
                if k == 'resolution' and isinstance(v, dict):
                    settle['resolution'].update(v)
                else:
                    settle[k] = v
        res = self.client.post(f"/api/story/worker/{claimed['request_id']}/result",
                               headers=self.wrk_headers, json={
                                   'lease': claimed['lease'],
                                   'text': json.dumps({
                                       'dual_stage_version': 1,
                                       'foreground_text': fg,
                                       'settlement': settle,
                                   }, ensure_ascii=False),
                                   'conversation_audit': _audit_for(self.root, mat, stamp=self._stamp),
                                   'timing': {
                                       'generation_ms': 900,
                                       'settlement_ms': 350,
                                       'preflight_ms': 0,
                                       'generation_passes': 1,
                                       'settlement_passes': 1,
                                       'settlement_model_id': 'gemini-flash',
                                   },
                               }).get_json()
        return mat, res

    # 1. delivered_gifts_to_cast via real ir.view() + empty-transition diff emission
    def test_delivered_gifts_visible_via_real_view_and_clears_when_empty(self):
        self._set_host_points(80)
        catalog = sp.load_shop_catalog(self.root, optional=False)
        gift_item = next(it for it in catalog['items'] if it.get('usage_mode') == 'gift')
        gift_inv_id = self._redeem_shop(gift_item['id'])['receipt']['item_id']

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()
        op_gift = {'code': 'transfer_item', 'item_id': gift_inv_id, 'recipient': '沈知韫'}
        _, res2 = self._run_dual_turn(
            option_id='CUSTOM',
            action=f"把{gift_item['name']}送给沈知韫",
            operation=op_gift,
            fg_text=(
                '[N] 客厅里的空调风微微发凉。\n'
                f"[A:徐志北] 他拆开礼盒，把{gift_item['name']}递到沈知韫面前。\n"
                '[D:沈知韫] 怎么突然买这个……倒是很合心意，谢谢你，志北。\n'
                '---DECISION---\n'
                'PROMPT: 沈知韫收下礼物，你打算怎么接话？\n'
                'A: 笑着说顺路看到觉得很衬她。\n'
                'B: 顺势坐到她身边聊起近况。\n'
                'C: 问她今晚想吃什么。\n'
            ),
            settlement_override={'operation': op_gift},
        )
        self.assertEqual(res2['task']['status'], 'committed', res2)
        self._play_all()

        # Real ir.view() emits 'target' -> build_user_delta() must map it to delivered_gifts_to_cast with recipient + desc
        view = ir.view(self.store)
        self.assertTrue(view.get('delivered_items'), 'real ir.view() should contain delivered_items')
        self.assertEqual(view['delivered_items'][0].get('target'), '沈知韫')

        delta1, hashes1 = self._call_delta(view, '聊聊近况', include_full_anchor=True)
        gifts = delta1.get('delivered_gifts_to_cast') or []
        self.assertEqual(len(gifts), 1, delta1)
        self.assertEqual(gifts[0]['name'], gift_item['name'])
        self.assertEqual(gifts[0]['recipient'], '沈知韫')
        self.assertTrue(gifts[0].get('desc'), 'delivered gift must carry short desc')

        # Transition delivered_items from non-empty -> empty must explicitly emit []
        empty_view = copy.deepcopy(view)
        empty_view['delivered_items'] = []
        delta2, _ = self._call_delta(
            empty_view, '聊聊近况', include_full_anchor=False, prev_state_hashes=hashes1,
        )
        self.assertIn('delivered_gifts_to_cast', delta2)
        self.assertEqual(delta2['delivered_gifts_to_cast'], [])

    # 2. use_item with target='室内氛围' succeeds end-to-end and attaches buff to present heroine
    def test_use_item_indoor_atmosphere_target_e2e(self):
        self._set_host_points(80)
        catalog = sp.load_shop_catalog(self.root, optional=False)
        aroma_item = next(
            it for it in catalog['items']
            if it.get('usage_mode') == 'consumable_target'
            and ('香薰' in it.get('name', '') or '氛围' in it.get('system_effect', ''))
        )
        aroma_inv_id = self._redeem_shop(aroma_item['id'])['receipt']['item_id']

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        op = {'code': 'use_item', 'item_id': aroma_inv_id, 'target': '室内氛围'}
        mat, res = self._run_dual_turn(
            option_id='CUSTOM',
            action=f"点起{aroma_item['name']}，让室内氛围松弛下来",
            operation=op,
            fg_text=(
                f"[N] 客厅一角点起了{aroma_item['name']}，淡雅的暖香很快漫开。\n"
                '[A:沈知韫] 沈知韫嗅到空气里柔和的香气，紧绷的肩线不自觉放松了些。\n'
                '[D:沈知韫] 这香闻着挺安神，你什么时候准备的？\n'
                '---DECISION---\n'
                'PROMPT: 香气在屋内弥漫，你打算如何回应？\n'
                'A: 说是顺路挑来助眠安神的。\n'
                'B: 坐到她身旁陪她喝口温茶。\n'
                'C: 问她今天在集团是不是累着了。\n'
            ),
            settlement_override={'operation': op},
        )
        self.assertEqual(res['task']['status'], 'committed', res)
        # Check op instruction humanized (no raw buff: syntax)
        user_msg_text = mat['delivery'].get('user_message') or ''
        self.assertNotIn('buff:', user_msg_text)
        # Verify buff attached to present heroine 沈知韫 and quantity deducted
        mem_after = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        buffs = sc._parse_buffs_inline(mem_after).get('沈知韫') or []
        self.assertTrue(buffs, f'Expected aroma buff attached to 沈知韫, got {sc._parse_buffs_inline(mem_after)}')
        view_after = ir.view(self.store)
        held = next((it for it in view_after.get('items', []) if it.get('id') == aroma_inv_id), None)
        if aroma_item.get('pack_qty', 1) > 1:
            self.assertIsNotNone(held)
            self.assertEqual(int(held['quantity']), int(aroma_item['pack_qty']) - 1)

    # 3. _describe_operation_context handles use_recovery_item explicitly
    def test_use_recovery_item_operation_detail(self):
        state = {'location': '徐家主宅', 'cast': ['沈知韫']}
        bundle_state = {
            'items': {
                'active': [{
                    'id': 'SHOP-009',
                    'name': '提神黑咖精华',
                    'quantity': 3,
                    'usage_mode': 'consumable_host',
                    'desc': '高浓缩便携黑咖安瓶，入口微苦回甘，迅速驱散倦意。',
                    'system_effect': 'host_stamina:35',
                }],
                'deployed': [],
            },
        }
        detail = ir._describe_operation_context(
            {'code': 'use_recovery_item', 'item_id': 'SHOP-009'},
            state,
            bundle_state,
            '',
        )
        self.assertIsNotNone(detail)
        self.assertEqual(detail['kind'], 'use_recovery_item')
        self.assertEqual(detail['item']['name'], '提神黑咖精华')
        self.assertIn('高浓缩便携黑咖安瓶', detail['item']['desc'])
        self.assertEqual(detail['quantity_after'], 2)
        self.assertIn('严禁推进游戏时间', detail['instruction'])
        self.assertNotIn('host_stamina:', json.dumps(detail, ensure_ascii=False))

    # 4. Unified held_items on Turn 1 & Turn 2+, no raw fields / points leakage, full 150-char DYN desc
    def test_unified_held_items_human_readable_and_no_dyn_truncation(self):
        long_dyn_desc = (
            '表面是一枚复古黄铜书签，背面刻有极细的微缩花纹，夹在财务文件夹中毫不起眼；'
            '实则内嵌温敏变色涂层与隐藏磁吸夹片，可用于在对方翻阅文件时确认是否被人暗中动过手脚，'
            '同时能作为自然搭话的精致小物件送出而不引人起疑。'
        )
        self.assertGreater(len(long_dyn_desc), 100)
        self.assertLessEqual(len(long_dyn_desc), 160)
        state = {
            'location': '徐家主宅',
            'cast': ['沈知韫'],
            'presence': {'沈知韫': {'location': '徐家主宅'}, '徐志北': {'location': '徐家主宅'}},
            'panels': [
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                '[沈知韫] 好感 50 | 羞耻 100 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False',
            ],
            'items': [
                {
                    'id': 'SHOP-013',
                    'name': '冰玉冷敷按摩棒',
                    'type': '感官工具',
                    'quantity': 1,
                    'usage_mode': 'reusable_tool',
                    'giftable': False,
                    'desc': '冰凉润泽的玉石冷敷按摩器具，适合帮人舒缓肩颈与眼周疲惫。',
                    'system_effect': 'buff:冰火刺激:2:冷热交替感官放大（轻中度越界好感惩罚减半）',
                    'source': '系统商城兑换(18积分)',
                    'fields': {'id': 'SHOP-013', '来源': '系统商城兑换(18积分)', '描述': '冰凉润泽的玉石冷敷按摩器具，适合帮人舒缓肩颈与眼周疲惫。', 'extra': 'a' * 180},
                },
                {
                    'id': 'SHOP-006',
                    'name': '薰衣草温感按摩精油',
                    'type': '消耗品',
                    'quantity': 2,
                    'usage_mode': 'consumable_target',
                    'giftable': False,
                    'desc': '涂抹后掌心发热并散发清淡薰衣草香，适合肩颈或足部放松按摩。',
                    'system_effect': 'buff:温热精油:2:肌肤温热顺滑，防备感缓和（轻中度越界好感惩罚减半）',
                    'source': '系统商城兑换(12积分)',
                    'fields': {'id': 'SHOP-006', '来源': '系统商城兑换(12积分)', 'extra': 'b' * 180},
                },
                {
                    'id': 'DYN-001',
                    'name': '复古黄铜温敏书签',
                    'type': '定制道具',
                    'quantity': 1,
                    'usage_mode': 'reusable_tool',
                    'giftable': True,
                    'desc': long_dyn_desc,
                    'system_effect': '',
                    'source': '系统商城兑换(15积分)',
                    'fields': {'id': 'DYN-001', '来源': '系统商城兑换(15积分)', 'extra': 'c' * 180},
                },
            ],
            'deployed_items': [],
            'delivered_items': [],
        }

        delta1, _ = self._call_delta(state, '聊聊近况', include_full_anchor=True)
        delta2, _ = self._call_delta(state, '聊聊近况', include_full_anchor=False, prev_state_hashes={})

        for label, d in (('turn1', delta1), ('turn2', delta2)):
            self.assertIn('held_items', d, f'{label} must emit unified held_items')
            self.assertNotIn('items', d, f'{label} must not emit legacy raw items')
            dumped = json.dumps(d['held_items'], ensure_ascii=False)
            self.assertNotIn('fields', dumped)
            self.assertNotIn('系统商城兑换', dumped)
            self.assertNotIn('积分', dumped)
            self.assertNotIn('buff:', dumped)
            self.assertNotIn('好感惩罚减半', dumped)

            by_id = {x['id']: x for x in d['held_items']}
            self.assertEqual(by_id['DYN-001']['desc'], long_dyn_desc)
            self.assertIn('可反复使用不消耗', by_id['SHOP-013']['use_way'])
            self.assertIn('消耗品', by_id['SHOP-006']['use_way'])
            self.assertIn('持续2轮「温热精油」', by_id['SHOP-006'].get('effect', ''))

        raw_size = len(json.dumps(state['items'], ensure_ascii=False, separators=(',', ':')))
        new_size = len(json.dumps(delta1['held_items'], ensure_ascii=False, separators=(',', ':')))
        self.assertLess(new_size, raw_size, 'Unified held_items should stay leaner than raw items+fields')

    # 5. Deployed items include desc, humanized capability, qualitative risk, and empty transition
    def test_deployed_items_include_desc_capability_risk_and_empty_transition(self):
        state = {
            'location': '徐家主宅',
            'cast': ['沈知韫'],
            'presence': {'沈知韫': {'location': '徐家主宅'}, '徐志北': {'location': '徐家主宅'}},
            'panels': [
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                '[沈知韫] 好感 50 | 羞耻 100 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False',
            ],
            'items': [],
            'deployed_items': [
                {
                    'id': 'SHOP-015',
                    'name': '伪装插座针孔镜头',
                    'location': '徐家主宅',
                    'spot': '书桌下方墙插',
                    'desc': '外观与普通五孔插座无异，通电即可广角回传室内画面。',
                    'system_effect': 'deploy_device:camera',
                    'detected_risk': 22,
                },
                {
                    'id': 'SHOP-016',
                    'name': '纽扣微距拾音器',
                    'location': '市中心顶层公寓',
                    'spot': '沙发缝隙',
                    'desc': '米粒大小低功耗声控拾音模块，人声触发自动回传。',
                    'system_effect': 'deploy_device:audio',
                    'detected_risk': 8,
                },
            ],
            'delivered_items': [],
        }

        delta1, hashes1 = self._call_delta(state, '先坐下喝茶', include_full_anchor=True)
        here = delta1.get('deployed_items_here') or []
        remote = delta1.get('deployed_items_remote') or []
        self.assertEqual(len(here), 1)
        self.assertEqual(len(remote), 1)
        self.assertEqual(here[0]['capability'], '隐蔽广角实时画面回传')
        self.assertIn('五孔插座', here[0]['desc'])
        self.assertEqual(here[0].get('risk'), '已有一定暴露隐患')
        self.assertEqual(remote[0]['capability'], '隐蔽声控实时拾音监听')
        self.assertIn('声控拾音', remote[0]['desc'])
        self.assertNotIn('risk', remote[0])
        self.assertNotIn('deploy_device:', json.dumps(delta1, ensure_ascii=False))

        # Remove local deployed item -> Turn 2 diff must explicitly emit []
        state2 = copy.deepcopy(state)
        state2['deployed_items'] = [state['deployed_items'][1]]
        delta2, _ = self._call_delta(
            state2, '先坐下喝茶', include_full_anchor=False, prev_state_hashes=hashes1,
        )
        self.assertIn('deployed_items_here', delta2)
        self.assertEqual(delta2['deployed_items_here'], [])

    # 6. Incremental mention recall on-demand + ambiguity guard
    def test_incremental_mention_recall_on_demand(self):
        state = {
            'location': '徐家主宅',
            'cast': ['沈知韫'],
            'presence': {'沈知韫': {'location': '徐家主宅'}, '徐志北': {'location': '徐家主宅'}},
            'panels': [
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                '[沈知韫] 好感 50 | 羞耻 100 | 体力 100 | 欲望 0 | 堕落 0 | 怀孕 False',
            ],
            'items': [
                {
                    'id': 'SHOP-006',
                    'name': '薰衣草温感按摩精油',
                    'quantity': 2,
                    'usage_mode': 'consumable_target',
                    'desc': '涂抹后温热舒缓肩颈。',
                    'system_effect': 'buff:温热精油:2:肌肤温热顺滑',
                },
                {
                    'id': 'DYN-002',
                    'name': '玫瑰护手精油',
                    'quantity': 1,
                    'usage_mode': 'consumable_target',
                    'desc': '淡雅玫瑰花香护手润肤。',
                    'system_effect': '',
                },
                {
                    'id': 'SHOP-013',
                    'name': '冰玉冷敷棒',
                    'quantity': 1,
                    'usage_mode': 'reusable_tool',
                    'desc': '玉石材质，冰凉贴肤，适合冷敷眼周与颈侧。',
                    'system_effect': 'buff:冰火刺激:2:冷热交替感官放大',
                },
            ],
            'deployed_items': [
                {
                    'id': 'SHOP-015',
                    'name': '伪装插座针孔镜头',
                    'location': '徐家主宅',
                    'spot': '墙角插座',
                    'desc': '广角回传室内画面。',
                    'system_effect': 'deploy_device:camera',
                    'detected_risk': 18,
                },
            ],
            'delivered_items': [],
        }

        _, hashes1 = self._call_delta(state, '先坐下聊天', include_full_anchor=True)

        # (a) Unmentioned turn -> held_items & deployed_items_here omitted, no mentioned_items
        d_plain, _ = self._call_delta(
            state, '聊聊今晚想吃什么', include_full_anchor=False, prev_state_hashes=hashes1,
        )
        self.assertIn('held_items', d_plain.get('unchanged_from_prev_turn', []))
        self.assertIn('deployed_items_here', d_plain.get('unchanged_from_prev_turn', []))
        self.assertNotIn('mentioned_items', d_plain)

        # (b) Mentioning unique owned item -> recalled in mentioned_items with full desc
        d_held, _ = self._call_delta(
            state, '我拿出冷敷棒帮她冰敷额角', include_full_anchor=False, prev_state_hashes=hashes1,
        )
        recalled_ids = [x['id'] for x in d_held.get('mentioned_items', [])]
        self.assertEqual(recalled_ids, ['SHOP-013'])
        self.assertEqual(d_held['mentioned_items'][0]['status'], '背包持有')
        self.assertIn('冷敷眼周', d_held['mentioned_items'][0]['desc'])

        # (c) Mentioning deployed item -> recalled with deployed status & capability
        d_dep, _ = self._call_delta(
            state, '顺便扫一眼墙角的针孔镜头有没有歪', include_full_anchor=False, prev_state_hashes=hashes1,
        )
        self.assertEqual([x['id'] for x in d_dep.get('mentioned_items', [])], ['SHOP-015'])
        self.assertEqual(d_dep['mentioned_items'][0]['status'], '已部署(当前现场)')
        self.assertEqual(d_dep['mentioned_items'][0]['capability'], '隐蔽广角实时画面回传')

        # (d) Ambiguous noun ("精油" matches both SHOP-006 and DYN-002) -> surface both candidates for disambiguation instead of silent amnesia
        d_ambig, _ = self._call_delta(
            state, '我想用精油', include_full_anchor=False, prev_state_hashes=hashes1,
        )
        self.assertEqual({x['id'] for x in d_ambig.get('mentioned_items', [])}, {'SHOP-006', 'DYN-002'})

        # (e) Disambiguated phrase ("按摩精油") -> locks uniquely onto SHOP-006
        d_disambig, _ = self._call_delta(
            state, '我拿出按摩精油帮她揉揉肩', include_full_anchor=False, prev_state_hashes=hashes1,
        )
        self.assertEqual([x['id'] for x in d_disambig.get('mentioned_items', [])], ['SHOP-006'])

    # 7. Stage 2 free-text item inference (CUSTOM + normal option B) & hallucination guard
    def test_stage2_free_text_item_op_inference_and_selection_compat(self):
        self._set_host_points(120)
        self._set_host_attr('商业嗅觉', 30)
        catalog = sp.load_shop_catalog(self.root, optional=False)
        oil_cat = next(
            it for it in catalog['items']
            if it.get('usage_mode') == 'consumable_target' and '精油' in it.get('name', '')
        )
        tool_cat = next(
            it for it in catalog['items']
            if it.get('usage_mode') == 'reusable_tool'
        )
        oil_inv_id = self._redeem_shop(oil_cat['id'])['receipt']['item_id']
        tool_inv_id = self._redeem_shop(tool_cat['id'])['receipt']['item_id']

        view0 = ir.view(self.store)
        oil = next(it for it in view0['items'] if it['id'] == oil_inv_id)
        tool = next(it for it in view0['items'] if it['id'] == tool_inv_id)
        oil_qty_before = int(oil['quantity'])

        # Turn 1 BEGIN — plant option B mentioning the owned reusable tool name
        self._run_dual_turn(
            option_id='BEGIN',
            fg_text=(
                '[N] 午后阳光落在客厅地毯上，沈知韫正揉着眉心。\n'
                '[A:沈知韫] 沈知韫合上文件，略带倦意地靠在沙发背上。\n'
                '[D:沈知韫] 志北，坐吧，刚才那份报表看得眼睛发酸。\n'
                '---DECISION---\n'
                'PROMPT: 见她有些疲惫，你打算怎么做？\n'
                'A: 顺手替她倒杯温茶聊聊天。\n'
                f"B: 拿出{tool['name']}帮沈知韫舒缓疲惫。\n"
                'C: 问她今天集团的会议顺不顺利。\n'
            ),
        )
        self._play_all()

        # (a) CUSTOM free text with NO UI operation -> Stage 2 receives free_text_item_hint & emits use_item
        mat_custom, res_custom = self._run_dual_turn(
            option_id='CUSTOM',
            action='我拿出精油帮沈知韫按按脚放松一下',
            operation=None,
            fg_text=(
                '[N] 温热的香气在客厅里缓缓散开。\n'
                f"[A:徐志北] 他取来{oil['name']}在掌心搓热，蹲在沙发边替沈知韫按揉微凉的脚踝。\n"
                '[D:沈知韫] 嗯……怎么突然弄这个，温温热热的倒是很舒服。\n'
                '---DECISION---\n'
                'PROMPT: 沈知韫呼吸放慢了些，你打算如何继续？\n'
                'A: 顺着小腿力道放轻再按一会儿。\n'
                f"B: 拿出{tool['name']}帮沈知韫舒缓酸胀。\n"
                'C: 收手去洗个手，陪她说说话。\n'
            ),
            settlement_override={
                'operation': {'code': 'use_item', 'item_id': oil_inv_id, 'target': '沈知韫'},
            },
        )
        self.assertEqual(res_custom['task']['status'], 'committed', res_custom)
        s2_ctx = mat_custom['settlement_spec']['user_context']
        hint = s2_ctx.get('free_text_item_hint') or {}
        self.assertIn(oil_inv_id, [x['id'] for x in hint.get('candidates', [])])

        view_after_custom = ir.view(self.store)
        oil_after = next((it for it in view_after_custom['items'] if it['id'] == oil_inv_id), None)
        if oil_qty_before > 1:
            self.assertIsNotNone(oil_after)
            self.assertEqual(int(oil_after['quantity']), oil_qty_before - 1)
        else:
            self.assertIsNone(oil_after)
        mem_after_custom = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        buff_entries = sc._parse_buffs_inline(mem_after_custom).get('沈知韫') or []
        self.assertTrue(buff_entries, f'Expected oil buff attached to 沈知韫, got {sc._parse_buffs_inline(mem_after_custom)}')
        self._play_all()

        # (b) Normal option B (non-CUSTOM, NO UI operation) mentioning owned tool -> selection() allows Stage 2 op!
        mat_optb, res_optb = self._run_dual_turn(
            option_id='B',
            action=f"拿出{tool['name']}帮沈知韫舒缓酸胀。",
            operation=None,
            fg_text=(
                '[N] 细腻的触感贴上她的肩颈。\n'
                f"[A:徐志北] 他拿起{tool['name']}替沈知韫细细放松紧绷的肩线。\n"
                '[D:沈知韫] 嗯，这样舒服多了。\n'
                '---DECISION---\n'
                'PROMPT: 沈知韫微微睁开眼看着你，接下来？\n'
                'A: 把工具收好陪她喝茶。\n'
                'B: 顺势问她晚饭想吃什么。\n'
                'C: 聊起公司近期的安排。\n'
            ),
            settlement_override={
                'operation': {'code': 'use_item', 'item_id': tool_inv_id, 'target': '沈知韫'},
            },
        )
        self.assertEqual(res_optb['task']['status'], 'committed', res_optb)
        self.assertIn(
            tool_inv_id,
            [x['id'] for x in (mat_optb['settlement_spec']['user_context'].get('free_text_item_hint') or {}).get('candidates', [])],
        )

        # (c) Hallucination guard (explicit=False): unmentioned use_item / retrieve_item / inspect_deployed rejected
        # Redeem and deploy a real device so retrieve_item / inspect_deployed reach text-evidence check
        self._play_all()
        dev_cat = next(it for it in catalog['items'] if it.get('usage_mode') == 'deployable_device')
        dev_inv_id = self._redeem_shop(dev_cat['id'])['receipt']['item_id']
        op_dep = {'code': 'deploy_item', 'item_id': dev_inv_id, 'spot': '书桌下', 'hidden': True}
        _, res_dep = self._run_dual_turn(
            option_id='CUSTOM',
            action=f"把{dev_cat['name']}悄悄装到书桌下",
            operation=op_dep,
            fg_text=(
                '[N] 书桌下方阴影刚好遮住接口。\n'
                f"[A:徐志北] 他借俯身捡笔的动作将{dev_cat['name']}嵌进书桌下的隐蔽插座。\n"
                '[D:沈知韫] 笔掉地上了？\n'
                '---DECISION---\n'
                'PROMPT: 装置已装好，接下来？\n'
                'A: 顺口应一声坐回沙发。\n'
                'B: 倒杯水递给她。\n'
                'C: 聊起明天安排。\n'
            ),
            settlement_override={'operation': op_dep},
        )
        self.assertEqual(res_dep['task']['status'], 'committed', res_dep)

        files_now = self.store._files()
        plain_text = '窗外阳光很好，我们只是喝了口白开水聊了聊天气。'
        with self.assertRaises(rr.RoundError):
            ir.operation(self.root, files_now,
                         {'code': 'use_item', 'item_id': tool_inv_id, 'target': '沈知韫'},
                         plain_text, explicit=False)
        with self.assertRaises(rr.RoundError):
            ir.operation(self.root, files_now,
                         {'code': 'retrieve_item', 'item_id': dev_inv_id},
                         plain_text, explicit=False)
        with self.assertRaises(rr.RoundError):
            ir.operation(self.root, files_now,
                         {'code': 'inspect_deployed', 'item_id': dev_inv_id},
                         plain_text, explicit=False)

    # 8. compile_state_qualitative_brief enriches keepsakes with method label and short desc
    def test_keepsake_qualitative_brief_includes_method_and_desc(self):
        state = {
            'location': '徐家主宅',
            'cast': ['沈知韫'],
            'panels': [
                '[系统宿主] 体力 100 | 积分 50 | 经验值 0 | 魅力 50 | 商业嗅觉 50',
                '[沈知韫] 好感 55 | 羞耻 95 | 体力 95 | 欲望 10 | 堕落 0 | 怀孕 False',
            ],
            'intimate': {
                'keepsakes': [
                    {'id': 'KS-1', 'owner': '沈知韫', 'name': '真丝手帕', 'method': 'stolen', 'condition': 'fresh_warm', 'desc': '沾着淡淡冷梅香的米白真丝方巾'},
                    {'id': 'KS-2', 'owner': '沈知韫', 'name': '珍珠发簪', 'method': 'taken_intimate', 'condition': 'stained_damp', 'desc': '温润圆珠银簪，昨夜遗落枕畔'},
                    {'id': 'KS-3', 'owner': '沈知韫', 'name': '袖扣礼盒', 'method': 'gifted', 'condition': 'faded', 'desc': '亲手挑选送出的深蓝珐琅袖扣'},
                ],
            },
        }
        brief = sc.compile_state_qualitative_brief(state)
        self.assertIn('真丝手帕[暗中偷藏/', brief)
        self.assertIn('冷梅香', brief)
        self.assertIn('珍珠发簪[亲密留存/', brief)
        self.assertIn('袖扣礼盒[亲手交出/', brief)

    # 9. SHOP-014 alignment + custom item anti-modifier guardrails
    def test_shop_014_alignment_and_custom_item_anti_modifier_guard(self):
        catalog = sp.load_shop_catalog(self.root, optional=False)
        shop_014 = next(it for it in catalog['items'] if it['id'] == 'SHOP-014')
        eff = shop_014.get('system_effect', '')
        self.assertIn('防备松动与越界缓和', eff)
        self.assertNotIn('羞耻防线松动', eff)
        # Ensure engine _SENSUAL_BUFF_RE still recognizes SHOP-014 buff name/effect
        parts = eff.split(':', 3)
        self.assertTrue(ic._SENSUAL_BUFF_RE.search(parts[1]) or ic._SENSUAL_BUFF_RE.search(parts[3]))

        # Direct stat-modifier custom items MUST be rejected
        forbidden_cases = [
            ('魅惑香囊', '佩戴后直接增加好感，让对方爱上你', ''),
            ('心动糖果', '吃下后好感+20，气氛立刻升温', ''),
            ('迷迭香滴露', '使用后降低羞耻，消除一切防备', ''),
            ('好感药水', '精致小瓶装饮品，喝下后让人亲近你', ''),
            ('气场胸针', '佩戴后魅力+5，举手投足更迷人', ''),
            ('黑金盲盒', '打开后获得积分+100用于商城消费', ''),
            ('失忆喷雾', '喷洒后清零警惕，让大哥彻底忘掉怀疑', ''),
            ('超级能量液', '一口回复精力，重新精神饱满', ''),
            ('暗影吊坠', '直接加堕落，催化目标彻底沉沦', ''),
        ]
        for name, desc, syseff in forbidden_cases:
            payload = json.dumps({
                'shopkeeper_reply': '测试上架',
                'items': [{
                    'name': name,
                    'category': 'daily',
                    'usage_mode': 'gift',
                    'desc': desc,
                    'system_effect': syseff,
                    'price': 20,
                    'grade': 'T1',
                }],
            }, ensure_ascii=False)
            with self.assertRaises(rr.RoundError, msg=f'Expected rejection for {name}: {desc}') as cm:
                sp.validate_dynamic_shop_items(payload, existing_names=[], next_seq=1, query=name)
            self.assertIn('非修改器', str(cm.exception))

        # Indirect / auxiliary creative items MUST be allowed
        allowed_cases = [
            ('桂花微醺果酒', 'sensual', 'consumable_target',
             '入口清甜微醺，有助于拉近距离制造独处契机，让对方防备松动与越界缓和。',
             'buff:微醺松弛:2:酒意微醺放松防备（轻中度越界好感惩罚减半）'),
            ('手写股市复盘备忘', 'daily', 'reusable_tool',
             '整理好的南城地皮与财报关键节点策略备忘，方便在饭桌上自然切入商业话题展示眼光。',
             ''),
            ('伪装书挡微距镜头', 'covert', 'deployable_device',
             '藏在胡桃木书挡内的隐蔽监控装置，摆在书房架上不易察觉，便于掌握室内动向。',
             'deploy_device:camera'),
        ]
        for idx, (name, cat, mode, desc, syseff) in enumerate(allowed_cases, start=1):
            payload = json.dumps({
                'shopkeeper_reply': '已为您调货',
                'items': [{
                    'name': name,
                    'category': cat,
                    'usage_mode': mode,
                    'desc': desc,
                    'system_effect': syseff,
                    'price': 36,
                    'grade': 'T2',
                }],
            }, ensure_ascii=False)
            res = sp.validate_dynamic_shop_items(payload, existing_names=[], next_seq=idx, query=name)
            self.assertEqual(len(res['items']), 1, f'Expected acceptance for {name}, got {res}')
            self.assertEqual(len(res['rejected_reasons']), 0)

    # 10. Zero KV prefix drift (Zone 0 deterministic) & Stage 2 < 12,000 char budget
    def test_zero_kv_prefix_drift_and_stage2_12k_budget(self):
        z0_a = sc.build_zone0_global(self.root, mode='dual_stream_v2')
        z0_b = sc.build_zone0_global(self.root, mode='dual_stream_v2')
        self.assertEqual(z0_a, z0_b)
        self.assertNotIn('free_text_item_hint', z0_a)

        view = ir.view(self.store)
        proj = {'text': '', 'current': None, 'index': [], 'transfers': {}, 'limits': {}}
        rt = {'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'active'}
        spec = sc.build_settlement_spec(
            self.root, view, proj, '聊聊今天的安排',
            {'segment_id': '', 'option_id': 'CUSTOM'}, None,
            {'raw': '聊聊今天的安排', 'brackets': []},
            {'kind': 'action', 'cost': 5}, rt, self.memory_text, {}, {}, None,
        )
        s2_sys = spec['system_prompt']
        self.assertLess(len(s2_sys), 12000, f'Stage 2 static system_prompt exceeded 12K budget: {len(s2_sys)}')
        # shop_custom_rule & free_text_item_hint must stay out of static system_prompt (dynamic user_context only)
        self.assertNotIn('道具不是修改器铁律', s2_sys)
        self.assertNotIn('shop_custom_rule', spec['user_context'])

        spec_custom = sc.build_settlement_spec(
            self.root, view, proj, '【商城定制】想买点好东西',
            {'segment_id': '', 'option_id': 'CUSTOM'}, None,
            {'raw': '【商城定制】想买点好东西', 'brackets': []},
            {'kind': 'action', 'cost': 5}, rt, self.memory_text, {}, {}, None,
        )
        self.assertIn('shop_custom_rule', spec_custom['user_context'])
        self.assertIn('道具非修改器', spec_custom['user_context']['shop_custom_rule'])

    # 11. Real-world free-text gifting ('递到她手边'), dict allowed_ops, operation sanitizer & diagnostics log
    def test_free_text_transfer_pronoun_verb_sanitizer_and_diagnostics(self):
        import save_store
        # Move player to 苏婉青's apartment (sole heroine present) and add 手作安神香囊
        st, ly, _ = save_store.load_bundle(self.root)
        st['presence']['徐志北'] = {'location': '市中心顶层公寓', 'reason': '造访'}
        st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '常住'}
        st['items']['active'].append({
            'id': 'ITEM-010', 'name': '手作安神香囊', 'type': '永久性', 'quantity': 1,
            'status': '仓库中', 'target': '', 'usage_mode': 'passive_or_gift',
            'giftable': True, 'desc': '淡雅安神草木香囊', 'system_effect': '',
        })
        save_store.save_bundle(self.root, st, ly)
        files = self.store._files()

        # (a) Exact real-world phrasing '递到她手边' passes implicit transfer_item validation
        real_input = '笑着应下不再嘴硬，顺手从口袋里取出那枚手作安神香囊递到她手边，说自己顺路带的小玩意，晚上屋里静的时候放在枕边正好能睡得安稳。'
        op_out = ir.operation(
            self.root, files,
            {'code': 'transfer_item', 'item_id': 'ITEM-010', 'recipient': '苏婉青', 'quantity': 1},
            text=real_input, explicit=False,
        )
        self.assertEqual(op_out['code'], 'transfer_item')
        self.assertEqual(op_out['recipient'], '苏婉青')

        # (b) free_text_item_hint.allowed_ops emits actual dict objects (never prefixed strings)
        view_now = ir.view(self.store)
        hint = sc._build_free_text_item_hint(real_input, view_now, None, {'kind': 'action'})
        self.assertIsInstance(hint, dict)
        self.assertTrue(hint['candidates'])
        for op_tpl in hint['candidates'][0]['allowed_ops']:
            self.assertIsInstance(op_tpl, dict)
            self.assertIn('code', op_tpl)

        # (c) _sanitize_settlement_mechanical_noise unwraps prefixed JSON string & cleans null-like strings
        s_prefixed = {'operation': 'transfer_item{"code":"transfer_item","item_id":"ITEM-010","recipient":"苏婉青","quantity":1}'}
        notes1 = ir._sanitize_settlement_mechanical_noise(s_prefixed, {}, files, self.root)
        self.assertIsInstance(s_prefixed['operation'], dict)
        self.assertEqual(s_prefixed['operation']['code'], 'transfer_item')
        self.assertIn('operation(unwrapped_json_string)', notes1)

        s_null = {'operation': '无'}
        notes2 = ir._sanitize_settlement_mechanical_noise(s_null, {}, files, self.root)
        self.assertIsNone(s_null['operation'])
        self.assertIn('operation(empty_to_none)', notes2)

        s_list = {'operation': [{'code': 'transfer_item', 'item_id': 'ITEM-010', 'recipient': '苏婉青'}]}
        notes3 = ir._sanitize_settlement_mechanical_noise(s_list, {}, files, self.root)
        self.assertIsInstance(s_list['operation'], dict)
        self.assertIn('operation(unwrapped_single_list)', notes3)

        # (c2) Replay exact 3 Stage 2 quirks from live logs: short event groups, duplicate op item consume + item_id->id, top-level scene_state
        s_live = {
            'operation': {'code': 'transfer_item', 'item_id': 'ITEM-010', 'recipient': '苏婉青', 'quantity': 1},
            'scene_state': {'privacy': 'private_room'},
            'handoff': '',
            'resolution': {
                'category': 'B',
                'events': [
                    {'group': 'host', 'target': '系统宿主', 'tags': ['日常_温和累进'], 'evidence': 'a'},
                    {'group': 'affection', 'target': '苏婉青', 'tags': ['基础安抚'], 'evidence': 'b'},
                ],
                'items': [
                    {'entry': {'action': 'consume', 'item_id': 'ITEM-010', 'name': '手作安神香囊', 'quantity': 1}, 'evidence': 'c'},
                    {'entry': {'action': 'consume', 'name': '手作安神香囊', 'quantity': 1}, 'evidence': 'd'},
                    {'entry': {'action': 'consume', 'item_id': 'ITEM-999', 'name': '其他小物', 'quantity': 1}, 'evidence': 'e'},
                ],
            },
        }
        notes4 = ir._sanitize_settlement_mechanical_noise(s_live, {}, files, self.root)
        self.assertNotIn('scene_state', s_live)
        self.assertEqual(s_live['resolution']['scene_state'], {'privacy': 'private_room'})
        self.assertEqual([e['group'] for e in s_live['resolution']['events']], ['host_events', 'affection_events'])
        self.assertEqual(len(s_live['resolution']['items']), 1)
        self.assertEqual(s_live['resolution']['items'][0]['entry']['id'], 'ITEM-999')
        self.assertNotIn('item_id', s_live['resolution']['items'][0]['entry'])
        self.assertIn('settlement.scene_state(moved_to_resolution)', notes4)

        # (d) StoryService.record_diagnostic writes 日志/story_diagnostics.log and auto-fills location/cast even when context lacks state
        raw_dual = json.dumps({
            'dual_stage_version': 1,
            'foreground_text': '[A:徐志北] 把香囊递到她手边。',
            'settlement': {'operation': 'bad-op-str', 'handoff': '', 'resolution': {'category': 'A', 'events': []}},
        }, ensure_ascii=False)
        self.service.record_diagnostic(
            'req-diag-1', stage='stage2_settlement', status='failed',
            error='结算未通过：operation必须是对象',
            job={'action': real_input, 'has_stage1_checkpoint': True},
            context={'input': real_input},
            raw_text=raw_dual,
        )
        self.assertTrue((self.root / '日志' / 'story_diagnostics.log').is_file())
        diag = self.service.diagnostics_view(request_id='req-diag-1')
        self.assertEqual(diag['count'], 1)
        self.assertEqual(diag['entries'][0]['location'], '市中心顶层公寓')
        self.assertEqual(diag['entries'][0]['cast'], ['苏婉青'])
        self.assertIn('operation必须是对象', diag['copy_text'])
        self.assertIn('bad-op-str', diag['copy_text'])
        self.assertIn('手作安神香囊', diag['copy_text'])

        app = Flask('diag-http')
        ss.register_story_routes(app, self.root)
        r = app.test_client().get('/api/story/diagnostics?request_id=req-diag-1')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['count'], 1)


    def test_intimate_gift_state_reaction_and_rejection_loop(self):
        # 1. Foreground _describe_operation_context differentiates high-defense rejection vs yielding acceptance
        silk_item = {
            'id': 'ITEM-777', 'name': '高定超薄暗纹丝袜礼盒', 'category': 'sensual',
            'desc': '意大利工坊 8D 超薄哑光丝袜礼盒，附脚踝暗纹提花与蕾丝防滑边。',
            'quantity': 1, 'giftable': True,
        }
        tea_item = {
            'id': 'ITEM-778', 'name': '手工茉莉冷萃茶包', 'category': 'daily',
            'desc': '清淡不甜腻的日常小礼。',
            'quantity': 1, 'giftable': True,
        }
        bundle_strict = {
            'items': {'active': [silk_item, tea_item], 'deployed': []},
            'panels': {'徐念薇': {'好感': 30, '羞耻': 96, '欲望': 0, '堕落': 0, '被动': 0}},
            'npc_mind': {'徐念薇': {'resentment': 0}},
            'buffs': {},
            'intimate': {'privacy': 'locked_private'},
        }
        ctx_rej = ir._describe_operation_context(
            {'code': 'transfer_item', 'item_id': 'ITEM-777', 'recipient': '徐念薇', 'quantity': 1},
            {'cast': ['徐念薇']},
            bundle_strict,
            '',
        )
        self.assertTrue(ctx_rej['is_intimate_gift'])
        self.assertEqual(ctx_rej['tension_quadrant'], 'true_reject')
        self.assertIn('推回礼盒', ctx_rej['instruction'])
        self.assertIn('严禁强行欣然收下', ctx_rej['instruction'])

        # Daily gift to same heroine stays normal (not intimate gift)
        ctx_tea = ir._describe_operation_context(
            {'code': 'transfer_item', 'item_id': 'ITEM-778', 'recipient': '徐念薇', 'quantity': 1},
            {'cast': ['徐念薇']},
            bundle_strict,
            '',
        )
        self.assertFalse(ctx_tea['is_intimate_gift'])
        self.assertNotIn('严禁强行欣然收下', ctx_tea['instruction'])

        # Yielding heroine in private room gets positive acceptance guide
        bundle_yield = {
            'items': {'active': [silk_item], 'deployed': []},
            'panels': {'徐念薇': {'好感': 85, '羞耻': 40, '欲望': 60, '堕落': 45, '被动': 2}},
            'npc_mind': {'徐念薇': {'resentment': 0}},
            'buffs': {},
            'intimate': {'privacy': 'locked_private'},
        }
        ctx_ok = ir._describe_operation_context(
            {'code': 'transfer_item', 'item_id': 'ITEM-777', 'recipient': '徐念薇', 'quantity': 1},
            {'cast': ['徐念薇']},
            bundle_yield,
            '',
        )
        self.assertTrue(ctx_ok['is_intimate_gift'])
        self.assertEqual(ctx_ok['tension_quadrant'], 'yielding')
        self.assertIn('欣然收下', ctx_ok['instruction'])

        # 2. Dual-guard _is_transfer_gift_rejected: explicit flag, prose fallback, and coy_chars protection
        op_silk = {'code': 'transfer_item', 'item_id': 'ITEM-777', 'recipient': '徐念薇', 'quantity': 1}
        self.assertTrue(sp._is_transfer_gift_rejected(op_silk, {'gift_rejected': True}, {}, []))
        self.assertTrue(sp._is_transfer_gift_rejected(
            op_silk, {}, {},
            [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '把礼盒原封不动地推了回去，冷声道：拿回去。'}],
        ))
        # Coy acceptance must NOT be falsely treated as rejected
        self.assertFalse(sp._is_transfer_gift_rejected(
            op_silk, {}, {},
            [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '嘴上嗔怪着推了回去，耳尖却发红，最终还是收下了。'}],
            coy_chars={'徐念薇'},
        ))
        self.assertFalse(sp._is_transfer_gift_rejected(
            op_silk, {}, {},
            [{'kind': 'narration', 'speaker': '', 'text': '她微微垂眸，将丝袜礼盒轻轻接过收下。'}],
        ))

    def test_r1_r7_r8_gift_rejected_whitelist_backpack_preferred_by_and_zone0_budget(self):
        import save_store

        # R1: scene_state.gift_rejected passes validation for bool and rejects non-bool
        ok_t = rr._validate_scene_state({'gift_rejected': True}, ['沈知韫'])
        ok_f = rr._validate_scene_state({'gift_rejected': False}, ['沈知韫'])
        self.assertTrue(ok_t['gift_rejected'])
        self.assertFalse(ok_f['gift_rejected'])
        with self.assertRaises(rr.RoundError):
            rr._validate_scene_state({'gift_rejected': 'yes'}, ['沈知韫'])

        # R7: Zone 0 static prompt stays strictly under 9,000 chars
        z0 = sc.build_zone0_global(self.root, mode='dual_stream_v2')
        self.assertLess(len(z0), 9000, f'Zone 0 exceeded 9000 chars: {len(z0)}')

        # R8a: validate_dynamic_shop_items preserves valid HEROINES subset in preferred_by
        payload = json.dumps({
            'shopkeeper_reply': '已为您备货',
            'items': [{
                'name': '山茶花手工护手霜',
                'category': 'daily',
                'usage_mode': 'gift',
                'desc': '温和润手的淡雅山茶花护手霜，适合日常赠礼拉近关系。',
                'system_effect': '',
                'price': 16,
                'grade': 'T1',
                'preferred_by': ['徐念薇', '非法角色'],
            }],
        }, ensure_ascii=False)
        res = sp.validate_dynamic_shop_items(payload, existing_names=[], next_seq=1, query='护手霜')
        self.assertEqual(res['items'][0]['preferred_by'], ['徐念薇'])

        # R8b: ir.view() exposes grade and preferred_by on backpack items
        st, ly, _ = save_store.load_bundle(self.root)
        st['items']['active'].append({
            'id': 'ITEM-888', 'name': '山茶花手工护手霜', 'type': '永久性', 'quantity': 1,
            'status': '仓库中', 'target': '', 'usage_mode': 'gift', 'giftable': True,
            'grade': 'T1', 'preferred_by': ['徐念薇'], 'desc': '护手霜', 'system_effect': '',
        })
        save_store.save_bundle(self.root, st, ly)
        v = ir.view(self.store)
        it_view = next(i for i in v['items'] if i['id'] == 'ITEM-888')
        self.assertEqual(it_view.get('grade'), 'T1')
        self.assertEqual(it_view.get('preferred_by'), ['徐念薇'])

    def test_task_reward_physicalization_and_rename_item(self):
        import save_store

        # 1. Deterministic sanitizer on real-world long scene-observation strings
        samples = [
            ('厨房台面上多出来的一只素白杯垫', ''),
            ('灶台角那只素白杯垫，边角翘着，背面洇了半圈水痕', ''),
            ('一只印着灶号的小素纸包，里头裹着两小块试蒸的米糕。', ''),
        ]
        for raw_name, raw_desc in samples:
            name, desc = ic.normalize_task_reward_fields(raw_name, raw_desc, task_id='TASK-002')
            self.assertGreaterEqual(len(name), 2, (raw_name, name))
            self.assertLessEqual(len(name), 12, (raw_name, name))
            self.assertNotIn('厨房台面上', name)
            self.assertNotIn('灶台角', name)
            self.assertNotIn('。。', desc)
            self.assertNotIn('。。', name)

        # 2. Explicit 7-key item_name + item_desc through process_task_system -> claim_task_reward
        st, ly, _ = save_store.load_bundle(self.root)
        st['tasks']['pending_items'] = ['TASK-009 | 素白粗陶杯垫::一只素白粗陶杯垫，边角微翘，背面留着半圈温茶水痕 |完成回合3']
        save_store.save_bundle(self.root, st, ly)

        live = self.client.get('/api/story/live').get_json()
        self._stamp += 1
        r = self.client.post('/api/story/task/claim', headers=self.cli_headers, json={
            'request_id': f'claim-phys-{self._stamp}',
            'base_revision': live['revision'],
            'save_epoch': live['save_epoch'],
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        claimed_rcpt = r.get_json()['receipt']
        self.assertEqual(claimed_rcpt['item_name'], '素白粗陶杯垫')
        st_claimed, _, _ = save_store.load_bundle(self.root)
        claimed_item = next(it for it in st_claimed['items']['active'] if it['id'] == claimed_rcpt['item_id'])
        self.assertEqual(claimed_item['name'], '素白粗陶杯垫')
        self.assertNotIn('完成悬赏委托', claimed_item['desc'])
        self.assertNotIn('。。', claimed_item['desc'])

        # 3. Lightweight item rename (0 stamina, WAL idempotent, rejects empty/too long)
        live2 = self.client.get('/api/story/live').get_json()
        bad = self.client.post('/api/story/item/rename', headers=self.cli_headers, json={
            'request_id': f'ren-bad-{self._stamp}',
            'base_revision': live2['revision'],
            'save_epoch': live2['save_epoch'],
            'item_id': claimed_item['id'],
            'new_name': '这名字超过了十六个字的严格长度限制一定会被拦截',
        })
        self.assertEqual(bad.status_code, 400)

        ren_req = f'ren-ok-{self._stamp}'
        ok1 = self.client.post('/api/story/item/rename', headers=self.cli_headers, json={
            'request_id': ren_req,
            'base_revision': live2['revision'],
            'save_epoch': live2['save_epoch'],
            'item_id': claimed_item['id'],
            'new_name': '素白茶垫',
        })
        self.assertEqual(ok1.status_code, 200, ok1.get_json())
        self.assertEqual(ok1.get_json()['receipt']['new_name'], '素白茶垫')
        # Idempotent replay
        ok2 = self.client.post('/api/story/item/rename', headers=self.cli_headers, json={
            'request_id': ren_req,
            'base_revision': live2['revision'],
            'save_epoch': live2['save_epoch'],
            'item_id': claimed_item['id'],
            'new_name': '素白茶垫',
        })
        self.assertEqual(ok2.status_code, 200, ok2.get_json())
        self.assertTrue(ok2.get_json().get('replayed'))

    def test_item_combine_wal_and_stealth_gift_buff_inheritance(self):
        import save_store

        # Complete opening turn first so playback is ready for custom operations
        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        liner_eff = 'buff:暖沉微醺:3:L1:气味浅暖，压在安神药香下不易辨出'
        st, ly, _ = save_store.load_bundle(self.root)
        st['items']['active'].extend([
            {
                'id': 'ITEM-501', 'name': '手作安神香囊', 'type': '永久性', 'quantity': 1,
                'status': '仓库中', 'target': '', 'usage_mode': 'gift', 'giftable': True,
                'grade': 'T1', 'preferred_by': ['沈知韫'],
                'desc': '苏绣素绢缝制的安神香囊，可替换内胆。', 'system_effect': '',
            },
            {
                'id': 'ITEM-502', 'name': '替换香囊内胆·暖沉方', 'type': '消耗性', 'quantity': 2,
                'status': '仓库中', 'target': '', 'usage_mode': 'consumable_target', 'giftable': False,
                'grade': 'T2', 'preferred_by': [],
                'desc': '可塞入手作安神香囊的替换内胆，气味浅暖，压在安神药香下不易辨出。',
                'system_effect': liner_eff,
            },
            {
                'id': 'ITEM-503', 'name': '清心薄荷含片', 'type': '消耗性', 'quantity': 2,
                'status': '仓库中', 'target': '', 'usage_mode': 'consumable_host', 'giftable': False,
                'desc': '恢复体力。', 'system_effect': 'host_stamina:+15',
            },
            {
                'id': 'ITEM-504', 'name': '微型声波听诊贴片', 'type': '消耗性', 'quantity': 1,
                'status': '仓库中', 'target': '', 'usage_mode': 'deployable_device', 'giftable': False,
                'desc': '可布控窃听装置。', 'system_effect': 'deploy_device:audio',
            },
        ])
        save_store.save_bundle(self.root, st, ly)

        live = self.client.get('/api/story/live').get_json()
        # Guardrail 1: recovery item cannot fuse
        r_rec = self.client.post('/api/story/item/combine', headers=self.cli_headers, json={
            'request_id': 'comb-bad-rec',
            'base_revision': live['revision'],
            'save_epoch': live['save_epoch'],
            'base_item_id': 'ITEM-501',
            'material_item_id': 'ITEM-503',
        })
        self.assertEqual(r_rec.status_code, 400)

        # Guardrail 2: deployable_device cannot fuse into gift
        r_dev = self.client.post('/api/story/item/combine', headers=self.cli_headers, json={
            'request_id': 'comb-bad-dev',
            'base_revision': live['revision'],
            'save_epoch': live['save_epoch'],
            'base_item_id': 'ITEM-501',
            'material_item_id': 'ITEM-504',
        })
        self.assertEqual(r_dev.status_code, 400)

        # Valid fusion: gift + consumable_target -> AI-fused gift with inherited stealth buff
        llm_calls = []

        def fake_fusion_llm(sys_prompt, user_json, *, target=None, attempt=1, timeout=None):
            llm_calls.append({'target': target, 'attempt': attempt, 'user': json.loads(user_json)})
            return {
                'text': json.dumps({
                    'name': '手作安神香囊·暖沉方',
                    'desc': '素绢苏绣香囊内部暗缝双层暖沉药芯，表面清苦安神，温热贴身后才慢慢渗出微醺暖意。',
                    'system_effect': liner_eff,
                    'usage_mode': 'gift',
                    'giftable': True,
                    'category': 'sensual',
                    'grade': 'T2',
                    'preferred_by': ['沈知韫'],
                    'remark': '药香掩底，贴身缓释暖沉微醺',
                }, ensure_ascii=False),
                'target': target or 'secondary',
                'protocol': 'openai',
                'model_id': 'mock-secondary-flash',
                'duration_ms': 420,
            }

        orig_fusion_llm = self.service.call_fusion_llm
        self.service.call_fusion_llm = fake_fusion_llm
        try:
            stam_before = live['world']['progression']['stamina']
            r_ok = self.client.post('/api/story/item/combine', headers=self.cli_headers, json={
                'request_id': 'comb-sachet-1',
                'base_revision': live['revision'],
                'save_epoch': live['save_epoch'],
                'base_item_id': 'ITEM-501',
                'material_item_id': 'ITEM-502',
            })
            self.assertEqual(r_ok.status_code, 200, r_ok.get_json())
            rcpt = r_ok.get_json()['receipt']
            fused_id = rcpt['item_id']
            self.assertEqual(rcpt['item_name'], '手作安神香囊·暖沉方')
            self.assertTrue(rcpt['giftable'])
            self.assertEqual(rcpt['system_effect'], liner_eff)
            self.assertEqual(rcpt['fusion_model'], 'mock-secondary-flash')
            self.assertEqual(len(llm_calls), 1)

            live_after_comb = self.client.get('/api/story/live').get_json()
            self.assertEqual(live_after_comb['world']['progression']['stamina'], stam_before)

            # Idempotent replay returns same fused item without double-consuming or re-calling LLM
            r_rep = self.client.post('/api/story/item/combine', headers=self.cli_headers, json={
                'request_id': 'comb-sachet-1',
                'base_revision': live['revision'],
                'save_epoch': live['save_epoch'],
                'base_item_id': 'ITEM-501',
                'material_item_id': 'ITEM-502',
            })
            self.assertEqual(r_rep.status_code, 200, r_rep.get_json())
            self.assertTrue(r_rep.get_json().get('replayed'))
            self.assertEqual(len(llm_calls), 1)
        finally:
            self.service.call_fusion_llm = orig_fusion_llm

        # Verify inventory counts & frontend fused_from exposure
        v = ir.view(self.store)
        by_id = {it['id']: it for it in v['items']}
        self.assertNotIn('ITEM-501', by_id)
        self.assertEqual(by_id['ITEM-502']['quantity'], 1)
        fused = by_id[fused_id]
        self.assertEqual(fused['name'], '手作安神香囊·暖沉方')
        self.assertEqual(fused['usage_mode'], 'gift')
        self.assertEqual(fused['fused_from'], ['手作安神香囊', '替换香囊内胆·暖沉方'])

        # Verify Stage 1 operation_context stealth dark-line instruction
        st_now, _, _ = save_store.load_bundle(self.root)
        op_gift = {'code': 'transfer_item', 'item_id': fused_id, 'recipient': '沈知韫', 'quantity': 1}
        ctx = ir._describe_operation_context(op_gift, {'cast': ['沈知韫']}, st_now, '')
        self.assertIn('内藏', ctx['instruction'])

        # Rejected gift: must NOT consume fused item and must NOT trigger stealth buff
        _, res_rej = self._run_dual_turn(
            option_id='CUSTOM',
            action=f'（将改好内胆的{fused["name"]}递给沈知韫）',
            operation=op_gift,
            fg_text='[D:沈知韫]先收回去吧，我书房里香够多了。\n[A:沈知韫]她轻轻把香囊推回你手边。\n---DECISION---\nP:接下来？\nA:收起香囊\nB:换个话题\nC:顺势轻握她的手',
            settlement_override={'operation': op_gift, 'scene_state': {'gift_rejected': True}},
            is_fresh=True,
        )
        self.assertEqual(res_rej['task']['status'], 'committed', res_rej)
        self._play_all()
        st_after_rej, _, _ = save_store.load_bundle(self.root)
        self.assertTrue(any(it['id'] == fused_id for it in st_after_rej['items']['active']))
        rej_buffs = [b['name'] for b in st_after_rej.get('buffs', {}).get('沈知韫', [])]
        self.assertNotIn('暖沉微醺', rej_buffs)

        # Accepted gift: consumes fused item AND activates stealth buff:暖沉微醺 with exact 3 turns
        _, res_acc = self._run_dual_turn(
            option_id='CUSTOM',
            action=f'（把{fused["name"]}轻轻放进沈知韫掌心，说是新配的安神香）',
            operation=op_gift,
            fg_text='[D:沈知韫]有心了，这味道倒比先前的暖些。\n[A:沈知韫]她指尖摩挲着素绢香囊，收进袖袋里。\n---DECISION---\nP:接下来？\nA:陪她喝茶\nB:顺势靠近\nC:低声试探',
            settlement_override={'operation': op_gift},
            is_fresh=True,
        )
        self.assertEqual(res_acc['task']['status'], 'committed', res_acc)
        st_after_acc, _, _ = save_store.load_bundle(self.root)
        self.assertFalse(any(it['id'] == fused_id for it in st_after_acc['items']['active']))
        shen_buffs = {b['name']: b for b in st_after_acc.get('buffs', {}).get('沈知韫', [])}
        self.assertIn('暖沉微醺', shen_buffs)
        self.assertEqual(shen_buffs['暖沉微醺']['turns'], 3)

    def test_ai_fusion_new_buff_ceiling_fail_closed_and_aux_worker(self):
        import threading
        import save_store
        import round_runtime as rr

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        # Seed two plain T1 items (neither has a buff)
        st, ly, _ = save_store.load_bundle(self.root)
        st['items']['active'].extend([
            {
                'id': 'ITEM-551', 'name': '白玉檀木梳', 'type': '永久性', 'quantity': 2,
                'status': '仓库中', 'target': '', 'usage_mode': 'gift', 'giftable': True,
                'grade': 'T1', 'preferred_by': ['沈知韫'],
                'desc': '温润白玉嵌檀木的小梳，常带淡雅木香。', 'system_effect': '',
            },
            {
                'id': 'ITEM-552', 'name': '玫瑰冷萃精油', 'type': '消耗品', 'quantity': 2,
                'status': '仓库中', 'target': '', 'usage_mode': 'reusable_tool', 'giftable': False,
                'grade': 'T1', 'preferred_by': ['苏婉青'],
                'desc': '高浓度冷萃玫瑰香精，滴入木质纹理后留香持久。', 'system_effect': '',
            },
        ])
        save_store.save_bundle(self.root, st, ly)
        live = self.client.get('/api/story/live').get_json()

        orig_fusion_llm = self.service.call_fusion_llm
        try:
            # 1. Fail-closed: LLM transport error consumes ZERO materials
            def fail_llm(*args, **kwargs):
                raise rr.RoundError('副模型接口超时（未消耗材料）')

            self.service.call_fusion_llm = fail_llm
            r_fail = self.client.post('/api/story/item/combine', headers=self.cli_headers, json={
                'request_id': 'comb-fail-1',
                'base_revision': live['revision'],
                'save_epoch': live['save_epoch'],
                'base_item_id': 'ITEM-551',
                'material_item_id': 'ITEM-552',
            })
            self.assertEqual(r_fail.status_code, 400)
            st_chk, _, _ = save_store.load_bundle(self.root)
            by_id_chk = {it['id']: it for it in st_chk['items']['active']}
            self.assertEqual(by_id_chk['ITEM-551']['quantity'], 2)
            self.assertEqual(by_id_chk['ITEM-552']['quantity'], 2)

            # 2. Anti-cheat rejection on attempt 1 -> automatic retry on attempt 2 -> clamps over-tier T4/L3/4-turn down to T2/L2/3-turn
            attempts = []

            def retry_then_clamp_llm(sys_prompt, user_json, *, target=None, attempt=1, timeout=None):
                payload = json.loads(user_json)
                attempts.append((attempt, payload.get('previous_error', ''), target))
                if attempt == 1:
                    return {
                        'text': json.dumps({
                            'name': '好感暴涨木梳',
                            'desc': '使用后直接增加50点好感度的神奇木梳。',
                            'system_effect': 'buff:暗香摇曳:4:L3:令情绪悄然失守',
                            'usage_mode': 'gift',
                            'giftable': True,
                            'category': 'sensual',
                            'grade': 'T4',
                            'preferred_by': ['沈知韫', '苏婉青'],
                            'remark': '强力改制',
                        }, ensure_ascii=False),
                        'target': target or 'secondary',
                        'protocol': 'openai',
                        'model_id': 'mock-flash',
                        'duration_ms': 200,
                    }
                return {
                    'text': json.dumps({
                        'name': '浸香白玉檀梳',
                        'desc': '将冷萃玫瑰精油缓缓浸入檀木齿纹，梳发时借体温散出贴肤暗香，令对方呼吸不自觉放慢。',
                        'system_effect': 'buff:暗香摇曳:4:L3:木香裹玫瑰贴肤缓释，令心绪微乱放松防备',
                        'usage_mode': 'gift',
                        'giftable': True,
                        'category': 'sensual',
                        'grade': 'T4',
                        'preferred_by': ['沈知韫', '苏婉青'],
                        'remark': '檀纹锁香，近距缓释玫瑰暗韵',
                    }, ensure_ascii=False),
                    'target': target or 'primary',
                    'protocol': 'antigravity',
                    'model_id': 'gemini-4-neon-high',
                    'duration_ms': 650,
                }

            self.service.call_fusion_llm = retry_then_clamp_llm
            r_ok = self.client.post('/api/story/item/combine', headers=self.cli_headers, json={
                'request_id': 'comb-new-buff-1',
                'base_revision': live['revision'],
                'save_epoch': live['save_epoch'],
                'base_item_id': 'ITEM-551',
                'material_item_id': 'ITEM-552',
                'fusion_hint': '让香气藏进梳齿里，送礼时不露破绽',
                'fusion_model_target': 'primary',
            })
            self.assertEqual(r_ok.status_code, 200, r_ok.get_json())
            self.assertEqual(len(attempts), 2)
            self.assertEqual(attempts[0][0], 1)
            self.assertEqual(attempts[1][0], 2)
            self.assertIn('禁区', attempts[1][1])
            self.assertEqual(attempts[0][2], 'primary')
            rcpt = r_ok.get_json()['receipt']
            self.assertEqual(rcpt['item_name'], '浸香白玉檀梳')
            # T1 + T1 max allowed grade is T2 -> buff clamped to max 3 turns and max L2
            self.assertEqual(rcpt['grade'], 'T2')
            self.assertEqual(rcpt['system_effect'], 'buff:暗香摇曳:3:L2:木香裹玫瑰贴肤缓释，令心绪微乱放松防备')
            self.assertEqual(rcpt['fusion_target'], 'primary')
        finally:
            self.service.call_fusion_llm = orig_fusion_llm

        # 3. Verify agy-config fusion target persistence
        r_cfg = self.client.post('/api/story/agy-config', headers=self.cli_headers, json={'fusion': {'target': 'primary'}})
        self.assertEqual(r_cfg.status_code, 200, r_cfg.get_json())
        self.assertEqual(r_cfg.get_json()['fusion']['target'], 'primary')
        r_cfg2 = self.client.post('/api/story/agy-config', headers=self.cli_headers, json={'fusion': {'target': 'secondary'}})
        self.assertEqual(r_cfg2.status_code, 200, r_cfg2.get_json())
        self.assertEqual(r_cfg2.get_json()['fusion']['target'], 'secondary')

        # 4. Verify worker aux task claim / result roundtrip
        token = self.service.bridge_info()['token']
        worker_headers = {'X-Story-Bridge': token}
        result_holder = {}

        def run_dispatch():
            result_holder['res'] = self.service._dispatch_aux_to_worker(
                'item_fusion', 'secondary', 'SYS', '{"ping":1}', timeout=10.0, attempt=1
            )

        t = threading.Thread(target=run_dispatch, daemon=True)
        t.start()
        claimed = None
        for _ in range(30):
            r_claim = self.client.post('/api/story/worker/aux/claim', headers=worker_headers, json={})
            self.assertEqual(r_claim.status_code, 200)
            claimed = r_claim.get_json().get('aux_task')
            if claimed:
                break
            import time as _t
            _t.sleep(0.05)
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed['kind'], 'item_fusion')
        self.assertEqual(claimed['target'], 'secondary')
        r_sub = self.client.post(
            f"/api/story/worker/aux/{claimed['id']}/result",
            headers=worker_headers,
            json={'text': '{"ok":true}', 'model_id': 'gemini-4-carbon-low', 'protocol': 'antigravity', 'duration_ms': 123},
        )
        self.assertEqual(r_sub.status_code, 200)
        t.join(timeout=5.0)
        self.assertTrue(result_holder.get('res', {}).get('claimed'))
        self.assertEqual(result_holder['res']['text'], '{"ok":true}')
        self.assertEqual(result_holder['res']['model_id'], 'gemini-4-carbon-low')

    def test_biz_sense_midlate_pr_suppress_refill_authority_and_concierge_discount(self):
        import save_store
        import story_compiler as sc
        import round_runtime as rr

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        # 1. Zone 2 qualitative brief directives scale cleanly at 50 / 60 / 80 / 100
        st, ly, _ = save_store.load_bundle(self.root)
        st['intimate']['privacy'] = 'semi_open'
        st['panels']['系统宿主']['商业嗅觉'] = 50
        save_store.save_bundle(self.root, st, ly)
        mem50 = (self.root / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        v50 = {**ir.view(self.store), 'cast': ['沈知韫'], 'location': '公司'}
        brief50 = sc.compile_state_qualitative_brief(v50, mem50)
        self.assertNotIn('60阶清场调度权', brief50)
        self.assertNotIn('80阶资本上位者气场', brief50)

        st['panels']['系统宿主']['商业嗅觉'] = 60
        st['vigilance']['目标']['沈知韫']['警惕'] = 42
        st['vigilance']['目标']['徐志北']['警惕'] = 25
        save_store.save_bundle(self.root, st, ly)
        mem60 = (self.root / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        v60 = {**ir.view(self.store), 'cast': ['沈知韫'], 'location': '公司'}
        brief60 = sc.compile_state_qualitative_brief(v60, mem60)
        self.assertIn('60阶清场调度权', brief60)
        self.assertNotIn('80阶资本上位者气场', brief60)

        # 2. Daily PR Vigilance Suppression at biz=60 (-10), idempotent replay & same-day cap
        live60 = self.client.get('/api/story/live').get_json()
        self.assertEqual(live60['world']['intel']['pr_suppress_amount'], 10)
        self.assertFalse(live60['world']['intel']['pr_suppress_used_today'])
        r_pr = self.client.post('/api/story/intel/pr-suppress', headers=self.cli_headers, json={
            'request_id': 'pr-day1-a',
            'base_revision': live60['revision'],
            'save_epoch': live60['save_epoch'],
        })
        self.assertEqual(r_pr.status_code, 200, r_pr.get_json())
        rcpt_pr = r_pr.get_json()['receipt']
        self.assertEqual(rcpt_pr['drop_amount'], 10)
        self.assertEqual(rcpt_pr['changes']['沈知韫']['after'], 32)
        self.assertEqual(rcpt_pr['changes']['徐志北']['after'], 15)

        # Same-day second call blocked
        live_after_pr = self.client.get('/api/story/live').get_json()
        self.assertTrue(live_after_pr['world']['intel']['pr_suppress_used_today'])
        r_pr2 = self.client.post('/api/story/intel/pr-suppress', headers=self.cli_headers, json={
            'request_id': 'pr-day1-b',
            'base_revision': live_after_pr['revision'],
            'save_epoch': live_after_pr['save_epoch'],
        })
        self.assertEqual(r_pr2.status_code, 400)

        # 3. At biz=100 next day: PR suppression drops -28 AND breaks witness lock (发现 3 -> 2)
        st, ly, _ = save_store.load_bundle(self.root)
        st['panels']['系统宿主']['商业嗅觉'] = 100
        st['panels']['系统宿主']['积分'] = 500
        cur_clk = (st.setdefault('runtime', {}).get('clock') or {'day': 1, 'time': '09:00'})
        next_clk = {'day': int(cur_clk.get('day') or 1) + 1, 'time': str(cur_clk.get('time') or '09:00')}
        st['runtime']['clock'] = dict(next_clk)
        st['vigilance']['目标']['沈知韫']['警惕'] = 72
        st['vigilance']['目标']['沈知韫']['发现'] = 3
        save_store.save_bundle(self.root, st, ly)
        dj_path = self.root / 'data.json'
        if dj_path.exists():
            dj_obj = json.loads(dj_path.read_text(encoding='utf-8'))
            if isinstance(dj_obj.get('story_runtime'), dict):
                dj_obj['story_runtime']['clock'] = dict(next_clk)
                dj_path.write_text(json.dumps(dj_obj, ensure_ascii=False, indent=2), encoding='utf-8')
        mem100 = (self.root / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        v100 = {**ir.view(self.store), 'cast': ['沈知韫'], 'location': '公司'}
        brief100 = sc.compile_state_qualitative_brief(v100, mem100)
        self.assertIn('80阶资本上位者气场', brief100)
        self.assertIn('100阶继承者令箭', brief100)

        live100 = self.client.get('/api/story/live').get_json()
        self.assertEqual(live100['world']['intel']['pr_suppress_amount'], 28)
        self.assertTrue(live100['world']['intel']['pr_suppress_breaks_lock'])
        self.assertFalse(live100['world']['intel']['pr_suppress_used_today'])
        r_pr100 = self.client.post('/api/story/intel/pr-suppress', headers=self.cli_headers, json={
            'request_id': 'pr-day2-100',
            'base_revision': live100['revision'],
            'save_epoch': live100['save_epoch'],
        })
        self.assertEqual(r_pr100.status_code, 200, r_pr100.get_json())
        self.assertIn('沈知韫', r_pr100.get_json()['receipt']['lock_broken'])
        st_post100, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st_post100['vigilance']['目标']['沈知韫']['发现'], 2)
        self.assertEqual(st_post100['vigilance']['目标']['沈知韫']['警惕'], 44)

        # 4. Renewable leverage refill: blocked before one-time intel exhausted, succeeds after all 3 consumed
        live_ref = self.client.get('/api/story/live').get_json()
        r_ref_early = self.client.post('/api/story/intel/leverage-refill', headers=self.cli_headers, json={
            'request_id': 'refill-early',
            'base_revision': live_ref['revision'],
            'save_epoch': live_ref['save_epoch'],
        })
        self.assertEqual(r_ref_early.status_code, 400)

        st, ly, _ = save_store.load_bundle(self.root)
        st['intel']['held'] = []
        st['intel']['consumed'] = ['INTEL-001', 'INTEL-002', 'INTEL-003']
        st['intel']['leverage_armed'] = ''
        st['intel']['leverage_charges'] = 0
        save_store.save_bundle(self.root, st, ly)
        live_ref2 = self.client.get('/api/story/live').get_json()
        self.assertTrue(live_ref2['world']['intel']['all_catalog_consumed'])
        r_ref_ok = self.client.post('/api/story/intel/leverage-refill', headers=self.cli_headers, json={
            'request_id': 'refill-ok-1',
            'base_revision': live_ref2['revision'],
            'save_epoch': live_ref2['save_epoch'],
        })
        self.assertEqual(r_ref_ok.status_code, 200, r_ref_ok.get_json())
        self.assertEqual(r_ref_ok.get_json()['receipt']['charges'], 3)
        st_ref, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st_ref['intel']['leverage_charges'], 3)

        # 5. Concierge biz discount (0.65 at biz=100) applies to concierge shelf, NOT abyss shelf
        shop = self.client.get('/api/story/shop').get_json()
        self.assertAlmostEqual(shop['concierge_biz_discount'], 0.65, places=2)
        conc_item = next(it for it in shop['items'] if it.get('shelf') == 'concierge' and it['base_price'] >= 10)
        abyss_item = next(it for it in shop['items'] if it.get('shelf') == 'abyss' and it['base_price'] >= 10)
        self.assertLess(conc_item['effective_price'], conc_item['base_price'])
        self.assertAlmostEqual(conc_item['biz_discount'], 0.65, places=2)
        self.assertAlmostEqual(abyss_item['biz_discount'], 1.0, places=2)

        # 6. Overflow conversion at 100 cap (1:2 pts, 1:1 exp) + 100-tier affection mitigation
        engine = rr._engine(self.root, self.root)
        mem_path = str(self.root / '存档/全局记忆库.txt')
        host_out = engine.process_host_system([engine._event_tag('HOST_10')], {}, mem_path)
        self.assertEqual(host_out['商业嗅觉'], 100)
        # HOST_10 grants +8 biz; at 100 all 8 overflow -> +16 extra pts and +8 extra exp on top of base HOST_10
        self.assertGreaterEqual(host_out['积分'] - 500, 16)

        # Cross-boundary affection drop is smaller at biz=100 than biz=0
        aff_low = engine.process_affection_system(
            {}, {'沈知韫': [engine._event_tag('SHAME_03')]}, mem_path, host_biz=0,
        )
        aff_hi = engine.process_affection_system(
            {}, {'沈知韫': [engine._event_tag('SHAME_03')]}, mem_path, host_biz=100,
        )
        self.assertGreater(aff_hi['沈知韫'], aff_low['沈知韫'])

    def test_multi_quantity_use_item_and_recovery_capping(self):
        import save_store

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        st, ly, _ = save_store.load_bundle(self.root)
        st['items']['active'].extend([
            {
                'id': 'ITEM-601', 'name': '暖沉熏香片', 'type': '消耗性', 'quantity': 3,
                'status': '仓库中', 'target': '', 'usage_mode': 'consumable_target', 'giftable': False,
                'desc': '点燃后令室内气味柔和放松。', 'system_effect': 'buff:暖沉微醺:3:L1:气味柔和放松',
            },
            {
                'id': 'ITEM-602', 'name': '参茶含片', 'type': '消耗性', 'quantity': 3,
                'status': '仓库中', 'target': '', 'usage_mode': 'consumable_host', 'giftable': False,
                'desc': '快速恢复宿主体力。', 'system_effect': 'host_stamina:10',
            },
        ])
        save_store.save_bundle(self.root, st, ly)

        # 1. Multi-quantity use_item (qty=2): consumes 2 and stacks buff duration capped at 4
        op_use2 = {'code': 'use_item', 'item_id': 'ITEM-601', 'target': '沈知韫', 'quantity': 2}
        _, res_use = self._run_dual_turn(
            option_id='CUSTOM',
            action='（连点两片暖沉熏香片，让室内香气更沉稳）',
            operation=op_use2,
            settlement_override={'operation': op_use2},
            is_fresh=True,
        )
        self.assertEqual(res_use['task']['status'], 'committed', res_use)
        self._play_all()
        st_u, _, _ = save_store.load_bundle(self.root)
        it_601 = next(it for it in st_u['items']['active'] if it['id'] == 'ITEM-601')
        self.assertEqual(it_601['quantity'], 1)
        u_buffs = {b['name']: b for b in st_u.get('buffs', {}).get('沈知韫', [])}
        self.assertEqual(u_buffs['暖沉微醺']['turns'], 4)

        # 2. Recovery capping: when stamina=90 (room=10), requesting qty=3 caps to actual qty=1
        st_u['panels']['系统宿主']['体力'] = 90
        st_u['runtime']['item_recovered'] = 0
        save_store.save_bundle(self.root, st_u, ly)
        files = self.store._files()
        q1 = sp.item_quote(self.root, files, 'ITEM-602', quantity=3)
        self.assertEqual(q1['quantity'], 1)
        self.assertEqual(q1['recovery'], 10)

        # 3. Multi-quantity recovery execution (fast-path deterministic commit, 0 LLM calls):
        #    stamina=50, qty=2 -> restores 20, consumes 2, 0 stamina cost
        st_u['panels']['系统宿主']['体力'] = 50
        st_u['runtime']['item_recovered'] = 0
        save_store.save_bundle(self.root, st_u, ly)
        live_rec = self.client.get('/api/story/live').get_json()
        self._stamp += 30
        op_rec2 = {'code': 'use_recovery_item', 'item_id': 'ITEM-602', 'quantity': 2}
        r_rec = self.client.post('/api/story/tasks', headers=self.cli_headers, json={
            'request_id': f'item-rec-{self._stamp}',
            'base_revision': live_rec['revision'],
            'save_epoch': live_rec['save_epoch'],
            'entry_mode': 'live_interaction',
            'action': '使用恢复道具 ITEM-602 ×2',
            'selection': {'segment_id': live_rec['playback']['segment_id'], 'option_id': 'CUSTOM'},
            'operation': op_rec2,
        })
        self.assertEqual(r_rec.status_code, 200, r_rec.get_json())
        self.assertEqual(r_rec.get_json()['task']['status'], 'committed', r_rec.get_json())
        st_r, _, _ = save_store.load_bundle(self.root)
        it_602 = next(it for it in st_r['items']['active'] if it['id'] == 'ITEM-602')
        self.assertEqual(it_602['quantity'], 1)
        self.assertEqual(st_r['panels']['系统宿主']['体力'], 70)

    def test_batch_item_actions_e2e_and_guardrails(self):
        import save_store

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        st, ly, _ = save_store.load_bundle(self.root)
        st['items']['active'].extend([
            {
                'id': 'ITEM-701', 'name': '碧螺春礼盒', 'type': '永久性', 'quantity': 1,
                'status': '仓库中', 'target': '', 'usage_mode': 'gift', 'giftable': True,
                'grade': 'T2', 'preferred_by': ['沈知韫'],
                'desc': '沈知韫偏爱的清香新茶。', 'system_effect': '',
            },
            {
                'id': 'ITEM-702', 'name': '白玉镇纸', 'type': '永久性', 'quantity': 1,
                'status': '仓库中', 'target': '', 'usage_mode': 'gift', 'giftable': True,
                'grade': 'T2', 'preferred_by': ['沈知韫'],
                'desc': '温润素雅的书房镇纸。', 'system_effect': '',
            },
            {
                'id': 'ITEM-703', 'name': '安神香烛', 'type': '消耗性', 'quantity': 1,
                'status': '仓库中', 'target': '', 'usage_mode': 'consumable_target', 'giftable': False,
                'desc': '室内安神香烛。', 'system_effect': 'buff:凝神安香:2:L1:室内安神静气',
            },
        ])
        st['panels']['沈知韫']['好感'] = 50
        st['npc_mind']['沈知韫']['resentment'] = 20
        save_store.save_bundle(self.root, st, ly)

        # Guardrail 1: >4 actions rejected
        with self.assertRaises(rr.RoundError):
            ir.operation(self.root, self.store._files(), {
                'code': 'batch_item_actions',
                'actions': [
                    {'code': 'transfer_item', 'item_id': 'ITEM-701', 'recipient': '沈知韫', 'quantity': 1},
                ] * 5,
            })

        # Guardrail 2: cumulative stock overflow rejected (ITEM-701 only has qty=1)
        with self.assertRaises(rr.RoundError):
            ir.operation(self.root, self.store._files(), {
                'code': 'batch_item_actions',
                'actions': [
                    {'code': 'transfer_item', 'item_id': 'ITEM-701', 'recipient': '沈知韫', 'quantity': 1},
                    {'code': 'transfer_item', 'item_id': 'ITEM-701', 'recipient': '沈知韫', 'quantity': 1},
                ],
            })

        # Valid 3-action batch: 2 preferred gifts to 沈知韫 + 1 use_item in 1 turn
        op_batch = {
            'code': 'batch_item_actions',
            'actions': [
                {'code': 'transfer_item', 'item_id': 'ITEM-701', 'recipient': '沈知韫', 'quantity': 1},
                {'code': 'transfer_item', 'item_id': 'ITEM-702', 'recipient': '沈知韫', 'quantity': 1},
                {'code': 'use_item', 'item_id': 'ITEM-703', 'target': '沈知韫', 'quantity': 1},
            ],
        }
        _, res_batch = self._run_dual_turn(
            option_id='CUSTOM',
            action='（将碧螺春礼盒与白玉镇纸一并摆在茶几上送给沈知韫，并顺手点起安神香烛）',
            operation=op_batch,
            fg_text='[D:沈知韫]怎么一口气备了两样，倒费心了。\n[A:沈知韫]她含笑收下茶盒与镇纸，室内的香烛气味也渐渐散开。\n---DECISION---\nP:接下来？\nA:陪她泡茶\nB:顺势坐近些\nC:轻搭她的肩',
            settlement_override={'operation': op_batch},
            is_fresh=True,
        )
        self.assertEqual(res_batch['task']['status'], 'committed', res_batch)
        st_b, _, _ = save_store.load_bundle(self.root)
        active_ids = {it['id'] for it in st_b['items']['active']}
        self.assertNotIn('ITEM-701', active_ids)
        self.assertNotIn('ITEM-702', active_ids)
        self.assertNotIn('ITEM-703', active_ids)
        # Preferred-gift cap per recipient per turn: max +3 aff (2+2 capped to 3)
        # and max -4 gift resentment drop (plus -8 normal A-turn heal => 20 - 8 - 4 = 8, NOT uncapped 6)
        self.assertEqual(st_b['panels']['沈知韫']['好感'], 53)
        self.assertEqual(st_b['npc_mind']['沈知韫']['resentment'], 8)
        b_buffs = {b['name']: b for b in st_b.get('buffs', {}).get('沈知韫', [])}
        self.assertIn('凝神安香', b_buffs)

    def test_premature_item_use_guard_and_stage2_self_healing(self):
        import save_store

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        # Replicate real-world 存档.zip state: player just redeemed SHOP-009 热感幽兰按摩精油 ×3
        st, ly, _ = save_store.load_bundle(self.root)
        st['items']['active'].append({
            'id': 'ITEM-805', 'name': '热感幽兰按摩精油', 'type': '临时性（消耗品）', 'quantity': 3,
            'status': '仓库中', 'target': '未使用', 'usage_mode': 'consumable_target', 'giftable': False,
            'grade': 'T1', 'desc': '入肤即微微生热的冷压幽兰与甜杏仁按摩油，一盒3份；揉按足弓时顺滑生热。',
            'system_effect': 'buff:温热精油:2:L1:触感升温与按摩破冰',
        })
        save_store.save_bundle(self.root, st, ly)

        view_now = ir.view(self.store)
        mem_txt = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        echoes = [{'kind': 'shop_redeemed', 'summary': '商城兑换「热感幽兰按摩精油」×3（-10积分，ITEM-805）'}]

        # 1. Zone 2 injects held_items_guard & milestone_echo dormancy lock when player does NOT name the item
        delta_unreq = json.loads(sc.build_user_delta(
            self.root, view_now, {'text': '', 'current': None, 'index': [], 'transfers': {}, 'limits': {}},
            [], [], '手不放，从脚背继续轻揉上脚踝和小腿肚', {'segment_id': '', 'option_id': 'CUSTOM'},
            None, None, {'before': 80, 'reserved': 8},
            {'clock': {'day': 1, 'time': '20:48'}, 'memory_round': 1, 'phase': 'ready'},
            mem_txt, include_full_anchor=False, mode='dual_stream_v2', pending_echoes=echoes,
        ))
        self.assertIn('held_items_guard', delta_unreq)
        self.assertIn('静置', delta_unreq['held_items_guard'])
        self.assertIn('严禁在本幕擅自掏出', delta_unreq['milestone_echo']['rule'])

        # When player DOES name the oil in free text, held_items_guard is lifted
        delta_req = json.loads(sc.build_user_delta(
            self.root, view_now, {'text': '', 'current': None, 'index': [], 'transfers': {}, 'limits': {}},
            [], [], '从口袋摸出热感幽兰按摩精油倒在掌心抹上她足背', {'segment_id': '', 'option_id': 'CUSTOM'},
            None, None, {'before': 80, 'reserved': 8},
            {'clock': {'day': 1, 'time': '20:48'}, 'memory_round': 1, 'phase': 'ready'},
            mem_txt, include_full_anchor=False, mode='dual_stream_v2', pending_echoes=echoes,
        ))
        self.assertNotIn('held_items_guard', delta_req)

        # 2. Full dual-stage self-healing: player did NOT ask for oil, but Stage 1 hallucinated it and Stage 2
        #    erroneously emitted use_item + resolution.items consume -> MUST commit cleanly without crashing or consuming!
        _, res_healed = self._run_dual_turn(
            option_id='CUSTOM',
            action='手不放，从脚背继续轻揉上脚踝和小腿肚',
            operation=None,
            fg_text='[A:徐志北] 你顺手从兜里摸出热感幽兰按摩精油抹在她足背揉按。\n[D:沈知韫] [tight, breathless] 别乱按……\n---DECISION---\nP:接下来？\nA:放开她的脚\nB:顺着小腿继续揉\nC:顺势把她拉近',
            settlement_override={
                'operation': {'code': 'use_item', 'item_id': 'ITEM-805', 'target': '沈知韫'},
                'resolution': {
                    'items': [{
                        'entry': {'action': 'consume', 'id': 'ITEM-805', 'name': '热感幽兰按摩精油', 'quantity': 1},
                        'evidence': '你顺手从兜里摸出热感幽兰按摩精油抹在她足背揉按。',
                    }],
                },
            },
            is_fresh=True,
        )
        self.assertEqual(res_healed['task']['status'], 'committed', res_healed)
        self._play_all()
        st_after_heal, _, _ = save_store.load_bundle(self.root)
        oil_after_heal = next(it for it in st_after_heal['items']['active'] if it['id'] == 'ITEM-805')
        self.assertEqual(oil_after_heal['quantity'], 3)
        self.assertNotIn('温热精油', [b['name'] for b in st_after_heal.get('buffs', {}).get('沈知韫', [])])

        # 3. Genuine free-text usage when player explicitly names the oil STILL consumes 1 and applies buff normally
        _, res_legit = self._run_dual_turn(
            option_id='CUSTOM',
            action='从口袋拿出热感幽兰按摩精油，倒在掌心替沈知韫细细揉按足背',
            operation=None,
            fg_text='[A:徐志北] 你拧开热感幽兰按摩精油倒在掌心，温热油液顺着她雪白足背化开。\n[D:沈知韫] [shaky breath] 怎么热热的……\n---DECISION---\nP:接下来？\nA:替她擦净\nB:顺着足弓慢揉\nC:顺势压近膝弯',
            settlement_override={
                'operation': {'code': 'use_item', 'item_id': 'ITEM-805', 'target': '沈知韫'},
            },
            is_fresh=True,
        )
        self.assertEqual(res_legit['task']['status'], 'committed', res_legit)
        st_after_legit, _, _ = save_store.load_bundle(self.root)
        oil_after_legit = next(it for it in st_after_legit['items']['active'] if it['id'] == 'ITEM-805')
        self.assertEqual(oil_after_legit['quantity'], 2)
        self.assertIn('温热精油', [b['name'] for b in st_after_legit.get('buffs', {}).get('沈知韫', [])])

    def test_zero_turn_scene_aware_shop_forge_and_permanent_aura_fusion(self):
        """Zero-turn scene-aware Shop Forge (Scheme B) + permanent aura/aroma fusion without fake turn timers."""
        from unittest import mock
        import save_store
        import interaction_runtime as ir
        import story_compiler as sc
        import round_runtime as rr

        self._run_dual_turn(option_id='BEGIN')
        self._play_all()

        # Seed points, high enough unlock metrics, and two fusion materials
        st, ly, _ = save_store.load_bundle(self.root)
        st['panels']['系统宿主']['积分'] = 200
        st['panels']['系统宿主']['商业嗅觉'] = 65
        st['panels']['系统宿主']['魅力'] = 80
        st['panels']['沈知韫']['堕落'] = 30
        st['items']['active'].extend([
            {
                'id': 'ITEM-910', 'name': '《静物光影》限量画册', 'type': '永久性', 'category': 'daily',
                'grade': 'T2', 'usage_mode': 'gift', 'giftable': True, 'quantity': 1, 'status': '仓库中',
                'desc': '海外艺廊限量精装画册。', 'system_effect': '', 'preferred_by': ['徐念薇'],
            },
            {
                'id': 'ITEM-911', 'name': '白麝香雪松冷萃蜡片', 'type': '消耗品', 'category': 'sensual',
                'grade': 'T2', 'usage_mode': 'consumable_target', 'giftable': False, 'quantity': 2, 'status': '仓库中',
                'desc': '体温轻暖即散淡雅暖调麝香。', 'system_effect': 'buff:余香微醺:2:L1:暖调麝香轻抚心神',
                'preferred_by': [],
            },
        ])
        save_store.save_bundle(self.root, st, ly)
        live0 = self.client.get('/api/story/live').get_json()
        stamina_before = live0['world']['progression']['stamina']
        action_before = live0['world']['progression'].get('action_index', 0)

        # 1. Zero-turn Scene-Aware Shop Forge preview ("有没有帮我解决眼前这件事的道具？")
        captured_user_payloads = []
        mock_forge_reply = {
            'text': json.dumps({
                'scene_diagnosis': '当前处于半公开僵局，急需既可隔绝声响又可常置身边持续缓和防线的奇物。',
                'existing_recommendations': [
                    {'item_id': 'SHOP-024', 'reason': '目录现成的无声结界薄片能立刻吞噬近距声响，解燃眉之急。'}
                ],
                'custom_items': [
                    {
                        'name': '缄默琥珀领针',
                        'shelf': 'abyss',
                        'category': 'sensual',
                        'usage_mode': 'reusable_tool',
                        'giftable': False,
                        'grade': 'T3',
                        'price': 68,
                        'pack_qty': 1,
                        'desc': '伪装成复古琥珀西装领针的深渊静谧器物，佩戴在身即持续散发微醺松弛气场，贴近时无声压下拘谨与防备。',
                        'system_effect': 'aura:琥珀微醺:L2:随身常驻微醺气场，长期缓和防备与感官拘谨',
                        'preferred_by': ['沈知韫'],
                        'tactical_tip': '直接买下随身持有即永久生效，靠近沈知韫低声商谈时顺势拉近距离。',
                    }
                ],
            }, ensure_ascii=False),
            'target': 'secondary',
            'protocol': 'openai',
            'model_id': 'mock-secondary',
            'duration_ms': 420,
        }

        def fake_call_llm(sys_p, user_p, **kwargs):
            captured_user_payloads.append(json.loads(user_p))
            return mock_forge_reply

        with mock.patch.object(self.service, 'call_fusion_llm', side_effect=fake_call_llm):
            r_draft = self.client.post('/api/story/shop/custom-draft', headers=self.cli_headers, json={
                'query': '有没有帮我解决眼前这件事的道具？',
                'include_scene_context': True,
                'preferred_shelf': 'auto',
                'model_target': 'secondary',
                'save_epoch': live0['save_epoch'],
            })
        self.assertEqual(r_draft.status_code, 200, r_draft.get_json())
        dj = r_draft.get_json()
        self.assertIn('scene_context', captured_user_payloads[0])
        self.assertTrue(captured_user_payloads[0]['scene_context'].get('location'))
        self.assertEqual(dj['existing_recommendations'][0]['item_id'], 'SHOP-024')
        self.assertEqual(len(dj['items']), 1)
        self.assertEqual(dj['items'][0]['type'], '永久性')
        self.assertEqual(dj['items'][0]['system_effect'], 'aura:琥珀微醺:L2:随身常驻微醺气场，长期缓和防备与感官拘谨')
        draft_id = dj['draft_id']

        # 2. Commit draft with mode='buy' -> zero turn, zero stamina, atomic deduction + straight into active bag!
        r_buy = self.client.post('/api/story/shop/custom-commit', headers=self.cli_headers, json={
            'request_id': 'forge-buy-1',
            'base_revision': live0['revision'],
            'save_epoch': live0['save_epoch'],
            'draft_id': draft_id,
            'draft_index': 0,
            'mode': 'buy',
        })
        self.assertEqual(r_buy.status_code, 200, r_buy.get_json())
        rcpt_buy = r_buy.get_json()['receipt']
        self.assertEqual(rcpt_buy['kind'], 'shop_custom_buy')
        self.assertEqual(rcpt_buy['item_name'], '缄默琥珀领针')
        self.assertEqual(rcpt_buy['location_label'], '委托·行囊 → 随身仓库')
        self.assertTrue(rcpt_buy['tactical_tip'])
        self.assertLess(rcpt_buy['points_after'], 200)

        live_after_buy = self.client.get('/api/story/live').get_json()
        self.assertEqual(live_after_buy['world']['progression']['stamina'], stamina_before)
        self.assertEqual(live_after_buy['world']['progression'].get('action_index', 0), action_before)

        # 3. AI Fusion of artbook + scented wax -> permanent aura keepsake (NO fake turn timer, type='永久性')
        mock_fuse_aura = {
            'text': json.dumps({
                'name': '温蜡秘香版《静物光影》',
                'desc': '将白麝香与雪松蜡脂冷萃浸入亚麻书脊与画页夹层，常置手边即随体温与翻阅长期唤醒暗香余韵。',
                'system_effect': 'aura:余香暗涌:L2:常置手边长期散发暖调麝香，潜移默化缓和戒备与躁动感官',
                'usage_mode': 'gift',
                'giftable': True,
                'category': 'sensual',
                'grade': 'T3',
                'preferred_by': ['徐念薇'],
                'remark': '冷萃蜡香封入精装画册书脊，常置手边永久生效',
            }, ensure_ascii=False),
            'target': 'secondary',
            'protocol': 'openai',
            'model_id': 'mock-secondary',
            'duration_ms': 380,
        }
        with mock.patch.object(self.service, 'call_fusion_llm', return_value=mock_fuse_aura):
            r_fuse = self.client.post('/api/story/item/combine', headers=self.cli_headers, json={
                'request_id': 'fuse-aura-book',
                'base_revision': live_after_buy['revision'],
                'save_epoch': live_after_buy['save_epoch'],
                'base_item_id': 'ITEM-910',
                'material_item_id': 'ITEM-911',
            })
        self.assertEqual(r_fuse.status_code, 200, r_fuse.get_json())
        rcpt_f = r_fuse.get_json()['receipt']
        self.assertEqual(rcpt_f['location_label'], '委托·行囊 → 随身仓库')
        self.assertEqual(rcpt_f['system_effect'], 'aura:余香暗涌:L2:常置手边长期散发暖调麝香，潜移默化缓和戒备与躁动感官')
        st_f, ly_f, _ = save_store.load_bundle(self.root)
        fused_book = next(it for it in st_f['items']['active'] if it['name'] == '温蜡秘香版《静物光影》')
        self.assertEqual(fused_book['type'], '永久性')
        self.assertIsNone(fused_book['remaining_turns'])

        # 4. Once delivered to 徐念薇, permanent L2 aura activates in injection_core & Zone 2 qualitative brief
        st_f['items']['delivered'].insert(0, {**fused_book, 'status': '已交付', 'target': '徐念薇'})
        save_store.save_bundle(self.root, st_f, ly_f)
        engine = rr._engine(self.root, self.root)
        aura_map, _ = engine.collect_passive_aura_map(st_f, active_cast=['徐念薇'])
        self.assertEqual(aura_map.get('徐念薇'), 2)
        v_aura = {**ir.view(self.store), 'cast': ['徐念薇'], 'location': '徐家主宅'}
        brief_aura = sc.compile_state_qualitative_brief(v_aura, (self.root / '存档/全局记忆库.txt').read_text(encoding='utf-8'))
        self.assertIn('温蜡秘香版《静物光影》', brief_aura)

    def test_stage1_stage2_passive_stacking_and_room_aroma_aura_sync(self):
        """Lv.3/Lv.4 passive descriptions stack prior tiers, and room aroma + permanent aura sync across Stage 1/2 & view/op."""
        import save_store

        # 1. Cumulative heroine passive descriptions
        d3 = sc._heroine_passive_desc(3, remote=False, char_name='沈知韫')
        self.assertIn('心防瓦解Lv.3', d3)
        self.assertIn('认知欺诈滤镜', d3)
        self.assertIn('嘴硬身软', d3)
        self.assertIn('破绽' if '破绽' in d3 else '防线裂口', d3)

        d3_rem = sc._heroine_passive_desc(3, remote=True, char_name='沈知韫')
        self.assertIn('心防瓦解Lv.3', d3_rem)
        self.assertIn('认知欺诈滤镜', d3_rem)
        self.assertNotIn('防线裂口', d3_rem)

        d4 = sc._heroine_passive_desc(4, remote=False, char_name='苏婉青')
        self.assertIn('深渊支配Lv.4', d4)
        self.assertIn('认知欺诈', d4)
        self.assertIn('嘴硬身软', d4)
        self.assertIn('洞察之瞳', d4)
        self.assertIn('终盘支配指令权', d4)

        # 2. Room-deployed deploy_device:aroma + delivered/carried aura: sync into Stage 1 & Stage 2
        st, ly, _ = save_store.load_bundle(self.root)
        st['presence']['徐志北'] = {'location': '市中心顶层公寓', 'reason': '造访'}
        st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '常住'}
        st['presence']['徐念薇'] = {'location': '徐家主宅', 'reason': '常住'}
        st['intimate']['privacy'] = 'locked_private'
        st['mechanics']['host_skills'] = ['social_insight']
        # Pick borderline 苏婉青 stats where has_buff=False -> neutral (approach=36<45),
        # and has_buff=True -> coy_tension (approach=46>=45, inhibition=77>=60, tension=46>=38):
        st['panels']['苏婉青'].update({'好感': 65, '羞耻': 85, '欲望': 20, '堕落': 0, '被动': 0})
        st['npc_mind']['苏婉青']['resentment'] = 0
        st['items']['deployed'] = []
        st['items']['delivered'] = []
        st['items']['active'] = [
            {
                'id': 'ITEM-954', 'name': '超薄暗纹丝袜礼盒', 'type': '永久性', 'category': 'sensual',
                'status': '仓库中', 'target': '', 'usage_mode': 'gift', 'giftable': True, 'quantity': 1,
                'desc': '暗纹提花丝袜礼盒。', 'system_effect': '',
            },
        ]
        save_store.save_bundle(self.root, st, ly)
        # Negative control: with NO aroma/aura, 苏婉青 is neutral (no 【表里拉扯】)
        mem_ctrl = (self.root / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        brief_ctrl = sc.compile_state_qualitative_brief(ir.view(self.store), mem_ctrl)
        self.assertNotIn('【表里拉扯】', brief_ctrl)

        # Now seed room aroma (here + remote), delivered permanent aura, and carried reusable_tool aura
        st['items']['deployed'] = [
            {
                'id': 'ITEM-951', 'name': '暗香沉木扩香仪', 'location': '市中心顶层公寓',
                'spot': '床头柜暗格', 'system_effect': 'deploy_device:aroma', 'status': '已部署',
            },
            {
                'id': 'ITEM-959', 'name': '远室冷杉香薰', 'location': '徐家主宅',
                'spot': '窗台', 'system_effect': 'deploy_device:aroma', 'status': '已部署',
            },
        ]
        st['items']['delivered'].insert(0, {
            'id': 'ITEM-952', 'name': '沉香金丝发簪', 'type': '永久性', 'category': 'sensual',
            'status': '已交付', 'target': '苏婉青', 'usage_mode': 'gift', 'giftable': True,
            'desc': '苏婉青常戴的暗香金丝发簪。',
            'system_effect': 'aura:幽香萦绕:L2:常置发间散发幽微暗香，缓和防备与拘谨',
        })
        st['items']['active'].append({
            'id': 'ITEM-953', 'name': '琥珀秘香袖扣', 'type': '永久性', 'category': 'sensual',
            'status': '仓库中', 'target': '', 'usage_mode': 'reusable_tool', 'giftable': False,
            'quantity': 1, 'desc': '宿主随身佩戴的微醺袖扣。',
            'system_effect': 'aura:袖间微醺:L1:随身轻缓微醺气息，拉近近距氛围',
        })
        save_store.save_bundle(self.root, st, ly)

        mem_txt = (self.root / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        view_now = ir.view(self.store)

        # Stage 1 qualitative brief surfaces room aroma + delivered aura + carried aura, and excludes remote room aroma
        brief = sc.compile_state_qualitative_brief(view_now, mem_txt)
        self.assertIn('本室常驻扩香「暗香沉木扩香仪」', brief)
        self.assertIn('市中心顶层公寓·床头柜暗格', brief)
        self.assertNotIn('远室冷杉香薰', brief)
        self.assertIn('苏婉青常置/随身「沉香金丝发簪」', brief)
        self.assertIn('宿主随身「琥珀秘香袖扣」', brief)
        # Tension profile inside Stage 1 brief reflects has_buff=True (coy_tension -> 【表里拉扯】)
        self.assertIn('【表里拉扯】', brief)

        # Stage 2 settlement spec active_buffs includes all 3 permanent aura sources for 苏婉青
        proj = {'text': '', 'current': None, 'index': [], 'transfers': {}, 'limits': {}}
        rt = {'clock': {'day': 1, 'time': '21:00'}, 'memory_round': 1, 'phase': 'active'}
        spec = sc.build_settlement_spec(
            self.root, view_now, proj, '轻声凑近和她说话',
            {'segment_id': '', 'option_id': 'CUSTOM'}, None,
            {'raw': '轻声凑近和她说话', 'brackets': []},
            {'kind': 'action', 'cost': 5}, rt, mem_txt, {}, {}, None,
        )
        s2_buffs = spec['user_context'].get('active_buffs') or {}
        su_entries = s2_buffs.get('苏婉青') or []
        self.assertTrue(any('暗香沉木扩香仪(同室扩香L1)' in x for x in su_entries), su_entries)
        self.assertTrue(any('沉香金丝发簪(常置L2)' in x for x in su_entries), su_entries)
        self.assertTrue(any('琥珀秘香袖扣(随身L1)' in x for x in su_entries), su_entries)

        # Remove room aroma so ONLY delivered/carried aura remains; verify Stage 1, view social_insight_hints, and op_context STILL treat has_buff=True
        st['items']['deployed'] = []
        save_store.save_bundle(self.root, st, ly)
        mem_txt2 = (self.root / '存档/全局记忆库.txt').read_text(encoding='utf-8')
        view_aura_only = ir.view(self.store)
        brief_aura_only = sc.compile_state_qualitative_brief(view_aura_only, mem_txt2)
        self.assertNotIn('暗香沉木扩香仪', brief_aura_only)
        self.assertIn('【表里拉扯】', brief_aura_only)
        self.assertEqual(view_aura_only['social_insight_hints']['苏婉青']['tone'], 'open')

        op_ctx = ir._describe_operation_context(
            {'code': 'transfer_item', 'item_id': 'ITEM-954', 'recipient': '苏婉青', 'quantity': 1},
            {'cast': ['苏婉青']},
            st,
            mem_txt2,
        )
        self.assertEqual(op_ctx['tension_quadrant'], 'coy_tension')

if __name__ == '__main__':
    unittest.main()

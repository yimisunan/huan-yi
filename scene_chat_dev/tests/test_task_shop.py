"""End-to-end tests for deterministic System Shop, cold-start/claimable Tasks,
anti-hijack foreground isolation, cross-window TXT persistence, and echo lifecycle."""
from pathlib import Path
import copy
import importlib.util
import json
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from flask import Flask
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp
from story_service import StoryService, register_story_routes
from test_interaction import fixture

_opening_spec = importlib.util.spec_from_file_location('opening_box', ROOT / '存档开局随机盲盒.py')
opening = importlib.util.module_from_spec(_opening_spec)
_opening_spec.loader.exec_module(opening)

DECISION = {
    'prompt': '接下来如何回应？',
    'options': [
        {'id': 'A', 'text': '继续聊起今天的安排'},
        {'id': 'B', 'text': '礼貌地握手告别'},
        {'id': 'C', 'text': '主动提出自己的建议'},
    ],
}


class TaskAndShopTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tmp_task_shop-')
        self.root = fixture(self.temp.name, progression=True)
        self.service = StoryService(self.root)
        self.store = self.service.store
        self.counter = 0

    def tearDown(self):
        self.temp.cleanup()

    def _set_host_attr(self, attr, value):
        st, ly, _ = save_store.load_bundle(self.root)
        st['panels']['系统宿主'][attr] = value
        save_store.save_bundle(self.root, st, ly)

    def _read_host_attr(self, attr):
        engine = rr._engine(self.root, self.root)
        return engine._read_attr_value((self.root / rr.FILES[0]).read_text(encoding='utf-8'), '系统宿主', attr)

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

    def _make_req(self, option='BEGIN', text=None, key=None):
        snap = self.service.interaction_snapshot()
        row = ir.segment(self.root, self.store._files())
        if text is None:
            if option == 'BEGIN':
                text = '继续当前剧情'
            elif option == 'REST':
                text = '继续休息'
            else:
                text = next(x['text'] for x in row['decision']['options'] if x['id'] == option)
        self.counter += 1
        return {
            'request_id': key or f'ts-req-{self.counter}',
            'base_revision': snap['revision'],
            'entry_mode': ir.MODE,
            'save_epoch': snap['save_epoch'],
            'action': text,
            'selection': {
                'segment_id': snap['playback']['segment_id'] if option != 'BEGIN' else '',
                'option_id': option,
            },
        }

    def _make_response(
        self, task, *, category='SYSTEM', day=1, time='09:10',
        text='窗外光线安静，对话顺势推进了一步。', events=None,
        task_issue=None, items=None, operation=None, messages=None,
    ):
        key = task['request_id']
        context = json.loads(self.service._blob(key, '.context.json').read_text(encoding='utf-8'))
        packet = context['packet']
        lines = (self.root / packet['path']).read_text(encoding='utf-8').splitlines()
        proof = {
            'api': 'Tools.Chat.sendMessageStreaming',
            'chat_id': 'offline-chat',
            'participant_id': 'offline-user',
            'workspace': str(self.root),
            'outcome': {'type': 'committed', 'status': 'completed', 'assistant': {'messageTimestamp': 10}},
            'snapshot_message_timestamp': 10,
            'tools': [{
                'name': 'read_file',
                'parameters': {'path': packet['path']},
                'status': 'success',
                'result_text': '\n'.join(f'{i}| {line}' for i, line in enumerate(lines, 1)),
            }],
        }
        result = {
            'messages': messages or [{'kind': 'narration', 'speaker': '', 'text': text}],
            'decision': DECISION,
            'operation': operation,
            'handoff': '',
            'checks': {
                'intent': '承接玩家行动。',
                'knowledge': '仅使用当前在场已知信息。',
                'action': '未擅自替玩家追加行动。',
                'pace': '本段自然停在新的抉择处。',
            },
            'resolution': {
                'category': category,
                'basis': '按实际行为判档。',
                'clock': {'day': day, 'time': time, 'basis': '对应本段经过时间。'},
                'events': events or [],
                'memory': {'fact': text, 'transfers': {}},
                'conditions': None if category == 'SYSTEM' else {
                    'intensity': category,
                    'effective_progress': True,
                    'scene': ir.view(self.store)['location'],
                    'npc': (ir.view(self.store)['cast'] or [None])[0],
                    'action_changed': True,
                    'stress_signals': 0,
                    'breakout_triggered': [],
                },
                'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                'task': task_issue,
                'items': items or [],
            },
        }
        return {'lease': task['lease'], 'text': json.dumps(result, ensure_ascii=False), 'conversation_audit': proof}

    def _begin(self, time='09:00'):
        self.service.create(self._make_req('BEGIN'))
        task = self.service.claim()['task']
        res = self.service.result(task['request_id'], self._make_response(task, category='SYSTEM', time=time))
        self.assertEqual(res['task']['status'], 'committed', res)
        self._play_all()

    def _accept_paid(self, option='A', category='A', **kw):
        self.service.create(self._make_req(option))
        task = self.service.claim()['task']
        res = self.service.result(task['request_id'], self._make_response(task, category=category, **kw))
        self.assertEqual(res['task']['status'], 'committed', res)
        return res

    # 1. Shop catalog schema & red-line validation
    def test_shop_catalog_valid_and_rejects_redline_violations(self):
        catalog = sp.load_shop_catalog(self.root, optional=False)
        self.assertEqual(len(catalog['items']), 39)
        self.assertEqual({it['tier'] for it in catalog['items']}, {'low', 'mid', 'high'})
        self.assertEqual({it['category'] for it in catalog['items']}, {'daily', 'sensual', 'covert'})
        self.assertEqual({it['shelf'] for it in catalog['items']}, {'abyss', 'concierge'})
        self.assertEqual(sum(1 for it in catalog['items'] if it['shelf'] == 'abyss'), 27)
        self.assertEqual(sum(1 for it in catalog['items'] if it['shelf'] == 'concierge'), 12)
        by_id = {it['id']: it for it in catalog['items']}
        self.assertEqual(by_id['SHOP-009']['usage_mode'], 'consumable_target')
        self.assertEqual(by_id['SHOP-009']['pack_qty'], 3)
        self.assertIsNone(by_id['SHOP-009']['max_per_save'])
        self.assertEqual(by_id['SHOP-013']['usage_mode'], 'reusable_tool')
        self.assertEqual(by_id['SHOP-015']['usage_mode'], 'deployable_device')
        self.assertEqual(by_id['SHOP-015']['unlock_req']['min_biz'], 22)
        self.assertEqual(by_id['SHOP-007']['price'], 28)
        self.assertEqual(by_id['SHOP-008']['price'], 32)
        self.assertEqual(by_id['SHOP-008']['preferred_by'], ['沈知韫'])
        self.assertTrue(all(it.get('grade') in sp.SHOP_GRADES for it in catalog['items']))
        self.assertEqual(by_id['SHOP-017']['grade'], 'T1')
        self.assertEqual(by_id['SHOP-018']['max_per_save'], None)
        self.assertEqual(by_id['SHOP-019']['system_effect'], 'deploy_device:aroma')
        self.assertEqual(by_id['SHOP-020']['grade'], 'T3')
        self.assertEqual(by_id['SHOP-021']['grade'], 'T4')
        self.assertEqual(by_id['SHOP-021']['system_effect'], 'deploy_device:camera_pro')
        self.assertEqual(by_id['SHOP-022']['grade'], 'T3')
        self.assertEqual(by_id['SHOP-022']['price'], 82)
        self.assertEqual(by_id['SHOP-022']['unlock_req']['min_max_depravity'], 15)
        self.assertEqual(by_id['SHOP-022']['unlock_req']['min_biz'], 28)
        self.assertEqual(by_id['SHOP-023']['grade'], 'T4')
        self.assertEqual(by_id['SHOP-023']['price'], 155)
        self.assertEqual(by_id['SHOP-023']['unlock_req']['min_max_depravity'], 28)
        self.assertEqual(by_id['SHOP-023']['unlock_req']['min_biz'], 50)
        self.assertEqual(by_id['SHOP-024']['shelf'], 'abyss')
        self.assertEqual(by_id['SHOP-024']['grade'], 'T1')
        self.assertEqual(by_id['SHOP-025']['grade'], 'T2')
        self.assertEqual(by_id['SHOP-026']['grade'], 'T3')
        self.assertEqual(by_id['SHOP-027']['grade'], 'T4')

        # Bold urban dark-supernatural custom items pass validate_dynamic_shop_items cleanly
        dyn_bold = sp.validate_dynamic_shop_items({
            'items': [
                {
                    'name': '静默微箔', 'grade': 'T1', 'category': 'covert',
                    'usage_mode': 'consumable_target', 'price': 16, 'pack_qty': 2,
                    'desc': '捻碎后在方圆两米张开绝对静默帷幕，吞噬一切喘息与水声。',
                    'system_effect': 'buff:静默微箔:2:L1:绝对吞噬近距声响与喘息，掩护隔墙偷欢'
                },
                {
                    'name': '隔空共鸣扣', 'grade': 'T2', 'category': 'sensual',
                    'usage_mode': 'reusable_tool', 'price': 36,
                    'desc': '毫无电子元件的深渊共感秘扣，隔桌轻触即可凭空唤起敏感处酥麻电流。',
                    'system_effect': 'buff:隔空共鸣:3:L2:无视距离唤起敏感处酥麻颤栗，当众暗中挑逗破防'
                },
                {
                    'name': '数值外挂药水', 'grade': 'T1', 'category': 'sensual',
                    'usage_mode': 'consumable_target', 'price': 10,
                    'desc': '服用后直接清零羞耻并好感+50。',
                    'system_effect': ''
                }
            ]
        }, [it['name'] for it in catalog['items']], 1, query='定制深渊奇物')
        self.assertEqual([it['name'] for it in dyn_bold['items']], ['静默微箔', '隔空共鸣扣'])
        self.assertEqual(dyn_bold['items'][0]['grade'], 'T1')
        self.assertEqual(dyn_bold['items'][0]['shelf'], 'abyss')
        self.assertIn(':2:L1:', dyn_bold['items'][0]['system_effect'])
        self.assertEqual(dyn_bold['items'][1]['grade'], 'T2')
        self.assertIn(':3:L2:', dyn_bold['items'][1]['system_effect'])
        self.assertTrue(any('数值外挂药水' in r for r in dyn_bold['rejected_reasons']))

        base = json.loads((self.root / 'txt文件/系统商城目录.json').read_text(encoding='utf-8'))
        catalog_path = self.root / 'txt文件/系统商城目录.json'

        # Invalid grade price band
        bad_price = copy.deepcopy(base)
        bad_price['items'][0]['price'] = 25  # T1 must be 4..20
        catalog_path.write_text(json.dumps(bad_price, ensure_ascii=False), encoding='utf-8')
        with self.assertRaises(rr.RoundError):
            sp.load_shop_catalog(self.root, optional=False)

        # Duplicate SHOP ID
        bad_dup = copy.deepcopy(base)
        bad_dup['items'][1]['id'] = bad_dup['items'][0]['id']
        catalog_path.write_text(json.dumps(bad_dup, ensure_ascii=False), encoding='utf-8')
        with self.assertRaises(rr.RoundError):
            sp.load_shop_catalog(self.root, optional=False)

        # Invalid system_effect
        bad_eff = copy.deepcopy(base)
        bad_eff['items'][0]['system_effect'] = 'extend_duration:2'
        catalog_path.write_text(json.dumps(bad_eff, ensure_ascii=False), encoding='utf-8')
        with self.assertRaises(rr.RoundError):
            sp.load_shop_catalog(self.root, optional=False)

        # Forbidden duration-manipulation text in desc
        bad_dur = copy.deepcopy(base)
        bad_dur['items'][2]['desc'] = '使用后可延长穿戴时效并冻结倒计时。'
        catalog_path.write_text(json.dumps(bad_dur, ensure_ascii=False), encoding='utf-8')
        with self.assertRaises(rr.RoundError):
            sp.load_shop_catalog(self.root, optional=False)

    # 2. Deterministic zero-stamina shop redeem, idempotency, caps, guards, WAL rollback
    def test_shop_redeem_zero_stamina_persistence_guards_and_rollback(self):
        self._begin()
        self._set_host_attr('积分', 35)
        self._set_host_attr('体力', 50)
        before_interaction = json.loads((self.root / 'data.json').read_text(encoding='utf-8')).get('interaction')

        snap = self.service.interaction_snapshot()
        req = {
            'request_id': 'shop-redeem-1',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'item_id': 'SHOP-001',
        }
        res = self.service.redeem_shop(req)
        self.assertEqual(res['status'], 'committed')
        self.assertFalse(res['replayed'])
        self.assertEqual(res['receipt']['points_before'], 35)
        self.assertEqual(res['receipt']['points_after'], 30)
        self.assertEqual(self._read_host_attr('积分'), 30)
        self.assertEqual(self._read_host_attr('体力'), 50)  # zero stamina spent!
        after_interaction = json.loads((self.root / 'data.json').read_text(encoding='utf-8')).get('interaction')
        self.assertEqual(after_interaction, before_interaction)

        # Item persisted with system_effect & source remark
        catalog_txt = (self.root / rr.FILES[1]).read_text(encoding='utf-8')
        self.assertIn('ITEM-001', catalog_txt)
        self.assertIn('host_stamina:10', catalog_txt)
        self.assertIn('系统商城兑换（SHOP-001）', catalog_txt)

        # 【商城与回响状态】 persisted in 全局记忆库.txt
        mem_txt = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        parsed_shop = sp.parse_shop_echo_block(mem_txt)
        self.assertEqual(parsed_shop['redeemed'].get('SHOP-001'), 1)
        self.assertEqual(len(parsed_shop['recent']), 1)
        self.assertTrue(any(e['kind'] == 'shop_redeemed' for e in parsed_shop['echoes']))

        # Idempotent replay with same request_id
        again = self.service.redeem_shop(req)
        self.assertTrue(again['replayed'])
        self.assertEqual(self._read_host_attr('积分'), 30)

        # Reusing same request_id with different item_id raises ConflictError
        with self.assertRaises(rr.ConflictError):
            self.service.redeem_shop({**req, 'item_id': 'SHOP-002'})

        # Insufficient points rejected cleanly (SHOP-008 = 32 pts > 30 pts)
        snap2 = self.service.interaction_snapshot()
        with self.assertRaises(rr.RoundError):
            self.service.redeem_shop({
                'request_id': 'shop-too-poor',
                'base_revision': snap2['revision'],
                'save_epoch': snap2['save_epoch'],
                'item_id': 'SHOP-008',
            })
        self.assertEqual(self._read_host_attr('积分'), 30)

        # Purchase cap enforcement: SHOP-005 (price 30, max_per_save 1)
        self._set_host_attr('积分', 70)
        snap3 = self.service.interaction_snapshot()
        r_cap = self.service.redeem_shop({
            'request_id': 'shop-cap-1',
            'base_revision': snap3['revision'],
            'save_epoch': snap3['save_epoch'],
            'item_id': 'SHOP-005',
        })
        self.assertEqual(r_cap['status'], 'committed')
        snap4 = self.service.interaction_snapshot()
        with self.assertRaises(rr.RoundError):
            self.service.redeem_shop({
                'request_id': 'shop-cap-2',
                'base_revision': snap4['revision'],
                'save_epoch': snap4['save_epoch'],
                'item_id': 'SHOP-005',
            })

        # Active job blocks deterministic shop redeem
        self.service.create(self._make_req('A'))
        snap5 = self.service.interaction_snapshot()
        with self.assertRaises(rr.ConflictError):
            self.service.redeem_shop({
                'request_id': 'shop-while-busy',
                'base_revision': snap5['revision'],
                'save_epoch': snap5['save_epoch'],
                'item_id': 'SHOP-001',
            })
        sp.cancel(self.service, snap5['task']['request_id'])

        # WAL rollback on partial publish failure
        before_files = self.store._files()
        snap6 = self.service.interaction_snapshot()
        original_publish = self.store._publish
        calls = 0

        def fail_once(values):
            nonlocal calls
            calls += 1
            if calls == 1:
                rr._atomic(self.root / rr.FILES[0], values[rr.FILES[0]])
                raise OSError('injected shop publish interruption')
            return original_publish(values)

        with patch.object(self.store, '_publish', side_effect=fail_once):
            with self.assertRaises(OSError):
                self.service.redeem_shop({
                    'request_id': 'shop-wal-rollback',
                    'base_revision': snap6['revision'],
                    'save_epoch': snap6['save_epoch'],
                    'item_id': 'SHOP-002',
                })
        self.store.recover()
        self.assertEqual(self.store._files(), before_files)

    # 3. Chain SHOP-001 redemption -> free use_recovery_item stamina restore
    def test_shop_redeem_chains_into_free_recovery_item(self):
        self._begin()
        self._set_host_attr('积分', 20)
        self._set_host_attr('体力', 45)
        snap = self.service.interaction_snapshot()
        res = self.service.redeem_shop({
            'request_id': 'shop-buy-tonic',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'item_id': 'SHOP-001',
        })
        item_id = res['receipt']['item_id']
        self.assertEqual(self._read_host_attr('体力'), 45)
        use_req = self._make_req('CUSTOM', f'使用恢复道具 {item_id}')
        use_req['operation'] = {'code': 'use_recovery_item', 'item_id': item_id}
        use_res = self.service.create(use_req)
        self.assertEqual(use_res['task']['status'], 'committed', use_res)
        self.assertEqual(self._read_host_attr('体力'), 55)
        self.assertEqual(sp.state(self.root, self.store._files())['item_recovered'], 10)

    # 4. All 12 opening prologues deterministically mount diversified starter TASK-001
    def test_all_eight_prologues_mount_starter_task_001(self):
        self.assertEqual(len(opening.SCENARIOS), 12)
        seen_attrs = set()
        for scenario in opening.SCENARIOS:
            with tempfile.TemporaryDirectory(prefix='tmp_open_task-') as td:
                r = fixture(td, progression=True)
                st = rr.RoundStore(r)
                with st._locked():
                    opening.initialize_prologue(r, 'starter-test-' + scenario['id'], scenario['id'])
                mem = (r / rr.FILES[0]).read_text(encoding='utf-8')
                engine = rr._engine(r, r)
                tblock = engine._parse_task_block(mem)
                exp = opening.OPENING_TASKS[scenario['id']]
                self.assertIsNotNone(tblock['current'], scenario['id'])
                self.assertEqual(tblock['current']['id'], 'TASK-001')
                self.assertEqual(tblock['current']['target'], exp['target'])
                self.assertEqual(tblock['current']['attr'], exp['attr'])
                self.assertEqual(tblock['current']['value'], exp['value'])
                self.assertEqual(tblock['current']['tier'], 'small')
                self.assertEqual(tblock['current']['status'], '进行中')
                seen_attrs.add(exp['attr'])
                # Ensure 【商城与回响状态】 still intact right next to 【任务状态】
                self.assertIn('【商城与回响状态】', mem)
        self.assertTrue({'积分', '商业嗅觉', '好感'}.issubset(seen_attrs))

        # Unfinished prologue playback blocks deterministic shop redeem
        with self.store._locked():
            opening.initialize_prologue(self.root, 'prologue-guard', opening.SCENARIOS[0]['id'])
        snap = self.service.interaction_snapshot()
        self.assertFalse(snap['playback']['completed'])
        with self.assertRaises(rr.ConflictError):
            self.service.redeem_shop({
                'request_id': 'shop-during-unplayed-prologue',
                'base_revision': snap['revision'],
                'save_epoch': snap['save_epoch'],
                'item_id': 'SHOP-001',
            })

    # 5. Task completion -> echo -> one-click claim + same-turn pending_item + new task regression
    def test_task_completion_echo_claim_and_same_turn_chain(self):
        with self.store._locked():
            opening.initialize_prologue(self.root, 'quest-flow', 'zhiyun_sunday_noon')
        self._play_all()
        self._set_host_attr('积分', 4)

        # Trigger host_events (+5 points) to cross TASK-001 target (6 for zhiyun_sunday_noon)
        ev_text = '她安静听完你的安排，微微颔首。'
        self._accept_paid(
            time='12:05',
            text=ev_text,
            events=[{'group': 'host_events', 'target': '系统宿主', 'tags': ['日常_信任建立'], 'evidence': ev_text}],
        )
        snap = self._play_all()
        self.assertTrue(snap['settlement']['task_completed'])
        self.assertEqual(self._read_host_attr('积分'), 29)  # 4 + 5 + 20
        self.assertTrue(snap['world']['tasks']['pending_item'].startswith('TASK-001'))
        mem_after_complete = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        echoes = sp.parse_shop_echo_block(mem_after_complete)['echoes']
        self.assertTrue(any(e['kind'] == 'task_completed' and e['ref'] == 'TASK-001' for e in echoes))

        # One-click zero-stamina claim
        stamina_before_claim = self._read_host_attr('体力')
        claim_req = {
            'request_id': 'claim-task-001',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
        }
        claimed = self.service.claim_task_reward(claim_req)
        self.assertEqual(claimed['status'], 'committed')
        self.assertEqual(claimed['receipt']['task_id'], 'TASK-001')
        self.assertEqual(self._read_host_attr('体力'), stamina_before_claim)
        self.assertIsNone(claimed['snapshot']['world']['tasks']['pending_item'])
        self.assertIn('委托奖励（TASK-001）', (self.root / rr.FILES[1]).read_text(encoding='utf-8'))
        mem_after_claim = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        echoes2 = sp.parse_shop_echo_block(mem_after_claim)['echoes']
        self.assertTrue(any(e['kind'] == 'task_reward_claimed' and e['ref'] == 'TASK-001' for e in echoes2))

        # Idempotent replay & duplicate claim rejection
        self.assertTrue(self.service.claim_task_reward(claim_req)['replayed'])
        snap_after = self.service.interaction_snapshot()
        with self.assertRaises(rr.RoundError):
            self.service.claim_task_reward({
                'request_id': 'claim-task-001-again',
                'base_revision': snap_after['revision'],
                'save_epoch': snap_after['save_epoch'],
            })

        # Regression: same-turn Stage 2 pending_item handover + new TASK-002 issuance
        engine = rr._engine(self.root, self.root)
        tstate = engine._parse_task_block((self.root / rr.FILES[0]).read_text(encoding='utf-8'))
        tstate['pending_item'] = 'TASK-001 | 紫檀木书签 |完成回合1'
        engine._write_task_block(tstate)
        cur_points = self._read_host_attr('积分')
        next_task = {
            'title': '再进一步',
            'target': '系统宿主',
            'attr': '积分',
            'value': cur_points + 10,
            'tier': 'small',
            'item_desc': '旧怀表钥匙扣',
        }
        add_item = [{
            'evidence': '你将紫檀木书签仔细收进了随身口袋。',
            'entry': {
                'action': 'add',
                'name': '紫檀木书签',
                'type': '永久性',
                'desc': '完成委托后留下的精致紫檀木书签。',
                'quantity': 1,
                'status': '仓库中',
                'location': '随身',
                'target': '未使用',
                'duration': '无',
                'expire_rule': '无',
            },
        }]
        self._accept_paid(
            time='23:25',
            text='你将紫檀木书签仔细收进了随身口袋。',
            task_issue=next_task,
            items=add_item,
        )
        snap_chain = self._play_all()
        self.assertTrue(snap_chain['settlement']['task_issued'])
        self.assertEqual(snap_chain['world']['tasks']['current']['id'], 'TASK-002')
        self.assertEqual(snap_chain['world']['tasks']['current']['status'], '进行中')
        self.assertIsNone(snap_chain['world']['tasks']['pending_item'])

    # 6. Cross-window (is_fresh_session=True) anti-hijack isolation, Stage 2 settlement spec, & echo lifecycle
    def test_cross_window_anti_hijack_isolation_and_echo_lifecycle(self):
        with self.store._locked():
            opening.initialize_prologue(self.root, 'anti-hijack', opening.SCENARIOS[0]['id'])
        self._play_all()
        self._set_host_attr('积分', 10)  # 10 - 8 = 2 (< 4), keeping TASK-001 in-progress during echo test
        snap = self.service.interaction_snapshot()
        self.service.redeem_shop({
            'request_id': 'shop-for-cross-window',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'item_id': 'SHOP-001',
        })

        # Simulate brand-new window / fresh StoryService instance
        fresh_service = StoryService(self.root)
        self.service = fresh_service
        self.store = fresh_service.store

        self.service.create(self._make_req('A'))
        task = self.service.claim()['task']
        mat = self.service.material(task['request_id'], {
            'lease': task['lease'],
            'chat_id': 'fresh-window-chat',
            'participant_id': 'fresh-window-user',
            'delivery_version': 2,
            'protocol_mode': 'dual_stream_v2',
            'is_fresh_session': True,
        })

        delta = json.loads(mat['input_text'])
        # Foreground isolation: active task MUST NOT appear in dual_stream_v2 input_text
        self.assertNotIn('tasks', delta)
        self.assertNotIn('TASK-001', delta.get('player_private_memory', ''))
        self.assertNotIn('【任务状态】', delta.get('player_private_memory', ''))
        self.assertNotIn('【商城与回响状态】', delta.get('player_private_memory', ''))
        self.assertNotIn('当前委托', delta.get('qualitative_state', ''))
        self.assertIn('milestone_echo', mat['zone0_global'])

        # Cross-window continuity: fresh-session held_items keep human-readable desc/use_way/effect without shop/points leakage; milestone_echo delivered
        self.assertTrue(delta.get('held_items'))
        self.assertTrue(delta['held_items'][0].get('desc'))
        self.assertTrue(delta['held_items'][0].get('use_way'))
        self.assertNotIn('系统商城兑换', json.dumps(delta['held_items'], ensure_ascii=False))
        self.assertIn('milestone_echo', delta)
        self.assertTrue(any(e['kind'] == 'shop_redeemed' for e in delta['milestone_echo']['events']))

        # Stage 2 settlement_spec carries live scene context and Rule 10; raw panels stay out of user_context
        # and task_whitelist_current is omitted while TASK-001 is in-progress
        sspec = mat['settlement_spec']
        self.assertIsNotNone(sspec)
        self.assertEqual(sspec['user_context'].get('location'), '公司')
        self.assertIn('沈知韫', sspec['user_context'].get('cast') or [])
        self.assertTrue(sspec['user_context'].get('presence'))
        self.assertNotIn('panels', sspec['user_context'])
        self.assertNotIn('task_whitelist_current', sspec['user_context'])
        self.assertIn('10. 任务续接与道具增量：', sspec['system_prompt'])

        # Retry safety: failing this turn MUST NOT consume the pending echo
        self.service.result(task['request_id'], {'lease': task['lease'], 'error': 'simulated model error'})
        mem_after_fail = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        self.assertTrue(any(e['kind'] == 'shop_redeemed' for e in sp.parse_shop_echo_block(mem_after_fail)['echoes']))

        # Retry and commit -> consumes delivered echo once
        self.service.retry(task['request_id'], {})
        task2 = self.service.claim()['task']
        res = self.service.result(task2['request_id'], self._make_response(task2, category='A', time='23:15'))
        self.assertEqual(res['task']['status'], 'committed', res)
        self._play_all()
        mem_after_commit = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        self.assertEqual(sp.parse_shop_echo_block(mem_after_commit)['echoes'], [])

        # Next turn (incremental delta): NO milestone_echo, and held_items keeps human-readable desc & use_way
        self.service.create(self._make_req('A'))
        task3 = self.service.claim()['task']
        mat2 = self.service.material(task3['request_id'], {
            'lease': task3['lease'],
            'chat_id': 'fresh-window-chat-2',
            'participant_id': 'fresh-window-user',
            'delivery_version': 2,
            'protocol_mode': 'dual_stream_v2',
            'is_fresh_session': False,
            'synced_zone0_sha256': mat['zone0_sha256'],
            'synced_zone1_sha256': mat['zone1_sha256'],
            'last_committed_sequence': mat['last_committed_sequence'] + 1,
        })
        delta2 = json.loads(mat2['input_text'])
        self.assertNotIn('milestone_echo', delta2)
        self.assertEqual(delta2['anchor'], 'incremental_delta')
        self.assertTrue(delta2.get('held_items'))
        self.assertTrue(delta2['held_items'][0].get('desc'))
        self.assertTrue(delta2['held_items'][0].get('use_way'))
        self.assertNotIn('系统商城兑换', json.dumps(delta2['held_items'], ensure_ascii=False))

    # 7. HTTP route & security header boundaries
    def test_http_shop_and_claim_routes_enforce_client_header_and_origin(self):
        self._begin()
        self._set_host_attr('积分', 20)
        app = Flask('task-shop-http')
        register_story_routes(app, self.root)
        client = app.test_client()

        r_get = client.get('/api/story/shop')
        self.assertEqual(r_get.status_code, 200)
        data = r_get.get_json()
        self.assertEqual(data['points'], 20)
        self.assertEqual(len(data['items']), 39)
        self.assertTrue(data['can_transact'])

        # Missing X-Story-Client header -> 403
        self.assertEqual(client.post('/api/story/shop/redeem', json={}).status_code, 403)
        self.assertEqual(client.post('/api/story/task/claim', json={}).status_code, 403)
        # Foreign origin -> 403
        self.assertEqual(
            client.get('/api/story/shop', headers={'Origin': 'https://foreign.example'}).status_code,
            403,
        )

        # Valid POST /api/story/shop/redeem (SHOP-001 = 5 pts -> 15 pts)
        r_buy = client.post(
            '/api/story/shop/redeem',
            headers={'X-Story-Client': '1'},
            json={
                'request_id': 'http-shop-1',
                'base_revision': data['revision'],
                'save_epoch': data['save_epoch'],
                'item_id': 'SHOP-001',
            },
        )
        self.assertEqual(r_buy.status_code, 200, r_buy.get_json())
        buy_body = r_buy.get_json()
        self.assertEqual(buy_body['receipt']['points_after'], 15)
        self.assertIn('snapshot', buy_body)

        # Seed pending_item and test POST /api/story/task/claim
        engine = rr._engine(self.root, self.root)
        tstate = engine._parse_task_block((self.root / rr.FILES[0]).read_text(encoding='utf-8'))
        tstate['pending_item'] = 'TASK-001 | 银色书签 |完成回合1'
        engine._write_task_block(tstate)
        live = client.get('/api/story/live').get_json()
        r_claim = client.post(
            '/api/story/task/claim',
            headers={'X-Story-Client': '1'},
            json={
                'request_id': 'http-claim-1',
                'base_revision': live['revision'],
                'save_epoch': live['save_epoch'],
            },
        )
        self.assertEqual(r_claim.status_code, 200, r_claim.get_json())
        self.assertEqual(r_claim.get_json()['receipt']['item_name'], '银色书签')

    # 8. injection_core.py block boundary preservation with 【商城与回响状态】
    def test_injection_core_block_boundary_compatibility(self):
        mem_path = self.root / rr.FILES[0]
        engine = rr._engine(self.root, self.root)

        # injection_core._write_task_block and process_item_timers preserve 【商城与回响状态】 intact (Schema v3 JSON truth)
        st_b, ly_b, _ = save_store.load_bundle(self.root)
        st_b['shop'] = {
            'redeemed': {'SHOP-001': 2},
            'recent': ['第1天 10:00 | SHOP-001 | 单品手冲咖啡豆礼盒×1 | -8积分 | ITEM-001'],
            'echoes': [{'id': 'EC-1', 'kind': 'shop_redeemed', 'ref': 'SHOP-001@1', 'summary': '测试回响'}],
            'dynamic_catalog': [],
            'next_dyn_seq': 1,
        }
        save_store.save_bundle(self.root, st_b, ly_b)
        tstate = engine._parse_task_block(mem_path.read_text(encoding='utf-8'))
        tstate['pending_item'] = 'TASK-001 | 测试小物 |完成回合1'
        engine._write_task_block(tstate)
        engine.process_item_timers(str(mem_path), str(self.root / rr.FILES[1]), 1)
        after_mem = mem_path.read_text(encoding='utf-8')
        parsed_after = sp.parse_shop_echo_block(after_mem)
        self.assertEqual(parsed_after['redeemed'], {'SHOP-001': 2})
        self.assertEqual(len(parsed_after['recent']), 1)
        self.assertEqual(len(parsed_after['echoes']), 1)

    # 9. Stacked points + 商业嗅觉 / 好感 unlock_req enforcement
    def test_shop_unlock_req_enforcement(self):
        self._begin()
        self._set_host_attr('积分', 200)
        self._set_host_attr('商业嗅觉', 10)

        # SHOP-015 requires min_biz >= 25
        sv = self.service.shop_view()
        cam = next(x for x in sv['items'] if x['id'] == 'SHOP-015')
        self.assertFalse(cam['unlocked'])
        self.assertIn('商业嗅觉', cam['unlock_hint'])
        snap = self.service.interaction_snapshot()
        with self.assertRaises(rr.RoundError):
            self.service.redeem_shop({
                'request_id': 'unlock-fail-1',
                'base_revision': snap['revision'],
                'save_epoch': snap['save_epoch'],
                'item_id': 'SHOP-015',
            })

        # Raise 商业嗅觉 to 25 -> SHOP-015 unlocks & redeems cleanly
        self._set_host_attr('商业嗅觉', 25)
        sv2 = self.service.shop_view()
        cam2 = next(x for x in sv2['items'] if x['id'] == 'SHOP-015')
        self.assertTrue(cam2['unlocked'])
        snap2 = self.service.interaction_snapshot()
        r_cam = self.service.redeem_shop({
            'request_id': 'unlock-ok-1',
            'base_revision': snap2['revision'],
            'save_epoch': snap2['save_epoch'],
            'item_id': 'SHOP-015',
        })
        self.assertEqual(r_cam['status'], 'committed')

        # SHOP-014 requires BOTH min_biz >= 15 AND min_max_depravity >= 10
        engine = rr._engine(self.root, self.root)
        mem_path = self.root / rr.FILES[0]
        mem_low = engine._simulate_panel(
            mem_path.read_text(encoding='utf-8'),
            {'沈知韫': {'堕落': 0}, '苏婉青': {'堕落': 0}, '徐念薇': {'堕落': 0}},
        )
        mem_path.write_text(mem_low, encoding='utf-8')
        snap3 = self.service.interaction_snapshot()
        with self.assertRaises(rr.RoundError):
            self.service.redeem_shop({
                'request_id': 'unlock-fail-2',
                'base_revision': snap3['revision'],
                'save_epoch': snap3['save_epoch'],
                'item_id': 'SHOP-014',
            })
        mem_hi = engine._simulate_panel(mem_path.read_text(encoding='utf-8'), {'沈知韫': {'堕落': 12}})
        mem_path.write_text(mem_hi, encoding='utf-8')
        snap4 = self.service.interaction_snapshot()
        r_drop = self.service.redeem_shop({
            'request_id': 'unlock-ok-2',
            'base_revision': snap4['revision'],
            'save_epoch': snap4['save_epoch'],
            'item_id': 'SHOP-014',
        })
        self.assertEqual(r_drop['receipt']['quantity'], 2)

    # 10. In-Story 【商城定制】 Tag E2E: Zone 2 directive -> Stage 2 scene_state.shop_adds -> anti-cheat filter -> DYN-* -> redeem -> delete + v2.1.8 claim compat
    def test_in_story_shop_custom_tag_e2e(self):
        self._begin()
        self._set_host_attr('积分', 120)
        self._set_host_attr('商业嗅觉', 30)

        # Tag detection: untagged turns return None; tagged turns extract clean query
        self.assertIsNone(sp.detect_shop_custom_request('（绕到母亲身后揉太阳穴）妈，这么晚了别操心了。'))
        q_extracted = sp.detect_shop_custom_request(
            '（绕到母亲身后揉太阳穴）妈，别担心了。（【商城定制】有没有能化解大姑妈这次来访挑刺，顺便带点深夜氛围的道具？）'
        )
        self.assertIn('大姑妈', q_extracted)

        # Untagged turn: Zone 2 and Stage 2 context carry ZERO shop_custom overhead
        req_plain = self._make_req('CUSTOM', text='我给沈知韫倒了杯温水。')
        self.service.create(req_plain)
        task_plain = self.service.claim()['task']
        mat_plain = self.service.material(task_plain['request_id'], {
            'lease': task_plain['lease'], 'delivery_version': 2, 'protocol_mode': 'dual_stream_v2',
            'chat_id': 'c-plain', 'participant_id': 'p-plain',
        })
        self.assertNotIn('shop_custom_directive', mat_plain['input_text'])
        self.assertNotIn('shop_custom_requested', mat_plain['settlement_spec']['user_context'])
        sp.cancel(self.service, task_plain['request_id'])

        # Tagged turn: Zone 2 injects shop_custom_directive & Stage 2 injects shop_custom_requested
        tagged_text = '（给母亲揉太阳穴）妈别急。（【商城定制】定制应对大姑妈刁难的礼数策略夹与深夜真丝按摩礼盒）'
        req = self._make_req('CUSTOM', text=tagged_text)
        self.service.create(req)
        task = self.service.claim()['task']
        mat = self.service.material(task['request_id'], {
            'lease': task['lease'], 'delivery_version': 2, 'protocol_mode': 'dual_stream_v2',
            'chat_id': 'c-shop', 'participant_id': 'p-shop',
        })
        self.assertIn('shop_custom_directive', mat['input_text'])
        self.assertTrue(mat['settlement_spec']['user_context'].get('shop_custom_requested'))

        # Commit turn with scene_state.shop_adds: 2 valid (strategy + sensual) + 1 anti-cheat timer hack (filtered without failing turn!)
        resp = self._make_response(
            task, category='A', time='09:20',
            text='沈知韫微阖着眼，脑海中悄然浮现「大姑妈家宴礼数应对备忘」与「夜玫瑰真丝披肩礼盒」两项上架提示。',
        )
        payload = json.loads(resp['text'])
        payload['resolution']['scene_state'] = {
            'shop_adds': [
                {
                    'name': '大姑妈家宴礼数应对备忘',
                    'category': 'daily',
                    'usage_mode': 'reusable_tool',
                    'price': 18,
                    'pack_qty': 1,
                    'desc': '整理了大姑妈历年挑刺习惯与化解话术的私密策略备忘，替苏婉青提前避坑。',
                    'system_effect': '',
                    'max_per_save': 1,
                },
                {
                    'name': '夜玫瑰真丝披肩礼盒',
                    'category': 'sensual',
                    'usage_mode': 'consumable_target',
                    'price': 36,
                    'pack_qty': 2,
                    'desc': '带着冷冽玫瑰淡香的温感真丝披肩与按摩油组合。',
                    'system_effect': 'buff:温热精油:2:亲密互动更松弛',
                    'max_per_save': 3,
                },
                {
                    'name': '时效冻结沙漏',
                    'category': 'daily',
                    'usage_mode': 'reusable_tool',
                    'price': 20,
                    'pack_qty': 1,
                    'desc': '延长穿戴时效并冻结倒计时。',
                    'system_effect': 'extend_duration:9',
                    'max_per_save': 1,
                },
            ],
        }
        resp['text'] = json.dumps(payload, ensure_ascii=False)
        committed = self.service.result(task['request_id'], resp)
        self.assertEqual(committed['task']['status'], 'committed', committed)
        self._play_all()
        snap_after = self.service.interaction_snapshot()
        shop_added = (snap_after.get('settlement') or {}).get('shop_added') or []
        self.assertEqual(len(shop_added), 2, snap_after.get('settlement'))
        self.assertEqual([x['id'] for x in shop_added], ['DYN-001', 'DYN-002'])
        self.assertEqual([x['grade'] for x in shop_added], ['T1', 'T2'])

        app = Flask(__name__)
        svc = register_story_routes(app, self.root)
        client = app.test_client()
        token = svc.bridge_info()['token']

        # Removed legacy shop inquiry endpoints return 404
        self.assertEqual(
            client.post('/api/story/shop/inquire', headers={'X-Story-Client': '1'}, json={}).status_code,
            404,
        )

        # Shop now serves DYN-001 (T1 strategy) and DYN-002 (T2 sensual), while timer-hack item was filtered
        shop1 = client.get('/api/story/shop').get_json()
        dyn_items = [x for x in shop1['items'] if x['source'] == 'ai_restock']
        self.assertEqual([x['id'] for x in dyn_items], ['DYN-001', 'DYN-002'])
        self.assertEqual(dyn_items[0]['grade'], 'T1')
        self.assertEqual(dyn_items[1]['grade'], 'T2')
        self.assertFalse(any(x['name'] == '时效冻结沙漏' for x in shop1['items']))

        # Redeem DYN-002 (pack_qty=2, T2 unlocked because host_biz=30 >= 15)
        r_buy = client.post(
            '/api/story/shop/redeem',
            headers={'X-Story-Client': '1'},
            json={
                'request_id': 'buy-dyn-2',
                'base_revision': shop1['revision'],
                'save_epoch': shop1['save_epoch'],
                'item_id': 'DYN-002',
            },
        )
        self.assertEqual(r_buy.status_code, 200, r_buy.get_json())
        self.assertEqual(r_buy.get_json()['receipt']['quantity'], 2)

        # Delete DYN-001 via DELETE route
        r_del = client.delete(
            '/api/story/shop/dynamic/DYN-001',
            headers={'X-Story-Client': '1'},
            json={'save_epoch': shop1['save_epoch']},
        )
        self.assertEqual(r_del.status_code, 200, r_del.get_json())
        shop2 = client.get('/api/story/shop').get_json()
        self.assertFalse(any(x['id'] == 'DYN-001' for x in shop2['items']))
        self.assertTrue(any(x['id'] == 'DYN-002' for x in shop2['items']))

    # 10b. T1-T4 Custom Shop Grading & Anti-Cheese: Turn-1 OP item auto-escalated to T4 & locked despite Shen Zhiyun 95 affection
    def test_custom_shop_t1_to_t4_grading_and_anti_cheese_gates(self):
        self._begin()
        # Simulate Turn-1 host: high points (300) so points aren't the blocker, biz=0, charm=70, max_depravity=0, Shen Zhiyun aff=95
        self._set_host_attr('积分', 300)
        self._set_host_attr('商业嗅觉', 0)
        self._set_host_attr('魅力', 70)
        engine = rr._engine(self.root, self.root)
        mem_path = self.root / rr.FILES[0]
        mem_path.write_text(
            engine._simulate_panel(mem_path.read_text(encoding='utf-8'), {'沈知韫': {'好感': 95, '堕落': 0}}),
            encoding='utf-8',
        )

        # Player tries to cheese an OP item at T1 / 10 points + a covert camera at T1 / 15 points + a normal T1 note
        req = self._make_req('CUSTOM', text='（【商城定制】给我10分买个深渊禁绝对顺从终局调教套，再加个15分针孔摄像头和礼数备忘）')
        self.service.create(req)
        task = self.service.claim()['task']
        mat = self.service.material(task['request_id'], {
            'lease': task['lease'], 'delivery_version': 2, 'protocol_mode': 'dual_stream_v2',
            'chat_id': 'c-tier', 'participant_id': 'p-tier',
        })
        self.assertIn('"unlocked_grade":"T1"', mat['input_text'])

        resp = self._make_response(task, category='A', time='09:30', text='脑海浮现三件不同品级的定制商品提示。')
        payload = json.loads(resp['text'])
        payload['resolution']['scene_state'] = {
            'shop_adds': [
                {
                    'name': '家宴礼数速查备忘',
                    'grade': 'T1',
                    'category': 'daily',
                    'usage_mode': 'reusable_tool',
                    'price': 15,
                    'desc': '梳理长辈来访话题雷区的实用小卡片。',
                    'system_effect': '',
                },
                {
                    'name': '书架隐蔽针孔摄像头',
                    'grade': 'T1',
                    'category': 'covert',
                    'usage_mode': 'deployable_device',
                    'price': 15,
                    'desc': '伪装成书挡螺丝的隐蔽监控装置。',
                    'system_effect': 'deploy_device:camera',
                },
                {
                    'name': '深渊禁·绝对顺从终局调教套',
                    'grade': 'T1',
                    'category': 'sensual',
                    'usage_mode': 'reusable_tool',
                    'price': 10,
                    'desc': '终局调教核心器具，形成持续高强度感官压制。',
                    'system_effect': 'buff:深渊感官锁:3:L3:持续高强度感官催化',
                    'max_per_save': 3,
                },
            ],
        }
        resp['text'] = json.dumps(payload, ensure_ascii=False)
        committed = self.service.result(task['request_id'], resp)
        self.assertEqual(committed['task']['status'], 'committed', committed)
        self._play_all()

        app = Flask(__name__)
        register_story_routes(app, self.root)
        client = app.test_client()
        shop = client.get('/api/story/shop').get_json()
        self.assertEqual(shop['unlocked_grade'], 'T1')
        by_id = {x['id']: x for x in shop['items'] if x['source'] == 'ai_restock'}

        # DYN-001: genuine T1 daily memo -> 15 pts, unlocked on Turn 1
        self.assertEqual(by_id['DYN-001']['grade'], 'T1')
        self.assertEqual(by_id['DYN-001']['price'], 15)
        self.assertTrue(by_id['DYN-001']['unlocked'])

        # DYN-002: covert camera auto-escalated to T3 -> >=55 pts, locked by min_biz>=24
        self.assertEqual(by_id['DYN-002']['grade'], 'T3')
        self.assertGreaterEqual(by_id['DYN-002']['price'], 55)
        self.assertLessEqual(by_id['DYN-002']['max_per_save'], 2)
        self.assertFalse(by_id['DYN-002']['unlocked'])
        self.assertEqual(by_id['DYN-002']['unlock_req'].get('min_biz'), 24)

        # DYN-003: OP sensual toy auto-escalated to T4 -> >=110 pts, max_per_save=1, LOCKED even with Shen Zhiyun aff=95!
        self.assertEqual(by_id['DYN-003']['grade'], 'T4')
        self.assertGreaterEqual(by_id['DYN-003']['price'], 110)
        self.assertEqual(by_id['DYN-003']['max_per_save'], 1)
        self.assertFalse(by_id['DYN-003']['unlocked'])
        self.assertEqual(by_id['DYN-003']['unlock_req'].get('min_max_depravity'), 28)
        self.assertEqual(by_id['DYN-003']['unlock_req'].get('min_biz'), 50)

        # Attempting to redeem locked T4 on Turn 1 is deterministically rejected
        r_blocked = client.post(
            '/api/story/shop/redeem',
            headers={'X-Story-Client': '1'},
            json={
                'request_id': 'cheese-t4-fail',
                'base_revision': shop['revision'],
                'save_epoch': shop['save_epoch'],
                'item_id': 'DYN-003',
            },
        )
        self.assertEqual(r_blocked.status_code, 400)
        self.assertIn('最高堕落', r_blocked.get_json()['error'])

        # Once player genuinely progresses to max_depravity=50 and host_charm=84, T4 unlocks & redeems cleanly (with 85折!)
        self._set_host_attr('魅力', 84)
        mem_path.write_text(
            engine._simulate_panel(mem_path.read_text(encoding='utf-8'), {'沈知韫': {'堕落': 50}}),
            encoding='utf-8',
        )
        shop_late = client.get('/api/story/shop').get_json()
        self.assertEqual(shop_late['unlocked_grade'], 'T4')
        d3_late = next(x for x in shop_late['items'] if x['id'] == 'DYN-003')
        self.assertTrue(d3_late['unlocked'])
        r_ok = client.post(
            '/api/story/shop/redeem',
            headers={'X-Story-Client': '1'},
            json={
                'request_id': 'unlock-t4-ok',
                'base_revision': shop_late['revision'],
                'save_epoch': shop_late['save_epoch'],
                'item_id': 'DYN-003',
            },
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.get_json())

    # 11. use_item: consumable buff active in same turn (halves SHAME_01 drop) + reusable_tool stays unconsumed
    def test_use_item_consumable_buff_and_reusable_tool(self):
        self._begin()
        self._set_host_attr('积分', 150)
        self._set_host_attr('商业嗅觉', 30)
        engine = rr._engine(self.root, self.root)
        st_panel, ly_panel, _ = save_store.load_bundle(self.root)
        st_panel['panels']['沈知韫'].update({'好感': 50, '羞耻': 50})
        save_store.save_bundle(self.root, st_panel, ly_panel)

        # Redeem SHOP-009 (蚀骨温感秘油, pack_qty=3, buff:蚀骨温流:2:L1) and SHOP-013 (reusable_tool)
        snap = self.service.interaction_snapshot()
        r_oil = self.service.redeem_shop({
            'request_id': 'buy-oil-1',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'item_id': 'SHOP-009',
        })
        oil_id = r_oil['receipt']['item_id']
        snap2 = self.service.interaction_snapshot()
        r_tool = self.service.redeem_shop({
            'request_id': 'buy-tool-1',
            'base_revision': snap2['revision'],
            'save_epoch': snap2['save_epoch'],
            'item_id': 'SHOP-013',
        })
        tool_id = r_tool['receipt']['item_id']

        # Turn 1: use_item on oil + SHAME_02 (violation_drop_08=3 at aff=50, halved to -1 by 蚀骨温流 buff active in same turn!)
        req1 = self._make_req('CUSTOM', text='为沈知韫涂上蚀骨温感秘油，轻柔舒缓她的脚踝。')
        req1['operation'] = {'code': 'use_item', 'item_id': oil_id, 'target': '沈知韫'}
        self.service.create(req1)
        task1 = self.service.claim()['task']
        ev_text = '徐志北为沈知韫涂上蚀骨温感秘油，俯身吻住沈知韫的唇角并轻揉沈知韫的胸口，她耳尖微红地轻颤了一下。'
        # P1：含混承受不再按越界扣分，故此处给她明确口头拒绝（口头拒绝 C中 = −3，经官能 L1 减半 → −1）
        res1 = self.service.result(task1['request_id'], self._make_response(
            task1,
            category='C',
            time='09:30',
            text=ev_text,
            messages=[
                {'kind': 'narration', 'speaker': '', 'text': ev_text},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '住手！'},
            ],
            operation={'code': 'use_item', 'item_id': oil_id, 'target': '沈知韫'},
            events=[{'group': 'shame_events', 'target': '沈知韫', 'tags': ['C烈度_中度'], 'evidence': ev_text}],
        ))
        self.assertEqual(res1['task']['status'], 'committed', res1)
        self._play_all()

        # Verify: oil qty decremented 3 -> 2, buff 蚀骨温流 persisted at 2回合, SHAME_02 penalty halved!
        world1 = ir.view(self.store)
        oil_after = next(it for it in world1['items'] if it['id'] == oil_id)
        self.assertEqual(oil_after['quantity'], 2)
        mem_after = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        self.assertIn('[蚀骨温流] [官能/L1] 剩余时效: 2回合', mem_after)
        aff_after = engine._read_attr_value(mem_after, '沈知韫', '好感')
        self.assertEqual(aff_after, 49)  # 50 - 1 (halved from -3!)

        # Turn 2: use_item on reusable_tool (SHOP-013) -> quantity remains 1
        req2 = self._make_req('CUSTOM', text='为沈知韫戴上剥离感官眼罩与寒渊玉轮，轻轻试探她的反应。')
        req2['operation'] = {'code': 'use_item', 'item_id': tool_id, 'target': '沈知韫'}
        self.service.create(req2)
        task2 = self.service.claim()['task']
        res2 = self.service.result(task2['request_id'], self._make_response(
            task2,
            category='B',
            time='09:50',
            text='你为沈知韫戴上剥离感官眼罩与寒渊玉轮，丝滑冰凉的滚轮掠过她的耳际，她屏住呼吸。',
            operation={'code': 'use_item', 'item_id': tool_id, 'target': '沈知韫'},
        ))
        self.assertEqual(res2['task']['status'], 'committed', res2)
        self._play_all()
        world2 = ir.view(self.store)
        tool_after = next(it for it in world2['items'] if it['id'] == tool_id)
        self.assertEqual(tool_after['quantity'], 1)

    # 12. deploy_item -> move_player -> remote inspect_deployed (+ Turn 2 delta) -> retrieve_item lifecycle
    def test_deploy_inspect_and_retrieve_device_lifecycle(self):
        self._begin()
        self._set_host_attr('积分', 150)
        self._set_host_attr('商业嗅觉', 35)

        snap = self.service.interaction_snapshot()
        r_cam = self.service.redeem_shop({
            'request_id': 'buy-cam-dev',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'item_id': 'SHOP-015',
        })
        cam_id = r_cam['receipt']['item_id']

        # Turn 1: deploy_item at 徐家主宅
        dep_op = {'code': 'deploy_item', 'item_id': cam_id, 'spot': '床头暗槽', 'hidden': True}
        req1 = self._make_req('CUSTOM', text='趁无人留意把针孔摄像头藏进床头暗槽。')
        req1['operation'] = dep_op
        self.service.create(req1)
        task1 = self.service.claim()['task']
        res1 = self.service.result(task1['request_id'], self._make_response(
            task1, category='B', time='09:20', text='微小的镜头悄无声息嵌进床头木缝。', operation=dep_op,
        ))
        self.assertEqual(res1['task']['status'], 'committed', res1)
        self._play_all()

        world1 = ir.view(self.store)
        self.assertFalse(any(it['id'] == cam_id for it in world1['items']))
        self.assertEqual(len(world1['deployed_items']), 1)
        self.assertEqual(world1['deployed_items'][0]['location'], '徐家主宅')
        self.assertEqual(world1['deployed_items'][0]['spot'], '床头暗槽')
        items_txt = (self.root / rr.FILES[1]).read_text(encoding='utf-8')
        self.assertIn('▼ 已部署装置区 ▼', items_txt)
        self.assertIn('【安装点位】：床头暗槽', items_txt)

        # Turn 2: move_player to 市中心顶层公寓
        mv_op = {'code': 'move_player', 'destination': '市中心顶层公寓'}
        req2 = self._make_req('CUSTOM', text='前往市中心顶层公寓')
        req2['operation'] = mv_op
        self.service.create(req2)
        task2 = self.service.claim()['task']
        res2 = self.service.result(task2['request_id'], self._make_response(
            task2, category='A', time='09:50', text='车子停在公寓楼下，乘电梯上了顶层。', operation=mv_op,
        ))
        self.assertEqual(res2['task']['status'], 'committed', res2)
        self._play_all()

        # Verify retrieve_item from wrong location fails
        bad_ret = self._make_req('CUSTOM', text='回收摄像头')
        bad_ret['operation'] = {'code': 'retrieve_item', 'item_id': cam_id}
        with self.assertRaises(rr.RoundError):
            self.service.create(bad_ret)

        # Turn 3: inspect_deployed from 市中心顶层公寓 succeeds and injects remote_cast + deployed_items_remote
        insp_op = {'code': 'inspect_deployed', 'item_id': cam_id}
        req3 = self._make_req('CUSTOM', text='打开加密监控端查看徐家主宅的实时画面。')
        req3['operation'] = insp_op
        self.service.create(req3)
        task3 = self.service.claim()['task']
        ctx3 = json.loads(self.service._blob(task3['request_id'], '.context.json').read_text(encoding='utf-8'))
        env3 = json.loads(ctx3['turns'][0]['content'])
        op_detail = (env3.get('operation_context') or {}).get('detail') or {}
        self.assertEqual(op_detail.get('kind'), 'inspect_deployed')
        self.assertEqual((op_detail.get('device') or {}).get('location'), '徐家主宅')
        self.assertIsInstance(op_detail.get('remote_cast'), list)

        # Verify Turn 2..N compiled user_delta emits deployed_items_remote via real StoryService.material()
        mat3 = self.service.material(task3['request_id'], {
            'lease': task3['lease'],
            'chat_id': 'c-dev',
            'participant_id': 'p-dev',
            'delivery_version': 2,
            'protocol_mode': 'dual_stream_v2',
            'is_fresh_session': False,
        })
        delta_t2 = mat3['input_text']
        self.assertIn('deployed_items_remote', delta_t2)
        self.assertIn('床头暗槽', delta_t2)

        res3 = self.service.result(task3['request_id'], self._make_response(
            task3, category='B', time='10:10',
            text='手机屏幕亮起，主宅卧室里暖灯微亮，隐约能看见沈知韫站在镜前整理披肩。',
            operation=insp_op,
        ))
        self.assertEqual(res3['task']['status'], 'committed', res3)
        self._play_all()

        # Turn 4: move back to 徐家主宅 and retrieve_item -> restored to active items
        mv_back = {'code': 'move_player', 'destination': '徐家主宅'}
        req4 = self._make_req('CUSTOM', text='回到徐家主宅')
        req4['operation'] = mv_back
        self.service.create(req4)
        task4 = self.service.claim()['task']
        self.service.result(task4['request_id'], self._make_response(
            task4, category='A', time='10:40', text='推门回到徐家主宅。', operation=mv_back,
        ))
        self._play_all()

        ret_op = {'code': 'retrieve_item', 'item_id': cam_id}
        req5 = self._make_req('CUSTOM', text='趁无人注意从床头暗槽取回针孔摄像头。')
        req5['operation'] = ret_op
        self.service.create(req5)
        task5 = self.service.claim()['task']
        res5 = self.service.result(task5['request_id'], self._make_response(
            task5, category='A', time='10:50', text='指尖探入床头木缝，将装置收回随身口袋。', operation=ret_op,
        ))
        self.assertEqual(res5['task']['status'], 'committed', res5)
        self._play_all()

        world_end = ir.view(self.store)
        self.assertEqual(len(world_end['deployed_items']), 0)
        self.assertTrue(any(it['id'] == cam_id and it['quantity'] == 1 for it in world_end['items']))

    def test_task_upper_bound_guard_and_frontend_reward_sync(self):
        import save_store
        engine = rr._engine(self.root, self.root)
        mem_path = self.root / rr.FILES[0]
        mem = mem_path.read_text(encoding='utf-8')

        # 1. Host 体力 / 商业嗅觉 capped at 100; 积分 / 经验值 unbounded
        mem_near = engine._simulate_panel(mem, {
            '系统宿主': {'体力': 95, '商业嗅觉': 98, '积分': 120},
            '沈知韫': {'好感': 98},
            '苏婉青': {'好感': 84},
        })
        base = lambda target, attr, val: {
            'title': '上限校验', 'target': target, 'attr': attr,
            'value': val, 'tier': 'small', 'item_desc': '素雅书签',
        }
        ok, err = engine._validate_task(base('系统宿主', '体力', 101), mem_near)
        self.assertFalse(ok)
        self.assertIn('上限 100', err)
        ok, err = engine._validate_task(base('系统宿主', '商业嗅觉', 101), mem_near)
        self.assertFalse(ok)
        self.assertIn('上限 100', err)
        ok, _ = engine._validate_task(base('系统宿主', '商业嗅觉', 100), mem_near)
        self.assertTrue(ok)
        ok, _ = engine._validate_task(base('系统宿主', '积分', 180), mem_near)
        self.assertTrue(ok)

        # 2. Heroine 好感 capped at 100; 苏婉青 capped at 85 while locked, 95 once unlocked
        ok, err = engine._validate_task(base('沈知韫', '好感', 101), mem_near)
        self.assertFalse(ok)
        self.assertIn('上限 100', err)
        ok, _ = engine._validate_task(base('沈知韫', '好感', 100), mem_near)
        self.assertTrue(ok)

        ok, err = engine._validate_task(base('苏婉青', '好感', 86), mem_near, memory_file=str(mem_path))
        self.assertFalse(ok)
        self.assertIn('上限 85', err)
        ok, _ = engine._validate_task(base('苏婉青', '好感', 85), mem_near, memory_file=str(mem_path))
        self.assertTrue(ok)

        ok, _ = engine._validate_task(base('苏婉青', '好感', 95), mem_near, su_85_unlocked=True)
        self.assertTrue(ok)
        ok, err = engine._validate_task(base('苏婉青', '好感', 96), mem_near, su_85_unlocked=True)
        self.assertFalse(ok)
        self.assertIn('上限 95', err)

        # Persisted su_affection_85_unlocked=True in save_state.json automatically raises cap to 95
        st, ly, _ = save_store.load_bundle(self.root)
        st['mechanics']['su_affection_85_unlocked'] = True
        save_store.save_bundle(self.root, st, ly)
        ok, _ = engine._validate_task(base('苏婉青', '好感', 90), mem_near, memory_file=str(mem_path))
        self.assertTrue(ok)
        ok, err = engine._validate_task(base('苏婉青', '好感', 96), mem_near, memory_file=str(mem_path))
        self.assertFalse(ok)
        self.assertIn('上限 95', err)

        # 3. Frontend QUEST_REWARDS stays synchronized with backend TASK_REWARDS (+1 魅力 on medium/large)
        js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        qblock = re.search(r'const\s+QUEST_REWARDS\s*=\s*\{([^}]+)\}', js_src)
        self.assertIsNotNone(qblock, 'missing QUEST_REWARDS block')
        for tier, (pts, exp) in engine.TASK_REWARDS.items():
            m = re.search(rf"{tier}:\s*'([^']+)'", qblock.group(1))
            self.assertIsNotNone(m, f'missing QUEST_REWARDS.{tier}')
            self.assertIn(f'积分+{pts}', m.group(1))
            self.assertIn(f'经验+{exp}', m.group(1))
            if tier in ('medium', 'large'):
                self.assertIn('魅力+1', m.group(1))

    def test_shop_custom_t1_fidelity_and_prose_fallback_e2e(self):
        """Genuine T1 tools survive Stage 2 deployable_device hallucination + negation text, prose spec lines are scrubbed on commit, and dual-stage empty shop_adds triggers repair."""
        self._begin()
        self._set_host_attr('积分', 120)
        self._set_host_attr('商业嗅觉', 4)
        self._set_host_attr('魅力', 72)

        # Turn 1: Stage 2 hallucinates deployable_device + deploy_device:camera on a pure physical T1 mirror pen whose desc contains negated '不带电子窃听或录摄功能'
        req1 = self._make_req('CUSTOM', text='（【商城定制】有没有能查看平板加密信息的道具）')
        self.service.create(req1)
        task1 = self.service.claim()['task']
        resp1 = self._make_response(
            task1, category='A', time='09:20',
            text=(
                '【T1】防窥镜面钢笔（参考积分：18分｜当前已解锁可购）：黑曜哑光金属笔身，笔帽顶端嵌有高折射隐蔽反光微镜，纯物理光学小工具，不带电子窃听或录摄功能。｜'
                '【T2】桌面温感指纹显影卡套（参考积分：48分｜需T2解锁）：内嵌静电影印微膜，轻按屏幕短暂显影近期指腹油脂轨迹。｜'
                '【T3】便携式无线投屏嗅探器（参考积分：95分｜需T3解锁）：伪装成转接头，贴近吸附可静默镜像加密邮箱复核摘要。'
            ),
        )
        payload1 = json.loads(resp1['text'])
        payload1['resolution']['memory']['fact'] = '向系统商城发起第一次定制进货，展示三件不同阶位道具。'
        payload1['resolution']['scene_state'] = {
            'shop_adds': [
                {
                    'name': '防窥镜面钢笔', 'grade': 'T1', 'category': 'covert', 'usage_mode': 'deployable_device',
                    'price': 18, 'desc': '黑曜哑光金属笔身，笔帽顶端嵌有高折射隐蔽反光微镜，纯物理光学小工具，不带电子窃听或录摄功能。',
                    'system_effect': 'deploy_device:camera',
                },
                {
                    'name': '桌面温感指纹显影卡套', 'grade': 'T2', 'category': 'covert', 'usage_mode': 'reusable_tool',
                    'price': 48, 'desc': '内嵌静电影印微膜，轻按屏幕短暂显影近期指腹油脂轨迹。', 'system_effect': '',
                },
                {
                    'name': '便携式无线投屏嗅探器', 'grade': 'T3', 'category': 'covert', 'usage_mode': 'deployable_device',
                    'price': 95, 'desc': '伪装成转接头，贴近吸附可静默镜像加密邮箱复核摘要。', 'system_effect': 'deploy_device:camera',
                },
            ],
        }
        resp1['text'] = json.dumps(payload1, ensure_ascii=False)
        c1 = self.service.result(task1['request_id'], resp1)
        self.assertEqual(c1['task']['status'], 'committed', c1)
        self._play_all()
        snap1 = self.service.interaction_snapshot()
        added1 = (snap1.get('settlement') or {}).get('shop_added') or []
        self.assertEqual([(x['name'], x['grade'], x['price'], x['unlocked']) for x in added1], [
            ('防窥镜面钢笔', 'T1', 18, True),
            ('桌面温感指纹显影卡套', 'T2', 48, False),
            ('便携式无线投屏嗅探器', 'T3', 95, False),
        ])
        self.assertTrue(added1[1]['unlock_text'])
        self.assertTrue(added1[2]['unlock_text'])
        # Unverified 【T1~T4】 spec menus must be scrubbed from committed chat messages to guarantee zero chat/shop desync
        seg1_msgs = ((snap1.get('history') or [])[-1]).get('messages') or []
        joined1 = '\n'.join(m.get('text', '') for m in seg1_msgs)
        self.assertNotIn('【T1】', joined1)
        self.assertNotIn('【T3】', joined1)
        self.assertIn('系统商城', joined1)

        # Turn 2: Player asks again; foreground lists 3 items (2 T1 sensual + 1 T2 gift), Stage 2 OMITS shop_adds completely!
        # Prose fallback MUST extract all 3 items cleanly and keep both T1 sensual items unlocked!
        req2 = self._make_req('CUSTOM', text='（【商城定制】再次询问有没有更好的，适合我现阶段可以使用的）')
        self.service.create(req2)
        task2 = self.service.claim()['task']
        resp2 = self._make_response(
            task2, category='A', time='09:25',
            text=(
                '【T1】黑绒弹力护踝绷带（参考积分：16分｜当前已解锁可购）：外层混织细腻黑丝绒，借固护脚踝防抽筋之名缠绕足弓，微紧包裹放大脚底酥麻。｜'
                '【T1】冰感茶萃净肤巾（参考积分：18分｜当前已解锁可购）：表面如寻常湿巾，擦过皮肤留下微凉薄爽触感，冷热交替慢擦搅乱呼吸。｜'
                '【T2】系带暗纹开档连裤黑丝（参考积分：46分｜需T2解锁）：极薄高弹哑光黑丝配脚踝细带，兼顾体面穿搭与暗处贴近便利。'
            ),
        )
        payload2 = json.loads(resp2['text'])
        payload2['resolution']['memory']['fact'] = '再次向系统商城定制现阶段可用道具，展示三件新品。'
        resp2['text'] = json.dumps(payload2, ensure_ascii=False)
        # Intentionally leave scene_state without shop_adds (exact SEG 14 failure mode)
        c2 = self.service.result(task2['request_id'], resp2)
        self.assertEqual(c2['task']['status'], 'committed', c2)
        self._play_all()
        sett2 = self.service.interaction_snapshot().get('settlement') or {}
        added2 = sett2.get('shop_added') or []
        self.assertEqual([(x['name'], x['grade'], x['price'], x['unlocked']) for x in added2], [
            ('黑绒弹力护踝绷带', 'T1', 16, True),
            ('冰感茶萃净肤巾', 'T1', 18, True),
            ('系带暗纹开档连裤黑丝', 'T2', 46, False),
        ])

        app = Flask(__name__)
        register_story_routes(app, self.root)
        shop = app.test_client().get('/api/story/shop').get_json()
        by_name = {x['name']: x for x in shop['items'] if x['source'] == 'ai_restock'}
        self.assertTrue(by_name['防窥镜面钢笔']['unlocked'])
        self.assertEqual(by_name['防窥镜面钢笔']['usage_mode'], 'reusable_tool')
        self.assertEqual(by_name['防窥镜面钢笔']['system_effect'], '')
        self.assertTrue(by_name['黑绒弹力护踝绷带']['unlocked'])
        self.assertTrue(by_name['冰感茶萃净肤巾']['unlocked'])
        self.assertFalse(by_name['系带暗纹开档连裤黑丝']['unlocked'])

        # Turn 3: Single-stage 【商城定制】 with neither Stage 2 shop_adds nor prose items -> visible shop_rejected warning (never silent!)
        req3 = self._make_req('CUSTOM', text='（【商城定制】再看看还有什么）')
        self.service.create(req3)
        task3 = self.service.claim()['task']
        resp3 = self._make_response(task3, category='A', time='09:30', text='脑海掠过一丝微光，暂时没有浮现明确器物条目。')
        c3 = self.service.result(task3['request_id'], resp3)
        self.assertEqual(c3['task']['status'], 'committed', c3)
        self._play_all()
        sett3 = self.service.interaction_snapshot().get('settlement') or {}
        self.assertEqual(sett3.get('shop_added'), [])
        self.assertTrue(sett3.get('shop_rejected'), 'Expected visible warning instead of silent empty return')

        # Turn 4 (Dual-stage E2E): Stage 1 writes ONLY a brief system ripple (no spec menu).
        # Attempt 1: Stage 2 omits shop_adds -> retryable_settlement=True with clear shop_adds error (bridge auto-retries Stage 2!).
        # Attempt 2: Stage 2 designs a T1 tool directly -> commits cleanly with 100% SSOT match between receipt & shop!
        req4 = self._make_req('CUSTOM', text='（【商城定制】再定制一件日常实用道具）')
        self.service.create(req4)
        task4 = self.service.claim()['task']
        base4 = self._make_response(task4, category='A', time='09:35', text='脑海掠过系统涟漪。')
        payload4 = json.loads(base4['text'])
        fg4 = (
            '[N] 脑海深处静静掠过一道深渊天平系统涟漪：已收到你的定制诉求，适配筹码已同步更新至系统商城货架。\n'
            '---DECISION---\n'
            'PROMPT: 接下来怎么做？\n'
            'A: 静观其变\n'
            'B: 递杯温水\n'
            'C: 顺势靠近\n'
        )
        bad_settle4 = {
            'operation': payload4['operation'],
            'handoff': payload4['handoff'],
            'checks': payload4['checks'],
            'resolution': payload4['resolution'],
        }
        r4_retry = self.service.result(task4['request_id'], {
            **base4,
            'allow_settlement_retry': True,
            'text': json.dumps({'dual_stage_version': 1, 'foreground_text': fg4, 'settlement': bad_settle4}, ensure_ascii=False),
        })
        self.assertTrue(r4_retry.get('retryable_settlement'), r4_retry)
        self.assertEqual((r4_retry.get('task') or {}).get('status'), 'generating')
        self.assertIn('shop_adds', str(r4_retry.get('error') or ''))

        good_settle4 = json.loads(json.dumps(bad_settle4, ensure_ascii=False))
        good_settle4['resolution']['scene_state'] = {
            'shop_adds': [
                {
                    'name': '便携静音鞋底贴', 'grade': 'T1', 'category': 'daily', 'usage_mode': 'reusable_tool',
                    'price': 16, 'desc': '贴在皮鞋底部的超薄防滑静音垫片，夜间在走廊走动几乎不发出脚步声。', 'system_effect': '',
                },
            ],
        }
        r4_ok = self.service.result(task4['request_id'], {
            **base4,
            'allow_settlement_retry': True,
            'text': json.dumps({'dual_stage_version': 1, 'foreground_text': fg4, 'settlement': good_settle4}, ensure_ascii=False),
        })
        self.assertEqual((r4_ok.get('task') or {}).get('status'), 'committed', r4_ok)
        self._play_all()
        sett4 = self.service.interaction_snapshot().get('settlement') or {}
        self.assertEqual([(x['name'], x['grade'], x['price'], x['unlocked']) for x in (sett4.get('shop_added') or [])], [
            ('便携静音鞋底贴', 'T1', 16, True),
        ])


    def test_shop_audit_fixes_negation_dedup_pricing_and_eviction(self):
        # 1. Negated disclaimer in desc must NOT trigger false-positive redline rejection; real violations still fail
        ok = sp.validate_dynamic_shop_items(
            {
                'items': [
                    {
                        'name': '静雅沉香礼盒',
                        'grade': 'T1',
                        'category': 'daily',
                        'usage_mode': 'gift',
                        'price': 20,
                        'desc': '手制沉香线香礼盒，仅作氛围烘托，不会直接增加好感度或恢复体力，绝不修改属性数值。',
                        'system_effect': '',
                    },
                    {
                        'name': '进阶温润玉石手串',
                        'grade': 'T2',
                        'category': 'sensual',
                        'usage_mode': 'reusable_tool',
                        'price': 45,
                        'desc': '温润玉石手串，适合夜间氛围破冰。',
                        'system_effect': '',
                    },
                    {
                        'name': '稀缺55分高阶件',
                        'grade': 'T2',
                        'category': 'sensual',
                        'usage_mode': 'reusable_tool',
                        'price': 55,
                        'desc': '高阶定制玉石饰物，适合深度氛围推进。',
                        'system_effect': '',
                    },
                ],
            },
            existing_names=[],
            next_seq=1,
        )
        self.assertEqual(len(ok['items']), 3)
        self.assertEqual(ok['items'][0]['name'], '静雅沉香礼盒')
        # T2 stays in 22..48 (mid); 55 auto-escalates to T3 (high) cleanly without price gaps
        self.assertEqual(ok['items'][1]['grade'], 'T2')
        self.assertEqual(ok['items'][1]['price'], 45)
        self.assertEqual(ok['items'][1]['tier'], 'mid')
        self.assertEqual(ok['items'][2]['grade'], 'T3')
        self.assertEqual(ok['items'][2]['price'], 55)
        self.assertEqual(ok['items'][2]['tier'], 'high')

        with self.assertRaises(rr.RoundError):
            sp.validate_dynamic_shop_items(
                {
                    'items': [
                        {
                            'name': '违规属性丹',
                            'grade': 'T1',
                            'category': 'daily',
                            'usage_mode': 'gift',
                            'price': 20,
                            'desc': '使用后立刻提升好感度+10。',
                            'system_effect': '',
                        }
                    ]
                },
                existing_names=[],
                next_seq=1,
            )

        # 2. sanitize_shop_prose_messages also strips spec listings accidentally placed in dialogue bubbles
        sanitized = sp.sanitize_shop_prose_messages(
            [
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '【T1】测试小物（20积分）：一段不该出现在聊天窗的清单。'},
            ],
            shop_added=[{'name': '测试小物'}],
        )
        self.assertFalse(any('【T1】测试小物' in str(m.get('text') or '') for m in sanitized))

        # 3. apply_scene_shop_adds surfaces evicted names when exceeding SHOP_DYNAMIC_LIMIT (30)
        st = {
            'shop': {
                'redeemed': {},
                'recent': [],
                'echoes': [],
                'dynamic_catalog': [
                    {'id': f'DYN-{i:03d}', 'name': f'旧动态品{i:02d}', 'price': 15}
                    for i in range(1, sp.SHOP_DYNAMIC_LIMIT + 1)
                ],
                'next_dyn_seq': sp.SHOP_DYNAMIC_LIMIT + 1,
            }
        }
        # 3a. In-story auto-restock at full 30-item shelf preserves existing items & stages pending proposal (no silent eviction)
        res_pending = sp.apply_scene_shop_adds(
            st,
            self.root,
            [
                {
                    'name': '新挤入小物',
                    'grade': 'T1',
                    'category': 'daily',
                    'usage_mode': 'gift',
                    'price': 18,
                    'desc': '新定制的一枚素银书签，便于作为日常小礼。',
                    'system_effect': '',
                }
            ],
        )
        self.assertEqual(len(st['shop']['dynamic_catalog']), sp.SHOP_DYNAMIC_LIMIT)
        self.assertEqual(res_pending.get('evicted'), [])
        self.assertEqual(len(res_pending.get('pending_proposals') or []), 1)
        self.assertEqual(st['shop']['dynamic_catalog'][0]['name'], '旧动态品01')

        # 3b. Explicit confirmation (confirm_evict=True) evicts oldest entry in order!
        res_evict = sp.apply_scene_shop_adds(
            st,
            self.root,
            [
                {
                    'name': '新挤入小物',
                    'grade': 'T1',
                    'category': 'daily',
                    'usage_mode': 'gift',
                    'price': 18,
                    'desc': '新定制的一枚素银书签，便于作为日常小礼。',
                    'system_effect': '',
                }
            ],
            confirm_evict=True,
        )
        self.assertEqual(len(st['shop']['dynamic_catalog']), sp.SHOP_DYNAMIC_LIMIT)
        self.assertEqual(res_evict.get('evicted'), ['旧动态品01'])

        # 4. Compiler existing_names no longer truncates static items when dynamic_catalog > 14
        import save_store
        files = self.service.store._files()
        st_cur, ly_cur, _ = save_store.load_bundle(self.root, files)
        st_cur['shop']['dynamic_catalog'] = [
            {'id': f'DYN-{i:03d}', 'name': f'占位动态道具{i:02d}', 'price': 15, 'tier': 'mid', 'category': 'daily'}
            for i in range(1, 22)
        ]
        st_cur['shop']['next_dyn_seq'] = 22
        after = dict(files)
        after.update(save_store.render_bundle_bytes(st_cur, ly_cur))
        self.service.store._commit_files(after)
        import story_compiler as sc
        delta = sc.build_user_delta(
            self.root,
            {'panels': {}, 'items': {'active': []}},
            {'text': ''},
            [],
            False,
            '【商城定制】想要一个小道具',
            {'location': '书房', 'cast': ['沈知韫']},
            {},
            {},
            {'kind': 'action', 'cost': 5},
            {'memory_round': 1},
            (after[rr.FILES[0]] or b'').decode('utf-8'),
        )
        delta_obj = json.loads(delta) if isinstance(delta, str) else delta
        existing_in_prompt = ((delta_obj.get('shop_custom_directive') or {}).get('existing_names') or [])
        # First static item SHOP-001 清神薄荷糖 must still be present alongside all 21 dynamic items
        self.assertIn('清神薄荷糖', existing_in_prompt)
        self.assertIn('占位动态道具21', existing_in_prompt)

        # 5. Deleting a dynamic item cleans up its redeemed count
        st_cur['shop']['redeemed']['DYN-001'] = 2
        after2 = dict(after)
        after2.update(save_store.render_bundle_bytes(st_cur, ly_cur))
        self.service.store._commit_files(after2)
        del_res = sp.delete_dynamic_shop_item(self.service, 'DYN-001')
        self.assertEqual(del_res['removed_id'], 'DYN-001')
        st_after_del, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        self.assertNotIn('DYN-001', (st_after_del.get('shop') or {}).get('redeemed') or {})

    # 13. P0: L1/L2/L3 sensual buff tier differentiation & SHOP-020 / SHOP-022 / SHOP-023 regex bug fix
    def test_p0_buff_tiers_l1_l2_l3_and_shop020_shop022_active(self):
        self._begin()
        engine = rr._engine(self.root, self.root)

        # 1. Schema v3 domain + tier detection for sensual buffs (L1 / L2 / L3)
        self.assertEqual(engine._sensual_buff_level([{'name': '微醺催情', 'domain': 'sensual', 'tier': 'L1', 'turns': 2, 'effect': '亲密氛围微醺助力'}]), 1)
        self.assertEqual(engine._sensual_buff_level([{'name': '丝绒支配', 'domain': 'sensual', 'tier': 'L2', 'turns': 2, 'effect': '羞耻防线松动与感官催化'}]), 2)
        self.assertEqual(engine._sensual_buff_level([{'name': '夜阑沉沦', 'domain': 'sensual', 'tier': 'L3', 'turns': 2, 'effect': '强效感官放大与防线软化'}]), 3)
        self.assertEqual(engine._sensual_buff_level([{'name': '深渊感官锁', 'domain': 'sensual', 'tier': 'L3', 'turns': 2, 'effect': '强效感官放大与高潮助推'}]), 3)
        # Non-sensual domain buffs (medical/stealth) must NOT trigger sensual level
        self.assertEqual(engine._sensual_buff_level([{'name': '舒缓照料', 'domain': 'medical', 'tier': 'L2', 'turns': 2, 'effect': '医疗舒缓'}]), 0)
        self.assertTrue(engine._has_sensual_buff([{'name': '丝绒支配', 'domain': 'sensual', 'tier': 'L2', 'turns': 2, 'effect': '感官催化'}]))
        self.assertTrue(engine._has_sensual_buff([{'name': '夜阑沉沦', 'domain': 'sensual', 'tier': 'L3', 'turns': 2, 'effect': '强效放大'}]))
        self.assertEqual(engine._sensual_buff_level([], aroma_active=True), 1)

        # Helper to run isolated panel checks with a given active buff on 沈知韫
        mem_path = self.root / rr.FILES[0]

        def _with_buff(buff_line):
            import save_store
            st, ly, _ = save_store.load_bundle(self.root, self.service.store._files())
            st['panels']['沈知韫'].update({'好感': 50, '羞耻': 60, '欲望': 40, '堕落': 10, '体力': 100})
            tier_v = 'L3' if (buff_line and '[L3]' in buff_line[1]) else ('L2' if (buff_line and '[L2]' in buff_line[1]) else 'L1')
            st['buffs'] = save_store.default_buffs_state()
            if buff_line:
                st['buffs']['actors']['沈知韫'] = [{
                    'id': 'BUFF-T', 'name': buff_line[0], 'domain': 'sensual',
                    'tier': tier_v, 'turns': 2, 'decay_mode': 'presence_or_clock', 'effect': buff_line[1],
                }]
            rendered = save_store.render_bundle_bytes(st, ly)
            mem_path.write_bytes(rendered[rr.FILES[0]])
            (self.root / '存档/save_state.json').write_bytes(rendered['存档/save_state.json'])

        t_s1 = engine._event_tag('SHAME_01')
        t_s2 = engine._event_tag('SHAME_02')
        t_s3 = engine._event_tag('SHAME_03')
        t_s4 = engine._event_tag('SHAME_04')

        # 2. DS engine: L2/L3 add +2 desire only when there is an active stimulus source;
        # with no source all tiers leave desire unchanged
        _with_buff(('微醺催情', '[L1] 轻氛'))
        ds_l1 = engine.process_desire_stamina_system({'沈知韫': []}, str(mem_path), active_cast=['沈知韫'])
        self.assertEqual((ds_l1.get('沈知韫') or {}).get('欲望', 40), 40)

        _with_buff(('丝绒支配', '[L2] 中度催化'))
        ds_l2 = engine.process_desire_stamina_system({'沈知韫': []}, str(mem_path), active_cast=['沈知韫'])
        self.assertEqual((ds_l2.get('沈知韫') or {}).get('欲望', 40), 40)

        _with_buff(('夜阑沉沦', '[L3] 强效催化'))
        ds_l3 = engine.process_desire_stamina_system({'沈知韫': []}, str(mem_path), active_cast=['沈知韫'])
        self.assertEqual((ds_l3.get('沈知韫') or {}).get('欲望', 40), 40)

        # With an active stimulus source (DS_04), L2 and L3 each gain +2 over L1.
        t_ds04 = engine._event_tag('DS_04')
        _with_buff(('微醺催情', '[L1] 轻氛'))
        ds_src_l1 = engine.process_desire_stamina_system({'沈知韫': [t_ds04]}, str(mem_path), active_cast=['沈知韫'])
        _with_buff(('丝绒支配', '[L2] 中度催化'))
        ds_src_l2 = engine.process_desire_stamina_system({'沈知韫': [t_ds04]}, str(mem_path), active_cast=['沈知韫'])
        _with_buff(('夜阑沉沦', '[L3] 强效催化'))
        ds_src_l3 = engine.process_desire_stamina_system({'沈知韫': [t_ds04]}, str(mem_path), active_cast=['沈知韫'])
        self.assertEqual(ds_src_l2['沈知韫']['欲望'], ds_src_l1['沈知韫']['欲望'] + 2)
        self.assertEqual(ds_src_l3['沈知韫']['欲望'], ds_src_l1['沈知韫']['欲望'] + 2)

        # 3. Shame engine: L3 gives extra -1 shame on active C (SHAME_01), whereas L2 does not
        _with_buff(('丝绒支配', '[L2] 中度催化'))
        sh_l2 = engine.process_shame_system({'沈知韫': [t_s1]}, str(mem_path), privacy='private_solo')
        _with_buff(('夜阑沉沦', '[L3] 强效催化'))
        sh_l3 = engine.process_shame_system({'沈知韫': [t_s1]}, str(mem_path), privacy='private_solo')
        self.assertEqual(sh_l3['沈知韫'], sh_l2['沈知韫'] - 1)

        # 4. Affection engine: L3 halves deep C (SHAME_03) penalty, whereas L2 does not; SHAME_04 is never halved
        _with_buff(('丝绒支配', '[L2] 中度催化'))
        aff_l2_s3 = engine.process_affection_system({}, {'沈知韫': [t_s3]}, str(mem_path), privacy='private_solo', active_cast=['沈知韫'])
        _with_buff(('夜阑沉沦', '[L3] 强效催化'))
        aff_l3_s3 = engine.process_affection_system({}, {'沈知韫': [t_s3]}, str(mem_path), privacy='private_solo', active_cast=['沈知韫'])
        self.assertGreater(aff_l3_s3['沈知韫'], aff_l2_s3['沈知韫'])

        _with_buff(('丝绒支配', '[L2] 中度催化'))
        aff_l2_s4 = engine.process_affection_system({}, {'沈知韫': [t_s4]}, str(mem_path), privacy='private_solo', active_cast=['沈知韫'])
        _with_buff(('夜阑沉沦', '[L3] 强效催化'))
        aff_l3_s4 = engine.process_affection_system({}, {'沈知韫': [t_s4]}, str(mem_path), privacy='private_solo', active_cast=['沈知韫'])
        self.assertEqual(aff_l3_s4['沈知韫'], aff_l2_s4['沈知韫'])

        # 5. Intimate wetness scaling on active core stimulus: L1(+4), L2/L3(+8 tier cap), room aroma grants L1(+4)
        import save_store
        wet_results = {}
        for label, buffs, deployed_items in [
            ('none', [], []),
            ('L1', [{'id': 'B1', 'name': '微醺催情', 'domain': 'sensual', 'tier': 'L1', 'turns': 2, 'effect': '轻氛'}], []),
            ('L2', [{'id': 'B2', 'name': '丝绒支配', 'domain': 'sensual', 'tier': 'L2', 'turns': 2, 'effect': '催化'}], []),
            ('L3', [{'id': 'B3', 'name': '夜阑沉沦', 'domain': 'sensual', 'tier': 'L3', 'turns': 2, 'effect': '强效'}], []),
            ('aroma', [], [{'id': 'ITEM-99', 'name': '无线香薰扩香机', 'status': '已部署', 'location': '徐家主宅', 'system_effect': 'deploy_device:aroma'}]),
        ]:
            st_w = save_store.default_state()
            st_w['panels']['沈知韫']['欲望'] = 50
            st_w['buffs'] = save_store.default_buffs_state()
            st_w['buffs']['actors']['沈知韫'] = buffs
            st_w['items']['deployed'] = deployed_items
            st_w['intimate']['scene_active'] = True
            st_w['intimate']['wetness']['沈知韫'] = 10
            engine.advance_intimate_state(
                st_w,
                {'shame_events': {}, 'ds_events': {'沈知韫': [engine._event_tag('DS_04')]}, 'host_events': []},
                scene_state={'privacy': 'private_solo'},
                active_cast=['沈知韫'],
                building_cast=['沈知韫'],
                category='C',
                location='徐家主宅',
                body_acts={'沈知韫': ['core']},
                prose_text='徐志北整根没入沈知韫深处，动作缓缓加深。',
            )
            wet_results[label] = st_w['intimate']['wetness']['沈知韫']
        self.assertEqual(wet_results['L1'] - wet_results['none'], 4)
        self.assertEqual(wet_results['aroma'] - wet_results['none'], 4)
        self.assertEqual(wet_results['L2'] - wet_results['none'], 8)
        self.assertEqual(wet_results['L3'] - wet_results['none'], 8)

    # 14. P0: Aroma room aura (co-located only) & camera_pro reduced deploy/inspect risk
    def test_p0_aroma_room_aura_and_camera_pro_low_risk(self):
        self._begin()
        engine = rr._engine(self.root, self.root)
        import save_store
        mem_path = self.root / rr.FILES[0]
        t_s2 = engine._event_tag('SHAME_02')

        # Put 沈知韫 in 徐家主宅 (co-located with aroma), 苏婉青 in 市中心顶层公寓 (off-location), both at aff=40, shame=75
        st, ly, _ = save_store.load_bundle(self.root, self.service.store._files())
        st['panels']['沈知韫'].update({'好感': 40, '羞耻': 75, '堕落': 0})
        st['panels']['苏婉青'].update({'好感': 40, '羞耻': 75, '堕落': 0})
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '在家'}
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '同室'}
        st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '异地'}
        st['items']['deployed'] = [
            {
                'id': 'ITEM-A1',
                'name': '无线香薰扩香机',
                'status': '已部署',
                'location': '徐家主宅',
                'spot': '床头暗格',
                'hidden': True,
                'detected_risk': 0,
                'system_effect': 'deploy_device:aroma',
                'usage_mode': 'deployable_device',
                'category': 'covert',
            },
        ]
        st['items']['active'] = [
            {
                'id': 'ITEM-C1',
                'name': '微型隐蔽摄像头',
                'status': '仓库中',
                'quantity': 1,
                'system_effect': 'deploy_device:camera',
                'usage_mode': 'deployable_device',
                'category': 'covert',
            },
            {
                'id': 'ITEM-CP',
                'name': '全息安防中控（微型）',
                'status': '仓库中',
                'quantity': 1,
                'system_effect': 'deploy_device:camera_pro',
                'usage_mode': 'deployable_device',
                'category': 'covert',
            },
        ]
        save_store.save_bundle(self.root, st, ly)

        # 1. Aroma room aura halves SHAME_02 affection penalty for co-located 沈知韫 only, not off-location 苏婉青
        aff_res = engine.process_affection_system(
            {},
            {'沈知韫': [t_s2], '苏婉青': [t_s2]},
            str(mem_path),
            privacy='private_solo',
            active_cast=['沈知韫', '苏婉青'],
            aroma_targets={'沈知韫'},
        )
        aff_shen = aff_res.get('沈知韫', 40)
        aff_su = aff_res.get('苏婉青', 40)
        self.assertGreater(aff_shen, aff_su)

        # 2. camera vs camera_pro deploy risk with witnesses (12 vs 4), inspect risk (+5/+3 vs +1/0), and aroma inspect (0 risk)
        d_cam = engine.apply_interaction_operation({
            'code': 'deploy_item', 'item_id': 'ITEM-C1', 'spot': '书柜夹层', 'hidden': True,
        })
        self.assertEqual(d_cam['detected_risk'], 12)

        d_pro = engine.apply_interaction_operation({
            'code': 'deploy_item', 'item_id': 'ITEM-CP', 'spot': '吊灯暗槽', 'hidden': True,
        })
        self.assertEqual(d_pro['detected_risk'], 4)

        i_cam = engine.apply_interaction_operation({'code': 'inspect_deployed', 'item_id': 'ITEM-C1'})
        self.assertEqual(i_cam['detected_risk'], 17)  # 12 + 5

        i_pro = engine.apply_interaction_operation({'code': 'inspect_deployed', 'item_id': 'ITEM-CP'})
        self.assertEqual(i_pro['detected_risk'], 5)  # 4 + 1

        # Grant stealth_cover skill -> camera inspect adds +3 (17->20), camera_pro inspect adds +0 (5->5)
        st_sk, ly_sk, _ = save_store.load_bundle(self.root)
        st_sk['mechanics']['host_skills'] = ['stealth_cover']
        save_store.save_bundle(self.root, st_sk, ly_sk)

        i_cam_stealth = engine.apply_interaction_operation({'code': 'inspect_deployed', 'item_id': 'ITEM-C1'})
        self.assertEqual(i_cam_stealth['detected_risk'], 20)  # 17 + 3
        i_pro_stealth = engine.apply_interaction_operation({'code': 'inspect_deployed', 'item_id': 'ITEM-CP'})
        self.assertEqual(i_pro_stealth['detected_risk'], 5)  # 5 + 0

        i_aroma = engine.apply_interaction_operation({'code': 'inspect_deployed', 'item_id': 'ITEM-A1'})
        self.assertEqual(i_aroma['detected_risk'], 0)
        st_after, _, _ = save_store.load_bundle(self.root)
        aroma_dev = next(d for d in st_after['items']['deployed'] if d['id'] == 'ITEM-A1')
        self.assertIn('查验扩香状态', str(aroma_dev.get('usage_record') or ''))

    # 15. P2: Preferred gift deterministic bonus (+1/+2 & -3 resentment), Su Wanqing 85 cap guard, rejection & non-preferred guard
    def test_p2_preferred_gift_bonus_rejection_and_cap_guard(self):
        self._begin()
        self._set_host_attr('积分', 300)
        self._set_host_attr('商业嗅觉', 20)
        self._set_host_attr('魅力', 78)
        import save_store

        app = Flask(__name__)
        register_story_routes(app, self.root)
        client = app.test_client()

        def _redeem(item_id, tag):
            shop = client.get('/api/story/shop').get_json()
            r = client.post(
                '/api/story/shop/redeem',
                headers={'X-Story-Client': '1'},
                json={'request_id': tag, 'base_revision': shop['revision'], 'save_epoch': shop['save_epoch'], 'item_id': item_id},
            )
            self.assertEqual(r.status_code, 200, r.get_json())
            return r.get_json()['receipt']['item_id']

        # Prepare baseline: all 3 heroines co-located with 徐志北; 沈知韫 aff=50, 徐念薇 aff=50, 苏婉青 aff=60
        st, ly, _ = save_store.load_bundle(self.root, self.service.store._files())
        player_loc = (st.get('presence') or {}).get('徐志北', {}).get('location') or '徐家主宅'
        for h in ('沈知韫', '徐念薇', '苏婉青'):
            st['presence'][h] = {'location': player_loc, 'reason': '同场在座'}
        st['panels']['沈知韫']['好感'] = 50
        st['panels']['徐念薇']['好感'] = 50
        st['panels']['苏婉青']['好感'] = 60
        after = dict(self.service.store._files())
        after.update(save_store.render_bundle_bytes(st, ly))
        self.service.store._commit_files(after)

        def _do_transfer(item_id, recipient, *, rejected=False, time_str='09:10'):
            op = {'code': 'transfer_item', 'item_id': item_id, 'recipient': recipient}
            req = self._make_req('CUSTOM', text=f'将道具递给{recipient}。')
            req['operation'] = op
            self.service.create(req)
            task = self.service.claim()['task']
            resp = self._make_response(
                task,
                category='A',
                time=time_str,
                text=(f'{recipient}神色一冷，原封不动地把礼盒推了回去。' if rejected else f'{recipient}欣然接过礼盒收下。'),
                operation=op,
            )
            committed = self.service.result(task['request_id'], resp)
            self.assertEqual(committed['task']['status'], 'committed', committed)
            self._play_all()
            return self.service.interaction_snapshot().get('settlement') or {}

        # Case 1: T1 preferred gift (SHOP-002 -> 沈知韫) -> +1 aff, 0 resentment drop
        id_t1_a = _redeem('SHOP-002', 'pref-t1-a')
        s1 = _do_transfer(id_t1_a, '沈知韫', time_str='09:10')
        self.assertEqual((s1.get('gift_bonus') or {}).get('aff_delta'), 1)
        st1, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        self.assertEqual(st1['panels']['沈知韫']['好感'], 51)
        self.assertTrue(any('投其所好' in str(n.get('text') or '') for n in (s1.get('state_notes') or [])))

        # Case 2: Non-preferred gift (SHOP-002 -> 徐念薇) -> 0 deterministic bonus
        id_t1_b = _redeem('SHOP-002', 'pref-t1-b')
        s2 = _do_transfer(id_t1_b, '徐念薇', time_str='09:20')
        self.assertIsNone(s2.get('gift_bonus'))
        st2, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        self.assertEqual(st2['panels']['徐念薇']['好感'], 50)

        # Case 3: T2 preferred gift (SHOP-011 -> 苏婉青) -> +2 aff, -3 resentment (set fresh resentment=20 before turn)
        st2_pre, ly2_pre, _ = save_store.load_bundle(self.root, self.service.store._files())
        st2_pre['npc_mind']['苏婉青']['resentment'] = 20
        after_pre3 = dict(self.service.store._files())
        after_pre3.update(save_store.render_bundle_bytes(st2_pre, ly2_pre))
        self.service.store._commit_files(after_pre3)
        id_t2_a = _redeem('SHOP-011', 'pref-t2-a')
        s3 = _do_transfer(id_t2_a, '苏婉青', time_str='09:30')
        self.assertEqual((s3.get('gift_bonus') or {}).get('aff_delta'), 2)
        self.assertEqual((s3.get('gift_bonus') or {}).get('resentment_delta'), -3)
        st3, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        self.assertEqual(st3['panels']['苏婉青']['好感'], 62)
        self.assertLessEqual(st3['npc_mind']['苏婉青']['resentment'], 17)

        # Case 4: Rejected T2 preferred gift -> 0 bonus & item remains in active inventory
        id_t2_b = _redeem('SHOP-011', 'pref-t2-b')
        s4 = _do_transfer(id_t2_b, '苏婉青', rejected=True, time_str='09:40')
        self.assertIsNone(s4.get('gift_bonus'))
        st4, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        self.assertEqual(st4['panels']['苏婉青']['好感'], 62)
        self.assertTrue(any(it.get('id') == id_t2_b for it in st4['items']['active']))

        # Case 5: Su Wanqing 85 cap guard (set aff=84, not unlocked -> T2 preferred gift caps at 85, aff_delta == 1)
        # Re-use id_t2_b which stayed in active inventory after rejection!
        st4['panels']['苏婉青']['好感'] = 84
        st4['mechanics']['su_affection_85_unlocked'] = False
        after4 = dict(self.service.store._files())
        after4.update(save_store.render_bundle_bytes(st4, ly))
        self.service.store._commit_files(after4)
        s5 = _do_transfer(id_t2_b, '苏婉青', time_str='09:50')
        self.assertEqual((s5.get('gift_bonus') or {}).get('aff_delta'), 1)
        st5, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        self.assertEqual(st5['panels']['苏婉青']['好感'], 85)

    # 16. P2: Decoupled T3/T4 dynamic custom grading + daily gift charm unlock gate + redline preservation
    def test_p2_dynamic_custom_decoupled_grading_and_daily_gate(self):
        validated = sp.validate_dynamic_shop_items(
            {
                'items': [
                    {
                        'name': '无线遥控强效催情跳蛋',
                        'grade': 'T1',
                        'category': 'sensual',
                        'usage_mode': 'reusable_tool',
                        'price': 20,
                        'desc': '远程无线震动调控与强效催化器具。',
                        'system_effect': 'buff:极乐遥控:3:L3:持续高强度感官催化',
                    },
                    {
                        'name': '百年沉香茶具礼盒',
                        'grade': 'T3',
                        'category': 'daily',
                        'usage_mode': 'gift',
                        'price': 68,
                        'desc': '名家手制沉香茶具，适合重要家宴致意。',
                        'system_effect': '',
                    },
                ],
            },
            existing_names=[],
            next_seq=1,
        )
        by_name = {x['name']: x for x in validated['items']}

        # Ordinary aphrodisiac/vibrator lands in T3 (not T4!), price clamped to 55..95, biz>=28 OR dep>=15
        toy = by_name['无线遥控强效催情跳蛋']
        self.assertEqual(toy['grade'], 'T3')
        self.assertGreaterEqual(toy['price'], 55)
        self.assertLessEqual(toy['price'], 95)
        self.assertEqual(toy['unlock_req'].get('min_max_depravity'), 15)
        self.assertEqual(toy['unlock_req'].get('min_biz'), 28)
        self.assertEqual(toy['unlock_req'].get('mode'), 'any')

        # Daily T3 gift uses mode='any' (min_biz=22 OR min_charm=76) so charm=76 unlocks even with biz=0 & dep=0
        tea = by_name['百年沉香茶具礼盒']
        self.assertEqual(tea['grade'], 'T3')
        self.assertEqual(tea['unlock_req'].get('mode'), 'any')
        self.assertEqual(tea['unlock_req'].get('min_biz'), 22)
        self.assertEqual(tea['unlock_req'].get('min_charm'), 76)
        ok_charm = sp.evaluate_unlock_req(tea['unlock_req'], 0, {'沈知韫': 50}, max_depravity=0, host_charm=76)
        self.assertTrue(ok_charm['unlocked'])
        ok_low = sp.evaluate_unlock_req(tea['unlock_req'], 0, {'沈知韫': 95}, max_depravity=0, host_charm=70)
        self.assertFalse(ok_low['unlocked'])

        # Anti-modifier redline still strictly rejects direct stat hacks
        with self.assertRaises(rr.RoundError):
            sp.validate_dynamic_shop_items(
                {
                    'items': [
                        {
                            'name': '违禁速成药水',
                            'grade': 'T2',
                            'category': 'daily',
                            'usage_mode': 'gift',
                            'price': 30,
                            'desc': '饮用后立刻提升商业嗅觉+15。',
                            'system_effect': '',
                        }
                    ]
                },
                existing_names=[],
                next_seq=1,
            )

    # 17. Regression: batch_item_actions / use_item must deduplicate redundant resolution.items consume entries
    def test_batch_and_use_item_dedup_redundant_resolution_items(self):
        self._begin()
        self._set_host_attr('积分', 200)
        st, ly, _ = save_store.load_bundle(self.root, self.service.store._files())
        player_loc = (st.get('presence') or {}).get('徐志北', {}).get('location') or '徐家主宅'
        st['presence']['沈知韫'] = {'location': player_loc, 'reason': '同场在座'}
        st['items']['active'].insert(0, save_store.normalize_item_dict({
            'id': 'ITEM-901', 'name': '绯兰沁玉舒缓膏', 'type': '永久性', 'category': 'sensual',
            'usage_mode': 'gift', 'grade': 'T2', 'giftable': True, 'quantity': 1,
            'status': '仓库中', 'location': '随身', 'target': '未使用',
            'preferred_by': ['沈知韫'], 'desc': '温润舒缓香膏。',
            'system_effect': 'buff:幽兰暗涌:3:L2:sensual:actor:感官敏锐',
        }))
        st['items']['active'].insert(0, save_store.normalize_item_dict({
            'id': 'ITEM-902', 'name': '暗潮无痕晶囊', 'type': '临时性（消耗品）', 'category': 'sensual',
            'usage_mode': 'consumable_target', 'grade': 'T1', 'giftable': False, 'quantity': 1,
            'status': '仓库中', 'location': '随身', 'target': '未使用',
            'desc': '无声无息融入空气的晶囊。',
            'system_effect': 'buff:暗潮催暖:2:L1:sensual:zone:暖潮弥漫',
        }))
        st['items']['active'].insert(0, save_store.normalize_item_dict({
            'id': 'ITEM-903', 'name': '双份余香散', 'type': '临时性（消耗品）', 'category': 'sensual',
            'usage_mode': 'consumable_target', 'grade': 'T1', 'giftable': False, 'quantity': 2,
            'status': '仓库中', 'location': '随身', 'target': '未使用',
            'desc': '双份装测试消耗品。',
            'system_effect': 'buff:余香袅袅:2:L1:sensual:zone:余香扩散',
        }))
        after = dict(self.service.store._files())
        after.update(save_store.render_bundle_bytes(st, ly))
        self.service.store._commit_files(after)

        # Case 1: batch_item_actions (transfer_item qty=1 + use_item qty=1) + duplicated consume in resolution.items
        batch_op = {
            'code': 'batch_item_actions',
            'actions': [
                {'code': 'transfer_item', 'item_id': 'ITEM-901', 'quantity': 1, 'recipient': '沈知韫'},
                {'code': 'use_item', 'item_id': 'ITEM-902', 'target': '室内氛围'},
            ],
        }
        req1 = self._make_req('CUSTOM', text='递出绯兰沁玉舒缓膏并捏碎暗潮无痕晶囊。')
        req1['operation'] = batch_op
        self.service.create(req1)
        task1 = self.service.claim()['task']
        resp1 = self._make_response(
            task1,
            category='A',
            time='09:10',
            text='你暗中捻碎最后一枚暗潮无痕晶囊，将青瓷圆盒留在沈知韫手边，她半推半就地默许收下。',
            operation=batch_op,
            items=[
                {'entry': {'id': 'ITEM-901', 'name': '绯兰沁玉舒缓膏', 'action': 'consume', 'quantity': 1}, 'evidence': '将青瓷圆盒留在沈知韫手边'},
                {'entry': {'id': 'ITEM-902', 'name': '暗潮无痕晶囊', 'action': 'consume', 'quantity': 1}, 'evidence': '你暗中捻碎最后一枚暗潮无痕晶囊'},
            ],
        )
        res1 = self.service.result(task1['request_id'], resp1)
        self.assertEqual(res1['task']['status'], 'committed', res1)
        self._play_all()
        st1, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        self.assertFalse(any(it.get('id') == 'ITEM-901' for it in st1['items']['active']))
        self.assertFalse(any(it.get('id') == 'ITEM-902' for it in st1['items']['active']))
        self.assertTrue(any(it.get('id') == 'ITEM-901' for it in st1['items']['delivered']))
        self.assertTrue(any(it.get('id') == 'ITEM-902' for it in st1['items']['history']))

        # Case 2: standalone use_item (qty=2) + duplicated consume in resolution.items -> must deduct ONLY once (2 -> 1)
        use_op = {'code': 'use_item', 'item_id': 'ITEM-903', 'target': '室内氛围'}
        req2 = self._make_req('CUSTOM', text='撒出一份双份余香散。')
        req2['operation'] = use_op
        self.service.create(req2)
        task2 = self.service.claim()['task']
        resp2 = self._make_response(
            task2,
            category='A',
            time='09:20',
            text='你捻碎一份双份余香散洒入香炉，淡香随即在室内化开。',
            operation=use_op,
            items=[
                {'entry': {'id': 'ITEM-903', 'name': '双份余香散', 'action': 'consume', 'quantity': 1}, 'evidence': '你捻碎一份双份余香散洒入香炉'},
            ],
        )
        res2 = self.service.result(task2['request_id'], resp2)
        self.assertEqual(res2['task']['status'], 'committed', res2)
        self._play_all()
        st2, _, _ = save_store.load_bundle(self.root, self.service.store._files())
        rem_903 = next((it for it in st2['items']['active'] if it.get('id') == 'ITEM-903'), None)
        self.assertIsNotNone(rem_903, 'ITEM-903 should still remain active with qty=1')
        self.assertEqual(rem_903['quantity'], 1, 'Must not double-deduct ITEM-903 when resolution.items echoes operation')

    def test_intel_used_host_bonus_accumulates_without_wiping_host_panel(self):
        """Regression: consuming intel with host_bonus (e.g. INTEL-001 vs 徐承邺) must add on top of live host stats, never wipe to 0+8."""
        import shutil
        shutil.copy2(ROOT / 'txt文件' / '商业情报目录.json', self.root / 'txt文件' / '商业情报目录.json')
        self._begin()
        self._set_host_attr('积分', 737)
        self._set_host_attr('经验值', 324)
        self._set_host_attr('体力', 30)
        self._set_host_attr('魅力', 92)
        self._set_host_attr('商业嗅觉', 100)
        st, ly, _ = save_store.load_bundle(self.root)
        st.setdefault('intel', {}).setdefault('held', [])
        if 'INTEL-001' not in st['intel']['held']:
            st['intel']['held'].append('INTEL-001')
        save_store.save_bundle(self.root, st, ly)

        # Defense-in-depth: _read_host_panel accepts both file path and raw text content
        engine = rr._engine(self.root, self.root)
        mem_path = str(self.root / rr.FILES[0])
        mem_text = (self.root / rr.FILES[0]).read_text(encoding='utf-8')
        self.assertEqual(engine._read_host_panel(mem_path)['积分'], 737)
        self.assertEqual(engine._read_host_panel(mem_text)['积分'], 737)

        req = self._make_req('CUSTOM', text='将深圳账目异常流水半截发给徐承邺敲打他。')
        self.service.create(req)
        task = self.service.claim()['task']
        ev = '把深圳账目异常的前半截流水发给徐承邺，听筒那端瞬间陷入死寂。'
        resp = self._make_response(task, category='B', time='09:10', text=ev)
        body_obj = json.loads(resp['text'])
        body_obj['resolution']['intel_used'] = {'id': 'INTEL-001', 'target': '徐承邺', 'evidence': ev}
        resp['text'] = json.dumps(body_obj, ensure_ascii=False)
        res = self.service.result(task['request_id'], resp)
        self.assertEqual(res['task']['status'], 'committed', res)
        self._play_all()

        st_after, _, _ = save_store.load_bundle(self.root)
        host_after = st_after['panels']['系统宿主']
        self.assertGreaterEqual(host_after['积分'], 745, f'积分 must accumulate (+8), got {host_after}')
        self.assertGreaterEqual(host_after['经验值'], 332, f'经验值 must accumulate (+8), got {host_after}')
        self.assertEqual(host_after['商业嗅觉'], 100, f'商业嗅觉 must stay capped at 100, got {host_after}')
        self.assertLessEqual(host_after['体力'], 30, f'体力 must not reset to 100, got {host_after}')
        self.assertEqual(host_after['魅力'], 92)

    def test_delete_dynamic_shop_item_with_request_id_and_replay(self):
        """Regression: DELETE /api/story/shop/dynamic/DYN-* with request_id must use rr._digest(rr._json(...)), not nonexistent rr._hash."""
        self._begin()
        st, ly, _ = save_store.load_bundle(self.root)
        st.setdefault('shop', {}).setdefault('dynamic_catalog', []).append({
            'id': 'DYN-001',
            'name': '虚境沉沦微囊',
            'price': 32,
            'shelf': 'abyss',
            'grade': 'T2',
            'usage_mode': 'consumable_target',
            'system_effect': 'buff:绮靡暗息:3:L2:sensual:zone:测试',
        })
        save_store.save_bundle(self.root, st, ly)
        snap = self.service.interaction_snapshot()
        body = {
            'save_epoch': snap['save_epoch'],
            'base_revision': snap['revision'],
            'request_id': 'shopdel-test-001',
        }
        res1 = self.service.delete_dynamic_shop_item('DYN-001', body)
        self.assertEqual(res1['removed_id'], 'DYN-001')
        self.assertEqual(res1['remaining_count'], 0)
        st_after, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st_after['shop']['dynamic_catalog'], [])
        # Idempotent replay with same request_id succeeds cleanly
        res2 = self.service.delete_dynamic_shop_item('DYN-001', body)
        self.assertTrue(res2.get('replayed'))
        self.assertEqual(res2['removed_id'], 'DYN-001')


if __name__ == '__main__':
    unittest.main()

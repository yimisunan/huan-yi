#!/usr/bin/env python3
"""Batch 4 regression tests: independent latest-purchase undo, buy-then-gift story undo isolation,
eviction restoration, restart/replay/epoch guards, and 12-scenario synthetic paired mechanical audit."""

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
import story_compiler as sc  # noqa: E402
import story_progression as sp  # noqa: E402
import story_service as ss  # noqa: E402
from scene_chat_dev.tests._workspace_helpers import (  # noqa: E402
    complete_current_playback,
    make_isolated_workspace,
    run_action_turn,
)


def _seed_begin(svc, *, text='夜色沉静，室内只留台灯微光。', time_str='20:00'):
    snap0 = svc.interaction_snapshot()
    sp.create(svc, {
        'request_id': 'b4-begin',
        'base_revision': snap0['revision'],
        'save_epoch': snap0['save_epoch'],
        'action': '继续当前剧情',
        'entry_mode': ir.MODE,
        'operation': None,
        'selection': {'segment_id': '', 'option_id': 'BEGIN'},
        'model_key': None,
    })
    tasks0 = svc._read()
    job0 = tasks0['jobs']['b4-begin']
    job0['status'] = 'validating'
    svc._write(tasks0)
    svc.store.submit({
        'schema_version': 3, 'entry_mode': ir.MODE, 'request_id': 'b4-begin',
        'base_revision': job0['working_revision'], 'input': '继续当前剧情',
        'messages': [{'kind': 'narration', 'speaker': '', 'text': text}],
        'decision': {'prompt': '你准备怎么做？', 'options': [
            {'id': 'A', 'text': '继续聊正事'}, {'id': 'B', 'text': '顺手递茶'}, {'id': 'C', 'text': '递出礼盒'},
        ]},
        'selection': {'segment_id': '', 'option_id': 'BEGIN'}, 'operation': None, 'handoff': '',
        'resolution': {
            'category': 'SYSTEM', 'basis': '开场',
            'clock': {'day': 1, 'time': time_str, 'basis': '初始化'},
            'events': [], 'memory': {'fact': '', 'transfers': {}, 'compact': ''},
            'conditions': None, 'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
            'task': None, 'items': [],
        },
        'audit': {'required_reads_verified': True, 'origin': 'model', 'reservation': job0['reservation']},
    })


class WardrobeBatch4Tests(unittest.TestCase):
    def test_01_failure_rollback_vs_independent_redeem_undo_and_stack_restore(self):
        """Failure leaves no undo record; redeem + stack buy + independent undo restores exact pre-merge stack, points, and limits."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['panels']['系统宿主']['积分'] = 50
            st['panels']['系统宿主']['魅力'] = 70
            st['panels']['系统宿主']['商业嗅觉'] = 0
            save_store.save_bundle(ws, st, ly)

            svc = ss.StoryService(ws)
            svc.start()
            epoch = svc._save_epoch()

            # 1) Failed purchase (insufficient points for SHOP-036 = 56 pts) leaves clean state and NO shop_undo!
            rev0 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.redeem_shop({'request_id': 'fail-buy', 'base_revision': rev0, 'save_epoch': epoch, 'item_id': 'SHOP-036'})
            self.assertFalse(sp.get_shop_undo_status(svc)['available'])

            # 2) Buy SHOP-029 (16 pts) first time -> qty=1, points=34; replay with same request_id does not double-charge!
            r1 = svc.redeem_shop({'request_id': 'buy-1', 'base_revision': rev0, 'save_epoch': epoch, 'item_id': 'SHOP-029'})
            r1_rep = svc.redeem_shop({'request_id': 'buy-1', 'base_revision': rev0, 'save_epoch': epoch, 'item_id': 'SHOP-029'})
            self.assertTrue(r1_rep['replayed'])
            with self.assertRaises(rr.ConflictError):
                svc.redeem_shop({'request_id': 'buy-1', 'base_revision': rev0, 'save_epoch': epoch, 'item_id': 'SHOP-028'})

            # 3) Buy SHOP-029 second time -> stacks to qty=2, points=18, redeemed=2
            rev1 = rr._revision(svc.store._files())
            r2 = svc.redeem_shop({'request_id': 'buy-2', 'base_revision': rev1, 'save_epoch': epoch, 'item_id': 'SHOP-029'})
            st_mid, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_mid['panels']['系统宿主']['积分'], 18)
            self.assertEqual(st_mid['items']['active'][0]['quantity'], 2)
            self.assertEqual(st_mid['shop']['redeemed']['SHOP-029'], 2)

            # 4) Simulate process restart: new StoryService instance sees exact shop_undo availability!
            svc2 = ss.StoryService(ws)
            svc2.start()
            su = sp.get_shop_undo_status(svc2)
            self.assertTrue(su['available'])
            self.assertEqual(su['price_paid'], 16)

            # 5) Independent undo restores qty=1 (pre-merge stack!), points=34, redeemed=1, without touching story undo stack!
            rev2 = rr._revision(svc2.store._files())
            u1 = svc2.undo_shop_purchase({'request_id': 'undo-buy-2', 'base_revision': rev2, 'save_epoch': epoch})
            self.assertEqual(u1['status'], 'committed')
            # Replay same undo request_id is idempotent (no double refund!)
            u1_rep = svc2.undo_shop_purchase({'request_id': 'undo-buy-2', 'base_revision': rev2, 'save_epoch': epoch})
            self.assertTrue(u1_rep['replayed'])

            st_after, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_after['panels']['系统宿主']['积分'], 34)
            self.assertEqual(st_after['items']['active'][0]['quantity'], 1)
            self.assertEqual(st_after['shop']['redeemed']['SHOP-029'], 1)
            # Second undo with new request_id is rejected (only single latest unused purchase allowed)
            rev3 = rr._revision(svc2.store._files())
            with self.assertRaises(rr.RoundError):
                svc2.undo_shop_purchase({'request_id': 'undo-buy-again', 'base_revision': rev3, 'save_epoch': epoch})
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_02_workshop_direct_buy_eviction_undo_restores_evicted_shelf_item(self):
        """Undoing a workshop direct buy on a full 30-item shelf restores points, bag, AND the evicted oldest dynamic item."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['panels']['系统宿主']['积分'] = 100
            st['panels']['系统宿主']['魅力'] = 70
            st['panels']['系统宿主']['商业嗅觉'] = 0
            st['shop']['dynamic_catalog'] = [
                save_store.normalize_dynamic_shop_item({
                    'id': f'DYN-{i:03d}', 'name': f'旧定制道具{i}', 'shelf': 'concierge', 'grade': 'T1',
                    'category': 'daily', 'usage_mode': 'gift', 'price': 10, 'desc': f'旧货架条目{i}号说明', 'giftable': True,
                })
                for i in range(1, 31)
            ]
            st['shop']['next_dyn_seq'] = 31
            save_store.save_bundle(ws, st, ly)
            svc = ss.StoryService(ws)
            svc.start()
            epoch = svc._save_epoch()

            draft_id = svc.save_shop_draft(epoch, [{
                'name': '短腕薄纱定制手套', 'shelf': 'concierge', 'tier': 'low', 'grade': 'T1', 'grade_label': 'T1 初阶',
                'category': 'daily', 'usage_mode': 'gift', 'pack_qty': 1, 'price': 14, 'base_price': 14, 'effective_price': 14,
                'type': '永久性', 'desc': '象牙白短腕真丝薄纱手套。', 'duration': '无', 'expire_rule': '无',
                'system_effect': '', 'giftable': True, 'preferred_by': ['徐念薇'], 'max_per_save': 3,
                'unlock_req': None, 'unlocked': True, 'source': 'ai_restock', 'tactical_tip': '赠予徐念薇。',
                'wardrobe': {'slot': 'waist_hand', 'occupies': ['waist_hand'], 'layer': 'accessory', 'boldness': 1},
            }], query='短腕手套')

            rev0 = rr._revision(svc.store._files())
            for ids in ([], ['DYN-002']):
                with self.assertRaises(rr.ConflictError):
                    svc.commit_shop_custom({'request_id':'no-confirm', 'base_revision':rev0, 'save_epoch':epoch,
                        'draft_id':draft_id, 'draft_index':0, 'mode':'buy', 'confirmed_eviction_ids':ids})
                self.assertEqual(rr._revision(svc.store._files()), rev0)
            r_buy = svc.commit_shop_custom({
                'confirmed_eviction_ids': ['DYN-001'],
                'request_id': 'b4-ws-buy', 'base_revision': rev0, 'save_epoch': epoch,
                'draft_id': draft_id, 'draft_index': 0, 'mode': 'buy',
            })
            self.assertEqual(r_buy['receipt']['evicted'], ['旧定制道具1'])
            st_b, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_b['panels']['系统宿主']['积分'], 86)
            self.assertNotIn('旧定制道具1', [x['name'] for x in st_b['shop']['dynamic_catalog']])

            # Undo workshop direct buy -> exact points=100, bag empty, AND 旧定制道具1 restored!
            rev1 = rr._revision(svc.store._files())
            r_undo = svc.undo_shop_purchase({'request_id': 'b4-ws-undo', 'base_revision': rev1, 'save_epoch': epoch})
            self.assertEqual(r_undo['receipt']['restored_evicted'], ['旧定制道具1'])
            st_u, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_u['panels']['系统宿主']['积分'], 100)
            self.assertEqual(st_u['items']['active'], [])
            self.assertEqual(st_u['shop']['dynamic_catalog'][0]['name'], '旧定制道具1')
            self.assertEqual(len(st_u['shop']['dynamic_catalog']), 30)
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_03_buy_then_gift_story_undo_isolation_and_zero_turn_warning(self):
        """Buy -> gift in story -> shop undo blocked; story undo restores paid item to bag without squeezing undo quota."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['panels']['系统宿主']['积分'] = 60
            st['panels']['系统宿主']['魅力'] = 70
            st['panels']['系统宿主']['商业嗅觉'] = 0
            st['presence']['徐志北'] = {'location': '工作室', 'reason': '看画'}
            st['presence']['徐念薇'] = {'location': '工作室', 'reason': '作画'}
            st['presence']['沈知韫'] = {'location': '公司', 'reason': '办公'}
            st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['room_confirmed'] = True
            st['intimate']['present_actors'] = ['徐念薇']
            save_store.save_bundle(ws, st, ly)
            svc = ss.StoryService(ws)
            svc.start()
            _seed_begin(svc)
            complete_current_playback(svc)

            # 1) Buy SHOP-029 (16 pts -> 44 pts)
            snap_pre_buy = svc.interaction_snapshot()
            svc.redeem_shop({
                'request_id': 'b4-buy-glove', 'base_revision': snap_pre_buy['revision'],
                'save_epoch': snap_pre_buy['save_epoch'], 'item_id': 'SHOP-029',
            })
            st_pb, _, _ = save_store.load_bundle(ws)
            bag_id = st_pb['items']['active'][0]['id']
            self.assertEqual(st_pb['panels']['系统宿主']['积分'], 44)

            # 2) Gift in a story turn -> Xu receives & states preference
            run_action_turn(
                svc,
                text='把长手套递给徐念薇',
                option_id='CUSTOM',
                operation={'code': 'transfer_item', 'item_id': bag_id, 'recipient': '徐念薇', 'quantity': 1, 'wear_after': True},
                clock={'day': 1, 'time': '20:20'},
                messages=[
                    {'kind': 'action', 'speaker': '徐念薇', 'text': '徐念薇接过长手套戴上。'},
                    {'kind': 'dialogue', 'speaker': '徐念薇', 'text': '腕口太长，画画碍事。'},
                ],
                req_id='b4-gift-turn',
            )
            svc._promote_pending_undo('b4-gift-turn')
            complete_current_playback(svc)

            # After gifting in story, independent shop undo MUST be disabled!
            su_after_gift = sp.get_shop_undo_status(svc)
            self.assertFalse(su_after_gift['available'])
            self.assertIn('撤回相关剧情', su_after_gift['reason'])

            # 3) Undo the gift story turn -> paid (44 pts!), item back in bag, Xu does NOT own it, NO preference!
            snap_u = svc.interaction_snapshot()
            u_story = svc.undo_last_turn({'save_epoch': snap_u['save_epoch'], 'confirm': 'undo_last_turn', 'request_id': 'b4-undo-gift'})
            self.assertEqual(u_story['status'], 'undone')
            st_rest, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st_rest['panels']['系统宿主']['积分'], 44, 'Points stay deducted because purchase happened before gift turn')
            self.assertTrue(any(it['id'] == bag_id for it in st_rest['items']['active']), 'Item must return to protagonist bag')
            self.assertEqual(st_rest['intimate']['wardrobe']['徐念薇']['owned'], [])

            # 4) Story turn -> then post-turn purchase -> undo_summary warns about affected_zero_turn_ops!
            run_action_turn(
                svc,
                text='和徐念薇聊画稿',
                option_id='CUSTOM',
                clock={'day': 1, 'time': '20:30'},
                messages=[{'kind': 'dialogue', 'speaker': '徐念薇', 'text': '这幅还差最后一点收尾。'}],
                req_id='b4-chat-turn',
            )
            svc._promote_pending_undo('b4-chat-turn')
            complete_current_playback(svc)
            snap_post_turn = svc.interaction_snapshot()
            svc.redeem_shop({
                'request_id': 'b4-post-turn-buy', 'base_revision': snap_post_turn['revision'],
                'save_epoch': snap_post_turn['save_epoch'], 'item_id': 'SHOP-028',
            })
            summary_warn = svc.undo_summary()
            self.assertTrue(summary_warn['affected_zero_turn_ops'], 'Story undo summary must warn about post-turn shop purchase')
            # Independent shop undo does NOT squeeze story undo count!
            count_before = summary_warn['count']
            snap_u2 = svc.interaction_snapshot()
            svc.undo_shop_purchase({'request_id': 'b4-undo-post-buy', 'base_revision': snap_u2['revision'], 'save_epoch': snap_u2['save_epoch']})
            self.assertEqual(svc.undo_summary()['count'], count_before, 'Independent shop undo must not consume story undo slots')
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_04_synthetic_12_pair_mechanical_audit_zero_hard_errors(self):
        """Plan 6.3 synthetic audit: 3 catalog items x 4 starting points (public/private/interrupted/next_day_revisit) = 12 checks."""
        cat = {it['id']: it for it in sp.load_shop_catalog(ROOT)['items']}
        scenarios = [
            ('SHOP-029', '徐念薇', '工作室', 'public'),
            ('SHOP-029', '徐念薇', '工作室', 'private'),
            ('SHOP-029', '徐念薇', '工作室', 'interrupted'),
            ('SHOP-029', '徐念薇', '工作室', 'next_day_revisit'),
            ('SHOP-011', '沈知韫', '公司', 'public'),
            ('SHOP-011', '沈知韫', '徐家主宅', 'private'),
            ('SHOP-011', '沈知韫', '徐家主宅', 'interrupted'),
            ('SHOP-011', '沈知韫', '公司', 'next_day_revisit'),
            ('SHOP-012', '苏婉青', '市中心顶层公寓', 'public'),
            ('SHOP-012', '苏婉青', '市中心顶层公寓', 'private'),
            ('SHOP-012', '苏婉青', '市中心顶层公寓', 'interrupted'),
            ('SHOP-012', '苏婉青', '市中心顶层公寓', 'next_day_revisit'),
        ]
        hard_errors = []
        for sid, heroine, loc, mode in scenarios:
            st = save_store.default_state()
            st['presence']['徐志北'] = {'location': loc, 'reason': '在场'}
            st['presence'][heroine] = {'location': loc, 'reason': '在场'}
            st['panels'][heroine]['好感'] = 85
            st['panels'][heroine]['堕落'] = 40
            st['intimate']['privacy'] = 'open_public' if mode == 'public' else 'locked_private'
            st['intimate']['room_confirmed'] = True
            st['intimate']['present_actors'] = [heroine] if mode != 'public' else [heroine, '徐承邺']
            wi = ic.add_owned_wardrobe_item(st, heroine, copy.deepcopy(cat[sid]))
            ms = save_store.default_memory_store()

            if mode == 'public':
                # Calendar must never auto-first-wear boldness >= 2 in public
                for d in range(1, 5):
                    ic.roll_daily_outfits_and_gifted_wear(st, root=ROOT, day=d, rotation_enabled=True, auto_gift_wear_enabled=True)
                if sid in ('SHOP-011', 'SHOP-012') and wi['worn_count'] > 0:
                    hard_errors.append(f'{sid}/{mode}: phantom calendar first-wear')
                # Observable summary must never leak hidden sensation
                res_o = save_store.resolve_heroine_active_outfit(st, heroine, root=ROOT, location=loc, clock={'day': 4, 'time': '11:00'})
                if '丝料记忆回温' in res_o['observable_summary'] or '深渊织物' in res_o['observable_summary']:
                    hard_errors.append(f'{sid}/{mode}: secret leaked in observable_summary')
            elif mode == 'private':
                ic.equip_wardrobe_item(st, heroine, wi['id'], record_just_equipped=False)
                if sid == 'SHOP-011':
                    # Unrevealed -> no spoiler in first-sight
                    st['intimate']['daily_outfit'][heroine]['auto_gifted_id'] = wi['id']
                    st['intimate']['daily_outfit'][heroine]['auto_gifted_name'] = wi['name']
                    res_o = save_store.resolve_heroine_active_outfit(st, heroine, root=ROOT, location=loc, clock={'day': 1, 'time': '21:00'})
                    if res_o['auto_gifted_name']:
                        hard_errors.append(f'{sid}/{mode}: unrevealed concealed gift spoiled in first-sight')
            elif mode == 'interrupted':
                ic.equip_wardrobe_item(st, heroine, wi['id'], record_just_equipped=False)
                ms = ic.settle_wardrobe_followups(
                    st, ms,
                    messages=[{'kind': 'action', 'speaker': heroine, 'text': f'{heroine}听到敲门声立刻拢回袍领退开。'}],
                    present_actors=[heroine], location=loc, clock={'day': 1, 'time': '21:30'}, interrupted=True,
                )
                cue = ic.build_heroine_wardrobe_cue(st, heroine, root=ROOT, active_cast=[heroine])
                if cue and cue.get('kind') == 'adjust_strap':
                    hard_errors.append(f'{sid}/{mode}: stale strap cue survived interruption')
            elif mode == 'next_day_revisit':
                # Midnight continuous scene defers outfit swap, then next valid opportunity applies once
                ic.roll_daily_outfits_and_gifted_wear(st, root=ROOT, day=1, rotation_enabled=True, auto_gift_wear_enabled=False)
                d1_out = st['intimate']['daily_outfit'][heroine]['outer_id']
                ic.roll_daily_outfits_and_gifted_wear(
                    st, root=ROOT, day=2, rotation_enabled=True, auto_gift_wear_enabled=False,
                    change_opportunity={heroine: False},
                )
                if st['intimate']['daily_outfit'][heroine]['outer_id'] != d1_out:
                    hard_errors.append(f'{sid}/{mode}: swapped outfit during continuous midnight scene')
                ic.roll_daily_outfits_and_gifted_wear(
                    st, root=ROOT, day=2, rotation_enabled=True, auto_gift_wear_enabled=False,
                    change_opportunity={heroine: True},
                )
                if st['intimate']['daily_outfit'][heroine]['applied_day'] != 2:
                    hard_errors.append(f'{sid}/{mode}: failed to apply deferred outfit on next opportunity')

        self.assertEqual(hard_errors, [], f'Mechanical errors detected in 12-scenario audit: {hard_errors}')


if __name__ == '__main__':
    unittest.main()

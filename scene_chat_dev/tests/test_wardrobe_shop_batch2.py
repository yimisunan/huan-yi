#!/usr/bin/env python3
"""Batch 2 regression tests: character follow-ups, memory anchors, epistemic isolation, pending_wear, and dual/single-stream parity."""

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
from scene_chat_dev.tests._workspace_helpers import complete_current_playback, make_isolated_workspace, run_action_turn  # noqa: E402


def _catalog_item(sid):
    cat = sp.load_shop_catalog(ROOT)
    for it in cat['items']:
        if it['id'] == sid:
            return copy.deepcopy(it)
    raise AssertionError(f'Missing catalog item {sid}')


def _seed_begin(svc, *, text='画室午后安静下来。', time_str='14:00'):
    snap0 = svc.interaction_snapshot()
    sp.create(svc, {
        'request_id': 'b2-begin',
        'base_revision': snap0['revision'],
        'save_epoch': snap0['save_epoch'],
        'action': '继续当前剧情',
        'entry_mode': ir.MODE,
        'operation': None,
        'selection': {'segment_id': '', 'option_id': 'BEGIN'},
        'model_key': None,
    })
    tasks0 = svc._read()
    job0 = tasks0['jobs']['b2-begin']
    job0['status'] = 'validating'
    svc._write(tasks0)
    svc.store.submit({
        'schema_version': 3,
        'entry_mode': ir.MODE,
        'request_id': 'b2-begin',
        'base_revision': job0['working_revision'],
        'input': '继续当前剧情',
        'messages': [{'kind': 'narration', 'speaker': '', 'text': text}],
        'decision': {
            'prompt': '你准备如何继续？',
            'options': [
                {'id': 'A', 'text': '聊画稿进度'},
                {'id': 'B', 'text': '顺手帮她递工具'},
                {'id': 'C', 'text': '拿出礼盒'},
            ],
        },
        'selection': {'segment_id': '', 'option_id': 'BEGIN'},
        'operation': None,
        'handoff': '',
        'resolution': {
            'category': 'SYSTEM', 'basis': '开场',
            'clock': {'day': 1, 'time': time_str, 'basis': '初始化'},
            'events': [], 'memory': {'fact': '', 'transfers': {}, 'compact': ''},
            'conditions': None, 'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
            'task': None, 'items': [],
        },
        'audit': {'required_reads_verified': True, 'origin': 'model', 'reservation': job0['reservation']},
    })


def _make_view(st, heroine, location, time_str='14:30', day=1):
    return {
        'location': location,
        'cast': [heroine],
        'presence': st['presence'],
        'panels': [
            '[系统宿主] 积分 100 | 经验值 80 | 体力 90 | 魅力 82 | 商业嗅觉 30',
            f'[{heroine}] 好感 82 | 堕落 30 | 欲望 20 | 羞耻 60 | 体力 90 | 高潮 0% | 内射 0次 | 怀孕 未怀孕 | 被动 Lv.2',
        ],
        'intimate': st['intimate'],
        'buffs': st['buffs'],
        'mechanics': st['mechanics'],
        'npc_mind': st['npc_mind'],
        'micro_states': st['micro_states'],
        'progression': {'runtime': {'clock': {'day': day, 'time': time_str}, 'memory_round': 3}},
    }


class WardrobeBatch2Tests(unittest.TestCase):
    def test_01_xu_nianwei_studio_gloves_loop_dual_and_single_stream(self):
        """Xu Nianwei SHOP-029: receive -> temp_hold + preference -> unrelated 0-char -> relevant <=120-char -> new short glove -> revoke."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['presence']['徐志北'] = {'location': '工作室', 'reason': '看画'}
            st['presence']['徐念薇'] = {'location': '工作室', 'reason': '作画'}
            st['presence']['沈知韫'] = {'location': '公司', 'reason': '办公'}
            st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['room_confirmed'] = True
            st['intimate']['present_actors'] = ['徐念薇']
            gloves_cat = _catalog_item('SHOP-029')
            st['items']['active'] = [save_store.normalize_item_dict({
                'id': 'ITEM-029', 'catalog_id': 'SHOP-029', 'name': gloves_cat['name'],
                'desc': gloves_cat['desc'], 'grade': 'T1', 'category': 'daily',
                'usage_mode': 'gift', 'giftable': True, 'quantity': 1, 'status': '仓库中',
                'wardrobe': gloves_cat['wardrobe'],
            })]
            save_store.save_bundle(ws, st, ly)

            svc = ss.StoryService(ws)
            svc.start()
            _seed_begin(svc)

            # Turn 1: Gift gloves; she puts on left, hands right to hold, says cuff is too long
            run_action_turn(
                svc,
                text='把长手套递给徐念薇请她试试',
                option_id='CUSTOM',
                operation={'code': 'transfer_item', 'item_id': 'ITEM-029', 'recipient': '徐念薇', 'quantity': 1, 'wear_after': True},
                clock={'day': 1, 'time': '14:20'},
                messages=[
                    {'kind': 'action', 'speaker': '徐念薇', 'text': '徐念薇接过长手套戴上，又把右手那只递给你替她拿一下。'},
                    {'kind': 'dialogue', 'speaker': '徐念薇', 'text': '我喜欢这层纱，不过腕口太长，画画碍事。'},
                ],
                req_id='b2-xnw-1',
            )
            st1, ms1, _ = save_store.load_bundle(ws)
            owned = st1['intimate']['wardrobe']['徐念薇']['owned']
            self.assertEqual(len(owned), 1)
            # No duplicate item created in protagonist bag or keepsakes!
            self.assertEqual(st1['items']['active'], [])
            self.assertEqual(st1['intimate']['keepsakes'], [])
            fu1 = owned[0].get('followup') or {}
            self.assertEqual(fu1.get('temp_hold', {}).get('holder'), '徐志北')
            self.assertIn('腕口太长', fu1.get('preference', {}).get('quote', ''))
            # Recorded in memory_store anchors with known_by=['徐志北', '徐念薇']
            pref_anchors = [a for a in ms1.get('anchors', []) if str(a.get('topic_key') or '').endswith('.pref')]
            self.assertEqual(len(pref_anchors), 1)
            self.assertEqual(set(pref_anchors[0]['known_by']), {'徐志北', '徐念薇'})

            # Snapshot cue exposes missable temp_hold return + alter_in_shop secondary action after playback completes
            complete_current_playback(svc)
            snap1 = svc.interaction_snapshot()
            cue1 = snap1['world']['intimate']['daily_outfit_summary']['徐念薇']['action_cue']
            self.assertIsNotNone(cue1)
            self.assertEqual(cue1['kind'], 'temp_hold')
            self.assertEqual(cue1['secondary_action']['kind'], 'alter_in_shop')

            # Return right-hand glove -> temp_hold clears, preference cue surfaces both zero-cost roll & alter
            run_action_turn(
                svc,
                text='把右手手套还给徐念薇',
                option_id='CUSTOM',
                clock={'day': 1, 'time': '14:30'},
                messages=[
                    {'kind': 'action', 'speaker': '徐念薇', 'text': '徐念薇接回右手手套放在画架旁。'},
                ],
                req_id='b2-xnw-2',
            )
            st2, _, _ = save_store.load_bundle(ws)
            self.assertNotIn('temp_hold', (st2['intimate']['wardrobe']['徐念薇']['owned'][0].get('followup') or {}))
            view2 = _make_view(st2, '徐念薇', '工作室', '14:35')
            proj = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': []}

            # Zone 2 Test A: Unrelated turn (painting progress) -> ZERO wardrobe_followup injected in BOTH modes!
            for mode in ('dual_stream_v2', 'single_prefix_v2'):
                d_unrel = json.loads(sc.build_user_delta(
                    ROOT, view2, proj, [], [], '问她这幅画稿的构图进度',
                    None, {}, {'kind': 'action'}, '', {'clock': {'day': 1, 'time': '14:35'}}, '',
                    mode=mode,
                ))
                self.assertNotIn('wardrobe_followup', d_unrel, f'{mode} must add 0 chars on unrelated turn')

            # Zone 2 Test B: Relevant turn (mentions gloves) -> compact <= 120 chars, IDENTICAL in dual & single stream!
            d_dual = json.loads(sc.build_user_delta(
                ROOT, view2, proj, [], [], '提起上次那副长手套，问她要不要改短',
                None, {}, {'kind': 'action'}, '', {'clock': {'day': 1, 'time': '14:35'}}, '',
                mode='dual_stream_v2',
            ))
            d_single = json.loads(sc.build_user_delta(
                ROOT, view2, proj, [], [], '提起上次那副长手套，问她要不要改短',
                None, {}, {'kind': 'action'}, '', {'clock': {'day': 1, 'time': '14:35'}}, '',
                mode='single_prefix_v2',
            ))
            self.assertIn('wardrobe_followup', d_dual)
            self.assertEqual(d_dual['wardrobe_followup'], d_single['wardrobe_followup'])
            self.assertIn('腕口太长', d_dual['wardrobe_followup'])
            self.assertLessEqual(len(d_dual['wardrobe_followup']), 120)

            # Zone 2 Test C: Presenting a newly purchased short glove while original is in closet
            op_ctx_new = {
                'kind': 'transfer_item',
                'recipient': '徐念薇',
                'item': {'id': 'ITEM-099', 'name': '象牙白真丝薄纱短腕手套', 'desc': '短到腕骨的薄纱手套'},
            }
            d_new = json.loads(sc.build_user_delta(
                ROOT, view2, proj, [], [], '把新买的短手套递给她',
                None, {}, {'kind': 'action'}, '', {'clock': {'day': 1, 'time': '14:40'}}, '',
                operation_context=op_ctx_new, mode='dual_stream_v2',
            ))
            self.assertIn('另购', d_new['wardrobe_followup'])
            self.assertIn('原件仍在衣橱', d_new['wardrobe_followup'])

            # Turn 3: She changes her mind ("算了，不用改了，原来的挺好") -> preference revoked & anchor archived!
            run_action_turn(
                svc,
                text='问她要不要再订做一副短手套',
                option_id='CUSTOM',
                clock={'day': 1, 'time': '14:50'},
                messages=[
                    {'kind': 'dialogue', 'speaker': '徐念薇', 'text': '算了，不用改了，原来的挺好。'},
                ],
                req_id='b2-xnw-3',
            )
            st3, ms3, _ = save_store.load_bundle(ws)
            fu3 = st3['intimate']['wardrobe']['徐念薇']['owned'][0].get('followup') or {}
            self.assertNotIn('preference', fu3)
            self.assertFalse(any(str(a.get('topic_key') or '').endswith('.pref') for a in ms3.get('anchors', [])))
            view3 = _make_view(st3, '徐念薇', '工作室', '14:55')
            d_revoked = json.loads(sc.build_user_delta(
                ROOT, view3, proj, [], [], '提起上次那副长手套',
                None, {}, {'kind': 'action'}, '', {'clock': {'day': 1, 'time': '14:55'}}, '',
            ))
            self.assertNotIn('腕口太长', d_revoked.get('wardrobe_followup', ''))
            complete_current_playback(svc)
            snap3 = svc.interaction_snapshot()
            self.assertIsNone(snap3['world']['intimate']['daily_outfit_summary']['徐念薇']['action_cue'])
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_02_shen_zhiyun_stockings_epistemic_no_spoiler_and_reveal_touch(self):
        """Shen Zhiyun SHOP-011: unrevealed auto-wear must NOT spoil first-sight; decline suppresses ask; private reveal + touch."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['presence']['徐志北'] = {'location': '公司', 'reason': '开会'}
            st['presence']['沈知韫'] = {'location': '公司', 'reason': '开会'}
            st['presence']['徐念薇'] = {'location': '工作室', 'reason': '画画'}
            st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
            st['intimate']['privacy'] = 'open_public'
            st['intimate']['room_confirmed'] = True
            st['intimate']['present_actors'] = ['沈知韫']
            stk = ic.add_owned_wardrobe_item(st, '沈知韫', _catalog_item('SHOP-011'))
            ic.equip_wardrobe_item(st, '沈知韫', stk['id'], record_just_equipped=False)
            # Mark as auto-gifted TODAY (Day 2 morning) without protagonist knowing
            st['intimate']['daily_outfit']['沈知韫']['day'] = 2
            st['intimate']['daily_outfit']['沈知韫']['applied_day'] = 2
            st['intimate']['daily_outfit']['沈知韫']['auto_gifted_id'] = stk['id']
            st['intimate']['daily_outfit']['沈知韫']['auto_gifted_name'] = stk['name']
            st['intimate']['daily_outfit']['沈知韫']['auto_gifted_announced'] = False
            save_store.save_bundle(ws, st, ly)

            # 1) Unrevealed concealable item MUST NOT spoil via daily_outfit_first_sight!
            resolved = save_store.resolve_heroine_active_outfit(st, '沈知韫', root=ROOT, location='公司', clock={'day': 2, 'time': '10:00'})
            self.assertEqual(resolved['auto_gifted_name'], '', 'Unrevealed concealed stockings must not spoil first-sight')
            view_pub = _make_view(st, '沈知韫', '公司', '10:00', day=2)
            proj = {'text': '', 'selected': [], 'omitted_count': 0, 'index': [], 'required': [], 'current': '', 'transfers': []}
            d_budget = json.loads(sc.build_user_delta(ROOT, view_pub, proj, [], [], '继续核对这页预算报价', None, {}, {'kind': 'action'}, '', {'clock': {'day': 2, 'time': '10:00'}}, ''))
            self.assertNotIn('wardrobe_followup', d_budget)
            self.assertNotIn('触感记忆丝袜', d_budget.get('daily_outfit_first_sight', ''))

            # 2) In public she refuses to discuss -> declined_discuss=True
            svc = ss.StoryService(ws)
            svc.start()
            _seed_begin(svc, text='会议室里还在核对预算。', time_str='10:00')
            st_d2, ms_d2, rc_d2 = save_store.load_bundle(ws)
            st_d2['runtime']['clock'] = {'day': 2, 'time': '10:00'}
            save_store.save_bundle(ws, st_d2, ms_d2, rc_d2)
            _d2_raw = json.loads((ws / 'data.json').read_text(encoding='utf-8'))
            _d2_raw.setdefault('story_runtime', {})['clock'] = {'day': 2, 'time': '10:00'}
            (ws / 'data.json').write_text(json.dumps(_d2_raw, ensure_ascii=False), encoding='utf-8')
            run_action_turn(
                svc,
                text='小声问她是不是穿了那双丝袜',
                option_id='CUSTOM',
                clock={'day': 2, 'time': '10:15'},
                messages=[
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你有别的意见就记在末页。'},
                ],
                req_id='b2-szy-1',
            )
            st1, _, _ = save_store.load_bundle(ws)
            rev1 = st1['intimate']['wardrobe']['沈知韫']['owned'][0]['followup']['reveal']
            self.assertTrue(rev1['declined_discuss'])
            self.assertFalse(rev1['protagonist_knows_worn'])

            # 3) After meeting in private, she reveals & real ankle touch occurs -> known_by=['徐志北','沈知韫'] & touch_occurred=True
            st1['intimate']['privacy'] = 'locked_private'
            save_store.save_bundle(ws, st1, save_store.load_bundle(ws)[1])
            run_action_turn(
                svc,
                text='散会后问她现在能问了吗',
                option_id='CUSTOM',
                clock={'day': 2, 'time': '11:30'},
                messages=[
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '猜了一下午？就是你送的那双。'},
                    {'kind': 'action', 'speaker': '沈知韫', 'text': '她按住你腕骨，把你的指尖停在脚踝上，隔着丝料微微一颤。'},
                ],
                req_id='b2-szy-2',
            )
            st2, ms2, _ = save_store.load_bundle(ws)
            rev2 = st2['intimate']['wardrobe']['沈知韫']['owned'][0]['followup']['reveal']
            self.assertTrue(rev2['protagonist_knows_worn'])
            self.assertTrue(rev2['source_revealed'])
            self.assertTrue(rev2['touch_occurred'])
            rev_anchors = [a for a in ms2.get('anchors', []) if str(a.get('topic_key') or '').endswith('.rev')]
            self.assertEqual(len(rev_anchors), 1)
            self.assertEqual(set(rev_anchors[0]['known_by']), {'徐志北', '沈知韫'})
        finally:
            shutil.rmtree(ws, ignore_errors=True)

    def test_03_su_wanqing_defer_robe_interrupt_and_pending_wear_2pc(self):
        """Su Wanqing SHOP-012: defer with guests -> robe overlay + strap cue -> knock invalidates cue; pending_wear 2PC & pin != invite."""
        ws = make_isolated_workspace()
        try:
            st, ly, _ = save_store.load_bundle(ws)
            st['presence']['徐志北'] = {'location': '市中心顶层公寓', 'reason': '晚间'}
            st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '居家'}
            st['presence']['沈知韫'] = {'location': '市中心顶层公寓', 'reason': '来访'}
            st['presence']['徐念薇'] = {'location': '工作室', 'reason': '画画'}
            st['intimate']['privacy'] = 'open_public'
            st['intimate']['room_confirmed'] = True
            st['intimate']['present_actors'] = ['苏婉青', '沈知韫']
            gown = ic.add_owned_wardrobe_item(st, '苏婉青', _catalog_item('SHOP-012'))
            # Pinning alone MUST NOT create an action_cue or explicit_rewear!
            ic.toggle_wardrobe_item_pin(st, '苏婉青', gown['id'])
            save_store.save_bundle(ws, st, ly)

            svc = ss.StoryService(ws)
            svc.start()
            snap_pin = svc.interaction_snapshot()
            self.assertIsNone(snap_pin['world']['intimate']['daily_outfit_summary']['苏婉青']['action_cue'])
            self.assertFalse(ic.has_explicit_rewear_arrangement(st, '苏婉青', gown))

            # Set pending_wear via 2PC endpoint, reload, then cancel cleanly
            r_pw = svc.wardrobe_pending_wear({
                'request_id': 'pw-1', 'base_revision': snap_pin['revision'], 'save_epoch': snap_pin['save_epoch'],
                'heroine': '苏婉青', 'item_id': gown['id'], 'context': 'private',
            })
            self.assertEqual(r_pw['status'], 'committed')
            self.assertEqual(r_pw['snapshot']['world']['intimate']['daily_outfit_summary']['苏婉青']['pending_wear']['item_id'], gown['id'])
            snap_pw = r_pw['snapshot']
            r_pw_clr = svc.wardrobe_pending_wear({
                'request_id': 'pw-2', 'base_revision': snap_pw['revision'], 'save_epoch': snap_pw['save_epoch'],
                'heroine': '苏婉青', 'item_id': '',
            })
            self.assertIsNone(r_pw_clr['snapshot']['world']['intimate']['daily_outfit_summary']['苏婉青']['pending_wear'])

            # Defer when guests are present -> arrangement recorded
            _seed_begin(svc, text='客厅里还有客人在说话。', time_str='20:00')
            run_action_turn(
                svc,
                text='把睡裙盒子递给苏婉青',
                option_id='CUSTOM',
                clock={'day': 1, 'time': '20:10'},
                messages=[
                    {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '留给我吧，等人都走了我叫你。'},
                ],
                req_id='b2-swq-1',
            )
            st1, _, _ = save_store.load_bundle(ws)
            self.assertEqual(st1['intimate']['wardrobe']['苏婉青']['equipped']['outer'], '')
            arr = st1['intimate']['wardrobe']['苏婉青']['owned'][0]['followup']['arrangement']
            self.assertIn('等人都走了我叫你', arr['quote'])

            # Guests leave -> private alone -> she wears nightgown under bathrobe and asks to adjust strap
            st1['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '离开'}
            st1['intimate']['privacy'] = 'locked_private'
            st1['intimate']['present_actors'] = ['苏婉青']
            ic.equip_wardrobe_item(st1, '苏婉青', gown['id'], record_just_equipped=False)
            save_store.save_bundle(ws, st1, save_store.load_bundle(ws)[1])

            run_action_turn(
                svc,
                text='走到门边看她',
                option_id='CUSTOM',
                clock={'day': 1, 'time': '21:15'},
                messages=[
                    {'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青的长睡袍仍好好系着，只把一边袍领拨开，细带滑下来。'},
                    {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '你送我的那条睡裙，肩带有点长，替我往上调一格。'},
                ],
                req_id='b2-swq-2',
            )
            complete_current_playback(svc)
            snap_strap = svc.interaction_snapshot()
            cue_strap = snap_strap['world']['intimate']['daily_outfit_summary']['苏婉青']['action_cue']
            self.assertIsNotNone(cue_strap)
            self.assertEqual(cue_strap['kind'], 'adjust_strap')

            # Knock interrupts -> strap cue immediately invalidated!
            run_action_turn(
                svc,
                text='刚抬手准备帮她调肩带',
                option_id='CUSTOM',
                clock={'day': 1, 'time': '21:20'},
                messages=[
                    {'kind': 'action', 'speaker': '苏婉青', 'text': '门外忽然传来敲门声，苏婉青立刻拢回袍领退开一步。'},
                ],
                req_id='b2-swq-3',
            )
            complete_current_playback(svc)
            snap_int = svc.interaction_snapshot()
            cue_after = snap_int['world']['intimate']['daily_outfit_summary']['苏婉青']['action_cue']
            self.assertFalse(cue_after and cue_after.get('kind') == 'adjust_strap', 'Interrupted strap cue must disappear immediately')
        finally:
            shutil.rmtree(ws, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()

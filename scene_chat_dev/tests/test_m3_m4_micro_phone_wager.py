#!/usr/bin/env python3
"""M3 & M4 Automated Verification: System 1 Micro-Beat, Diegetic Phone, Scale Wager, and Frontend Contracts."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest

import interaction_runtime as ir
import micro_interaction as mi
import round_runtime as rr
import save_store
import scale_wager as sw
import story_compiler as sc
import story_service as ss

REPO = Path(__file__).resolve().parents[2]


def _make_isolated_workspace(tmp: Path) -> Path:
    ws = tmp / 'ws'
    ws.mkdir(parents=True, exist_ok=True)
    for name in (
        'injection_core.py',
        'story_progression.py',
        'round_runtime.py',
        'save_store.py',
        'interaction_runtime.py',
        'story_compiler.py',
        'relationship_query.py',
        'scene_cluster.py',
        'micro_interaction.py',
        'scale_wager.py',
        'voice_director.py',
        '存档清理器.py',
        '存档开局随机盲盒.py',
    ):
        src = REPO / name
        if src.is_file():
            shutil.copy2(src, ws / name)
    shutil.copytree(REPO / 'txt文件', ws / 'txt文件')
    import importlib.util
    spec = importlib.util.spec_from_file_location('_cleaner_m34', str(ws / '存档清理器.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._reset_files(ws, keep_backup=False, request_id='init-m34', scenario_id=None)
    return ws


class M3M4MicroPhoneWagerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = _make_isolated_workspace(Path(self._tmp.name))
        self.svc = ss.StoryService(self.ws)
        self.svc.start()
        with self.svc.store._locked():
            files = self.svc.store._files()
            seg = ir.segment(self.ws, files)
            if seg:
                tot = len(seg.get('messages') or [])
                ir.update_playback(self.svc.store, seg, tot, False, allow_catchup=True)
                ir.update_playback(self.svc.store, seg, tot, True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_system1_escalation_guard_and_secret_filter(self):
        # Substantive escalation/travel/item intent must escalate to main model
        self.assertTrue(mi.detect_escalation_intent('我起身离开主宅前往顶层公寓')['escalate'])
        self.assertTrue(mi.detect_escalation_intent('我按住她强吻下去')['escalate'])
        self.assertTrue(mi.detect_escalation_intent('我拿出遗嘱直接摊牌')['escalate'])
        self.assertFalse(mi.detect_escalation_intent('我顺手问她这壶茶是什么时候泡的')['escalate'])

        # Valid fast JSON reply passes
        parsed = mi.parse_and_guard_micro_reply(
            self.ws, '徐家主宅', ['沈知韫'],
            '{"messages":[{"kind":"dialogue","speaker":"沈知韫","text":"刚沏好的碧螺春，趁热喝。"}],"hint_escalate":false}',
        )
        self.assertEqual(len(parsed['messages']), 1)
        self.assertEqual(parsed['messages'][0]['speaker'], '沈知韫')

        # Secret K01 leak in fast reply is rejected
        with self.assertRaises(ValueError):
            mi.parse_and_guard_micro_reply(
                self.ws, '徐家主宅', ['沈知韫', '徐念薇'],
                '{"messages":[{"kind":"dialogue","speaker":"沈知韫","text":"遗嘱里千亿家产全归志北了。"}]}',
                secrets_unlocked=(),
            )

        # Escalation intent via StoryService.micro_beat returns escalate=True without calling worker
        epoch = self.svc._save_epoch()
        res = self.svc.micro_beat({'save_epoch': epoch, 'text': '我准备出门前往公司'})
        self.assertTrue(res['escalate'])

    def test_diegetic_phone_three_views_and_disposition_bridge(self):
        epoch = self.svc._save_epoch()
        # Inject a simulated incoming phone call/message from story sync
        files = self.svc.store._files()
        st, _, _ = save_store.load_bundle(self.ws, files)
        mi.sync_story_phone_events(self.ws, epoch, [{
            'id': 'seg-phone-test',
            'audit': {'director_roll': {'channel': 'phone_msg'}},
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '口袋里的手机突然震动，屏幕上跳出徐承邺的查岗来电。'}],
        }], st)

        pv = self.svc.phone_view()
        self.assertIn('threads', pv)
        self.assertIn('cameras', pv)
        self.assertIn('schedule_radar', pv)
        self.assertGreaterEqual(pv['badge']['unread'], 1)
        self.assertTrue(pv['badge']['has_incoming_call'])

        # Disposition 'mute_flip' clears unread and pushes bridge summary for Zone 2
        disp = self.svc.phone_disposition({'save_epoch': epoch, 'contact': '徐承邺', 'disposition': 'mute_flip'})
        self.assertTrue(disp['ok'])
        self.assertEqual(disp['phone']['badge']['unread'], 0)
        bridge = mi.peek_phone_bridge(self.ws, epoch)
        self.assertTrue(any('静音并反扣手机' in x for x in bridge))

    def test_scale_wager_triggers_server_stake_guard_single_use_and_zone2_injection(self):
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)

        # Calm A-tier does NOT trigger wager
        calm = self.svc.wager_preview({
            'save_epoch': epoch,
            'action': '我礼貌地点点头，继续喝茶。',
            'selection': {'segment_id': seg['id'], 'option_id': 'A'},
        })
        self.assertFalse(calm['triggered'])

        # Bold C-tier triggers wager with valid 100%-summed odds
        bold = self.svc.wager_preview({
            'save_epoch': epoch,
            'action': '我逼近半步，毫不掩饰地试探她的底线。',
            'selection': {'segment_id': seg['id'], 'option_id': 'C'},
        })
        self.assertTrue(bold['triggered'])
        odds = bold['odds']
        self.assertEqual(odds['crit_success'] + odds['success'] + odds['partial_cost'] + odds['rebound'], 100)

        # Server rejects unowned stake (biz_leverage not held at start of new game)
        with self.assertRaises(rr.RoundError):
            self.svc.wager_roll({
                'save_epoch': epoch,
                'base_revision': rev,
                'action': '我逼近半步，毫不掩饰地试探她的底线。',
                'selection': {'segment_id': seg['id'], 'option_id': 'C'},
                'selected_stakes': ['biz_leverage'],
            })

        # Valid roll with vigor_push produces single-use ticket
        rolled = self.svc.wager_roll({
            'save_epoch': epoch,
            'base_revision': rev,
            'action': '我逼近半步，毫不掩饰地试探她的底线。',
            'selection': {'segment_id': seg['id'], 'option_id': 'C'},
            'selected_stakes': ['vigor_push'],
        })
        tk = rolled['ticket']
        self.assertIn(tk['outcome'], ('crit_success', 'success', 'partial_cost', 'rebound'))
        self.assertEqual(tk['stakes_committed']['vigor_cost'], 8)

        # Tampered action with the same ticket must be rejected
        with self.assertRaises(ValueError):
            sw.consume_wager_ticket(
                self.ws,
                tk['wager_id'],
                save_epoch=epoch,
                base_revision=rev,
                action_sig='tampered-sig',
            )

        # Valid consumption succeeds once and rejects replay
        act_sig = rr._digest(rr._json({
            'action': '我逼近半步，毫不掩饰地试探她的底线。',
            'selection': {'segment_id': seg['id'], 'option_id': 'C'},
            'operation': None,
        }))[:24]
        consumed = sw.consume_wager_ticket(
            self.ws, tk['wager_id'], save_epoch=epoch, base_revision=rev, action_sig=act_sig,
        )
        self.assertEqual(consumed['wager_id'], tk['wager_id'])
        with self.assertRaises(ValueError):
            sw.consume_wager_ticket(
                self.ws, tk['wager_id'], save_epoch=epoch, base_revision=rev, action_sig=act_sig,
            )

        # Zone 2 dynamically injects pre_turn_verdict without touching static prefixes
        st, _, _ = save_store.load_bundle(self.ws, files)
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫']
        delta = json.loads(sc.build_user_delta(
            self.ws, st, {'text': '', 'entries': []}, [], [], '逼近试探', {'option_id': 'C'}, None, None, {}, {'clock': {'day': 1, 'time': '20:00'}}, '',
            mode='dual_stream_v2',
            pre_turn_verdict={'outcome': tk['outcome'], 'directive': tk['narrative_directive']},
            phone_bridge=['【手机处置】静音反扣'],
        ))
        self.assertEqual(delta['pre_turn_verdict']['outcome'], tk['outcome'])
        self.assertIn('phone_bridge', delta)

    def test_frontend_html_js_contracts_and_zero_lightning_emoji(self):
        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        for dom_id in (
            'clusterSealBtn', 'hudPhoneBtn', 'hudPhoneDot',
            'playbackInterruptBtn', 'interruptQuickSheet', 'interruptInput',
            'clusterFullBanner', 'microBeatPanel', 'microBeatToggleBtn',
            'phoneDialog', 'phoneTabBar', 'wagerDialog', 'wagerBeam', 'wagerRollBtn', 'wagerSkipBtn',
        ):
            self.assertIn(f'id="{dom_id}"', html, f'Missing DOM element #{dom_id}')
        self.assertNotIn('⚡', html)
        self.assertNotIn('⚡', js)
        self.assertNotIn('⚡', css)

    # ---------------- Shared Helpers for M3/M4 Regression ----------------

    def _advance_clock_str(self, minutes=6):
        st, _, _ = save_store.load_bundle(self.ws)
        ck = (st.get('runtime') or {}).get('clock') or {'day': 1, 'time': '12:00'}
        day = int(ck.get('day') or 1)
        hh, mm = [int(x) for x in str(ck.get('time') or '12:00').split(':')]
        tot = hh * 60 + mm + minutes
        day += tot // (24 * 60)
        tot %= (24 * 60)
        return {'day': day, 'time': f'{tot // 60:02d}:{tot % 60:02d}', 'basis': '对话自然推进'}

    def _build_dual_json(self, fg_text, *, category='C', location='徐家主宅', npc='沈知韫'):
        return json.dumps({
            'dual_stage_version': 1,
            'foreground_text': fg_text,
            'settlement': {
                'operation': None,
                'handoff': '',
                'checks': {
                    'intent': '玩家推进剧情。',
                    'knowledge': '仅依据在场人物与当前可见信息。',
                    'action': '台词与动作一致。',
                    'pace': '正常推进当前幕。',
                },
                'resolution': {
                    'category': category,
                    'basis': f'依据本次实际行动评定为{category}档。',
                    'clock': self._advance_clock_str(6),
                    'events': [],
                    'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': ''},
                    'conditions': {
                        'intensity': category,
                        'effective_progress': True,
                        'scene': location,
                        'npc': npc,
                        'action_changed': True,
                        'stress_signals': 0,
                        'breakout_triggered': [],
                    },
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
            },
        }, ensure_ascii=False)

    # ---------------- BUG-04: Cluster Wager Exposure, Ticket Burn, Cancel & Retry ----------------

    def test_wager_cluster_provisional_exposure_seal_deduction_ticket_burn_and_retry(self):
        import scene_cluster as scluster
        import story_progression as sp

        st, ly, rc = save_store.load_bundle(self.ws)
        cur_loc = str(((st.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        st.setdefault('presence', {}).setdefault('沈知韫', {})['location'] = cur_loc
        st.setdefault('intel', {})['leverage_charges'] = 1
        st.setdefault('intimate', {}).setdefault('host_phys', {})['vigor'] = 30
        st['panels']['系统宿主']['体力'] = 100
        save_store.save_bundle(self.ws, st, ly, rc)

        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)

        # 1) Roll wager on Beat 1 with biz_leverage (1 charge available)
        bold_action = '我逼近半步，毫不掩饰地试探她的底线。'
        rolled = self.svc.wager_roll({
            'save_epoch': epoch,
            'base_revision': rev,
            'action': bold_action,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            'selected_stakes': ['biz_leverage'],
        })
        tk1 = rolled['ticket']
        self.assertEqual(tk1['stakes_committed']['biz_leverage_cost'], 1)

        # Commit Beat 1 into cluster buffer
        self.svc.create({
            'request_id': 'wager-cl-b1',
            'base_revision': rev,
            'action': bold_action,
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            'wager_id': tk1['wager_id'],
        })
        cl_claim = self.svc.claim({})
        lease1 = cl_claim['task']['lease']
        mat1 = self.svc.material('wager-cl-b1', {
            'lease': lease1, 'chat_id': 'c-w1', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        del1 = dict(mat1['delivery'])
        del1['user_message_timestamp'] = 1000
        out1 = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        b1_res = self.svc.result('wager-cl-b1', {
            'lease': lease1,
            'cluster_stage1_only': True,
            'foreground_text': '[N] 气氛陡然紧绷。\n[D:沈知韫] 你到底想问什么？\n---DECISION---\nPROMPT: 下一步？\nA: 退半步\nB: 停顿\nC: 继续逼近',
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-w1', 'participant_id': 'agy_stage1',
                'outcome': out1, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': out1, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': del1,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 0, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        beat1_id = b1_res['beat']['id']
        scluster.update_beat_playback(self.ws, epoch, beat1_id, 2, True, allow_catchup=True)

        # Verify provisional_leverage_used=1 blocks 2nd reuse in wager_preview & wager_roll!
        cl_now = scluster.load_cluster(self.ws, save_epoch=epoch)
        self.assertEqual(cl_now['provisional_leverage_used'], 1)
        prev2 = self.svc.wager_preview({
            'save_epoch': epoch,
            'action': bold_action,
            'selection': {'segment_id': beat1_id, 'option_id': 'CUSTOM'},
        })
        self.assertNotIn('biz_leverage', [s['id'] for s in prev2['available_stakes']])
        with self.assertRaises(rr.RoundError):
            self.svc.wager_roll({
                'save_epoch': epoch,
                'base_revision': rev,
                'action': bold_action,
                'selection': {'segment_id': beat1_id, 'option_id': 'CUSTOM'},
                'selected_stakes': ['biz_leverage'],
            })

        # Seal cluster -> accumulated biz_leverage_cost (1) must be deducted cleanly on commit
        seal_res = self.svc.seal_cluster({'save_epoch': epoch, 'reason': 'manual'})
        seal_id = seal_res['request_id']
        c2 = self.svc.claim({})
        lease2 = c2['task']['lease']
        mat2 = self.svc.material(seal_id, {
            'lease': lease2, 'chat_id': 'c-w2', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        del2 = dict(mat2['delivery'])
        del2['user_message_timestamp'] = 1000
        out2 = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        res_seal = self.svc.result(seal_id, {
            'lease': lease2,
            'text': self._build_dual_json(mat2['stage1_checkpoint']['foreground_text'], category='C', location=cur_loc, npc='沈知韫'),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-w2', 'participant_id': 'agy_stage1',
                'outcome': out2, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': out2, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': del2,
            },
            'timing': {'generation_ms': 0, 'settlement_ms': 15, 'preflight_ms': 0, 'generation_passes': 0, 'settlement_passes': 1},
        })
        self.assertEqual(res_seal['task']['status'], 'committed')
        st_sealed, _, _ = save_store.load_bundle(self.ws)
        self.assertEqual(st_sealed['intel']['leverage_charges'], 0)

        # Complete playback on sealed segment
        with self.svc.store._locked():
            seg_s = ir.segment(self.ws, self.svc.store._files())
            tot_s = len(seg_s.get('messages') or [])
            ir.update_playback(self.svc.store, seg_s, tot_s, True, allow_catchup=True)

        # 2) Pre-reserve 体力不足 must NOT burn ticket; sp.cancel must NOT un-consume ticket
        ir.save_story_prefs(self.ws, {'settlement_cadence': 'per_turn'})
        rev2 = rr._revision(self.svc.store._files())
        act_sig2 = rr._digest(rr._json({'action': bold_action, 'selection': {'segment_id': seg_s['id'], 'option_id': 'CUSTOM'}, 'operation': None}))[:24]

        # Drop stamina to 1 so reserve() rejects pre-reserve -> ticket MUST stay unconsumed
        st_low, ly_low, rc_low = save_store.load_bundle(self.ws)
        st_low['panels']['系统宿主']['体力'] = 1
        save_store.save_bundle(self.ws, st_low, ly_low, rc_low)
        rev_low = rr._revision(self.svc.store._files())
        tk_low = self.svc.wager_roll({
            'save_epoch': epoch,
            'base_revision': rev_low,
            'action': bold_action,
            'selection': {'segment_id': seg_s['id'], 'option_id': 'CUSTOM'},
            'selected_stakes': ['vigor_push'],
        })['ticket']
        with self.assertRaises(rr.RoundError):
            sp.create(self.svc, {
                'request_id': 'wager-low-stamina',
                'base_revision': rev_low,
                'action': bold_action,
                'entry_mode': ir.MODE,
                'save_epoch': epoch,
                'selection': {'segment_id': seg_s['id'], 'option_id': 'CUSTOM'},
                'wager_id': tk_low['wager_id'],
            })
        # Ticket still valid (not burned!)
        validated_still = sw.validate_wager_ticket(
            self.ws, tk_low['wager_id'], save_epoch=epoch, base_revision=rev_low, action_sig=act_sig2,
        )
        self.assertFalse(validated_still['consumed'])

        # Restore stamina -> sp.create consumes ticket; sp.cancel MUST NOT un-consume it
        st_ok, ly_ok, rc_ok = save_store.load_bundle(self.ws)
        st_ok['panels']['系统宿主']['体力'] = 50
        save_store.save_bundle(self.ws, st_ok, ly_ok, rc_ok)
        rev_ok = rr._revision(self.svc.store._files())
        tk_ok = self.svc.wager_roll({
            'save_epoch': epoch,
            'base_revision': rev_ok,
            'action': bold_action,
            'selection': {'segment_id': seg_s['id'], 'option_id': 'CUSTOM'},
            'selected_stakes': ['vigor_push'],
        })['ticket']
        int_ctx = {'cut_at_index': 0, 'cut_speaker': '沈知韫', 'cut_line': '...', 'reason': 'test'}
        sp.create(self.svc, {
            'request_id': 'wager-consume-cancel',
            'base_revision': rev_ok,
            'action': bold_action,
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg_s['id'], 'option_id': 'CUSTOM'},
            'wager_id': tk_ok['wager_id'],
        }, interrupt_context=int_ctx)
        # Cancel -> ticket remains consumed!
        sp.cancel(self.svc, 'wager-consume-cancel')
        with self.assertRaises(ValueError):
            sw.validate_wager_ticket(self.ws, tk_ok['wager_id'], save_epoch=epoch, base_revision=rev_ok, action_sig=act_sig2)

        # 3) sp.retry preserves wager_verdict, wager_stakes, and interrupt_context
        tk_retry = self.svc.wager_roll({
            'save_epoch': epoch,
            'base_revision': rev_ok,
            'action': bold_action,
            'selection': {'segment_id': seg_s['id'], 'option_id': 'CUSTOM'},
            'selected_stakes': ['vigor_push'],
        })['ticket']
        sp.create(self.svc, {
            'request_id': 'wager-retry-1',
            'base_revision': rev_ok,
            'action': bold_action,
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg_s['id'], 'option_id': 'CUSTOM'},
            'wager_id': tk_retry['wager_id'],
        }, interrupt_context=int_ctx)
        c_r = self.svc.claim({})
        self.svc.result('wager-retry-1', {'lease': c_r['task']['lease'], 'error': 'simulated worker fail'})
        retried = sp.retry(self.svc, 'wager-retry-1', {})
        with self.svc.store._locked():
            jb_retried = self.svc._read()['jobs']['wager-retry-1']
        self.assertEqual(jb_retried['wager_verdict']['wager_id'], tk_retry['wager_id'])
        self.assertEqual(jb_retried['wager_stakes']['vigor_cost'], 8)
        self.assertEqual(jb_retried['interrupt_context'], int_ctx)

    # ---------------- BUG-09a/b, BUG-17(BE) ----------------

    def test_phone_and_micro_beat_spoiler_guard_device_channel_and_concurrency(self):
        import threading
        import time as _time

        # Commit a real 3-line turn where line 2 (index 2) is an unrevealed phone call from 苏婉青
        ir.save_story_prefs(self.ws, {'settlement_cadence': 'per_turn'})
        st0, ly0, rc0 = save_store.load_bundle(self.ws)
        cur_loc0 = str(((st0.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        cast0 = [h for h in save_store.HEROINES if str(((st0.get('presence') or {}).get(h) or {}).get('location') or '') == cur_loc0]
        npc0 = cast0[0] if cast0 else None
        epoch0 = self.svc._save_epoch()
        files0 = self.svc.store._files()
        rev0 = rr._revision(files0)
        seg0 = ir.segment(self.ws, files0)
        self.svc.create({
            'request_id': 'phone-spoiler-turn',
            'base_revision': rev0,
            'action': '我端起茶杯望向窗外',
            'entry_mode': ir.MODE,
            'save_epoch': epoch0,
            'selection': {'segment_id': seg0['id'], 'option_id': 'CUSTOM'},
        })
        c_ph = self.svc.claim({})
        l_ph = c_ph['task']['lease']
        m_ph = self.svc.material('phone-spoiler-turn', {
            'lease': l_ph, 'chat_id': 'c-ph', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        d_ph = dict(m_ph['delivery'])
        d_ph['user_message_timestamp'] = 1000
        o_ph = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        fg_ph = (
            '[N] 客厅里茶水微温。\n'
            '[N] 窗外风声轻拂。\n'
            '[N] 口袋手机震动，苏婉青发来查岗来电！\n'
            '---DECISION---\nPROMPT: 接下来？\nA: 接听\nB: 静音\nC: 放置'
        )
        self.svc.result('phone-spoiler-turn', {
            'lease': l_ph,
            'text': self._build_dual_json(fg_ph, category='A', location=cur_loc0, npc=npc0),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-ph', 'participant_id': 'agy_stage1',
                'outcome': o_ph, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': o_ph, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': d_ph,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 15, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        with self.svc.store._locked():
            seg = ir.segment(self.ws, self.svc.store._files())
            ir.update_playback(self.svc.store, seg, 1, False, allow_catchup=True)

        # Deploy aroma (status), audio, and video devices; move 苏婉青 offstage
        st, ly, rc = save_store.load_bundle(self.ws)
        st.setdefault('items', {})['deployed'] = [
            {'id': 'dep-aroma', 'name': '栀子香薰机', 'status': '已部署', 'system_effect': 'deploy_device:aroma', 'location': '书房', 'spot': '书架', 'remaining_turns': 5},
            {'id': 'dep-audio', 'name': '隐蔽录音器', 'status': '已部署', 'system_effect': 'deploy_device:audio', 'location': '书房', 'spot': '桌底', 'remaining_turns': 5},
            {'id': 'dep-video', 'name': '针孔摄像头', 'status': '已部署', 'system_effect': 'deploy_device:camera', 'location': '客厅', 'spot': '吊灯', 'remaining_turns': 5},
        ]
        cur_loc_p = str(((st.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        offstage_loc = '顶层公寓' if cur_loc_p != '顶层公寓' else '徐家主宅'
        st['presence']['苏婉青']['location'] = offstage_loc
        save_store.save_bundle(self.ws, st, ly, rc)

        epoch = self.svc._save_epoch()
        mi.clear_phone_runtime(self.ws)

        # 1) phone_view() MUST NOT leak unrevealed line 2 (index 2); cameras MUST exclude aroma
        pv = self.svc.phone_view()
        self.assertEqual(pv['badge']['unread'], 0)
        su_th = next(t for t in pv['threads'] if t['contact'] == '苏婉青')
        self.assertEqual(su_th['messages'], [])
        cam_ids = [c['item_id'] for c in pv['cameras']]
        self.assertEqual(set(cam_ids), {'dep-audio', 'dep-video'})
        self.assertNotIn('dep-aroma', cam_ids)
        cam_map = {c['item_id']: c for c in pv['cameras']}
        self.assertEqual(cam_map['dep-audio']['channel'], 'audio')
        self.assertEqual(cam_map['dep-video']['channel'], 'video')
        self.assertEqual(pv['badge']['camera_count'], 2)

        # 2) micro_beat() recent_context MUST slice [:revealed] (1) and NOT leak lines 1..2
        captured_user_contents = []
        orig_dispatch = self.svc._dispatch_aux_to_worker
        try:
            def _mock_micro(kind, target, sys_p, usr_c, **kw):
                captured_user_contents.append(usr_c)
                return {'claimed': True, 'text': '{"messages":[{"kind":"narration","speaker":"","text":"茶杯边沿微微泛白。"}],"hint_escalate":false}', 'duration_ms': 8}
            self.svc._dispatch_aux_to_worker = _mock_micro
            mb_res = self.svc.micro_beat({'save_epoch': epoch, 'text': '我低头看了一眼茶杯'})
            self.assertTrue(mb_res['ok'])
            self.assertEqual(len(captured_user_contents), 1)
            uc = json.loads(captured_user_contents[0])
            self.assertEqual(len(uc['recent_context']), 1)
            self.assertNotIn('苏婉青', ' '.join(uc['recent_context']))
        finally:
            self.svc._dispatch_aux_to_worker = orig_dispatch

        # Once playback completes, phone_view() DOES sync the call
        with self.svc.store._locked():
            seg_done = ir.segment(self.ws, self.svc.store._files())
            ir.update_playback(self.svc.store, seg_done, 3, False, allow_catchup=True)
            ir.update_playback(self.svc.store, seg_done, 3, True)
        pv_done = self.svc.phone_view()
        self.assertEqual(pv_done['badge']['unread'], 1)

        # 3) phone_message ACTIVE job guard & atomic sent_in_gap <= 2 under concurrency (BUG-17)
        with self.svc.store._locked():
            st_j = self.svc._read()
            st_j['jobs']['dummy-active'] = {'request_id': 'dummy-active', 'status': 'generating', 'lease_until': _time.time() + 60}
            self.svc._write(st_j)
        with self.assertRaises(rr.ConflictError):
            self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': '在忙吗？'})
        with self.svc.store._locked():
            st_j = self.svc._read()
            st_j['jobs'].pop('dummy-active', None)
            self.svc._write(st_j)

        # Error in aux worker must release pending_sends slot cleanly
        try:
            self.svc._dispatch_aux_to_worker = lambda *a, **kw: {'claimed': True, 'error': 'simulated aux fail'}
            with self.assertRaises(rr.RoundError):
                self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': '在忙吗？'})
            rt_err = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            self.assertEqual(rt_err['pending_sends'], 0)
            self.assertEqual(rt_err['sent_in_gap'], 0)
        finally:
            self.svc._dispatch_aux_to_worker = orig_dispatch

        # 4 concurrent phone_message calls -> at most 2 succeed (MAX_PHONE_MESSAGES_PER_GAP=2)
        def _slow_phone_aux(*a, **kw):
            _time.sleep(0.05)
            return {'claimed': True, 'text': '{"reply":"嗯，刚才在看画稿。","mood":"calm"}'}

        self.svc._dispatch_aux_to_worker = _slow_phone_aux
        outcomes = []
        lock = threading.Lock()

        def _worker_call(idx):
            try:
                r = self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': f'第{idx}条消息'})
                with lock:
                    outcomes.append(('ok', r))
            except Exception as exc:
                with lock:
                    outcomes.append(('err', exc))

        try:
            threads = [threading.Thread(target=_worker_call, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=5)
        finally:
            self.svc._dispatch_aux_to_worker = orig_dispatch

        ok_cnt = sum(1 for k, _ in outcomes if k == 'ok')
        err_cnt = sum(1 for k, _ in outcomes if k == 'err')
        self.assertEqual(ok_cnt, 2)
        self.assertEqual(err_cnt, 2)
        rt_final = mi.load_phone_runtime(self.ws, save_epoch=epoch)
        self.assertEqual(rt_final['sent_in_gap'], 2)
        self.assertEqual(rt_final['pending_sends'], 0)

    # ---------------- BUG-08b-d, BUG-09b-c, BUG-10, BUG-15(wager), BUG-18 ----------------

    def test_m3_m4_frontend_ui_guardrails_and_contracts(self):
        import re as _re
        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')

        # 1) Zero undefined UI anti-pattern classes across HTML/JS/CSS (BUG-10)
        for bad_cls in ('btn-primary', 'sheet-shell', 'sheet-head', 'icon-close-btn', 'sheet-foot'):
            pat = _re.compile(r'(?<![\w-])' + _re.escape(bad_cls) + r'(?![\w-])')
            self.assertIsNone(pat.search(html), f'Unexpected class {bad_cls} in HTML')
            self.assertIsNone(pat.search(js), f'Unexpected class {bad_cls} in JS')
            self.assertIsNone(pat.search(css), f'Unexpected class {bad_cls} in CSS')

        # #phoneDialog & #wagerDialog use canonical sheet structure & openSheetDialog/closeSheetDialog
        for dlg_id in ('phoneDialog', 'wagerDialog'):
            m = _re.search(rf'<dialog id="{dlg_id}"[^>]*>([\s\S]*?)</dialog>', html)
            self.assertIsNotNone(m, f'Missing dialog #{dlg_id}')
            block = m.group(1)
            self.assertIn('class="sheet-handle"', block)
            self.assertIn('class="dialog-head', block)
            self.assertIn('class="close-btn"', block)
            self.assertIn('data-close', block)
            self.assertIn('sheet-pad', block)
        self.assertIn("openSheetDialog(dlg)", js)
        self.assertIn("closeSheetDialog($('wagerDialog'))", js)
        self.assertIn("closeSheetDialog($('phoneDialog'))", js)
        self.assertNotIn("$('phoneDialog')?.showModal", js)
        self.assertNotIn("$('wagerDialog')?.showModal", js)

        # 2) Idle-seal guard pauses when wager/phone open or wagerBusy/enqueueBusy active (BUG-08b)
        self.assertIn('function isClusterIdleBlocked()', js)
        self.assertIn("$('wagerDialog')?.open", js)
        self.assertIn("$('phoneDialog')?.open", js)
        self.assertIn('wagerBusy', js)
        self.assertIn('enqueueBusy', js)

        # 3) daily_tactic captured before resetDailyTacticState and passed to wager (BUG-08c)
        self.assertIn('const savedTacticSnapshot = { ...dailyTacticState };', js)
        self.assertIn('savedTactic: savedTacticSnapshot', js)
        self.assertIn('dailyTactic: ready.savedTactic?.stance', js)

        # 4) #wagerDialog cancel/close cleanup & 720ms timer abort token (BUG-08d, BUG-15)
        self.assertIn('function cancelWagerFlow(', js)
        self.assertIn("addEventListener('cancel', () => cancelWagerFlow", js)
        self.assertIn("addEventListener('close', () => cancelWagerFlow", js)
        self.assertIn('myToken !== wagerRollToken || rollEpoch !== cache.epoch || !wagerCtx', js)

        # 5) micro_beat hint_escalate refreshes log via restore() & opens #composerSheet on mobile (BUG-09c)
        self.assertIn('if (res.ok || res.entry) {', js)
        self.assertIn('await restore();', js)
        self.assertIn('if (isMobileViewport() && !composerSheetOpen) {', js)
        self.assertIn('openComposerSheet({ focus: true });', js)

        # 5b) Unified single composer input: no duplicate toggle/input or separate #microBeatInput
        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        self.assertNotIn('id="microBeatInput"', html)
        self.assertIn('id="composerModeBar"', html)
        self.assertIn('id="sheetModeBar"', html)
        self.assertIn('.custom-form.has-choices.is-compact .custom-form-toggle { display: flex; }', css)
        self.assertNotIn('.custom-form.has-choices .custom-form-toggle { display: flex; }', css)

        # 6) Phone camera vs audio copy separation (BUG-09b)
        self.assertIn("const isVideo = cam.channel === 'video';", js)
        self.assertIn("isVideo ? '远程窥探此刻画面' : '远程窃听此刻动静'", js)

        # 7) CSS guardrails (BUG-18)
        self.assertIsNone(_re.search(r'\.wager-seg-[a-z]+\s*\{[^}]*transition\s*:\s*[^}]*width', css))
        self.assertIn('html[data-stage-motion="off"] .hud-cluster-dot', css)
        self.assertIn('.hud-cluster-pill { min-height: 40px;', css)
        self.assertIn('.interrupt-chip, .close-btn, .phone-actions-row button { min-height: 40px;', css)
        self.assertIn('width: 100%; text-align: left;', css)
        self.assertLess(len(css.splitlines()), 7500)
        self.assertLessEqual(css.count('!important'), 20)

    # ---------------- Gate 2 / Empirical Challenger Repair Iteration 1 Regression ----------------

    @staticmethod
    def _extract_js_block(js_text: str, marker: str) -> str:
        idx = js_text.index(marker)
        paren_start = js_text.index('(', idx)
        pdepth = 0
        pos = paren_start
        in_str = ''
        esc = False
        while pos < len(js_text):
            ch = js_text[pos]
            if in_str:
                if esc:
                    esc = False
                elif ch == '\\':
                    esc = True
                elif ch == in_str:
                    in_str = ''
            elif ch in ("'", '"', '`'):
                in_str = ch
            elif ch == '(':
                pdepth += 1
            elif ch == ')':
                pdepth -= 1
                if pdepth == 0:
                    pos += 1
                    break
            pos += 1
        brace_start = js_text.index('{', pos)
        depth = 0
        in_str = ''
        esc = False
        for i in range(brace_start, len(js_text)):
            ch = js_text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == '\\':
                    esc = True
                elif ch == in_str:
                    in_str = ''
                continue
            if ch in ("'", '"', '`'):
                in_str = ch
                continue
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    return js_text[idx:i + 1]
        raise ValueError(f'Unclosed JS block for {marker}')

    def test_m4_node_vm_wager_dialog_close_and_swipe_abort_720ms_race(self):
        import subprocess
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        fn_cancel_close = self._extract_js_block(js, 'function cancelSheetClosing(dlg)')
        fn_close = self._extract_js_block(js, 'function closeSheetDialog(dlg)')
        fn_swipe = self._extract_js_block(js, 'function bindSheetSwipeDismiss(dlg)')
        fn_cancel_wager = self._extract_js_block(js, 'function cancelWagerFlow(')
        wager_roll_block = self._extract_js_block(js, "$('wagerRollBtn').onclick = async () =>")

        runner = f"""
const vm = require('vm');
const assert = require('assert');

function makeEl(id) {{
  const listeners = new Map();
  const classes = new Set(id === 'wagerDialog' ? ['sheet-dialog'] : []);
  const el = {{
    id,
    open: id === 'wagerDialog',
    hidden: true,
    disabled: false,
    className: '',
    textContent: '',
    dataset: {{}},
    style: {{}},
    classList: {{
      contains: c => classes.has(c),
      add: (...cs) => cs.forEach(c => classes.add(c)),
      remove: (...cs) => cs.forEach(c => classes.delete(c)),
    }},
    addEventListener: (ev, fn) => {{
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    }},
    removeEventListener: (ev, fn) => {{
      const arr = listeners.get(ev) || [];
      listeners.set(ev, arr.filter(x => x !== fn));
    }},
    dispatch: (ev, payload = {{}}) => {{
      for (const fn of [...(listeners.get(ev) || [])]) fn(payload);
    }},
    close: () => {{ el.open = false; }},
    querySelector: sel => {{
      if (id === 'wagerDialog' && sel === '.dialog-head') return gripEl;
      return null;
    }},
  }};
  return el;
}}

const gripEl = makeEl('wagerHead');
const wagerDlg = makeEl('wagerDialog');
const rollBtn = makeEl('wagerRollBtn');
const skipBtn = makeEl('wagerSkipBtn');
const banner = makeEl('wagerVerdictBanner');
const elems = {{ wagerDialog: wagerDlg, wagerRollBtn: rollBtn, wagerSkipBtn: skipBtn, wagerVerdictBanner: banner }};

const enqueueCalls = [];
const sandbox = {{
  console, process, Map, Set, Promise, Date, Math,
  setTimeout, clearTimeout,
  requestAnimationFrame: cb => setTimeout(cb, 0),
  sheetCloseControllers: new WeakMap(),
  wagerRollToken: 0,
  wagerRollTimer: null,
  wagerCtx: null,
  wagerBusy: false,
  cache: {{ epoch: 'ep-wager' }},
  snapshot: {{ revision: 'rev-1', playback: {{ segment_id: 'seg-1' }} }},
  dailyTacticState: {{ stance: 'bold' }},
  $: id => elems[id] || null,
  reducedMotion: () => false,
  syncDockHubActive: () => {{}},
  scheduleClusterIdleSeal: () => {{}},
  haptic: () => {{}},
  uiCue: () => {{}},
  toast: () => {{}},
  api: async () => ({{ ticket: {{ wager_id: 'wgr-1', tone: 'gold', outcome_label: '稳妥达成', roll_val: 42 }} }}),
  enqueue: (...args) => {{ enqueueCalls.push(args); }},
}};

const code = [
  {json.dumps(fn_cancel_close)},
  {json.dumps(fn_close)},
  {json.dumps(fn_swipe)},
  {json.dumps(fn_cancel_wager)},
  {json.dumps(wager_roll_block)},
].join('\\n');

vm.runInNewContext(code, sandbox);

(async () => {{
  // Case A: closeSheetDialog during 720ms roll timer aborts immediately and never calls enqueue()
  wagerDlg.open = true;
  delete wagerDlg.dataset.closing;
  sandbox.wagerCtx = {{ text: '强行试探', op: null, optionId: 'CUSTOM', dailyTactic: 'bold', selectedStakes: [] }};
  sandbox.wagerBusy = false;
  const p1 = rollBtn.onclick();
  await p1; // wager/roll resolved -> 720ms setTimeout armed
  assert.notStrictEqual(sandbox.wagerRollTimer, null);
  const tokBefore = sandbox.wagerRollToken;

  sandbox.closeSheetDialog(wagerDlg);
  assert.strictEqual(wagerDlg.dataset.closing, '1');
  assert.strictEqual(sandbox.wagerCtx, null);
  assert.strictEqual(sandbox.wagerRollTimer, null);
  assert.strictEqual(sandbox.wagerRollToken, tokBefore + 1);

  await new Promise(r => setTimeout(r, 820));
  assert.strictEqual(enqueueCalls.length, 0, 'closeSheetDialog during 720ms timer must prevent enqueue()');
  assert.strictEqual(wagerDlg.open, false);

  // Case B: swipe dismiss via bindSheetSwipeDismiss during 720ms timer also aborts and never calls enqueue()
  sandbox.bindSheetSwipeDismiss(wagerDlg);
  wagerDlg.open = true;
  delete wagerDlg.dataset.closing;
  sandbox.wagerCtx = {{ text: '二次试探', op: null, optionId: 'CUSTOM', dailyTactic: 'bold', selectedStakes: [] }};
  sandbox.wagerBusy = false;
  const p2 = rollBtn.onclick();
  await p2;
  assert.notStrictEqual(sandbox.wagerRollTimer, null);

  gripEl.dispatch('touchstart', {{ touches: [{{ clientX: 50, clientY: 100 }}], target: gripEl }});
  gripEl.dispatch('touchmove', {{ touches: [{{ clientX: 50, clientY: 230 }}], cancelable: true, preventDefault: () => {{}} }});
  gripEl.dispatch('touchend', {{}});
  assert.strictEqual(sandbox.wagerCtx, null);
  assert.strictEqual(sandbox.wagerRollTimer, null);

  await new Promise(r => setTimeout(r, 820));
  assert.strictEqual(enqueueCalls.length, 0, 'swipe dismiss during 720ms timer must prevent enqueue()');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
        proc = subprocess.run(['node', '-e', runner], capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    def test_lore_persona_secret_guard_hardening(self):
        epoch = self.svc._save_epoch()
        st, _, _ = save_store.load_bundle(self.ws, self.svc.store._files())

        # 1) sync_story_phone_events strips right-hand ｜subtext before storing rt['threads']
        rt = mi.sync_story_phone_events(self.ws, epoch, [{
            'id': 'seg-phone-subtext',
            'audit': {'director_roll': {'channel': 'phone_msg'}},
            'messages': [{
                'kind': 'dialogue',
                'speaker': '苏婉青',
                'text': '手机震动，苏婉青发来消息：｛今晚记得按时回家。｜其实是我替承邺盯梢的绝密任务｝',
            }],
        }], st)
        su_msgs = rt.get('threads', {}).get('苏婉青', [])
        self.assertTrue(su_msgs)
        stored_txt = su_msgs[-1]['text']
        self.assertIn('今晚记得按时回家。', stored_txt)
        self.assertNotIn('替承邺盯梢的绝密任务', stored_txt)

        # 2) parse_and_guard_micro_reply & parse_phone_reply reject Xu Nianwei reverse kinship & Su Wanqing manor residence conflict
        xnw_bad_lines = (
            '哥哥，画室这边的画布快不够了。',
            '志北哥，顺路帮我带杯咖啡吧。',
            '我这个当妹妹的还能真不管你吗？',
            '在外面别说我是你小妹。',
            '再怎么说我也只是徐家养妹。',
        )
        for bad in xnw_bad_lines:
            with self.assertRaises(ValueError, msg=f'micro should reject Xu Nianwei kinship: {bad}'):
                mi.parse_and_guard_micro_reply(
                    self.ws, '美院画室', ['徐念薇'],
                    json.dumps({'messages': [{'kind': 'dialogue', 'speaker': '徐念薇', 'text': bad}], 'hint_escalate': False}, ensure_ascii=False),
                )
            with self.assertRaises(ValueError, msg=f'phone should reject Xu Nianwei kinship: {bad}'):
                mi.parse_phone_reply(
                    self.ws, '徐念薇', '美院画室',
                    json.dumps({'reply': bad, 'mood': 'calm'}, ensure_ascii=False),
                )

        su_bad_lines = (
            '我在主宅自己的卧室换件衣服。',
            '苏婉青一直住在徐家主宅二楼东侧。',
        )
        for bad in su_bad_lines:
            with self.assertRaises(ValueError, msg=f'micro should reject Su Wanqing manor residence: {bad}'):
                mi.parse_and_guard_micro_reply(
                    self.ws, '市中心顶层公寓', ['苏婉青'],
                    json.dumps({'messages': [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': bad}], 'hint_escalate': False}, ensure_ascii=False),
                )
            with self.assertRaises(ValueError, msg=f'phone should reject Su Wanqing manor residence: {bad}'):
                mi.parse_phone_reply(
                    self.ws, '苏婉青', '市中心顶层公寓',
                    json.dumps({'reply': bad, 'mood': 'calm'}, ensure_ascii=False),
                )

        # Own-bedroom phrasing is allowed at her own top-floor apartment but rejected at main manor
        su_own_room = '我先回自己的卧室休息了。'
        ok_micro = mi.parse_and_guard_micro_reply(
            self.ws, '市中心顶层公寓', ['苏婉青'],
            json.dumps({'messages': [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': su_own_room}], 'hint_escalate': False}, ensure_ascii=False),
        )
        self.assertEqual(ok_micro['messages'][0]['text'], su_own_room)
        ok_phone = mi.parse_phone_reply(
            self.ws, '苏婉青', '市中心顶层公寓',
            json.dumps({'reply': su_own_room, 'mood': 'calm'}, ensure_ascii=False),
        )
        self.assertEqual(ok_phone['reply'], su_own_room)
        with self.assertRaises(ValueError):
            mi.parse_and_guard_micro_reply(
                self.ws, '徐家主宅', ['苏婉青'],
                json.dumps({'messages': [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': su_own_room}], 'hint_escalate': False}, ensure_ascii=False),
            )
        with self.assertRaises(ValueError):
            mi.parse_phone_reply(
                self.ws, '苏婉青', '徐家主宅',
                json.dumps({'reply': su_own_room, 'mood': 'calm'}, ensure_ascii=False),
            )

        # 3) svc.phone_message rejects explicit sexual/item/K01-will escalation upfront without consuming quota, while allowing normal WeChat questions
        st_m, ly_m, rc_m = save_store.load_bundle(self.ws)
        p_loc = str(((st_m.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        st_m['presence']['苏婉青']['location'] = '市中心顶层公寓' if p_loc != '市中心顶层公寓' else '美院画室'
        save_store.save_bundle(self.ws, st_m, ly_m, rc_m)

        mi.clear_phone_runtime(self.ws)
        dispatch_calls = []
        orig_dispatch = self.svc._dispatch_aux_to_worker
        try:
            def _mock_phone_ok(kind, target, sys_p, usr_c, **kw):
                dispatch_calls.append((kind, usr_c))
                return {'claimed': True, 'text': '{"reply":"嗯，今晚我自己煮点清淡的吃。","mood":"calm"}'}

            self.svc._dispatch_aux_to_worker = _mock_phone_ok
            for bad_msg in (
                '现在把外衣脱掉穿给我看',
                '我现在去装个安装摄像头',
                '关于遗嘱继承人的事我们摊牌吧',
            ):
                self.assertTrue(mi.detect_phone_escalation_intent(bad_msg)['escalate'])
                with self.assertRaises(rr.RoundError, msg=f'phone_message should reject upfront: {bad_msg}'):
                    self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': bad_msg})
                rt_chk = mi.load_phone_runtime(self.ws, save_epoch=epoch)
                self.assertEqual(rt_chk['sent_in_gap'], 0)
                self.assertEqual(rt_chk['pending_sends'], 0)
            self.assertEqual(len(dispatch_calls), 0, 'Upfront phone escalation rejection must not invoke worker')

            ok_res = self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': '今晚回来吃饭吗'})
            self.assertTrue(ok_res['ok'])
            self.assertEqual(ok_res['reply'], '嗯，今晚我自己煮点清淡的吃。')
            self.assertEqual(len(dispatch_calls), 1)
            rt_after = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            self.assertEqual(rt_after['sent_in_gap'], 1)
            self.assertEqual(rt_after['pending_sends'], 0)
        finally:
            self.svc._dispatch_aux_to_worker = orig_dispatch

    def test_micro_beat_antigravity_and_api_dual_channel_config(self):
        # 1) Fresh workspace without config -> fast lane not configured
        v0 = self.svc.agy_config_view()
        self.assertIn('micro_beat', v0)
        self.assertEqual(v0['micro_beat']['provider'], 'follow_settlement')
        self.assertFalse(v0['micro_beat']['channel_ready'])
        pv0 = self.svc.phone_view()
        self.assertFalse(pv0['fast_lane_available'])
        self.assertEqual(pv0['fast_lane_kind'], 'none')

        # 2) Switching settlement to antigravity immediately enables fast lane via follow_settlement
        v1 = self.svc.update_agy_config({
            'settlement': {'protocol': 'antigravity', 'agy_model_id': 'gemini-4-carbon-low'},
        })
        self.assertTrue(v1['micro_beat']['channel_ready'])
        self.assertEqual(v1['micro_beat']['channel_kind'], 'antigravity')
        self.assertEqual(v1['micro_beat']['channel_model_id'], 'gemini-4-carbon-low')
        pv1 = self.svc.phone_view()
        self.assertTrue(pv1['fast_lane_available'])
        self.assertEqual(pv1['fast_lane_kind'], 'antigravity')
        self.assertEqual(pv1['fast_lane_model'], 'gemini-4-carbon-low')

        # 3) Independent Antigravity model works even if settlement is unconfigured external API
        v2 = self.svc.update_agy_config({
            'settlement': {'protocol': 'openai', 'model_id': '', 'clear_api_key': True},
            'micro_beat': {'provider': 'antigravity', 'agy_model_id': 'gemini-4-hydrogen-low'},
        })
        self.assertTrue(v2['micro_beat']['channel_ready'])
        self.assertEqual(v2['micro_beat']['channel_kind'], 'antigravity')
        self.assertEqual(v2['micro_beat']['channel_model_id'], 'gemini-4-hydrogen-low')

        # 4) Independent external HTTP API masks key and reports api channel ready
        v3 = self.svc.update_agy_config({
            'micro_beat': {
                'provider': 'custom_api',
                'protocol': 'openai',
                'base_url': 'https://api.example.com/v1',
                'model_id': 'deepseek-chat',
                'api_key': 'sk-test-secret-998877',
            },
        })
        self.assertTrue(v3['micro_beat']['channel_ready'])
        self.assertEqual(v3['micro_beat']['channel_kind'], 'api')
        self.assertEqual(v3['micro_beat']['channel_model_id'], 'deepseek-chat')
        self.assertTrue(v3['micro_beat']['api_key_configured'])
        self.assertNotIn('sk-test-secret-998877', json.dumps(v3))
        pv3 = self.svc.phone_view()
        self.assertTrue(pv3['fast_lane_available'])
        self.assertEqual(pv3['fast_lane_kind'], 'api')
        self.assertEqual(pv3['fast_lane_model'], 'deepseek-chat')

        # 5) Clearing API key drops channel_ready back to False
        v4 = self.svc.update_agy_config({'micro_beat': {'clear_api_key': True}})
        self.assertFalse(v4['micro_beat']['channel_ready'])
        self.assertFalse(self.svc.phone_view()['fast_lane_available'])

        # 6) Unified model center & phone entry DOM contracts
        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        for dom_id in (
            'connTabBar', 'modelOverviewGrid', 'agyPrimaryFold', 'agySettlementFold',
            'agyMicroBeatFold', 'agyMbProvider', 'agyMbAgyModel', 'agyMbProtocol',
            'agyMbBaseUrl', 'agyMbModelId', 'agyMbApiKey', 'agySaveMbBtn',
            'agyVoiceDirectorFold', 'connStickyFoot', 'agySaveAllModelsBtn',
        ):
            self.assertIn(f'id="{dom_id}"', html, f'Missing unified model center DOM #{dom_id}')
        self.assertIn("['bridge', '模型与连接']", js)
        self.assertIn('phoneOpenModelCfgBtn', js)

    # ---------------- Phone System Overhaul: Boundary & Adversarial Tests ----------------

    def test_phone_narration_false_positive_and_stage2_structured_events(self):
        import story_progression as sp
        epoch = self.svc._save_epoch()
        st, _, _ = save_store.load_bundle(self.ws, self.svc.store._files())
        mi.clear_phone_runtime(self.ws)

        # 1) Real-world narration bug repro: third-party relay mentioning "发来消息" with 沈知韫 present must produce 0 capture
        rt = mi.sync_story_phone_events(self.ws, epoch, [{
            'id': 'seg-chenyi-relay',
            'audit': {},
            'messages': [{
                'kind': 'narration',
                'speaker': '',
                'text': '陈姨匆匆回禀，说外头司机老李刚发来消息报备路况。茶几旁，沈知韫端着白瓷杯，指尖仍静静压在杯沿上，并未抬头。',
            }],
        }], st)
        self.assertEqual(mi.phone_badge_summary(self.ws, epoch, st)['unread'], 0)
        self.assertEqual(rt['threads'].get('沈知韫', []), [])

        # 2) [T:] thought message & heroine-owned device beat must NOT enter protagonist phone
        rt = mi.sync_story_phone_events(self.ws, epoch, [
            {
                'id': 'seg-thought-phone',
                'audit': {'director_roll': {'channel': 'phone_msg'}},
                'messages': [{
                    'kind': 'thought',
                    'speaker': '沈知韫',
                    'text': '口袋里的手机震动，苏婉青发来消息说今晚见。',
                }],
            },
            {
                'id': 'seg-tablet-ping',
                'audit': {'director_roll': {'event_id': 'BEAT-T1-SHEN-TABLET-PING', 'channel': 'phone_msg', 'triggered': True}},
                'messages': [{
                    'kind': 'narration',
                    'speaker': '',
                    'text': '茶几上沈知韫的平板屏幕突然亮起，弹出一条工作消息提示。',
                }],
            },
        ], st)
        self.assertEqual(mi.phone_badge_summary(self.ws, epoch, st)['unread'], 0)

        # 3) Stage 2 structured phone_events: partial sync hides unrevealed evidence; full sync ingests with historical clock & sentence clip
        long_summary = '第一句先交代清楚今晚临时加班的缘由。第二句再提醒你把门窗关好并按时吃晚饭不要等她太晚。' + '补充说明' * 30 + '结尾句。'
        seg_struct = {
            'id': 'seg-struct-phone-1',
            'clock': {'day': 2, 'time': '21:15'},
            'audit': {
                'phone_events': [{
                    'contact': '沈知韫',
                    'kind': 'text',
                    'direction': 'incoming',
                    'summary': long_summary,
                    'evidence': '屏幕上跳出沈知韫发来的微信',
                }],
            },
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '客厅灯影安静。'},
                {'kind': 'narration', 'speaker': '', 'text': '口袋里的手机震了震，屏幕上跳出沈知韫发来的微信。'},
            ],
        }
        # Partial sync with only line 0 revealed -> 0 capture (no spoiler)
        rt_part = mi.sync_story_phone_events(self.ws, epoch, [{
            **seg_struct,
            'messages': seg_struct['messages'][:1],
            '_partial_sync': True,
        }], st)
        self.assertEqual(rt_part['threads'].get('沈知韫', []), [])

        # Full sync -> ingests accurately with historical clock and clean sentence boundary clip
        rt_full = mi.sync_story_phone_events(self.ws, epoch, [seg_struct], st)
        shen_msgs = rt_full['threads'].get('沈知韫', [])
        self.assertEqual(len(shen_msgs), 1)
        self.assertEqual(shen_msgs[0]['clock'], '第2天 21:15')
        self.assertEqual(shen_msgs[0]['kind'], 'text')
        self.assertLessEqual(len(shen_msgs[0]['text']), 141)
        self.assertTrue(shen_msgs[0]['text'].endswith(('。', '…')))

        # 4) mute_flip rejects text-only unread thread & invalid contact; accepts unread call; epoch change clears pending_mute_flip_adr
        with self.assertRaises(rr.RoundError):
            self.svc.phone_disposition({'save_epoch': epoch, 'contact': '沈知韫', 'disposition': 'mute_flip'})
        with self.assertRaises(rr.RoundError):
            self.svc.phone_disposition({'save_epoch': epoch, 'contact': '陈姨', 'disposition': 'read'})

        # Add an incoming call from 徐承邺 -> mute_flip succeeds and writes pending_mute_flip_adr
        mi.sync_story_phone_events(self.ws, epoch, [{
            'id': 'seg-xcy-call-1',
            'audit': {'phone_events': [{
                'contact': '徐承邺', 'kind': 'call', 'direction': 'incoming',
                'summary': '徐承邺打来查岗电话', 'evidence': '徐承邺的来电',
            }]},
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '手机骤然响起徐承邺的来电。'}],
        }], st)
        disp_ok = self.svc.phone_disposition({'save_epoch': epoch, 'contact': '徐承邺', 'disposition': 'mute_flip'})
        self.assertTrue(disp_ok['ok'])
        self.assertTrue(mi.load_phone_runtime(self.ws, save_epoch=epoch).get('pending_mute_flip_adr'))
        # Loading phone runtime under a different save_epoch clears stale pending_mute_flip_adr
        rt_other_ep = mi.load_phone_runtime(self.ws, save_epoch='other-epoch-xyz')
        self.assertFalse(rt_other_ep.get('pending_mute_flip_adr'))

    def test_phone_fast_lane_context_intent_bridge_isolation_and_locks(self):
        import time as _time
        import agy_story_worker as asw
        import scene_cluster as scluster

        # 1) Independent AGY fast-lane lock (decoupled from FUSION_RUNTIME_LOCK_TEXT)
        self.assertNotEqual(asw.MICRO_CWD, asw.FUSION_CWD)
        self.assertNotIn('item fusion', asw.PHONE_REPLY_RUNTIME_LOCK_TEXT.lower())
        self.assertNotEqual(asw.PHONE_REPLY_RUNTIME_LOCK_TEXT, asw.FUSION_RUNTIME_LOCK_TEXT)

        # 2) Context enrichment: 4-tier voice anchor, actor_private_memory, recent_story_lines, XCY co_located_warning
        st, ly, rc = save_store.load_bundle(self.ws)
        p_loc = str(((st.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        off_loc = '市中心顶层公寓' if p_loc != '市中心顶层公寓' else '工作室'
        st['presence']['苏婉青']['location'] = off_loc
        st['vigilance']['位置'] = off_loc
        st['panels']['苏婉青']['好感'] = 30
        st['panels']['苏婉青']['被动'] = 0
        s_low, u_low = mi.build_phone_reply_prompt(
            '苏婉青', off_loc, st['runtime']['clock'], '晚点有空吗？', [],
            root=self.ws, state=st, mem_store=ly, recent_story_lines=['客厅灯光微暗'], xcy_co_located=True,
        )
        p_low = json.loads(u_low)
        self.assertIn('徐承邺', p_low.get('co_located_warning', ''))
        self.assertEqual(p_low.get('recent_story_context'), ['客厅灯光微暗'])

        st['panels']['苏婉青']['好感'] = 90
        st['panels']['苏婉青']['被动'] = 4
        st['panels']['苏婉青']['羞耻'] = 10
        st['panels']['苏婉青']['堕落'] = 85
        s_abyss, u_abyss = mi.build_phone_reply_prompt(
            '苏婉青', off_loc, st['runtime']['clock'], '晚点有空吗？', [],
            root=self.ws, state=st, mem_store=ly, allow_meetup_intent=True, player_location=p_loc,
        )
        self.assertNotEqual(s_low, s_abyss)
        self.assertIn('"kind":"promise|meetup"', s_abyss)
        self.assertIn('不可填 meetup', s_low)

        # 3) Dynamic showdown escalation unlock when secrets/intel held
        self.assertTrue(mi.detect_phone_escalation_intent('今晚我们直接摊牌吧', secrets_unlocked=(), held_intel=())['escalate'])
        self.assertFalse(mi.detect_phone_escalation_intent('今晚我们直接摊牌吧', secrets_unlocked=('SECRET-XNW-PAINTING',), held_intel=())['escalate'])

        # 4) WeChat intent: promise -> memory_store anchor; meetup -> arrivals.pending with guardrails
        epoch = self.svc._save_epoch()
        st['vigilance']['位置'] = '外地'
        st['panels']['苏婉青']['好感'] = 80
        st['panels']['苏婉青']['被动'] = 2
        st['panels']['苏婉青']['反感'] = 0
        save_store.save_bundle(self.ws, st, ly, rc)
        mi.clear_phone_runtime(self.ws)

        orig_dispatch = self.svc._dispatch_aux_to_worker
        try:
            # First message: meetup intent succeeds & writes arrivals.pending + promise anchor
            self.svc._dispatch_aux_to_worker = lambda *a, **kw: {
                'claimed': True,
                'text': json.dumps({
                    'reply': '嗯，我换身衣服就过去主宅找你，大概半小时到。',
                    'mood': 'warm',
                    'intent': {'kind': 'meetup', 'eta_min': 30, 'summary': '苏婉青答应半小时后赶来主宅见徐志北'},
                }, ensure_ascii=False),
            }
            r1 = self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': '今晚方便过来主宅一趟吗？'})
            self.assertTrue(r1['ok'])
            self.assertEqual((r1.get('intent') or {}).get('kind'), 'meetup')
            st_after1, ly_after1, _ = save_store.load_bundle(self.ws)
            pend_arr = (st_after1.get('arrivals') or {}).get('pending') or []
            self.assertTrue(any(x.get('who') == '苏婉青' and x.get('source') == 'phone_meetup' for x in pend_arr))

            # Second message in same gap: meetup is rejected by same-gap guardrail, promise still writes memory_store anchor
            self.svc._dispatch_aux_to_worker = lambda *a, **kw: {
                'claimed': True,
                'text': json.dumps({
                    'reply': '放心，明早把那盒乌龙茶给你捎去。',
                    'mood': 'warm',
                    'intent': {'kind': 'promise', 'summary': '苏婉青约定明早把乌龙茶捎给徐志北'},
                }, ensure_ascii=False),
            }
            r2 = self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': '记得顺便带那盒茶。'})
            self.assertTrue(r2['ok'])
            self.assertEqual((r2.get('intent') or {}).get('kind'), 'promise')
            _, ly_after2, _ = save_store.load_bundle(self.ws)
            anchors2 = (ly_after2.get('memory_store') or ly_after2).get('anchors') or []
            self.assertTrue(any('乌龙茶' in str(a.get('text') or a.get('fact') or '') and '苏婉青' in (a.get('known_by') or []) for a in anchors2))

            # 5) phone_bridge dual-scope isolation & single_prefix_v2 parity
            raw_bridge = mi.peek_phone_bridge_raw(self.ws, epoch)
            self.assertTrue(raw_bridge)
            st_iso, _, _ = save_store.load_bundle(self.ws)
            st_iso['location'] = '徐家主宅'
            st_iso['cast'] = ['沈知韫']
            for pmode in ('dual_stream_v2', 'single_prefix_v2'):
                delta_other = json.loads(sc.build_user_delta(
                    self.ws, st_iso, {'text': '', 'entries': []}, [], [], '喝茶', {'option_id': 'A'}, None, None, {}, {'clock': {'day': 1, 'time': '20:00'}}, '',
                    mode=pmode, phone_bridge=raw_bridge,
                ))
                pb_other = delta_other.get('phone_bridge') or {}
                self.assertFalse(pb_other.get('shared_with_counterpart'), f'{pmode}: bystander must not receive counterpart phone_bridge')
                self.assertTrue(pb_other.get('private_host_only'), f'{pmode}: host private phone_bridge missing')

            st_iso['cast'] = ['苏婉青']
            st_iso.setdefault('intimate', {})['present_actors'] = ['苏婉青']
            st_iso['intimate']['room_confirmed'] = True
            delta_self = json.loads(sc.build_user_delta(
                self.ws, st_iso, {'text': '', 'entries': []}, [], [], '等她进门', {'option_id': 'A'}, None, None, {}, {'clock': {'day': 1, 'time': '20:00'}}, '',
                mode='dual_stream_v2', phone_bridge=raw_bridge,
            ))
            self.assertTrue((delta_self.get('phone_bridge') or {}).get('shared_with_counterpart'))

            # 6) cluster_pop restores bridge & sent_in_gap (cannot farm send quota)
            rt_pre_pop = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            self.assertEqual(rt_pre_pop['sent_in_gap'], 2)
            rev_pop = rr._revision(self.svc.store._files())
            scluster.append_beat(
                self.ws, save_epoch=epoch, base_revision=rev_pop, location=p_loc, cast=[],
                last_committed_sequence=1, request_id='pop-bridge-b1', player_input='继续等',
                selection={'option_id': 'A'}, provisional_cost=3, provisional_vigor=0,
                foreground_text='[N] 客厅钟声轻响。',
                messages=[{'kind': 'narration', 'speaker': '', 'text': '客厅钟声轻响。'}],
                decision={'prompt': '？', 'options': [{'id': 'A', 'label': '等'}, {'id': 'B', 'label': '走'}, {'id': 'C', 'label': '看'}]},
                consumed_phone_meta={
                    'bridge': list(rt_pre_pop.get('pending_bridge') or []),
                    'sent_in_gap': int(rt_pre_pop.get('sent_in_gap') or 0),
                    'gap_anchor_id': str(rt_pre_pop.get('gap_anchor_id') or ''),
                },
            )
            mi.consume_phone_bridge(self.ws, epoch, new_anchor_id='pop-bridge-b1')
            self.assertEqual(mi.load_phone_runtime(self.ws, save_epoch=epoch)['sent_in_gap'], 0)
            pop_res = self.svc.undo_last_turn({'save_epoch': epoch, 'confirm': 'undo_last_turn', 'request_id': 'undo-pop-1'})
            self.assertEqual(pop_res['mode'], 'cluster_pop')
            rt_restored = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            self.assertEqual(rt_restored['sent_in_gap'], 2)
            self.assertTrue(rt_restored['pending_bridge'])

            # 7) pending_send_locks 60s TTL recovery & writeback co_present race guard
            rt_lk = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            rt_lk['sent_in_gap'] = 0
            rt_lk['pending_send_locks'] = [{'id': 'stale-1', 'ts': _time.time() - 120}, {'id': 'stale-2', 'ts': _time.time() - 120}]
            rt_lk['pending_sends'] = 2
            mi.save_phone_runtime(self.ws, rt_lk)
            rt_pruned = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            self.assertEqual(rt_pruned['pending_sends'], 0)
            self.assertEqual(rt_pruned['pending_send_locks'], [])

            # Simulate heroine arriving at player's location mid-flight -> writeback rejects with ConflictError without charging quota
            def _mock_arrive_midflight(*a, **kw):
                st_m, ly_m, rc_m = save_store.load_bundle(self.ws)
                st_m['presence']['苏婉青']['location'] = p_loc
                save_store.save_bundle(self.ws, st_m, ly_m, rc_m)
                return {'claimed': True, 'text': '{"reply":"我已经到门口了。","mood":"calm"}'}

            self.svc._dispatch_aux_to_worker = _mock_arrive_midflight
            with self.assertRaises(rr.ConflictError):
                self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': '你到哪了？'})
            rt_race = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            self.assertEqual(rt_race['sent_in_gap'], 0)
            self.assertEqual(rt_race['pending_sends'], 0)
        finally:
            self.svc._dispatch_aux_to_worker = orig_dispatch

    def test_phone_playback_compact_and_cluster_badge_sync(self):
        import scene_cluster as scluster

        ir.save_story_prefs(self.ws, {'settlement_cadence': 'per_turn'})
        st0, _, _ = save_store.load_bundle(self.ws)
        cur_loc = str(((st0.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg0 = ir.segment(self.ws, files)

        self.svc.create({
            'request_id': 'pb-badge-turn',
            'base_revision': rev,
            'action': '静静听雨',
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg0['id'], 'option_id': 'CUSTOM'},
        })
        clm = self.svc.claim({})
        lease = clm['task']['lease']
        mat = self.svc.material('pb-badge-turn', {
            'lease': lease, 'chat_id': 'c-pb', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        dlv = dict(mat['delivery'])
        dlv['user_message_timestamp'] = 1000
        out = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        fg = (
            '[N] 窗外细雨绵绵。\n'
            '[N] 茶香缓缓散开。\n'
            '[N] 口袋里的手机突然震动，屏幕上跳出徐承邺的查岗来电。\n'
            '---DECISION---\nPROMPT: 怎么处理？\nA: 接听\nB: 静音\nC: 挂断'
        )
        self.svc.result('pb-badge-turn', {
            'lease': lease,
            'text': self._build_dual_json(fg, category='A', location=cur_loc, npc=None),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-pb', 'participant_id': 'agy_stage1',
                'outcome': out, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': out, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': dlv,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 10, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        seg_new = ir.segment(self.ws, self.svc.store._files())
        # Revealed line 1 (before phone call at line 3): compact playback returns phone_badge unread=0
        r_p1 = self.svc.playback_progress({
            'save_epoch': epoch, 'segment_id': seg_new['id'], 'revealed': 1, 'completed': False, 'compact': True,
        })
        self.assertEqual((r_p1.get('phone_badge') or {}).get('unread'), 0)

        # Revealed line 2 -> line 3 (revealed=3, completed=False) -> completed=True: compact playback lights up phone_badge!
        r_p2 = self.svc.playback_progress({
            'save_epoch': epoch, 'segment_id': seg_new['id'], 'revealed': 2, 'completed': False, 'compact': True,
        })
        self.assertEqual((r_p2.get('phone_badge') or {}).get('unread'), 0)
        r_p3_rev = self.svc.playback_progress({
            'save_epoch': epoch, 'segment_id': seg_new['id'], 'revealed': 3, 'completed': False, 'compact': True,
        })
        self.assertEqual((r_p3_rev.get('phone_badge') or {}).get('unread'), 1)
        self.assertTrue((r_p3_rev.get('phone_badge') or {}).get('has_incoming_call'))
        r_p3 = self.svc.playback_progress({
            'save_epoch': epoch, 'segment_id': seg_new['id'], 'revealed': 3, 'completed': True, 'compact': True,
        })
        self.assertEqual((r_p3.get('phone_badge') or {}).get('unread'), 1)
        self.assertTrue((r_p3.get('phone_badge') or {}).get('has_incoming_call'))

        # Unsealed cluster beat with incoming text -> synced when beat revealed reaches line 2
        mi.clear_phone_runtime(self.ws)
        rev_cl = rr._revision(self.svc.store._files())
        _, b_cl = scluster.append_beat(
            self.ws, save_epoch=epoch, base_revision=rev_cl, location=cur_loc, cast=[],
            last_committed_sequence=int(seg_new.get('sequence') or 1),
            request_id='cl-badge-b1', player_input='放下茶杯', selection={'option_id': 'A'},
            provisional_cost=3, provisional_vigor=0,
            foreground_text='[N] 客厅一静。\n[N] 口袋里的手机亮起，苏婉青发来一条微信询问晚餐。',
            messages=[
                {'kind': 'narration', 'speaker': '', 'text': '客厅一静。'},
                {'kind': 'narration', 'speaker': '', 'text': '口袋里的手机亮起，苏婉青发来一条微信询问晚餐。'},
            ],
            decision={'prompt': '？', 'options': [{'id': 'A', 'label': '看'}, {'id': 'B', 'label': '等'}, {'id': 'C', 'label': '走'}]},
        )
        # Before revealing line 2 (beat starts at revealed=1) -> 苏婉青 thread must NOT leak unrevealed line 2!
        pv_before_b2 = self.svc.phone_view()
        su_th_before = next(t for t in pv_before_b2['threads'] if t['contact'] == '苏婉青')
        self.assertEqual(su_th_before['messages'], [])
        # Advance cluster beat playback to 2 (revealed=2, completed=False) -> compact playback_progress syncs 苏婉青 message & updates phone_badge!
        r_cl = self.svc.playback_progress({
            'save_epoch': epoch, 'segment_id': b_cl['id'], 'revealed': 2, 'completed': False, 'compact': True,
        })
        self.assertGreaterEqual((r_cl.get('phone_badge') or {}).get('unread', 0), 1)
        su_th_after = next(t for t in self.svc.phone_view()['threads'] if t['contact'] == '苏婉青')
        self.assertEqual(len(su_th_after['messages']), 1)

    def test_dark_mirror_alerts_seepage_seizure_clues_and_confront_guard(self):
        import injection_core as ic
        import story_progression as sp

        st, ly, rc = save_store.load_bundle(self.ws)
        st['presence']['徐志北']['location'] = '市中心顶层公寓'
        st['presence']['沈知韫']['location'] = '徐家主宅'
        st['presence']['苏婉青']['location'] = '工作室'
        st['presence']['徐念薇']['location'] = '大学'
        st['vigilance']['位置'] = '徐家主宅'
        st['vigilance']['目标']['徐志北']['警惕'] = 10
        st['items']['deployed'] = [{
            'id': 'cam-manor-1',
            'name': '微型针孔摄像头',
            'status': '已部署',
            'system_effect': 'deploy_device:camera',
            'location': '徐家主宅',
            'sub_location': '客厅',
            'spot': '吊灯暗格',
            'remaining_turns': 4,
            'detected_risk': 82,
            'signal_live': True,
        }]
        save_store.save_bundle(self.ws, st, ly, rc)

        # 1) Unified resolve_device_remote_cast SSOT matches phone_view cameras & mainline _operation_detail
        dev = st['items']['deployed'][0]
        ssot_cast = save_store.resolve_device_remote_cast(st, st['presence'], '市中心顶层公寓', dev)
        self.assertIn('沈知韫', ssot_cast)
        self.assertIn('徐承邺', ssot_cast)
        pv_ssot = self.svc.phone_view()
        self.assertEqual(pv_ssot['cameras'][0]['remote_cast'], ssot_cast)
        op_det = ir._describe_operation_context(
            {'code': 'inspect_deployed', 'item_id': 'cam-manor-1'},
            {'location': '市中心顶层公寓'}, st, '',
        )
        self.assertIn('徐承邺', op_det['instruction'])
        self.assertIn('沈知韫', op_det['instruction'])

        # 2) 0-stamina offline_alert + >=80% cross-building vigilance seepage
        adv1 = ic.advance_intimate_state(
            st, [], location='市中心顶层公寓', active_cast=[], building_cast=[],
            clock_str='第1天 19:30', player_input='在公寓喝水', prose_text='在公寓喝水',
        )
        dep_after1 = st['items']['deployed'][0]
        self.assertIn((dep_after1.get('offline_alert') or {}).get('level'), ('hot', 'info'))
        vig_before = int(st['vigilance']['目标']['徐志北']['警惕'])
        ic.reconcile_post_intimate_vigilance(
            st, adv1, [], location='市中心顶层公寓', privacy='open_public', present_actors=[],
        )
        vig_after = int(st['vigilance']['目标']['徐志北']['警惕'])
        self.assertGreater(vig_after, vig_before, '>=80% risk device must seep vigilance across buildings')

        # 3) >=100% exposure seizure -> deployed -> history (survives normalize_state!), signal_live=False, device_channel==''
        st['items']['deployed'][0]['detected_risk'] = 98
        adv2 = ic.advance_intimate_state(
            st, [], location='市中心顶层公寓', active_cast=[], building_cast=[],
            clock_str='第1天 20:00', player_input='在公寓休息', prose_text='在公寓休息',
        )
        self.assertTrue(adv2.get('seized_devices'), '100% exposure must seize device')
        self.assertEqual(len(st['items']['deployed']), 0)
        st_norm_sz = save_store.normalize_state(st)
        seized_cam = next((d for d in (st_norm_sz['items'].get('history') or []) if d.get('id') == 'cam-manor-1'), None)
        self.assertIsNotNone(seized_cam)
        self.assertFalse(seized_cam.get('signal_live', True))
        self.assertEqual(seized_cam.get('status'), '已没收')
        self.assertEqual(save_store.device_channel(seized_cam), '')

        # 4) Audio vs video spycam_confront differentiation & tightened SHAME_20 confront regex
        st_aud = copy.deepcopy(st)
        st_aud['presence']['徐志北']['location'] = '徐家主宅'
        st_aud['presence']['沈知韫']['location'] = '徐家主宅'
        st_aud['mechanics']['spycam_evidence'] = {'沈知韫': {'day': 1, 'round': 1, 'location': '徐家主宅', 'spot': '书桌底', 'channel': 'audio'}}
        prof_aud = ir._compute_tension_from_bundle(ic, st_aud, '沈知韫', cur_day=1, privacy='locked_private')
        plan_aud = ic.relation_options(
            '沈知韫', prof_aud, affection=50, shame=80, depravity=10, passive=0, energy=80,
            privacy='locked_private', room=['沈知韫'], mind=st_aud['npc_mind']['沈知韫'],
            mechanics=st_aud['mechanics'], intimate=st_aud['intimate'], location='徐家主宅',
        )
        opts_aud = plan_aud.get('options') or []
        confront_opt = next((o for o in opts_aud if o.get('id') == 'spycam_confront'), None)
        self.assertIsNotNone(confront_opt)
        self.assertIn('音频', confront_opt['snippet'])
        self.assertNotIn('画面', confront_opt['snippet'])

        # Casual mention of "视频/画面" must NOT trigger spycam confront regex
        spy_re = re.compile(r'(?:(?:掏出|拿出|亮出|翻出|播放|点开|调出|给她看|逼她看|放到她面前|举到她眼前).{0,16}(?:手机|屏幕|视频|画面|录像|录音|照片|留证|暗镜|针孔)|(?:暗镜|针孔|偷拍|偷录|私密录像|私密录音|把柄|留证).{0,12}(?:给.{0,4}看|放给|亮|出示|质问|威胁|摊牌))')
        self.assertIsNone(spy_re.search('我随口聊起昨晚看的一段风景视频和画面。'))
        self.assertIsNotNone(spy_re.search('我掏出手机点开针孔拍下的私密画面，举到她眼前。'))

        # 5) End-to-end Stage 2 spycam_clues unlock INTEL-001 & WAL seized_notices on fresh phone_store
        ir.save_story_prefs(self.ws, {'settlement_cadence': 'per_turn'})
        st_e2e, ly_e2e, rc_e2e = save_store.load_bundle(self.ws)
        st_e2e['presence']['徐志北']['location'] = '市中心顶层公寓'
        st_e2e['presence']['沈知韫']['location'] = '徐家主宅'
        st_e2e['vigilance']['位置'] = '外地'
        st_e2e['items']['deployed'] = [{
            'id': 'ITEM-901',
            'name': '微型针孔摄像头',
            'status': '已部署',
            'system_effect': 'deploy_device:camera',
            'location': '徐家主宅',
            'spot': '书房文件柜顶',
            'remaining_turns': 5,
            'detected_risk': 20,
            'signal_live': True,
        }, {
            'id': 'ITEM-902',
            'name': '隐蔽录音器',
            'status': '已部署',
            'system_effect': 'deploy_device:audio',
            'location': '徐家主宅',
            'spot': '书桌底',
            'remaining_turns': 3,
            'detected_risk': 98,
            'signal_live': True,
        }]
        save_store.save_bundle(self.ws, st_e2e, ly_e2e, rc_e2e)
        mi.clear_phone_runtime(self.ws)  # ensure phone_store.json does not exist beforehand!

        epoch_e = self.svc._save_epoch()
        files_e = self.svc.store._files()
        rev_e = rr._revision(files_e)
        seg_e = ir.segment(self.ws, files_e)
        self.svc.create({
            'request_id': 'spycam-clue-seize-turn',
            'base_revision': rev_e,
            'action': '远程查看公司暗镜',
            'entry_mode': ir.MODE,
            'save_epoch': epoch_e,
            'selection': {'segment_id': seg_e['id'], 'option_id': 'CUSTOM'},
            'operation': {'code': 'inspect_deployed', 'item_id': 'ITEM-901'},
        })
        clm_e = self.svc.claim({})
        lease_e = clm_e['task']['lease']
        mat_e = self.svc.material('spycam-clue-seize-turn', {
            'lease': lease_e, 'chat_id': 'c-sc', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        # Dynamic Stage 2 spycam_clues_rule must be injected on inspect_deployed
        self.assertIn('spycam_clues_rule', (mat_e.get('settlement_spec') or {}).get('user_context') or {})
        dlv_e = dict(mat_e['delivery'])
        dlv_e['user_message_timestamp'] = 1000
        out_e = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        dual_e = json.loads(self._build_dual_json(
            '[N] 画面里，沈知韫独自将一份离岸资金账目放进碎纸机旁，神色凝重。\n---DECISION---\nPROMPT: 下一步？\nA: 退出画面\nB: 继续观察\nC: 记下编号',
            category='A', location='市中心顶层公寓', npc=None,
        ))
        dual_e['settlement']['operation'] = {'code': 'inspect_deployed', 'item_id': 'ITEM-901'}
        dual_e['settlement']['resolution']['scene_state'] = {
            'spycam_clues': [
                {
                    'kind': 'intel', 'intel_id': 'INTEL-001', 'target': '沈知韫',
                    'summary': '拍到沈知韫核对离岸资金账目准备销毁', 'evidence': '离岸资金账目放进碎纸机旁',
                },
                {
                    # Fabricated clue for absent heroine must be dropped!
                    'kind': 'intel', 'intel_id': 'INTEL-002', 'target': '苏婉青',
                    'summary': '伪造线索', 'evidence': '离岸资金账目放进碎纸机旁',
                },
            ],
        }
        res_e = self.svc.result('spycam-clue-seize-turn', {
            'lease': lease_e,
            'text': json.dumps(dual_e, ensure_ascii=False),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-sc', 'participant_id': 'agy_stage1',
                'outcome': out_e, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': out_e, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': dlv_e,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 10, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        self.assertEqual(res_e['task']['status'], 'committed')
        st_post, ly_post, _ = save_store.load_bundle(self.ws)
        # Valid INTEL-001 clue persisted & unlocked host_opportunities['intel']; fabricated 苏婉青 clue dropped!
        clues_post = (st_post.get('mechanics') or {}).get('spycam_clues') or []
        self.assertEqual(len(clues_post), 1)
        self.assertEqual(clues_post[0]['intel_id'], 'INTEL-001')
        self.assertIn('INTEL-001', ((st_post.get('mechanics') or {}).get('host_opportunities') or {}).get('intel') or {})
        self.assertNotIn('INTEL-002', ((st_post.get('mechanics') or {}).get('host_opportunities') or {}).get('intel') or {})
        # WAL seized_notices survived on fresh phone_store & can be dismissed cleanly
        pv_seized = self.svc.phone_view()
        self.assertGreaterEqual(len(pv_seized.get('seized_notices') or []), 1)
        self.assertGreaterEqual(pv_seized['badge'].get('seized_count', 0), 1)
        self.svc.phone_disposition({'save_epoch': epoch_e, 'contact': '沈知韫', 'disposition': 'dismiss_seized'})
        self.assertEqual(self.svc.phone_view()['badge'].get('seized_count', 0), 0)

    def test_schedule_radar_lightweight_fog_redaction_and_move_locks(self):
        import story_progression as sp

        st, ly, rc = save_store.load_bundle(self.ws)
        st['runtime']['clock'] = {'day': 2, 'time': '14:00'}  # 周二下午
        st['panels']['系统宿主']['人脉'] = 10
        st['presence']['徐志北']['location'] = '徐家主宅'
        st['vigilance']['位置'] = '外地'
        for h in save_store.HEROINES:
            st['panels'][h]['好感'] = 20
            st['panels'][h]['被动'] = 0
        st['presence']['沈知韫']['location'] = '公司'
        st['presence']['苏婉青']['location'] = '市中心顶层公寓'
        st['presence']['徐念薇']['location'] = '大学'
        st['items']['deployed'] = []
        save_store.save_bundle(self.ws, st, ly, rc)

        # 1) All 3 in fog -> slots[1..3] redacted to None, next_shift leaks no dest/time, 0 opportunity_windows
        r0 = ir.build_schedule_radar(st, st['presence'], st['runtime']['clock'], '周二', '徐家主宅')
        self.assertEqual(r0['opportunity_windows'], [])
        for hrow in r0['heroines']:
            self.assertEqual(hrow['clarity'], 'fog')
            if hrow['next_shift'] is not None:
                self.assertIsNone(hrow['next_shift']['destination'])
                self.assertIsNone(hrow['next_shift']['time'])
                self.assertIsNone(hrow['next_shift']['in_min'])
            self.assertIsNotNone(hrow['slots'][0]['location'])
            for future_sl in hrow['slots'][1:]:
                self.assertIsNone(future_sl['location'])

        # 2) 4-way fog clearing: affection >= 65 (沈知韫), passive >= 1 (苏婉青), live camera (徐念薇)
        st['panels']['沈知韫']['好感'] = 68
        st['panels']['苏婉青']['被动'] = 1
        st['items']['deployed'] = [{
            'id': 'cam-xnw-1', 'name': '微型针孔摄像头', 'status': '已部署',
            'system_effect': 'deploy_device:camera', 'location': '大学', 'spot': '画架旁',
            'remaining_turns': 4, 'signal_live': True,
        }]
        r1 = ir.build_schedule_radar(st, st['presence'], st['runtime']['clock'], '周二', '徐家主宅')
        by_name = {h['name']: h for h in r1['heroines']}
        self.assertEqual(by_name['沈知韫']['clarity'], 'clear')
        self.assertEqual(by_name['苏婉青']['clarity'], 'clear')
        self.assertEqual(by_name['徐念薇']['clarity'], 'clear')
        for hrow in r1['heroines']:
            for future_sl in hrow['slots'][1:]:
                self.assertIsNotNone(future_sl['location'])

        # Seized device (signal_live=False) does NOT clear fog
        st['items']['deployed'][0]['signal_live'] = False
        r_seized = ir.build_schedule_radar(st, st['presence'], st['runtime']['clock'], '周二', '徐家主宅')
        self.assertEqual({h['name']: h for h in r_seized['heroines']}['徐念薇']['clarity'], 'fog')

        # 3) opportunity_windows: kind='solo', time_label/slot_label, excludes Xu Chengye co-located slots
        st['vigilance']['位置'] = '市中心顶层公寓'
        r2 = ir.build_schedule_radar(st, st['presence'], st['runtime']['clock'], '周二', '徐家主宅')
        for ow in r2['opportunity_windows']:
            self.assertEqual(ow['kind'], 'solo')
            self.assertTrue(ow.get('time_label'))
            self.assertTrue(ow.get('slot_label'))
            self.assertNotEqual(ow['location'], '市中心顶层公寓', 'Must not recommend solo window where Xu Chengye is present')

        # 4) arrivals.move_locks protects npc_moves from same-turn reconcile_offstage_presence overwrite
        st['presence']['沈知韫'] = {'location': '工作室', 'reason': '临时外出处理画廊事务'}
        st['arrivals']['move_locks'] = {
            '沈知韫': {'location': '工作室', 'until_min': sp.minute({'day': 2, 'time': '16:00'}), 'reason': '临时外出处理画廊事务'},
        }
        save_store.save_bundle(self.ws, st, ly, rc)
        eng_lk = rr._engine(self.ws, self.ws)
        mem_lk_path = self.ws / rr.FILES[0]
        sp.reconcile_offstage_presence(
            eng_lk, mem_lk_path, {'day': 2, 'time': '14:30'}, '周二', '徐家主宅',
            arrivals=st['arrivals'],
        )
        pres_after_lk = eng_lk.parse_presence_from_memory(mem_lk_path.read_text(encoding='utf-8'))
        self.assertEqual(pres_after_lk['沈知韫']['location'], '工作室', 'Active move_lock must prevent schedule overwrite')

    def test_phone_overhaul_frontend_contracts(self):
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')

        for marker in (
            'PHONE_MOOD_LABELS',
            'lst.scrollTop = lst.scrollHeight',
            "disposition: 'dismiss_seized'",
            "code: 'retrieve_item'",
            "isFogSlot ? '？'",
            'pending_arrivals',
            'fresh.phone_badge',
            'hot_camera_alerts',
            "if (optionId === 'CUSTOM' && !op)",
            'preserveScroll',
            'ev.keyCode !== 229',
            '✓ 已核验入库',
            "pa.source === 'vigilance_roll'",
        ):
            self.assertIn(marker, js, f'Missing phone overhaul JS contract: {marker}')
        self.assertIn('font-size: 16px;', css)
        self.assertIn('.phone-cam-alert.is-hot', css)
        self.assertIn('.phone-opp-row > button', css)
        self.assertLess(len(css.splitlines()), 7500)
        self.assertLessEqual(css.count('!important'), 20)

    def test_phone_adversarial_audit_hardening(self):
        """Regression locks for all 12 independent adversarial audit findings (P0-1/2, P1-1..6, P2-1..4)."""
        import time as _time
        import scene_cluster as scluster
        import story_progression as sp

        epoch = self.svc._save_epoch()
        st, ly, rc = save_store.load_bundle(self.ws)
        p_loc = str(((st.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        off_loc = '市中心顶层公寓' if p_loc != '市中心顶层公寓' else '工作室'
        st['presence']['苏婉青']['location'] = off_loc
        st['vigilance']['位置'] = '外地'
        st['panels']['苏婉青'].update({'好感': 80, '被动': 2, '羞耻': 35})
        st['npc_mind']['苏婉青']['resentment'] = 0
        save_store.save_bundle(self.ws, st, ly, rc)
        mi.clear_phone_runtime(self.ws)

        # 1) P0-1: Lock 2 skips intent save_state write when an ACTIVE mainline job starts mid-flight,
        #    AND skips meetup if player moved mid-flight, AND rejects expired lock when quota is already full
        orig_dispatch = self.svc._dispatch_aux_to_worker
        try:
            def _mock_active_midflight(*a, **kw):
                with self.svc.store._locked():
                    st_j = self.svc._read()
                    st_j['jobs']['midflight-main'] = {'request_id': 'midflight-main', 'status': 'generating', 'lease_until': _time.time() + 60}
                    self.svc._write(st_j)
                return {
                    'claimed': True,
                    'text': json.dumps({
                        'reply': '好，我收拾一下就赶过去。',
                        'mood': 'warm',
                        'intent': {'kind': 'meetup', 'eta_min': 25, 'summary': '苏婉青赶来'},
                    }, ensure_ascii=False),
                }

            self.svc._dispatch_aux_to_worker = _mock_active_midflight
            r_mid = self.svc.phone_message({'save_epoch': epoch, 'contact': '苏婉青', 'text': '能过来一趟吗？'})
            self.assertTrue(r_mid['ok'])
            self.assertNotIn('intent', r_mid, 'Must NOT mutate save_state/arrivals while a mainline task is ACTIVE')
            st_chk, _, _ = save_store.load_bundle(self.ws)
            self.assertFalse(any(p.get('source') == 'phone_meetup' for p in (st_chk.get('arrivals') or {}).get('pending') or []))
            with self.svc.store._locked():
                st_j = self.svc._read()
                st_j['jobs'].pop('midflight-main', None)
                self.svc._write(st_j)

            # Expired lock_id when sent_in_gap >= 2 must raise ValueError (no quota overflow to 3)
            rt_ov = mi.load_phone_runtime(self.ws, save_epoch=epoch)
            rt_ov['sent_in_gap'] = mi.MAX_PHONE_MESSAGES_PER_GAP
            rt_ov['pending_send_locks'] = []
            rt_ov['pending_sends'] = 0
            mi.save_phone_runtime(self.ws, rt_ov)
            with self.assertRaises(ValueError):
                mi.record_phone_exchange(
                    self.ws, epoch, contact='苏婉青', player_text='迟到请求', reply_text='嗯',
                    clock_label='第1天 12:00', anchor_id=rt_ov.get('gap_anchor_id') or '',
                    current_anchor_id=rt_ov.get('gap_anchor_id') or '', lock_id='expired-lock-xyz',
                )
        finally:
            self.svc._dispatch_aux_to_worker = orig_dispatch

        # 2) P0-2: consume_phone_bridge is idempotent on same new_anchor_id
        mi.clear_phone_runtime(self.ws)
        mi.consume_phone_bridge(self.ws, epoch, new_anchor_id='anchor-idem-1')
        rt_i = mi.load_phone_runtime(self.ws, save_epoch=epoch)
        rt_i['pending_bridge'].append({'contact': '苏婉青', 'kind': 'chat', 'text': '【手机微信】新消息'})
        rt_i['sent_in_gap'] = 1
        mi.save_phone_runtime(self.ws, rt_i)
        mi.consume_phone_bridge(self.ws, epoch, new_anchor_id='anchor-idem-1')
        rt_i2 = mi.load_phone_runtime(self.ws, save_epoch=epoch)
        self.assertEqual(rt_i2['sent_in_gap'], 1, 'Duplicate consume_phone_bridge on same anchor must NOT wipe new gap writes')
        self.assertEqual(len(rt_i2['pending_bridge']), 1)

        # 3) P1-3: cluster_pop purges ghost beat messages & restores meetup_gap_anchor_id;
        #    cluster_seal replaces fallback story-{beat_id} in place & preserves read state
        mi.clear_phone_runtime(self.ws)
        rev_c = rr._revision(self.svc.store._files())
        _, beat_p = scluster.append_beat(
            self.ws, save_epoch=epoch, base_revision=rev_c, location=p_loc, cast=[],
            last_committed_sequence=1, request_id='req-ghost-pop', player_input='看看手机',
            selection={'option_id': 'A'}, provisional_cost=3, provisional_vigor=0,
            foreground_text='[N] 口袋里的手机震动，徐承邺打来查岗来电。',
            messages=[{'kind': 'narration', 'speaker': '', 'text': '口袋里的手机震动，徐承邺打来查岗来电。'}],
            decision={'prompt': '？', 'options': [{'id': 'A', 'label': 'a'}, {'id': 'B', 'label': 'b'}, {'id': 'C', 'label': 'c'}]},
            consumed_phone_meta={'bridge': [], 'sent_in_gap': 1, 'gap_anchor_id': 'old-anc', 'meetup_gap_anchor_id': 'old-anc'},
        )
        mi.sync_story_phone_events(self.ws, epoch, [{'id': beat_p['id'], 'messages': beat_p['messages'], 'audit': {}}], st)
        self.assertEqual(len(mi.load_phone_runtime(self.ws, save_epoch=epoch)['threads'].get('徐承邺', [])), 1)
        self.svc.undo_last_turn({'save_epoch': epoch, 'confirm': 'undo_last_turn', 'request_id': 'undo-ghost-1'})
        rt_after_pop = mi.load_phone_runtime(self.ws, save_epoch=epoch)
        self.assertEqual(rt_after_pop['threads'].get('徐承邺', []), [], 'cluster_pop must purge popped beat inbox messages')
        self.assertEqual(rt_after_pop['meetup_gap_anchor_id'], 'old-anc', 'cluster_pop must restore meetup_gap_anchor_id')

        # Cluster seal replaces fallback story-{beat_id} without duplicating & inherits disposition
        mi.sync_story_phone_events(self.ws, epoch, [{'id': 'beat-seal-1', 'messages': beat_p['messages'], 'audit': {}}], st)
        mi.record_phone_disposition(self.ws, epoch, contact='徐承邺', disposition='mark_read')
        mi.sync_story_phone_events(self.ws, epoch, [{
            'id': 'seal-req-1',
            'messages': beat_p['messages'],
            'audit': {
                'cluster_batch': {'beat_ids': ['beat-seal-1']},
                'phone_events': [{
                    'contact': '徐承邺', 'kind': 'call', 'direction': 'incoming',
                    'summary': '徐承邺打来查岗电话确认行程', 'evidence': '徐承邺打来查岗来电',
                }],
            },
        }], st)
        xcy_th = mi.load_phone_runtime(self.ws, save_epoch=epoch)['threads'].get('徐承邺', [])
        self.assertEqual(len(xcy_th), 1, 'cluster_seal structured sync must replace fallback beat entry without duplicate')
        self.assertEqual(xcy_th[0]['id'], 'story-seal-req-1')
        self.assertFalse(xcy_th[0]['unread'], 'replaced entry must inherit already-read state')

        # 4) P1-4: Tightened fallback regex blocks other-owner phone screen & monitor/PC screen false positives
        mi.clear_phone_runtime(self.ws)
        mi.sync_story_phone_events(self.ws, epoch, [
            {
                'id': 'seg-other-screen-1', 'audit': {},
                'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫的手机屏幕亮了一瞬，徐承邺的名字一闪而过。'}],
            },
            {
                'id': 'seg-cam-screen-2', 'audit': {},
                'messages': [{'kind': 'narration', 'speaker': '', 'text': '暗镜监控屏幕一亮，画面里苏婉青正坐在沙发上。'}],
            },
        ], st)
        self.assertEqual(mi.phone_badge_summary(self.ws, epoch, st)['unread'], 0)

        # 5) P1-5: Stripped-audit recent segment falls back to settlement.phone_events & single_prefix_v2 injects dynamic rules
        mi.clear_phone_runtime(self.ws)
        mi.sync_story_phone_events(self.ws, epoch, [{
            'id': 'seg-recent-no-audit',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '手机轻震，沈知韫发来简短交代。'}],
            'settlement': {
                'clock': {'day': 3, 'time': '09:40'},
                'phone_events': [{
                    'contact': '沈知韫', 'kind': 'text', 'direction': 'incoming',
                    'summary': '沈知韫提醒上午十点到集团报到', 'evidence': '沈知韫发来简短交代',
                }],
            },
        }], st)
        shen_recent = mi.load_phone_runtime(self.ws, save_epoch=epoch)['threads'].get('沈知韫', [])
        self.assertEqual(len(shen_recent), 1)
        self.assertEqual(shen_recent[0]['clock'], '第3天 09:40')

        delta_s1 = json.loads(sc.build_user_delta(
            self.ws, {**st, 'location': p_loc, 'cast': []}, {'text': '', 'entries': []}, [], [], '远程查探',
            {'option_id': 'CUSTOM'}, None, None, {}, {'clock': {'day': 1, 'time': '12:00'}}, '',
            mode='single_prefix_v2',
            operation_context={'kind': 'inspect_deployed'},
            director_roll={'channel_hint': 'phone_msg', 'triggered': True},
        ))
        self.assertIn('spycam_clues_rule', delta_s1)
        self.assertIn('phone_events_rule', delta_s1)

        # 6) P2-1 / P2-3 / P2-4: spycam_clues claimed sync, imminent XCY blocks idx=0 solo window, retrieve_item blocks seized device
        st_p2 = copy.deepcopy(st)
        st_p2['mechanics']['spycam_clues'] = [{
            'id': 'clue-INTEL-001-沈知韫', 'kind': 'intel', 'target': '沈知韫', 'intel_id': 'INTEL-001',
            'summary': '拍到离岸账目', 'claimed': False,
        }]
        st_p2['intel']['held'] = ['INTEL-001']
        st_p2_norm = save_store.normalize_state(st_p2)
        self.assertTrue(st_p2_norm['mechanics']['spycam_clues'][0]['claimed'])

        st_p2['runtime']['clock'] = {'day': 2, 'time': '14:00'}
        st_p2['panels']['苏婉青']['好感'] = 70
        st_p2['presence']['苏婉青']['location'] = '市中心顶层公寓'
        st_p2['vigilance']['位置'] = '外地'
        st_p2['arrivals']['pending'] = [{
            'who': '徐承邺', 'dest': '市中心顶层公寓', 'eta': {'day': 2, 'time': '14:05'},
            'reason': '提前折返', 'source': 'vigilance_roll',
        }]
        rad_im = ir.build_schedule_radar(st_p2, st_p2['presence'], st_p2['runtime']['clock'], '周二', '徐家主宅')
        self.assertFalse(any(w['is_now'] and w['location'] == '市中心顶层公寓' for w in rad_im['opportunity_windows']))

        # retrieve_item upfront rejects seized/signal_live=False device
        st_ret, ly_ret, rc_ret = save_store.load_bundle(self.ws)
        st_ret['items']['deployed'] = [{
            'id': 'ITEM-999', 'name': '微型针孔摄像头', 'status': '已部署', 'signal_live': False,
            'system_effect': 'deploy_device:camera', 'location': p_loc, 'spot': '吊灯',
        }]
        save_store.save_bundle(self.ws, st_ret, ly_ret, rc_ret)
        with self.assertRaises(rr.RoundError):
            ir.operation(self.ws, self.svc.store._files(), {'code': 'retrieve_item', 'item_id': 'ITEM-999'}, '取回摄像头', True)


if __name__ == '__main__':
    unittest.main()

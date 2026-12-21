#!/usr/bin/env python3
"""M3 & M4 Automated Verification: System 1 Micro-Beat, Diegetic Phone, Scale Wager, and Frontend Contracts."""

from __future__ import annotations

import json
from pathlib import Path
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


if __name__ == '__main__':
    unittest.main()

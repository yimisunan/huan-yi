#!/usr/bin/env python3
"""M1 Automated Verification: Theater Fast-Beat, Early Curtain Sentinel, and Scene-Cluster Settlement."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest

import interaction_runtime as ir
import round_runtime as rr
import save_store
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp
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
    spec = importlib.util.spec_from_file_location('_cleaner_m1', str(ws / '存档清理器.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._reset_files(ws, keep_backup=False, request_id='init-m1', scenario_id=None)
    return ws


class M1ClusterAndEarlyRevealTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = _make_isolated_workspace(Path(self._tmp.name))
        self.svc = ss.StoryService(self.ws)
        self.svc.start()
        # Complete prologue playback so actions can be submitted
        with self.svc.store._locked():
            files = self.svc.store._files()
            seg = ir.segment(self.ws, files)
            if seg:
                tot = len(seg.get('messages') or [])
                ir.update_playback(self.svc.store, seg, tot, False, allow_catchup=True)
                ir.update_playback(self.svc.store, seg, tot, True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_prefs_defaults_and_zero_zone0_drift(self):
        prefs = ir.load_story_prefs(self.ws)
        self.assertEqual(prefs['beat_density'], 'theater')
        self.assertEqual(prefs['settlement_cadence'], 'cluster')
        self.assertTrue(prefs['cluster_idle_seal'])
        self.assertTrue(prefs['scale_wager_enabled'])

        ep_before = self.svc._prefs_epoch()
        ir.save_story_prefs(self.ws, {
            'beat_density': 'novel',
            'settlement_cadence': 'per_turn',
            'cluster_idle_seal': False,
            'scale_wager_enabled': False,
        })
        ep_after = self.svc._prefs_epoch()
        self.assertEqual(ep_before, ep_after, 'Dynamic pacing/cadence/wager prefs must not bust Zone 0 KV cache hash')

    def test_guardrail_check_prefix_blocks_k01_and_speaker_sovereignty(self):
        ok_res = sc.guardrail_check_prefix(
            self.ws,
            '徐家主宅',
            ['沈知韫'],
            [
                {'kind': 'narration', 'speaker': '', 'text': '客厅灯光微暖，茶杯轻碰瓷盘发出一声脆响。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '这么晚还没歇着，找妈有事？'},
            ],
            secrets_unlocked=(),
        )
        self.assertTrue(ok_res['ok'], ok_res)

        k01_res = sc.guardrail_check_prefix(
            self.ws,
            '徐家主宅',
            ['沈知韫', '徐念薇'],
            [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '其实老头子遗嘱早就把千亿家产全归志北了。'},
            ],
            secrets_unlocked=(),
        )
        self.assertFalse(k01_res['ok'])
        self.assertTrue(k01_res['leak_hits'])

        offstage_res = sc.guardrail_check_prefix(
            self.ws,
            '徐家主宅',
            ['沈知韫'],
            [
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '我也来凑个热闹。'},
            ],
            secrets_unlocked=(),
        )
        self.assertFalse(offstage_res['ok'])

    def test_cluster_buffering_stamina_guard_deterministic_gate_and_undo_pop(self):
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)
        # Append 2 beats directly to verify durable persistence, stamina anti-bypass, deterministic tx 409, and O(1) undo pop
        cl, b1 = scluster.append_beat(
            self.ws,
            save_epoch=epoch,
            base_revision=rev,
            location='徐家主宅',
            cast=['沈知韫'],
            last_committed_sequence=int(seg['sequence']),
            request_id='req-beat-1',
            player_input='我顺手替母亲添了半杯热茶。',
            selection={'segment_id': seg['id'], 'option_id': 'A'},
            provisional_cost=2,
            provisional_vigor=0,
            foreground_text='[N] 热气袅袅升起。\n[D:沈知韫] 放那儿吧。',
            messages=[
                {'kind': 'narration', 'speaker': '', 'text': '热气袅袅升起。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '放那儿吧。'},
            ],
            decision={'prompt': '下一步？', 'options': [
                {'id': 'A', 'text': '轻声询问近况'},
                {'id': 'B', 'text': '观察神色'},
                {'id': 'C', 'text': '试探口风'},
            ]},
        )
        self.assertEqual(len(cl['beats']), 1)
        self.assertEqual(cl['provisional_stamina_used'], 2)

        # Reload from disk simulates crash/restart durability
        reloaded = scluster.load_cluster(self.ws, save_epoch=epoch)
        self.assertEqual(len(reloaded['beats']), 1)
        self.assertEqual(reloaded['beats'][0]['id'], b1['id'])

        # Stamina anti-bypass check
        chk_low = scluster.can_append_beat(reloaded, real_stamina=5, next_cost=5, has_hard_op=False)
        self.assertFalse(chk_low['allow'])
        self.assertEqual(chk_low['reason'], 'insufficient_stamina')

        # Hard operation gate check
        chk_op = scluster.can_append_beat(reloaded, real_stamina=100, next_cost=2, has_hard_op=True)
        self.assertFalse(chk_op['allow'])
        self.assertEqual(chk_op['reason'], 'must_seal_first')

        # Deterministic transaction (shop / snapshot) must reject with cluster_seal_required while unsealed beats exist
        with self.assertRaises(rr.ConflictError) as ctx_snap:
            self.svc.snapshot_save({'save_epoch': epoch, 'label': 'test'})
        self.assertIn('cluster_seal_required', str(ctx_snap.exception))

        # Live snapshot exposes cluster beats and playback cursor on the latest buffered beat
        snap = self.svc.interaction_snapshot()
        self.assertTrue(snap['cluster']['active'])
        self.assertEqual(snap['cluster']['count'], 1)
        self.assertEqual(snap['playback']['segment_id'], b1['id'])
        self.assertTrue(snap['playback']['cluster_buffered'])

        # Playback progress updates buffered beat cleanly
        prog_res = self.svc.playback_progress({
            'save_epoch': epoch,
            'segment_id': b1['id'],
            'revealed': 2,
            'completed': True,
            'compact': True,
        })
        self.assertTrue(prog_res['playback']['completed'])

        # Build Stage 2 batch bundle merges beats coherently
        bundle = scluster.build_batch_stage2_bundle(scluster.load_cluster(self.ws, save_epoch=epoch))
        self.assertEqual(bundle['beat_count'], 1)
        self.assertEqual(bundle['total_provisional_cost'], 2)
        self.assertEqual(len(bundle['merged_messages']), 2)

        # Undo pops the unsealed beat in O(1) without changing save_epoch
        undo_res = self.svc.undo_last_turn({'save_epoch': epoch, 'confirm': 'undo_last_turn'})
        self.assertEqual(undo_res['mode'], 'cluster_pop')
        self.assertEqual(undo_res['save_epoch'], epoch)
        self.assertIn('热茶', undo_res['restored_input'])
        self.assertFalse(scluster.has_pending_beats(self.ws, epoch))

    def test_zone2_beat_directive_injection_only_in_theater_mode(self):
        files = self.svc.store._files()
        state, mem, _ = save_store.load_bundle(self.ws, files)
        state['location'] = '徐家主宅'
        state['cast'] = ['沈知韫']
        delta_theater = json.loads(sc.build_user_delta(
            self.ws, state, {'text': '', 'entries': []}, [], [], '打个招呼', {'option_id': 'A'}, None, None, {}, {'clock': {'day': 1, 'time': '20:00'}}, '',
            mode='dual_stream_v2', beat_density='theater',
        ))
        self.assertIn('beat_directive', delta_theater)
        self.assertEqual(delta_theater['beat_directive']['target_nodes'], '4-8')

        delta_novel = json.loads(sc.build_user_delta(
            self.ws, state, {'text': '', 'entries': []}, [], [], '打个招呼', {'option_id': 'A'}, None, None, {}, {'clock': {'day': 1, 'time': '20:00'}}, '',
            mode='dual_stream_v2', beat_density='novel',
        ))
        self.assertNotIn('beat_directive', delta_novel)

    # ---------------- Shared Helpers for M1 Regression ----------------

    def _set_host_vitals(self, *, stamina=None, vigor=None, intimate_active=None, leverage=None):
        st, ly, rc = save_store.load_bundle(self.ws)
        if stamina is not None:
            st['panels']['系统宿主']['体力'] = int(stamina)
        if vigor is not None:
            st.setdefault('intimate', {}).setdefault('host_phys', {})['vigor'] = int(vigor)
        if intimate_active is not None:
            st.setdefault('intimate', {})['scene_active'] = bool(intimate_active)
        if leverage is not None:
            st.setdefault('intel', {})['leverage_charges'] = int(leverage)
        save_store.save_bundle(self.ws, st, ly, rc)

    def _advance_clock_str(self, minutes=8):
        st, _, _ = save_store.load_bundle(self.ws)
        ck = (st.get('runtime') or {}).get('clock') or {'day': 1, 'time': '12:00'}
        day = int(ck.get('day') or 1)
        hh, mm = [int(x) for x in str(ck.get('time') or '12:00').split(':')]
        tot = hh * 60 + mm + minutes
        day += tot // (24 * 60)
        tot %= (24 * 60)
        return {'day': day, 'time': f'{tot // 60:02d}:{tot % 60:02d}', 'basis': '对话自然推进'}

    def _build_dual_result_payload(self, fg_text, *, category='A', location='徐家主宅', npc='沈知韫', operation=None):
        return {
            'dual_stage_version': 1,
            'foreground_text': fg_text,
            'settlement': {
                'operation': operation,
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
                    'clock': self._advance_clock_str(8),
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
        }

    def _complete_stage2_job(self, req_id, *, category='A', operation=None):
        claimed = self.svc.claim({})
        task = claimed['task']
        self.assertIsNotNone(task)
        self.assertEqual(task['request_id'], req_id)
        lease = task['lease']
        mat = self.svc.material(req_id, {
            'lease': lease,
            'chat_id': 'agy-test-chat',
            'participant_id': 'agy_stage1',
            'delivery_version': 2,
            'protocol_mode': 'dual_stream_v2',
            'is_fresh_session': True,
        })
        cp = mat.get('stage1_checkpoint') or {}
        fg_text = cp.get('foreground_text') or ''
        st, _, _ = save_store.load_bundle(self.ws)
        loc = str(((st.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        cast = [h for h in save_store.HEROINES if str(((st.get('presence') or {}).get(h) or {}).get('location') or '') == loc]
        npc = cast[0] if cast else None
        dual = self._build_dual_result_payload(fg_text, category=category, location=loc, npc=npc, operation=operation)
        delivered = dict(mat['delivery'])
        delivered['user_message_timestamp'] = 1000
        outcome = {
            'type': 'committed',
            'status': 'completed',
            'userMessageTimestamp': 1000,
            'assistant': {'messageTimestamp': 2000},
        }
        audit = {
            'api': 'agy_local_worker',
            'chat_id': 'agy-test-chat',
            'participant_id': 'agy_stage1',
            'outcome': outcome,
            'snapshot_message_timestamp': 2000,
            'tools': [],
            'read_passes': [{
                'outcome': outcome,
                'snapshot_message_timestamp': 2000,
                'tool_start': 0,
                'tool_count': 0,
            }],
            'delivery': delivered,
        }
        return self.svc.result(req_id, {
            'lease': lease,
            'text': json.dumps(dual, ensure_ascii=False),
            'conversation_audit': audit,
            'timing': {'generation_ms': 10, 'settlement_ms': 20, 'preflight_ms': 0, 'generation_passes': 0, 'settlement_passes': 1},
        })

    def _append_sample_beats(self, count, *, opt_id='A', cost=2, player_dlg_per_beat=1, revealed=99, completed=True, loc=None, cast=None):
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)
        st_now, _, _ = save_store.load_bundle(self.ws, files)
        cur_loc = loc or str(((st_now.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        cur_cast = cast or [h for h in save_store.HEROINES if str(((st_now.get('presence') or {}).get(h) or {}).get('location') or '') == cur_loc] or ['沈知韫']
        spk = cur_cast[0]
        last_beat = None
        for i in range(1, count + 1):
            msgs = [{'kind': 'narration', 'speaker': '', 'text': f'第{i}拍客厅灯影摇曳。'}]
            for d_i in range(player_dlg_per_beat):
                msgs.append({'kind': 'dialogue', 'speaker': '徐志北', 'text': f'第{i}拍第{d_i + 1}句开口试探。'})
            msgs.append({'kind': 'dialogue', 'speaker': spk, 'text': f'第{i}拍{spk}神色微动，淡淡应了一声。'})
            dec = {
                'prompt': '下一步？',
                'options': [
                    {'id': 'A', 'text': '顺势接话'},
                    {'id': 'B', 'text': '放慢试探'},
                    {'id': 'C', 'text': '步步紧逼'},
                ],
            }
            fg = scluster.rebuild_foreground_script(msgs, dec)
            self._beat_nonce = getattr(self, '_beat_nonce', 0) + 1
            _, last_beat = scluster.append_beat(
                self.ws,
                save_epoch=epoch,
                base_revision=rev,
                location=cur_loc,
                cast=cur_cast,
                last_committed_sequence=int(seg['sequence']),
                request_id=f'req-cl-{opt_id}-{self._beat_nonce}',
                player_input=f'第{i}拍我开口试探。',
                selection={'segment_id': seg['id'], 'option_id': opt_id},
                provisional_cost=cost,
                provisional_vigor=0,
                foreground_text=fg,
                messages=msgs,
                decision=dec,
            )
            tgt_rev = min(len(msgs), revealed)
            is_done = bool(completed) and (tgt_rev >= len(msgs))
            scluster.update_beat_playback(self.ws, epoch, last_beat['id'], tgt_rev, is_done, allow_catchup=True)
        return last_beat

    # ---------------- BUG-01, BUG-02, BUG-07e, BUG-19 ----------------

    def test_seal_cluster_stage2_resume_stamina_accounting_clamp_and_vigor_guard(self):
        import micro_interaction as mi
        epoch = self.svc._save_epoch()

        # 1) 3 A-beats (provisional_total=6) with real_stamina=6 (<8): must NOT deadlock on CUSTOM=8!
        self._set_host_vitals(stamina=6)
        self._append_sample_beats(3, opt_id='A', cost=2)
        # Seed a phone bridge entry and verify cluster_seal preserves it (BUG-07e)
        rt = mi.load_phone_runtime(self.ws, save_epoch=epoch)
        rt['pending_bridge'] = ['【手机处置】保留给下一主行动的来电信息']
        mi.save_phone_runtime(self.ws, rt)

        files_pre = self.svc.store._files()
        rev_pre = rr._revision(files_pre)
        seal_res = self.svc.seal_cluster({'save_epoch': epoch, 'reason': 'manual'})
        self.assertEqual(seal_res['status'], 'sealing')
        seal_id = seal_res['request_id']
        with self.svc.store._locked():
            job = self.svc._read()['jobs'][seal_id]
        self.assertEqual(job['selection']['option_id'], 'CUSTOM')
        self.assertEqual(job['base_revision'], rev_pre)
        self.assertEqual(job['cost_preview']['total'], 6)
        self.assertIsNotNone(ir.load_stage1_checkpoint(self.svc, seal_id, job))

        commit_res = self._complete_stage2_job(seal_id, category='A')
        self.assertEqual(commit_res['task']['status'], 'committed')
        st_after, _, _ = save_store.load_bundle(self.ws)
        self.assertEqual(st_after['panels']['系统宿主']['体力'], 0)
        self.assertFalse(scluster.has_pending_beats(self.ws, epoch))
        self.assertEqual(mi.peek_phone_bridge(self.ws, epoch), ['【手机处置】保留给下一主行动的来电信息'])

        # 2) Multi-beat CUSTOM cluster settles full multi-beat cost (18), NOT capped at flat 8!
        self._set_host_vitals(stamina=50)
        self._append_sample_beats(2, opt_id='B', cost=5)
        self._append_sample_beats(1, opt_id='C', cost=8)
        seal2 = self.svc.seal_cluster({'save_epoch': epoch, 'reason': 'manual'})
        commit2 = self._complete_stage2_job(seal2['request_id'], category='C')
        self.assertEqual(commit2['task']['status'], 'committed')
        st_after2, _, _ = save_store.load_bundle(self.ws)
        self.assertEqual(st_after2['panels']['系统宿主']['体力'], 32)

        # 3) Single-beat CUSTOM=8 downgraded to A=2 refunds 6
        self._set_host_vitals(stamina=30)
        self._append_sample_beats(1, opt_id='CUSTOM', cost=8)
        seal3 = self.svc.seal_cluster({'save_epoch': epoch, 'reason': 'manual'})
        commit3 = self._complete_stage2_job(seal3['request_id'], category='A')
        self.assertEqual(commit3['task']['status'], 'committed')
        st_after3, _, _ = save_store.load_bundle(self.ws)
        self.assertEqual(st_after3['panels']['系统宿主']['体力'], 28)

        # 4) final_cost <= cost['total'] clamp (BUG-19) & provisional_vigor_used stamina_guard update
        self._set_host_vitals(stamina=12, vigor=18, intimate_active=True)
        files_v = self.svc.store._files()
        self.assertTrue(sp.stamina_guard_info(self.ws, files_v, provisional_vigor_used=0)['active'])
        # provisional_vigor_used=4 drops effective vigor to 14 (< 15), disabling stamina_guard!
        self.assertFalse(sp.stamina_guard_info(self.ws, files_v, provisional_vigor_used=4)['active'])
        q_clamped = sp.quote(
            self.ws, files_v, {'segment_id': ir.segment(self.ws, files_v)['id'], 'option_id': 'CUSTOM'}, '结算本场',
            cluster_seal_meta={'cluster_seal': True, 'cluster_beat_count': 2, 'provisional_stamina_used': 5, 'provisional_vigor_used': 4},
        )
        self.assertFalse(q_clamped['stamina_guard'])
        self.assertEqual(q_clamped['total'], 5)

    # ---------------- BUG-03 ----------------

    def test_seal_cluster_multi_beat_dialogue_limit_and_playback_preserve(self):
        epoch = self.svc._save_epoch()
        self._set_host_vitals(stamina=80)
        # 6 beats * 3 player dialogues = 18 player lines (> single-turn limit 10)
        # Leave last beat mid-playback (revealed=2 of 5, completed=False)
        self._append_sample_beats(5, opt_id='A', cost=2, player_dlg_per_beat=3, revealed=5, completed=True)
        last_b = self._append_sample_beats(1, opt_id='A', cost=2, player_dlg_per_beat=3, revealed=2, completed=False)
        cl = scluster.load_cluster(self.ws, save_epoch=epoch)
        bundle = scluster.build_batch_stage2_bundle(cl)
        self.assertEqual(bundle['beat_count'], 6)
        self.assertEqual(len(bundle['merged_messages']), 30)

        # Verify parser accepts >10 player dialogues when scaled by beat_count
        parsed = sc.parse_stream_story(
            bundle['checkpoint']['foreground_text'],
            allowed_speakers=['沈知韫', '苏婉青', '徐念薇'],
            partial=False,
            allow_missing_decision=True,
            allow_player_dialogue=True,
            max_player_dialogue=sc.max_player_dialogue_for_style('natural') * bundle['beat_count'],
        )
        self.assertEqual(len(parsed['messages']), 30)

        # Seal & commit -> playback must land at offset (25) + 2 = 27, completed=False (not 0 or forced True!)
        seal_res = self.svc.seal_cluster({'save_epoch': epoch, 'reason': 'manual'})
        seal_id = seal_res['request_id']
        res = self._complete_stage2_job(seal_id, category='A')
        self.assertEqual(res['task']['status'], 'committed')
        pb = ir.playback(self.ws, ir.segment(self.ws, self.svc.store._files()))
        self.assertEqual(pb['revealed'], 27)
        self.assertFalse(pb['completed'])

    # ---------------- BUG-05c, BUG-07d, BUG-11 ----------------

    def test_rest_409_undo_summary_move_preserve_and_append_idempotency(self):
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)

        # Append beat twice with same request_id -> idempotent (BUG-11)
        self._append_sample_beats(1, opt_id='A', cost=2)
        cl1 = scluster.load_cluster(self.ws, save_epoch=epoch)
        req1 = cl1['beats'][0]['request_id']
        _, b_dup = scluster.append_beat(
            self.ws, save_epoch=epoch, base_revision=rev, location=cl1['location'],
            cast=cl1['cast'], last_committed_sequence=int(seg['sequence']),
            request_id=req1, player_input='重复', selection={'segment_id': seg['id'], 'option_id': 'A'},
            provisional_cost=2, provisional_vigor=0, foreground_text='[N] 重复。',
            messages=[{'kind': 'narration', 'speaker': '', 'text': '重复。'}], decision={'prompt': '?', 'options': []},
        )
        self.assertEqual(b_dup['id'], cl1['beats'][0]['id'])
        self.assertEqual(len(scluster.load_cluster(self.ws, save_epoch=epoch)['beats']), 1)

        # REST rejected with 409 cluster_seal_required while cluster active (BUG-05c)
        with self.assertRaises(rr.ConflictError) as ctx_rest:
            sp.create(self.svc, {
                'request_id': 'rest-blocked-1',
                'base_revision': rev,
                'action': '继续休息',
                'entry_mode': ir.MODE,
                'save_epoch': epoch,
                'selection': {'segment_id': cl1['beats'][0]['id'], 'option_id': 'REST'},
            })
        self.assertIn('cluster_seal_required', str(ctx_rest.exception))

        # undo_summary returns mode='cluster_pop' & full latest metadata (BUG-07d)
        usum = self.svc.undo_summary()
        self.assertTrue(usum['available'])
        self.assertEqual(usum['mode'], 'cluster_pop')
        self.assertEqual(usum['refund_preview'], 2)
        self.assertEqual(usum['latest']['id'], cl1['beats'][0]['id'])
        self.assertIn('我开口试探', usum['latest']['player_input'])

        # Crash reconciliation on start() for stale generating job already in pending-cluster.json (BUG-11)
        with self.svc.store._locked():
            st_jobs = self.svc._read()
            st_jobs['jobs'][req1] = {
                'request_id': req1, 'status': 'generating', 'save_epoch': epoch,
                'reservation': {'status': 'held', 'quote': {'total': 2}, 'before_memory': '', 'before_save_state': ''},
            }
            self.svc._write(st_jobs)
        svc_restarted = ss.StoryService(self.ws)
        svc_restarted.start()
        with svc_restarted.store._locked():
            reconciled = svc_restarted._read()['jobs'][req1]
        self.assertEqual(reconciled['status'], 'committed')
        self.assertEqual(reconciled['reservation']['status'], 'buffered')

        # _commit_cluster_stage1_beat preserves [MOVE:...] operation on decision options (BUG-11)
        created = self.svc.create({
            'request_id': 'cluster-move-dec-1',
            'base_revision': rev,
            'action': '打听一下顶层公寓的情况',
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': cl1['beats'][0]['id'], 'option_id': 'CUSTOM'},
        })
        claimed = self.svc.claim({})
        lease = claimed['task']['lease']
        mat = self.svc.material('cluster-move-dec-1', {
            'lease': lease, 'chat_id': 'c1', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        delivered = dict(mat['delivery'])
        delivered['user_message_timestamp'] = 1000
        spk_mv = (cl1['cast'][0] if cl1.get('cast') else '')
        dlg_line = f'[D:{spk_mv}] 顶层公寓那边钥匙还在你手里。' if spk_mv else '[A:徐志北] 我顺手把钥匙收进外套口袋。'
        fg_with_move = (
            '[N] 茶香微微散开。\n'
            f'{dlg_line}\n'
            '---DECISION---\n'
            'PROMPT: 接下来？\n'
            'A: 暂且留在客厅陪她。 [MOVE:徐家主宅]\n'
            'B: 起身前往顶层公寓查看。 [MOVE:顶层公寓]\n'
            'C: 顺势追问公寓近况。'
        )
        c_res = self.svc.result('cluster-move-dec-1', {
            'lease': lease,
            'cluster_stage1_only': True,
            'foreground_text': fg_with_move,
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c1', 'participant_id': 'agy_stage1',
                'outcome': {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}},
                'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': delivered,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 0, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        cl_move = scluster.load_cluster(self.ws, save_epoch=epoch)
        opts = {o['id']: o for o in cl_move['beats'][-1]['decision']['options']}
        self.assertEqual(opts['B'].get('operation'), {'code': 'move_player', 'destination': '市中心顶层公寓'})

    # ---------------- BUG-12 ----------------

    def test_worker_fast_cluster_path_updates_turn_count_and_tail_hook(self):
        import agy_story_worker as aw
        worker = aw.AgyStoryWorker.__new__(aw.AgyStoryWorker)
        worker.cfg = {'primary': {'model_id': 'gemini-4-neon-high', 'turn_timeout_seconds': 30}, 'session': {'policy': 'continuous', 'max_turns': 12}, 'settlement': {}, 'fusion': {}}
        worker.agy_bin = 'agy'
        worker.stop_event = __import__('threading').Event()
        worker.paused = False
        worker.last_error = ''
        worker.live_meta = {'save_epoch': 'ep1', 'interaction_scope': 'sc1', 'identity': 'id1', 'turn_count': 2, 'dirty': False, 'zone0_sha': 'z0', 'zone1_sha': 'z1'}
        worker.trigger_quota_refresh = lambda **kw: None

        class _FakeSession:
            conversation_id = 'conv-123'
            def is_alive(self): return True
            def close(self): pass
            def send_turn(self, prompt, **kw):
                return {
                    'text': '[N] 夜色沉静。\n[D:沈知韫] 坐下说吧。\n---DECISION---\nPROMPT: 下一步？\nA: 点头\nB: 询问\nC: 逼近',
                    'duration_ms': 15,
                    'user_ts': 1000,
                    'assistant_ts': 2000,
                    'usage': {},
                }
        worker.session = _FakeSession()
        worker.live_meta['identity'] = json.dumps(['ep1', 'sc1', '', 'gemini-4-neon-high', True, aw.compute_project_rules_digest()], ensure_ascii=False)

        posted = []
        def _fake_http(path, method='GET', body=None, timeout=15):
            posted.append((path, body))
            if path.endswith('/material'):
                return {
                    'delivery_version': 2,
                    'zone0_sha256': 'z0',
                    'zone1_sha256': 'z1',
                    'allowed_speakers': ['沈知韫'],
                    'protagonist_style': 'natural',
                    'skip_stage2': True,
                    'input_text': '{}',
                    'delivery': {'version': 2, 'sources': []},
                    'session_meta': {'zone1_flags': {}, 'injected_refs': [], 'injected_guides': [], 'memory_fps': [], 'state_hashes': {}},
                }
            if path.endswith('/result'):
                return {'task': {'status': 'committed'}, 'beat': {'sequence': 7}}
            return {'ok': True}

        worker._worker_http = _fake_http
        worker._execute_live_task({
            'request_id': 'wk-fast-1',
            'lease': 'lease-1',
            'save_epoch': 'ep1',
            'interaction_scope': 'sc1',
            'prefs_epoch': '',
        })
        self.assertEqual(worker.live_meta['turn_count'], 3)
        # Settlement v2: unsealed cluster beat sequence must NOT prematurely overwrite last_committed_seq
        self.assertNotEqual(worker.live_meta.get('last_committed_seq'), 7)
        self.assertTrue(worker.live_meta.get('last_tail_hook'))
        result_posts = [b for p, b in posted if p.endswith('/result')]
        self.assertEqual(len(result_posts), 1)
        self.assertTrue(result_posts[0]['cluster_stage1_only'])

    # ---------------- BUG-05a/b, BUG-07a-c, BUG-08a, BUG-15, BUG-17(FE) ----------------

    def test_m1_frontend_js_contracts(self):
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        # Terminal statuses must not use 'done'
        self.assertIn("TERMINAL_SEAL_STATUSES = new Set(['committed', 'failed', 'interrupted', 'conflict', 'cancelled', 'awaiting_review'])", js)
        self.assertNotIn("status === 'done'", js)
        # Single-flight seal + enqueueBusy + continue after auto-seal (no unconditional return after sealCluster)
        self.assertIn('if (clusterSealPromise) return clusterSealPromise;', js)
        self.assertIn('if (enqueueBusy || baseBlocked()', js)
        self.assertIn('const sealed = await ensureClusterSealedBeforeOp(\'auto_before_op\'', js)
        self.assertIn('if (!sealed) return;\n      }', js)
        # Unified 409 cluster_seal_required retry wrapper used across panels
        self.assertIn('function isClusterSealRequiredError(err)', js)
        self.assertIn('async function runWithClusterSealRetry(fn', js)
        self.assertGreaterEqual(js.count('runWithClusterSealRetry('), 10)
        # compact preserves cluster & absorb purges stale cbeat-* & suppresses toast on buffered beats
        self.assertIn('cluster: fresh.cluster !== undefined ? fresh.cluster : snapshot.cluster', js)
        self.assertIn("const isClusterBeat = Boolean(t.cluster_buffered || String(t.id || '').startsWith('cbeat-'));", js)
        self.assertIn('shouldShowSettleDoneToast = !prevWaitingEnd && !freshSegIsBuffered;', js)
        # confirmUndoTurnBtn skips intentionalEpochSwitch on cluster_pop
        self.assertIn("const isClusterPop = snapshot?.undo?.mode === 'cluster_pop';", js)
        self.assertIn('intentionalEpochSwitch = !isClusterPop;', js)
        # provisionalStaminaUsed subtracted in effectiveStamina / afford / updateHudVitals
        self.assertIn('Math.max(0, base - provisionalStaminaUsed())', js)
        self.assertIn('const afford = n => !progression() || effectiveStamina() >= n;', js)

    # ---------------- Gate 2 / Empirical Challenger Repair Iteration 1 Regressions ----------------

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

    def test_cluster_seal_intimate_stamina_guard_vigor_single_sub_per_turn_409_and_stale_selection(self):
        epoch = self.svc._save_epoch()

        # 1) End-to-end cluster_seal intimate stamina_guard + wager_stakes['vigor_cost'] single-subtraction
        self._set_host_vitals(stamina=12, vigor=25, intimate_active=True)
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)
        st_now, _, _ = save_store.load_bundle(self.ws, files)
        cur_loc = str(((st_now.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        cur_cast = [h for h in save_store.HEROINES if str(((st_now.get('presence') or {}).get(h) or {}).get('location') or '') == cur_loc] or ['沈知韫']
        spk = cur_cast[0]

        for idx, w_stakes, p_vig in (
            (1, {'ids': ['vigor_push'], 'biz_leverage_cost': 0, 'vigor_cost': 8}, 8),
            (2, None, 0),
        ):
            msgs = [
                {'kind': 'narration', 'speaker': '', 'text': f'第{idx}拍灯影摇曳。'},
                {'kind': 'dialogue', 'speaker': spk, 'text': f'第{idx}拍她低声靠近。'},
            ]
            dec = {'prompt': '下一步？', 'options': [{'id': 'A', 'text': '顺势'}, {'id': 'B', 'text': '深入'}, {'id': 'C', 'text': '强推'}]}
            _, b = scluster.append_beat(
                self.ws,
                save_epoch=epoch, base_revision=rev, location=cur_loc, cast=cur_cast,
                last_committed_sequence=int(seg['sequence']),
                request_id=f'req-int-vig-{idx}',
                player_input=f'第{idx}拍贴近试探。',
                selection={'segment_id': seg['id'], 'option_id': 'B'},
                provisional_cost=5, provisional_vigor=p_vig,
                foreground_text=scluster.rebuild_foreground_script(msgs, dec),
                messages=msgs, decision=dec, wager_stakes=w_stakes,
            )
            scluster.update_beat_playback(self.ws, epoch, b['id'], len(msgs), True, allow_catchup=True)

        seal_res = self.svc.seal_cluster({'save_epoch': epoch, 'reason': 'manual'})
        seal_id = seal_res['request_id']
        with self.svc.store._locked():
            seal_job = self.svc._read()['jobs'][seal_id]
        # sp.quote & sp.reserve apply stamina_guard floor (10 -> cost 2, NOT 10)
        self.assertTrue(seal_job['cost_preview']['stamina_guard'])
        self.assertEqual(seal_job['cost_preview']['total'], 2)
        self.assertEqual(seal_job['cost_preview']['vigor_before'], 17)
        self.assertEqual(seal_job['cost_preview']['wager_vigor_cost'], 8)

        commit_res = self._complete_stage2_job(seal_id, category='B')
        self.assertEqual(commit_res['task']['status'], 'committed')
        st_after, _, _ = save_store.load_bundle(self.ws)
        self.assertGreaterEqual(st_after['panels']['系统宿主']['体力'], 10)
        self.assertEqual(st_after['panels']['系统宿主']['体力'], 10)
        self.assertEqual(st_after['intimate']['host_phys']['vigor'], 17)

        # Complete playback on sealed segment so next beat can append
        with self.svc.store._locked():
            seg_done = ir.segment(self.ws, self.svc.store._files())
            tot_done = len(seg_done.get('messages') or [])
            ir.update_playback(self.svc.store, seg_done, tot_done, False, allow_catchup=True)
            ir.update_playback(self.svc.store, seg_done, tot_done, True)

        # 2) per_turn mid-cluster 409 gate + 3) ir.selection() stale pre-cluster segment_id
        self._set_host_vitals(stamina=40, vigor=50, intimate_active=False)
        b_active = self._append_sample_beats(1, opt_id='A', cost=2, revealed=99, completed=True)
        self.svc.update_preferences({'settlement_cadence': 'per_turn'})
        rev_pt = rr._revision(self.svc.store._files())

        with self.assertRaises(rr.ConflictError) as ctx_pt:
            self.svc.create({
                'request_id': 'per-turn-mid-cluster-blocked',
                'base_revision': rev_pt,
                'action': '试探一下',
                'entry_mode': ir.MODE,
                'save_epoch': epoch,
                'selection': {'segment_id': b_active['id'], 'option_id': 'CUSTOM'},
            })
        self.assertIn('cluster_seal_required', str(ctx_pt.exception))
        self.assertEqual(len(scluster.load_cluster(self.ws, save_epoch=epoch)['beats']), 1)

        # Stale pre-cluster segment_id passed to ir.selection() must reject (binds to active c_beat)
        files_now = self.svc.store._files()
        seg_pre = ir.segment(self.ws, files_now)
        stale_opt_a = next((o for o in (seg_pre.get('decision') or {}).get('options', []) if o.get('id') == 'A'), {'text': '顺势接话'})
        with self.assertRaises(rr.ConflictError):
            ir.selection(
                self.ws, files_now,
                {'segment_id': seg_pre['id'], 'option_id': 'A'},
                stale_opt_a['text'],
                stale_opt_a.get('operation'),
            )
        # cluster_seal=True still validates cleanly against committed seg_pre['id']
        seal_sel = ir.selection(
            self.ws, files_now,
            {'segment_id': seg_pre['id'], 'option_id': 'CUSTOM'},
            '结算本场',
            None,
            cluster_seal=True,
        )
        self.assertEqual(seal_sel['segment_id'], seg_pre['id'])

    def test_m1_node_vm_absorb_compact_beat_ids_and_409_force_seal_retry(self):
        import subprocess
        epoch = self.svc._save_epoch()
        self._set_host_vitals(stamina=60)
        self._append_sample_beats(2, opt_id='A', cost=2, revealed=99, completed=True)
        b3 = self._append_sample_beats(1, opt_id='A', cost=2, revealed=1, completed=False)

        full_snap = self.svc.interaction_snapshot()
        compact_res = self.svc.playback_progress({
            'save_epoch': epoch,
            'segment_id': b3['id'],
            'revealed': 2,
            'completed': False,
            'compact': True,
        })
        self.assertNotIn('beats', compact_res['cluster'])
        self.assertEqual(len(compact_res['cluster']['beat_ids']), 3)

        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        fn_absorb = self._extract_js_block(js, 'function absorb(fresh)')
        fn_is_err = self._extract_js_block(js, 'function isClusterSealRequiredError(err)')
        fn_ensure = self._extract_js_block(js, 'async function ensureClusterSealedBeforeOp(')
        fn_retry = self._extract_js_block(js, 'async function runWithClusterSealRetry(')

        runner = f"""
const vm = require('vm');
const assert = require('assert');
const fullSnap = {json.dumps(full_snap, ensure_ascii=False)};
const compactSnap = {json.dumps(compact_res, ensure_ascii=False)};

const elStub = () => ({{ disabled: false, hidden: false, open: false, scrollTop: 0 }});
const apiCalls = [];
let fnAttempts = 0;

const sandbox = {{
  console, process, Set, Map, Array, Object, Number, Boolean, String, Error, Promise, Date,
  setTimeout, clearTimeout,
  document: {{ hidden: false }},
  $: () => elStub(),
  snapshot: null,
  cache: {{ epoch: fullSnap.save_epoch, draft: '', pending: null, voice: false }},
  initialSyncDone: false,
  voicePrefBootSynced: true,
  streamPreview: null,
  earlyStreamPreview: null,
  handoffPreview: null,
  activeLiveCut: null,
  retainedPreview: null,
  resumeRetainedContext: null,
  waitingAtPreviewEnd: false,
  stagedRevealReqId: '',
  history: [],
  signature: '',
  worldSignature: '',
  olderCursor: null,
  missing: false,
  mismatch: false,
  hasOlder: false,
  curtainTrackedReqId: '',
  lastEffectSegmentId: '',
  shopCatalog: null,
  shopError: '',
  shopEntryContext: null,
  shopForgeState: {{}},
  shopSequence: 0,
  forgeSequence: 0,
  shopLoading: false,
  activeShopShelf: 'abyss',
  activeShopCat: 'all',
  activeShopFilter: 'all',
  galgameAttachedThoughts: [],
  seenGalBuffIds: new Set(),
  revealedSubtextKeys: new Set(),
  galBuffRailExpanded: false,
  audioMessage: null,
  intentionalEpochSwitch: false,
  error: '',
  LIVE_HISTORY_WINDOW: 30,
  MAX_HISTORY_TURNS: 80,
  sealTaskNotify: null,
  clusterSealPromise: null,
  clusterSealBusy: false,
  polling: false,
  posting: false,
  progressing: false,
  catchingUp: false,
  TERMINAL_SEAL_STATUSES: new Set(['committed', 'failed', 'interrupted', 'conflict', 'cancelled', 'awaiting_review']),
  active: () => false,
  isStagedMode: () => false,
  clearInkCommit: () => {{}},
  disarmChoice: () => {{}},
  clearCustomOptionBase: () => {{}},
  pendingItemAttachment: null,
  selectedMoveCompanions: [],
  bagPickerState: null,
  keepsakeConfirmDiscardId: '',
  movePickerOpenInline: false,
  movePickerOpenSheet: false,
  dismissedMoveSuggestDest: '',
  ambientEvtPrev: null,
  syncDraftInputs: () => {{}},
  renderSheetAttachBar: () => {{}},
  renderOptionEditBars: () => {{}},
  cancelWagerFlow: () => {{}},
  clearStagedState: () => {{}},
  freshForge: () => ({{}}),
  resetIntimateConsoleState: () => {{}},
  resetDailyTacticState: () => {{}},
  closeGalBuffPopover: () => {{}},
  stopVoice: () => {{}},
  clearAudioCache: () => {{}},
  isSilentSealTask: t => Boolean(t && (t.cluster_seal || t.interrupted_by_player)),
  applyStreamPreview: () => {{}},
  migratePreviewAudioKeys: () => false,
  resolveFocalAudioIndex: () => -1,
  withContextHint: m => m,
  checkTurnStageEffects: () => {{}},
  save: () => true,
  render: () => {{}},
  controls: () => {{}},
  armStagedReveal: () => {{}},
  speak: () => Promise.resolve(),
  schedulePrefetchWindow: () => {{}},
  showBgSettleDoneToast: () => {{}},
  uiCue: () => {{}},
  toast: () => {{}},
  loadShop: () => Promise.resolve(),
  catchUpPlayback: () => Promise.resolve(),
  syncVoicePlaybackPref: () => {{}},
  restore: async () => {{}},
  refreshSnapshotAfterSeal: async () => {{
    sandbox.snapshot.cluster = {{ active: false, count: 0 }};
    return true;
  }},
  waitForSealTaskTerminal: async () => ({{ ok: true }}),
  api: async (ep, body) => {{
    apiCalls.push(ep);
    if (ep === 'cluster/seal') {{
      return {{ status: 'sealing', request_id: 'seal-vm-1', task: {{ status: 'committed' }} }};
    }}
    return {{}};
  }},
}};

vm.runInNewContext({json.dumps(fn_absorb)} + '\\n' + {json.dumps(fn_is_err)} + '\\n' + {json.dumps(fn_ensure)} + '\\n' + {json.dumps(fn_retry)}, sandbox);

// 1) Verify absorb() + compact beat_ids preserves Beats 1..N-1
sandbox.absorb(fullSnap);
const expectedTotal = fullSnap.history.length;
const cbeatIdsBefore = sandbox.history.filter(h => String(h.id).startsWith('cbeat-')).map(h => h.id);
assert.strictEqual(cbeatIdsBefore.length, 3);
sandbox.absorb(compactSnap);
assert.strictEqual(sandbox.history.length, expectedTotal, 'compact snapshot with beat_ids must preserve Beats 1..N-1');
const cbeatIdsAfter = sandbox.history.filter(h => String(h.id).startsWith('cbeat-')).map(h => h.id);
assert.strictEqual(JSON.stringify(cbeatIdsAfter), JSON.stringify(fullSnap.cluster.beat_ids));

// 2) Verify runWithClusterSealRetry forces cluster/seal even when snapshot.cluster.active is stale false
(async () => {{
  sandbox.snapshot = {{ save_epoch: fullSnap.save_epoch, revision: 'r1', cluster: {{ active: false, count: 0 }} }};
  const out = await sandbox.runWithClusterSealRetry(async () => {{
    fnAttempts += 1;
    if (fnAttempts === 1) {{
      const err = new Error('需先落印 [cluster_seal_required]');
      err.status = 409;
      throw err;
    }}
    return 'retried-ok';
  }});
  assert.strictEqual(out, 'retried-ok');
  assert.strictEqual(fnAttempts, 2);
  assert.ok(apiCalls.includes('cluster/seal'), 'must call cluster/seal when force=true');
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
        proc = subprocess.run(['node', '-e', runner], capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    def test_build_pending_transcript_strips_subtext_keeps_surface(self):
        cl = {
            'beats': [{
                'input': '问她近况',
                'interrupted': False,
                'messages': [
                    {'kind': 'action', 'speaker': '苏婉青', 'text': '她｛表面端庄微笑｜内心盘算着怎么向主宅交差｝。'},
                    {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '｛没事，只是普通快递。｜绝不能被他察觉那份绝密委托｝'},
                    {'kind': 'thought', 'speaker': '苏婉青', 'text': '｛不能露怯｜暗线绝密｝'},
                ],
            }],
        }
        transcript = scluster.build_pending_transcript_for_zone2(cl)
        self.assertEqual(len(transcript), 1)
        joined = '\n'.join(transcript[0]['lines'])
        self.assertIn('表面端庄微笑', joined)
        self.assertIn('没事，只是普通快递。', joined)
        self.assertNotIn('内心盘算着怎么向主宅交差', joined)
        self.assertNotIn('绝不能被他察觉那份绝密委托', joined)
        self.assertNotIn('暗线绝密', joined)

    def test_cluster_seal_suppresses_preview_messages_and_prevents_playback_rollback(self):
        # 1) Create and complete a cluster beat so playback is at the decision screen
        cur_epoch = self.svc._save_epoch()
        rev = rr._revision(self.svc.store._files())
        seg = ir.segment(self.ws, self.svc.store._files())
        self.svc.create({
            'request_id': 'seal-noreplay-b1',
            'base_revision': rev,
            'action': '我轻轻推开门走进客厅',
            'entry_mode': ir.MODE,
            'save_epoch': cur_epoch,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
        })
        c1 = self.svc.claim({})
        l1 = c1['task']['lease']
        m1 = self.svc.material('seal-noreplay-b1', {
            'lease': l1, 'chat_id': 'c-nr1', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        d1 = dict(m1['delivery'])
        d1['user_message_timestamp'] = 1000
        o1 = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        spk = (m1.get('allowed_speakers') or [None])[0]
        line2 = f'[D:{spk}] 这么晚还没睡？' if spk else '[N] 窗外雨声渐渐低了下来。'
        b1_res = self.svc.result('seal-noreplay-b1', {
            'lease': l1,
            'cluster_stage1_only': True,
            'foreground_text': f'[N] 客厅暖灯微亮。\n{line2}\n---DECISION---\nPROMPT: 怎么回？\nA: 喝杯水\nB: 聊两句\nC: 凑近问她',
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-nr1', 'participant_id': 'agy_stage1',
                'outcome': o1, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': o1, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': d1,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 0, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        scluster.update_beat_playback(self.ws, cur_epoch, b1_res['beat']['id'], 2, True, allow_catchup=True)

        # 2) Trigger cluster seal and simulate worker pushing old already-played messages in settling preview
        seal_res = self.svc.seal_cluster({'save_epoch': cur_epoch, 'reason': 'manual'})
        seal_id = seal_res['request_id']
        c2 = self.svc.claim({})
        l2 = c2['task']['lease']
        chunk_res = self.svc.stream_chunk(seal_id, {
            'lease': l2,
            'stage': 'settling',
            'revision': 1,
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '客厅暖灯微亮。'},
                {'kind': 'dialogue' if spk else 'narration', 'speaker': spk or '', 'text': '这么晚还没睡？'},
            ],
        })
        self.assertTrue(chunk_res['ok'])
        self.assertEqual(chunk_res['count'], 0)
        self.assertFalse(chunk_res['stage1_ready'])
        self.assertTrue(chunk_res.get('cluster_seal'))

        # interaction_snapshot() must NOT expose replayable messages during silent seal, and playback stays completed=True
        live_mid = self.svc.interaction_snapshot()
        self.assertTrue(live_mid['task'].get('cluster_seal'))
        self.assertTrue(live_mid['playback']['completed'])
        spv = live_mid.get('stream_preview') or {}
        self.assertEqual(spv.get('messages'), [])
        self.assertFalse(spv.get('stage1_ready'))
        self.assertTrue(spv.get('cluster_seal'))

    def test_settlement_v2_rollover_undo_continuity_dedup_and_buffs(self):
        import agy_story_worker as agy_w
        import injection_core as ic

        # 1) Newest-first pending transcript preserves latest beats verbatim under tight budget
        cl_big = {
            'beats': [
                {
                    'input': f'第{i}拍试探',
                    'interrupted': False,
                    'messages': [
                        {'kind': 'narration', 'speaker': '', 'text': f'第{i}拍长段描写：' + ('雨声敲窗，灯光微晃。' * 18)},
                        {'kind': 'dialogue', 'speaker': '沈知韫', 'text': f'第{i}拍关键台词：这是最新的第{i}拍内容。'},
                    ],
                }
                for i in range(1, 6)
            ],
        }
        tr = scluster.build_pending_transcript_for_zone2(cl_big, max_chars=900)
        self.assertTrue(tr)
        self.assertEqual(tr[-1]['beat'], 5)
        self.assertFalse(tr[-1].get('compacted'))
        self.assertIn('第5拍关键台词', '\n'.join(tr[-1].get('lines') or []))
        # Chronological ordering preserved
        beats_nums = [x['beat'] for x in tr]
        self.assertEqual(beats_nums, sorted(beats_nums))

        # 2) Shadow clock rolls across midnight cleanly (including weekday rollover)
        sh_ck = scluster.compute_shadow_clock({'day': 1, 'time': '23:55'}, 3, weekday='周五')
        self.assertEqual(sh_ck['day'], 2)
        self.assertEqual(sh_ck['time'], '00:04')
        self.assertEqual(sh_ck['weekday'], '周六')
        self.assertTrue(sh_ck['estimated'])
        self.assertEqual(sh_ck['offset_minutes'], 9)

        # 3) Multi-beat buff decay scales cleanly (2-3->-2, 4-6->-3, 1->-1)
        st_b = {'buffs': save_store.default_buffs_state()}
        ic.upsert_state_buff(st_b, 'host', '系统宿主', {
            'name': '专注', 'effect_id': 'host_focus', 'domain': 'mental', 'tier': 'L1', 'turns': 7, 'effect': 'test',
        })
        ic.tick_state_buffs(st_b, beat_steps=2)
        self.assertEqual(st_b['buffs']['host'][0]['turns'], 5)
        ic.tick_state_buffs(st_b, beat_steps=4)
        self.assertEqual(st_b['buffs']['host'][0]['turns'], 2)
        ic.tick_state_buffs(st_b, beat_steps=1)
        self.assertEqual(st_b['buffs']['host'][0]['turns'], 1)

        # 4) Worker seal-aligned rollover deferral & undo session_nonce reset
        class _DummySession:
            def __init__(self):
                self.alive = True
                self.closed = 0
                self.conversation_id = 'conv-v2'
            def is_alive(self):
                return self.alive
            def close(self):
                self.alive = False
                self.closed += 1

        worker = agy_w.AgyStoryWorker.__new__(agy_w.AgyStoryWorker)
        worker.cfg = agy_w.default_config()
        worker.cfg['session']['max_turns'] = 8
        worker.session = _DummySession()
        worker.live_meta = {
            'dirty': False,
            'turn_count': 8,
            'save_epoch': 'ep1',
            'interaction_scope': 'loc1',
            'session_nonce': 'n1',
            'last_tail_hook': '旧尾句',
            'last_committed_seq': 5,
            'generation': 1,
            'reset_reason': '',
        }
        pr_digest = agy_w.compute_project_rules_digest()
        worker.live_meta['identity'] = json.dumps([
            'ep1', 'loc1', 'p1',
            str(worker.cfg['primary']['model_id']),
            bool(worker.cfg['primary']['include_project_rules']),
            pr_digest,
        ], ensure_ascii=False)
        worker._reset_session = lambda reason='', keep_tail_hook=True, clear_seq=False: (
            worker.session.close() if worker.session else None,
            worker.live_meta.update(
                dirty=True, turn_count=0, reset_reason=reason,
                last_tail_hook=(worker.live_meta.get('last_tail_hook', '') if keep_tail_hook else ''),
            ),
        )
        # 4a) At max_turns=8 WITH cluster_pending=True -> defer rollover, keep live session!
        t_pend = {'save_epoch': 'ep1', 'interaction_scope': 'loc1', 'prefs_epoch': 'p1', 'session_nonce': 'n1', 'cluster_pending': True}
        self.assertFalse(worker._ensure_session_for_task(t_pend))
        self.assertTrue(worker.session.is_alive())
        self.assertTrue(worker.live_meta.get('pending_rollover'))

        # 4b) Undo bumps session_nonce -> immediate clean reset with keep_tail_hook=False!
        t_undo = {'save_epoch': 'ep1', 'interaction_scope': 'loc1', 'prefs_epoch': 'p1', 'session_nonce': 'n2', 'cluster_pending': True}
        self.assertTrue(worker._ensure_session_for_task(t_undo))
        self.assertFalse(worker.session.is_alive())
        self.assertEqual(worker.live_meta.get('last_tail_hook'), '')

        # 5) Live StoryService: continuity_hook injection, undo nonce bump, and in-flight seal dedup
        cur_epoch = self.svc._save_epoch()
        rev = rr._revision(self.svc.store._files())
        seg = ir.segment(self.ws, self.svc.store._files())
        self.svc.create({
            'request_id': 'v2-cont-b1',
            'base_revision': rev,
            'action': '我端起温茶看向窗外',
            'entry_mode': ir.MODE,
            'save_epoch': cur_epoch,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
        })
        c1 = self.svc.claim({})
        self.assertIn('session_nonce', c1['task'])
        self.assertIn('cluster_pending', c1['task'])
        m1 = self.svc.material('v2-cont-b1', {
            'lease': c1['task']['lease'], 'chat_id': 'c-v2', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
            'continuity_hook': '上一幕尾句：窗外细雨未停。',
        })
        self.assertEqual(json.loads(m1['input_text']).get('continuity_hook'), '上一幕尾句：窗外细雨未停。')
        d1 = dict(m1['delivery'])
        d1['user_message_timestamp'] = 1000
        o1 = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        b1_res = self.svc.result('v2-cont-b1', {
            'lease': c1['task']['lease'],
            'cluster_stage1_only': True,
            'foreground_text': '[N] 窗外细雨敲着屋檐。\n---DECISION---\nPROMPT: 接下来？\nA: 喝茶\nB: 闲聊\nC: 试探',
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-v2', 'participant_id': 'agy_stage1',
                'outcome': o1, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': o1, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': d1,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 0, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        scluster.update_beat_playback(self.ws, cur_epoch, b1_res['beat']['id'], 1, True, allow_catchup=True)

        # Shadow clock exposed in interaction_snapshot
        snap_v2 = self.svc.interaction_snapshot()
        self.assertEqual(snap_v2['cluster']['shadow_minutes'], 3)
        self.assertIn('shadow_clock', snap_v2['cluster'])

        # In-flight cluster_seal deduplicates cleanly without 409
        seal_a = self.svc.seal_cluster({'save_epoch': cur_epoch, 'reason': 'manual'})
        seal_b = self.svc.seal_cluster({'save_epoch': cur_epoch, 'reason': 'auto_before_op'})
        self.assertEqual(seal_a['request_id'], seal_b['request_id'])
        self.assertTrue(seal_b.get('reused'))
        import story_progression as sp
        sp.cancel(self.svc, seal_a['request_id'])

        # O(1) cluster pop undo bumps primary_session_nonce
        before_nonce = self.svc._read().get('primary_session_nonce', '')
        u_res = self.svc.undo_last_turn({'save_epoch': cur_epoch, 'request_id': 'undo-v2-1', 'confirm': 'undo_last_turn'})
        self.assertEqual(u_res['mode'], 'cluster_pop')
        after_nonce = self.svc._read().get('primary_session_nonce', '')
        self.assertTrue(after_nonce and after_nonce != before_nonce)

        # 6) Frontend silent-seal & 60s idle-guard contracts
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')
        for marker in (
            'isSilentBgSealActive',
            'const isQuietBgSeal = !isSubmitting && isSilentBgSealActive();',
            "sealBtn.classList.toggle('is-sealing', sealingNow);",
            "$('worldDialog')?.open",
            "$('newGameDialog')?.open",
            "$('connectionDialog')?.open",
            'composerSheetOpen',
            '60000',
        ):
            self.assertIn(marker, js, f'Missing Settlement v2 JS contract: {marker}')
        self.assertIn('.hud-cluster-pill.is-sealing', css)


if __name__ == '__main__':
    unittest.main()

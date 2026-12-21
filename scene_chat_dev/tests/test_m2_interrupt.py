#!/usr/bin/env python3
"""M2 Automated Verification: Mid-Scene Interrupt (preview live cut, unsealed cluster cut, committed rollback cut)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest

import interaction_runtime as ir
import round_runtime as rr
import scene_cluster as scluster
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
    spec = importlib.util.spec_from_file_location('_cleaner_m2', str(ws / '存档清理器.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._reset_files(ws, keep_backup=False, request_id='init-m2', scenario_id=None)
    return ws


class M2MidSceneInterruptTests(unittest.TestCase):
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

    def test_cluster_beat_instant_truncation_drops_unread_tail_and_chains_interrupt(self):
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)

        st_now, _, _ = __import__('save_store').load_bundle(self.ws, files)
        cur_loc = str(((st_now.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')

        _, beat = scluster.append_beat(
            self.ws,
            save_epoch=epoch,
            base_revision=rev,
            location=cur_loc,
            cast=['沈知韫'],
            last_committed_sequence=int(seg['sequence']),
            request_id='req-cut-src',
            player_input='我问她昨晚几点回来的。',
            selection={'segment_id': seg['id'], 'option_id': 'B'},
            provisional_cost=5,
            provisional_vigor=0,
            foreground_text='',
            messages=[
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她握着茶杯的指尖微不可察地一顿。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '十点多吧，公司的事耽搁了。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '未读后文：其实我顺路去了另一个地方。'},
                {'kind': 'narration', 'speaker': '', 'text': '未读后文：她转身走回书房。'},
            ],
            decision={'prompt': '接下来？', 'options': [
                {'id': 'A', 'text': '点头'}, {'id': 'B', 'text': '追问'}, {'id': 'C', 'text': '步步紧逼'},
            ]},
        )

        # Interrupt right after index 1 (only first 2 lines read; indices 2 & 3 MUST vanish)
        res = self.svc.interrupt_turn({
            'request_id': 'int-follow-01',
            'save_epoch': epoch,
            'base_revision': rev,
            'target_kind': 'cluster_beat',
            'target_id': beat['id'],
            'cut_after_index': 1,
            'action': '我当场打断她，指出她袖口还带着冷雨潮气。',
        })
        self.assertEqual(res['status'], 'interrupted')
        self.assertEqual(res['mode'], 'cluster_cut')
        self.assertEqual(res['kept_count'], 2)

        # Verify unread tail is 100% erased from pending-cluster.json
        cl_after = scluster.load_cluster(self.ws, save_epoch=epoch)
        kept_msgs = cl_after['beats'][0]['messages']
        self.assertEqual(len(kept_msgs), 2)
        self.assertTrue(cl_after['beats'][0]['interrupted'])
        joined = ' '.join(m['text'] for m in kept_msgs)
        self.assertNotIn('未读后文', joined)

        # Verify follow-up job is queued with interrupt_context attached for Zone 2
        with self.svc.store._locked():
            st = self.svc._read()
            jb = st['jobs'].get('int-follow-01')
            self.assertIsNotNone(jb)
            self.assertEqual(jb['status'], 'queued')
            self.assertEqual(jb['interrupt_context']['cut_at_index'], 1)
            self.assertIn('十点多吧', jb['interrupt_context']['cut_line'])

    def test_preview_live_interrupt_signals_worker_heartbeat_and_stream(self):
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)

        created = self.svc.create({
            'request_id': 'live-stream-int-1',
            'base_revision': rev,
            'action': '试探一下对方的反应',
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
        })
        self.assertEqual(created['task']['status'], 'queued')
        claimed = self.svc.claim({})
        lease = claimed['task']['lease']

        # Push 3 streaming messages -> early_ready should flip True at >= 2 clean messages
        st_res = self.svc.stream_chunk('live-stream-int-1', {
            'lease': lease,
            'stage': 'streaming',
            'revision': 1,
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '室内安静了一瞬。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '徐志北顺手合上文件夹。'},
                {'kind': 'narration', 'speaker': '', 'text': '壁钟滴答作响。'},
            ],
        })
        self.assertTrue(st_res['early_ready'])
        self.assertFalse(st_res['interrupt_requested'])

        # Trigger live preview interrupt at index 1
        ires = self.svc.interrupt_turn({
            'request_id': 'live-stream-int-follow',
            'save_epoch': epoch,
            'base_revision': rev,
            'target_kind': 'preview',
            'target_id': 'live-stream-int-1',
            'cut_after_index': 1,
            'action': '我立刻抬手打断接下来的话。',
        })
        self.assertEqual(ires['mode'], 'live_cut')
        self.assertEqual(ires['kept_count'], 2)

        # Worker heartbeat immediately observes interrupt_requested=True and cut_after=1
        hb = self.svc.heartbeat('live-stream-int-1', lease)
        self.assertTrue(hb['interrupt_requested'])
        self.assertEqual(hb['interrupt_cut_after'], 1)

    # ---------------- Shared Helpers for M2 Regression ----------------

    def _advance_clock_str(self, minutes=6):
        import save_store
        st, _, _ = save_store.load_bundle(self.ws)
        ck = (st.get('runtime') or {}).get('clock') or {'day': 1, 'time': '12:00'}
        day = int(ck.get('day') or 1)
        hh, mm = [int(x) for x in str(ck.get('time') or '12:00').split(':')]
        tot = hh * 60 + mm + minutes
        day += tot // (24 * 60)
        tot %= (24 * 60)
        return {'day': day, 'time': f'{tot // 60:02d}:{tot % 60:02d}', 'basis': '对话自然推进'}

    def _build_dual_json(self, fg_text, *, category='A', location='徐家主宅', npc=None, operation=None):
        return json.dumps({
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

    def _commit_real_turn(self, req_id, *, action, selection, fg_text, category='A', location='徐家主宅', npc=None, operation=None, complete_playback=True):
        epoch = self.svc._save_epoch()
        rev = rr._revision(self.svc.store._files())
        body = {
            'request_id': req_id,
            'base_revision': rev,
            'action': action,
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': selection,
        }
        if operation is not None:
            body['operation'] = operation
        self.svc.create(body)
        claimed = self.svc.claim({})
        lease = claimed['task']['lease']
        mat = self.svc.material(req_id, {
            'lease': lease, 'chat_id': 'c-m2', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        delivered = dict(mat['delivery'])
        delivered['user_message_timestamp'] = 1000
        outcome = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        res = self.svc.result(req_id, {
            'lease': lease,
            'text': self._build_dual_json(fg_text, category=category, location=location, npc=npc, operation=operation),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-m2', 'participant_id': 'agy_stage1',
                'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': delivered,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 15, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        self.assertEqual(res['task']['status'], 'committed')
        if complete_playback:
            with self.svc.store._locked():
                seg = ir.segment(self.ws, self.svc.store._files())
                tot = len(seg.get('messages') or [])
                ir.update_playback(self.svc.store, seg, tot, False, allow_catchup=True)
                ir.update_playback(self.svc.store, seg, tot, True)
        return ir.segment(self.ws, self.svc.store._files())

    # ---------------- BUG-01 (Path B), BUG-06d, BUG-14, BUG-16 ----------------

    def test_path_b_committed_interrupt_checkpoint_move_command_and_prologue_guard(self):
        epoch0 = self.svc._save_epoch()
        files0 = self.svc.store._files()
        rev0 = rr._revision(files0)
        seg0 = ir.segment(self.ws, files0)

        # 1) Prologue BEGIN without undo snapshot must reject Path B with 409 ConflictError
        if str((seg0.get('selection') or {}).get('option_id') or '').upper() == 'BEGIN':
            with self.svc.store._locked():
                ir.update_playback(self.svc.store, seg0, 1, False, allow_catchup=True)
            # Re-check rejection (even if temporarily uncompleted or no undo)
            with self.assertRaises(rr.ConflictError):
                self.svc.interrupt_turn({
                    'request_id': 'int-prologue-fail',
                    'save_epoch': epoch0,
                    'base_revision': rev0,
                    'target_kind': 'committed',
                    'target_id': seg0['id'],
                    'cut_after_index': 0,
                    'action': '打断序章',
                })
            with self.svc.store._locked():
                tot0 = len(seg0.get('messages') or [])
                ir.update_playback(self.svc.store, seg0, tot0, True, allow_catchup=True)

        # 2) Commit a real move_player turn with 3 lines, leave playback at revealed=1 (uncompleted)
        st_m0, _, _ = __import__('save_store').load_bundle(self.ws)
        cur_loc0 = str(((st_m0.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        dest_loc = '市中心顶层公寓' if cur_loc0 != '市中心顶层公寓' else '徐家主宅'
        move_op = {'code': 'move_player', 'destination': dest_loc}
        fg_move = (
            f'[N] 推门步入{dest_loc}，室内灯光静谧。\n'
            '[A:徐志北] 我顺手把钥匙放回玄关大理石台上。\n'
            '[N] 未读后文：落地窗外夜风微凉。\n'
            '---DECISION---\n'
            'PROMPT: 接下来？\n'
            'A: 环视客厅\n'
            'B: 走到窗边\n'
            'C: 打开书房门'
        )
        seg_move = self._commit_real_turn(
            'turn-move-1',
            action=f'前往{dest_loc}',
            selection={'segment_id': seg0['id'], 'option_id': 'CUSTOM'},
            fg_text=fg_move,
            category='A',
            location=dest_loc,
            npc=None,
            operation=move_op,
            complete_playback=False,
        )
        with self.svc.store._locked():
            ir.update_playback(self.svc.store, seg_move, 1, False, allow_catchup=True)
        epoch1 = self.svc._save_epoch()
        rev1 = rr._revision(self.svc.store._files())

        # Stale base_revision must be rejected (BUG-16)
        with self.assertRaises(rr.ConflictError):
            self.svc.interrupt_turn({
                'request_id': 'int-pathb-stale',
                'save_epoch': epoch1,
                'base_revision': 'stale-rev-000',
                'target_kind': 'committed',
                'target_id': seg_move['id'],
                'cut_after_index': 0,
                'action': '刚进门我就停住脚步。',
            })

        # Valid Path B interrupt
        ires = self.svc.interrupt_turn({
            'request_id': 'int-pathb-follow',
            'save_epoch': epoch1,
            'base_revision': rev1,
            'target_kind': 'committed',
            'target_id': seg_move['id'],
            'cut_after_index': 0,
            'action': '刚出电梯我就改变主意，转身折返主宅。',
        })
        self.assertEqual(ires['status'], 're_settling_cut')
        self.assertEqual(ires['mode'], 'committed_rollback_cut')
        self.assertEqual(ires['kept_count'], 1)
        trunc_id = ires['task']['request_id']

        # Verify checkpoint base_revision match, single timestamp, and command=move_op (BUG-01, BUG-14)
        with self.svc.store._locked():
            jb = self.svc._read()['jobs'][trunc_id]
        self.assertEqual(jb['operation'], move_op)
        cp = ir.load_stage1_checkpoint(self.svc, trunc_id, jb)
        self.assertIsNotNone(cp)
        self.assertEqual(cp['base_audit']['snapshot_message_timestamp'], cp['base_audit']['outcome']['assistant']['messageTimestamp'])
        ctx = json.loads(self.svc._blob(trunc_id, '.context.json').read_bytes())
        self.assertEqual(ctx.get('command'), move_op)

        # Complete Stage 2 for truncated turn -> must commit & auto-dispatch int-pathb-follow!
        claimed = self.svc.claim({})
        self.assertEqual(claimed['task']['request_id'], trunc_id)
        lease = claimed['task']['lease']
        mat = self.svc.material(trunc_id, {
            'lease': lease, 'chat_id': 'c-pb', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        delivered = dict(mat['delivery'])
        delivered['user_message_timestamp'] = 1000
        outcome = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        res_trunc = self.svc.result(trunc_id, {
            'lease': lease,
            'text': self._build_dual_json(
                mat['stage1_checkpoint']['foreground_text'],
                category='A', location=dest_loc, npc=None, operation=move_op,
            ),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-pb', 'participant_id': 'agy_stage1',
                'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': delivered,
            },
            'timing': {'generation_ms': 0, 'settlement_ms': 15, 'preflight_ms': 0, 'generation_passes': 0, 'settlement_passes': 1},
        })
        self.assertEqual(res_trunc['task']['status'], 'committed')
        with self.svc.store._locked():
            follow_job = self.svc._read()['jobs'].get('int-pathb-follow')
        self.assertIsNotNone(follow_job)
        self.assertEqual(follow_job['status'], 'queued')

    # ---------------- BUG-06a, BUG-13, BUG-16 ----------------

    def test_preview_duplicate_409_and_late_stage2_interrupt_cut_race(self):
        import save_store
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)
        st_r, _, _ = save_store.load_bundle(self.ws, files)
        cur_loc = str(((st_r.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        cast_r = [h for h in save_store.HEROINES if str(((st_r.get('presence') or {}).get(h) or {}).get('location') or '') == cur_loc]
        spk = cast_r[0] if cast_r else None
        line1 = {'kind': 'dialogue', 'speaker': spk, 'text': '其实我早就知道你——'} if spk else {'kind': 'action', 'speaker': '徐志北', 'text': '我推开面前的茶盏。'}
        line2 = {'kind': 'dialogue', 'speaker': spk, 'text': '未读后文：后面不该出现的话。'} if spk else {'kind': 'narration', 'speaker': '', 'text': '未读后文：后面不该出现的话。'}
        fg_line1 = f'[D:{spk}] 其实我早就知道你——' if spk else '[A:徐志北] 我推开面前的茶盏。'
        fg_line2 = f'[D:{spk}] 未读后文：后面不该出现的话。' if spk else '[N] 未读后文：后面不该出现的话。'

        self.svc.create({
            'request_id': 'race-live-1',
            'base_revision': rev,
            'action': '试探一下当前局势',
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
        })
        claimed = self.svc.claim({})
        lease = claimed['task']['lease']
        mat = self.svc.material('race-live-1', {
            'lease': lease, 'chat_id': 'c-race', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        self.svc.stream_chunk('race-live-1', {
            'lease': lease,
            'stage': 'streaming',
            'revision': 1,
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '客厅灯光微暗。'},
                line1,
                line2,
            ],
        })

        # First interrupt succeeds
        r1 = self.svc.interrupt_turn({
            'request_id': 'race-follow-1',
            'save_epoch': epoch,
            'base_revision': rev,
            'target_kind': 'preview',
            'target_id': 'race-live-1',
            'cut_after_index': 1,
            'action': '我当场打断。',
        })
        self.assertEqual(r1['mode'], 'live_cut')

        # Duplicate preview interrupt must return 409 ConflictError (BUG-16)
        with self.assertRaises(rr.ConflictError):
            self.svc.interrupt_turn({
                'request_id': 'race-follow-dup',
                'save_epoch': epoch,
                'base_revision': rev,
                'target_kind': 'preview',
                'target_id': 'race-live-1',
                'cut_after_index': 0,
                'action': '重复打断',
            })

        # Force per_turn path (skip_stage2=False) and simulate late Stage-2 completion arriving AFTER interrupt_cut was set (BUG-13)
        with self.svc.store._locked():
            st_j = self.svc._read()
            st_j['jobs']['race-live-1']['skip_stage2'] = False
            self.svc._write(st_j)

        delivered = dict(mat['delivery'])
        delivered['user_message_timestamp'] = 1000
        outcome = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        full_fg = (
            '[N] 客厅灯光微暗。\n'
            f'{fg_line1}\n'
            f'{fg_line2}\n'
            '---DECISION---\nPROMPT: 下一步？\nA: 点头\nB: 询问\nC: 追问'
        )
        res = self.svc.result('race-live-1', {
            'lease': lease,
            'text': self._build_dual_json(full_fg, category='A', location=cur_loc, npc=spk),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-race', 'participant_id': 'agy_stage1',
                'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': delivered,
            },
            'timing': {'generation_ms': 20, 'settlement_ms': 20, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        self.assertTrue(res.get('interrupted_cut'))
        self.assertEqual(res['task']['status'], 'interrupted')
        re_task = res.get('re_settling_task')
        self.assertIsNotNone(re_task)
        # Verify re-settled checkpoint truncated index 2 ('未读后文')
        with self.svc.store._locked():
            re_job = self.svc._read()['jobs'][re_task['request_id']]
        re_cp = ir.load_stage1_checkpoint(self.svc, re_task['request_id'], re_job)
        self.assertIsNotNone(re_cp)
        self.assertNotIn('未读后文', re_cp['foreground_text'])
        self.assertEqual(len(re_cp['foreground_messages']), 2)

    # ---------------- BUG-06a (Worker post-Stage1 cancel) ----------------

    def test_worker_post_stage1_cancel_posts_interrupt_handled(self):
        import agy_story_worker as aw
        worker = aw.AgyStoryWorker.__new__(aw.AgyStoryWorker)
        worker.cfg = {
            'primary': {'model_id': 'gemini-4-neon-high', 'turn_timeout_seconds': 30},
            'session': {'policy': 'continuous', 'max_turns': 12},
            'settlement': {'protocol': 'openai', 'api_key': 'dummy', 'model_id': 'gpt-4o-mini'},
            'fusion': {},
            'voice_director': {'mode': 'off'},
        }
        worker.agy_bin = 'agy'
        worker.stop_event = __import__('threading').Event()
        worker.paused = False
        worker.last_error = ''
        worker.trigger_quota_refresh = lambda **kw: None
        ident = json.dumps(['ep1', 'sc1', '', 'gemini-4-neon-high', True, aw.compute_project_rules_digest()], ensure_ascii=False)
        worker.live_meta = {'save_epoch': 'ep1', 'interaction_scope': 'sc1', 'identity': ident, 'turn_count': 0, 'dirty': False, 'zone0_sha': 'z0', 'zone1_sha': 'z1'}

        class _FakeSession:
            conversation_id = 'conv-int'
            def is_alive(self): return True
            def close(self): pass
            def send_turn(self, prompt, **kw):
                return {
                    'text': '[N] 第一句。\n[D:沈知韫] 第二句。\n[D:沈知韫] 未读第三句。\n---DECISION---\nPROMPT: 接下来？\nA: a\nB: b\nC: c',
                    'duration_ms': 15,
                    'user_ts': 1000,
                    'assistant_ts': 2000,
                    'usage': {},
                }
        worker.session = _FakeSession()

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
                    'skip_stage2': False,
                    'input_text': '{}',
                    'delivery': {'version': 2, 'sources': []},
                    'settlement_spec': {'system_prompt': 'SYS', 'user_context': {}},
                }
            if path.endswith('/stream') and body.get('stage') == 'settling':
                # Simulate interrupt arriving right as Stage 1.5/2 starts!
                return {'ok': True, 'interrupt_requested': True, 'interrupt_cut_after': 1}
            return {'ok': True}

        worker._worker_http = _fake_http
        worker._execute_live_task({
            'request_id': 'wk-post-s1-int',
            'lease': 'lease-1',
            'save_epoch': 'ep1',
            'interaction_scope': 'sc1',
            'prefs_epoch': '',
        })
        res_posts = [b for p, b in posted if p.endswith('/result')]
        self.assertEqual(len(res_posts), 1)
        rb = res_posts[0]
        self.assertTrue(rb.get('interrupt_handled'))
        self.assertEqual(rb.get('status'), 'interrupted')
        self.assertTrue(rb.get('stage1_only'))
        self.assertEqual(len(rb.get('foreground_messages') or []), 2)

    # ---------------- BUG-06b, BUG-06c, BUG-16 ----------------

    def test_cluster_beat_interrupt_validation_atomicity_per_turn_beat6_and_operation(self):
        import save_store
        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)
        st_now, _, _ = save_store.load_bundle(self.ws, files)
        cur_loc = str(((st_now.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        cast_now = [h for h in save_store.HEROINES if str(((st_now.get('presence') or {}).get(h) or {}).get('location') or '') == cur_loc]
        spk_cl = cast_now[0] if cast_now else None

        def _push_beat(idx):
            msg2 = {'kind': 'dialogue', 'speaker': spk_cl, 'text': f'第{idx}拍未读后文。'} if spk_cl else {'kind': 'narration', 'speaker': '', 'text': f'第{idx}拍未读后文。'}
            _, b = scluster.append_beat(
                self.ws,
                save_epoch=epoch, base_revision=rev, location=cur_loc, cast=cast_now,
                last_committed_sequence=int(seg['sequence']),
                request_id=f'cl-b-{idx}',
                player_input=f'第{idx}拍。',
                selection={'segment_id': seg['id'], 'option_id': 'A'},
                provisional_cost=2, provisional_vigor=0,
                foreground_text='',
                messages=[
                    {'kind': 'narration', 'speaker': '', 'text': f'第{idx}拍第一句。'},
                    msg2,
                ],
                decision={'prompt': '?', 'options': [{'id': 'A', 'text': 'a'}, {'id': 'B', 'text': 'b'}, {'id': 'C', 'text': 'c'}]},
            )
            return b

        b1 = _push_beat(1)

        # 1) Stale base_revision rejected (BUG-16)
        with self.assertRaises(rr.ConflictError):
            self.svc.interrupt_turn({
                'request_id': 'int-cl-stale',
                'save_epoch': epoch, 'base_revision': 'bad-rev',
                'target_kind': 'cluster_beat', 'target_id': b1['id'],
                'cut_after_index': 0, 'action': '打断',
            })

        # 2) Failed follow_body validation (bad operation) MUST NOT truncate pending-cluster.json (BUG-06c)
        with self.assertRaises(rr.RoundError):
            self.svc.interrupt_turn({
                'request_id': 'int-cl-badop',
                'save_epoch': epoch, 'base_revision': rev,
                'target_kind': 'cluster_beat', 'target_id': b1['id'],
                'cut_after_index': 0,
                'action': '前往不存在的地点',
                'operation': {'code': 'move_player', 'destination': '不存在地点XYZ'},
            })
        cl_intact = scluster.load_cluster(self.ws, save_epoch=epoch)
        self.assertEqual(len(cl_intact['beats'][0]['messages']), 2)
        self.assertFalse(cl_intact['beats'][0]['interrupted'])

        # 3) At Beat 6 soft_limit (with move_player operation), interrupt triggers cluster_cut_seal & preserves operation (BUG-06b)
        for i in range(2, 7):
            b_last = _push_beat(i)
        dest_b6 = '市中心顶层公寓' if cur_loc != '市中心顶层公寓' else '徐家主宅'
        move_op = {'code': 'move_player', 'destination': dest_b6}
        ires6 = self.svc.interrupt_turn({
            'request_id': 'int-cl-beat6-move',
            'save_epoch': epoch, 'base_revision': rev,
            'target_kind': 'cluster_beat', 'target_id': b_last['id'],
            'cut_after_index': 0,
            'action': f'打断她并直接前往{dest_b6}',
            'operation': move_op,
        })
        self.assertEqual(ires6['mode'], 'cluster_cut_seal')
        seal_id = ires6['task']['request_id']
        with self.svc.store._locked():
            seal_job = self.svc._read()['jobs'][seal_id]
        self.assertEqual(seal_job['chained_interrupt_action']['operation'], move_op)

        # Complete seal Stage 2 -> chained follow-up job must be queued with move_op & interrupt_context!
        claimed = self.svc.claim({})
        lease = claimed['task']['lease']
        mat = self.svc.material(seal_id, {
            'lease': lease, 'chat_id': 'c-b6', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        delivered = dict(mat['delivery'])
        delivered['user_message_timestamp'] = 1000
        outcome = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        res_seal = self.svc.result(seal_id, {
            'lease': lease,
            'text': self._build_dual_json(mat['stage1_checkpoint']['foreground_text'], category='A', location=cur_loc, npc=spk_cl),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-b6', 'participant_id': 'agy_stage1',
                'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': delivered,
            },
            'timing': {'generation_ms': 0, 'settlement_ms': 15, 'preflight_ms': 0, 'generation_passes': 0, 'settlement_passes': 1},
        })
        self.assertEqual(res_seal['task']['status'], 'committed')
        with self.svc.store._locked():
            chained_jb = self.svc._read()['jobs'].get('int-cl-beat6-move')
        self.assertIsNotNone(chained_jb)
        self.assertEqual(chained_jb['status'], 'queued')
        self.assertEqual(chained_jb['operation'], move_op)
        self.assertEqual(chained_jb['interrupt_context']['cut_at_index'], 0)

    # ---------------- BUG-06d, BUG-06e ----------------

    def test_m2_frontend_js_contracts(self):
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        # Path B sets intentionalEpochSwitch = true and resets on error
        self.assertIn("const isCommittedRollback = (targetKind === 'committed');", js)
        self.assertIn('if (isCommittedRollback) intentionalEpochSwitch = true;', js)
        self.assertIn('if (isCommittedRollback) intentionalEpochSwitch = false;', js)
        # live_cut purges unread streamPreview & retainedPreview & clears earlyStreamPreview
        self.assertIn("if (targetKind === 'preview') {", js)
        self.assertIn('streamPreview.messages = streamPreview.messages.slice(0, keptCount);', js)
        self.assertIn('earlyStreamPreview = null;', js)
        # #playbackInterruptBtn hidden during BEGIN prologue without cluster/undo
        self.assertIn("const isPrologueSeg = Boolean(curTurn?.selection?.option_id === 'BEGIN');", js)
        self.assertIn('if (rev >= 1 && rev < tot && !(isPrologueSeg && !hasClusterOrUndo)) canInterrupt = true;', js)

    # ---------------- Gate 2 / Empirical Challenger Repair Iteration 1 Regressions ----------------

    def test_path_b_committed_interrupt_on_cluster_seal_preserves_provisional_cost_and_wager(self):
        import save_store
        import scale_wager as sw

        st, ly, rc = save_store.load_bundle(self.ws)
        cur_loc = str(((st.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        st.setdefault('presence', {}).setdefault('沈知韫', {})['location'] = cur_loc
        st.setdefault('intel', {})['leverage_charges'] = 1
        st.setdefault('intimate', {}).setdefault('host_phys', {})['vigor'] = 30
        st['panels']['系统宿主']['体力'] = 50
        save_store.save_bundle(self.ws, st, ly, rc)

        epoch = self.svc._save_epoch()
        files = self.svc.store._files()
        rev = rr._revision(files)
        seg = ir.segment(self.ws, files)

        bold_action = '我逼近半步，毫不掩饰地试探她的底线。'
        tk = self.svc.wager_roll({
            'save_epoch': epoch,
            'base_revision': rev,
            'action': bold_action,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            'selected_stakes': ['biz_leverage'],
        })['ticket']

        # Beat 1 (C, cost 8, with wager ticket) via cluster_stage1_only
        self.svc.create({
            'request_id': 'cs-pb-b1',
            'base_revision': rev,
            'action': bold_action,
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            'wager_id': tk['wager_id'],
        })
        c1 = self.svc.claim({})
        l1 = c1['task']['lease']
        m1 = self.svc.material('cs-pb-b1', {
            'lease': l1, 'chat_id': 'c-pb1', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        d1 = dict(m1['delivery']); d1['user_message_timestamp'] = 1000
        o1 = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        b1_res = self.svc.result('cs-pb-b1', {
            'lease': l1, 'cluster_stage1_only': True,
            'foreground_text': '[N] 气氛陡然紧绷。\n[D:沈知韫] 你想试探什么？\n---DECISION---\nPROMPT: 下一步？\nA: 停顿\nB: 询问\nC: 追问',
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-pb1', 'participant_id': 'agy_stage1',
                'outcome': o1, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': o1, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': d1,
            },
            'timing': {'generation_ms': 10, 'settlement_ms': 0, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        scluster.update_beat_playback(self.ws, epoch, b1_res['beat']['id'], 2, True, allow_catchup=True)

        # Beat 2 (C, cost 8) -> total provisional stamina = 16
        _, b2 = scluster.append_beat(
            self.ws,
            save_epoch=epoch, base_revision=rev, location=cur_loc, cast=['沈知韫'],
            last_committed_sequence=int(seg['sequence']),
            request_id='cs-pb-b2',
            player_input='我继续加压追问。',
            selection={'segment_id': b1_res['beat']['id'], 'option_id': 'C'},
            provisional_cost=8, provisional_vigor=0,
            foreground_text='',
            messages=[
                {'kind': 'narration', 'speaker': '', 'text': '她指尖微微收紧。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '未读后文：其实那天——'},
            ],
            decision={'prompt': '?', 'options': [{'id': 'A', 'text': 'a'}, {'id': 'B', 'text': 'b'}, {'id': 'C', 'text': 'c'}]},
        )
        # Leave Beat 2 uncompleted (revealed=1 of 2, completed=False) so sealed segment starts uncompleted!
        scluster.update_beat_playback(self.ws, epoch, b2['id'], 1, False, allow_catchup=True)

        # Seal cluster -> commit Stage 2, leaving sealed segment uncompleted (revealed=1, completed=False)
        seal_res = self.svc.seal_cluster({'save_epoch': epoch, 'reason': 'manual'})
        seal_id = seal_res['request_id']
        c_s = self.svc.claim({})
        l_s = c_s['task']['lease']
        m_s = self.svc.material(seal_id, {
            'lease': l_s, 'chat_id': 'c-pbs', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        d_s = dict(m_s['delivery']); d_s['user_message_timestamp'] = 1000
        o_s = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        res_s = self.svc.result(seal_id, {
            'lease': l_s,
            'text': self._build_dual_json(m_s['stage1_checkpoint']['foreground_text'], category='C', location=cur_loc, npc='沈知韫'),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-pbs', 'participant_id': 'agy_stage1',
                'outcome': o_s, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': o_s, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': d_s,
            },
            'timing': {'generation_ms': 0, 'settlement_ms': 15, 'preflight_ms': 0, 'generation_passes': 0, 'settlement_passes': 1},
        })
        self.assertEqual(res_s['task']['status'], 'committed')
        st_sealed, _, _ = save_store.load_bundle(self.ws)
        self.assertEqual(st_sealed['panels']['系统宿主']['体力'], 34)
        self.assertEqual(st_sealed['intel']['leverage_charges'], 0)

        sealed_seg = ir.segment(self.ws, self.svc.store._files())
        self.assertFalse(ir.playback(self.ws, sealed_seg)['completed'])
        epoch_s = self.svc._save_epoch()
        rev_s = rr._revision(self.svc.store._files())

        # Path B interrupt on the committed cluster_seal segment
        ires = self.svc.interrupt_turn({
            'request_id': 'int-cs-pb-follow',
            'save_epoch': epoch_s,
            'base_revision': rev_s,
            'target_kind': 'committed',
            'target_id': sealed_seg['id'],
            'cut_after_index': 0,
            'action': '我当场打断落印这一幕。',
        })
        self.assertEqual(ires['status'], 're_settling_cut')
        trunc_id = ires['task']['request_id']
        with self.svc.store._locked():
            trunc_job = self.svc._read()['jobs'][trunc_id]
        self.assertTrue(trunc_job.get('cluster_seal'))
        self.assertEqual(trunc_job['cost_preview']['total'], 16)
        self.assertEqual(trunc_job['wager_stakes']['biz_leverage_cost'], 1)

        # Complete Stage 2 on trunc_id -> must retain 16 stamina cost & 1 leverage charge deduction (NOT 0!)
        c_t = self.svc.claim({})
        l_t = c_t['task']['lease']
        m_t = self.svc.material(trunc_id, {
            'lease': l_t, 'chat_id': 'c-pbt', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        d_t = dict(m_t['delivery']); d_t['user_message_timestamp'] = 1000
        o_t = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        res_t = self.svc.result(trunc_id, {
            'lease': l_t,
            'text': self._build_dual_json(m_t['stage1_checkpoint']['foreground_text'], category='C', location=cur_loc, npc='沈知韫'),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-pbt', 'participant_id': 'agy_stage1',
                'outcome': o_t, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': o_t, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': d_t,
            },
            'timing': {'generation_ms': 0, 'settlement_ms': 15, 'preflight_ms': 0, 'generation_passes': 0, 'settlement_passes': 1},
        })
        self.assertEqual(res_t['task']['status'], 'committed')
        sealed_trunc_seg = ir.segment(self.ws, self.svc.store._files())
        self.assertEqual((sealed_trunc_seg.get('cost') or {}).get('total'), 16)
        st_final, _, _ = save_store.load_bundle(self.ws)
        # 50 - 16 (truncated cluster_seal) - 8 (reserved by chained follow-up 'int-cs-pb-follow') = 26
        self.assertEqual(st_final['panels']['系统宿主']['体力'], 26)
        self.assertEqual(st_final['intel']['leverage_charges'], 0)
        import story_progression as sp
        sp.cancel(self.svc, 'int-cs-pb-follow')
        st_after_cancel, _, _ = save_store.load_bundle(self.ws)
        self.assertEqual(st_after_cancel['panels']['系统宿主']['体力'], 34)

    def test_handle_result_interrupt_cut_on_wagered_per_turn_preserves_stakes_and_verdict(self):
        import save_store
        import story_progression as sp

        ir.save_story_prefs(self.ws, {'settlement_cadence': 'per_turn'})
        st, ly, rc = save_store.load_bundle(self.ws)
        cur_loc = str(((st.get('presence') or {}).get('徐志北') or {}).get('location') or '徐家主宅')
        st.setdefault('presence', {}).setdefault('沈知韫', {})['location'] = cur_loc
        st.setdefault('intel', {})['leverage_charges'] = 1
        st.setdefault('intimate', {}).setdefault('host_phys', {})['vigor'] = 30
        st['panels']['系统宿主']['体力'] = 50
        save_store.save_bundle(self.ws, st, ly, rc)

        epoch = self.svc._save_epoch()
        rev = rr._revision(self.svc.store._files())
        seg = ir.segment(self.ws, self.svc.store._files())

        bold_action = '我逼近半步，毫不掩饰地试探她的底线。'
        tk = self.svc.wager_roll({
            'save_epoch': epoch,
            'base_revision': rev,
            'action': bold_action,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            'selected_stakes': ['biz_leverage', 'vigor_push'],
        })['ticket']

        sp.create(self.svc, {
            'request_id': 'wager-pt-race-1',
            'base_revision': rev,
            'action': bold_action,
            'entry_mode': ir.MODE,
            'save_epoch': epoch,
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            'wager_id': tk['wager_id'],
        })
        claimed = self.svc.claim({})
        lease = claimed['task']['lease']
        mat = self.svc.material('wager-pt-race-1', {
            'lease': lease, 'chat_id': 'c-wpt', 'participant_id': 'agy_stage1',
            'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
        })
        self.svc.stream_chunk('wager-pt-race-1', {
            'lease': lease, 'stage': 'streaming', 'revision': 1,
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '客厅灯光微暗。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '其实我早就知道你——'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '未读后文：后面不该出现的话。'},
            ],
        })
        self.svc.interrupt_turn({
            'request_id': 'wager-pt-follow-1',
            'save_epoch': epoch, 'base_revision': rev,
            'target_kind': 'preview', 'target_id': 'wager-pt-race-1',
            'cut_after_index': 1, 'action': '我当场打断她。',
        })

        delivered = dict(mat['delivery']); delivered['user_message_timestamp'] = 1000
        outcome = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
        full_fg = (
            '[N] 客厅灯光微暗。\n'
            '[D:沈知韫] 其实我早就知道你——\n'
            '[D:沈知韫] 未读后文：后面不该出现的话。\n'
            '---DECISION---\nPROMPT: 下一步？\nA: 点头\nB: 询问\nC: 追问'
        )
        res = self.svc.result('wager-pt-race-1', {
            'lease': lease,
            'text': self._build_dual_json(full_fg, category='C', location=cur_loc, npc='沈知韫'),
            'conversation_audit': {
                'api': 'agy_local_worker', 'chat_id': 'c-wpt', 'participant_id': 'agy_stage1',
                'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tools': [],
                'read_passes': [{'outcome': outcome, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                'delivery': delivered,
            },
            'timing': {'generation_ms': 20, 'settlement_ms': 20, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
        })
        self.assertTrue(res.get('interrupted_cut'))
        re_task = res.get('re_settling_task')
        self.assertIsNotNone(re_task)
        trunc_id = re_task['request_id']
        with self.svc.store._locked():
            jb_trunc = self.svc._read()['jobs'][trunc_id]
        self.assertEqual(jb_trunc['wager_stakes']['biz_leverage_cost'], 1)
        self.assertEqual(jb_trunc['wager_stakes']['vigor_cost'], 8)
        st_mid, _, _ = save_store.load_bundle(self.ws)
        self.assertEqual(st_mid['intel']['leverage_charges'], 0)
        self.assertEqual(st_mid['intimate']['host_phys']['vigor'], 22)
        ctx_trunc = json.loads(self.svc._blob(trunc_id, '.context.json').read_bytes())
        self.assertEqual((ctx_trunc.get('pre_turn_verdict') or {}).get('wager_id'), tk['wager_id'])


if __name__ == '__main__':
    unittest.main()

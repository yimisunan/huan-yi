"""Focused tests for Stage 1 session continuity (A + B1) and B2 Eavesdrop-Leak Guard."""

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import agy_story_worker as aw
import injection_core as ic
import interaction_runtime as ir
import save_store
import story_compiler as sc
import story_progression as sp
import 存档开局随机盲盒 as opening
from story_service import StoryService


REPO_ROOT = Path(__file__).resolve().parents[2]


def _copy_isolated_workspace(tmp_dir: Path) -> Path:
    ws = tmp_dir / 'ws'
    ws.mkdir(parents=True, exist_ok=True)
    for rel in (
        'txt文件',
        '知识库',
        'injection_core.py',
        'relationship_query.py',
        'save_store.py',
        'round_runtime.py',
        'story_progression.py',
        'interaction_runtime.py',
        'story_compiler.py',
        'story_service.py',
        'scene_cluster.py',
        'micro_interaction.py',
        'scale_wager.py',
        '存档清理器.py',
        '存档开局随机盲盒.py',
    ):
        src = REPO_ROOT / rel
        dst = ws / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns('.story-reading', '__pycache__'))
        elif src.is_file():
            shutil.copy2(src, dst)
    (ws / '存档').mkdir(exist_ok=True)
    (ws / '.round-runtime').mkdir(exist_ok=True)
    return ws


class _FakeAliveSession:
    def __init__(self, cid='conv-alive-1'):
        self.conversation_id = cid
        self.closed = False

    def is_alive(self):
        return not self.closed

    def close(self):
        self.closed = True


class _DummyWorker:
    """Lightweight AgyStoryWorker harness bound to real session rotation & privacy guard methods."""

    def __init__(self, max_turns=8):
        self.cfg = {
            'primary': {
                'model_id': 'gemini-4-neon-high',
                'include_project_rules': False,
                'project_rule_exclude': [],
            },
            'session': {
                'policy': 'continuous',
                'max_turns': max_turns,
            },
            'settlement': {
                'protocol': 'antigravity',
            },
        }
        self.session = _FakeAliveSession()
        self.stage2_session = None
        self.stage2_meta = {'model_id': '', 'sys_sha': '', 'turns': 0}
        self.live_meta = {
            'identity': '',
            'save_epoch': 'ep-1',
            'interaction_scope': 'scope-main',
            'session_nonce': '',
            'zone0_sha': 'z0',
            'zone1_sha': 'z1',
            'turn_count': 1,
            'generation': 1,
            'reset_reason': '',
            'last_committed_seq': 1,
            'last_tail_hook': '上一幕尾句',
            'last_tail_hook_witnesses': None,
            'zone1_flags': {'vig': False, 'intl': False, 'info_gap': False},
            'injected_refs': ['r1'],
            'injected_guides': ['g1'],
            'memory_fps': ['fp1'],
            'state_hashes': {'scope': 'scope-main'},
            'private_witness_set': None,
            'pending_rollover': False,
            'dirty': False,
        }
        self.live_meta['identity'] = json.dumps(
            ['ep-1', 'scope-main', 'prefs-1', 'gemini-4-neon-high', False, ''],
            ensure_ascii=False,
        )

    _close_stage2_session = aw.AgyStoryWorker._close_stage2_session
    _reset_session = aw.AgyStoryWorker._reset_session
    _merge_privacy_guard = aw.AgyStoryWorker._merge_privacy_guard
    _can_forward_tail_hook = aw.AgyStoryWorker._can_forward_tail_hook
    _record_tail_hook = aw.AgyStoryWorker._record_tail_hook
    _ensure_session_for_task = aw.AgyStoryWorker._ensure_session_for_task


class SessionContinuityAndEavesdropGuardTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix='tmp_sess_cont_')
        self.ws = _copy_isolated_workspace(Path(self._td.name))
        opening.initialize_prologue(self.ws, 'init-sess', scenario_id='zhiyun_sunday_noon')
        self.svc = StoryService(self.ws)
        self.svc.start()

    def tearDown(self):
        self._td.cleanup()

    def _prepare_job(self, req_id: str, action: str = '顺手替她倒一杯温茶'):
        st_data = self.svc._read()
        for k in list((st_data.get('jobs') or {}).keys()):
            st_data['jobs'].pop(k, None)
        self.svc._write(st_data)
        row = ir.segment(self.svc.store.root, self.svc.store._files())
        if row:
            pb = ir.playback(self.svc.store.root, row)
            if not pb.get('completed'):
                total = len(row.get('messages') or [])
                start = max(1, int(pb.get('revealed') or 0) + 1)
                for step in range(start, total + 1):
                    ir.update_playback(self.svc.store, row, step, False)
                ir.update_playback(self.svc.store, row, total, True)
        snap = self.svc.interaction_snapshot()
        sp.create(self.svc, {
            'request_id': req_id,
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'action': action,
            'entry_mode': ir.MODE,
            'operation': None,
            'selection': {'segment_id': (row or {}).get('id', ''), 'option_id': 'CUSTOM'},
            'model_key': None,
        })
        claimed = self.svc.claim()
        task = claimed['task']
        job = self.svc._read()['jobs'][req_id]
        return task, job

    # ------------------------------------------------------------------
    # 1. room_actors() canonical ordering & injection_core persistence
    # ------------------------------------------------------------------
    def test_01_room_actors_canonical_order_and_persistence(self):
        cast = ['沈知韫', '苏婉青']
        a1 = save_store.room_actors({'present_actors': ['沈知韫', '苏婉青'], 'room_confirmed': True}, cast)
        a2 = save_store.room_actors({'present_actors': ['苏婉青', '沈知韫'], 'room_confirmed': True}, cast)
        self.assertEqual(a1, ['沈知韫', '苏婉青'])
        self.assertEqual(a2, ['沈知韫', '苏婉青'])
        self.assertEqual(
            save_store.room_actors({'present_actors': [], 'room_confirmed': True}, cast),
            [],
        )
        self.assertEqual(
            save_store.room_actors({'present_actors': [], 'room_confirmed': False}, cast),
            ['沈知韫', '苏婉青'],
        )

        st, layers, _ = save_store.load_bundle(self.ws)
        st['location'] = '徐家主宅'
        st['presence']['徐志北']['location'] = '徐家主宅'
        st['presence']['沈知韫']['location'] = '徐家主宅'
        st['presence']['苏婉青']['location'] = '徐家主宅'
        st['presence']['徐念薇']['location'] = '大学'
        ic.advance_intimate_state(
            st,
            {},
            active_cast=['沈知韫', '苏婉青'],
            building_cast=['沈知韫', '苏婉青'],
            scene_state={'present_actors': ['苏婉青', '沈知韫'], 'privacy': 'open_public', 'sub_location': '餐厅'},
        )
        self.assertEqual(st['intimate']['present_actors'], ['沈知韫', '苏婉青'])

    # ------------------------------------------------------------------
    # 2. info_gap frozen in zone1_flags + one-shot Zone 2 delta backfill
    # ------------------------------------------------------------------
    def test_02_info_gap_frozen_in_zone1_and_zone2_backfill(self):
        st, ly, _ = save_store.load_bundle(self.ws)
        st['location'] = '公司'
        st['presence']['徐志北']['location'] = '公司'
        st['presence']['沈知韫']['location'] = '公司'
        st['presence']['苏婉青']['location'] = '市中心顶层公寓'
        st['presence']['徐念薇']['location'] = '大学'
        st['intimate'].update({
            'sub_location': '顶层董事长办公室',
            'privacy': 'locked_private',
            'present_actors': ['沈知韫'],
            'room_confirmed': True,
            'scene_active': False,
        })
        save_store.save_bundle(self.ws, st, ly)
        task1, job1 = self._prepare_job('ig-1', '先帮她把桌面茶杯收好')
        mat1 = ir.material_delivery_v2(
            self.svc, 'ig-1', job1, 'chat-ig', 'agy_stage1',
            options={'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True},
        )
        z0_1 = mat1['zone0_sha256']
        z1_1 = mat1['zone1_sha256']
        flags_1 = mat1['session_meta']['zone1_flags']
        self.assertIn('info_gap', flags_1)
        self.assertNotIn('当前房间知情范围为', mat1['zone1_scene'])
        delta1 = json.loads(mat1['input_text'])
        self.assertIn('room_scope', delta1)
        self.assertEqual(delta1['room_scope']['in_room'], ['沈知韫'])

        # Force frozen info_gap=False on an existing session, then trigger keyword in player input
        # -> Zone 1 SHA MUST stay identical, while Zone 2 backfills info_gap_rule once.
        flags_false = dict(flags_1, info_gap=False)
        st_b, ly_b, _ = save_store.load_bundle(self.ws)
        z1_false = sc.build_zone1_scene(
            self.ws, ir.view(self.svc.store, self.svc.store._files()), ['沈知韫'], (),
            memory_text='', extra_text='', mode='dual_stream_v2', protagonist_style='natural',
            frozen_flags=flags_false,
        )
        z1_false_sha = ir.rr._digest(z1_false.encode('utf-8'))

        task2, job2 = self._prepare_job('ig-2', '随口问起集团并购案和家业近况')
        mat2 = ir.material_delivery_v2(
            self.svc, 'ig-2', job2, 'chat-ig', 'agy_stage1',
            options={
                'protocol_mode': 'dual_stream_v2',
                'is_fresh_session': False,
                'last_committed_sequence': 1,
                'synced_zone0_sha256': z0_1,
                'synced_zone1_sha256': z1_false_sha,
                'synced_zone1_flags': flags_false,
                'prev_state_hashes': mat1['session_meta']['state_hashes'],
            },
        )
        self.assertEqual(mat2['zone1_sha256'], z1_false_sha)
        self.assertFalse(mat2['include_full_anchor'])
        delta2 = json.loads(mat2['input_text'])
        self.assertIn('info_gap_rule', delta2)
        self.assertIn('info_gap', mat2['session_meta']['injected_guides'])

        # Next turn with 'info_gap' already in injected_guides: MUST NOT repeat info_gap_rule
        task3, job3 = self._prepare_job('ig-3', '再提一句集团资产')
        mat3 = ir.material_delivery_v2(
            self.svc, 'ig-3', job3, 'chat-ig', 'agy_stage1',
            options={
                'protocol_mode': 'dual_stream_v2',
                'is_fresh_session': False,
                'last_committed_sequence': 1,
                'synced_zone0_sha256': z0_1,
                'synced_zone1_sha256': z1_false_sha,
                'synced_zone1_flags': flags_false,
                'injected_guides': mat2['session_meta']['injected_guides'],
                'prev_state_hashes': mat2['session_meta']['state_hashes'],
            },
        )
        self.assertEqual(mat3['zone1_sha256'], z1_false_sha)
        delta3 = json.loads(mat3['input_text'])
        self.assertNotIn('info_gap_rule', delta3)

    # ------------------------------------------------------------------
    # 3. Same-location room moves, lock flips, and intimate transition keep Zone 1 & scope stable
    # ------------------------------------------------------------------
    def test_03_same_house_room_moves_lock_and_intimate_keep_zone1_and_scope(self):
        st, ly, _ = save_store.load_bundle(self.ws)
        st['location'] = '徐家主宅'
        st['presence']['徐志北']['location'] = '徐家主宅'
        st['presence']['沈知韫']['location'] = '徐家主宅'
        st['presence']['苏婉青']['location'] = '徐家主宅'
        st['presence']['徐念薇']['location'] = '大学'
        st['intimate'].update({
            'sub_location': '正厅',
            'privacy': 'open_public',
            'present_actors': ['沈知韫', '苏婉青'],
            'room_confirmed': True,
            'scene_active': False,
        })
        save_store.save_bundle(self.ws, st, ly)

        t1, j1 = self._prepare_job('mh-1', '在正厅陪两人喝茶寒暄')
        self.assertEqual(t1['room_actors'], ['沈知韫', '苏婉青'])
        mat1 = ir.material_delivery_v2(
            self.svc, 'mh-1', j1, 'chat-mh', 'agy_stage1',
            options={'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True},
        )
        base_scope = t1['interaction_scope']
        z0 = mat1['zone0_sha256']
        z1 = mat1['zone1_sha256']
        flags = mat1['session_meta']['zone1_flags']
        hashes = mat1['session_meta']['state_hashes']
        guides = mat1['session_meta']['injected_guides']

        # Sequence mirroring seq 20 -> 22 -> 23 -> 24 + lock + intimate transition
        steps = [
            ('mh-2', '二楼廊口', 'semi_open', ['沈知韫'], False, '留在廊口把热姜茶递给沈知韫', ['苏婉青']),
            ('mh-3', '一楼正厅', 'open_public', ['苏婉青'], False, '回一楼正厅陪苏婉青续茶', ['沈知韫']),
            ('mh-4', '餐厅', 'open_public', ['苏婉青', '沈知韫'], False, '迎到餐厅主位替两人拉开餐椅', []),
            ('mh-5', '东侧偏厅', 'locked_private', ['苏婉青'], True, '在偏厅轻拥苏婉青贴近低语', ['沈知韫']),
        ]
        for rid, sub, priv, actors, active, text, expected_off in steps:
            st, ly, _ = save_store.load_bundle(self.ws)
            st['intimate'].update({
                'sub_location': sub,
                'privacy': priv,
                'present_actors': actors,
                'room_confirmed': True,
                'scene_active': active,
            })
            save_store.save_bundle(self.ws, st, ly)
            tk, jb = self._prepare_job(rid, text)
            self.assertEqual(tk['interaction_scope'], base_scope, f'scope churned at {rid}')
            mat = ir.material_delivery_v2(
                self.svc, rid, jb, 'chat-mh', 'agy_stage1',
                options={
                    'protocol_mode': 'dual_stream_v2',
                    'is_fresh_session': False,
                    'last_committed_sequence': 1,
                    'synced_zone0_sha256': z0,
                    'synced_zone1_sha256': z1,
                    'synced_zone1_flags': flags,
                    'injected_guides': guides,
                    'prev_state_hashes': hashes,
                },
            )
            self.assertEqual(mat['zone1_sha256'], z1, f'Zone 1 SHA changed at {rid}')
            self.assertFalse(mat['include_full_anchor'], f'Unexpected full anchor at {rid}')
            delta = json.loads(mat['input_text'])
            rs = delta['room_scope']
            self.assertEqual(rs['sub_location'], sub)
            self.assertEqual(rs['privacy'], save_store.PRIVACY_LABELS[priv])
            if expected_off:
                self.assertEqual(rs['other_room_same_building'], expected_off)
                self.assertIn(expected_off[0], rs['witness_rule'])
            else:
                self.assertNotIn('other_room_same_building', rs)
            if active:
                self.assertIn('intimate_craft_guide', delta)
                self.assertIn('intimate', mat['session_meta']['injected_guides'])
                self.assertTrue(mat['session_meta']['privacy_guard']['sensitive'])
                self.assertEqual(mat['session_meta']['privacy_guard']['witnesses'], ['苏婉青'])
            guides = mat['session_meta']['injected_guides']
            hashes = mat['session_meta']['state_hashes']

    # ------------------------------------------------------------------
    # 4. B2 Eavesdrop-Leak Guard matrix & semantic boundary checks
    # ------------------------------------------------------------------
    def test_04_b2_privacy_guard_meta_and_semantic_boundaries(self):
        base_st = {
            'location': '徐家主宅',
            'cast': ['沈知韫', '苏婉青'],
            'intimate': {
                'privacy': 'semi_open',
                'scene_active': False,
                'present_actors': ['苏婉青'],
                'room_confirmed': True,
            },
        }
        # Normal unlock/open-door wording MUST NOT false-positive as lock_cue
        g_open = ir.build_privacy_guard_meta(
            base_st,
            text='听见车声渐近，顺势起身拧开黄铜门锁、推开半扇偏厅门散散茶雾，并未反锁',
        )
        self.assertFalse(g_open['sensitive'])

        # Everyday same-house split-room tea/chat MUST NOT trigger
        g_tea = ir.build_privacy_guard_meta(
            base_st,
            text='留在廊口接过热姜茶递给她，叮嘱她趁热暖身歇脚',
        )
        self.assertFalse(g_tea['sensitive'])

        # Unspoken player inner monologue, multi-char negation, and benign '秘密' MUST NOT false-positive
        for benign_txt in (
            '（心底暗忖：真想背着母亲吻她、搂腰把门反锁，可现在不行）压住燥热，替她续上一盏热茶',
            '千万不要反锁门，免得母亲起疑，顺手把茶杯摆好',
            '没有把门锁上，只是虚掩着聊起大哥在外面的商业秘密',
        ):
            g_b = ir.build_privacy_guard_meta(base_st, text=benign_txt)
            self.assertFalse(g_b['sensitive'], f'False positive on benign text: {benign_txt}')

        # Covert whisper with off-room actor present MUST trigger and scope witnesses to in-room actor
        g_cov = ir.build_privacy_guard_meta(
            base_st,
            text='压低声音背着母亲悄悄告诉苏婉青刚才在书房发现的事',
        )
        self.assertTrue(g_cov['sensitive'])
        self.assertEqual(g_cov['witnesses'], ['苏婉青'])

        # Inspect deployed spycam MUST scope witnesses to empty list (host-only)
        g_cam = ir.build_privacy_guard_meta(
            base_st,
            text='拿出手机查看书房隐蔽镜头回放',
            op={'code': 'inspect_deployed', 'item_id': 'ITEM-010'},
        )
        self.assertTrue(g_cam['sensitive'])
        self.assertEqual(g_cam['witnesses'], [])

        # Under-cover / semi-open secret touch with session_participants=['苏婉青'] while both in room
        st_sneak = copy.deepcopy(base_st)
        st_sneak['intimate'].update({
            'privacy': 'under_cover',
            'scene_active': True,
            'present_actors': ['沈知韫', '苏婉青'],
            'session_participants': ['苏婉青'],
        })
        g_sneak = ir.build_privacy_guard_meta(st_sneak, text='在桌布下轻轻摩挲她的脚踝')
        self.assertTrue(g_sneak['sensitive'])
        self.assertEqual(g_sneak['witnesses'], ['苏婉青'])

        # Post-turn shame_events resolution with locked_private transition
        g_res = ir.build_privacy_guard_meta(
            base_st,
            text='顺手合上房门',
            resolution={
                'scene_state': {'privacy': 'locked_private'},
                'events': [{'group': 'shame_events', 'target': '苏婉青', 'tags': ['轻触试探']}],
            },
        )
        self.assertTrue(g_res['sensitive'])
        self.assertEqual(g_res['witnesses'], ['苏婉青'])

    def test_05_worker_eavesdrop_guard_rotation_matrix(self):
        def _task(room):
            return {
                'save_epoch': 'ep-1',
                'interaction_scope': 'scope-main',
                'prefs_epoch': 'prefs-1',
                'session_nonce': '',
                'room_actors': room,
                'cluster_pending': False,
            }

        # Case A: Single-heroine locked private -> reopen door with same heroine -> NO reset
        w1 = _DummyWorker()
        w1._merge_privacy_guard({'sensitive': True, 'witnesses': ['苏婉青']})
        self.assertFalse(w1._ensure_session_for_task(_task(['苏婉青'])))
        self.assertEqual(w1.live_meta['generation'], 1)

        # Case B: Private with 苏婉青 -> go to empty room (stays tainted, no reset) -> meet 沈知韫 -> MUST reset without tail hook
        self.assertFalse(w1._ensure_session_for_task(_task([])))
        self.assertEqual(w1.live_meta['private_witness_set'], {'苏婉青'})
        self.assertTrue(w1._ensure_session_for_task(_task(['沈知韫'])))
        self.assertEqual(w1.live_meta['generation'], 2)
        self.assertIn('防串听', w1.live_meta['reset_reason'])
        self.assertEqual(w1.live_meta['last_tail_hook'], '')
        self.assertIsNone(w1.live_meta['private_witness_set'])

        # Case C: 3P private with [沈知韫, 苏婉青] -> both together OR single subset -> NO reset
        w2 = _DummyWorker()
        w2._merge_privacy_guard({'sensitive': True, 'witnesses': ['沈知韫', '苏婉青']})
        self.assertFalse(w2._ensure_session_for_task(_task(['沈知韫', '苏婉青'])))
        self.assertFalse(w2._ensure_session_for_task(_task(['苏婉青'])))
        # Then 徐念薇 enters -> MUST reset
        self.assertTrue(w2._ensure_session_for_task(_task(['苏婉青', '徐念薇'])))
        self.assertIn('防串听', w2.live_meta['reset_reason'])

        # Case D: Spycam inspect (witnesses=[]) -> second empty-room inspect OK -> meeting any heroine MUST reset
        w3 = _DummyWorker()
        w3._merge_privacy_guard({'sensitive': True, 'witnesses': []})
        self.assertFalse(w3._ensure_session_for_task(_task([])))
        self.assertTrue(w3._ensure_session_for_task(_task(['苏婉青'])))
        self.assertIn('防串听', w3.live_meta['reset_reason'])

        # Case E: Dirty/dead process cold restart clears stale turn_count, private_witness_set, and blocks tainted tail hook
        w4 = _DummyWorker()
        w4.live_meta['turn_count'] = 6
        w4.live_meta['private_witness_set'] = {'苏婉青'}
        w4.live_meta['last_tail_hook'] = '私密尾句不应泄漏给沈知韫'
        w4.session.close()
        self.assertTrue(w4._ensure_session_for_task(_task(['沈知韫'])))
        self.assertEqual(w4.live_meta['turn_count'], 0)
        self.assertIsNone(w4.live_meta['private_witness_set'])
        self.assertEqual(w4.live_meta['last_tail_hook'], '')
        self.assertEqual(w4.live_meta['injected_guides'], [])

    # ------------------------------------------------------------------
    # 5. single_prefix_v2 backward compatibility
    # ------------------------------------------------------------------
    def test_06_single_prefix_v2_compatibility(self):
        st, ly, _ = save_store.load_bundle(self.ws)
        st['location'] = '公司'
        st['presence']['徐志北']['location'] = '公司'
        st['presence']['沈知韫']['location'] = '公司'
        st['presence']['苏婉青']['location'] = '市中心顶层公寓'
        st['presence']['徐念薇']['location'] = '大学'
        st['intimate'].update({
            'sub_location': '办公室',
            'privacy': 'semi_open',
            'present_actors': ['沈知韫'],
            'room_confirmed': True,
            'scene_active': False,
        })
        save_store.save_bundle(self.ws, st, ly)
        _, job1 = self._prepare_job('sp2-1', '温和询问她是否累了')
        mat = ir.material_delivery_v2(
            self.svc, 'sp2-1', job1, 'chat-sp2', 'part-sp2',
            options={'protocol_mode': 'single_prefix_v2', 'is_fresh_session': True},
        )
        self.assertNotIn('当前房间知情范围为', mat['zone1_scene'])
        delta = json.loads(mat['input_text'])
        self.assertIn('room_scope', delta)
        self.assertEqual(delta['room_scope']['in_room'], ['沈知韫'])

    def test_07_post_turn_privacy_guard_reads_committed_state_and_assembled_resolution(self):
        st, ly, _ = save_store.load_bundle(self.ws)
        st['location'] = '徐家主宅'
        st['presence']['徐志北']['location'] = '徐家主宅'
        st['presence']['沈知韫']['location'] = '徐家主宅'
        st['presence']['苏婉青']['location'] = '徐家主宅'
        st['presence']['徐念薇']['location'] = '大学'
        st['intimate'].update({
            'sub_location': '东侧偏厅',
            'privacy': 'locked_private',
            'present_actors': ['苏婉青'],
            'room_confirmed': True,
            'scene_active': False,
        })
        save_store.save_bundle(self.ws, st, ly)
        _, _ = self._prepare_job('pg-post-1', '顺手合上偏厅窗扇并锁紧门')
        # Simulate assembled resolution persisted right before commit
        self.svc._blob('pg-post-1', '.assembled.json').write_text(
            json.dumps({
                'resolution': {
                    'scene_state': {'privacy': 'locked_private', 'present_actors': ['苏婉青']},
                    'events': [{'group': 'shame_events', 'target': '苏婉青', 'tags': ['羞耻试探']}],
                }
            }, ensure_ascii=False),
            encoding='utf-8',
        )
        pg = self.svc._post_turn_privacy_guard('pg-post-1', self.svc.store._files(), text='顺手合上偏厅窗扇并锁紧门')
        self.assertIsInstance(pg, dict)
        self.assertTrue(pg['sensitive'])
        self.assertEqual(pg['witnesses'], ['苏婉青'])

    def test_08_adversarial_tail_hook_witness_isolation_and_missing_room_fallback(self):
        def _task(room=None):
            t = {
                'save_epoch': 'ep-1',
                'interaction_scope': 'scope-main',
                'prefs_epoch': 'prefs-1',
                'session_nonce': '',
                'cluster_pending': False,
            }
            if room is not None:
                t['room_actors'] = room
            return t

        # 1) After cluster_seal blind rollover with keep_tail_hook=True, tail hook stays restricted to 苏婉青
        w = _DummyWorker()
        w._merge_privacy_guard({'sensitive': True, 'witnesses': ['苏婉青']})
        w._record_tail_hook('苏婉青贴近低声道：“别让母亲知道。”', ['苏婉青'])
        w._reset_session('已于落印安全边界完成防漂移切窗', keep_tail_hook=True)
        self.assertIsNone(w.live_meta['private_witness_set'])
        self.assertEqual(w.live_meta['last_tail_hook_witnesses'], {'苏婉青'})
        # Same witness -> allowed to forward continuity_hook
        self.assertTrue(w._can_forward_tail_hook(_task(['苏婉青'])))
        # Unseen listener 沈知韫 -> MUST block continuity_hook and clear on cold start
        self.assertFalse(w._can_forward_tail_hook(_task(['沈知韫'])))
        self.assertFalse(w._can_forward_tail_hook(_task(['沈知韫', '苏婉青'])))
        self.assertTrue(w._ensure_session_for_task(_task(['沈知韫'])))
        self.assertEqual(w.live_meta['last_tail_hook'], '')
        self.assertIsNone(w.live_meta['last_tail_hook_witnesses'])

        # 2) Non-private max_turns rollover from 二楼廊口(沈知韫) -> 一楼正厅(苏婉青) MUST NOT leak corridor tail hook
        w2 = _DummyWorker(max_turns=2)
        w2.live_meta['turn_count'] = 2
        w2._record_tail_hook('沈知韫轻声道：“把这碗姜茶放门口就行。”', ['沈知韫'])
        self.assertTrue(w2._ensure_session_for_task(_task(['苏婉青'])))
        self.assertIn('防漂移自动切窗上限', w2.live_meta['reset_reason'])
        self.assertFalse(w2._can_forward_tail_hook(_task(['苏婉青'])))
        self.assertTrue(w2._can_forward_tail_hook(_task(['沈知韫'])))

        # 3) Missing room_actors key when tainted MUST conservatively rotate (unlike explicit empty room [])
        w3 = _DummyWorker()
        w3._merge_privacy_guard({'sensitive': True, 'witnesses': ['苏婉青']})
        self.assertFalse(w3._ensure_session_for_task(_task([])))
        self.assertTrue(w3._ensure_session_for_task(_task(None)))
        self.assertIn('防串听', w3.live_meta['reset_reason'])


if __name__ == '__main__':
    unittest.main()

import copy
import errno
import fcntl
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import interaction_runtime as ir
import micro_interaction as mi
import round_runtime as rr
import save_store
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp
from story_service import StoryService


def _load_mod(filename, mod_name):
    spec = importlib.util.spec_from_file_location(mod_name, ROOT / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cleaner = _load_mod('存档清理器.py', 'phase1b_cleaner')
opening = _load_mod('存档开局随机盲盒.py', 'phase1b_opening')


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
        src = ROOT / rel
        dst = ws / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore_patterns=shutil.ignore_patterns('.story-reading', '__pycache__')) if False else shutil.copytree(src, dst, ignore=shutil.ignore_patterns('.story-reading', '__pycache__'))
        elif src.is_file():
            shutil.copy2(src, dst)
    return ws


def _complete_playback(svc, ws):
    seg = ir.segment(ws, svc.store._files())
    total = len(seg['messages'])
    ep = svc._save_epoch()
    for r in range(1, total + 1):
        svc.playback_progress({'save_epoch': ep, 'segment_id': seg['id'], 'revealed': r, 'completed': False})
    svc.playback_progress({'save_epoch': ep, 'segment_id': seg['id'], 'revealed': total, 'completed': True})
    return seg


def _submit_simple_turn(svc, ws, req_id, text='我顺势倒茶继续聊了几句。', *, messages=None, fact='日常交谈推进。', anchor_ops=None, cluster_seal=False, time_str='12:15'):
    seg = _complete_playback(svc, ws)
    files = svc.store._files()
    rev = rr._revision(files)
    st_pre, _, _ = save_store.load_bundle(ws, files)
    clk = st_pre['runtime']['clock']
    sp.create(
        svc,
        {
            'request_id': req_id,
            'base_revision': rev,
            'action': text,
            'entry_mode': ir.MODE,
            'save_epoch': svc._save_epoch(),
            'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
        },
        bypass_cluster=bool(cluster_seal),
        cluster_seal_meta={'cluster_seal': True, 'cluster_beat_count': 1} if cluster_seal else None,
    )
    tasks = svc._read()
    job = tasks['jobs'][req_id]
    job['status'] = 'validating'
    if cluster_seal:
        job['cluster_seal'] = True
    svc._write(tasks)
    audit_obj = {
        'required_reads_verified': True,
        'origin': 'player_action',
        'reservation': job['reservation'],
        'checks': {'intent': '日常交流', 'knowledge': '在场共知', 'action': '寒暄', 'pace': '推进5分钟'},
    }
    if cluster_seal:
        audit_obj['cluster_seal'] = True
    body = {
        'schema_version': 3,
        'entry_mode': ir.MODE,
        'request_id': req_id,
        'base_revision': job['working_revision'],
        'input': text,
        'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
        'operation': None,
        'handoff': '',
        'messages': messages or [
            {'kind': 'narration', 'speaker': '', 'text': '午后光线落在茶几上。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '坐下慢慢说吧。'},
        ],
        'decision': {
            'prompt': '接下来怎么做？',
            'options': [
                {'id': 'A', 'text': '继续聊家常。'},
                {'id': 'B', 'text': '递杯温茶。'},
                {'id': 'C', 'text': '试探口风。'},
            ],
        },
        'audit': audit_obj,
        'resolution': {
            'category': 'A',
            'basis': '日常交流推进。',
            'clock': {'day': clk['day'], 'time': time_str, 'basis': '推进10分钟'},
            'events': [],
            'memory': {
                'fact': fact,
                'anchor_ops': anchor_ops or [],
                'chronicle_digest': '',
                'tags': [],
            },
            'conditions': {
                'intensity': 'A', 'effective_progress': True, 'scene': '客厅交谈',
                'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
            },
            'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
            'task': None,
            'items': [],
        },
    }
    svc.store.submit(body)
    svc._promote_pending_undo(req_id)
    return req_id


class Phase1BSaveMemoryTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # P0-2: Three-bucket epistemic projection, hard caps, Slot C gating & solo->entry continuity
    # ------------------------------------------------------------------
    def test_01_p0_2_three_bucket_projection_caps_and_slot_c_gating(self):
        ms = save_store.default_memory_store('', prologue_active=False)
        # 1) Shared 3-heroine anchor
        ms = save_store.record_memory_turn(
            ms,
            fact='全家人在客厅商议周五晚家宴菜单与座次。',
            anchor_ops=[{'op': 'add', 'kind': 'milestone', 'importance': 4, 'text': '全员确认周五晚徐家主宅正式家宴'}],
            day=1, time_str='18:00', location='徐家主宅', known_by=['徐志北', '沈知韫', '苏婉青', '徐念薇'],
        )
        # 2) 1v1 private anchors with Shen & Su (plus long enough items to exercise 900-char actor_private cap)
        for i in range(6):
            ms = save_store.record_memory_turn(
                ms,
                anchor_ops=[{
                    'op': 'add', 'kind': 'promise', 'importance': 4,
                    'text': f'沈知韫私下承诺第{i+1}项：书房核对财务底稿并暂不告知其他人（独立编号S{i+1}）' + '细节' * 22,
                }],
                day=2, time_str=f'1{i}:00', location='徐家主宅', known_by=['徐志北', '沈知韫'],
            )
        ms = save_store.record_memory_turn(
            ms,
            anchor_ops=[{'op': 'add', 'kind': 'promise', 'importance': 4, 'text': '苏婉青在顶层公寓私下答应帮徐志北留意徐承邺回城动向'}],
            day=2, time_str='20:00', location='市中心顶层公寓', known_by=['徐志北', '苏婉青'],
        )
        # 3) Host-private solo secret (only 徐志北 knows) + offstage Xu Nianwei secret
        ms = save_store.record_memory_turn(
            ms,
            anchor_ops=[{'op': 'add', 'kind': 'secret', 'importance': 5, 'private_host': True,
                         'keywords': ['红签并购', '7天豁免'],
                         'text': '徐志北独处查出红签并购案附注将不可抗力豁免期压至7天'}],
            day=2, time_str='22:00', location='公司', known_by=['徐志北'],
        )
        ms = save_store.record_memory_turn(
            ms,
            anchor_ops=[{'op': 'add', 'kind': 'clue', 'importance': 4,
                         'keywords': ['青年画展', '构图草稿'],
                         'text': '徐念薇在画室透露青年画展终审要求48小时内补交构图草稿'}],
            day=2, time_str='23:00', location='工作室', known_by=['徐志北', '徐念薇'],
        )

        # Case A: 2-heroine scene (沈知韫 + 苏婉青), casual query -> actor_private populated (<=900 chars), host_private STRICTLY EMPTY!
        mv_casual = save_store.retrieve_memory_view(
            ms,
            query='我笑着给茶杯续上热水，随意寒暄两句。',
            cast=['沈知韫', '苏婉青'],
            present_actors=['徐志北', '沈知韫', '苏婉青'],
            location='徐家主宅',
            max_chars=3600,
            incremental=False,
            model_scope=True,
        )
        self.assertTrue(len(mv_casual['shared_scene_memory']) >= 1)
        self.assertTrue(bool(mv_casual['actor_private_memory']), 'Multi-heroine 1v1 memories MUST enter actor_private_memory')
        ap_chars = sum(len(t) + 8 for arr in mv_casual['actor_private_memory'].values() for t in arr)
        self.assertLessEqual(ap_chars, 900, f'actor_private_memory exceeded 900-char cap: {ap_chars}')
        self.assertEqual(mv_casual['host_private_memory'], [], 'Casual query must NOT leak unrelated host_private memories')

        # Case B: Same 2-heroine scene, query explicitly mentions host-private & offstage keywords -> Slot C recalls both (<=700 chars, <=3 items)!
        mv_query = save_store.retrieve_memory_view(
            ms,
            query='我暗自盘算红签并购案7天豁免期，顺口问起徐念薇青年画展构图草稿的进展',
            cast=['沈知韫', '苏婉青'],
            present_actors=['徐志北', '沈知韫', '苏婉青'],
            location='徐家主宅',
            max_chars=3600,
            incremental=False,
            model_scope=True,
        )
        hp = mv_query['host_private_memory']
        self.assertTrue(any('红签并购' in x for x in hp), f'Host-private secret not recalled by Slot C: {hp}')
        self.assertTrue(any('青年画展' in x for x in hp), f'Offstage heroine clue not recalled by Slot C: {hp}')
        self.assertLessEqual(len(hp), 3)
        self.assertLessEqual(sum(len(t) + 8 for t in hp), 700)

        # Case C: Incremental mode enforces tighter caps (actor_private<=420, host_private<=350) AND build_user_delta keeps rule!
        mv_inc = save_store.retrieve_memory_view(
            ms,
            query='红签并购 7天豁免',
            cast=['沈知韫', '苏婉青'],
            present_actors=['徐志北', '沈知韫', '苏婉青'],
            location='徐家主宅',
            max_chars=1400,
            incremental=True,
            model_scope=True,
        )
        ap_inc_chars = sum(len(t) + 8 for arr in mv_inc['actor_private_memory'].values() for t in arr)
        hp_inc_chars = sum(len(t) + 8 for t in mv_inc['host_private_memory'])
        self.assertLessEqual(ap_inc_chars, 420)
        self.assertLessEqual(hp_inc_chars, 350)
        st_comp = save_store.default_state()
        st_comp['location'] = '徐家主宅'
        st_comp['cast'] = ['沈知韫', '苏婉青']
        delta_inc = json.loads(sc.build_user_delta(
            ROOT, st_comp, {'text': '', 'entries': []}, [], [], '红签并购', None, None, None, {},
            {'clock': {'day': 2, 'time': '23:30'}}, '', include_full_anchor=False, mode='dual_stream_v2',
            memory_view=mv_inc,
        ))
        self.assertIn('rule', delta_inc.get('scoped_memory') or {}, 'Incremental turn with private buckets MUST include isolation rule')

    # ------------------------------------------------------------------
    # P0-8: anchor_ops.update preserves offstage witnesses & _protect_thoughts blocks all bypasses
    # ------------------------------------------------------------------
    def test_02_p0_8_update_preserves_witnesses_and_protect_thoughts_closes_bypass(self):
        ms = save_store.default_memory_store('', prologue_active=False)
        ms = save_store.record_memory_turn(
            ms,
            anchor_ops=[{'op': 'add', 'kind': 'promise', 'importance': 4, 'text': '三人约好周末一同赴郊外庄园'}],
            day=1, time_str='14:00', location='徐家主宅', known_by=['徐志北', '沈知韫', '苏婉青'],
        )
        aid = ms['anchors'][0]['id']
        # Solo update MUST NOT strip offstage 沈知韫 & 苏婉青 from known_by!
        ms = save_store.record_memory_turn(
            ms,
            anchor_ops=[{'op': 'update', 'id': aid, 'text': '三人约好周末一同赴郊外庄园（已改至上午十点出发）'}],
            day=1, time_str='16:00', location='公司', known_by=['徐志北'],
        )
        updated = next(a for a in ms['anchors'] if a['id'] == aid)
        self.assertEqual(set(updated['known_by']), {'徐志北', '沈知韫', '苏婉青'})

        # _protect_thoughts bypass test: omitting '徐志北' in anchor_ops.known_by or hiding in chronicle_digest.views
        with tempfile.TemporaryDirectory(prefix='tmp_p1b_thought-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-th', scenario_id='zhiyun_sunday_noon')
            svc = StoryService(ws)
            svc.start()
            seg = _complete_playback(svc, ws)
            files = svc.store._files()
            st_p, _, _ = save_store.load_bundle(ws, files)
            clk = st_p['runtime']['clock']
            sp.create(svc, {
                'request_id': 'thought-leak-1',
                'base_revision': rr._revision(files),
                'action': '我端茶寒暄。',
                'entry_mode': ir.MODE,
                'save_epoch': svc._save_epoch(),
                'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            })
            job_th = svc._read()['jobs']['thought-leak-1']
            held_files = svc.store._files()
            base_body = {
                'schema_version': 3,
                'entry_mode': ir.MODE,
                'request_id': 'thought-leak-1',
                'base_revision': job_th['working_revision'],
                'input': '我端茶寒暄。',
                'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
                'operation': None,
                'handoff': '',
                'messages': [
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '先把账目放桌上吧。'},
                    {'kind': 'thought', 'speaker': '沈知韫', 'text': '我暗中藏在保险柜最底层的翡翠印章，绝不能让他知道'},
                ],
                'decision': {'prompt': '接下来？', 'options': [{'id': 'A', 'text': '点头'}, {'id': 'B', 'text': '寒暄'}, {'id': 'C', 'text': '追问'}]},
                'audit': {
                    'required_reads_verified': True, 'origin': 'player_action',
                    'reservation': job_th['reservation'],
                    'checks': {'intent': 'ok', 'knowledge': 'ok', 'action': 'ok', 'pace': 'ok'},
                },
                'resolution': {
                    'category': 'A',
                    'basis': '常规对白。',
                    'clock': {'day': clk['day'], 'time': '12:10', 'basis': '5分钟'},
                    'events': [],
                    'memory': {
                        'fact': '沈知韫让徐志北把账目放桌上。',
                        'anchor_ops': [{
                            'op': 'add', 'kind': 'secret', 'importance': 4,
                            'known_by': ['沈知韫'],  # Deliberately omits 徐志北 to attempt bypass!
                            'text': '沈知韫暗中藏在保险柜最底层的翡翠印章绝不能让他知道',
                        }],
                        'chronicle_digest': '',
                        'tags': [],
                    },
                    'conditions': {'intensity': 'A', 'effective_progress': True, 'scene': '书房', 'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': []},
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
            }
            with self.assertRaisesRegex(rr.RoundError, '私人心声'):
                sp.resolution(ws, held_files, base_body)

            # Attempt bypass via chronicle_digest.views['沈知韫']
            body_cd = copy.deepcopy(base_body)
            body_cd['resolution']['memory']['anchor_ops'] = []
            body_cd['resolution']['memory']['chronicle_digest'] = {
                'public': '常规交谈。',
                'views': {'沈知韫': '她隐瞒了暗中藏在保险柜最底层的翡翠印章'},
            }
            with self.assertRaisesRegex(rr.RoundError, '私人心声'):
                sp.resolution(ws, held_files, body_cd)

    # ------------------------------------------------------------------
    # P1-1: phone_store.json follows slots & undo, preserves shop-undo, injects memory into prompts
    # ------------------------------------------------------------------
    def test_03_p1_1_phone_store_bundle_lifecycle_and_memory_injection(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p1b_phone-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-ph', scenario_id='zhiyun_sunday_noon')
            self.assertTrue((ws / save_store.PHONE_STORE_PATH).is_file())
            svc = StoryService(ws)
            svc.start()
            ep1 = svc._save_epoch()

            # Add 1 WeChat exchange with 苏婉青
            mi.record_phone_exchange(
                ws, ep1, contact='苏婉青', player_text='晚上记得早点休息', reply_text='知道啦，你也是',
                clock_label='第1天 12:05', anchor_id='init-ph',
            )
            rt1 = mi.load_phone_runtime(ws, save_epoch=ep1)
            self.assertEqual(len(rt1['threads']['苏婉青']), 2)

            # Manual save slot captures phone_store.json
            snap = svc.snapshot_save({'save_epoch': ep1, 'label': '含手机聊天的档槽'})
            slot_id = snap['slot']['id']

            # Commit Turn 1 (with anchor) -> add 2nd WeChat exchange -> Undo Turn 1 -> WeChat rolls back to pre-Turn-1 (NOT wiped!)
            _submit_simple_turn(
                svc, ws, 'turn-ph-1',
                fact='与沈知韫确认了周六画展安排。',
                anchor_ops=[{'op': 'add', 'kind': 'promise', 'importance': 4, 'text': '约定周六去美院看画展'}],
            )
            ep_after_t1 = svc._save_epoch()
            mi.record_phone_exchange(
                ws, ep_after_t1, contact='苏婉青', player_text='第二条消息', reply_text='收到第二条',
                clock_label='第1天 12:20', anchor_id='turn-ph-1',
            )
            self.assertEqual(len(mi.load_phone_runtime(ws, save_epoch=ep_after_t1)['threads']['苏婉青']), 4)

            # Verify phone_store does NOT break base_revision or shop-undo
            rev_before_msg = rr._revision(svc.store._files())
            mi.record_phone_exchange(
                ws, ep_after_t1, contact='徐念薇', player_text='在画室吗', reply_text='在的，刚收笔',
                clock_label='第1天 12:22', anchor_id='turn-ph-1',
            )
            self.assertEqual(rr._revision(svc.store._files()), rev_before_msg, 'Off-turn phone chat must NOT mutate base_revision')

            # Undo Turn 1 rotates save_epoch and restores pre-Turn-1 phone_store (2 messages, NOT 0!)
            undo_res = svc.undo_last_turn({'save_epoch': ep_after_t1, 'confirm': 'undo_last_turn', 'request_id': 'undo-ph-1'})
            self.assertEqual(undo_res['status'], 'undone')
            ep_after_undo = svc._save_epoch()
            self.assertNotEqual(ep_after_undo, ep_after_t1)
            rt_after_undo = mi.load_phone_runtime(ws, save_epoch=ep_after_undo)
            self.assertEqual(len(rt_after_undo['threads'].get('苏婉青') or []), 2, f'Undo wiped phone threads: {rt_after_undo}')
            self.assertNotIn('徐念薇', rt_after_undo['threads'])

            # Restore manual slot ALSO preserves its 2-message phone thread!
            mi.record_phone_exchange(ws, ep_after_undo, contact='苏婉青', player_text='临时消息', reply_text='临时回信', clock_label='第1天 12:25', anchor_id='init-ph')
            rest_res = svc.restore_save({'save_epoch': ep_after_undo, 'slot_id': slot_id, 'confirm': 'restore_save', 'request_id': 'rest-ph-1'})
            self.assertEqual(rest_res['status'], 'restored')
            rt_rest = mi.load_phone_runtime(ws, save_epoch=svc._save_epoch())
            self.assertEqual(len(rt_rest['threads'].get('苏婉青') or []), 2)

            # New game resets phone_store cleanly to empty
            ng_res = svc.new_game({'request_id': 'ng-ph-1', 'save_epoch': svc._save_epoch(), 'confirm': 'new_game'})
            self.assertEqual(ng_res['status'], 'reset')
            rt_ng = mi.load_phone_runtime(ws, save_epoch=svc._save_epoch())
            self.assertEqual(rt_ng['threads'], {})

            # Prompt injection & installed_clock fix check
            st_v, ms_v, _ = save_store.load_bundle(ws)
            ms_v = save_store.record_memory_turn(
                ms_v,
                anchor_ops=[{'op': 'add', 'kind': 'promise', 'importance': 4, 'text': '约定明晚九点去顶层公寓共进晚餐'}],
                day=1, time_str='12:00', location='市中心顶层公寓', known_by=['徐志北', '苏婉青'],
            )
            _, phone_user_json = mi.build_phone_reply_prompt(
                '苏婉青', '市中心顶层公寓', {'day': 1, 'time': '19:00'}, '今晚还作数吗', [],
                root=ws, state=st_v, mem_store=ms_v,
            )
            self.assertIn('共进晚餐', phone_user_json)
            st_v['items']['deployed'].append(save_store.normalize_item_dict({
                'id': 'ITEM-801', 'name': '暗镜微型镜头', 'status': '已部署', 'location': '市中心顶层公寓',
                'spot': '梳妆台', 'installed_clock': '第1天 11:30', 'system_effect': 'deploy_device:camera_pro',
            }))
            pv = mi.build_phone_view(
                ws, svc._save_epoch(), st_v,
                schedule_radar=[], presence=st_v['presence'], player_location='徐家主宅',
            )
            cam = next(c for c in pv['cameras'] if c['item_id'] == 'ITEM-801')
            self.assertEqual(cam['installed_at'], '第1天 11:30')

    # ------------------------------------------------------------------
    # P0-3: Atomic WAL cleanup of cluster/micro/phone + start() crash-recovery reconciliation
    # ------------------------------------------------------------------
    def test_04_p0_3_atomic_wal_cluster_and_phone_and_crash_reconciliation(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p1b_wal-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-wal', scenario_id='zhiyun_sunday_noon')
            svc = StoryService(ws)
            svc.start()
            ep = svc._save_epoch()

            # Set pending_mute_flip_adr=True + create pending-cluster.json & micro-beats.json
            prt = mi.load_phone_runtime(ws, save_epoch=ep)
            prt['pending_mute_flip_adr'] = True
            mi.save_phone_runtime(ws, prt)
            scluster.append_beat(
                ws, save_epoch=ep, base_revision=rr._revision(svc.store._files()),
                location='徐家主宅', cast=['沈知韫'], last_committed_sequence=1,
                request_id='beat-wal-1', player_input='寒暄', selection={'segment_id': 'init-wal', 'option_id': 'CUSTOM'},
                provisional_cost=2, provisional_vigor=0,
                foreground_text='[N] 灯光偏暖。\n---DECISION---\nPROMPT: 接下来？\nA: 喝茶\nB: 闲聊\nC: 试探',
                messages=[{'kind': 'narration', 'speaker': '', 'text': '灯光偏暖。'}],
                decision={'prompt': '接下来？', 'options': [{'id': 'A', 'text': '喝茶'}, {'id': 'B', 'text': '闲聊'}, {'id': 'C', 'text': '试探'}]},
            )
            mi.save_micro_state(ws, {'version': 1, 'save_epoch': ep, 'anchor_id': 'init-wal', 'location': '徐家主宅', 'items': [{'id': 'm1'}]})
            self.assertTrue((ws / '.round-runtime/story/pending-cluster.json').is_file())
            self.assertTrue((ws / '.round-runtime/story/micro-beats.json').is_file())

            # Submit cluster_seal turn via RoundStore.submit -> WAL atomically deletes pending-cluster & micro-beats & clears pending_mute_flip_adr!
            _submit_simple_turn(svc, ws, 'seal-wal-1', cluster_seal=True)
            self.assertFalse((ws / '.round-runtime/story/pending-cluster.json').exists(), 'WAL must atomically delete pending-cluster.json')
            self.assertFalse((ws / '.round-runtime/story/micro-beats.json').exists(), 'WAL must atomically delete micro-beats.json')
            self.assertFalse(mi.load_phone_runtime(ws, save_epoch=ep).get('pending_mute_flip_adr'))

            # Crash-recovery reconciliation test in StoryService.start():
            # Simulate crash where committed job's undo-pending wasn't promoted & stale cluster still exists
            svc._stage_pending_undo('seal-wal-1', player_input='crash-test', current_round=1)
            self.assertTrue(svc._has_pending_undo('seal-wal-1'))
            tasks_st = svc._read()
            tasks_st['latest'] = 'seal-wal-1'
            tasks_st['jobs']['seal-wal-1']['cluster_batch'] = {'request_ids': ['beat-orphan-1']}
            svc._write(tasks_st)
            scluster.append_beat(
                ws, save_epoch=ep, base_revision=rr._revision(svc.store._files()),
                location='徐家主宅', cast=['沈知韫'], last_committed_sequence=2,
                request_id='beat-orphan-1', player_input='残留', selection={'segment_id': 'seal-wal-1', 'option_id': 'CUSTOM'},
                provisional_cost=2, provisional_vigor=0,
                foreground_text='[N] 残留。\n---DECISION---\nPROMPT: ？\nA: a\nB: b\nC: c',
                messages=[{'kind': 'narration', 'speaker': '', 'text': '残留。'}],
                decision={'prompt': '？', 'options': [{'id': 'A', 'text': 'a'}, {'id': 'B', 'text': 'b'}, {'id': 'C', 'text': 'c'}]},
            )
            svc2 = StoryService(ws)
            svc2.start()
            self.assertFalse(svc2._has_pending_undo('seal-wal-1'), 'start() must auto-promote orphaned undo-pending')
            self.assertFalse(scluster.has_pending_beats(ws, ep), 'start() must clear already-sealed cluster beats')

    # ------------------------------------------------------------------
    # P0-11 & P0-12 & P0-2 solo->entry continuity
    # ------------------------------------------------------------------
    def test_05_p0_11_p0_12_and_solo_to_entry_continuity(self):
        # 1. P0-12: acquire_process_lock MUST raise RecoveryError when all candidates fail with ENOLCK/ENOSYS
        with tempfile.TemporaryDirectory(prefix='tmp_p1b_lock-') as td:
            ws = _copy_isolated_workspace(Path(td))
            with mock.patch.object(fcntl, 'lockf', side_effect=OSError(errno.ENOLCK, 'no locks')):
                with self.assertRaisesRegex(rr.RecoveryError, '无法获取跨进程文件锁'):
                    with rr.acquire_process_lock(ws, timeout=0.1):
                        pass

        # 2. P0-11: Path B rejects mismatched undo snapshot key_hash instead of silently rolling back 2 turns
        with tempfile.TemporaryDirectory(prefix='tmp_p1b_pathb-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-pb', scenario_id='zhiyun_sunday_noon')
            svc = StoryService(ws)
            svc.start()
            _submit_simple_turn(
                svc, ws, 'turn-pb-1',
                messages=[
                    {'kind': 'narration', 'speaker': '', 'text': '第一句内容。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '第二句内容。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '第三句内容。'},
                ],
            )
            # Corrupt top undo snapshot's key_hash to simulate an older turn's snapshot
            snaps = cleaner.list_undo_snapshots(ws)
            self.assertTrue(snaps)
            meta_p = ws / cleaner.UNDO_STACK / snaps[0]['id'] / 'undo_meta.json'
            meta_obj = json.loads(meta_p.read_text(encoding='utf-8'))
            meta_obj['key_hash'] = 'deadbeef' * 4
            meta_p.write_text(json.dumps(meta_obj, ensure_ascii=False), encoding='utf-8')
            # Advance playback to message 1 (not completed)
            svc.playback_progress({'save_epoch': svc._save_epoch(), 'segment_id': 'turn-pb-1', 'revealed': 1, 'completed': False})
            with self.assertRaisesRegex(rr.ConflictError, '归属不匹配'):
                svc.interrupt_turn({
                    'save_epoch': svc._save_epoch(),
                    'base_revision': rr._revision(svc.store._files()),
                    'target_kind': 'committed',
                    'target_id': 'turn-pb-1',
                    'cut_after_index': 0,
                    'action': '我出声打断她',
                    'request_id': 'int-pb-1',
                })

            # 3. P0-2 solo -> heroine entry recent_room_continuity
            st_s, ly_s, rc_s = save_store.load_bundle(ws)
            # Mark last committed segment as solo (only 徐志北 knew) at 徐家主宅, while 沈知韫 is now present
            last_rec = ir.records(svc.store)[-1]
            row_s = json.loads(last_rec.read_text(encoding='utf-8'))
            row_s['known_by'] = ['徐志北']
            row_s['input_known_by'] = ['徐志北']
            row_s['messages_known_by'] = ['徐志北']
            row_s['messages'] = [{'kind': 'narration', 'speaker': '', 'text': '你独自在书房暗角检查刚拍下的暗镜画面。'}]
            last_rec.write_text(json.dumps(row_s, ensure_ascii=False), encoding='utf-8')
            rc_s['segments'][-1].update({'known_by': ['徐志北'], 'input_known_by': ['徐志北'], 'messages_known_by': ['徐志北'], 'messages': row_s['messages']})
            save_store.save_bundle(ws, st_s, ly_s, rc_s)
            prepared = svc.store.prepare()
            pkt = ir.packet(
                svc, prepared, 'pkt-solo-entry', '她推门走了进来', None,
                reservation={'quote': {'kind': 'action', 'total': 2, 'status': 'active'}},
            )
            rrc = pkt.get('recent_room_continuity')
            self.assertIsNotNone(rrc, 'Solo -> heroine entry in same location MUST emit host-private recent_room_continuity')
            self.assertEqual(rrc['only_known_by'], ['徐志北'])
            self.assertIn('沈知韫', rrc['unseen_by'])
            self.assertTrue(any('暗镜画面' in t for t in rrc['tail']))


if __name__ == '__main__':
    unittest.main()

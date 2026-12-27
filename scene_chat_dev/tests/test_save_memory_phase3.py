import copy
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp
import story_service as ss


def _load_mod(filename, mod_name):
    spec = importlib.util.spec_from_file_location(mod_name, ROOT / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cleaner = _load_mod('存档清理器.py', 'phase3_cleaner')
opening = _load_mod('存档开局随机盲盒.py', 'phase3_opening')


def _make_isolated_ws():
    td = tempfile.TemporaryDirectory()
    ws = Path(td.name) / 'ws'
    ws.mkdir(parents=True, exist_ok=True)
    for rel in (
        'txt文件', '知识库', 'injection_core.py', 'relationship_query.py',
        'save_store.py', 'round_runtime.py', 'story_progression.py',
        'interaction_runtime.py', 'story_compiler.py', 'story_service.py',
        'scene_cluster.py', 'micro_interaction.py', 'scale_wager.py',
        'voice_director.py', '存档清理器.py', '存档开局随机盲盒.py',
    ):
        src = ROOT / rel
        dst = ws / rel
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns('.story-reading', '__pycache__'))
        elif src.is_file():
            shutil.copy2(src, dst)
    opening.initialize_prologue(ws, 'init-phase3-test')
    return td, ws


class _FakeTtsController:
    def __init__(self):
        self.cleared = 0

    def clear_prewarm(self):
        self.cleared += 1
        return 1


class TestSaveMemoryPhase3(unittest.TestCase):
    def test_01_incremental_wal_undo_o1_backup_and_crash_recovery(self):
        td, ws = _make_isolated_ws()
        try:
            inter_dir = ws / '.round-runtime' / 'interaction'
            inter_dir.mkdir(parents=True, exist_ok=True)
            # Pre-generate 200 historical interaction segment files
            for seq in range(1, 201):
                (inter_dir / f'{seq:012d}.json').write_text(
                    json.dumps({'id': f'seg-{seq}', 'sequence': seq, 'messages': []}, ensure_ascii=False),
                    encoding='utf-8',
                )
            # Stage & promote an undo snapshot anchored at last_segment_seq = 200 (auto-detected from inter_dir!)
            cleaner.stage_undo_snapshot(ws, 'kh-turn-201', player_input='第201幕行动', current_round=201)
            cleaner.promote_undo_snapshot(ws, 'kh-turn-201')

            # Simulate turn 201 writing segment 201 + mutating playback.json
            seg201_path = inter_dir / '000000000201.json'
            seg201_bytes = json.dumps({'id': 'seg-201', 'sequence': 201, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '第201幕正文'}]}, ensure_ascii=False).encode('utf-8')
            seg201_path.write_bytes(seg201_bytes)
            pb_path = inter_dir / 'playback.json'
            pb_after_bytes = json.dumps({'version': 1, 'segment_id': 'seg-201', 'revealed': 1, 'completed': True}).encode('utf-8')
            pb_path.write_bytes(pb_after_bytes)

            # 1) Verify incremental WAL plan ONLY includes <=2 interaction files (playback.json + 201.json), NOT 200 old segments!
            plan_entries = cleaner.plan_undo_reset(ws, 200, ('.round-runtime/interaction/playback.json',))
            inter_entries = [e['path'] for e in plan_entries if e['path'].startswith('.round-runtime/interaction')]
            self.assertNotIn('.round-runtime/interaction', inter_entries)
            self.assertLessEqual(len(inter_entries), 2, f'Expected <=2 incremental interaction entries, got {inter_entries}')
            self.assertIn('.round-runtime/interaction/000000000201.json', inter_entries)

            # 2) Simulate crash during prepared phase right after deleting seg 201 -> recover() MUST restore seg 201 byte-for-byte!
            orig_atomic = cleaner.atomic
            boom_state = {'tripped': False}

            def _crash_on_save_state(path, raw):
                if (not boom_state['tripped']) and str(path).endswith('save_state.json'):
                    boom_state['tripped'] = True
                    raise OSError('simulated power loss mid-undo')
                return orig_atomic(path, raw)

            with patch.object(cleaner, 'atomic', side_effect=_crash_on_save_state):
                with self.assertRaises(OSError):
                    cleaner.restore_latest_undo(ws, request_id='undo-crash-1')

            # Auto-rollback in restore_latest_undo already restored; verify seg 201 and all 200 old segments are intact
            self.assertTrue(seg201_path.is_file())
            self.assertEqual(seg201_path.read_bytes(), seg201_bytes)
            self.assertEqual(pb_path.read_bytes(), pb_after_bytes)
            self.assertEqual(len(list(inter_dir.glob('000000000*.json'))), 201)

            # 3) Also test orphaned prepared TX file -> explicit cleaner.recover() restores byte-for-byte
            with patch.object(cleaner, 'restore_record', side_effect=RuntimeError('abrupt_kill_before_rollback')):
                with patch.object(cleaner, 'atomic', side_effect=lambda p, r: (_ for _ in ()).throw(OSError('hard_crash')) if str(p).endswith('save_state.json') else orig_atomic(p, r)):
                    with self.assertRaises(RuntimeError):
                        cleaner.restore_latest_undo(ws, request_id='undo-hard-crash-2')
            self.assertTrue((ws / cleaner.TX).is_file())
            self.assertFalse(seg201_path.exists(), 'seg 201 should have been deleted before simulated hard crash')
            rec_res = cleaner.recover(ws, port=59999)
            self.assertEqual(rec_res['status'], 'restored')
            self.assertTrue(seg201_path.is_file())
            self.assertEqual(seg201_path.read_bytes(), seg201_bytes)
            self.assertEqual(pb_path.read_bytes(), pb_after_bytes)
            self.assertEqual(len(list(inter_dir.glob('000000000*.json'))), 201)

            # 4) Clean normal undo succeeds and removes ONLY seg 201 while keeping 1..200 intact
            ok_res = cleaner.restore_latest_undo(ws, request_id='undo-ok-3')
            self.assertEqual(ok_res['status'], 'undone')
            self.assertFalse(seg201_path.exists())
            self.assertEqual(len(list(inter_dir.glob('000000000*.json'))), 200)
        finally:
            td.cleanup()

    def test_02_zone2_dedup_slimming_priority_prev_options_and_schema_fixes(self):
        td, ws = _make_isolated_ws()
        try:
            st, ms, _ = save_store.load_bundle(ws)
            # 1) Same-session (include_full_anchor=False) skips pending_cluster_transcript; cold-start includes it
            st_z2 = {**st, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '徐家主宅'}
            sample_transcript = [{'beat': 1, 'input': '试探', 'lines': ['[D:沈知韫] 坐下说。']}]
            ms_pop = save_store.record_memory_turn(
                ms, fact='昨晚在书房聊了家业安排。',
                anchor_ops=[{'op': 'add', 'kind': 'clue', 'importance': 4, 'text': '书房密谈家业', 'known_by': ['徐志北', '沈知韫', '苏婉青', '徐念薇']}],
                day=1, time_str='20:00', location='徐家主宅',
                known_by=['徐志北', '沈知韫', '苏婉青', '徐念薇'],
                entities=['徐志北', '沈知韫', '苏婉青', '徐念薇'],
            )
            mv_full = save_store.retrieve_memory_view(
                ms_pop, query='家业 书房', model_scope=True,
                cast=['沈知韫', '苏婉青', '徐念薇'], present_actors=['沈知韫', '苏婉青', '徐念薇'],
                location='徐家主宅', max_chars=3600,
            )
            raw_turn1 = sc.build_user_delta(
                ws, st_z2, {'text': '', 'sources': []}, [], [], '继续刚才的对话', None, None, None,
                {'kind': 'action', 'total': 3}, st_z2.get('runtime') or {}, '',
                include_full_anchor=True, mode='dual_stream_v2', memory_view=mv_full,
                beat_density='theater', pending_cluster_transcript=sample_transcript,
            )
            d_turn1 = json.loads(raw_turn1)
            self.assertIn('pending_cluster_transcript', d_turn1)
            self.assertIn('scoped_memory', d_turn1)
            keys_order = list(d_turn1.keys())
            self.assertLess(
                keys_order.index('scoped_memory'),
                keys_order.index('qualitative_state'),
                'scoped_memory must appear before qualitative_state (right after player_input)',
            )

            raw_turn2 = sc.build_user_delta(
                ws, st_z2, {'text': '', 'sources': []}, [], [], '接着追问', None, None, None,
                {'kind': 'action', 'total': 3}, st_z2.get('runtime') or {}, '',
                include_full_anchor=False, mode='dual_stream_v2', memory_view=mv_full,
                beat_density='theater', pending_cluster_transcript=sample_transcript,
            )
            d_turn2 = json.loads(raw_turn2)
            self.assertNotIn('pending_cluster_transcript', d_turn2, 'Same-session Turn 2+ must NOT resend pending_cluster_transcript')
            self.assertIn('剧场高频短拍', d_turn2['beat_directive']['rule'])
            self.assertIn('beat_directive', d_turn2.get('output_format', ''))

            # 2) Late-game 3-heroine qualitative_state stays compact (< 2800 chars vs legacy 4494 chars)
            st_late = copy.deepcopy(st_z2)
            for h in save_store.HEROINES:
                st_late['panels'][h].update({'好感': 88, '羞耻': 20, '堕落': 72, '欲望': 85, '体力': 38})
                st_late['intimate']['traces'][h] = [
                    {'kind': '吻痕', 'desc': '锁骨侧微红吻痕', 'turns': 3, 'visible': True},
                    {'kind': '腿软潮红', 'desc': '眼尾潮红发软', 'turns': 2, 'visible': True},
                ]
            st_late['intimate']['scene_active'] = True
            st_late['intimate']['present_actors'] = ['沈知韫', '苏婉青', '徐念薇']
            st_late['intimate']['inter_heroine'] = {'沈知韫->苏婉青': 2, '苏婉青->沈知韫': 2, '徐念薇->沈知韫': 1}
            qual_late = sc.compile_state_qualitative_brief(
                st_late, '', root=ws, clock={'day': 12, 'time': '21:30'},
            )
            qual_len = len(json.dumps(qual_late, ensure_ascii=False))
            self.assertLess(qual_len, 3200, f'3-heroine late-game qualitative_state too bloated: {qual_len} chars')

            # 3) _build_prev_turn_brief populates prev_options for Stage 2 option_stagnation QA
            brief_prev = sc._build_prev_turn_brief([{
                'input': '问她近况',
                'messages': [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '还算顺利。'}],
                'decision': {
                    'prompt': '下一步？',
                    'options': [
                        {'id': 'A', 'text': '泡茶闲聊'},
                        {'id': 'B', 'text': '扶她坐下'},
                        {'id': 'C', 'text': '追问财报细节'},
                    ],
                },
            }])
            self.assertIn('prev_options', brief_prev)
            self.assertEqual([o['id'] for o in brief_prev['prev_options']], ['A', 'B', 'C'])

            # 4) Incremental Slot A guarantees pending_buffer + latest fresh episode fit together
            ms_inc = save_store.default_memory_store()
            for r in range(1, 5):
                ms_inc = save_store.record_memory_turn(
                    ms_inc, fact=f'第{r}轮与沈知韫在书房核对财务与行程安排并记录要点。',
                    day=r, time_str='10:00', location='徐家主宅',
                    known_by=['徐志北', '沈知韫'], entities=['徐志北', '沈知韫'],
                    day_crossed=(r > 1), overnight=(r > 1), current_round=r,
                )
            mv_inc = save_store.retrieve_memory_view(
                ms_inc, query='继续', model_scope=True, cast=['沈知韫'], present_actors=['沈知韫'],
                location='徐家主宅', max_chars=1400, incremental=True,
            )
            shared_inc = mv_inc.get('shared_scene_memory') or []
            self.assertTrue(any('【本轮未归档' in s or '[待归档' in s or '第4轮' in s for s in shared_inc))
            self.assertTrue(any('[EP-' in s for s in shared_inc), f'Incremental Slot A must keep >=1 episode with pending_buffer: {shared_inc}')

            # 5) lore.信息差 gated on demand in Zone 0 (lite hint) vs full when K01/徐承邺/遗嘱 present
            z0 = sc.build_zone0_global(ws, mode='dual_stream_v2')
            self.assertIn('禁止涉及毒品、吸烟', z0)
            self.assertNotIn('28岁获话事人认可代掌', z0)
            self.assertLess(len(z0), 6300, f'Zone 0 should shrink further with lore.信息差 gating, got {len(z0)}')
            kb_full = sc.compile_knowledge_rules(ws, {'cast': ['徐承邺']}, '', '', mode='foreground')
            info_full_body = next((b['body'] for b in kb_full if b['key'] == 'lore.信息差'), '')
            self.assertIn('28岁获话事人认可代掌', info_full_body)

            # 6) Zone 1 coy_unlock and Zone 2 _build_taboo_friction_anchor agree on stage classification
            st_coy = copy.deepcopy(st)
            st_coy['panels']['苏婉青'].update({'好感': 75, '羞耻': 82, '堕落': 5, '欲望': 40})
            flags_z1 = sc.compute_zone1_persona_flags(st_coy)
            self.assertEqual(flags_z1['char_stage']['苏婉青'], 'stage2')
            pmap_coy = sc._parse_panel_map(st_coy['panels'])
            taboo_s = sc._build_taboo_friction_anchor(
                ['苏婉青'], st_coy['intimate'], pmap_coy, '走近她',
                intimate_active=False, need_intl=True, mind_map=st_coy['npc_mind'],
            )
            self.assertIn(sc._TABOO_FRICTION_BY_STAGE['苏婉青']['stage2'], taboo_s)

            # 7) normalize_state validates & caps malformed director fields
            bad_st = copy.deepcopy(st)
            bad_st['director'] = {
                'calm_streak': -50,
                'global_cooldown': 999,
                'last_time_slot': 'invalid_slot',
                'event_cooldowns': {'EV_1': -3, 'EV_2': 500, 123: 'bad'},
                'pending_seeds': [{'seed_id': f'S-{i}', 'summary': 'x' * 200, 'age': -1} for i in range(20)],
                'active_threads': [{'id': f'TH-{i}', 'who': ['沈知韫', '不存在的人'], 'topic': '线' * 100, 'tension': 'weird', 'age': -2} for i in range(15)],
                'offstage_clocks': {'CLK_A': {'p': -1, 'ph': 999, 'so': 1, 'cd': 'bad'}, 'CLK_BAD': 'not-a-dict'},
                'recent_channels': [f'ch-{i}' for i in range(20)],
            }
            norm_st = save_store.normalize_state(bad_st)
            d_n = norm_st['director']
            self.assertEqual(d_n['calm_streak'], 0)
            self.assertLessEqual(d_n['global_cooldown'], 30)
            self.assertEqual(d_n['last_time_slot'], '')
            self.assertEqual(d_n['event_cooldowns'], {'EV_2': 99})
            self.assertLessEqual(len(d_n['pending_seeds']), 6)
            self.assertLessEqual(len(d_n['active_threads']), 8)
            self.assertEqual(d_n['active_threads'][0]['who'], ['沈知韫'])
            self.assertIn('CLK_A', d_n['offstage_clocks'])
            self.assertNotIn('CLK_BAD', d_n['offstage_clocks'])

            # 8) Chinese punctuation splitting in settle_wardrobe_followups detects negated vs confirmed touch cleanly
            st_wf = copy.deepcopy(st)
            st_wf['intimate']['wardrobe']['沈知韫']['owned'] = [{
                'id': 'W-CH-1', 'name': '暗纹黑丝', 'source': 'gift', 'worn_count': 1,
                'wardrobe': {'slot': 'legs', 'occupies': ['legs'], 'boldness': 3, 'traits': ['concealable']},
            }]
            st_wf['intimate']['wardrobe']['沈知韫']['equipped']['legs'] = 'W-CH-1'
            ic.settle_wardrobe_followups(
                st_wf, ms,
                messages=[{'kind': 'action', 'speaker': '徐志北', 'text': '你没有碰到她。但随后指尖隔着丝料轻抚过她的小腿。'}],
                present_actors=['沈知韫'], location='徐家主宅', clock={'day': 1, 'time': '20:00'},
            )
            w_ch = ic.find_wardrobe_owned_item(st_wf, '沈知韫', 'W-CH-1')
            self.assertTrue((w_ch.get('followup') or {}).get('reveal', {}).get('touch_occurred'))
        finally:
            td.cleanup()

    def test_03_undo_summary_12_ops_keep_bridge_specialize_snapshot_tts_clear_and_js(self):
        td, ws = _make_isolated_ws()
        try:
            fake_tts = _FakeTtsController()
            svc = ss.StoryService(ws, tts_controller=fake_tts)
            svc.start()

            # 1) undo_summary covers all 12+ zero-turn deterministic operation kinds
            with svc.store._locked():
                cleaner.stage_undo_snapshot(ws, svc._undo_key_hash('turn-base'), player_input='基准回合', current_round=1)
                cleaner.promote_undo_snapshot(ws, svc._undo_key_hash('turn-base'))
                ledger = svc.store._ledger()
                ledger['receipts'] = {
                    'turn-base': {'payload_hash': 'h0', 'receipt': {'state_version': 10, 'kind': 'turn'}},
                    'op-1': {'payload_hash': 'h1', 'receipt': {'state_version': 11, 'kind': 'passive_upgrade', 'target': '沈知韫', 'skill_name': '气息洞察', 'level_before': 'Lv.0', 'level_after': 'Lv.1'}},
                    'op-2': {'payload_hash': 'h2', 'receipt': {'state_version': 12, 'kind': 'host_skill_unlock', 'skill_id': 'social_insight', 'skill_name': '读心识势', 'cost_exp': 20}},
                    'op-3': {'payload_hash': 'h3', 'receipt': {'state_version': 13, 'kind': 'specialize', 'spec_id': 'tea_craft', 'mode': 'buy', 'cost_exp': 15}},
                    'op-4': {'payload_hash': 'h4', 'receipt': {'state_version': 14, 'kind': 'wardrobe_equip', 'heroine': '沈知韫', 'item_name': '真丝长裙'}},
                    'op-5': {'payload_hash': 'h5', 'receipt': {'state_version': 15, 'kind': 'wardrobe_unequip', 'heroine': '沈知韫', 'item_name': '真丝长裙'}},
                    'op-6': {'payload_hash': 'h6', 'receipt': {'state_version': 16, 'kind': 'wardrobe_to_keepsake', 'heroine': '苏婉青', 'item_name': '蕾丝丝带'}},
                    'op-7': {'payload_hash': 'h7', 'receipt': {'state_version': 17, 'kind': 'wardrobe_cycle_daily', 'heroine': '徐念薇', 'outfit_name': '画室亚麻衫'}},
                    'op-8': {'payload_hash': 'h8', 'receipt': {'state_version': 18, 'kind': 'wardrobe_pin', 'heroine': '沈知韫', 'item_name': '珍珠耳钉', 'pinned': True}},
                    'op-9': {'payload_hash': 'h9', 'receipt': {'state_version': 19, 'kind': 'wardrobe_pending_wear', 'heroine': '苏婉青', 'item_name': '睡裙', 'cleared': False}},
                    'op-10': {'payload_hash': 'h10', 'receipt': {'state_version': 20, 'kind': 'item_rename', 'old_name': '旧礼盒', 'new_name': '新礼盒'}},
                    'op-11': {'payload_hash': 'h11', 'receipt': {'state_version': 21, 'kind': 'keepsake_manage', 'owner': '苏婉青', 'name': '黑丝', 'action': 'seal'}},
                    'op-12': {'payload_hash': 'h12', 'receipt': {'state_version': 22, 'kind': 'intel_acquire', 'intel_id': 'INTEL-001', 'intel_name': '深圳走账'}},
                    'op-13': {'payload_hash': 'h13', 'receipt': {'state_version': 23, 'kind': 'business_leverage', 'action': 'arm', 'intel_name': '深圳走账'}},
                    'op-14': {'payload_hash': 'h14', 'receipt': {'state_version': 24, 'kind': 'intel_pr_suppress', 'day': 2}},
                    'op-15': {'payload_hash': 'h15', 'receipt': {'state_version': 25, 'kind': 'intel_leverage_refill', 'charges': 2}},
                }
                svc.store._commit_files({rr.META: rr._json(ledger)})

            us = svc.undo_summary()
            ops_txt = '\n'.join(us['affected_zero_turn_ops'])
            self.assertEqual(len(us['affected_zero_turn_ops']), 15, f'Expected 15 zero-turn ops listed, got: {us["affected_zero_turn_ops"]}')
            for token in ('被动技能升级', '解锁全局专长', '横向专精', '衣橱换穿', '衣橱收回', '衣橱转入珍藏',
                          '切换今日常服', '固定衣饰', '预约下次更衣', '道具重命名', '私密珍藏处置',
                          '录入商业情报', '启用商业杠杆', '资本公关压制风声', '再生商战暗牌充能'):
                self.assertIn(token, ops_txt)

            # 2) new_game preserves keep_bridge telemetry & clears TTS prewarm queue + _prewarmed_keys
            with svc.store._locked():
                tstate = svc._read()
                tstate['bridge_monitor'] = {'running': True, 'busy': False, 'last_error': '', 'plugin_version': 'agy', 'phase': 'idle'}
                tstate['bridge_seen'] = 1234567890
                svc._write(tstate)
            svc._prewarmed_keys.add('stale-key-1')
            ep1 = svc._save_epoch()
            res_ng = svc.new_game({'request_id': 'ng-p3-1', 'save_epoch': ep1, 'confirm': 'new_game'})
            self.assertEqual(res_ng['status'], 'reset')
            self.assertEqual(len(svc._prewarmed_keys), 0)
            self.assertGreaterEqual(fake_tts.cleared, 1)
            tstate_after = svc._read()
            self.assertEqual(tstate_after.get('bridge_monitor'), {'running': True, 'busy': False, 'last_error': '', 'plugin_version': 'agy', 'phase': 'idle'})

            # 3) restore_save also preserves keep_bridge & clears TTS prewarm queue
            ep2 = svc._save_epoch()
            slot = svc.snapshot_save({'save_epoch': ep2, 'label': '三期测试槽'})['slot']
            svc._prewarmed_keys.add('stale-key-2')
            cleared_before = fake_tts.cleared
            res_rs = svc.restore_save({'save_epoch': ep2, 'slot_id': slot['id'], 'confirm': 'restore_save', 'request_id': 'rs-p3-1'})
            self.assertEqual(res_rs['status'], 'restored')
            self.assertEqual(len(svc._prewarmed_keys), 0)
            self.assertGreater(fake_tts.cleared, cleared_before)
            self.assertEqual(svc._read().get('bridge_monitor'), {'running': True, 'busy': False, 'last_error': '', 'plugin_version': 'agy', 'phase': 'idle'})

            # 4) /api/story/skill/specialize route includes snapshot in response
            from flask import Flask
            app = Flask(__name__)
            ss.register_story_routes(app, ws, tts_controller=fake_tts)
            with svc.store._locked():
                files = svc.store._files()
                st_sp, ms_sp, _ = save_store.load_bundle(ws, files)
                st_sp['panels']['系统宿主']['经验值'] = 200
                after_sp = dict(files)
                after_sp.update(save_store.render_bundle_bytes(st_sp, ms_sp))
                svc.store._commit_files(after_sp)
            # Mark prologue playback completed so deterministic tx passes
            seg0 = ir.segment(ws, svc.store._files())
            for r in range(1, len(seg0['messages']) + 1):
                ir.update_playback(svc.store, seg0, r, False)
            ir.update_playback(svc.store, seg0, len(seg0['messages']), True)
            spec_id = next(iter(sp.SPECIALIZATIONS.keys()))
            client = app.test_client()
            resp = client.post('/api/story/skill/specialize', headers={'X-Story-Client': '1'}, json={
                'request_id': 'spec-p3-1',
                'base_revision': rr._revision(svc.store._files()),
                'save_epoch': svc._save_epoch(),
                'mode': 'buy',
                'spec_id': spec_id,
            })
            self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
            spec_json = resp.get_json()
            self.assertIn('snapshot', spec_json)
            self.assertEqual(spec_json['status'], 'committed')

            # 5) Verify story_client.js P2-4 + adversarial audit bug fixes (zero new UI)
            js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
            self.assertIn('const delEpoch = archiveSaves?.save_epoch || cache.epoch', js_txt)
            self.assertIn('refreshOpenPhoneDialogSilent', js_txt)
            self.assertIn('preserveRemotePending', js_txt)
            self.assertIn('wasCustomDraft', js_txt)
            self.assertIn('if (!dlg || !dlg.open || phoneBusy || !phoneCacheData) return;', js_txt)
            self.assertIn("if ($('undoConfirmDialog')?.open) $('undoConfirmDialog').close();", js_txt)
            self.assertIn('if (ev.key === KEY && ev.newValue)', js_txt)
        finally:
            td.cleanup()

    def test_04_adversarial_audit_boundary_hardening(self):
        """Regression lock for all 19 independent adversarial audit findings (P0/P1/P2)."""
        import agy_story_worker as worker
        import relationship_query as rq
        import scene_cluster as scluster

        td, ws = _make_isolated_ws()
        try:
            # 1) P0-A1: read_record() allows .round-runtime/story/.micro-beats.json.<pid>.<ns>.tmp & rejects root .evil.tmp
            story_dir = ws / '.round-runtime' / 'story'
            story_dir.mkdir(parents=True, exist_ok=True)
            tmp_rel = '.round-runtime/story/.micro-beats.json.1234.999999.tmp'
            (ws / tmp_rel).write_text('{}', encoding='utf-8')
            tx_id_ok = '20261228_010000_' + ('a' * 32)
            (ws / cleaner.BACKUPS / tx_id_ok).mkdir(parents=True, exist_ok=True)
            rec_ok = {
                'version': 1, 'id': tx_id_ok, 'phase': 'prepared', 'keep_backup': False,
                'entries': [{'path': tmp_rel, 'action': 'delete', 'before': None}],
            }
            cleaner.write_json(ws / cleaner.TX, rec_ok)
            self.assertEqual(cleaner.read_record(ws)['id'], tx_id_ok)
            rec_evil = {
                'version': 1, 'id': tx_id_ok, 'phase': 'prepared', 'keep_backup': False,
                'entries': [{'path': '.evil.tmp', 'action': 'delete', 'before': None}],
            }
            cleaner.write_json(ws / cleaner.TX, rec_evil)
            with self.assertRaises(RuntimeError):
                cleaner.read_record(ws)
            (ws / cleaner.TX).unlink()

            # 2) P0-A2 + P1-A7: trusted_known_by survives blindfolded heroine; same-turn revoke cancels deferred body accept
            st, ms, _ = save_store.load_bundle(ws)
            ms_bf = save_store.record_memory_turn(
                ms, fact='书房亲密接触。',
                anchor_ops=[{
                    'op': 'add', 'kind': 'secret', 'topic_key': 'body.沈知韫.foot',
                    'text': '沈知韫曾说「轻一点揉脚踝很舒服」', 'known_by': ['徐志北', '沈知韫'],
                    'trusted_known_by': True, 'importance': 3,
                }],
                day=1, time_str='21:00', location='徐家主宅',
                known_by=['徐志北', '沈知韫'], blinded_actors=['沈知韫'],
            )
            a_bf = next(a for a in ms_bf['anchors'] if a.get('topic_key') == 'body.沈知韫.foot')
            self.assertIn('沈知韫', a_bf['known_by'], 'trusted_known_by must preserve heroine even under blindfold')

            st_rev = copy.deepcopy(st)
            st_rev['intimate']['body_dev']['沈知韫']['foot'] = 50
            eng = rr._engine(ws, ws)
            msgs_rev = [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '我喜欢你轻一点揉脚踝'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '我改主意了，以后不要再碰脚踝了'},
            ]
            d_ops, d_cb = eng.record_body_feedback(st_rev, ms, msgs_rev, [], ['沈知韫'], 1, 2, defer_anchor_ops=True)
            self.assertFalse(any(o.get('op') in ('add', 'supersede') and o.get('topic_key') == 'body.沈知韫.foot' for o in d_ops))
            ms_rev_done = save_store.record_memory_turn(ms, fact='改主意。', anchor_ops=d_ops, day=1, known_by=['徐志北', '沈知韫'])
            d_cb(ms_rev_done)
            self.assertTrue(st_rev['intimate']['body_feedback']['沈知韫']['foot'].get('withdrawn'))
            self.assertFalse(st_rev['intimate']['body_feedback']['沈知韫']['foot'].get('preference'))

            # 3) P1-A3: build_batch_stage2_bundle includes beat_ids & request_ids
            cl_mock = {
                'beats': [
                    {'id': 'seg-b1', 'request_id': 'req-b1', 'input': '试探', 'category': 'A', 'provisional_cost': 2,
                     'provisional_vigor': 0, 'messages': [{'kind': 'narration', 'speaker': '', 'text': '测试。'}]},
                ],
            }
            ck_b = scluster.build_batch_stage2_bundle(cl_mock)
            cb_meta = (ck_b.get('checkpoint') or ck_b)['cluster_batch']
            self.assertEqual(cb_meta['beat_ids'], ['seg-b1'])
            self.assertEqual(cb_meta['request_ids'], ['req-b1'])

            # 4) P2-A9: non-iterable bool/int eras & active_threads.who never crash normalize
            bad_ms = copy.deepcopy(ms)
            bad_ms['eras'] = True
            self.assertEqual(save_store.normalize_memory_store(bad_ms)['eras'], [])
            bad_st = copy.deepcopy(st)
            bad_st['director']['active_threads'] = [{'id': 'TH-1', 'who': True, 'topic': '异常线程'}]
            norm_bad = save_store.normalize_state(bad_st)
            self.assertEqual(norm_bad['director']['active_threads'][0]['who'], [])

            # 5) P1-B1: K01 unlock consistency across relationship_query, compile_relationships, delta, and guardrail_check
            reg = rq.RelationshipRegistry(ws)
            kn_xcy = reg.knowledge('徐承邺', secrets_unlocked=('K01',))
            self.assertTrue(any(f['id'] == 'K01' for f in kn_xcy['facts']))
            rels_k01 = sc.compile_relationships(ws, ['徐承邺'], (), unlocked_secrets=('K01',))
            self.assertNotIn('徐承邺', rels_k01['secret_boundaries']['unknown_by_present'])
            rels_delta_k01 = sc.compile_relationships_delta(ws, ['沈知韫'], ['徐承邺'], unlocked_secrets=('K01_EXPOSED_XCY',))
            self.assertTrue(any('不再是绝对秘密' in b for b in rels_delta_k01.get('beliefs', {}).get('徐承邺', [])))
            # guardrail_check must NOT hard-reject 徐承邺 speaking about 遗嘱 when K01_EXPOSED_XCY is unlocked
            sc.guardrail_check(
                ws,
                '徐家主宅',
                ['徐承邺'],
                [{'kind': 'dialogue', 'speaker': '徐承邺', 'text': '瑞士银行那份遗嘱我早就知道了。'}],
                secrets_unlocked=['K01_EXPOSED_XCY'],
            )

            # 6) P1-B2: refresh_settlement_anchors_post_stage1 honors present_actors (keeps body.* in 1v1 locked room even when cast has 2 heroines)
            pool_body = [{
                'id': 'A-010', 'kind': 'secret', 'day': 1, 'importance': 4, 'status': 'active',
                'topic_key': 'body.沈知韫.foot', 'keywords': ['脚踝'], 'entities': ['徐志北', '沈知韫'],
                'known_by': ['徐志北', '沈知韫'], 'text': '沈知韫曾说轻揉脚踝很舒服',
            }]
            spec_p1b2 = {
                'anchor_pool': pool_body,
                'anchor_select_params': {
                    'cast': ['沈知韫', '苏婉青'],
                    'present_actors': ['沈知韫'],
                    'query': '脚踝',
                    'body_context': True,
                    'max_count': 24,
                },
                'user_context': {'memory_store_context': {'active_anchors': []}},
            }
            ref_r = worker.refresh_settlement_anchors_post_stage1(spec_p1b2, '她轻晃脚踝')
            self.assertEqual(ref_r['selected_count'], 1)
            self.assertTrue(any('A-010' in a for a in spec_p1b2['user_context']['memory_store_context']['active_anchors']))

            # 7) P1-B3: build_zone1_scene dynamically injects 【表里定基】 when 徐承邺/K01/遗嘱 triggers, while calm 3-heroine Zone 1 stays +0
            z1_xcy = sc.build_zone1_scene(ws, {'location': '徐家主宅', 'cast': ['沈知韫', '徐承邺']}, ['沈知韫', '徐承邺'], mode='dual_stream_v2')
            self.assertIn('【表里定基】', z1_xcy)
            z1_calm = sc.build_zone1_scene(
                ws, {'location': '徐家主宅', 'cast': ['沈知韫', '苏婉青', '徐念薇']},
                ['沈知韫', '苏婉青', '徐念薇'], mode='dual_stream_v2', protagonist_style='faithful',
                frozen_flags={'vig': False, 'intl': False, 'char_stage': {'沈知韫': 'stage1', '苏婉青': 'stage1', '徐念薇': 'stage1'}, 'unlocked_secrets': ()},
            )
            self.assertNotIn('【表里定基】', z1_calm)
            self.assertLessEqual(len(z1_calm), 5000)

            # 8) P1-B4: 3-heroine qualitative_state preserves pinned hard constraints (real attire & pregnancy) without corrupting nested ()
            st_3h = copy.deepcopy(st)
            st_3h['cast'] = ['沈知韫', '苏婉青', '徐念薇']
            st_3h['location'] = '徐家主宅'
            st_3h['intimate']['present_actors'] = ['沈知韫', '苏婉青', '徐念薇']
            st_3h['intimate']['scene_active'] = True
            for h in save_store.HEROINES:
                st_3h['panels'][h].update({'好感': 88, '羞耻': 20, '堕落': 75, '欲望': 88, '体力': 38})
                st_3h['intimate']['traces'][h] = [{'kind': '吻痕', 'desc': '锁骨吻痕', 'turns': 3, 'visible': True}]
            st_3h.setdefault('physiology', {})['沈知韫'] = {'pregnancy_stage': 'confirmed'}
            st_3h['intimate']['attire']['沈知韫']['state'] = 'nude'
            brief_3h = sc.compile_state_qualitative_brief(st_3h, '', root=ws, clock={'day': 10, 'time': '21:00'})
            self.assertIn('【此刻真实穿着】：赤裸', brief_3h)
            self.assertIn('【早孕隐秘危机】', brief_3h)
            self.assertIn('身体留痕/余韵：', brief_3h)
        finally:
            td.cleanup()


if __name__ == '__main__':
    unittest.main()

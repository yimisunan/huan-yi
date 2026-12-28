import copy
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

import agy_story_worker as aw
import interaction_runtime as ir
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


cleaner = _load_mod('存档清理器.py', 'phase1a_cleaner')
opening = _load_mod('存档开局随机盲盒.py', 'phase1a_opening')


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
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns('.story-reading', '__pycache__'))
        elif src.is_file():
            shutil.copy2(src, dst)
    return ws


def _complete_playback(svc, ws):
    seg = ir.segment(ws, svc.store._files())
    total = len(seg['messages'])
    ep = svc._save_epoch()
    for r in range(1, total + 1):
        svc.playback_progress({
            'save_epoch': ep,
            'segment_id': seg['id'],
            'revealed': r,
            'completed': False,
        })
    svc.playback_progress({
        'save_epoch': ep,
        'segment_id': seg['id'],
        'revealed': total,
        'completed': True,
    })
    return seg


class Phase1ASaveMemoryTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # P0-10: Project rules filtering, precedence lock, and 0-byte Zone 1 overflow
    # ------------------------------------------------------------------
    def test_01_p0_10_project_rules_exclude_dev_and_zero_zone1_overflow(self):
        files = aw.collect_project_rule_files()
        names = [n for n, _ in files]
        self.assertNotIn('dev-guardrails.md', names)
        self.assertNotIn('main-branch.md', names)
        self.assertIn('FORMAT & PERSPECTIVE PRECEDENCE', aw.STAGE1_RUNTIME_LOCK_TEXT)

        # Worst-case 3-heroine stage3 + vigilance + intimate Zone 1
        st = save_store.default_state()
        for h in save_store.HEROINES:
            st['panels'][h].update({'好感': 85, '羞耻': 25, '堕落': 75, '欲望': 80})
            st['presence'][h] = {'location': '徐家主宅', 'reason': '主宅'}
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '主宅'}
        st['vigilance']['目标']['苏婉青']['警惕'] = 55
        st['intimate']['scene_active'] = True
        st['intimate']['privacy'] = 'locked_private'
        mem_txt = save_store.render_memory_txt(st, save_store.default_memory_store())
        view_state = {
            'location': '徐家主宅',
            'cast': list(save_store.HEROINES),
            'panels': st['panels'],
            'presence': st['presence'],
            'vigilance': st['vigilance'],
            'intimate': st['intimate'],
            'mechanics': st['mechanics'],
        }
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        z1 = sc.build_zone1_scene(ROOT, view_state, list(save_store.HEROINES), (), mem_txt, mode='dual_stream_v2')

        with tempfile.TemporaryDirectory(prefix='tmp_p1a_rules-') as td:
            td_p = Path(td)
            rules_dir = td_p / '.agent' / 'rules'
            with mock.patch.object(aw, 'STAGE1_CWD', td_p), \
                 mock.patch.object(aw, 'STAGE1_RULES_DIR', rules_dir):
                # Default budget (18500): zero overflow even with project-rules.md
                overflow, stats = aw.prepare_stage1_rules(z0, z1, include_project_rules=True)
                self.assertEqual(overflow, '', f'Expected zero overflow, got {len(overflow)} chars (stats={stats})')
                self.assertEqual(stats['overflow_bytes'], 0)
                self.assertNotIn('dev-guardrails.md', stats['project_rules'])
                self.assertNotIn('main-branch.md', stats['project_rules'])
                written = sorted(p.name for p in rules_dir.glob('*.md'))
                self.assertTrue(any(n.startswith('02_zone0_global') for n in written))
                self.assertTrue(any(n.startswith('03_zone1_scene') for n in written))

                # Even with tight budget=12000, Zone 0 and Zone 1 MUST stay inlined (never evicted by project rules)
                overflow_tight, _ = aw.prepare_stage1_rules(
                    z0, z1, include_project_rules=True, rules_token_budget=12000,
                )
                written_tight = sorted(p.name for p in rules_dir.glob('*.md'))
                self.assertTrue(any(n.startswith('02_zone0_global') for n in written_tight))
                self.assertTrue(any(n.startswith('03_zone1_scene') for n in written_tight))
                if aw.collect_project_rule_files():
                    self.assertTrue(len(overflow_tight) > 0)

                # Legacy config budget=16500 auto-upgrades to 18500 on load_config
                cfg_p = td_p / 'cfg.json'
                cfg_p.write_text(json.dumps({'primary': {'rules_token_budget': 16500}}), encoding='utf-8')
                loaded_cfg = aw.load_config(cfg_p)
                self.assertEqual(loaded_cfg['primary']['rules_token_budget'], 18500)

    # ------------------------------------------------------------------
    # P0-9: _delivery_scope decouples anchors & per-turn ticking counters
    # ------------------------------------------------------------------
    def test_02_p0_9_delivery_scope_stable_across_anchors_and_timers(self):
        state = {
            'location': '徐家主宅',
            'cast': ['沈知韫'],
            'intimate': {
                'present_actors': ['沈知韫'],
                'sub_location': '客厅茶几旁',
                'privacy': 'open_public',
                'scene_active': False,
                'tipsy_turns': {'沈知韫': 3},
                'afterglow_window': {'沈知韫': {'turns': 3}},
                'withdrawal_tracker': {'沈知韫': {'turns': 3}},
            },
        }
        mem = {'anchors': []}
        base_scope = ir._delivery_scope(state, mem, '我递上一杯温水')

        # 5 turns of anchor additions, timer ticks 3->2->1->0, sub_location tweaks, and contact_stopped phrasing
        for step in range(1, 5):
            st_i = copy.deepcopy(state)
            st_i['intimate']['sub_location'] = f'客厅沙发第{step}角'
            st_i['intimate']['privacy'] = 'semi_open' if step % 2 else 'open_public'
            st_i['intimate']['tipsy_turns']['沈知韫'] = max(0, 3 - step)
            st_i['intimate']['afterglow_window']['沈知韫']['turns'] = max(0, 3 - step)
            st_i['intimate']['withdrawal_tracker']['沈知韫']['turns'] = max(0, 3 - step)
            mem_i = {'anchors': [{'id': f'A-{k:03d}', 'text': f'新锚点{k}', 'known_by': ['徐志北', '沈知韫']} for k in range(step)]}
            txt_i = '停一下，别碰了' if step == 3 else '继续聊家常'
            self.assertEqual(ir._delivery_scope(st_i, mem_i, txt_i), base_scope, f'Unexpected scope churn at step={step}')

        # Same-location lock flips, intimate transitions, and room actor moves/reorders keep scope stable
        # (private eavesdrop isolation is handled by B2 private_witness_set guard + Zone 2 room_scope).
        st_priv = copy.deepcopy(state)
        st_priv['intimate']['privacy'] = 'locked_private'
        self.assertEqual(ir._delivery_scope(st_priv, mem, '关上门'), base_scope)

        st_act = copy.deepcopy(state)
        st_act['intimate']['scene_active'] = True
        self.assertEqual(ir._delivery_scope(st_act, mem, '贴近'), base_scope)

        # Hard boundaries MUST rotate scope: broad cast change and location change
        st_cast = copy.deepcopy(state)
        st_cast['cast'] = ['沈知韫', '苏婉青']
        st_cast['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        cast_scope = ir._delivery_scope(st_cast, mem, '寒暄')
        self.assertNotEqual(cast_scope, base_scope)

        # Same broad cast across rooms or reordered present_actors MUST keep scope stable
        st_room_sub = copy.deepcopy(st_cast)
        st_room_sub['intimate']['present_actors'] = ['苏婉青']
        self.assertEqual(ir._delivery_scope(st_room_sub, mem, '回客厅'), cast_scope)
        st_room_rev = copy.deepcopy(st_cast)
        st_room_rev['intimate']['present_actors'] = ['苏婉青', '沈知韫']
        self.assertEqual(ir._delivery_scope(st_room_rev, mem, '入餐厅'), cast_scope)

        st_loc = copy.deepcopy(state)
        st_loc['location'] = '公司'
        self.assertNotEqual(ir._delivery_scope(st_loc, mem, '办公'), base_scope)

    # ------------------------------------------------------------------
    # P0-1 & P0-5: Reroll guard on pure-dialogue saves + pending-cluster guard on new_game/restore_save
    # ------------------------------------------------------------------
    def test_03_p0_1_and_p0_5_reroll_and_pending_cluster_guards(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p1a_guards-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-p1a', scenario_id='zhiyun_sunday_noon')
            svc = StoryService(ws)
            svc.start()
            ep = svc._save_epoch()

            # Create a manual slot to test restore_save guard later
            snap = svc.snapshot_save({'save_epoch': ep, 'label': '开局留档'})
            slot_id = snap['slot']['id']
            self.assertTrue(svc.list_prologues()['can_reroll'])

            # Simulate 2 pure-dialogue turns where data.interaction.actions stayed 0 but runtime.action_index == 2
            st, ly, rc = save_store.load_bundle(ws)
            st['runtime']['action_index'] = 2
            data_path = ws / 'data.json'
            data_obj = json.loads(data_path.read_text(encoding='utf-8'))
            data_obj.setdefault('interaction', {})['actions'] = 0
            save_store.save_bundle(ws, st, ly, rc, data_dict=data_obj)
            data_path.write_text(json.dumps(data_obj, ensure_ascii=False), encoding='utf-8')

            summary = cleaner.current_save_summary(ws)
            self.assertEqual(summary['actions'], 2)
            pro = svc.list_prologues()
            self.assertEqual(pro['actions'], 2)
            self.assertFalse(pro['can_reroll'])
            with self.assertRaises(rr.ConflictError):
                svc.new_game({
                    'request_id': 'reroll-pure-dialogue-deny',
                    'save_epoch': svc._save_epoch(),
                    'confirm': 'new_game',
                    'reroll_only': True,
                })

            # Reset action_index back to 0, add 1 unsealed cluster beat -> blocks reroll, new_game, and restore_save!
            st['runtime']['action_index'] = 0
            save_store.save_bundle(ws, st, ly, rc, data_dict=data_obj)
            scluster.append_beat(
                ws,
                save_epoch=svc._save_epoch(),
                base_revision=rr._revision(svc.store._files()),
                location='徐家主宅',
                cast=['沈知韫'],
                last_committed_sequence=1,
                request_id='beat-p1a-1',
                player_input='我端茶轻声寒暄',
                selection={'segment_id': 'init-p1a', 'option_id': 'A'},
                provisional_cost=2,
                provisional_vigor=0,
                foreground_text='[N] 室内微暗。\n---DECISION---\nPROMPT: 接下来？\nA: 喝茶\nB: 闲聊\nC: 试探',
                messages=[{'kind': 'narration', 'speaker': '', 'text': '室内微暗。'}],
                decision={'prompt': '接下来？', 'options': [{'id': 'A', 'text': '喝茶'}, {'id': 'B', 'text': '闲聊'}, {'id': 'C', 'text': '试探'}]},
            )
            self.assertFalse(svc.list_prologues()['can_reroll'])
            with self.assertRaisesRegex(rr.ConflictError, 'cluster_seal_required'):
                svc.new_game({
                    'request_id': 'ng-blocked-by-cluster',
                    'save_epoch': svc._save_epoch(),
                    'confirm': 'new_game',
                })
            with self.assertRaisesRegex(rr.ConflictError, 'cluster_seal_required'):
                svc.restore_save({
                    'request_id': 'rs-blocked-by-cluster',
                    'save_epoch': svc._save_epoch(),
                    'slot_id': slot_id,
                    'confirm': 'restore_save',
                })

            # Explicit discard_pending_cluster=True unlocks restore_save cleanly
            res_rs = svc.restore_save({
                'request_id': 'rs-explicit-discard',
                'save_epoch': svc._save_epoch(),
                'slot_id': slot_id,
                'confirm': 'restore_save',
                'discard_pending_cluster': True,
            })
            self.assertEqual(res_rs['status'], 'restored')

    # ------------------------------------------------------------------
    # P0-4: cancelled -> retry MUST re-stage pending undo snapshot
    # ------------------------------------------------------------------
    def test_04_p0_4_cancel_then_retry_restages_pending_undo(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p1a_undo-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-undo', scenario_id='zhiyun_sunday_noon')
            svc = StoryService(ws)
            svc.start()
            # Complete prologue playback so a turn can be created
            seg = _complete_playback(svc, ws)

            rev = rr._revision(svc.store._files())
            req_id = 'turn-cancel-retry-1'
            sp.create(svc, {
                'request_id': req_id,
                'base_revision': rev,
                'action': '我坐到桌边倒茶。',
                'entry_mode': ir.MODE,
                'save_epoch': svc._save_epoch(),
                'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            })
            self.assertTrue(svc._has_pending_undo(req_id))

            # Cancel discards pending undo snapshot
            sp.cancel(svc, req_id)
            self.assertFalse(svc._has_pending_undo(req_id))

            # Retry the cancelled job MUST re-stage pending undo snapshot before reserving
            sp.retry(svc, req_id, {})
            self.assertTrue(svc._has_pending_undo(req_id))

    # ------------------------------------------------------------------
    # P0-6: Non-wet-cloth "湿润/浸湿" prose must NOT wipe scene_known_by
    # ------------------------------------------------------------------
    def test_05_p0_6_wet_word_without_fabric_fact_preserves_scene_known_by(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p1a_wet-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-wet', scenario_id='zhiyun_sunday_noon')
            svc = StoryService(ws)
            svc.start()
            seg = _complete_playback(svc, ws)

            files = svc.store._files()
            rev = rr._revision(files)
            st_pre, _, _ = save_store.load_bundle(ws, files)
            clk = st_pre['runtime']['clock']
            sp.create(svc, {
                'request_id': 'wet-eyes-turn-1',
                'base_revision': rev,
                'action': '我递上温热手帕轻声宽慰她。',
                'entry_mode': ir.MODE,
                'save_epoch': svc._save_epoch(),
                'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
            })
            tasks_w = svc._read()
            job_w = tasks_w['jobs']['wet-eyes-turn-1']
            job_w['status'] = 'validating'
            svc._write(tasks_w)
            body = {
                'schema_version': 3,
                'entry_mode': ir.MODE,
                'request_id': 'wet-eyes-turn-1',
                'base_revision': job_w['working_revision'],
                'input': '我递上温热手帕轻声宽慰她。',
                'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
                'operation': None,
                'handoff': '',
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '窗外骤雨斜打，沈知韫眼眶微微湿润，衣袖也被檐水浸湿一角。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '谢谢你，志北，刚才是我失态了。'},
                ],
                'decision': {
                    'prompt': '她情绪稍稳，接下来？',
                    'options': [
                        {'id': 'A', 'text': '继续安抚她。'},
                        {'id': 'B', 'text': '轻拍她的手背。'},
                        {'id': 'C', 'text': '顺势问起旧事。'},
                    ],
                },
                'audit': {
                    'required_reads_verified': True, 'origin': 'player_action',
                    'reservation': job_w['reservation'],
                    'checks': {'intent': '日常宽慰', 'knowledge': '在场共知', 'action': '递手帕安抚', 'pace': '推进5分钟'},
                },
                'resolution': {
                    'category': 'A',
                    'basis': '常规递手帕宽慰，无越界接触。',
                    'clock': {'day': clk['day'], 'time': '12:10', 'basis': '交谈10分钟'},
                    'events': [],
                    'memory': {
                        'fact': '窗外下雨令沈知韫眼眶湿润、衣袖微被雨水浸湿，徐志北递上手帕温和宽慰。',
                        'anchor_ops': [{'op': 'add', 'kind': 'milestone', 'importance': 3, 'text': '沈知韫眼眶湿润时接过徐志北递上的温热手帕'}],
                        'chronicle_digest': '',
                        'tags': [],
                    },
                    'conditions': {
                        'intensity': 'A', 'effective_progress': True, 'scene': '主宅午后雨中安抚',
                        'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
                    },
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
            }
            svc.store.submit(body)
            _, ly_after, rc_after = save_store.load_bundle(ws)
            pb_kb = (ly_after.get('pending_buffer') or {}).get('known_by') or []
            self.assertIn('沈知韫', pb_kb, f'Heroine wiped from pending_buffer known_by: {pb_kb}')
            self.assertTrue(any('沈知韫' in (a.get('known_by') or []) for a in ly_after.get('anchors') or []))
            last_seg = rc_after['segments'][-1]
            self.assertIn('沈知韫', last_seg.get('messages_known_by') or [])

    # ------------------------------------------------------------------
    # P1-7 & P1-11: continuity_hook tail trim, CLK_XCY pause, use_item cap, impressions=4
    # ------------------------------------------------------------------
    def test_06_p1_7_and_p1_11_deterministic_bugfixes(self):
        # 1. continuity_hook keeps newest trailing lines, NOT oldest prefix
        old_lines = '\n'.join(f'[N]旧段落第{i}句，长度填充内容ABCDEFGH。' for i in range(20))
        newest_line = '[D:沈知韫]这就是紧接本轮的最新尾句！'
        hook = f'{old_lines}\n{newest_line}'
        trimmed = ir._trim_continuity_hook_tail(hook, 360)
        self.assertLessEqual(len(trimmed), 360)
        self.assertIn(newest_line, trimmed)
        self.assertNotIn('旧段落第0句', trimmed)

        # 2. advance_director_dict respects save_state when Xu Chengye is home (CLK_XCY pauses)
        dstate = save_store.default_director()
        dstate['clock_tick_acc'] = 10
        dstate['offstage_clocks'] = {
            'CLK_XCY': {'p': 0, 'ph': 0, 'so': False, 'cd': 0},
            'CLK_SHEN': {'p': 3, 'ph': 0, 'so': False, 'cd': 0},
            'CLK_SU': {'p': 3, 'ph': 0, 'so': False, 'cd': 0},
            'CLK_XNW': {'p': 3, 'ph': 0, 'so': False, 'cd': 0},
        }
        st_home = save_store.default_state()
        st_home['vigilance']['位置'] = '徐家主宅'
        st_home['presence']['徐承邺'] = {'location': '徐家主宅', 'reason': '返宅'}
        updated = sp.advance_director_dict(
            ROOT, dstate, location='公司', director_roll={'triggered': False},
            effective_progress=True, had_events=False, memory_fact='',
            active_cast=[], new_clock={'day': 2, 'time': '10:00'}, day_crossed=False,
            save_state=st_home,
        )
        self.assertEqual(updated['offstage_clocks']['CLK_XCY']['p'], 0, 'CLK_XCY should NOT tick when 徐承邺 is home')

        # 3. npc_mind.impressions retains up to 4 items across normalize_state & advance_npc_mind
        st_imp = save_store.default_state()
        st_imp['npc_mind']['沈知韫']['impressions'] = [
            {'text': f'独立记忆印象条目#{i}', 'ttl': 5} for i in range(1, 5)
        ]
        norm_imp = save_store.normalize_state(copy.deepcopy(st_imp))
        self.assertEqual(len(norm_imp['npc_mind']['沈知韫']['impressions']), 4)

        sp.advance_npc_mind(
            norm_imp,
            mind_updates=None,
            active_cast=['沈知韫'],
            events={},
            new_clock={'day': 1, 'time': '13:00'},
            day_crossed=False,
            overnight=False,
        )
        self.assertEqual(len(norm_imp['npc_mind']['沈知韫']['impressions']), 4)

        # 4. Standalone use_item quantity cap deducts capped eff_use_qty, not raw excess quantity
        with tempfile.TemporaryDirectory(prefix='tmp_p1a_usecap-') as td:
            ws = _copy_isolated_workspace(Path(td))
            opening.initialize_prologue(ws, 'init-cap', scenario_id='zhiyun_sunday_noon')
            st_c, ly_c, rc_c = save_store.load_bundle(ws)
            st_c['items']['active'].append(save_store.normalize_item_dict({
                'id': 'ITEM-901',
                'name': '沉香微醺丸',
                'type': '消耗品',
                'category': 'sensual',
                'grade': 'T1',
                'usage_mode': 'consumable_target',
                'quantity': 5,
                'status': '仓库中',
                'target': '未使用',
                'location': '徐志北',
                'desc': '温和香丸',
                'system_effect': 'buff:沉香暖意:3:L1:sensual:actor:温和香丸',
            }))
            save_store.save_bundle(ws, st_c, ly_c, rc_c)
            svc = StoryService(ws)
            svc.start()
            seg = _complete_playback(svc, ws)
            files = svc.store._files()
            rev = rr._revision(files)
            clk = st_c['runtime']['clock']
            # Base duration = 3 turns -> max_addable = 4 - 3 = 1 -> eff_use_qty = min(4, 2) = 2 (NOT 4!)
            op_use = {'code': 'use_item', 'item_id': 'ITEM-901', 'quantity': 4, 'target': '沈知韫'}
            sp.create(svc, {
                'request_id': 'use-cap-standalone-1',
                'base_revision': rev,
                'action': '我悄悄把沉香微醺丸点在沈知韫身旁的香炉里。',
                'entry_mode': ir.MODE,
                'save_epoch': svc._save_epoch(),
                'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
                'operation': op_use,
            })
            tasks_u = svc._read()
            job_u = tasks_u['jobs']['use-cap-standalone-1']
            job_u['status'] = 'validating'
            svc._write(tasks_u)
            body = {
                'schema_version': 3,
                'entry_mode': ir.MODE,
                'request_id': 'use-cap-standalone-1',
                'base_revision': job_u['working_revision'],
                'input': '我将沉香微醺丸溶入温茶递给沈知韫喝下。',
                'selection': {'segment_id': seg['id'], 'option_id': 'CUSTOM'},
                'operation': op_use,
                'handoff': '',
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '你将沉香微醺丸溶入温茶递给沈知韫，她接过茶盏小口饮下。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '这茶香气倒是挺舒缓的。'},
                ],
                'decision': {
                    'prompt': '香气渐起，接下来？',
                    'options': [
                        {'id': 'A', 'text': '陪她喝茶。'},
                        {'id': 'B', 'text': '靠近寒暄。'},
                        {'id': 'C', 'text': '顺势试探。'},
                    ],
                },
                'audit': {
                    'required_reads_verified': True, 'origin': 'player_action',
                    'reservation': job_u['reservation'],
                    'checks': {'intent': '点香', 'knowledge': '常规', 'action': '使用香丸', 'pace': '推进5分钟'},
                },
                'resolution': {
                    'category': 'A',
                    'basis': '使用消耗品香丸。',
                    'clock': {'day': clk['day'], 'time': '12:10', 'basis': '推进10分钟'},
                    'events': [],
                    'memory': {'fact': '徐志北点起沉香微醺丸。', 'anchor_ops': [], 'chronicle_digest': '', 'tags': []},
                    'conditions': {
                        'intensity': 'A', 'effective_progress': True, 'scene': '点香',
                        'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
                    },
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
            }
            svc.store.submit(body)
            st_after, _, _ = save_store.load_bundle(ws)
            rem_item = next(x for x in st_after['items']['active'] if x['id'] == 'ITEM-901')
            # Started with 5, requested 4, capped to 2 -> MUST have 3 remaining (buggy code left 1!)
            self.assertEqual(rem_item['quantity'], 3, f'Standalone use_item over-deducted inventory: {rem_item}')


if __name__ == '__main__':
    unittest.main()

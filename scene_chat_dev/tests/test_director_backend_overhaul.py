#!/usr/bin/env python3
"""Phase 3 Track 3 overhaul regression suite:
Pure backend parameters, Living Director dual-track & clocks, cluster_seal director/echo sync,
unrelieved streak offstage lifecycle, milestone_echo RPG sanitization, arrival_outlook exposure-edge,
micro_phone channel_hint fix, first_triggers Zone 2 aftershock, v1 removal & strict +0 static prefix.
"""
from __future__ import annotations

import copy
import inspect
import json
import random
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import micro_interaction as mi
import round_runtime as rr
import save_store
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp
import story_service as ss


def _make_isolated_root() -> tuple[tempfile.TemporaryDirectory, Path]:
    td = tempfile.TemporaryDirectory(prefix='tmp_dir_backend-')
    root = Path(td.name)
    for rel in (
        'injection_core.py',
        'interaction_runtime.py',
        'round_runtime.py',
        'save_store.py',
        'story_compiler.py',
        'story_progression.py',
        'story_service.py',
        'scene_cluster.py',
        'micro_interaction.py',
        'relationship_query.py',
        'voice_director.py',
        'story_wager.py',
    ):
        src = ROOT / rel
        if src.exists():
            shutil.copy2(src, root / rel)
    shutil.copytree(ROOT / 'txt文件', root / 'txt文件')
    st = save_store.default_state()
    st['runtime']['clock'] = {'day': 2, 'time': '21:30'}
    st['runtime']['weekday'] = '周二'
    st['runtime']['action_index'] = 5
    st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '主宅客厅'}
    st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '书房批文'}
    st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '公寓休息'}
    st['presence']['徐念薇'] = {'location': '工作室', 'reason': '画室作画'}
    st['cast'] = ['沈知韫']
    save_store.save_bundle(root, st, save_store.default_layers())
    return td, root


class _FixedRng:
    def __init__(self, vals):
        self._vals = list(vals)
        self._idx = 0

    def random(self):
        v = self._vals[self._idx % len(self._vals)]
        self._idx += 1
        return v

    def choice(self, seq):
        return seq[0]

    def choices(self, population, weights=None, k=1):
        return [population[0] for _ in range(k)]


class DirectorBackendOverhaulTests(unittest.TestCase):
    def test_01_effective_state_director_injection_and_frontend_blindness(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['director']['scene_location'] = '徐家主宅'
            st['director']['scene_turns'] = 12
            st['director']['pending_seeds'] = [
                {'seed_id': 'SEED_KS_RETURN_SHEN', 'summary': '真丝丝袜已暗中放回沈知韫处', 'age': 1},
            ]
            st['intimate']['scene_active'] = True
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            save_store.save_bundle(root, st, ly)

            service = ss.StoryService(root)
            view_out = ir.view(service.store)
            self.assertNotIn('director', view_out, 'ir.view() must keep director strictly hidden from frontend')

            files = service.store._files()
            prepared = {
                'base_revision': rr._revision(files),
                'current_round': 1,
                'snapshot': {n: (b.decode('utf-8') if b is not None else None) for n, b in files.items()},
            }
            req_id = 'req-dir-inject-01'
            res_stub = {'quote': {'kind': 'action', 'total': 3, 'before': 100}}
            ctx = ir.packet(service, prepared, req_id, '轻声安抚她', reservation=res_stub, lazy_live_txt=True)
            rr._atomic(service._blob(req_id, '.context.json'), rr._json(ctx))
            job = {
                'request_id': req_id,
                'lease': 'lease-01',
                'save_epoch': service._save_epoch(),
                'status': 'generating',
            }
            mat = ir.material_delivery_v2(service, req_id, job, 'chat-1', 'p-1', options={'protocol_mode': 'dual_stream_v2'})
            delta = json.loads(mat['input_text'])
            qual_blob = json.dumps(delta.get('qualitative_state') or {}, ensure_ascii=False)
            self.assertIn('失物悄然归位悬念', qual_blob, 'SEED_KS_RETURN_SHEN must revive in live Zone 2')
            self.assertIn('事后收束出口', delta.get('output_format') or '', 'long_scene_exit >= 12 must revive in live Zone 2')
        finally:
            td.cleanup()

    def test_02_cluster_seal_zero_phantom_roll_and_dedup_echoes(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['shop']['echoes'] = [
                {'id': 'shop_redeemed:SHOP-001@1', 'kind': 'shop_redeemed', 'ref': 'SHOP-001@1', 'summary': '商城兑换「暖光香烛」×1（-50积分，ITEM-001）'},
            ]
            save_store.save_bundle(root, st, ly)
            service = ss.StoryService(root)
            epoch = service._save_epoch()
            real_roll = {
                'triggered': True,
                'mode': 'preset_beat',
                'event_id': 'BEAT-T2-EROTIC-SHEN-STUDY',
                'category': 'erotic_accident',
                'channel_hint': 'object_trace',
                'motif': 'shen_study_silk',
                'objective_event': '丝袜滑落边缘被桌角勾住',
                'required_cast': ['沈知韫'],
                'scene_turns_in_place': 2,
            }
            cl, beat1 = scluster.append_beat(
                root,
                save_epoch=epoch,
                base_revision='rev-1',
                location='徐家主宅',
                cast=['沈知韫'],
                last_committed_sequence=1,
                request_id='beat-1',
                player_input='靠近书桌边',
                selection={'segment_id': 's1', 'option_id': 'B'},
                provisional_cost=3,
                provisional_vigor=0,
                foreground_text='[N] 书房灯光柔和。\n---DECISION---\nPROMPT: 接下来？\nA: 停下\nB: 凑近\nC: 越界',
                messages=[{'kind': 'narration', 'speaker': '', 'text': '书房灯光柔和。'}],
                decision={'prompt': '接下来？', 'options': [{'id': 'A', 'text': '停下'}, {'id': 'B', 'text': '凑近'}, {'id': 'C', 'text': '越界'}]},
                director_roll=real_roll,
                delivered_echo_ids=['shop_redeemed:SHOP-001@1'],
            )
            meta = scluster.collect_cluster_director_meta(cl)
            self.assertTrue(meta['heroine_beat_fired'])
            self.assertEqual(meta['event_ids'], ['BEAT-T2-EROTIC-SHEN-STUDY'])
            self.assertEqual(meta['delivered_echo_ids'], ['shop_redeemed:SHOP-001@1'])

            files = service.store._files()
            prepared = {
                'base_revision': rr._revision(files),
                'current_round': 1,
                'snapshot': {n: (b.decode('utf-8') if b is not None else None) for n, b in files.items()},
            }
            # Beat 2 with cluster_director_meta must NOT re-deliver shop_redeemed:SHOP-001@1
            res_stub = {'quote': {'kind': 'action', 'total': 3, 'before': 100}}
            ctx_b2 = ir.packet(service, prepared, 'req-beat-2', '继续低声试探', reservation=res_stub, lazy_live_txt=True, cluster_director_meta=meta)
            self.assertEqual(ctx_b2['delivered_echo_ids'], [], 'Beat 2 must not replay already-delivered cluster echo')
            rr._atomic(service._blob('req-beat-2', '.context.json'), rr._json(ctx_b2))
            mat_b2 = ir.material_delivery_v2(
                service, 'req-beat-2',
                {'request_id': 'req-beat-2', 'lease': 'l-2', 'save_epoch': epoch, 'status': 'generating'},
                'chat-1', 'p-1', options={'protocol_mode': 'dual_stream_v2'},
            )
            delta_b2 = json.loads(mat_b2['input_text'])
            self.assertNotIn('milestone_echo', delta_b2, 'Stage 1 Zone 2 on beat 2 must omit already-delivered echo')

            # Cluster seal must NOT invoke sp.roll_director_beat() (zero phantom roll!)
            bundle = scluster.build_batch_stage2_bundle(cl)
            self.assertEqual(len(bundle['director_rolls']), 1)
            self.assertEqual(bundle['delivered_echo_ids'], ['shop_redeemed:SHOP-001@1'])
            with mock.patch.object(sp, 'roll_director_beat', side_effect=AssertionError('phantom roll called on seal!')):
                ctx_seal = ir.packet(
                    service, prepared, 'req-seal-1', bundle['combined_input'],
                    reservation=res_stub,
                    lazy_live_txt=True,
                    cluster_seal_meta={
                        'cluster_seal': True,
                        'cluster_beat_count': 2,
                        'director_rolls': bundle['director_rolls'],
                        'delivered_echo_ids': bundle['delivered_echo_ids'],
                    },
                )
            self.assertEqual(ctx_seal['director_roll']['event_id'], 'BEAT-T2-EROTIC-SHEN-STUDY')
            self.assertEqual(len(ctx_seal.get('cluster_director_rolls') or []), 1)
            self.assertEqual(ctx_seal['delivered_echo_ids'], ['shop_redeemed:SHOP-001@1'])

            # advance_director_dict advances scene_turns by beat_steps and records cooldown once
            d_after = sp.advance_director_dict(
                root, st['director'],
                location='徐家主宅',
                director_roll=ctx_seal['director_roll'],
                effective_progress=True,
                had_events=True,
                memory_fact='书房暗涌',
                active_cast=['沈知韫'],
                new_clock={'day': 2, 'time': '21:40'},
                beat_steps=3,
                extra_director_rolls=ctx_seal['cluster_director_rolls'],
            )
            self.assertEqual(d_after['scene_turns'], 3)
            self.assertEqual(d_after['heroine_cd'], 1)
            self.assertEqual(d_after['event_cooldowns'].get('__EROTIC_CATEGORY__'), 2)
        finally:
            td.cleanup()

    def test_03_unrelieved_streak_offstage_preservation_and_reset_boundaries(self):
        td, root = _make_isolated_root()
        old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
        try:
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
            st, ly, _ = save_store.load_bundle(root)
            st['counters']['空耗_连续未纾解_苏婉青'] = 2
            st['panels']['苏婉青']['欲望'] = 82
            save_store.save_bundle(root, st, ly)

            base_body = {
                'current_round': 2,
                'memory_deltas': {'round_conditions': {'intensity': 'A', 'effective_progress': True, 'scene': '徐家主宅', 'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': []}},
                'micro_state_changes': {}, 'counter_updates': {}, 'system_log': '',
                'shame_events': {}, 'depravity_events': {}, 'ds_events': {},
                'affection_events': {}, 'host_events': [], 'vigilance_events': {},
            }
            # Offstage 0h: preserved at 2
            _, _, _, c0 = rr._derive_lifecycle(ic, base_body, st, active_cast=['沈知韫'], elapsed_hours=0)
            self.assertEqual(c0['空耗_连续未纾解_苏婉青'], 2)
            # Offstage >=2h: decays 2 -> 1
            _, _, _, c2 = rr._derive_lifecycle(ic, base_body, st, active_cast=['沈知韫'], elapsed_hours=2)
            self.assertEqual(c2['空耗_连续未纾解_苏婉青'], 1)
            # DS_11 still rejected
            bad_body = copy.deepcopy(base_body)
            bad_body['ds_events'] = {'苏婉青': [ic._event_tag('DS_11')]}
            with self.assertRaises(rr.RoundError):
                rr._derive_lifecycle(ic, bad_body, st, active_cast=['苏婉青'])
        finally:
            ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem
            td.cleanup()

    def test_04_world_beats_192_locations_keepsake_seeds_and_dual_phase_clocks(self):
        cat = sp.load_world_beats(ROOT)
        beats = cat['beats']
        self.assertEqual(len(beats), 203)
        self.assertEqual(sum(1 for b in beats if b.get('category') == 'erotic_accident'), 150)
        valid_locs = set(ir.policy(ROOT)['locations'])
        for b in beats:
            for loc in (b.get('locations') or ()):
                self.assertIn(loc, valid_locs, f"Beat {b.get('id')} has invalid location {loc!r}")

        by_id = {b['id']: b for b in beats}
        self.assertIn('BEAT-T3-EROTIC-KS-RETURN-SU', by_id)
        self.assertEqual(by_id['BEAT-T3-EROTIC-KS-RETURN-SU'].get('requires_seed'), 'SEED_KS_RETURN_SU')
        self.assertIn('BEAT-T3-EROTIC-KS-RETURN-XU', by_id)
        self.assertEqual(by_id['BEAT-T3-EROTIC-KS-RETURN-XU'].get('requires_seed'), 'SEED_KS_RETURN_XU')

        # All 4 clocks have mid_deep_omen & mid_deep_landing on every phase
        for cid, clk in (cat.get('offstage_clocks') or {}).items():
            for ph in clk.get('phases') or ():
                self.assertTrue(ph.get('mid_deep_omen'), f'{cid} phase missing mid_deep_omen')
                self.assertTrue(ph.get('mid_deep_landing'), f'{cid} phase missing mid_deep_landing')

        # Dual-phase clock output check: early vs deep
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['director']['global_cooldown'] = 0
            st['director']['heroine_cd'] = 2  # force routine track
            st['director']['turns_since_beat'] = 10
            st['director']['offstage_clocks'] = {'CLK_XCY': {'p': 3, 'ph': 0, 'so': False, 'cd': 0}}
            st['panels']['沈知韫'].update({'好感': 50, '堕落': 0, '羞耻': 92})
            st['panels']['苏婉青'].update({'好感': 50, '堕落': 0, '羞耻': 92})
            st['panels']['徐念薇'].update({'好感': 50, '堕落': 0, '羞耻': 92})
            save_store.save_bundle(root, st, ly)
            mem = (root / rr.FILES[0]).read_text(encoding='utf-8')

            early_roll = sp.roll_director_beat(
                root, {'location': '徐家主宅', 'cast': ['沈知韫'], 'director': st['director'], 'panels': st['panels'], 'vigilance': st['vigilance'], 'intimate': st['intimate']},
                mem, {'clock': {'day': 2, 'time': '21:30'}}, '周二',
                rng=_FixedRng([0.01, 0.55, 0.01]),
            )
            self.assertTrue(early_roll.get('triggered'))
            self.assertEqual(early_roll.get('mode'), 'offstage_clock')
            self.assertIn(cat['offstage_clocks']['CLK_XCY']['phases'][0]['soft_omen'], early_roll.get('objective_event') or '')

            st['panels']['沈知韫'].update({'好感': 85, '堕落': 45, '羞耻': 45})
            deep_roll = sp.roll_director_beat(
                root, {'location': '徐家主宅', 'cast': ['沈知韫'], 'director': st['director'], 'panels': st['panels'], 'vigilance': st['vigilance'], 'intimate': st['intimate']},
                mem, {'clock': {'day': 2, 'time': '21:30'}}, '周二',
                rng=_FixedRng([0.01, 0.55, 0.01]),
            )
            self.assertTrue(deep_roll.get('triggered'))
            self.assertEqual(deep_roll.get('mode'), 'offstage_clock')
            self.assertIn(cat['offstage_clocks']['CLK_XCY']['phases'][0]['mid_deep_omen'], deep_roll.get('objective_event') or '')
        finally:
            td.cleanup()

    def test_05_director_intimate_block_rare_gate_yield_and_routine_drought(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            cfg = sp.director_config(root)
            self.assertAlmostEqual(float(cfg.get('heroine_spark_ratio', 0)), 0.45)
            self.assertAlmostEqual(float(cfg.get('rare_gate_spark_ratio', 0)), 0.15)

            # 1. intimate_active=True hard-blocks Routine track (0/100 mundane intrusions)
            st['intimate']['scene_active'] = True
            st['director']['global_cooldown'] = 0
            st['director']['turns_since_beat'] = 12
            st['director']['offstage_clocks'] = {'CLK_XCY': {'p': 4, 'ph': 0, 'so': True, 'cd': 0}}
            mem = (root / rr.FILES[0]).read_text(encoding='utf-8')
            rng = random.Random(42)
            for _ in range(100):
                r = sp.roll_director_beat(
                    root, {'location': '徐家主宅', 'cast': ['沈知韫'], 'director': st['director'], 'intimate': st['intimate'], 'panels': st['panels']},
                    mem, {'clock': {'day': 2, 'time': '21:30'}}, '周二', rng=rng,
                )
                self.assertFalse(r.get('triggered'), f'intimate_active=True must block routine/director intrusion: {r}')

            # 2. Rare situational gate (SEED_KS_RETURN_SU) yields spark_ratio -> 0.15 (>=75% curated beats)
            st['intimate']['scene_active'] = False
            st['director']['heroine_cd'] = 0
            st['director']['sensual_drought'] = 4
            st['director']['pending_seeds'] = [{'seed_id': 'SEED_KS_RETURN_SU', 'summary': '私物放回', 'age': 1}]
            st['panels']['苏婉青'].update({'好感': 75, '堕落': 30, '羞耻': 55, '欲望': 50})
            curated_hits = 0
            ks_hits = 0
            total_hits = 0
            rng2 = random.Random(2026)
            for _ in range(200):
                r = sp.roll_director_beat(
                    root,
                    {'location': '市中心顶层公寓', 'cast': ['苏婉青'], 'director': st['director'], 'intimate': st['intimate'], 'panels': st['panels'], 'counters': st['counters']},
                    mem, {'clock': {'day': 2, 'time': '21:30'}}, '周二', rng=rng2,
                )
                if r.get('triggered'):
                    total_hits += 1
                    if r.get('mode') == 'preset_beat':
                        curated_hits += 1
                    if r.get('event_id') == 'BEAT-T3-EROTIC-KS-RETURN-SU':
                        ks_hits += 1
            self.assertGreater(total_hits, 80)
            self.assertGreater(curated_hits / total_hits, 0.75, f'Expected >=75% curated beats under rare gate, got {curated_hits}/{total_hits}')
            self.assertGreater(ks_hits, 0, 'SEED_KS_RETURN_SU must fire BEAT-T3-EROTIC-KS-RETURN-SU')
        finally:
            td.cleanup()

    def test_06_milestone_echo_sanitization_zero_rpg_terms(self):
        samples = [
            ('shop_redeemed', '商城兑换「暖光香烛」×1（-50积分，ITEM-001）'),
            ('shop_custom_listed', '商城定制工坊上架「定制丝绒眼罩」（T2 · 120积分，DYN-003）'),
            ('task_completed', '「书房暗语」已达成（积分+80，经验+60；待领奖励：银质书签）'),
            ('task_reward_claimed', '领取委托 TASK-004 奖励「银质书签」（ITEM-012）'),
            ('item_combined', '将「香薰」与「秘油」融合炼制为「幽兰迷香」（ITEM-019，-100积分/-40经验）'),
            ('abyss_temper', '深渊淬炼：体力上限+10（-120经验）'),
            ('concierge_service', '黑卡私享调度：安排专车清场（-80积分）'),
            ('passive_upgraded', '对沈知韫解锁「心防微隙」（Lv.2，-90经验）'),
            ('host_skill_unlocked', '解锁宿主全局专长「暗影周旋」（-150经验）'),
            ('item_budget_upgraded', '道具恢复额度上限 10 → 16（+6，120积分）'),
            ('intel_acquired', '整理掌握商业情报「城南并购密函」（一次性筹码）'),
            ('intel_pr_suppress', '动用资本公关掐断风声（沈知韫警惕-18、苏婉青警惕-18）'),
            ('intel_leverage_refill', '借商界人脉整理再生暗牌，展开 4 次商业杠杆越界护盾'),
        ]
        forbidden = ('积分', '经验', 'SHOP-', 'DYN-', 'ITEM-', 'TASK-', 'INTEL-', '深渊淬炼', '黑卡私享', '商城', '委托', '额度', 'Lv.')
        for kind, raw in samples:
            clean = sc._sanitize_milestone_echo_for_stage1(kind, raw)
            self.assertTrue(clean.strip(), f'Empty sanitized echo for {kind}')
            for bad in forbidden:
                self.assertNotIn(bad, clean, f'Echo {kind} leaked forbidden term {bad!r}: {clean}')

    def test_07_arrival_outlook_imminent_outside_and_micro_phone_channel_hint(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['intimate']['scene_active'] = True
            st['intimate']['privacy'] = 'locked_private'
            st['arrivals']['pending'] = [
                {'who': '苏婉青', 'dest': '徐家主宅', 'eta': {'day': 2, 'time': '21:15'}, 'set_at': {'day': 2, 'time': '20:45'}, 'reason': '送来文件', 'source': 'story'},
            ]
            save_store.save_bundle(root, st, ly)
            mem = (root / rr.FILES[0]).read_text(encoding='utf-8')
            delta_s = sc.build_user_delta(
                root,
                {**st, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
                {'text': '', 'selected': [], 'omitted_count': 0, 'index': []},
                [], [], '贴近她耳畔低语', {'option_id': 'B'}, None, None,
                {'kind': 'action', 'before': 100}, st['runtime'], mem,
                mode='dual_stream_v2', include_full_anchor=True,
                weekday='周二',
            )
            delta = json.loads(delta_s)
            ao = delta.get('arrival_outlook') or {}
            entries = ao.get('entries') or []
            self.assertTrue(any(e.get('who') == '苏婉青' and e.get('imminent_outside') is True and e.get('overdue_min') == 15 for e in entries), entries)
            self.assertIn('imminent_outside', ao.get('rule') or '')

            # micro_interaction phone sync recognizes channel_hint='phone_msg' + clock_owner
            seg = {
                'id': 'seg-phone-hint-01',
                'messages': [{'kind': 'narration', 'speaker': '', 'text': '床头柜上的屏幕无声亮了一瞬，弹出一条简短的行程问询。'}],
                'audit': {
                    'director_roll': {
                        'triggered': True,
                        'mode': 'offstage_clock',
                        'clock_id': 'CLK_XCY',
                        'clock_owner': '徐承邺',
                        'channel_hint': 'phone_msg',
                    },
                },
            }
            rt_phone = mi.sync_story_phone_events(root, 'ep-1', [seg], st)
            thread = (rt_phone.get('threads') or {}).get('徐承邺') or []
            self.assertTrue(any(m.get('id') == 'story-seg-phone-hint-01' for m in thread), rt_phone)
        finally:
            td.cleanup()

    def test_08_first_triggers_aftershock_emoji_free_deltas_and_natural_chinese_growth(self):
        td, root = _make_isolated_root()
        old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
        try:
            ic.BASE_DIR = str(root)
            ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
            st, ly, _ = save_store.load_bundle(root)
            st['panels']['沈知韫'].update({'好感': 80, '羞耻': 45, '堕落': 35, '欲望': 75})
            save_store.save_bundle(root, st, ly)

            # 1st C_深度 triggers just_first_triggered
            ic.apply_story_events(
                {'shame_events': {'沈知韫': ['C烈度_深度']}, 'depravity_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                None, 1, active_cast=['沈知韫'], action_category='C', defer_task=True,
            )
            st1, _, _ = save_store.load_bundle(root)
            self.assertIn('C_深度', (st1['mechanics'].get('just_first_triggered') or {}).get('沈知韫') or [])
            brief1 = sc.compile_state_qualitative_brief(
                {**st1, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': [f"[沈知韫] 好感 80 | 羞耻 40 | 堕落 35 | 欲望 75 | 高潮 0 | 体力 90 | 内射 0次 | 怀孕 False | 被动 Lv.2"]},
                (root / rr.FILES[0]).read_text(encoding='utf-8'), root=root,
            )
            self.assertIn('生涯首次深度破界余震', json.dumps(brief1, ensure_ascii=False))

            # Next paid turn clears just_first_triggered
            ic.apply_story_events(
                {'shame_events': {}, 'depravity_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
                None, 2, active_cast=['沈知韫'], action_category='A', defer_task=True,
            )
            st2, _, _ = save_store.load_bundle(root)
            self.assertEqual(st2['mechanics'].get('just_first_triggered'), {})

            # collect_state_deltas has zero ⚡ or 🧊 emojis
            before_st = save_store.default_state()
            after_st = copy.deepcopy(before_st)
            after_st['intimate']['adrenaline_window']['沈知韫'] = {'turns': 2, 'source': '偷情险些暴露'}
            after_st['intimate']['public_mask']['沈知韫'] = {'turns': 2, 'reason': '门外有人'}
            deltas_out = sp.collect_state_deltas(before_st, after_st)
            blob_d = json.dumps(deltas_out, ensure_ascii=False)
            self.assertNotIn('⚡', blob_d)
            self.assertNotIn('🧊', blob_d)
            self.assertIn('激发转移：', blob_d)
            self.assertIn('体面面具：', blob_d)

            # Natural Chinese growth relaxation with negative guards (both_done)
            gift_rec = [{
                'recipient': '沈知韫', 'transferred': True,
                'item_id': 'ITEM-099', 'item_name': '羊绒披肩',
                'evidence': [{'result': 'accepted', 'message_index': 0}],
            }]
            parsed_g = {'cost': {'kind': 'action'}, 'sleep': {'kind': 'none'}, 'clock': {'day': 2, 'time': '21:30'}, 'events': {}, 'present': ['沈知韫']}
            st_g = save_store.default_state()
            st_g['runtime']['action_index'] = 3
            st_g['runtime']['clock'] = {'day': 2, 'time': '21:30'}
            sp.settle_growth(
                st_g, copy.deepcopy(st_g), {}, [],
                {'messages': [
                    {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫接过了羊绒披肩。'},
                    {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫把羊绒披肩仔细折好，贴身收好放进衣柜暗格里。'},
                ], 'input': '把披肩送给她'},
                parsed_g, False, gifts=gift_rec,
            )
            self.assertTrue(any(r.get('id') == 'both_done' for r in st_g['mechanics']['achievements']))

            st_neg = save_store.default_state()
            st_neg['runtime']['action_index'] = 3
            st_neg['runtime']['clock'] = {'day': 2, 'time': '21:30'}
            sp.settle_growth(
                st_neg, copy.deepcopy(st_neg), {}, [],
                {'messages': [
                    {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫看了一眼羊绒披肩。'},
                    {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫没把羊绒披肩收进衣柜，只是客气退回。'},
                ], 'input': '把披肩送给她'},
                parsed_g, False, gifts=gift_rec,
            )
            self.assertFalse(any(r.get('id') == 'both_done' for r in st_neg['mechanics']['achievements']))
        finally:
            ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem
            td.cleanup()

    def test_09_v1_auto_migration_deleted_stubs_and_static_prefix_strict_zero(self):
        # 1. Old v1 / missing settlement_policy auto-upgrades to v2
        old = save_store.default_state()
        old['mechanics']['settlement_policy'] = 'v1'
        self.assertEqual(save_store.normalize_state(old)['mechanics']['settlement_policy'], 'v2')
        old2 = save_store.default_state()
        old2['mechanics'].pop('settlement_policy', None)
        self.assertEqual(save_store.normalize_state(old2)['mechanics']['settlement_policy'], 'v2')

        # 2. Deleted stubs & dead kwargs
        self.assertNotIn('sync_txt_drift', inspect.signature(save_store.load_bundle).parameters)
        self.assertFalse(hasattr(ic, 'update_npc_roster'))
        self.assertFalse(hasattr(sp, '_LEGACY_MEMORY_KEYS'))
        self.assertFalse((ROOT / 'scene_chat_dev/evals/settlement_shadow.py').exists())
        self.assertFalse((ROOT / 'scene_chat_dev/tests/test_settlement_shadow.py').exists())

        # 3. Strict +0 static prefix lock
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        self.assertLessEqual(len(z0), 6383, f'Zone 0 static prefix drifted from 6383: {len(z0)}')

        st = save_store.default_state()
        st['cast'] = ['沈知韫', '苏婉青', '徐念薇']
        st['panels']['沈知韫']['好感'] = 50
        st['panels']['苏婉青']['好感'] = 50
        st['panels']['徐念薇']['好感'] = 50
        z1_base = sc.build_zone1_scene(
            ROOT, {**st, 'location': '主宅', 'panels': []},
            ['沈知韫', '苏婉青', '徐念薇'], (), mode='dual_stream_v2', protagonist_style='natural',
            frozen_flags={'char_stage': {'沈知韫': 'stage1', '苏婉青': 'stage1', '徐念薇': 'stage1'}, 'unlocked_secrets': [], 'vig': False, 'intl': False},
        )
        self.assertEqual(len(z1_base), 4965, f'Zone 1 (3 heroines) drifted from 4965: {len(z1_base)}')

        z1_vig = sc.build_zone1_scene(
            ROOT, {**st, 'location': '徐家主宅', 'panels': []},
            ['沈知韫', '苏婉青', '徐念薇'], (), mode='dual_stream_v2', protagonist_style='natural',
            frozen_flags={'char_stage': {'沈知韫': 'stage1', '苏婉青': 'stage1', '徐念薇': 'stage1'}, 'unlocked_secrets': [], 'vig': True, 'intl': False},
        )
        self.assertEqual(len(z1_vig), 5757, f'Zone 1 (3 heroines + vig) drifted from 5757: {len(z1_vig)}')

        s2 = sc.build_settlement_spec(
            ROOT, {**st, 'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': []},
            {'text': '', 'selected': [], 'omitted_count': 0, 'index': []},
            '打招呼', {'option_id': 'A'}, None, None,
            {'kind': 'action', 'before': 100}, st['runtime'], '',
            None, {'messages': [], 'decision': {}, 'operation': '', 'handoff': '', 'checks': {}},
            None,
        )
        self.assertEqual(len(s2['system_prompt']), 10417, f'Stage 2 static system_prompt drifted from 10417: {len(s2["system_prompt"])}')


if __name__ == '__main__':
    unittest.main(verbosity=2)

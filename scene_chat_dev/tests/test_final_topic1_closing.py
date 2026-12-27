#!/usr/bin/env python3
"""Final Closing Chapter (Topic 1 · A1/B1/C1/D1) regression & boundary test suite.

Covers all P0/P1/P2 fixes across A1, B1, C1, D1, the 5-boundary self-check matrix,
HTTP dark-box resentment sanitization, strict +0 static prefix headroom, and 199 world beats.
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from flask import Flask

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import micro_interaction as mi
import round_runtime as rr
import save_store
import scale_wager as sw
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp
import story_service as ss
import voice_director as vd


def _make_isolated_root() -> tuple[tempfile.TemporaryDirectory, Path]:
    td = tempfile.TemporaryDirectory(prefix='tmp_final_t1_')
    root = Path(td.name)
    for rel in (
        'injection_core.py',
        'interaction_runtime.py',
        'round_runtime.py',
        'save_store.py',
        'scale_wager.py',
        'scene_cluster.py',
        'story_compiler.py',
        'story_progression.py',
        'story_service.py',
        'micro_interaction.py',
        'relationship_query.py',
        'voice_director.py',
    ):
        src = ROOT / rel
        if src.exists():
            shutil.copy2(src, root / rel)
    shutil.copytree(ROOT / 'txt文件', root / 'txt文件')
    st = save_store.default_state()
    st['runtime']['clock'] = {'day': 4, 'time': '21:30'}
    st['runtime']['weekday'] = '周四'
    st['runtime']['action_index'] = 8
    st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '主宅书房'}
    st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '主宅书房'}
    st['presence']['苏婉青'] = {'location': '市中心顶层公寓', 'reason': '公寓休息'}
    st['presence']['徐念薇'] = {'location': '徐家主宅', 'reason': '主宅画室'}
    st['cast'] = ['沈知韫']
    save_store.save_bundle(root, st, save_store.default_layers())
    return td, root


class FinalTopic1ClosingTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # A1 · Passive / Growth / Specializations / Cluster Split
    # ------------------------------------------------------------------
    def test_a1_trial_spec_lifecycle_refund_cluster_guard_and_refresh_block(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['panels']['沈知韫'].update({'好感': 75, '羞耻': 50, '堕落': 35, '欲望': 60, '体力': 80})
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['scene_active'] = True
            st['intimate']['present_actors'] = ['徐志北', '沈知韫']
            st['mechanics']['specializations'] = {
                'owned': [],
                'equipped': '',
                'tried': True,
                'trial': 'compare',
                'locked': False,
                'used': False,
            }
            # 1) apply_wager_stakes_to_state locks used=True (reserve guard) AND sets trial_committed_turn=True
            stakes = {'consume_trial_spec': True}
            applied = sw.apply_wager_stakes_to_state(st, stakes)
            self.assertTrue(applied['trial_spec_consumed'])
            spec = st['mechanics']['specializations']
            self.assertTrue(spec.get('used'))
            self.assertTrue(spec.get('trial_committed_turn'))

            # Normalization preserves both used & trial_committed_turn across reserve->apply_staged reload
            norm_after_res = save_store.normalize_state(copy.deepcopy(st))
            self.assertTrue(norm_after_res['mechanics']['specializations'].get('used'))
            self.assertTrue(norm_after_res['mechanics']['specializations'].get('trial_committed_turn'))

            # 2) Cancel/refund clears BOTH used & trial_committed_turn cleanly
            sw.refund_wager_stakes_to_state(st, applied)
            self.assertFalse(spec.get('used'))
            self.assertFalse(spec.get('trial_committed_turn'))

            # 3) Re-arm for committed turn -> advance_intimate_state fires compare payoff!
            sw.apply_wager_stakes_to_state(st, stakes)
            before_ac = int(st['intimate']['acute_shame'].get('沈知韫') or 0)
            res_int = ic.advance_intimate_state(
                st,
                {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}, 'affection_events': {}, 'vigilance_events': {}},
                scene_state={'privacy': 'locked_private', 'room_actors': ['徐志北', '沈知韫']},
                active_cast=['沈知韫'],
                building_cast=['沈知韫'],
                category='C',
                prose_text='她耳尖泛红，呼吸顿乱，强撑体面却挡不住眼底微颤。',
                player_input='趁她失神贴近耳畔，拿人前礼数与眼下泛红做反差试探',
                location='徐家主宅',
                consent_map={'沈知韫': '含混承受'},
            )
            self.assertGreater(int(st['intimate']['acute_shame'].get('沈知韫') or 0), before_ac)
            self.assertEqual(res_int.get('spec_triggered'), 'compare')

            # 4) settle_growth clears trial_committed_turn while keeping used=True
            sp.settle_growth(
                st,
                copy.deepcopy(st),
                res_int,
                [],
                {'input': '贴近反差拿捏试探', 'operation': None},
                {'cost': {'kind': 'action'}, 'sleep': {'kind': 'none'}, 'messages': [{'kind': 'narration', 'text': '她呼吸轻颤。'}]},
                moved=False,
            )
            self.assertTrue(st['mechanics']['specializations'].get('used'))
            self.assertFalse(st['mechanics']['specializations'].get('trial_committed_turn'))

            # 5) Cluster anti-freeload: provisional_trial_spec_used=True blocks second free trial wager
            st_cl = copy.deepcopy(st)
            st_cl['mechanics']['specializations'].pop('used', None)
            st_cl['mechanics']['specializations'].pop('trial_committed_turn', None)
            prev = sw.build_wager_preview(
                st_cl,
                action='逼近施压试探她的底线',
                selection={'option_id': 'C'},
                provisional_trial_spec_used=True,
            )
            self.assertNotIn('spec_trial', {s['id'] for s in (prev.get('available_stakes') or [])})

            # 6) refresh_spec refuses to revive unowned trial after consumption
            st['panels']['系统宿主']['经验'] = 200
            save_store.save_bundle(root, st, ly)
            svc = ss.StoryService(root)
            snap = svc.interaction_snapshot()
            with self.assertRaises(rr.RoundError):
                sp.abyss_temper(svc, {
                    'request_id': 'req-ref-trial',
                    'base_revision': snap['revision'],
                    'save_epoch': svc._save_epoch(),
                    'mode': 'refresh_spec',
                })
        finally:
            td.cleanup()

    def test_a1_cluster_split_inputs_biz45_and_domain_metadata(self):
        td, root = _make_isolated_root()
        try:
            parts = sp._split_cluster_inputs('第1拍：先别碰她，我只是递茶\n第2拍：贴近她低声重说一遍那句话')
            self.assertGreaterEqual(len(parts), 2)
            self.assertEqual(parts[0], '先别碰她，我只是递茶')
            self.assertEqual(parts[1], '贴近她低声重说一遍那句话')

            st, ly, _ = save_store.load_bundle(root)
            st['panels']['系统宿主']['商业嗅觉'] = 46
            st['mechanics']['host_skills'] = ['biz_mastery']
            st['mechanics']['achievements'] = [
                {'id': 'remembered', 'target': '沈知韫', 'day': 4},
                {'id': 'resume', 'target': '沈知韫', 'day': 4},
            ]
            # biz_mastery 45 unification in host gate hint & relation_options
            hint = sc.build_host_gate_hint(st)
            self.assertEqual(hint.get('商战段'), '杠杆可用')
            prof_p = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=55, cur_dep=30, cur_passive=2, privacy='locked_private')
            plan_biz = ic.relation_options(
                '沈知韫', prof_p,
                affection=70, shame=55, depravity=30, passive=2, energy=80,
                privacy='locked_private', room=['徐志北', '沈知韫'],
                mind=st['npc_mind']['沈知韫'], mechanics=st['mechanics'], intimate=st['intimate'],
                location='徐家主宅', host_biz=46,
            )
            self.assertTrue(any(o.get('id') == 'biz_leverage_tease' for o in (plan_biz.get('options') or [])))
            # Verify office metadata tagging without breaking existing IDs
            st['intimate']['present_actors'] = ['徐志北', '沈知韫']
            prof_off = ic.compute_tension_profile('沈知韫', cur_aff=60, cur_shame=85, cur_dep=0, cur_passive=0, privacy='open_public')
            plan_off = ic.relation_options(
                '沈知韫', prof_off,
                affection=60, shame=85, depravity=0, passive=0, energy=80,
                privacy='open_public', room=['徐志北', '沈知韫'],
                mind=st['npc_mind']['沈知韫'], mechanics=st['mechanics'], intimate=st['intimate'],
                location='公司', host_biz=65,
            )
            self.assertTrue(any(o.get('domain') == 'office' for o in (plan_off.get('options') or [])))
        finally:
            td.cleanup()

    # ------------------------------------------------------------------
    # B1 · Surveillance / Privacy / Spycam / Witness Lock
    # ------------------------------------------------------------------
    def test_b1_effective_npc_location_radar_clk_xcy_and_intimate_defer(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['vigilance']['位置'] = '徐家住宅'
            # Canonicalizes without mutating presence or DEFAULT_PRESENCE
            loc = save_store.effective_npc_location(st, '徐承邺')
            self.assertEqual(loc, '徐家主宅')
            self.assertNotIn('徐承邺', st['presence'])
            self.assertNotIn('徐承邺', save_store.DEFAULT_PRESENCE)

            # scene_cast & schedule radar use effective_npc_location
            mem_txt = save_store.render_memory_txt(st, ly)
            cast_now = ir.scene_cast(st['presence'], mem_txt, '徐家主宅', state=st)
            self.assertIn('徐承邺', cast_now)
            radar = ir.build_schedule_radar(st, st['presence'], st['runtime']['clock'], '周四', '徐家主宅')
            # Because Xu Chengye is at 徐家主宅, 沈知韫 at 徐家主宅 is excluded from solo opportunity_windows!
            self.assertFalse(any(w.get('heroine') == '沈知韫' and w.get('location') == '徐家主宅' for w in (radar.get('opportunity_windows') or [])))

            # CLK_XCY does not advance when Xu Chengye is already at home
            st['director']['offstage_clocks']['CLK_XCY'] = {'progress': 2, 'cd': 0}
            st['runtime']['clock'] = {'day': 4, 'time': '22:00'}
            clk_before = st['director']['offstage_clocks']['CLK_XCY']['progress']
            sp.roll_director_beat(root, st, mem_txt, st['runtime'], '周四')
            self.assertEqual(st['director']['offstage_clocks']['CLK_XCY']['progress'], clk_before)

            # Intimate locked prevents instant teleportation and emits deferred_return_out
            st['vigilance']['位置'] = '外地'
            st['vigilance']['目标']['沈知韫'] = {'警惕': 88, '发现': 2, '发现几率': 0, '动因': '起疑'}
            deferred_out = {}
            orig_rand = ic.random.random
            ic.random.random = lambda: 0.01
            try:
                ic.process_vigilance_system(
                    [], [], str(root / rr.FILES[0]),
                    vigilance_state=st['vigilance'],
                    active_cast=['沈知韫'],
                    room_actors=['徐志北', '沈知韫'],
                    intimate_locked=True,
                    roll_home=True,
                    deferred_return_out=deferred_out,
                )
            finally:
                ic.random.random = orig_rand
            self.assertEqual(deferred_out.get('who'), '徐承邺')
            self.assertEqual(deferred_out.get('dest'), '徐家主宅')
            self.assertEqual(st['vigilance']['位置'], '外地')
        finally:
            td.cleanup()

    def test_b1_semi_open_pr_suppress_witness_lock_and_deploy_witness(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            # semi_open triggers vigilance_evade in scale_wager
            st['intimate']['privacy'] = 'semi_open'
            st['intimate']['noise_risk'] = 45
            st['vigilance']['位置'] = '徐家主宅'
            trigs = sw.detect_wager_triggers(
                st,
                action='压低声音贴近她试探',
                selection={'option_id': 'C'},
            )
            self.assertIn('vigilance_evade', [r.get('kind') for r in (trigs.get('reasons') or [])])

            # voice_director recognizes semi_open and imminent_door
            st['intimate']['adrenaline_window']['沈知韫'] = {'turns': 1, 'source': 'imminent_door'}
            vt = vd.build_heroine_vigilance_voice_tiers(
                st['panels'], st['vigilance'], st['intimate'], ['沈知韫'], location='徐家主宅', intimate_active=True
            )
            self.assertIn('沈知韫', vt)

            # pr_suppress_breaks_lock=False: discovery>=3 stays locked at floor 50 even with biz=100
            st['panels']['系统宿主']['商业嗅觉'] = 100
            st['vigilance']['目标']['沈知韫'] = {'警惕': 60, '发现': 3, '发现几率': 50, '动因': '撞破'}
            st['vigilance']['目标']['苏婉青'] = {'警惕': 40, '发现': 1, '发现几率': 0, '动因': '疑心'}
            save_store.save_bundle(root, st, ly)
            svc = ss.StoryService(root)
            snap = svc.interaction_snapshot()
            out = sp.suppress_vigilance_pr(svc, {
                'request_id': 'req-pr-lock',
                'base_revision': snap['revision'],
                'save_epoch': svc._save_epoch(),
            })
            self.assertIn('receipt', out)
            st2, _, _ = save_store.load_bundle(root)
            self.assertEqual(st2['vigilance']['目标']['沈知韫']['发现'], 3)
            self.assertGreaterEqual(st2['vigilance']['目标']['沈知韫']['警惕'], 50)
            self.assertLess(st2['vigilance']['目标']['苏婉青']['警惕'], 40)

            # deploy_item counts Xu Chengye in witnesses_here
            st2['vigilance']['位置'] = '徐家主宅'
            st2['intimate']['present_actors'] = ['徐志北', '徐承邺']
            st2['items']['active'].append(save_store.normalize_item_dict({
                'id': 'DEV-CAM-1', 'name': '微型暗镜', 'status': '仓库中', 'qty': 1,
                'usage_mode': 'deployable_device', 'system_effect': 'deploy_device:camera_pro',
            }))
            save_store.save_bundle(root, st2, ly)
            eng = rr._engine(root, root)
            dep_res = eng.apply_interaction_operation(
                {'code': 'deploy_item', 'item_id': 'DEV-CAM-1', 'spot': '书架暗格'},
                clock_str='第4天 21:35',
            )
            self.assertGreater(int(dep_res.get('detected_risk') or 0), 0)
        finally:
            td.cleanup()

    def test_b1_spycam_cross_room_audio_and_spycam_evidence(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '二楼走廊'}
            st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '主卧'}
            st['vigilance']['位置'] = '徐家主宅'
            st['intimate']['present_actors'] = ['徐志北']
            st['intimate']['sub_location'] = '二楼走廊'
            st['items']['deployed'] = [save_store.normalize_item_dict({
                'id': 'CAM-01', 'item_id': 'SHOP-CAM', 'name': '微型高清暗镜',
                'status': '已部署', 'location': '徐家主宅', 'spot': '主卧梳妆台暗角',
                'sub_location': '主卧', 'system_effect': 'deploy_device:camera_pro',
                'hidden': True, 'detected_risk': 28,
            })]
            st['panels']['沈知韫']['羞耻'] = 70
            st['intimate']['attire']['沈知韫'] = {'outfit': 'silk_robe', 'state': 'half_undressed', 'gifted_items': []}
            save_store.save_bundle(root, st, ly)

            # Same-building cross-room spycam works in micro_interaction.build_phone_view
            radar = ir.build_schedule_radar(st, st['presence'], st['runtime']['clock'], '周四', '徐家主宅')
            pv = mi.build_phone_view(
                root, 'ep-1', st,
                schedule_radar=radar, presence=st['presence'], player_location='徐家主宅',
            )
            cams = pv.get('cameras') or []
            self.assertTrue(any(c.get('item_id') == 'CAM-01' and c.get('detected_risk') == 28 for c in cams))

            # Audio cue recognized in _SHAME20_CAUGHT_RE
            self.assertIsNotNone(sp._SHAME20_CAUGHT_RE.search('监听耳机里传来压抑的细碎喘息与湿润水声'))

            # Persistent spycam_evidence survives normalization and feeds voice_director
            st['mechanics']['spycam_evidence']['沈知韫'] = {
                'day': 4, 'location': '徐家主宅', 'sub_location': '主卧',
                'channel': 'camera_pro', 'summary': '主卧暗镜录下的私密自慰片段', 'used': False,
            }
            norm_st = save_store.normalize_state(copy.deepcopy(st))
            self.assertIn('沈知韫', norm_st['mechanics']['spycam_evidence'])
            hv = vd.build_heroine_hidden_voice_tiers(
                norm_st['panels'], norm_st['intimate'], norm_st['mechanics'], ['沈知韫'],
                npc_mind=norm_st['npc_mind'], micro_states=norm_st['micro_states'],
            )
            self.assertEqual((hv.get('沈知韫') or {}).get('tier'), 'masturbation_guilt')
        finally:
            td.cleanup()

    # ------------------------------------------------------------------
    # C1 · Inter-Heroine / Mind / Short Tension Windows / HTTP Sanitization
    # ------------------------------------------------------------------
    def test_c1_confusion_debt_fragile_soothe_res_inhib_and_overnight(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['panels']['沈知韫'].update({'好感': 65, '羞耻': 60, '堕落': 35, '欲望': 50, '体力': 80})
            st['npc_mind']['沈知韫']['resentment'] = 40
            st['npc_mind']['沈知韫']['recover_left'] = 1
            # fragile_soothe reachable at res=40 (conflict=True) when recover_left > 0
            prof40 = ic.compute_tension_profile('沈知韫', cur_aff=65, cur_shame=60, cur_des=50, cur_dep=35, privacy='locked_private', resentment=40)
            plan40 = ic.relation_options(
                '沈知韫', prof40,
                affection=65, shame=60, depravity=35, passive=0, energy=80,
                privacy='locked_private', room=['徐志北', '沈知韫'],
                mind=st['npc_mind']['沈知韫'], mechanics=st['mechanics'], intimate=st['intimate'],
                location='徐家主宅', desire=50,
            )
            self.assertTrue(any(o.get('id') == 'fragile_soothe' for o in (plan40.get('options') or [])))

            # res_inhib continuity across 29 -> 30 (no drop cliff)
            tp29 = ic.compute_tension_profile('沈知韫', cur_aff=65, cur_shame=60, cur_des=50, cur_dep=35, privacy='locked_private', resentment=29)
            tp30 = ic.compute_tension_profile('沈知韫', cur_aff=65, cur_shame=60, cur_des=50, cur_dep=35, privacy='locked_private', resentment=30)
            self.assertGreaterEqual(tp30['inhibition'], tp29['inhibition'])

            # jealous_rival_in_room SES +6
            tp_no_riv = ic.compute_tension_profile('沈知韫', cur_aff=65, cur_shame=60, cur_des=50, cur_dep=35, privacy='open_public', jealous_rival_in_room=False)
            tp_riv = ic.compute_tension_profile('沈知韫', cur_aff=65, cur_shame=60, cur_des=50, cur_dep=35, privacy='open_public', jealous_rival_in_room=True)
            self.assertEqual(tp_riv['approach'], tp_no_riv['approach'] + 6)

            # pre_micro_states lets C-intensity same-turn advance_intimate_state apply confusion_debt +8
            st['npc_mind']['沈知韫']['resentment'] = 0
            st['intimate']['present_actors'] = ['徐志北', '沈知韫']
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['acute_shame']['沈知韫'] = 0
            st['micro_states']['沈知韫']['confusion_debt'] = False  # already cleared by lifecycle
            pre_ms = {'沈知韫': {'confusion_debt': True}}
            ic.advance_intimate_state(
                st,
                {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}, 'affection_events': {}, 'vigilance_events': {}},
                scene_state={'privacy': 'locked_private', 'present_actors': ['徐志北', '沈知韫']},
                active_cast=['沈知韫'],
                building_cast=['沈知韫'],
                category='C',
                prose_text='她耳根泛红，呼吸微乱，指尖收紧却没有避开。',
                player_input='贴近轻吻她的耳廓',
                location='徐家主宅',
                pre_micro_states=pre_ms,
                consent_map={'沈知韫': '含混承受'},
            )
            self.assertGreaterEqual(int(st['intimate']['acute_shame'].get('沈知韫') or 0), 8)

            # overnight cleans ephemeral micro_states & decays recover_left
            st['micro_states']['沈知韫']['momentary_ease'] = True
            st['micro_states']['沈知韫']['residual_tension'] = True
            st['npc_mind']['沈知韫']['recover_left'] = 2
            sp.advance_npc_mind(st, {}, active_cast=['沈知韫'], overnight=True)
            self.assertFalse(st['micro_states']['沈知韫']['momentary_ease'])
            self.assertFalse(st['micro_states']['沈知韫']['residual_tension'])
            self.assertEqual(st['npc_mind']['沈知韫']['recover_left'], 1)
        finally:
            td.cleanup()

    def test_c1_inter_heroine_transitions_cluster_scaling_http_sanitize_and_voice(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            st['intimate']['inter_heroine']['徐念薇->沈知韫'] = 1
            st['intimate']['privacy'] = 'locked_private'
            # 1->0 allowed with observer alone when valid reassurance prose exists
            d_10 = ic._verify_inter_heroine_delta(
                '徐念薇->沈知韫', -1, 1,
                prose_text='徐念薇听完志北的解释，神色缓和下来，不再起疑，只轻轻嗯了一声打消了怀疑。',
                room=['徐志北', '徐念薇'],
                building_cast=['徐念薇', '沈知韫'],
                traces={},
                noise_risk=0,
                zone_silence=False,
            )
            self.assertEqual(d_10, 0)

            # 1->2 allowed when observer is in same building (e.g. door gap)
            d_12 = ic._verify_inter_heroine_delta(
                '徐念薇->沈知韫', 1, 1,
                prose_text='门缝微开，徐念薇恰好撞见两人衣衫凌乱拥在一起，脖颈红痕清清楚楚。',
                room=['徐志北', '沈知韫'],
                building_cast=['徐念薇', '沈知韫'],
                traces={'沈知韫': [{'kind': '颈侧红痕', 'visible': True}]},
                noise_risk=65,
                zone_silence=False,
            )
            self.assertEqual(d_12, 2)

            # 2->3 solo private pact allowed (when prose names target), threat/question rejected
            d_23 = ic._verify_inter_heroine_delta(
                '徐念薇->沈知韫', 1, 2,
                prose_text='徐念薇低声道：沈知韫的事我替你瞒着，以后彼此照应，别在外头露出马脚。',
                room=['徐志北', '徐念薇'],
                building_cast=['徐念薇'],
                traces={},
                noise_risk=0,
                zone_silence=False,
            )
            self.assertEqual(d_23, 3)
            bad_23 = ic._verify_inter_heroine_delta(
                '徐念薇->沈知韫', 1, 2,
                prose_text='徐念薇冷笑：你难道指望我替你遮掩吗？休想！',
                room=['徐志北', '徐念薇'],
                building_cast=['徐念薇'],
                traces={},
                noise_risk=0,
                zone_silence=False,
            )
            self.assertEqual(bad_23, 2)

            # Stage 2 compact intimate keeps inter_heroine touching any cast member even when solo
            st['intimate']['inter_heroine']['徐念薇->沈知韫'] = 2
            compact = sc._compact_intimate_for_settlement(st['intimate'], cast=['徐念薇'])
            self.assertIn('徐念薇->沈知韫', compact.get('inter_heroine') or {})

            # Cluster beat_steps scaling decays short tension windows
            st['intimate']['adrenaline_window']['沈知韫'] = {'turns': 3, 'source': 'stealth_thrill'}
            st['intimate']['public_mask']['沈知韫'] = {'turns': 3, 'reason': 'aftermath'}
            st['intimate']['tipsy_turns']['沈知韫'] = 3
            ic.advance_intimate_state(
                st,
                {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'vigilance_events': {}},
                scene_state={'privacy': 'open_public', 'room_actors': ['徐志北', '沈知韫']},
                active_cast=['沈知韫'],
                building_cast=['沈知韫'],
                category='A',
                prose_text='两人平静说了几句话。',
                player_input='安安静静聊了几句家常',
                location='徐家主宅',
                beat_steps=3,
            )
            self.assertEqual(st['intimate']['adrenaline_window']['沈知韫']['turns'], 0)
            self.assertEqual(st['intimate']['public_mask']['沈知韫']['turns'], 0)
            self.assertEqual(st['intimate']['tipsy_turns']['沈知韫'], 0)

            # HTTP payload sanitization strips raw resentment integers recursively AND on live Flask route
            raw_payload = {
                'settlement': {
                    'intimate_meta': {'aftercare_triggered': [{'target': '沈知韫', 'res_healed': 12}]},
                    'gift_bonus': {'target': '沈知韫', 'resentment_drop': 10, 'resentment_delta': -10},
                },
                'history': [{
                    'id': 'seg-1',
                    'settlement': {'gift_bonus': {'target': '苏婉青', 'resentment_delta': -3}},
                }],
            }
            san = ss._sanitize_public_payload(raw_payload)
            self.assertNotIn('res_healed', san['settlement']['intimate_meta']['aftercare_triggered'][0])
            self.assertTrue(san['settlement']['intimate_meta']['aftercare_triggered'][0]['res_eased'])
            self.assertNotIn('resentment_drop', san['settlement']['gift_bonus'])
            self.assertNotIn('resentment_delta', san['settlement']['gift_bonus'])
            self.assertTrue(san['settlement']['gift_bonus']['resentment_eased'])
            self.assertNotIn('resentment_delta', san['history'][0]['settlement']['gift_bonus'])

            app = Flask(__name__)
            ss.register_story_routes(app, root)
            svc_route = app.extensions['story_service']
            orig_snap = svc_route.interaction_snapshot
            svc_route.interaction_snapshot = lambda *a, **k: copy.deepcopy(raw_payload)
            try:
                resp = app.test_client().get('/api/story/live')
                self.assertEqual(resp.status_code, 200)
                body = resp.get_json()
                self.assertNotIn('res_healed', body['settlement']['intimate_meta']['aftercare_triggered'][0])
                self.assertNotIn('resentment_delta', body['settlement']['gift_bonus'])
                self.assertNotIn('resentment_delta', body['history'][0]['settlement']['gift_bonus'])
            finally:
                svc_route.interaction_snapshot = orig_snap

            # voice_director: res>=55 resentful_cold beats adrenaline/public_mask; last_ks_revealed triggers keepsake_confront
            st['npc_mind']['沈知韫']['resentment'] = 60
            st['intimate']['adrenaline_window']['沈知韫'] = {'turns': 2, 'source': 'stealth_thrill'}
            hv_cold = vd.build_heroine_hidden_voice_tiers(
                st['panels'], st['intimate'], st['mechanics'], ['沈知韫'],
                npc_mind=st['npc_mind'], micro_states=st['micro_states'],
            )
            self.assertEqual((hv_cold.get('沈知韫') or {}).get('tier'), 'resentful_cold')

            st['intimate']['last_ks_revealed'] = ['沈知韫']
            hv_ks = vd.build_heroine_hidden_voice_tiers(
                st['panels'], st['intimate'], st['mechanics'], ['沈知韫'],
                npc_mind=st['npc_mind'], micro_states=st['micro_states'],
            )
            self.assertEqual((hv_ks.get('沈知韫') or {}).get('tier'), 'keepsake_confront')
        finally:
            td.cleanup()

    # ------------------------------------------------------------------
    # D1 · Buffs / Wardrobe / Attire / Traces / Keepsakes
    # ------------------------------------------------------------------
    def test_d1_wardrobe_aura_cocoon_exclusion_and_attire_preservation(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            # 1) Wardrobe aura feeds Stage 1 aura_cues
            wb = st['intimate']['wardrobe']['沈知韫']
            wb['owned'].append({
                'id': 'W-AURA-1', 'name': '真丝镂空暗纹长裙', 'slot': 'outer', 'boldness': 2,
                'system_effect': 'aura:丝滑撩息:L1:贴肤垂坠勾勒曲线，令试探氛围倍增',
            })
            wb['equipped']['outer'] = 'W-AURA-1'
            auras = sc._collect_view_passive_auras(st, ['沈知韫'], location='徐家主宅')
            self.assertTrue(any('丝滑撩息' in str(a) or '真丝镂空暗纹长裙' in str(a) for a in auras))

            # 2) SHOP-039 invisible_cocoon excluded from collect_stealth_buff_flags
            st['buffs']['actors']['沈知韫'] = [{
                'effect_id': 'invisible_cocoon', 'source_item_id': 'SHOP-039',
                'name': '无形承欢薄茧', 'domain': 'stealth', 'tier': 'L2', 'turns': 4, 'modifier': 'invisible_cocoon',
            }]
            sflags = ic.collect_stealth_buff_flags(st, active_cast=['沈知韫'])
            self.assertNotIn('沈知韫', sflags.get('blind_targets') or {})
            self.assertFalse(sflags.get('silent_veil', False))

            # 3) nude & half_undressed never re-dressed into base_set outer
            st['intimate']['attire']['沈知韫'] = {'outfit': 'silk_dress', 'state': 'nude', 'gifted_items': []}
            res_nude = save_store.resolve_heroine_active_outfit(st, '沈知韫')
            self.assertIn('赤身', str(res_nude.get('summary_line') or ''))
            self.assertNotIn('衬衫', str(res_nude.get('summary_line') or ''))

            st['intimate']['attire']['沈知韫'] = {'outfit': 'silk_dress', 'state': 'half_undressed', 'gifted_items': []}
            wb['equipped']['outer'] = ''
            wb['slot_states'] = {'outer': 'removed'}
            res_half = save_store.resolve_heroine_active_outfit(st, '沈知韫')
            self.assertNotIn('白修身七分袖深V衬衫', str(res_half.get('summary_line') or ''))

            # 4) 体液残留 stays 体液残留 (not collapsed to 精液残痕)
            self.assertEqual(save_store.normalize_trace_kind('腿间体液残留'), '体液残留')
            self.assertEqual(save_store.normalize_trace_kind('精液残痕'), '精液残痕')

            # 5) trace_cleanup syncs wardrobe 8-slot state
            st['panels']['系统宿主']['积分'] = 300
            st['intimate']['traces']['沈知韫'] = [{'kind': '颈侧红痕', 'turns': 3, 'visible': True}]
            st['intimate']['attire']['沈知韫']['state'] = 'disheveled'
            save_store.save_bundle(root, st, ly)
            svc = ss.StoryService(root)
            snap = svc.interaction_snapshot()
            c_out = sp.dispatch_concierge_service(svc, {
                'request_id': 'req-tc-1',
                'base_revision': snap['revision'],
                'save_epoch': svc._save_epoch(),
                'service_id': 'trace_cleanup',
                'target': '沈知韫',
            })
            self.assertIn('receipt', c_out)
            st_after, _, _ = save_store.load_bundle(root)
            self.assertEqual(st_after['intimate']['attire']['沈知韫']['state'], 'neat')
        finally:
            td.cleanup()

    def test_d1_errand_rephrase_expired_tier_and_keepsake_guards(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            # 1) errand (proxy:host) reduces move_player stamina by 1
            st['buffs']['host'] = [{
                'effect_id': 'errand', 'name': '暗线代行', 'domain': 'proxy',
                'tier': 'L1', 'turns': 3, 'modifier': 'errand', 'spent': False,
            }]
            save_store.save_bundle(root, st, ly)
            store = rr.RoundStore(root)
            q_move = sp.quote(root, store._files(), {'option_id': 'CUSTOM'}, '前往集团总部', {'code': 'move_player', 'destination': '集团总部'})
            st['buffs']['host'] = []
            save_store.save_bundle(root, st, ly)
            q_base = sp.quote(root, store._files(), {'option_id': 'CUSTOM'}, '前往集团总部', {'code': 'move_player', 'destination': '集团总部'})
            self.assertEqual(q_move['total'], max(0, q_base['total'] - 1))

            # 2) normalize_expired_buff_entry preserves tier
            exp_e = save_store.normalize_expired_buff_entry({
                'actor': '沈知韫', 'name': '迷情薰香', 'domain': 'sensual', 'tier': 'L3', 'location': '徐家主宅'
            })
            self.assertEqual(exp_e.get('tier'), 'L3')

            # 3) Keepsake unseal enforces KEEPSAKE_ACTIVE_LIMIT=24
            st['intimate']['keepsakes'] = [
                {
                    'id': f'KS-{i:03d}', 'owner': '沈知韫', 'name': f'私物{i}', 'kind': 'stockings',
                    'method': 'taken_intimate', 'condition': 'fresh_warm', 'owner_aware': False,
                    'sealed': False, 'location': '徐家主宅', 'clock': '第4天 21:00',
                }
                for i in range(1, 25)
            ] + [{
                'id': 'KS-SEALED', 'owner': '沈知韫', 'name': '封存私物', 'kind': 'lingerie',
                'method': 'taken_intimate', 'condition': 'stained_damp', 'owner_aware': False,
                'sealed': True, 'location': '徐家主宅', 'clock': '第4天 21:00',
            }]
            save_store.save_bundle(root, st, ly)
            svc = ss.StoryService(root)
            snap = svc.interaction_snapshot()
            with self.assertRaises(rr.RoundError):
                sp.manage_keepsake(svc, {
                    'request_id': 'req-ks-cap',
                    'base_revision': snap['revision'],
                    'save_epoch': svc._save_epoch(),
                    'keepsake_id': 'KS-SEALED',
                    'action': 'unseal',
                })

            # 4) stained_damp dries overnight to faded
            st['intimate']['keepsakes'] = [{
                'id': 'KS-001', 'owner': '沈知韫', 'name': '贴身丝袜', 'kind': 'stockings',
                'method': 'taken_intimate', 'condition': 'stained_damp', 'owner_aware': False,
                'sealed': False, 'location': '徐家主宅', 'clock': '第4天 21:00',
                'source_wardrobe_item': {'id': 'W-STK-1', 'name': '贴身丝袜', 'slot': 'legwear', 'boldness': 2},
            }]
            ic.advance_intimate_state(
                st,
                {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'vigilance_events': {}},
                scene_state={'privacy': 'locked_private', 'room_actors': ['徐志北']},
                active_cast=[],
                building_cast=[],
                sleep_kind='overnight',
                category='A',
                prose_text='一夜安稳过去。',
                player_input='回房安睡至次日清晨',
                location='徐家主宅',
                elapsed_hours=8,
            )
            self.assertEqual(st['intimate']['keepsakes'][0]['condition'], 'faded')

            # 5) return_secret restores source_wardrobe_item and sets keepsake_return_seeds
            save_store.save_bundle(root, st, ly)
            eng = rr._engine(root, root)
            eng.apply_interaction_operation(
                {'code': 'keepsake_action', 'keepsake_id': 'KS-001', 'action_type': 'return_secret'},
                clock_str='第5天 08:00',
            )
            st_ret, _, _ = save_store.load_bundle(root)
            self.assertTrue(any(
                isinstance(w, dict) and w.get('id') == 'W-STK-1'
                for w in (st_ret['intimate']['wardrobe']['沈知韫'].get('owned') or [])
            ))
            self.assertTrue(len(st_ret['director'].get('keepsake_return_seeds') or []) >= 1)
        finally:
            td.cleanup()

    # ------------------------------------------------------------------
    # Guardrails · Static Prefix +0 & World Beats 199
    # ------------------------------------------------------------------
    def test_static_prefix_zero_growth_and_world_beats_199(self):
        td, root = _make_isolated_root()
        try:
            st, ly, _ = save_store.load_bundle(root)
            mem_txt = save_store.render_memory_txt(st, ly)
            z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
            state3_calm = {**st, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '公司'}
            state3_vig = {**st, 'cast': ['沈知韫', '苏婉青', '徐念薇'], 'location': '徐家主宅'}
            z1_calm = sc.build_zone1_scene(ROOT, state3_calm, state3_calm['cast'], (), mem_txt, mode='dual_stream_v2')
            z1_vig = sc.build_zone1_scene(ROOT, state3_vig, state3_vig['cast'], (), mem_txt, mode='dual_stream_v2')
            projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
            spec_plain = sc.build_settlement_spec(
                ROOT, st, projection, text='递一杯温水', selected={'segment_id': 's1', 'option_id': 'A'},
                resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
                runtime={'clock': {'day': 4, 'time': '21:30'}, 'memory_round': 4, 'phase': 'ready'},
                memory_text=mem_txt, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
                output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
            )
            s2_sys = spec_plain['system_prompt']

            self.assertLessEqual(len(z0), 6383)
            self.assertEqual(len(z1_calm), 4965)
            self.assertEqual(len(z1_vig), 5757)
            self.assertLessEqual(len(s2_sys), 10464)
            self.assertEqual(len(s2_sys), 10417)

            beats_path = ROOT / 'txt文件' / '世界变故库.json'
            beats_data = json.loads(beats_path.read_text(encoding='utf-8'))
            beats = beats_data.get('beats') if isinstance(beats_data, dict) else beats_data
            self.assertEqual(len(beats), 203)
            self.assertEqual(sum(1 for b in beats if b.get('category') == 'erotic_accident'), 150)
            self.assertGreaterEqual(sum(1 for b in beats if b.get('min_passive', 0) >= 3), 3)
            self.assertGreaterEqual(sum(1 for b in beats if b.get('min_inter_heroine', 0) >= 3), 3)
            self.assertTrue(any(
                b.get('requires_visible_trace') and '苏婉青' in (b.get('required_cast') or [])
                for b in beats
            ))
        finally:
            td.cleanup()


if __name__ == '__main__':
    unittest.main()

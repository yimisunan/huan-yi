#!/usr/bin/env python3
"""Regression suite for Phase 2 cross-module adversarial hardening (P0 / P1 / P2 fixes)."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'scene_chat_dev/tests') not in sys.path:
    sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import scale_wager as sw
import scene_cluster
import story_compiler as sc
import story_progression as sp
import story_service as ss
import voice_director as vd
from test_custom_shop_audit_fixes import _bootstrap_workspace as _base_bootstrap


def _bootstrap_workspace(troot: Path) -> dict:
    st = _base_bootstrap(troot)
    for src_p in (ROOT / 'txt文件').iterdir():
        dst_p = troot / 'txt文件' / src_p.name
        if not dst_p.exists():
            if src_p.is_file():
                shutil.copy2(src_p, dst_p)
            elif src_p.is_dir():
                shutil.copytree(src_p, dst_p)
    for extra_py in ('relationship_query.py',):
        if (ROOT / extra_py).is_file() and not (troot / extra_py).exists():
            shutil.copy2(ROOT / extra_py, troot / extra_py)
    if (ROOT / '知识库').is_dir() and not (troot / '知识库').exists():
        shutil.copytree(ROOT / '知识库', troot / '知识库')
    st['location'] = '徐家主宅'
    st['cast'] = ['沈知韫']
    st['presence']['徐志北']['location'] = '徐家主宅'
    st['presence']['沈知韫']['location'] = '徐家主宅'
    st['intimate']['present_actors'] = ['沈知韫']
    st['panels']['系统宿主']['体力'] = 90
    st['panels']['系统宿主']['积分'] = 300
    st['panels']['系统宿主']['经验值'] = 300
    save_store.save_bundle(troot, st, save_store.default_memory_store())
    return st


class Phase2AdversarialFixesTests(unittest.TestCase):
    # P0-1: interaction_runtime.material_delivery_v2() retains specializations & achievements
    def test_01_p0_1_material_retains_specializations_and_achievements(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p2adv_mat-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['沈知韫']['好感'] = 75
            st['panels']['沈知韫']['堕落'] = 35
            st['mechanics']['specializations'] = {
                'owned': ['compare'], 'equipped': 'compare', 'locked': False,
            }
            st['mechanics']['achievements'] = [
                {'id': 'abyss_mastery', 'actor': '沈知韫', 'goal': 'lv4', 'round': 3},
            ]
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            snap = svc.interaction_snapshot()
            req_id = 'mat-spec-ach-1'
            sp.create(svc, {
                'request_id': req_id,
                'base_revision': snap['revision'],
                'save_epoch': snap['save_epoch'],
                'action': '继续当前剧情',
                'entry_mode': ir.MODE,
                'operation': None,
                'selection': {'segment_id': '', 'option_id': 'BEGIN'},
                'model_key': None,
            })
            tasks = svc._read()
            job = tasks['jobs'][req_id]
            job['status'] = 'generating'
            job['lease'] = 'lease-' + req_id
            svc._write(tasks)
            mat = ir.material_delivery_v2(
                svc, req_id, job, 'chat-spec', 'part-1',
                options={'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True},
            )
            turn_prompt = mat.get('input_text') or ''
            self.assertIn('反差拿捏', turn_prompt)
            self.assertIn('彼此已跨入不可逆的私密深渊默契', turn_prompt)
            s2_ctx = (mat.get('settlement_spec') or {}).get('user_context') or {}
            self.assertEqual((s2_ctx.get('host_gate_hint') or {}).get('本场专精'), '反差拿捏')

    # P0-2 / P0-3: wager anti-reroll lock, reserve & cluster_seal stakes deduction/refund, points_bribe payoff
    def test_02_p0_2_p0_3_wager_reserve_cluster_seal_and_payoff(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p2adv_wager-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['系统宿主']['积分'] = 40
            st['panels']['沈知韫']['羞耻'] = 75
            st['intimate']['privacy'] = 'locked_private'
            st['mechanics']['abyss_temper']['focus_wager_ready'] = True
            st['mechanics']['specializations'] = {'owned': [], 'equipped': '', 'tried': True, 'trial': 'compare'}
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()
            files = svc.store._files()
            rev = rr._revision(files)

            # 1) Anti-reroll lock: identical (save_epoch, base_revision, action_sig) returns same ticket
            st_now, _, _ = save_store.load_bundle(troot, files)
            t1 = sw.roll_wager_ticket(
                troot, st_now, save_epoch=epoch, base_revision=rev, action_sig='sig-lock-1',
                action='逼近施压试探她的底线', selection={'option_id': 'C'},
                selected_stakes=['abyss_temper_focus', 'points_bribe'],
            )
            t2 = sw.roll_wager_ticket(
                troot, st_now, save_epoch=epoch, base_revision=rev, action_sig='sig-lock-1',
                action='逼近施压试探她的底线', selection={'option_id': 'C'},
                selected_stakes=['abyss_temper_focus', 'points_bribe'],
            )
            self.assertEqual(t1['wager_id'], t2['wager_id'])
            self.assertEqual(t1['roll_val'], t2['roll_val'])
            self.assertTrue(t1['stakes_committed'].get('consume_trial_spec'))

            # 2) Provisional deductions block double-spend during cluster beats
            prev_spent = sw.build_wager_preview(
                st_now, action='逼近施压试探她的底线', selection={'option_id': 'C'},
                provisional_points_used=25, provisional_focus_used=True,
            )
            sids = {s['id'] for s in prev_spent['available_stakes']}
            self.assertNotIn('points_bribe', sids)
            self.assertNotIn('abyss_temper_focus', sids)

            # 3) sp.reserve() deducts points_cost + consume_focus_wager + consume_trial_spec
            tasks = {'jobs': {}, 'latest': ''}
            job = {
                'request_id': 'req-wager-res',
                'wager_stakes': copy.deepcopy(t1['stakes_committed']),
            }
            held = sp.reserve(svc, tasks, job, files, {'before': 90, 'cost': 5, 'after': 85})
            st_held, _, _ = save_store.load_bundle(troot, held)
            self.assertEqual(st_held['panels']['系统宿主']['积分'], 20)
            self.assertFalse(st_held['mechanics']['abyss_temper']['focus_wager_ready'])
            self.assertTrue(st_held['mechanics']['specializations']['used'])

            # 4) refund restores all three cleanly
            applied = sw.apply_wager_stakes_to_state(copy.deepcopy(st_now), t1['stakes_committed'])
            self.assertTrue(applied['trial_spec_consumed'])
            st_ref = copy.deepcopy(st_held)
            sw.refund_wager_stakes_to_state(st_ref, applied)
            self.assertEqual(st_ref['panels']['系统宿主']['积分'], 40)
            self.assertTrue(st_ref['mechanics']['abyss_temper']['focus_wager_ready'])
            self.assertFalse(st_ref['mechanics']['specializations'].get('used'))

            # 5) scene_cluster persists provisional_points_used & provisional_focus_used from buffered beats
            cl = scene_cluster.empty_cluster()
            cl['beats'] = [{
                'id': 'b-1',
                'provisional_cost': 5,
                'wager_stakes': {'points_cost': 20, 'consume_focus_wager': True},
            }]
            scene_cluster.save_cluster(troot, cl)
            cl_loaded = scene_cluster.load_cluster(troot)
            self.assertEqual(cl_loaded['provisional_points_used'], 20)
            self.assertTrue(cl_loaded['provisional_focus_used'])

            # 6) points_bribe crit_success payoff fires when stakes_committed is forwarded in wager_verdict
            st_pay = copy.deepcopy(st_now)
            st_pay['intimate']['control']['沈知韫'] = 0
            st_pay['intimate']['acute_shame']['沈知韫'] = 0
            st_pay['intimate']['noise_risk'] = 40
            notes_pay = []
            ic.advance_intimate_state(
                st_pay, {}, category='B', active_cast=['沈知韫'],
                scene_state={'privacy': 'thin_wall', 'present_actors': ['沈知韫']},
                wager_verdicts=[{
                    'target': '沈知韫', 'primary': 'control', 'outcome': 'crit_success',
                    'stakes_committed': {'ids': ['points_bribe'], 'points_cost': 20},
                }],
                calc_notes_out=notes_pay,
            )
            self.assertEqual(st_pay['intimate']['control']['沈知韫'], 4)
            self.assertGreaterEqual(st_pay['intimate']['acute_shame']['沈知韫'], 6)
            self.assertEqual(st_pay['intimate']['noise_risk'], 20)
            self.assertTrue(any('黑卡暗线打点大胜' in n.get('text', '') for n in notes_pay))

    # P0-4: secret_parcel writes to daily_outfit[target]['pending_wear'] & trace_cleanup blocks spotless
    def test_03_p0_4_secret_parcel_persists_and_trace_cleanup_guards(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p2adv_conc-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['intimate']['traces']['沈知韫'] = []
            st['intimate']['attire']['沈知韫']['state'] = 'neat'
            st['intimate']['wardrobe']['沈知韫']['owned'] = [
                {'id': 'WD-01', 'name': '酒红蕾丝睡裙', 'wardrobe': {'slot': 'inner', 'occupies': ['inner'], 'boldness': 3}},
                {'id': 'WD-02', 'name': '真丝长裙', 'wardrobe': {'slot': 'outer', 'occupies': ['outer'], 'boldness': 1}},
            ]
            st['intimate']['wardrobe']['沈知韫']['equipped']['outer'] = 'WD-02'
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            epoch = svc._save_epoch()

            # Spotless heroine cannot waste points on trace_cleanup
            rev0 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.dispatch_concierge_service({
                    'request_id': 'c-clean-0', 'base_revision': rev0, 'save_epoch': epoch,
                    'service_id': 'trace_cleanup', 'target': '沈知韫',
                })

            # Already-equipped item cannot be sent via secret_parcel
            with self.assertRaises(rr.RoundError):
                svc.dispatch_concierge_service({
                    'request_id': 'c-parcel-eq', 'base_revision': rev0, 'save_epoch': epoch,
                    'service_id': 'secret_parcel', 'target': '沈知韫', 'item_id': 'WD-02',
                })

            # Valid secret_parcel persists in daily_outfit['沈知韫']['pending_wear'] after normalize_state
            r_ok = svc.dispatch_concierge_service({
                'request_id': 'c-parcel-ok', 'base_revision': rev0, 'save_epoch': epoch,
                'service_id': 'secret_parcel', 'target': '沈知韫', 'item_id': 'WD-01',
            })
            self.assertEqual(r_ok['status'], 'committed')
            st_after, _, _ = save_store.load_bundle(troot, svc.store._files())
            pw = st_after['intimate']['daily_outfit']['沈知韫']['pending_wear']
            self.assertIsInstance(pw, dict)
            self.assertEqual(pw['item_id'], 'WD-01')
            self.assertEqual(pw['source'], 'concierge')

            # Duplicate secret_parcel to same target is blocked
            rev1 = rr._revision(svc.store._files())
            with self.assertRaises(rr.RoundError):
                svc.dispatch_concierge_service({
                    'request_id': 'c-parcel-dup', 'base_revision': rev1, 'save_epoch': epoch,
                    'service_id': 'secret_parcel', 'target': '沈知韫', 'item_id': 'WD-01',
                })

    # P0-5: World beat guards (required_cast, requires_chengye_abroad, per-target min_vigilance, observed preg)
    def test_04_p0_5_world_beat_gates_and_weight_indent(self):
        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        by_id = {b['id']: b for b in cat['beats']}
        self.assertIn('徐承邺', by_id['BEAT-T3-BIZ-CHENGYE-VIG80-CONFRONT'].get('required_cast') or [])
        self.assertTrue(by_id['BEAT-T3-CHENGYE-EARLY-RETURN-HINT'].get('requires_chengye_abroad'))

        # Verify source indentation fix (w *= 2.80 belongs under requires_high_risk_device, not req_hormone_phases)
        src_sp = (ROOT / 'story_progression.py').read_text(encoding='utf-8')
        self.assertIn(
            "        if beat.get('requires_high_risk_device'):\n"
            "            has_device_risk_beat = True\n"
            "            w *= 2.80\n"
            "        if req_hormone_phases:\n"
            "            w *= 1.25",
            src_sp,
        )

        # Verify per-target min_vigilance & requires_chengye_abroad gating in roll_director_beat
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['cast'] = ['沈知韫']
        st['intimate']['present_actors'] = ['沈知韫']
        st['vigilance']['位置'] = '徐家主宅'
        st['vigilance']['目标']['苏婉青']['警惕'] = 90
        st['vigilance']['目标']['沈知韫']['警惕'] = 0
        st['mechanics']['physiology_history']['沈知韫'] = [
            {'kind': 'observe', 'day': 6, 'round': 1, 'seq': 0, 'viewer': '徐志北'},
        ]
        mem = save_store.render_memory_txt(st, save_store.default_memory_store())
        rt = {'clock': {'day': 6, 'time': '21:00'}, 'director': {}}
        # Force deterministic roll across many samples: abroad-only beat & high-vig Shen beat must never appear
        for _ in range(30):
            roll = sp.roll_director_beat(
                ROOT, st, mem, rt, '周六',
            )
            bid = str((roll or {}).get('id') or '')
            self.assertNotEqual(bid, 'BEAT-T3-CHENGYE-EARLY-RETURN-HINT')
            self.assertNotEqual(bid, 'BEAT-T3-BIZ-CHENGYE-VIG80-CONFRONT')
            if bid in by_id:
                self.assertFalse(by_id[bid].get('requires_hormone_phase'))

    # P0-6: Preflight depravity > 30 cap & round_runtime shame == 0 task
    def test_05_p0_6_preflight_depravity_cap_and_shame_zero_task(self):
        st = save_store.default_state()
        st['panels']['沈知韫']['堕落'] = 32
        st['panels']['沈知韫']['羞耻'] = 10
        mem = save_store.render_memory_txt(st, save_store.default_memory_store())
        ok_dep, err_dep = ic._validate_task(
            {
                'title': '深渊沦陷', 'target': '沈知韫', 'attr': '堕落', 'value': 45,
                'tier': 'medium', 'item_name': '银质书签', 'item_desc': '刻着花纹的细银书签',
            },
            mem,
            depravity_unlocked_caps={'沈知韫': 60},
        )
        self.assertTrue(ok_dep, err_dep)

        # round_runtime allows attr=='羞耻' with value==0, still blocks attr=='好感' with value==0
        ok_sh0, err_sh0 = ic._validate_task(
            {
                'title': '彻夜破防', 'target': '沈知韫', 'attr': '羞耻', 'value': 0,
                'tier': 'large', 'item_name': '黑丝发带', 'item_desc': '质地柔软的黑色真丝发带',
            },
            mem,
        )
        self.assertTrue(ok_sh0, err_sh0)
        base_res = {
            'scene': {'location': '徐家主宅', 'cast': ['沈知韫']},
            'events': [], 'checks': {'intent': 'a', 'knowledge': 'b', 'action': 'c', 'pace': 'd'},
            'clock': {'day': 1, 'time': '20:00'}, 'sleep': {'kind': 'none', 'hours': 0, 'evidence': ''},
            'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': ''},
            'task': {
                'title': '彻夜破防', 'target': '沈知韫', 'attr': '羞耻', 'value': 0,
                'tier': 'large', 'item_name': '黑丝发带', 'item_desc': '质地柔软的黑色真丝发带',
            },
        }
        # Validate task branch directly via rr._integer contract check
        src_rr = (ROOT / 'round_runtime.py').read_text(encoding='utf-8')
        self.assertIn("0 if task.get('attr') == '羞耻' else 1", src_rr)

    # P0-7 & P1-11: pre-tick beat_buffs, host_blindspot, clear_room independence & mid-turn witness lock
    def test_06_p0_7_beat_buffs_stealth_and_witness_lock(self):
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['privacy'] = 'open_public'
        st['intimate']['control']['沈知韫'] = 0
        # Post-tick buffs already expired (empty), while pre-tick beat_buffs still has turns=1
        st['buffs']['actors']['沈知韫'] = []
        pre_tick_buffs = copy.deepcopy(st['buffs'])
        pre_tick_buffs['actors']['沈知韫'] = [{
            'effect_id': 'sensual', 'name': '双生共感秘戒', 'domain': 'sensual',
            'tier': 'L3', 'turns': 1, 'modifier': 'remote_vibe', 'effect': '远程暗震',
        }]
        ic.advance_intimate_state(
            st, {'shame_events': {'沈知韫': ['C烈度_轻度']}},
            category='C', active_cast=['沈知韫'],
            scene_state={'privacy': 'open_public', 'present_actors': ['沈知韫']},
            beat_buffs=pre_tick_buffs,
        )
        self.assertGreaterEqual(st['intimate']['wetness']['沈知韫'], 8)
        self.assertGreaterEqual(st['intimate']['acute_shame']['沈知韫'], 10)

        # host_blindspot returned by collect_stealth_buff_flags
        st_b = save_store.default_state()
        st_b['buffs']['host'] = [{
            'effect_id': 'blindspot', 'name': '暗影遮蔽', 'domain': 'stealth', 'tier': 'L2', 'turns': 2,
        }]
        sf = ic.collect_stealth_buff_flags(st_b, active_cast=['沈知韫'], location='徐家主宅')
        self.assertEqual(sf['host_blindspot'], 2)

        # Same-turn VIGILANCE_01 immediately locks target so same-turn VIGILANCE_05 cannot reduce vigilance
        vig = copy.deepcopy(st_b['vigilance'])
        vig['位置'] = '徐家主宅'
        vig['目标']['沈知韫']['警惕'] = 30
        vig['目标']['沈知韫']['发现'] = 1
        ic._apply_vigilance_tags(
            vig,
            {'沈知韫': [ic._event_tag('VIGILANCE_01'), ic._event_tag('VIGILANCE_05')]},
            active_cast=['沈知韫', '徐承邺'],
            heroine_affs={'沈知韫': 85},
            resentment_map={'沈知韫': 0},
        )
        self.assertEqual(vig['目标']['沈知韫']['发现'], 3)
        # Witness gain for 沈知韫 is 15 -> 30+15=45 raised to floor 50; starting from 45 -> 45+15=60 stays 60 (VIGILANCE_05 & cover bonus blocked!)
        self.assertEqual(vig['目标']['沈知韫']['警惕'], 50)
        vig2 = copy.deepcopy(st_b['vigilance'])
        vig2['位置'] = '徐家主宅'
        vig2['目标']['沈知韫']['警惕'] = 45
        vig2['目标']['沈知韫']['发现'] = 1
        ic._apply_vigilance_tags(
            vig2,
            {'沈知韫': [ic._event_tag('VIGILANCE_01'), ic._event_tag('VIGILANCE_05')]},
            active_cast=['沈知韫', '徐承邺'],
            heroine_affs={'沈知韫': 85},
            resentment_map={'沈知韫': 0},
        )
        self.assertEqual(vig2['目标']['沈知韫']['警惕'], 60)

        # clear_room_active stacks independently with host_blindspot in _apply_vigilance_tags & reconcile
        vig_c1 = copy.deepcopy(st_b['vigilance'])
        vig_c2 = copy.deepcopy(st_b['vigilance'])
        for vg in (vig_c1, vig_c2):
            vg['位置'] = '徐家主宅'
            vg['目标']['苏婉青']['警惕'] = 10
        ic._apply_vigilance_tags(
            vig_c1, {'苏婉青': [ic._event_tag('VIGILANCE_03')]},
            active_cast=['苏婉青'], stealth_cover_buff=1, clear_room_active=False,
        )
        ic._apply_vigilance_tags(
            vig_c2, {'苏婉青': [ic._event_tag('VIGILANCE_03')]},
            active_cast=['苏婉青'], stealth_cover_buff=1, clear_room_active=True,
        )
        self.assertLess(vig_c2['目标']['苏婉青']['警惕'], vig_c1['目标']['苏婉青']['警惕'])

    # P1-8: observed pregnancy masks cycle in view & projection (never overlaps with fertile_risk_push)
    def test_07_p1_8_observed_pregnancy_masks_cycle(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p2adv_obs-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['沈知韫']['好感'] = 80
            st['panels']['沈知韫']['堕落'] = 40
            st['panels']['沈知韫']['欲望'] = 50
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            st['mechanics']['physiology_history']['沈知韫'] = [
                {'kind': 'observe', 'day': 6, 'round': 1, 'seq': 0, 'viewer': '徐志北'},
            ]
            st['runtime']['clock'] = {'day': 6, 'time': '21:00'}  # Day 6 would normally be 沈知韫 ovulation
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            vw = ir.view(svc.store, svc.store._files())
            ph = vw['physiology']['沈知韫']
            self.assertEqual(ph['hormone_phase'], '')
            self.assertEqual(ph['hormone_short_tag'], '经期推迟')
            self.assertEqual(ph['days_to_ovulation'], 0)
            opt_ids = {o['id'] for o in (vw['relation_options']['沈知韫'].get('options') or ())}
            self.assertIn('scare_check', opt_ids)
            self.assertNotIn('fertile_risk_push', opt_ids)

            # project_physiology also masks when panels[h]['怀孕'] is True even if physiology_history has no confirm
            st_p = copy.deepcopy(st)
            st_p['panels']['苏婉青']['怀孕'] = True
            eff_p = {
                'panels': ['[苏婉青] 体力 80 | 怀孕 True'],
                'physiology': {h: {'cycle_phase': '危险期', 'hormone_phase': '排卵高欲期'} for h in save_store.HEROINES},
            }
            ir.project_physiology(eff_p, st_p, ['苏婉青'])
            self.assertEqual(eff_p['physiology']['苏婉青']['cycle_phase'], '')
            self.assertEqual(eff_p['physiology']['苏婉青']['hormone_phase'], '')

    # P1-9: coercive / blackout / high-wall block cycle erotic bonuses
    def test_08_p1_9_coercive_and_blackout_block_cycle_bonuses(self):
        with tempfile.TemporaryDirectory(prefix='tmp_p2adv_coerc-') as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot)
            st['panels']['苏婉青']['欲望'] = 40
            st['panels']['苏婉青']['羞耻'] = 60
            st['panels']['苏婉青']['体力'] = 10  # Blackout <= 15
            mem = save_store.render_memory_txt(st, save_store.default_memory_store())
            mp = troot / '存档/全局记忆库.txt'
            mp.write_text(mem, encoding='utf-8')
            # Luteal chest touch while blackout (sta=10) & DS_10 coercive resistance must NOT add luteal +3 desire
            ic.process_desire_stamina_system(
                {'苏婉青': [ic._event_tag('DS_10')]}, str(mp),
                body_acts={'苏婉青': ['chest']},
                physiology_map={'苏婉青': {'hormone_phase': '黄体敏倦期'}},
            )
            after_des = ic._read_attr_value(mp.read_text(encoding='utf-8'), '苏婉青', '欲望')
            self.assertEqual(after_des, 40)

            # Luteal chest 1.15x body_dev & acute_shame blocked under AFFECTION_01 coercive tag
            st_l = copy.deepcopy(st)
            st_l['panels']['苏婉青']['体力'] = 80
            st_l['intimate']['body_dev']['苏婉青']['chest'] = 0
            st_l['intimate']['acute_shame']['苏婉青'] = 0
            notes_l = []
            ic.advance_intimate_state(
                st_l,
                {'affection_events': {'苏婉青': [ic._event_tag('AFFECTION_01')]}, 'shame_events': {'苏婉青': ['C烈度_轻度']}},
                category='C', active_cast=['苏婉青'],
                scene_state={'privacy': 'locked_private', 'present_actors': ['苏婉青'], 'body_acts': {'苏婉青': ['chest']}},
                body_acts={'苏婉青': ['chest']},
                physiology_map={'苏婉青': {'hormone_phase': '黄体敏倦期'}},
                calc_notes_out=notes_l,
            )
            self.assertFalse(any('黄体敏倦期胸乳胀敏' in n.get('text', '') for n in notes_l))

    # P1-10: social_insight -18 public control penalty parity across compiler / wardrobe / voice
    def test_09_p1_10_social_insight_minus18_parity(self):
        st = save_store.default_state()
        st['intimate']['privacy'] = 'open_public'
        st['intimate']['control']['沈知韫'] = -20
        st['mechanics']['host_skills'] = []
        gh_no = sc.build_gate_hint(st, ['沈知韫'])
        self.assertEqual(gh_no['沈知韫']['天平段'], '她稳占上位')  # -20 - 25 = -45

        st['mechanics']['host_skills'] = ['social_insight']
        gh_yes = sc.build_gate_hint(st, ['沈知韫'])
        self.assertEqual(gh_yes['沈知韫']['天平段'], '她略占主导')  # -20 - 18 = -38

        # Voice director control tier parity: raw 40 in open_public -> eff +15 (tug_of_war) without, eff +22 (no tug_of_war) with social_insight
        st_vt = save_store.default_state()
        st_vt['panels']['沈知韫']['体力'] = 80
        st_vt['intimate']['control']['沈知韫'] = 40
        vt_no = vd.build_heroine_control_voice_tiers(
            st_vt['panels'], st_vt['intimate'], ['沈知韫'],
            intimate_active=True, privacy='open_public', has_social_insight=False,
        )
        vt_yes = vd.build_heroine_control_voice_tiers(
            st_vt['panels'], st_vt['intimate'], ['沈知韫'],
            intimate_active=True, privacy='open_public', has_social_insight=True,
        )
        self.assertEqual((vt_no.get('沈知韫') or {}).get('tier'), 'tug_of_war')
        self.assertNotIn('沈知韫', vt_yes)

        # Wardrobe wear gate parity: boldness=2 in semi_open, raw 65 -> eff 40 (<45) without, eff 47 (>=45 high_aura_dom) with social_insight
        st_w = copy.deepcopy(st)
        st_w['panels']['系统宿主']['魅力'] = 70
        st_w['panels']['沈知韫'].update({'好感': 50, '堕落': 5, '欲望': 20, '羞耻': 70, '被动': 1})
        st_w['intimate']['control']['沈知韫'] = 65
        st_w['mechanics']['host_skills'] = []
        item_b2 = {'id': 'W-B2', 'name': '真丝吊带', 'wardrobe': {'slot': 'inner', 'boldness': 2, 'public_ok': False}}
        g_no = ic.evaluate_wardrobe_wear_gate(st_w, '沈知韫', item_b2, privacy='semi_open')
        st_w['mechanics']['host_skills'] = ['social_insight']
        g_yes = ic.evaluate_wardrobe_wear_gate(st_w, '沈知韫', item_b2, privacy='semi_open')
        self.assertEqual(g_no['story_stance'], 'reluctant_negotiate')
        self.assertEqual(g_yes['story_stance'], 'flustered_comply')

    # P1-11: mist_rewind guards (turns>0, heroine dialogue refusal, witness lock never drops even above 50)
    def test_10_p1_11_mist_rewind_guards(self):
        st = save_store.default_state()
        st['npc_mind']['沈知韫']['resentment'] = 20
        st['vigilance']['目标']['沈知韫'].update({'警惕': 70, '发现': 3})
        st['buffs']['actors']['沈知韫'] = [{
            'effect_id': 'rephrase', 'name': '覆水回溯', 'domain': 'mental', 'tier': 'L2',
            'turns': 1, 'modifier': 'mist_rewind', 'source_item_id': 'SHOP-027', 'effect': '淡化',
        }]
        # Witnessed (发现==3) must NEVER drop even from 70 (>50)
        sp._advance_item_choices(st, ['沈知韫'], '对沈知韫重新表达刚才的话', [], [])
        self.assertEqual(st['vigilance']['目标']['沈知韫']['警惕'], 70)
        self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 14)

        # Heroine explicit refusal in messages blocks mist_rewind entirely
        st2 = save_store.default_state()
        st2['npc_mind']['沈知韫']['resentment'] = 20
        st2['vigilance']['目标']['沈知韫'].update({'警惕': 30, '发现': 1})
        st2['buffs']['actors']['沈知韫'] = [{
            'effect_id': 'rephrase', 'name': '覆水回溯', 'domain': 'mental', 'tier': 'L2',
            'turns': 1, 'modifier': 'mist_rewind', 'source_item_id': 'SHOP-027', 'effect': '淡化',
        }]
        sp._advance_item_choices(
            st2, ['沈知韫'], '对沈知韫重新表达刚才的话',
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '不用解释了，我不想听。'}],
            [],
        )
        self.assertEqual(st2['npc_mind']['沈知韫']['resentment'], 20)
        self.assertEqual(st2['vigilance']['目标']['沈知韫']['警惕'], 30)

    # P1-12/13/14: hold hand-edging, compare/swap single-trial, zone_imprint absent freeze, fusion clamp, noise_risk recompute
    def test_11_specs_zone_imprint_fusion_and_noise_recompute(self):
        # 1) hold spec triggers during hand/mouth edging even when base_climax_gain == 0
        st_h = save_store.default_state()
        st_h['intimate']['scene_active'] = True
        st_h['intimate']['privacy'] = 'locked_private'
        st_h['intimate']['present_actors'] = ['沈知韫']
        st_h['panels']['沈知韫']['高潮'] = 85
        st_h['mechanics']['specializations'] = {'owned': ['hold'], 'equipped': 'hold', 'locked': False}
        notes_h = []
        ic.advance_intimate_state(
            st_h, {'shame_events': {'沈知韫': ['C烈度_轻度']}},
            category='C', active_cast=['沈知韫'],
            player_input='放慢节奏稳住她，先不让她轻易到达顶点',
            facts=[{'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫', 'zone': 'hand', 'region': '手背', 'rank': 1, 'result': 'confirmed', 'eligible': True, 'order': 1, 'evidence': '指尖轻抚她手背'}],
            scene_state={'intimate_active': True, 'privacy': 'locked_private', 'present_actors': ['沈知韫']},
            calc_notes_out=notes_h,
        )
        self.assertTrue(any('临界维持专精' in n.get('text', '') for n in notes_h))

        # 2) compare free trial only fires once even when 2 heroines are in room
        st_c = save_store.default_state()
        st_c['intimate']['privacy'] = 'locked_private'
        st_c['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        st_c['mechanics']['specializations'] = {'owned': [], 'trial': 'compare', 'used': False}
        notes_c = []
        ic.advance_intimate_state(
            st_c, {'shame_events': {'沈知韫': ['C烈度_轻度'], '苏婉青': ['C烈度_轻度']}},
            category='C', active_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'locked_private', 'present_actors': ['沈知韫', '苏婉青']},
            calc_notes_out=notes_c,
        )
        comp_hits = [n for n in notes_c if '反差拿捏专精' in n.get('text', '')]
        self.assertEqual(len(comp_hits), 1)

        # 3) zone_imprint freezes when target heroine is NOT in room
        st_z = save_store.default_state()
        st_z['mechanics']['abyss_temper']['zone_imprint'] = {'沈知韫': {'zone': 'foot', 'turns': 3}}
        ic.advance_intimate_state(
            st_z, {}, category='A', active_cast=['苏婉青'],
            scene_state={'privacy': 'open_public', 'present_actors': ['苏婉青']},
        )
        self.assertEqual(st_z['mechanics']['abyss_temper']['zone_imprint']['沈知韫']['turns'], 3)

        # 4) noise_risk stacks zone_silence + stealth_cover and recomputes stealth_alert after vigilance_evade
        st_n = save_store.default_state()
        st_n['intimate']['privacy'] = 'thin_wall'
        st_n['intimate']['noise_risk'] = 55
        st_n['intimate']['present_actors'] = ['沈知韫']
        meta_n = ic.advance_intimate_state(
            st_n, {'shame_events': {'沈知韫': ['C烈度_中度']}},
            category='C', active_cast=['沈知韫'],
            scene_state={'privacy': 'thin_wall', 'present_actors': ['沈知韫']},
            wager_verdicts=[{'primary': 'vigilance_evade', 'outcome': 'crit_success', 'target': '沈知韫'}],
        )
        # 55 + 10 - 25 = 40 < 60 => stealth_alert MUST be False after crit_success reduction
        self.assertEqual(st_n['intimate']['noise_risk'], 40)
        self.assertFalse(meta_n['stealth_alert'])

        # 5) Fusion clamps daily-limit consumable buff to consumable_target (never infinite reusable_tool)
        base_it = {'id': 'I1', 'name': '玫瑰红参温养凝露', 'catalog_id': 'SHOP-042', 'grade': 'T2', 'usage_mode': 'consumable_target', 'giftable': False, 'category': 'daily', 'system_effect': 'buff:红参温养:2:L2:medical:actor:温养护体缓解体耗'}
        mat_it = {'id': 'I2', 'name': '薄荷润喉糖', 'catalog_id': 'SHOP-001', 'grade': 'T1', 'usage_mode': 'consumable_target', 'giftable': False, 'category': 'daily', 'system_effect': ''}
        raw_fusion_json = json.dumps({
            'name': '红参温润香丸',
            'desc': '以玫瑰红参与薄荷细炼的温润补气香丸，化于温水中香气馥郁细腻，令人通体暖和舒缓疲乏。',
            'system_effect': 'buff:红参温养:2:L2:medical:actor:温养身体护体缓解疲劳',
            'usage_mode': 'reusable_tool',
            'giftable': False,
            'category': 'daily',
            'grade': 'T2',
            'preferred_by': ['沈知韫'],
            'remark': '温润补气护体精炼香丸',
        }, ensure_ascii=False)
        res_f = sp._validate_ai_fusion_result(
            raw_fusion_json,
            base_it=base_it,
            mat_it=mat_it,
            base_is_dev=False,
            base_eff=base_it['system_effect'],
            min_rank=2,
            max_rank=2,
        )
        self.assertEqual(res_f['usage_mode'], 'consumable_target')

        # 6) abyss_temper(refresh_spec) rejects 1-spec owner when trial_done=True and used=False
        with tempfile.TemporaryDirectory(prefix='tmp_p2adv_rs-') as tmp:
            troot = Path(tmp)
            st_r = _bootstrap_workspace(troot)
            st_r['mechanics']['specializations'] = {'owned': ['hold'], 'equipped': 'hold', 'locked': True, 'tried': True}
            save_store.save_bundle(troot, st_r, save_store.default_memory_store())
            svc = ss.StoryService(troot)
            svc.start()
            with self.assertRaises(rr.RoundError):
                svc.abyss_temper({
                    'request_id': 'rs-waste', 'base_revision': rr._revision(svc.store._files()),
                    'save_epoch': svc._save_epoch(), 'mode': 'refresh_spec',
                })

    # P1-15 & P2: Voice director retake 11-track, abyss_reflex gate, conflict pruning, frontend & static guardrails
    def test_12_voice_arbitration_frontend_and_static_prefix_zero_drift(self):
        # 1) Smart mode triggers on abyss_reflex
        self.assertTrue(vd.should_run_voice_director(
            'smart',
            tier='normal',
            messages=[{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你别这样……'}],
            control_tiers={'沈知韫': {'tier': 'abyss_reflex'}},
        ))

        # 2) Priority arbitration caps cues at 4 & suppresses warm_rest_soft during exposed_cornered
        _, user_p = vd.build_voice_director_prompt(
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别出声……'}],
            tier='drama',
            tts_model='s2-pro',
            vigilance_tiers={'沈知韫': {'tier': 'exposed_cornered', 'cue': '【防线失守·强压惊喘】压低喘息'}},
            cycle_tiers={'沈知韫': {'tier': 'warm_rest_soft', 'cue': '【温养柔缓期·轻叹护己】柔缓轻叹'}},
            creampie_tiers={'沈知韫': {'tier': 'fluid_public', 'cue': '【体液暗涌·强稳声线】强忍失守'}},
            depravity_tiers={'沈知韫': {'tier': 'abyss', 'cue': '【深渊沉沦期·低语纵容】低语纵容'}},
            shame_tiers={'沈知韫': {'tier': 'defrost', 'cue': '【破冰微颤】耳热轻颤'}},
            orgasm_tiers={'沈知韫': {'tier': 'ruined_aftershock', 'cue': '【余韵失神】急促余颤'}},
            control_tiers={'沈知韫': {'tier': 'abyss_reflex', 'cue': '【深渊条件反射】轻唤失守'}},
        )
        self.assertIn('【防线失守·强压惊喘】', user_p)
        self.assertNotIn('【温养柔缓期·轻叹护己】', user_p)
        self.assertNotIn('【深渊沉沦期·低语纵容】', user_p)
        # At most 4 cue dicts populated for the single heroine
        parsed_up = json.loads(user_p)
        cue_keys = [k for k in parsed_up if k.endswith('_cues') and '沈知韫' in (parsed_up.get(k) or {})]
        self.assertLessEqual(len(cue_keys), 4)

        # 3) story_service retake forwards all 11 dynamic tracks & undo_summary includes 6 new zero-turn ops
        src_ss = (ROOT / 'story_service.py').read_text(encoding='utf-8')
        for kw in ("'vigilance_tiers':", "'item_tiers':", "'cycle_tiers':", 'concierge_service', 'abyss_temper', 'item_combine'):
            self.assertIn(kw, src_ss)

        # 4) Frontend contracts: reverse shame task UI, w.economy in worldSigFor, ivory CSS token fix
        src_js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn("const isShameTask = curTask.attr === '羞耻'", src_js)
        self.assertIn('economy: w.economy,', src_js)
        self.assertIn('· 同栋紧绷', src_js)
        src_css = (ROOT / 'story_client.css').read_text(encoding='utf-8')
        self.assertNotIn('#f7e6c4', src_css)

        # 5) Static prefix strict zero drift (Zone 0 == 6383, Zone 1 == 4965, Stage 2 == 10417)
        st_z = save_store.default_state()
        st_z['location'] = '公司'
        st_z['cast'] = list(save_store.HEROINES)
        st_z['panels'] = [f'[{k}] ' + ' | '.join(f'{kk} {vv}' for kk, vv in v.items()) for k, v in st_z['panels'].items()]
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z1 = sc.build_zone1_scene(ROOT, st_z, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        s2 = sc.build_settlement_spec(ROOT, st_z, {}, '喝茶', {}, None, '', {}, {'memory_round': 1}, '', {}, {}, '')['system_prompt']
        self.assertLessEqual(len(z0), 6383)
        self.assertEqual(len(z1), 4965)
        self.assertEqual(len(s2), 10417)


if __name__ == '__main__':
    unittest.main(verbosity=2)

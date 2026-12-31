#!/usr/bin/env python3
"""体力与耐力属性全量改造专项测试（P0 + P1 + P2）。"""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd
from story_service import StoryService
from test_interaction import fixture


def _make_view(state, cast=None, location='徐家主宅'):
    st = save_store.normalize_state(copy.deepcopy(state))
    cast_list = list(cast or ['沈知韫'])
    panels_txt = [
        f"[系统宿主] 积分 {st['panels']['系统宿主']['积分']} | 经验值 {st['panels']['系统宿主']['经验值']} | 体力 {st['panels']['系统宿主']['体力']} | 商业嗅觉 {st['panels']['系统宿主']['商业嗅觉']} | 魅力 {st['panels']['系统宿主']['魅力']}",
    ]
    for h in save_store.HEROINES:
        p = st['panels'][h]
        panels_txt.append(
            f"[{h}] 好感 {p['好感']} | 羞耻 {p['羞耻']} | 欲望 {p['欲望']} | 堕落 {p['堕落']} | 体力 {p['体力']} | 高潮 {p['高潮']} | 内射 {p['内射']}次 | 怀孕 {p['怀孕']} | 被动 Lv.{p['被动']}"
        )
    return {
        'location': location,
        'cast': cast_list,
        'panels': panels_txt,
        'presence': {h: {'location': location, 'building': location} for h in cast_list},
        'vigilance': {'position': '外地', 'targets': []},
        'intimate': st['intimate'],
        'mechanics': st['mechanics'],
        'npc_mind': st['npc_mind'],
        'physiology': st.get('physiology') or {},
        'buffs': st.get('buffs') or {},
        'items': st.get('items', {}).get('active') or [],
    }


class StaminaVigorOverhaulTests(unittest.TestCase):
    def test_01_stage1_host_clean_and_heroine_five_tier_languor(self):
        # 1. Host vigor: zero 护底 jargon across all tiers + non-intimate <25 + session_releases / refractory stratification
        for vig_v, expected_sub in (
            (10, '体能与耐力已近枯竭'),
            (20, '持续缠绵后耐力逼近临界'),
            (40, '连番拉锯后体能消耗明显'),
            (60, '亲密续航稳定从容'),
            (85, '持久掌控底气'),
        ):
            st = save_store.default_state()
            st['intimate']['scene_active'] = True
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            st['intimate']['host_phys']['vigor'] = vig_v
            brief = sc.compile_state_qualitative_brief(_make_view(st, ['沈知韫']), memory_text='', text='你贴近她腰侧轻吻')
            self.assertNotIn('护底', brief)
            self.assertIn(expected_sub, brief)

        st_non = save_store.default_state()
        st_non['intimate']['scene_active'] = False
        st_non['intimate']['host_phys']['vigor'] = 18
        brief_non = sc.compile_state_qualitative_brief(_make_view(st_non, ['沈知韫']), memory_text='', text='你在客厅喝茶聊公事')
        self.assertIn('方才纵欲消耗尚未缓过', brief_non)
        self.assertNotIn('护底', brief_non)

        st_rel = save_store.default_state()
        st_rel['intimate']['scene_active'] = True
        st_rel['intimate']['host_phys'].update(vigor=55, session_releases=2, refractory=2)
        b_ref2 = sc.compile_state_qualitative_brief(_make_view(st_rel, ['沈知韫']), memory_text='', text='贴近她耳侧轻吻')
        self.assertIn('本场已连续释放多次', b_ref2)
        self.assertIn('连番释放后正处射后不应期', b_ref2)
        st_rel['intimate']['host_phys']['refractory'] = 1
        b_ref1 = sc.compile_state_qualitative_brief(_make_view(st_rel, ['沈知韫']), memory_text='', text='贴近她耳侧轻吻')
        self.assertIn('刚经历释放正处短不应期', b_ref1)

        # 2. Heroine 5-tier + 3-heroine pleasure_languor + preserve 体力尚可/体力不足 & 低负荷照料 + afterglow body_dev
        st_h = save_store.default_state()
        st_h['intimate']['scene_active'] = True
        st_h['intimate']['privacy'] = 'locked_private'
        st_h['intimate']['present_actors'] = list(save_store.HEROINES)
        for h in save_store.HEROINES:
            st_h['panels'][h]['体力'] = 30
        b_lang = sc.compile_state_qualitative_brief(_make_view(st_h, list(save_store.HEROINES)), memory_text='', text='揽住她发软的腰身')
        self.assertIn('沈知韫当下心理与边界：体力不足', b_lang)
        self.assertIn('端庄仪态难以撑稳', b_lang)
        self.assertIn('香汗浸湿锁骨、腰腿发软', b_lang)
        self.assertIn('冷白肩背沁汗发抖', b_lang)

        st_mid = save_store.default_state()
        st_mid['intimate']['scene_active'] = True
        st_mid['intimate']['present_actors'] = ['苏婉青']
        st_mid['panels']['苏婉青']['体力'] = 60
        b_mid = sc.compile_state_qualitative_brief(_make_view(st_mid, ['苏婉青']), memory_text='', text='继续缠绵亲吻')
        self.assertIn('苏婉青当下心理与边界：体力尚可', b_mid)
        self.assertIn('体能正肉眼可见地滑向柔软松弛', b_mid)

        # 1..15 afterglow keeps gentle cue & body_dev sensitivity, non-afterglow keeps 低负荷照料
        st_ag = save_store.default_state()
        st_ag['intimate']['scene_active'] = False
        st_ag['intimate']['present_actors'] = ['沈知韫']
        st_ag['panels']['沈知韫']['体力'] = 12
        st_ag['intimate']['afterglow_window']['沈知韫'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False}
        st_ag['intimate']['body_dev']['沈知韫']['foot'] = 85
        b_ag = sc.compile_state_qualitative_brief(_make_view(st_ag, ['沈知韫']), memory_text='', text='轻轻摩挲她的脚踝')
        self.assertIn('高潮余韵脱力', b_ag)
        self.assertIn('接触敏感反应', b_ag)

        st_ag['intimate']['afterglow_window']['沈知韫']['turns'] = 0
        b_daily_low = sc.compile_state_qualitative_brief(_make_view(st_ag, ['沈知韫']), memory_text='', text='递杯温水')
        self.assertIn('低负荷照料', b_daily_low)

        # Public post-intimacy leg-weakness cue when stamina <= 50
        st_pub = save_store.default_state()
        st_pub['intimate']['privacy'] = 'semi_open'
        st_pub['intimate']['present_actors'] = ['苏婉青']
        st_pub['panels']['苏婉青']['体力'] = 45
        st_pub['intimate']['traces']['苏婉青'] = [{'kind': '腿软潮红', 'visible': False, 'desc': '步履微虚', 'turns': 2}]
        b_pub = sc.compile_state_qualitative_brief(_make_view(st_pub, ['苏婉青']), memory_text='', text='陪她在客厅坐下')
        self.assertIn('纵欲后腰腿仍留细微发软', b_pub)

    def test_02_stage2_gate_hint_stamina_segment_zero_static(self):
        st = save_store.default_state()
        for sta_v, expect_seg in ((100, '充沛'), (60, '充沛'), (59, '消耗'), (35, '消耗'), (34, '倦怠'), (16, '倦怠'), (15, '断电'), (1, '断电'), (0, '透支见底')):
            st['panels']['苏婉青']['体力'] = sta_v
            gh = sc.build_gate_hint(st, ['苏婉青'])
            self.assertEqual(gh['苏婉青']['体力段'], expect_seg)
            self.assertFalse(any(ch.isdigit() for ch in gh['苏婉青']['体力段']))
        spec = sc.build_settlement_spec(
            ROOT, _make_view(st, ['苏婉青']), {}, '关心她', {}, None, '', {}, {'memory_round': 1}, '', {}, {}, '',
        )
        self.assertIn('体力段', spec['user_context']['gate_hint_note'])
        self.assertLessEqual(len(spec['system_prompt']), 10464)

    def test_03_admit_tags_ds08_ds10_and_collapse_validation(self):
        # 1. _admit_tags blocks DS_08 & DS_10 on calm tea and negated resistance, allows real tension / violent push
        t_ds08 = ic._event_tag('DS_08')
        t_ds10 = ic._event_tag('DS_10')
        calm_q = '沈知韫微笑着替你斟了一杯热茶，神色温和从容。'
        self.assertEqual(sp._admit_tags(ic, [t_ds08, t_ds10], '沈知韫', calm_q, [], 'A', False), [])
        neg_q = '她早已放弃挣扎不再推开你，只是低声喘息。'
        self.assertEqual(sp._admit_tags(ic, [t_ds10], '沈知韫', neg_q, [], 'C', True), [])
        tense_q = '她指尖僵直、心头一凛，慌乱地屏住呼吸望向门外。'
        self.assertEqual(sp._admit_tags(ic, [t_ds08], '沈知韫', tense_q, [], 'A', False), [t_ds08])
        resist_q = '她猛地反应过来，双手抵在胸前用力推开你，拼命挣扎想挣脱。'
        self.assertEqual(sp._admit_tags(ic, [t_ds10], '沈知韫', resist_q, [], 'C', True), [t_ds10])

        # 2. resolution() blocks collapse on calm text & on high stamina/vigor, allows genuine low-stamina collapse
        with tempfile.TemporaryDirectory(prefix='tmp_collapse-') as td:
            root = fixture(td, progression=True)
            svc = StoryService(root)
            files = svc.store._files()
            def _mk_body(msg_txt, sleep_ev, cur_files):
                sel_c = {'segment_id': 's1', 'option_id': 'A'}
                q_c = sp.quote(root, cur_files, sel_c, '对话推进')
                return {
                    'selection': sel_c,
                    'audit': {'reservation': {'status': 'held', 'quote': q_c}},
                    'messages': [{'kind': 'narration', 'speaker': '', 'text': msg_txt}],
                    'resolution': {
                        'category': 'A',
                        'basis': '常规行动推进',
                        'clock': {'day': 1, 'time': '09:30', 'basis': '对话推进半小时'},
                        'events': [],
                        'memory': {'fact': '测试记录'},
                        'conditions': {'npc': '沈知韫', 'scene': '客厅', 'intensity': 'A', 'effective_progress': False, 'action_changed': False, 'stress_signals': 0, 'breakout_triggered': []},
                        'sleep': {'kind': 'collapse', 'start': None, 'evidence': sleep_ev},
                        'task': None,
                        'items': [],
                    },
                }
            # Calm evidence rejected
            with self.assertRaises(rr.RoundError):
                sp.resolution(root, files, _mk_body('客厅阳光安静，两人随口聊起行程。', '客厅阳光安静，两人随口聊起行程。', files))
            # Collapse evidence but host stamina=100, vigor=100 rejected
            with self.assertRaises(rr.RoundError):
                sp.resolution(root, files, _mk_body('徐志北眼前一黑体力不支晕倒在沙发边。', '徐志北眼前一黑体力不支晕倒在沙发边。', files))
            # Genuine low stamina <= 30 with collapse evidence accepted
            st, ly, _ = save_store.load_bundle(root)
            st['panels']['系统宿主']['体力'] = 20
            save_store.save_bundle(root, st, ly)
            files_low = svc.store._files()
            res_ok = sp.resolution(root, files_low, _mk_body('徐志北眼前一黑体力不支晕倒在沙发边。', '徐志北眼前一黑体力不支晕倒在沙发边。', files_low))
            self.assertEqual(res_ok['sleep']['kind'], 'collapse')

    def test_04_cluster_scaling_vigor_and_heroine_stamina(self):
        # 1. Heroine natural stamina drain scales with beat_steps >= 2, unchanged at beat_steps=1
        with tempfile.TemporaryDirectory(prefix='tmp_cl_sta-') as td:
            root = fixture(td, progression=True)
            mem_file = str(root / rr.FILES[0])
            sh_heavy = {'沈知韫': [ic._event_tag('SHAME_04')]}
            res1 = ic.process_desire_stamina_system({}, mem_file, active_cast=['沈知韫'], shame_events=sh_heavy, intimate_active=True, beat_steps=1)
            res5 = ic.process_desire_stamina_system({}, mem_file, active_cast=['沈知韫'], shame_events=sh_heavy, intimate_active=True, beat_steps=5)
            self.assertEqual(res1['沈知韫']['体力'], 94)  # 100 - 6
            self.assertEqual(res5['沈知韫']['体力'], 90)  # 100 - round(6 * 1.6) = 90

        # 2. Host vigor tier drain scales with beat_steps >= 2, unchanged at beat_steps=1
        def _run_vig(steps):
            st = save_store.default_state()
            st['intimate']['scene_active'] = True
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            st['intimate']['host_phys']['vigor'] = 80
            prose_v = '你用力抱住沈知韫深入交合。'
            facts_v = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': prose_v}], ['沈知韫'])
            for rv in facts_v:
                if rv.get('kind') == 'touch':
                    rv['eligible'] = True
            ic.advance_intimate_state(
                st, {'shame_events': {'沈知韫': [ic._event_tag('SHAME_04')]}, 'ds_events': {}, 'affection_events': {}, 'depravity_events': {}, 'host_events': []},
                scene_state={'intimate_active': True, 'privacy': 'locked_private'},
                active_cast=['沈知韫'], building_cast=['沈知韫'],
                sleep_kind='none', location_changed=False, category='C',
                prose_text=prose_v,
                facts=facts_v,
                beat_steps=steps,
            )
            return st['intimate']['host_phys']['vigor']

        self.assertEqual(_run_vig(1), 73)  # 80 - 7
        self.assertEqual(_run_vig(5), 69)  # 80 - round(7 * 1.6) = 80 - 11 = 69

    def test_05_rest_overnight_cycle_and_short_daytime_rest(self):
        with tempfile.TemporaryDirectory(prefix='tmp_rest_ov-') as td:
            root = fixture(td, progression=True)
            svc = StoryService(root)
            st, ly, _ = save_store.load_bundle(root)
            st['runtime']['clock'] = {'day': 1, 'time': '23:30'}
            st['runtime']['item_recovered'] = 40
            st['panels']['系统宿主']['体力'] = 15
            st['panels']['苏婉青']['体力'] = 30
            st['panels']['苏婉青']['高潮'] = 75
            st['intimate']['host_phys']['vigor'] = 22
            st['buffs']['actors']['苏婉青'] = [
                {'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'tier': 'L1', 'turns': 18, 'decay_mode': 'global_turn'}
            ]
            save_store.save_bundle(root, st, ly)
            # Mirror runtime into data.json so sp.state() reads exact clock & item_recovered
            dpath = root / 'data.json'
            data_obj = json.loads(dpath.read_text(encoding='utf-8'))
            data_obj['story_runtime'] = {
                'version': 1, 'clock': {'day': 1, 'time': '23:30'}, 'memory_round': 2,
                'last_closed': 1, 'phase': 'resting', 'item_recovered': 40, 'action_index': 2, 'closed_by': '',
            }
            dpath.write_text(json.dumps(data_obj, ensure_ascii=False, indent=2), encoding='utf-8')

            files = svc.store._files()
            sel_ov = {'segment_id': 'seg1', 'option_id': 'REST', 'rest_hours': 8, 'rest_place': 'here'}
            q_ov = sp.quote(root, files, sel_ov, '就地休息8小时。')
            req_body = {
                'request_id': 'rest-ov-1',
                'input': '就地休息8小时。',
                'selection': sel_ov,
                'operation': None,
                'messages': [{'kind': 'narration', 'speaker': '', 'text': '关灯后安稳睡了一觉，醒来已是次日清晨。'}],
                'audit': {'reservation': {'status': 'held', 'before_memory': __import__('base64').b64encode(files[rr.FILES[0]]).decode(), 'quote': q_ov}},
                'resolution': {
                    'category': 'SYSTEM',
                    'basis': '玩家选择休息8小时',
                    'clock': {'day': 2, 'time': '07:30', 'basis': '按玩家选择休息8小时'},
                    'events': [],
                    'memory': {'fact': '跨夜长休8小时'},
                    'conditions': None,
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
            }
            parsed = sp.resolution(root, files, req_body)
            with tempfile.TemporaryDirectory(prefix='tmp_stage_ov-') as stg:
                stg_p = Path(stg)
                for rel, raw in files.items():
                    dst = stg_p / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(raw)
                eng = rr._engine(root, stg_p)
                sp.apply_staged(svc.store, eng, stg_p, req_body, files, parsed)
                st_after, _, _ = save_store.load_bundle(stg_p)
                self.assertEqual(st_after['runtime']['item_recovered'], 0)
                self.assertEqual(st_after['panels']['系统宿主']['体力'], 100)
                self.assertEqual(st_after['intimate']['host_phys']['vigor'], 100)
                self.assertGreaterEqual(st_after['panels']['苏婉青']['体力'], 70)
                self.assertEqual(st_after['panels']['苏婉青']['高潮'], 0)
                fl_after = [b for b in st_after['buffs']['actors']['苏婉青'] if save_store.is_fluid_lock(b)]
                self.assertEqual(fl_after[0]['turns'], 12)  # 18 - 6

        # Short daytime REST (09:00 -> 11:00, 2h) stays +20 host stamina only and does NOT clear item_recovered
        with tempfile.TemporaryDirectory(prefix='tmp_rest_short-') as td:
            root = fixture(td, progression=True)
            svc = StoryService(root)
            st, ly, _ = save_store.load_bundle(root)
            st['runtime']['clock'] = {'day': 1, 'time': '09:00'}
            st['runtime']['item_recovered'] = 30
            st['runtime']['phase'] = 'resting'
            st['panels']['系统宿主']['体力'] = 4
            save_store.save_bundle(root, st, ly)
            dpath = root / 'data.json'
            data_obj = json.loads(dpath.read_text(encoding='utf-8'))
            data_obj['story_runtime'] = {
                'version': 1, 'clock': {'day': 1, 'time': '09:00'}, 'memory_round': 2,
                'last_closed': 1, 'phase': 'resting', 'item_recovered': 30, 'action_index': 2, 'closed_by': '',
            }
            dpath.write_text(json.dumps(data_obj, ensure_ascii=False, indent=2), encoding='utf-8')
            files = svc.store._files()
            sel_s = {'segment_id': 'seg1', 'option_id': 'REST', 'rest_hours': 2, 'rest_place': 'here'}
            q_s = sp.quote(root, files, sel_s, '就地休息2小时。')
            req_short = {
                'request_id': 'rest-short-1',
                'input': '就地休息2小时。',
                'selection': sel_s,
                'operation': None,
                'messages': [{'kind': 'narration', 'speaker': '', 'text': '午间小憩两小时缓了缓神。'}],
                'audit': {'reservation': {'status': 'held', 'before_memory': __import__('base64').b64encode(files[rr.FILES[0]]).decode(), 'quote': q_s}},
                'resolution': {
                    'category': 'SYSTEM',
                    'basis': '玩家选择休息2小时',
                    'clock': {'day': 1, 'time': '11:00', 'basis': '按玩家选择休息2小时'},
                    'events': [],
                    'memory': {'fact': '白日小休2小时'},
                    'conditions': None,
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
            }
            parsed_s = sp.resolution(root, files, req_short)
            with tempfile.TemporaryDirectory(prefix='tmp_stage_s-') as stg:
                stg_p = Path(stg)
                for rel, raw in files.items():
                    dst = stg_p / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(raw)
                eng = rr._engine(root, stg_p)
                sp.apply_staged(svc.store, eng, stg_p, req_short, files, parsed_s)
                st_s, _, _ = save_store.load_bundle(stg_p)
                self.assertEqual(st_s['panels']['系统宿主']['体力'], 24)  # 4 + 2*10
                self.assertEqual(st_s['runtime']['item_recovered'], 30)  # preserved!

    def test_06_high_vigor_dominance_and_refractory_rekindle(self):
        # 1. _compute_orgasm_mult +0.04 vigor mastery while preserving P03 baseline & 1.50x cap
        m_p03, d_p03 = ic._compute_orgasm_mult(60, 20, host_vigor=93, heroine_stamina=98, host_endure_level=0)
        self.assertEqual(d_p03['vigor_mastery_bonus'], 0.0)
        m_dom, d_dom = ic._compute_orgasm_mult(60, 20, host_vigor=85, heroine_stamina=45, host_endure_level=0)
        self.assertAlmostEqual(d_dom['vigor_mastery_bonus'], 0.04)
        self.assertAlmostEqual(m_dom - m_p03, 0.04, places=4)
        m_end, d_end = ic._compute_orgasm_mult(60, 20, host_vigor=85, heroine_stamina=95, host_endure_level=2)
        self.assertAlmostEqual(d_end['vigor_mastery_bonus'], 0.04)
        m_cap, _ = ic._compute_orgasm_mult(95, 90, host_charm=95, host_vigor=95, heroine_stamina=30, host_endure_level=2)
        self.assertLessEqual(m_cap, 1.50)

        # 2. scale_wager +4 for high vigor vs fatigued target
        def _wp(vig_v):
            st = save_store.default_state()
            st['location'] = '徐家主宅'
            st['panels']['沈知韫'].update({'好感': 65, '羞耻': 60, '体力': 40, '欲望': 50, '堕落': 20})
            st['intimate']['scene_active'] = True
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            st['intimate']['host_phys']['vigor'] = vig_v
            return sw.build_wager_preview(st, action='趁势逼近吻她', daily_tactic='bold')['effective_score']
        self.assertEqual(_wp(85) - _wp(60), 4)

        # 3. Refractory oral service rekindle: refractory 2 -> 0 & vigor +5
        st_rk = save_store.default_state()
        st_rk['intimate']['scene_active'] = True
        st_rk['intimate']['privacy'] = 'locked_private'
        st_rk['intimate']['present_actors'] = ['苏婉青']
        st_rk['intimate']['host_phys'].update(vigor=40, desire=60, climax=10, refractory=2, session_releases=2)
        notes_rk = []
        prose_rk = '苏婉青伏低身子用唇舌轻轻含住他的下身替他口交撩拨。'
        facts_rk = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': prose_rk}], ['苏婉青'])
        for r_rk in facts_rk:
            if r_rk.get('kind') == 'touch':
                r_rk['eligible'] = True
        ic.advance_intimate_state(
            st_rk, {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'depravity_events': {}, 'host_events': []},
            scene_state={'intimate_active': True, 'privacy': 'locked_private'},
            active_cast=['苏婉青'], building_cast=['苏婉青'],
            sleep_kind='none', location_changed=False, category='B',
            prose_text=prose_rk, facts=facts_rk, calc_notes_out=notes_rk,
        )
        self.assertEqual(st_rk['intimate']['host_phys']['refractory'], 0)
        # 40 - 4 (B drain) + 5 (rekindle) = 41
        self.assertEqual(st_rk['intimate']['host_phys']['vigor'], 41)
        self.assertTrue(any('不应期侍奉撩拨重燃' in str(n.get('text') or '') for n in notes_rk))

        # 4. Consecutive 2nd release in same session grants control +2
        st_r2 = save_store.default_state()
        st_r2['intimate']['scene_active'] = True
        st_r2['intimate']['privacy'] = 'locked_private'
        st_r2['intimate']['present_actors'] = ['苏婉青']
        st_r2['intimate']['control']['苏婉青'] = 0
        st_r2['intimate']['host_phys'].update(vigor=70, desire=75, climax=95, refractory=0, session_releases=1)
        notes_r2 = []
        prose_r2 = '你沉腰顶进苏婉青最深处彻底内射释放，滚烫精液尽数灌进她体内。'
        facts_r2 = ic.action_facts([{'kind': 'narration', 'speaker': '', 'text': prose_r2}], ['苏婉青'])
        for r_r2 in facts_r2:
            if r_r2.get('kind') == 'touch':
                r_r2['eligible'] = True
        ic.advance_intimate_state(
            st_r2,
            {'shame_events': {'苏婉青': [ic._event_tag('SHAME_07')]}, 'ds_events': {}, 'affection_events': {}, 'depravity_events': {}, 'host_events': [ic._event_tag('HOST_04')]},
            scene_state={'intimate_active': True, 'privacy': 'locked_private'},
            active_cast=['苏婉青'], building_cast=['苏婉青'],
            sleep_kind='none', location_changed=False, category='C',
            prose_text=prose_r2, facts=facts_r2, calc_notes_out=notes_r2,
        )
        self.assertEqual(st_r2['intimate']['host_phys']['session_releases'], 2)
        # 私密破界内射(+3) + 连续释放持久续航震撼(+2) = +5
        self.assertEqual(st_r2['intimate']['control']['苏婉青'], 5)
        self.assertTrue(any('连续释放持久续航震撼' in str(n.get('text') or '') for n in notes_r2))

    def test_07_languor_relation_options(self):
        st = save_store.default_state()
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['scene_active'] = True
        tp = ic.compute_tension_profile('苏婉青', cur_aff=70, cur_shame=45, cur_des=60, cur_dep=30, cur_passive=2, cur_sta=25, privacy='locked_private')
        opt_int = ic.relation_options(
            '苏婉青', tp, affection=70, shame=45, depravity=30, passive=2, energy=25,
            privacy='locked_private', room=['徐志北', '苏婉青'], mind=st['npc_mind']['苏婉青'],
            mechanics=st['mechanics'], intimate=st['intimate'], has_tonic_item=True,
        )
        ids_int = [o['id'] for o in opt_int['options']]
        self.assertIn('languor_hold', ids_int)
        self.assertIn('feed_tonic', ids_int)

        # Daily non-intimate energy=25 does NOT emit languor_hold
        st['intimate']['scene_active'] = False
        opt_day = ic.relation_options(
            '苏婉青', tp, affection=70, shame=45, depravity=30, passive=2, energy=25,
            privacy='locked_private', room=['徐志北', '苏婉青'], mind=st['npc_mind']['苏婉青'],
            mechanics=st['mechanics'], intimate=st['intimate'], has_tonic_item=True,
        )
        ids_day = [o['id'] for o in opt_day['options']]
        self.assertNotIn('languor_hold', ids_day)
        self.assertEqual(ids_day, ['rest', 'later'])

    def test_08_shop_new_items_and_medical_tiered_recovery(self):
        cat = sp.load_shop_catalog(ROOT)
        by_id = {it['id']: it for it in cat['items']}
        self.assertEqual(len(cat['items']), 44)
        for sid in ('SHOP-040', 'SHOP-041', 'SHOP-042'):
            self.assertIn(sid, by_id)
            self.assertTrue(sp.VALID_SYSTEM_EFFECT_RE.match(by_id[sid]['system_effect']), sid)

        st = save_store.default_state()
        st['items']['active'] = [
            {'id': 'ITEM-H1', 'catalog_id': 'SHOP-040', 'name': by_id['SHOP-040']['name'], 'system_effect': by_id['SHOP-040']['system_effect']},
            {'id': 'ITEM-H2', 'catalog_id': 'SHOP-041', 'name': by_id['SHOP-041']['name'], 'system_effect': by_id['SHOP-041']['system_effect']},
        ]
        prof = save_store.compute_host_stamina_profile(st)
        self.assertEqual(prof['stamina_max'], 135)
        self.assertEqual(prof['endure_level'], 2)

        # L2 medical buff recovers +8 per non-draining turn (vs +3 for L1, +12 for L3)
        for tier_str, expect_gain in (('L1', 3), ('L2', 8), ('L3', 12)):
            with tempfile.TemporaryDirectory(prefix=f'tmp_med_{tier_str}-') as td:
                root = fixture(td, progression=True)
                st_m, ly_m, _ = save_store.load_bundle(root)
                st_m['panels']['苏婉青']['体力'] = 40
                st_m['buffs']['actors']['苏婉青'] = [
                    {'name': '红参温养', 'effect_id': 'care', 'domain': 'medical', 'tier': tier_str, 'turns': 3, 'decay_mode': 'presence_or_clock'}
                ]
                save_store.save_bundle(root, st_m, ly_m)
                eng = rr._engine(root, root)
                eng.apply_story_events(
                    {'affection_events': {}, 'depravity_events': {}, 'shame_events': {}, 'ds_events': {}, 'host_events': [], 'vigilance_events': {}},
                    None, 2, active_cast=['苏婉青'], action_category='A',
                )
                st_post, _, _ = save_store.load_bundle(root)
                self.assertEqual(st_post['panels']['苏婉青']['体力'], 40 + expect_gain, tier_str)

        # Feeding SHOP-042 via apply_staged (use_item) immediately restores +10 heroine stamina (and mounts L2 medical buff)
        with tempfile.TemporaryDirectory(prefix='tmp_feed042-') as td:
            root = fixture(td, progression=True)
            svc = StoryService(root)
            st_f, ly_f, _ = save_store.load_bundle(root)
            st_f['panels']['苏婉青']['体力'] = 30
            st_f['presence']['苏婉青'] = {'location': st_f['presence']['徐志北']['location'], 'reason': '在场'}
            st_f['intimate']['present_actors'] = ['苏婉青']
            st_f['items']['active'].append({
                'id': 'ITEM-TONIC-1', 'catalog_id': 'SHOP-042', 'name': by_id['SHOP-042']['name'],
                'category': 'daily', 'usage_mode': 'consumable_target', 'quantity': 2,
                'desc': by_id['SHOP-042']['desc'], 'system_effect': by_id['SHOP-042']['system_effect'],
            })
            save_store.save_bundle(root, st_f, ly_f)
            files_f = svc.store._files()
            op_feed = {'code': 'use_item', 'item_id': 'ITEM-TONIC-1', 'target': '苏婉青', 'quantity': 1}
            sel_f = {'segment_id': 'seg1', 'option_id': 'A'}
            q_f = sp.quote(root, files_f, sel_f, '亲手喂苏婉青喝玫瑰红参温养凝露')
            body_f = {
                'request_id': 'feed-042-1',
                'input': '亲手喂苏婉青喝玫瑰红参温养凝露',
                'selection': sel_f,
                'operation': op_feed,
                'messages': [{'kind': 'narration', 'speaker': '', 'text': '你拧开玫瑰红参温养凝露亲手喂苏婉青喝下，她顺从咽下后气息明显缓和了不少。'}],
                'audit': {'reservation': {'status': 'held', 'before_memory': __import__('base64').b64encode(files_f[rr.FILES[0]]).decode(), 'quote': q_f}},
                'resolution': {
                    'category': 'A',
                    'basis': '温和照料喂饮',
                    'clock': {'day': 1, 'time': '09:30', 'basis': '喂饮半小时'},
                    'events': [],
                    'memory': {'fact': '喂苏婉青喝玫瑰红参温养凝露'},
                    'conditions': {'npc': '苏婉青', 'scene': '卧室', 'intensity': 'A', 'effective_progress': False, 'action_changed': False, 'stress_signals': 0, 'breakout_triggered': []},
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                },
            }
            parsed_f = sp.resolution(root, files_f, body_f)
            with tempfile.TemporaryDirectory(prefix='tmp_stg_f-') as stg:
                stg_p = Path(stg)
                for rel, raw in files_f.items():
                    dst = stg_p / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(raw)
                eng = rr._engine(root, stg_p)
                sp.apply_staged(svc.store, eng, stg_p, body_f, files_f, parsed_f)
                st_fa, _, _ = save_store.load_bundle(stg_p)
                # 30 + 10 immediate + 8 L2 medical buff tick = 48
                self.assertEqual(st_fa['panels']['苏婉青']['体力'], 48)

    def test_09_voice_director_languor_cues_and_heroine_fingerprints(self):
        panels_v = {'沈知韫': {'体力': 25}, '苏婉青': {'体力': 15}, '徐念薇': {'体力': 40}}
        intl_v = {'scene_active': True, 'afterglow_window': {}}
        tiers = vd.build_heroine_stamina_voice_tiers(panels_v, intl_v, list(save_store.HEROINES), intimate_active=True)
        self.assertEqual(tiers['沈知韫']['tier'], 'languor_breath')
        self.assertNotIn('苏婉青', tiers)  # <= 15 strictly silent!
        self.assertNotIn('徐念薇', tiers)  # > 35 silent!
        self.assertFalse(any(ch.isdigit() for ch in tiers['沈知韫']['cue']))

        # Daily non-intimate, non-afterglow 25 stays silent
        self.assertEqual(vd.build_heroine_stamina_voice_tiers({'沈知韫': {'体力': 25}}, {'scene_active': False, 'afterglow_window': {}}, ['沈知韫']), {})

        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你先松手。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, stamina_tiers=tiers))
        sys_no, _ = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free')
        sys_yes, usr_yes = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free', stamina_tiers=tiers)
        self.assertEqual(sys_no, sys_yes)  # Strictly +0 static bytes!
        self.assertIn('stamina_cues', json.loads(usr_yes))

        # Heroine stamina fingerprints: 苏 aftercare +6 (4+2), 徐 DS_12 +15 (12+3)
        st_af = save_store.default_state()
        st_af['panels']['苏婉青']['体力'] = 40
        st_af['intimate']['present_actors'] = ['苏婉青']
        st_af['intimate']['afterglow_window']['苏婉青'] = {'turns': 2, 'orgasm_count': 1, 'fluid_relief_grace': True, 'aftercare_extended': False}
        ic.advance_intimate_state(
            st_af, {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'depravity_events': {}, 'host_events': []},
            scene_state={'intimate_active': False, 'privacy': 'locked_private'},
            active_cast=['苏婉青'], building_cast=['苏婉青'],
            sleep_kind='none', location_changed=False, category='A',
            prose_text='你端来温水替她轻轻擦汗顺气，她靠在你肩头安静喝下。',
            facts=[{'kind': 'care', 'heroine': '苏婉青', 'result': 'accepted', 'occurred': True, 'evidence': '替她轻轻擦汗顺气'}],
        )
        # natural_recovery +2 plus aftercare +6 = +8 -> 48
        self.assertEqual(st_af['panels']['苏婉青']['体力'], 48)

        with tempfile.TemporaryDirectory(prefix='tmp_nap_wei-') as td:
            root = fixture(td, progression=True)
            st_n, ly_n, _ = save_store.load_bundle(root)
            st_n['panels']['徐念薇']['体力'] = 50
            st_n['panels']['沈知韫']['体力'] = 50
            save_store.save_bundle(root, st_n, ly_n)
            mem_f = str(root / rr.FILES[0])
            res_n = ic.process_desire_stamina_system(
                {'徐念薇': [ic._event_tag('DS_12')], '沈知韫': [ic._event_tag('DS_12')]},
                mem_f,
                active_cast=['徐念薇', '沈知韫'],
                physiology_map=ic.physiology_cycle_info(1),
            )
            self.assertEqual(res_n['徐念薇']['体力'] - 50, (res_n['沈知韫']['体力'] - 50) + 3)

    def test_10_stat_guide_fix_static_headroom_and_6_new_beats(self):
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertNotIn('两整夜间上限 20', js_txt)
        self.assertNotIn('魅力越高，每次释放消耗的耐力越少', js_txt)
        self.assertIn('情欲软瘫期', js_txt)
        self.assertIn('玫瑰红参温养凝露', js_txt)

        st_calm = _make_view(save_store.default_state(), list(save_store.HEROINES), '公司')
        st_vig = _make_view(save_store.default_state(), list(save_store.HEROINES), '徐家主宅')
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z1_calm = sc.build_zone1_scene(ROOT, st_calm, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        z1_vig = sc.build_zone1_scene(ROOT, st_vig, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        spec = sc.build_settlement_spec(
            ROOT, st_calm, {}, '喝茶', {}, None, '', {}, {'memory_round': 1}, '', {}, {}, '',
        )
        self.assertLessEqual(len(z0), 6383)
        self.assertEqual(len(z1_calm), 4965)
        self.assertLess(len(z1_vig), 7100)
        self.assertEqual(len(spec['system_prompt']), 10417)

        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        by_id = {b['id']: b for b in cat['beats']}
        self.assertEqual(len(cat['beats']), 203)
        self.assertEqual(sum(1 for b in cat['beats'] if b.get('category') == 'erotic_accident'), 150)
        for bid in (
            'BEAT-T2-EROTIC-SHEN-LATE-NAP-GUARD',
            'BEAT-T3-EROTIC-SHEN-HEEL-LANGUOR',
            'BEAT-T2-EROTIC-SU-BATH-DROWSY',
            'BEAT-T3-EROTIC-SU-TEA-WEAK-KNEE',
            'BEAT-T2-EROTIC-WEI-EASEL-ARM-ACHE',
            'BEAT-T3-EROTIC-WEI-LOUNGE-EXHAUST',
        ):
            self.assertIn(bid, by_id)
            self.assertEqual(by_id[bid]['category'], 'erotic_accident')
            self.assertNotIn('招牌', by_id[bid]['objective_event'])
            self.assertNotIn('玉足', by_id[bid]['objective_event'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

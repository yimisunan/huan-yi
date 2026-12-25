#!/usr/bin/env python3
"""「内射与怀孕」全量改造（方案 3 · P0 + P1 + P2）专项回归测试。"""
import copy
import json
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
import save_store as ss
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


class CreampiePregnancyOverhaulTests(unittest.TestCase):
    def _fresh_state(self, *, scene_active=True, privacy='locked_private', loc='市中心顶层公寓', cast=('沈知韫',)):
        st = ss.default_state()
        st['location'] = loc
        st['cast'] = list(cast)
        intl = st['intimate']
        intl['scene_active'] = scene_active
        intl['privacy'] = privacy
        intl['present_actors'] = list(cast)
        intl['session_participants'] = list(cast) if scene_active else []
        st['presence']['徐志北']['location'] = loc
        for h in cast:
            st['presence'].setdefault(h, {'location': loc})['location'] = loc
        return st

    # 1. internal_release 扩容 + SHAME_05 外射全部位 + 4 拍精液残痕可擦/可洗
    def test_01_internal_release_expansion_and_shame05_trace(self):
        internal_pos = [
            '徐志北将滚烫精液全部灌进沈知韫体内。',
            '我把精液全部灌进沈知韫深处。',
            '徐志北彻底失控射满了沈知韫的子宫深处。',
            '徐志北炽热白浊倾泻进沈知韫花心深处。',
            '徐志北直接内射进沈知韫体内。',
        ]
        for txt in internal_pos:
            facts = ic.action_facts([dict(kind='narration', speaker='', text=txt)], ['沈知韫'])
            proof = ic.release_measures(facts)
            self.assertEqual(proof, {'沈知韫': [False]}, f'自然内射句漏判: {txt} -> {facts}')
            admitted = sp._admit_tags(
                ic,
                [ic._event_tag('SHAME_06'), ic._event_tag('DEPRAVITY_03')],
                '沈知韫', txt, facts, 'C', True,
            )
            self.assertIn(ic._event_tag('SHAME_06'), admitted, f'SHAME_06 被误拦: {txt}')

        # 外射、口内、否定不得误判为 internal_release
        internal_neg = [
            '徐志北把滚烫精液外射在沈知韫的小腹上。',
            '徐志北射在了沈知韫白皙腿根上。',
            '徐志北射进了沈知韫口中。',
            '徐志北没有把精液灌进沈知韫体内。',
        ]
        for txt in internal_neg:
            facts = ic.action_facts([dict(kind='narration', speaker='', text=txt)], ['沈知韫'])
            self.assertEqual(ic.release_measures(facts), {}, f'非内射句误判为内射: {txt} -> {facts}')

        # SHAME_05 全部位外射放行 + 4 拍可见精液残痕
        ext_cases = [
            '徐志北把滚烫精液射在了沈知韫白皙腿根上。',
            '徐志北将白浊浇在了沈知韫的小腹与胸口。',
            '徐志北把滚烫精液射在了沈知韫的丰满双乳上。',
        ]
        sh05 = ic._event_tag('SHAME_05')
        for txt in ext_cases:
            facts = ic.action_facts([dict(kind='narration', speaker='', text=txt)], ['沈知韫'])
            admitted = sp._admit_tags(ic, [sh05], '沈知韫', txt, facts, 'C', True)
            self.assertIn(sh05, admitted, f'SHAME_05 外射误拦: {txt}')

        st = self._fresh_state()
        ic.advance_intimate_state(
            st, {'shame_events': {'沈知韫': [sh05]}, 'ds_events': {}, 'host_events': []},
            category='C', active_cast=['沈知韫'],
            prose_text='徐志北把滚烫精液射在了沈知韫小腹上。',
        )
        traces = st['intimate']['traces']['沈知韫']
        semen_tr = next((t for t in traces if t.get('kind') == '精液残痕'), None)
        self.assertIsNotNone(semen_tr)
        self.assertTrue(semen_tr['visible'])
        self.assertEqual(semen_tr['turns'], 4)
        self.assertIn('精液残痕', ic._LOCAL_WIPE_TRACE_KINDS)
        self.assertIn('精液残痕', ic._WASH_OFF_TRACE_KINDS)

        # 局部擦拭可清除精液残痕
        ic.advance_intimate_state(
            st, {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            category='A', active_cast=['沈知韫'],
            prose_text='沈知韫抽过纸巾把小腹上的残痕擦净了。',
        )
        self.assertFalse(any(t.get('kind') == '精液残痕' for t in st['intimate']['traces']['沈知韫']))

    # 2. SHOP-039 无形承欢薄茧 WAL 留存 + 自动判护 + 种印余温回报
    def test_02_invisible_cocoon_shop_wal_and_imprint_bonus(self):
        cat = sp.load_shop_catalog(ROOT, optional=False)
        by_id = {it['id']: it for it in cat['items']}
        self.assertIn('SHOP-038', by_id)
        self.assertIn('SHOP-039', by_id)
        self.assertEqual(by_id['SHOP-038']['shelf'], 'concierge')
        self.assertEqual(by_id['SHOP-039']['shelf'], 'abyss')

        st = self._fresh_state()
        st['buffs']['host'].append({
            'id': 'BUFF-COC-1',
            'name': '无形薄茧',
            'effect_id': 'stealth',
            'domain': 'stealth',
            'tier': 'L3',
            'turns': 5,
            'decay_mode': 'overnight_decay',
            'modifier': 'invisible_cocoon',
            'effect': '生机截留化作深渊种印余温，无套内射留体液锁且免后患。',
        })
        # normalize_state / WAL 序列化必须完整保留 modifier='invisible_cocoon'
        norm_st = ss.normalize_state(st)
        self.assertEqual(norm_st['buffs']['host'][0].get('modifier'), 'invisible_cocoon')
        self.assertTrue(ic.has_active_cocoon_buff(norm_st, '沈知韫'))

        facts = ic.action_facts([dict(kind='narration', speaker='', text='徐志北将滚烫精液灌进沈知韫体内。')], ['沈知韫'])
        self.assertEqual(ic.release_measures(facts), {'沈知韫': [False]})
        self.assertEqual(ic.release_measures(facts, state=norm_st), {'沈知韫': [True]})

        # 开启薄茧时：跳过受孕暗骰（roll==0, latent==0）但仍真实累加内射计数
        with patch.object(ic, 'pregnancy_roll', return_value=1) as mock_rng:
            ic.process_pregnancy_rng(
                {'沈知韫': [ic._event_tag('SHAME_06')]},
                state=norm_st, current_day=6, event_round=3,
                measures=ic.release_measures(facts, state=norm_st),
            )
            self.assertEqual(mock_rng.call_count, 0)
        self.assertEqual(norm_st['panels']['沈知韫']['内射'], 1)
        self.assertEqual(norm_st['mechanics']['pregnancy_latent_until']['沈知韫'], 0)
        self.assertTrue(norm_st['mechanics']['physiology_history']['沈知韫'][-1]['protected'])

        # 薄茧种印余温：湿润 +8、瞬羞 +5、calc_notes 透明
        notes = []
        norm_st['intimate']['wetness']['沈知韫'] = 40
        norm_st['intimate']['acute_shame']['沈知韫'] = 10
        ic.advance_intimate_state(
            norm_st,
            {'shame_events': {'沈知韫': [ic._event_tag('SHAME_07')]}, 'ds_events': {}, 'host_events': []},
            category='C', active_cast=['沈知韫'],
            prose_text='徐志北将滚烫精液灌进沈知韫深处。',
            calc_notes_out=notes,
        )
        self.assertGreaterEqual(norm_st['intimate']['wetness']['沈知韫'], 48)
        self.assertGreaterEqual(norm_st['intimate']['acute_shame']['沈知韫'], 15)
        self.assertTrue(any('无形薄茧' in str(n) for n in notes), notes)

    # 3. 集群/同幕多次内射不再被同 round 误吞，同时保留单次重放幂等
    def test_03_multi_creampie_same_turn_and_replay_idempotence(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / '存档').mkdir()
            (work / 'txt文件/知识库').mkdir(parents=True)
            for name in ('系统标签类.json',):
                (work / 'txt文件/知识库' / name).write_bytes((ROOT / 'txt文件/知识库' / name).read_bytes())
            eng = rr._engine(ROOT, work)
            st = ss.default_state()
            ss.save_bundle(work, st, ss.default_memory_store(prologue_active=False), ss.default_recent(), data_dict={})
            sh07 = eng._event_tag('SHAME_07')
            with patch.object(eng, 'pregnancy_roll', return_value=99):
                # 同轮 2 次内射（例如集群 2 拍合算）：应真实计入 2 次
                eng.apply_story_events(
                    {'shame_events': {'沈知韫': [sh07]}}, None, 1,
                    current_day=1, action_index=5, active_cast=['沈知韫'],
                    release_proofs={'沈知韫': [False, False]}, defer_task=True,
                )
                # 同一轮重复提交相同 proofs：幂等不重加
                eng.apply_story_events(
                    {'shame_events': {'沈知韫': [sh07]}}, None, 1,
                    current_day=1, action_index=5, active_cast=['沈知韫'],
                    release_proofs={'沈知韫': [False, False]}, defer_task=True,
                )
            st_after = ss.load_bundle(work)[0]
            self.assertEqual(st_after['panels']['沈知韫']['内射'], 2)
            ev_rows = [r for r in st_after['mechanics']['physiology_history']['沈知韫'] if r['kind'] == 'event']
            self.assertEqual(len(ev_rows), 2)

    # 4. advance_physiology 自然中文 + 对白 + 你映射 + 严格否定/假设/转述拦截
    def test_04_advance_physiology_natural_chinese_and_negatives(self):
        st = ss.default_state()
        st['mechanics']['pregnancy_latent_until']['沈知韫'] = 3

        # 否定/假设/转述/反问 100% 拦截
        neg_msgs = [
            dict(kind='narration', speaker='', text='沈知韫担心自己会不会怀孕了？'),
            dict(kind='narration', speaker='', text='沈知韫并没有怀孕。'),
            dict(kind='narration', speaker='', text='沈知韫想起上次闺蜜说自己怀孕了。'),
            dict(kind='narration', speaker='', text='沈知韫差点以为自己经期推迟了。'),
            dict(kind='narration', speaker='', text='沈知韫准备明天去做验孕检查。'),
            dict(kind='dialogue', speaker='沈知韫', text='我如果怀孕了怎么办？'),
        ]
        ic.advance_physiology(st, 3, 1, neg_msgs, ['沈知韫', '徐志北'])
        self.assertEqual(ss.physiology_status(st, '沈知韫', '沈知韫'), 'none')
        self.assertEqual(ss.physiology_status(st, '沈知韫', '徐志北'), 'none')

        # 自然中文观察（含动作副词）
        ic.advance_physiology(
            st, 3, 2,
            [dict(kind='narration', speaker='', text='沈知韫轻轻皱眉，注意到自己的生理期推迟了好几天。')],
            ['沈知韫', '徐志北'],
        )
        self.assertEqual(ss.physiology_status(st, '沈知韫', '沈知韫'), 'observed')
        self.assertEqual(ss.physiology_status(st, '沈知韫', '徐志北'), 'none')

        # 自然中文验孕 + 看报告确认
        ic.advance_physiology(
            st, 3, 3,
            [dict(kind='narration', speaker='', text='沈知韫去了医院，完成了验孕检查。')],
            ['沈知韫', '徐志北'],
        )
        ic.advance_physiology(
            st, 3, 4,
            [dict(kind='narration', speaker='', text='沈知韫拿到验孕报告看了一眼，确认自己怀孕了。')],
            ['沈知韫', '徐志北'],
        )
        self.assertEqual(ss.physiology_status(st, '沈知韫', '沈知韫'), 'confirmed')
        self.assertEqual(ss.physiology_status(st, '沈知韫', '徐志北'), 'none')

        # 对白亲口告知（带「志北」/独处）→ 徐志北确诊，同场未获告知第三方隔离
        ic.advance_physiology(
            st, 4, 5,
            [dict(kind='dialogue', speaker='沈知韫', text='志北，我怀孕了。')],
            ['沈知韫', '徐志北', '苏婉青'],
        )
        self.assertEqual(ss.physiology_status(st, '沈知韫', '徐志北'), 'confirmed')
        self.assertEqual(ss.physiology_status(st, '沈知韫', '苏婉青'), 'none')
        self.assertTrue(st['panels']['沈知韫']['怀孕'])

        # 旁白「告诉你」映射徐志北
        st2 = ss.default_state()
        st2['mechanics']['pregnancy_latent_until']['苏婉青'] = 3
        ic.advance_physiology(st2, 3, 1, [dict(kind='narration', speaker='', text='苏婉青做了验孕检查。苏婉青看了验孕报告。')], ['苏婉青', '徐志北'])
        ic.advance_physiology(st2, 4, 2, [dict(kind='narration', speaker='', text='苏婉青红着眼低声告诉你自己怀孕了。')], ['苏婉青', '徐志北'])
        self.assertEqual(ss.physiology_status(st2, '苏婉青', '徐志北'), 'confirmed')
        self.assertTrue(st2['panels']['苏婉青']['怀孕'])

    # 5. resolve_pregnancy_scare 可逆善后闭环 + 后续新暗骰恢复运转
    def test_05_resolve_pregnancy_scare_loop_and_reopen(self):
        st = ss.default_state()
        st['panels']['沈知韫'].update(堕落=20, 羞耻=60, 怀孕=True)
        st['intimate']['control']['沈知韫'] = 0
        st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 30
        st['mechanics']['physiology_history']['沈知韫'] = [
            dict(kind='event', day=1, round=1, seq=0, protected=False, count=1, chance=10, roll=2),
            dict(kind='ready', day=3, round=2, seq=0),
            dict(kind='test', day=3, round=2, seq=1),
            dict(kind='learn', day=3, round=2, seq=2, viewer='沈知韫'),
            dict(kind='tell', day=4, round=3, seq=1, viewer='徐志北'),
        ]
        notes = []
        ok = ic.resolve_pregnancy_scare(st, '沈知韫', 5, 4, source='remedy_item', calc_notes_out=notes)
        self.assertTrue(ok)
        self.assertFalse(st['panels']['沈知韫']['怀孕'])
        self.assertEqual(st['mechanics']['pregnancy_latent_until']['沈知韫'], 0)
        self.assertEqual(ss.physiology_status(st, '沈知韫', '沈知韫'), 'none')
        self.assertEqual(ss.physiology_status(st, '沈知韫', '徐志北'), 'none')
        self.assertEqual(st['intimate']['control']['沈知韫'], 8)
        self.assertEqual(st['panels']['沈知韫']['堕落'], 26)
        self.assertTrue(any('险孕善后' in str(n) for n in notes))

        # 归一化往返必须保留 kind='resolve'
        norm = ss.normalize_state(st)
        self.assertTrue(any(r['kind'] == 'resolve' for r in norm['mechanics']['physiology_history']['沈知韫']))
        self.assertEqual(ss.physiology_status(norm, '沈知韫', '徐志北'), 'none')

        # 善后后，新一次无护内射应重新允许暗骰并正常走完下一轮早孕链（不会串用旧 test）
        with patch.object(ic, 'pregnancy_roll', return_value=1):
            ic.process_pregnancy_rng(
                {'沈知韫': [ic._event_tag('SHAME_07')]},
                state=norm, current_day=10, event_round=8, measures={'沈知韫': [False]},
            )
        self.assertEqual(norm['mechanics']['pregnancy_latent_until']['沈知韫'], 12)
        # Day 11 (未到 ready) 验孕应判 early，不会借用 Day 3 旧 test 直接 learn
        ic.advance_physiology(
            norm, 11, 9,
            [dict(kind='narration', speaker='', text='沈知韫完成了验孕检查。沈知韫看了验孕报告。')],
            ['沈知韫', '徐志北'],
        )
        self.assertEqual(ss.physiology_status(norm, '沈知韫', '沈知韫'), 'none')

    # 6. Stage 1 Zone 2 承精五阶分化（N11 禁用词零出现）+ observed/confirmed 三女主 + 大嫂带液面对徐承邺
    def test_06_stage1_zone2_imprint_tiers_and_scare_tension(self):
        tiers_out = []
        for cp in (0, 1, 3, 6, 12):
            st = self._fresh_state(scene_active=True, cast=('沈知韫',))
            st['panels']['沈知韫']['内射'] = cp
            st['panels']['沈知韫']['体力'] = 80
            brief = sc.compile_state_qualitative_brief(st, '')
            self.assertNotIn('既往内射记录', brief)
            self.assertNotIn('后台体感刻度', brief)
            tiers_out.append(brief)
        self.assertEqual(len(set(tiers_out)), 5, '承精五阶(0/1/3/6/12)须逐阶可辨识分化')
        self.assertIn('深渊种印烙进骨血', tiers_out[-1])

        # observed 必须保留前缀句 + 三女主差异张力
        st_obs = self._fresh_state(scene_active=False, cast=('苏婉青',))
        st_obs['physiology'] = {'苏婉青': {'pregnancy_stage': 'observed'}}
        b_obs = sc.compile_state_qualitative_brief(st_obs, '')
        self.assertIn('只知道周期有变化，尚未确认原因，不推断结果', b_obs)
        self.assertIn('婚戒', b_obs)

        # confirmed 三女主差异化高张力早孕隐秘危机
        conf_briefs = {}
        for h in ss.HEROINES:
            stc = self._fresh_state(scene_active=False, cast=(h,))
            stc['physiology'] = {h: {'pregnancy_stage': 'confirmed'}}
            bc = sc.compile_state_qualitative_brief(stc, '')
            self.assertIn('早孕隐秘危机', bc)
            conf_briefs[h] = bc
        self.assertIn('血缘底线', conf_briefs['沈知韫'])
        self.assertIn('婚戒', conf_briefs['苏婉青'])
        self.assertIn('禁忌共毁', conf_briefs['徐念薇'])

        # 大嫂高段体液锁 + 徐承邺同场半公开张力
        st_su = self._fresh_state(scene_active=False, privacy='open_public', loc='徐家主宅', cast=('苏婉青', '徐承邺'))
        st_su['buffs']['actors']['苏婉青'] = [
            {'id': 'FL1', 'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'turns': 22}
        ]
        b_su = sc.compile_state_qualitative_brief(st_su, '')
        self.assertIn('强端大嫂体面周旋', b_su)

    # 7. _compute_orgasm_mult 承精阶梯(保 P03=1.50) + 排卵无护赌局 + 洗浴空虚 + relation_options + scale_wager
    def test_07_orgasm_mult_fertile_risk_wash_craving_options_wager(self):
        m0 = ic._compute_orgasm_mult(50, 20, creampie_count=0)[0]
        m3 = ic._compute_orgasm_mult(50, 20, creampie_count=3)[0]
        m6 = ic._compute_orgasm_mult(50, 20, creampie_count=6)[0]
        m12 = ic._compute_orgasm_mult(50, 20, creampie_count=12)[0]
        self.assertLess(m0, m3)
        self.assertLess(m3, m6)
        self.assertLess(m6, m12)
        # 默认顶棚严格保持 1.50（保住 新档机制验收 P03）
        self.assertEqual(
            ic._compute_orgasm_mult(
                100, 100, host_charm=100, host_desire=90,
                body_dev={'沈知韫': {'core': 100}}, char_name='沈知韫', body_acts=['core'], creampie_count=20,
            )[0],
            1.50,
        )

        # 排卵高欲期无护中出回报
        st = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st['intimate']['control']['沈知韫'] = 0
        st['intimate']['acute_shame']['沈知韫'] = 0
        notes = []
        ic.advance_intimate_state(
            st, {'shame_events': {'沈知韫': [ic._event_tag('SHAME_07')]}, 'ds_events': {}, 'host_events': []},
            category='C', active_cast=['沈知韫'],
            physiology_map={'沈知韫': {'phase': '危险期', 'hormone_phase': '排卵高欲期'}},
            prose_text='徐志北直接内射进沈知韫深处。',
            calc_notes_out=notes,
        )
        self.assertEqual(st['intimate']['control']['沈知韫'], 3)
        self.assertGreaterEqual(st['intimate']['acute_shame']['沈知韫'], 12)
        self.assertTrue(any('排卵期无护中出' in str(n) for n in notes), notes)

        # 高阶承精(cp>=6)洗浴冲淡体液锁后空虚暗涌 (+3, 仅 desire<65)
        st_w = self._fresh_state(scene_active=False, cast=('沈知韫',))
        st_w['panels']['沈知韫'].update(内射=7, 欲望=40)
        st_w['buffs']['actors']['沈知韫'] = [
            {'id': 'FL2', 'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'turns': 18}
        ]
        ic.advance_intimate_state(
            st_w, {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            category='A', active_cast=['沈知韫'],
            prose_text='沈知韫走进浴室洗了个热水澡，把自己彻底冲洗干净。',
        )
        self.assertEqual(st_w['panels']['沈知韫']['欲望'], 43)

        # relation_options: 险孕善后 + 排卵深推
        prof = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=40, cur_des=60, cur_dep=30, cur_passive=3, cur_sta=80, privacy='locked_private')
        opts = ic.relation_options(
            '沈知韫', prof, affection=70, shame=40, depravity=30, passive=3, energy=80,
            privacy='locked_private', room=['沈知韫'], mind={}, mechanics=st['mechanics'],
            intimate=st['intimate'], location='市中心顶层公寓',
            pregnancy_stage='observed', hormone_phase='排卵高欲期', has_remedy_item=True,
        )
        opt_ids = {o['id'] for o in opts['options']}
        self.assertIn('scare_check', opt_ids)
        self.assertIn('scare_remedy_hint', opt_ids)
        self.assertIn('fertile_risk_push', opt_ids)

        # scale_wager: 高阶承精 + 排卵高欲期加成
        st_base = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st_base['panels']['沈知韫'].update(好感=60, 羞耻=60, 堕落=20, 欲望=50, 内射=0)
        st_base['physiology'] = {'沈知韫': {'hormone_phase': '卵泡清醒期'}}
        st_boost = copy.deepcopy(st_base)
        st_boost['panels']['沈知韫']['内射'] = 8
        st_boost['physiology'] = {'沈知韫': {'hormone_phase': '排卵高欲期'}}
        p_base = sw.build_wager_preview(st_base, action='继续深入逼近', daily_tactic='bold')
        p_boost = sw.build_wager_preview(st_boost, action='继续深入逼近', daily_tactic='bold')
        self.assertGreater(p_boost['effective_score'], p_base['effective_score'])

    # 8. build_gate_hint 纯中文零数字体液锁/首射 + dynamic note
    def test_08_gate_hint_fluid_lock_and_first_creampie(self):
        st = self._fresh_state(cast=('苏婉青',))
        st['panels']['苏婉青']['内射'] = 2
        st['buffs']['actors']['苏婉青'] = [
            {'id': 'FL3', 'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology', 'turns': 20}
        ]
        gh = sc.build_gate_hint(st, ['苏婉青'])['苏婉青']
        self.assertEqual(gh['体液锁'], '满胀')
        self.assertEqual(gh['首射'], '已破')
        for v in gh.values():
            self.assertFalse(any(ch.isdigit() for ch in str(v)), f'gate_hint 含数字: {v}')

    # 9. voice_director creampie_cues（scare / fluid_public、体力<=35 静默、静态前缀 +0）
    def test_09_voice_director_creampie_cues_and_zero_static(self):
        panels = {'沈知韫': {'体力': 80}, '苏婉青': {'体力': 70}, '徐念薇': {'体力': 30}}
        buffs = {'actors': {'苏婉青': [{'effect_id': 'fluid_lock', 'domain': 'physiology', 'turns': 20}]}}
        phys = {
            '沈知韫': {'pregnancy_stage': 'observed'},
            '苏婉青': {'pregnancy_stage': 'none'},
            '徐念薇': {'pregnancy_stage': 'confirmed'},
        }
        tiers = vd.build_heroine_creampie_voice_tiers(panels, buffs, phys, ['沈知韫', '苏婉青', '徐念薇'], privacy='open_public')
        self.assertEqual(tiers['沈知韫']['tier'], 'scare')
        self.assertEqual(tiers['苏婉青']['tier'], 'fluid_public')
        self.assertNotIn('徐念薇', tiers, '体力 <= 35 必须静默')

        msgs = [dict(kind='dialogue', speaker='苏婉青', text='没事，只是茶有点烫。')]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, creampie_tiers=tiers))
        sys0, usr0 = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free')
        sys1, usr1 = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free', creampie_tiers=tiers)
        self.assertEqual(sys0, sys1, 'voice_director 静态 system_prompt 必须 +0 字节')
        self.assertIn('creampie_cues', usr1)

    # 10. 静态前缀红线校验 + 6 条新世界变故完整性
    def test_10_static_headroom_and_new_world_beats(self):
        st = ss.default_state()
        z0 = sc.build_zone0_global(ROOT)
        st_z1 = ss.default_state()
        st_z1['cast'] = ['沈知韫', '苏婉青', '徐念薇']
        st_z1['location'] = '徐家主宅'
        z1 = sc.build_zone1_scene(ROOT, st_z1, '', mode='dual_stream_v2')
        spec = sc.build_settlement_spec(
            ROOT, st, {}, '喝茶', {}, None, '', {}, {'memory_round': 1}, '', {}, {}, '',
        )
        self.assertLess(len(z0), 8500)
        self.assertLess(len(z1), 6400)
        self.assertLessEqual(len(spec['system_prompt']), 10464, f"Stage 2 静态字数超标: {len(spec['system_prompt'])}")

        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        by_id = {b['id']: b for b in cat['beats']}
        self.assertEqual(len(cat['beats']), 192)
        self.assertEqual(len(by_id), 192)
        new_ids = (
            'BEAT-T3-EROTIC-SHEN-FERTILE-DESK',
            'BEAT-T3-EROTIC-SHEN-CALENDAR-MARK',
            'BEAT-T3-EROTIC-SU-FLUID-TEA-MASK',
            'BEAT-T3-EROTIC-SU-CORRIDOR-COUNT',
            'BEAT-T3-EROTIC-WEI-WASH-CRAVING',
            'BEAT-T3-EROTIC-WEI-SCHEDULE-PAUSE',
        )
        for bid in new_ids:
            self.assertIn(bid, by_id)
            self.assertEqual(by_id[bid]['category'], 'erotic_accident')


if __name__ == '__main__':
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""「高潮与生理湿透」全量改造（P0 + P1 + P2）专项回归测试。"""
import copy
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store as ss
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


class OrgasmWetnessOverhaulTests(unittest.TestCase):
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
            st['presence'][h]['location'] = loc
        return st

    # ---------- P0-1: action_facts peak / release_fact / non-penile core / wet_cloth ----------
    def test_01_peak_positive_and_p07_negative_matrix(self):
        positives = [
            ('沈知韫忍不住迎来了剧烈的高潮痉挛。', ['沈知韫'], '沈知韫'),
            ('沈知韫不受控制地彻底泄了。', ['沈知韫'], '沈知韫'),
            ('沈知韫被快感彻底淹没高潮痉挛。', ['沈知韫'], '沈知韫'),
            ('你狠狠顶撞沈知韫花心令她潮吹了。', ['沈知韫'], '沈知韫'),
            ('沈知韫腰肢骤绷失控喷水泄出爱液。', ['沈知韫'], '沈知韫'),
            ('苏婉青哭喊着不要却还是失控高潮了。', ['苏婉青'], '苏婉青'),
            ('徐念薇情不自禁迎向高潮，浑身剧颤。', ['徐念薇'], '徐念薇'),
        ]
        for msg, cast, who in positives:
            rows = [r for r in ic._prose_facts(msg, cast) if r['kind'] == 'peak' and r['occurred']]
            self.assertTrue(any(r['heroine'] == who for r in rows), f'真实高潮句误杀: {msg} -> {rows}')

        # 严守 新档机制验收 P07 全部 8 句负向防线 + 额外否定/假设
        negatives = [
            '徐念薇没高潮。',
            '徐念薇还没迎来高潮。',
            '徐念薇几乎攀上高潮。',
            '徐念薇说“我攀上高潮了”。',
            '徐念薇看见沈知韫攀上高潮。',
            '徐念薇绝顶聪明。',
            '徐念薇快要高潮了。',
            '徐念薇说停。徐念薇攀上高潮。',
            '沈知韫差点高潮了。',
            '苏婉青假装高潮了。',
            '徐念薇仿佛高潮了一般。',
        ]
        for msg in negatives:
            rows = [r for r in ic._prose_facts(msg, ['徐念薇', '沈知韫', '苏婉青']) if r['kind'] == 'peak' and r['occurred']]
            self.assertFalse(rows, f'负向高潮句误判: {msg} -> {rows}')

    def test_02_release_fact_external_and_non_penile_core_isolation(self):
        # 修饰词不再误杀内射
        for msg in (
            '我再也不能忍耐直接内射在沈知韫深处。',
            '我仿佛失控般射进沈知韫深处。',
        ):
            facts = ic._prose_facts(msg, ['沈知韫'])
            rels = [r for r in facts if ic.release_fact(r)]
            self.assertTrue(rels, f'真实内射被误杀: {msg} -> {facts}')
            self.assertTrue(any(ic.internal_release(r) for r in rels), msg)

        # 外射腿根/小腹：识别 release_fact，但不触发 internal_release（不计内射怀孕）
        for msg in (
            '我射在了沈知韫白皙腿根。',
            '你把滚烫精液外射在苏婉青的小腹上。',
        ):
            cast = ['沈知韫'] if '沈知韫' in msg else ['苏婉青']
            facts = ic._prose_facts(msg, cast)
            rels = [r for r in facts if ic.release_fact(r)]
            self.assertTrue(rels, f'外射未识别 release_fact: {msg} -> {facts}')
            self.assertFalse(any(ic.internal_release(r) for r in rels), f'外射误判内射: {msg}')

        # 真实否定未射拦截
        for msg in ('我忍住没射进沈知韫体内。', '我差点内射在沈知韫深处。'):
            facts = ic._prose_facts(msg, ['沈知韫'])
            self.assertFalse([r for r in facts if ic.release_fact(r)], f'未射句误判: {msg}')

        # 非阴茎刺激（指交/舌舔/玩具）：male_stim['core'] == False，同时保留女主 core 开发与 rank=3
        for msg in (
            '我两根手指探入沈知韫小穴抽送。',
            '我用按摩棒插入沈知韫小穴。',
            '我将跳蛋塞进沈知韫小穴。',
            '我用舌尖顶入沈知韫花心。',
        ):
            facts = ic._prose_facts(msg, ['沈知韫'])
            mstim = ic.detect_male_direct_stim(msg, facts=facts)
            self.assertFalse(mstim['core'], f'非阴茎刺激误判 male_stim.core=True: {msg}')
            acts = ic.infer_body_acts_from_prose(msg, {}, facts=facts)
            self.assertIn('core', acts.get('沈知韫', []), f'非阴茎刺激丢失女主 core 开发: {msg}')
            self.assertTrue(any(r['kind'] == 'touch' and r.get('rank', 0) >= 3 for r in facts), msg)

        # wet_cloth 放行自查「看着」，且不误判他人看见
        f_look = ic._prose_facts('沈知韫低头看着腿间裙摆已经被爱液洇湿。', ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'wet_cloth' and r['visible'] for r in f_look), f_look)

    # ---------- P0-2: slow_beat / climax_held_targets persistence / scale_wager revival ----------
    def test_03_slow_beat_and_edge_hold_persistence_and_ruined_climax(self):
        # 官方前端悬停折磨 & relation_options 维持并微调 必须命中 slow_beat，否定句不命中
        self.assertTrue(ic.slow_beat('故意将刺激精准推到临界边缘却骤然放慢半拍，吊着她的呼吸不肯轻易给个痛快'))
        self.assertTrue(ic.slow_beat('稳住当下贴合的节奏，顺着她的呼吸细微试探'))
        self.assertTrue(ic.slow_beat('保持此刻'))
        self.assertFalse(ic.slow_beat('不再维持此刻'))
        self.assertFalse(ic.slow_beat('不再悬停，直接加速推进'))

        # save_store normalize_state 持久化与退出清理
        st = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st['intimate']['climax_held_targets'] = ['沈知韫', '路人', '沈知韫']
        st['intimate']['synced_afterglow'] = {'沈知韫': 2, '苏婉青': 5}
        norm = ss.normalize_state(st)
        self.assertEqual(norm['intimate']['climax_held_targets'], ['沈知韫'])
        self.assertEqual(norm['intimate']['synced_afterglow']['沈知韫'], 2)
        self.assertEqual(norm['intimate']['synced_afterglow']['苏婉青'], 2)
        st_off = copy.deepcopy(norm)
        st_off['intimate']['scene_active'] = False
        self.assertEqual(ss.normalize_state(st_off)['intimate']['climax_held_targets'], [])

        # Turn 1: 悬停锁 99% -> 落盘 climax_held_targets -> scale_wager 复活 high_stakes_play
        st1 = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st1['panels']['沈知韫']['高潮'] = 99
        st1['panels']['沈知韫']['欲望'] = 85
        st1['intimate']['wetness']['沈知韫'] = 50
        meta1 = ic.advance_intimate_state(
            st1,
            {'ds_events': {'沈知韫': [ic._event_tag('DS_16')]}},
            active_cast=['沈知韫'],
            category='C',
            prose_text='我进入沈知韫体内却骤然放慢半拍，吊着她的呼吸。',
            player_input='故意将刺激精准推到临界边缘却骤然放慢半拍，吊着她的呼吸不肯轻易给个痛快',
            climax_held_targets=['沈知韫'],
        )
        self.assertEqual(st1['intimate']['climax_held_targets'], ['沈知韫'])
        self.assertEqual(meta1['climax_held_targets'], ['沈知韫'])
        self.assertEqual(meta1['climax_heroines'], [])
        wtrig = sw.detect_wager_triggers(st1, action='俯身压近沈知韫')
        self.assertTrue(wtrig['triggered'])
        self.assertEqual(wtrig['primary'], 'high_stakes_play')

        # Turn 2: 放行绝顶 -> 触发「寸止溃堤」（湿润+15、沈知韫主导天平+3+2=+5、瞬羞+10）并清空 climax_held_targets
        ctrl_before = st1['intimate']['control']['沈知韫']
        wet_before = st1['intimate']['wetness']['沈知韫']
        ac_before = st1['intimate']['acute_shame']['沈知韫']
        meta2 = ic.advance_intimate_state(
            st1,
            {'ds_events': {'沈知韫': [ic._event_tag('DS_17')]}},
            active_cast=['沈知韫'],
            category='C',
            prose_text='我不再放慢，顶撞沈知韫深处令她彻底高潮痉挛。',
            player_input='顺势推向绝顶',
        )
        self.assertEqual(st1['intimate']['climax_held_targets'], [])
        self.assertIn('沈知韫', meta2['climax_heroines'])
        self.assertIn('沈知韫', meta2['ruined_climax_heroines'])
        self.assertGreaterEqual(st1['intimate']['control']['沈知韫'] - ctrl_before, 5)
        self.assertGreaterEqual(st1['intimate']['wetness']['沈知韫'], min(100, wet_before + 37))
        self.assertGreaterEqual(st1['intimate']['acute_shame']['沈知韫'] - ac_before, 30)

    # ---------- P0-3: wetness high-desire / DS_18 no-drain & idle P02/P04 exact preservation ----------
    def test_04_wetness_no_drain_on_arousal_or_self_relief_and_idle_preserved(self):
        # 高欲感官刺激 DS_01 / SHAME_19 / DS_18 不再反扣 -15
        for ev_name, ev_dict in (
            ('DS_01', {'ds_events': {'苏婉青': [ic._event_tag('DS_01')]}}),
            ('SHAME_19', {'shame_events': {'苏婉青': [ic._event_tag('SHAME_19')]}}),
            ('DS_18', {'ds_events': {'苏婉青': [ic._event_tag('DS_18')]}}),
        ):
            st = self._fresh_state(scene_active=False, cast=('苏婉青',))
            st['panels']['苏婉青']['欲望'] = 85
            st['intimate']['wetness']['苏婉青'] = 40
            ic.advance_intimate_state(st, ev_dict, active_cast=['苏婉青'], category='A', prose_text='苏婉青耳尖发烫，呼吸轻颤。')
            self.assertGreater(st['intimate']['wetness']['苏婉青'], 40, f'{ev_name} 仍导致湿润倒扣')

        # 空事件日常维持原有 -15 衰减（保住 P02 / P04 契约）
        st_idle = self._fresh_state(scene_active=False, cast=('徐念薇',))
        st_idle['panels']['徐念薇']['欲望'] = 60
        st_idle['intimate']['wetness']['徐念薇'] = 40
        ic.advance_intimate_state(st_idle, {}, active_cast=['徐念薇'], category='A', prose_text='我询问徐念薇画框的尺寸。')
        self.assertEqual(st_idle['intimate']['wetness']['徐念薇'], 25)

    # ---------- P1: _compute_orgasm_mult wetness + cap preservation + fingerprints + body_dev + public high-wet shame ----------
    def test_05_orgasm_mult_wetness_fingerprints_and_cap_contracts(self):
        # 严守 新档机制验收 P03 默认 1.50 顶棚不变
        m_p03, _ = ic._compute_orgasm_mult(
            100, 100, host_charm=100, host_desire=100, edging_streak=5,
            session_orgasms=3, acute_shame=90, creampie_count=8, raw_org_add=30,
        )
        self.assertEqual(m_p03, 1.50)

        # 湿润增效：60 -> +0.06, 85 -> +0.12
        m0, d0 = ic._compute_orgasm_mult(50, 20, wetness=0)
        m60, d60 = ic._compute_orgasm_mult(50, 20, wetness=60)
        m85, d85 = ic._compute_orgasm_mult(50, 20, wetness=85)
        self.assertEqual(d0['wetness_bonus'], 0.0)
        self.assertAlmostEqual(d60['wetness_bonus'], 0.06)
        self.assertAlmostEqual(d85['wetness_bonus'], 0.12)
        self.assertGreater(m85, m60)
        self.assertGreater(m60, m0)

        # 寸止溃堤放行局部穿透顶棚至 1.58（breakthrough 仍独占 1.65）
        m_er, d_er = ic._compute_orgasm_mult(
            100, 100, host_charm=100, host_desire=100, edging_streak=5,
            session_orgasms=3, acute_shame=90, creampie_count=8, raw_org_add=30,
            wetness=85, edge_release=True,
        )
        self.assertEqual(m_er, 1.58)
        self.assertEqual(d_er['mult_cap'], 1.58)
        m_bt, _ = ic._compute_orgasm_mult(
            100, 100, host_charm=100, host_desire=100, edging_streak=5,
            session_orgasms=3, acute_shame=90, creampie_count=8, raw_org_add=30,
            wetness=85, edge_release=True, breakthrough=True,
        )
        self.assertEqual(m_bt, 1.65)

        # 徐念薇 wetness=0 严格保住 0.04；wetness=75 叠加 wet_sig_bonus=0.04 (合 0.08) 且允许 1.58 穿透
        _, dx0 = ic._compute_orgasm_mult(50, 20, char_name='徐念薇', body_acts=['hand'], wetness=0)
        _, dx75 = ic._compute_orgasm_mult(50, 20, char_name='徐念薇', body_acts=['hand'], wetness=75)
        self.assertAlmostEqual(dx0['sig_orgasm_bonus'], 0.04)
        self.assertAlmostEqual(dx0['wet_sig_bonus'], 0.0)
        self.assertAlmostEqual(dx75['wet_sig_bonus'], 0.04)
        self.assertEqual(dx75['mult_cap'], 1.58)

        # 苏婉青 high_wet_core_bonus = 0.05
        _, dsu = ic._compute_orgasm_mult(50, 20, char_name='苏婉青', body_acts=['core'], wetness=80)
        self.assertAlmostEqual(dsu['high_wet_core_bonus'], 0.05)

        # 高湿 core 开发 x1.15 & 半公开高湿瞬羞反差 & 湿热珍藏描述
        st_dev = self._fresh_state(scene_active=True, privacy='semi_open', cast=('苏婉青',))
        st_dev['intimate']['wetness']['苏婉青'] = 85
        st_dev['intimate']['acute_shame']['苏婉青'] = 10
        meta_ks = ic.advance_intimate_state(
            st_dev,
            {'shame_events': {'苏婉青': [ic._event_tag('SHAME_03')]}},
            scene_state={'privacy': 'semi_open', 'keepsake_adds': [{'owner': '苏婉青', 'name': '蕾丝底裤', 'method': 'taken_intimate'}]},
            active_cast=['苏婉青'],
            category='C',
            prose_text='我两根手指探入苏婉青小穴抽送。',
        )
        self.assertGreater(st_dev['intimate']['body_dev']['苏婉青']['core'], 8)
        self.assertTrue(meta_ks['keepsakes_added'])
        self.assertIn('湿热未干', meta_ks['keepsakes_added'][0]['desc'])

        # 非亲密半公开高湿亦激起瞬时羞潮反差
        st_pub = self._fresh_state(scene_active=False, privacy='semi_open', cast=('沈知韫',))
        st_pub['intimate']['wetness']['沈知韫'] = 95
        st_pub['intimate']['acute_shame']['沈知韫'] = 5
        ic.advance_intimate_state(st_pub, {}, active_cast=['沈知韫'], category='A', prose_text='沈知韫端坐桌前翻看文件。')
        self.assertGreaterEqual(st_pub['intimate']['acute_shame']['沈知韫'], 15)

    # ---------- P1: Stage 1 Zone 2 differentiation + fluid_lock zero math leak + synced_afterglow + relation_options ----------
    def test_06_zone2_differentiation_fluid_lock_clean_and_options(self):
        # 1. fluid_lock 不再向主模型泄露「重启拍倍率输入下限>=78」
        st = self._fresh_state(scene_active=True, privacy='semi_open', cast=('苏婉青',))
        st['panels']['苏婉青'].update(欲望=60, 堕落=35, 羞耻=45, 高潮=0)
        st['buffs']['actors']['苏婉青'] = [{
            'name': '持续_体液锁定', 'effect_id': 'fluid_lock', 'domain': 'physiology',
            'turns': 20, 'effect': '重启拍倍率输入下限>=78',
        }]
        brief_fl = sc.compile_state_qualitative_brief(st, text='贴近苏婉青', root=ROOT)
        self.assertNotIn('倍率输入下限', brief_fl)
        self.assertNotIn('>=78', brief_fl)
        self.assertIn('滚烫满胀余液', brief_fl)

        # 2. 高潮四段分化 + 99% 寸止三女主差异 + 双人同频窗口 + 三阶连潮 + 三阶湿透
        outs_org = set()
        for org_v, held in ((0, False), (50, False), (75, False), (85, False), (99, True)):
            s = self._fresh_state(scene_active=True, cast=('沈知韫',))
            s['panels']['沈知韫'].update(欲望=60, 堕落=35, 羞耻=45, 高潮=org_v)
            if held:
                s['intimate']['climax_held_targets'] = ['沈知韫']
            outs_org.add(sc.compile_state_qualitative_brief(s, text='抚摸沈知韫', root=ROOT))
        self.assertEqual(len(outs_org), 5, '高潮 0/50/75/85/99(悬停) 必须全部可分辨')

        # 连潮 1 / 2 / 3 阶必须全部可分辨
        outs_chain = set()
        for cnt in (1, 2, 3):
            s = self._fresh_state(scene_active=True, cast=('徐念薇',))
            s['intimate']['session_orgasms']['徐念薇'] = cnt
            outs_chain.add(sc.compile_state_qualitative_brief(s, text='抱紧徐念薇', root=ROOT))
        self.assertEqual(len(outs_chain), 3, '连潮 1/2/3 必须全部可分辨')

        # 湿透 0 / 35 / 60 / 90 四档可分辨
        outs_wet = set()
        for wv in (0, 35, 60, 90):
            s = self._fresh_state(scene_active=True, cast=('苏婉青',))
            s['intimate']['wetness']['苏婉青'] = wv
            outs_wet.add(sc.compile_state_qualitative_brief(s, text='吻住苏婉青', root=ROOT))
        self.assertEqual(len(outs_wet), 4, '湿润 0/35/60/90 必须全部可分辨')

        # 双人同频窗口 + relation_options 新增项
        s_sync = self._fresh_state(scene_active=True, cast=('沈知韫',))
        s_sync['panels']['沈知韫'].update(高潮=82, 体力=80)
        s_sync['intimate']['host_phys']['climax'] = 80
        s_sync['intimate']['climax_held_targets'] = ['沈知韫']
        b_sync = sc.compile_state_qualitative_brief(s_sync, text='贴近沈知韫', root=ROOT)
        self.assertIn('双人同频窗口', b_sync)
        self.assertIn('寸止临界崩溃', b_sync)

        tp = ic.compute_tension_profile('沈知韫', cur_aff=60, cur_shame=40, cur_des=70, cur_dep=40, cur_passive=2, cur_sta=80, privacy='locked_private')
        ro = ic.relation_options(
            '沈知韫', tp, affection=60, shame=40, depravity=40, passive=2, energy=80,
            privacy='locked_private', room=['沈知韫'], mind=s_sync['npc_mind']['沈知韫'],
            mechanics=s_sync['mechanics'], intimate=s_sync['intimate'], orgasm=82,
        )
        opt_ids = {o['id'] for o in ro['options']}
        self.assertIn('edge_release_push', opt_ids)
        self.assertIn('sync_climax_push', opt_ids)

    # ---------- P1: synced_afterglow 2 turns & care bonus ----------
    def test_07_synced_afterglow_mounts_and_boosts_aftercare(self):
        st = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st['panels']['沈知韫'].update(好感=50, 体力=70, 欲望=85, 高潮=80)
        st['npc_mind']['沈知韫']['resentment'] = 20
        st['intimate']['host_phys'].update(desire=90, climax=85, vigor=80)
        ctrl0 = st['intimate']['control']['沈知韫']
        meta = ic.advance_intimate_state(
            st,
            {'ds_events': {'沈知韫': [ic._event_tag('DS_17')]}},
            active_cast=['沈知韫'],
            category='C',
            prose_text='我进入沈知韫的体内并射出。沈知韫攀上高潮。',
        )
        self.assertTrue(meta['synced_climax'])
        self.assertEqual(st['intimate']['synced_afterglow']['沈知韫'], 2)
        self.assertGreaterEqual(st['intimate']['control']['沈知韫'] - ctrl0, 2)

        # 下一拍接受余温照料：原 1+1(沈) +1(同频余韵) = +3 好感，芥蒂 -15
        aff_before = st['panels']['沈知韫']['好感']
        res_before = st['npc_mind']['沈知韫']['resentment']
        meta_care = ic.advance_intimate_state(
            st, {}, active_cast=['沈知韫'], category='A',
            prose_text='我递给沈知韫一条温热毛毯。沈知韫接过毛毯轻靠在我肩头。',
        )
        self.assertTrue(meta_care['aftercare_triggered'])
        self.assertEqual(st['panels']['沈知韫']['好感'] - aff_before, 3)
        self.assertEqual(res_before - st['npc_mind']['沈知韫']['resentment'], 15)
        self.assertEqual(st['intimate']['synced_afterglow']['沈知韫'], 1)

    # ---------- P2: voice_director orgasm_cues + zero static bloat ----------
    def test_08_voice_director_orgasm_tiers_and_zero_static_bloat(self):
        panels = {
            '沈知韫': {'体力': 80, '高潮': 99},
            '苏婉青': {'体力': 30, '高潮': 95},  # 体力<=35 必须静默
            '徐念薇': {'体力': 70, '高潮': 10},
        }
        intl = {
            'scene_active': True,
            'climax_held_targets': ['沈知韫'],
            'session_orgasms': {'沈知韫': 1, '苏婉青': 2, '徐念薇': 2},
            'afterglow_window': {'沈知韫': {'turns': 0}, '苏婉青': {'turns': 0}, '徐念薇': {'turns': 2}},
            'synced_afterglow': {'沈知韫': 0, '苏婉青': 0, '徐念薇': 2},
        }
        tiers = vd.build_heroine_orgasm_voice_tiers(panels, intl, ['沈知韫', '苏婉青', '徐念薇'], intimate_active=True)
        self.assertEqual(tiers['沈知韫']['tier'], 'edge')
        self.assertNotIn('苏婉青', tiers)
        self.assertEqual(tiers['徐念薇']['tier'], 'multi_orgasm')

        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你故意的。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, orgasm_tiers=tiers))
        sys_no, user_no = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free')
        sys_with, user_with = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free', orgasm_tiers=tiers)
        self.assertEqual(sys_no, sys_with, 'voice_director 静态 system_prompt 不得增加任何字节')
        self.assertIn('orgasm_cues', json.loads(user_with))

    # ---------- Static prompt headroom redline check ----------
    def test_09_static_prompt_headroom_zero_bloat(self):
        st = self._fresh_state(scene_active=True, cast=('沈知韫', '苏婉青', '徐念薇'))
        spec = sc.build_settlement_spec(
            ROOT, st, {}, '测试行动', {}, None, '', {}, {'memory_round': 1}, '', {}, {}, '',
        )
        s2_len = len(spec['system_prompt'])
        self.assertLessEqual(s2_len, 10464, f'Stage 2 静态字数 {s2_len} 超过 10464 护栏')
        self.assertLess(s2_len, 10600)
        z0 = sc.build_zone0_global(ROOT)
        self.assertLess(len(z0), 8500)
        wb = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        new_beat_ids = {
            'BEAT-T3-EROTIC-SHEN-FLUIDLOCK-MEETING',
            'BEAT-T3-EROTIC-SHEN-HIGHWET-HALLSTEP',
            'BEAT-T3-EROTIC-SU-FLUIDLOCK-TEACUP',
            'BEAT-T3-EROTIC-SU-HIGHWET-CORRIDOR',
            'BEAT-T3-EROTIC-WEI-HIGHWET-EASEL',
            'BEAT-T3-EROTIC-WEI-AFTERGLOW-PORCH',
        }
        found_ids = {b.get('id') for b in wb['beats'] if b.get('id') in new_beat_ids}
        self.assertEqual(found_ids, new_beat_ids)

    def test_10_edge_hold_downgrade_before_admit_and_full_round_persistence(self):
        """端到端核查 story_progression.resolution() 中 _edge_hold_re 前置于 _admit_tags，不再误删 DS_17。"""
        import shutil
        import round_runtime as rr
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for py_f in ('injection_core.py', 'save_store.py'):
                shutil.copy2(ROOT / py_f, root / py_f)
            shutil.copytree(ROOT / 'txt文件', root / 'txt文件')
            st, mem_st, rec = ss.load_bundle(root)
            st['location'] = '市中心顶层公寓'
            st['cast'] = ['沈知韫']
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['scene_active'] = True
            st['intimate']['present_actors'] = ['沈知韫']
            st['intimate']['session_participants'] = ['沈知韫']
            st['panels']['沈知韫'].update(欲望=80, 高潮=85, 体力=90, 堕落=40, 羞耻=40)
            st['presence']['徐志北']['location'] = '市中心顶层公寓'
            st['presence']['沈知韫']['location'] = '市中心顶层公寓'
            ss.save_bundle(root, st, mem_st, rec)
            files = {rel: (root / rel).read_bytes() for rel in rr.FILES if (root / rel).is_file()}
            for extra in ('data.json', ss.SAVE_STATE_PATH, ss.MEMORY_LAYERS_PATH, ss.RECENT_PLAYBACK_PATH):
                fp = root / extra
                if fp.is_file():
                    files[extra] = fp.read_bytes()
            ev_txt = '我进入沈知韫体内推进到临界边缘却骤然放慢半拍，吊着她的呼吸让她悬在崩溃线未泄。'
            body = {
                'input': '故意将刺激精准推到临界边缘却骤然放慢半拍，吊着她的呼吸不肯轻易给个痛快',
                'messages': [{'kind': 'narration', 'speaker': '', 'text': ev_txt}],
                'present': ['徐志北', '沈知韫'],
                'cast': ['徐志北', '沈知韫'],
                'selection': {'option_id': 'custom', 'text': '悬停折磨'},
                'audit': {'reservation': {'status': 'held', 'quote': {'kind': 'action', 'before': 100, 'reserved': 10, 'total': 10}}},
                'cost_policy': {'category_policy': 'free', 'required_category': ''},
                'resolution': {
                    'category': 'C',
                    'basis': '亲密悬停折磨并保持临界边缘',
                    'clock': {'day': 1, 'time': '21:10', 'basis': '约十分钟亲密悬停推进'},
                    'events': [{
                        'group': 'ds_events',
                        'target': '沈知韫',
                        'tags': [ic._event_tag('DS_17')],
                        'evidence': ev_txt,
                    }],
                    'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': ''},
                    'conditions': {
                        'intensity': 'C', 'effective_progress': True, 'scene': '市中心顶层公寓',
                        'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
                    },
                    'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                    'task': None,
                    'items': [],
                    'scene_state': {'privacy': 'locked_private', 'intimate_active': True, 'present_actors': ['沈知韫']},
                },
            }
            parsed = sp.resolution(root, files, body)
            self.assertIn('沈知韫', parsed['climax_held_targets'])
            self.assertIn(ic._event_tag('DS_16'), parsed['events']['ds_events'].get('沈知韫', []))
            self.assertNotIn(ic._event_tag('DS_17'), parsed['events']['ds_events'].get('沈知韫', []))


if __name__ == '__main__':
    unittest.main(verbosity=2)

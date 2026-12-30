#!/usr/bin/env python3
"""「高潮与生理湿润」台前戏、声演、连拍影子预览与前端感官平权专项测试。"""
import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import round_runtime as rr
import save_store as ss
import scene_cluster as scluster
import story_compiler as sc
import voice_director as vd


class OrgasmWetnessFrontstageTests(unittest.TestCase):
    def _fresh_state(self, *, scene_active=True, privacy='locked_private', loc='徐家主宅', cast=('沈知韫',)):
        st = ss.default_state()
        st['location'] = loc
        st['cast'] = list(cast)
        intl = st['intimate']
        intl['scene_active'] = scene_active
        intl['room_confirmed'] = True
        intl['privacy'] = privacy
        intl['present_actors'] = ['徐志北', *cast]
        intl['session_participants'] = list(cast) if scene_active else []
        st['presence']['徐志北']['location'] = loc
        for h in cast:
            st['presence'][h]['location'] = loc
        return st

    # ---------- 1. 干涩核心阻力（不影响前戏与旧倍率契约） ----------
    def test_01_dry_core_resistance_and_legacy_contract_preserved(self):
        m_dry_core, d_dry_core = ic._compute_orgasm_mult(60, 30, char_name='沈知韫', body_acts=['core'], wetness=5)
        m_moist_core, d_moist_core = ic._compute_orgasm_mult(60, 30, char_name='沈知韫', body_acts=['core'], wetness=30)
        self.assertAlmostEqual(d_dry_core['dry_core_penalty'], -0.12)
        self.assertEqual(d_dry_core['wetness_bonus'], 0.0)
        self.assertEqual(d_moist_core['dry_core_penalty'], 0.0)
        self.assertLess(m_dry_core, m_moist_core)

        # 非 core 前戏（hand / chest / foot）不受干涩核心阻力惩罚
        _, d_hand = ic._compute_orgasm_mult(60, 30, char_name='徐念薇', body_acts=['hand'], wetness=5)
        self.assertEqual(d_hand['dry_core_penalty'], 0.0)

        # 未传 body_acts 时严格保持旧契约（P03 / test_05）
        m_legacy, d_legacy = ic._compute_orgasm_mult(50, 20, wetness=0)
        self.assertEqual(d_legacy['dry_core_penalty'], 0.0)
        self.assertEqual(d_legacy['wetness_bonus'], 0.0)
        self.assertGreater(m_legacy, 0.45)

    # ---------- 2. S3 干涩微距镜头守卫 ----------
    def test_02_s3_dry_micro_lens_guard_and_wet_s3_preserved(self):
        for h in ss.HEROINES:
            st_dry = self._fresh_state(scene_active=True, cast=(h,))
            st_dry['intimate']['wetness'][h] = 5
            st_dry['intimate']['attire'][h]['state'] = 'half_undressed'
            st_dry['panels'][h].update(好感=60, 羞耻=75, 堕落=15, 欲望=35, 高潮=5, 体力=90)
            for turn_i in range(1, 5):
                lens = sc._build_intimate_lens_cue(
                    ROOT, st_dry, [h], '（掰开双腿，直接手指探进她小穴深处）', None, [],
                    heroines_here=[h], scene_turns=turn_i, intimate_active=True,
                )
                self.assertIn(f'【亲密微距镜头·{h}·器官直触与进入磨合】', lens)
                # 若命中原湿热/核心池，必被切换为干涩守卫（绝不出现“泥泞湿热 / 透明淫水 / 咕啾直淌”）
                self.assertNotIn('透明淫水', lens)
                self.assertNotIn('泥泞湿热', lens)
                self.assertNotIn('咕啾直淌', lens)

        # wet=60 时正常湿热 S3 微距镜头照常放行
        st_wet = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st_wet['intimate']['wetness']['沈知韫'] = 60
        st_wet['intimate']['attire']['沈知韫']['state'] = 'nude'
        st_wet['panels']['沈知韫'].update(好感=75, 羞耻=45, 堕落=35, 欲望=70, 高潮=40, 体力=80)
        lens_wet = sc._build_intimate_lens_cue(
            ROOT, st_wet, ['沈知韫'], '（扶着龟头抵开穴口慢慢顶进去）', None, [],
            heroines_here=['沈知韫'], scene_turns=1, intimate_active=True,
        )
        self.assertIn('器官直触与进入磨合', lens_wet)
        self.assertNotIn('干涩紧致', lens_wet)

    # ---------- 3. 前中后期三女主差分、高湿四象限、累计刻印、双向控场、Delta 与三人场防截断 ----------
    def test_03_early_mid_late_differentiation_quadrants_imprints_and_3hero_pinning(self):
        # 3.1 干涩(5) / 初润(35) / 泛水(60) / 泛滥(90) 四档且三女主各自可区分
        for wv in (5, 35, 60, 90):
            per_h = set()
            for h in ss.HEROINES:
                st = self._fresh_state(scene_active=True, cast=(h,))
                st['panels'][h].update(好感=60, 羞耻=55, 堕落=25, 欲望=55, 高潮=10, 体力=80)
                st['intimate']['wetness'][h] = wv
                b = sc.compile_state_qualitative_brief(st, text=f'（抚摸{h}）', root=ROOT)
                line = next(ln for ln in b.splitlines() if f'{h}当下心理与边界' in ln)
                per_h.add(line)
            self.assertEqual(len(per_h), 3, f'wet={wv} 应三女主有差异')

        # 3.2 wet>=80 × 四象限关系风味分叉（Q2 屈辱 / Q3 禁欲 / Q4 共犯）
        q_outs = []
        for aff, dep, shame in ((30, 35, 45), (75, 10, 75), (85, 60, 25)):
            st = self._fresh_state(scene_active=True, cast=('沈知韫',))
            st['panels']['沈知韫'].update(好感=aff, 堕落=dep, 羞耻=shame, 欲望=70, 高潮=45, 体力=80)
            st['intimate']['wetness']['沈知韫'] = 88
            q_outs.append(sc.compile_state_qualitative_brief(st, text='（贴近沈知韫）', root=ROOT))
        self.assertIn('屈辱', q_outs[0])
        self.assertIn('伦理高墙激烈对撞', q_outs[1])
        self.assertIn('深渊共犯默契', q_outs[2])

        # 3.3 前期高潮 20-39 告别沉默，连潮 1/2/3 三女主有差异
        st_o25 = self._fresh_state(scene_active=True, cast=('徐念薇',))
        st_o25['panels']['徐念薇'].update(欲望=45, 高潮=25, 体力=85)
        b_o25 = sc.compile_state_qualitative_brief(st_o25, text='（轻揉徐念薇）', root=ROOT)
        self.assertIn('酥麻', b_o25)

        chain2_lines = set()
        for h in ss.HEROINES:
            st = self._fresh_state(scene_active=True, cast=(h,))
            st['intimate']['session_orgasms'][h] = 2
            b = sc.compile_state_qualitative_brief(st, text=f'（抱紧{h}）', root=ROOT)
            chain2_lines.add(next(ln for ln in b.splitlines() if f'{h}当下心理与边界' in ln))
        self.assertEqual(len(chain2_lines), 3)

        # 3.4 total_orgasms (5/12/25) 躯体刻印 + 双向控场 + Delta 跃迁特写
        st_imp = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st_imp['panels']['沈知韫'].update(好感=85, 堕落=75, 羞耻=25, 欲望=90, 高潮=85, 体力=60, 内射=6, 被动=4)
        st_imp['intimate']['wetness']['沈知韫'] = 88
        st_imp['intimate']['total_orgasms']['沈知韫'] = 26
        st_imp['intimate']['host_phys'].update(climax=88, desire=90, edging_streak=3, refractory=0)
        st_imp['last_settlement'] = {
            'changes': [
                {'target': '沈知韫', 'attribute': '湿润', 'before': 72, 'after': 88, 'delta': 16},
                {'target': '沈知韫', 'attribute': '高潮', 'before': 68, 'after': 85, 'delta': 17},
            ],
        }
        b_imp = sc.compile_state_qualitative_brief(st_imp, text='（深顶沈知韫）', root=ROOT)
        self.assertIn('【易潮体质刻印】', b_imp)
        self.assertIn('双向官能对冲', b_imp)
        self.assertIn('刚彻底决堤泛滥', b_imp)
        self.assertIn('刚被推过临界线', b_imp)
        self.assertIn('【本拍生理焦点】', b_imp)

        # 3.5 三人同室截断时，高潮临界与高湿锚点绝不被挤掉
        st_3h = self._fresh_state(scene_active=True, cast=('沈知韫', '苏婉青', '徐念薇'))
        for h in ss.HEROINES:
            st_3h['panels'][h].update(好感=85, 堕落=75, 羞耻=25, 欲望=90, 高潮=88, 体力=55, 内射=6, 被动=4)
            st_3h['intimate']['wetness'][h] = 90
            st_3h['intimate']['session_orgasms'][h] = 2
            st_3h['intimate']['acute_shame'][h] = 55
        b_3h = sc.compile_state_qualitative_brief(st_3h, text='（搂紧沈知韫深顶）', root=ROOT)
        shen_3h = next(ln for ln in b_3h.splitlines() if '沈知韫当下心理与边界' in ln)
        self.assertIn('【本拍生理焦点】', shen_3h)
        self.assertIn('逼近高潮顶点', shen_3h)
        self.assertIn('淫水泛滥', shen_3h)

    # ---------- 4. 首次绝顶余震（兼容旧档不误触发） ----------
    def test_04_first_climax_aftershock_and_old_save_no_retroactive_fire(self):
        with tempfile.TemporaryDirectory(prefix='tmp_first_clx-') as td:
            root = Path(td)
            for fn in ('injection_core.py', 'save_store.py'):
                shutil.copy2(ROOT / fn, root / fn)
            shutil.copytree(ROOT / 'txt文件', root / 'txt文件')
            old_base = ic.BASE_DIR
            old_mem = ic.MEMORY_FILE
            try:
                ic.BASE_DIR = str(root)
                ic.MEMORY_FILE = str(root / rr.FILES[0])
                st, ly, _ = ss.load_bundle(root)
                st['location'] = '市中心顶层公寓'
                st['cast'] = ['沈知韫', '苏婉青']
                st['presence']['徐志北']['location'] = '市中心顶层公寓'
                st['presence']['沈知韫']['location'] = '市中心顶层公寓'
                st['presence']['苏婉青']['location'] = '市中心顶层公寓'
                st['intimate']['scene_active'] = True
                st['intimate']['privacy'] = 'locked_private'
                st['intimate']['present_actors'] = ['徐志北', '沈知韫', '苏婉青']
                st['panels']['沈知韫'].update(欲望=85, 高潮=85, 体力=90, 堕落=25, 羞耻=55)
                st['panels']['苏婉青'].update(欲望=85, 高潮=85, 体力=90, 堕落=25, 羞耻=55)
                # 模拟旧档：苏婉青已有累计高潮 5 次但 first_triggers 尚无 '首次绝顶'
                st['intimate']['total_orgasms']['沈知韫'] = 0
                st['intimate']['total_orgasms']['苏婉青'] = 5
                ss.save_bundle(root, st, ly)
                ic.apply_story_events(
                    {'ds_events': {'沈知韫': [ic._event_tag('DS_17')], '苏婉青': [ic._event_tag('DS_17')]}},
                    '', 1,
                    active_cast=['沈知韫', '苏婉青'],
                    privacy='locked_private',
                    action_category='C',
                )
                st_after, _, _ = ss.load_bundle(root)
                self.assertIn('首次绝顶', st_after['mechanics']['first_triggers']['沈知韫'])
                self.assertIn('首次绝顶', st_after['mechanics']['just_first_triggered'].get('沈知韫', []))
                self.assertNotIn('首次绝顶', st_after['mechanics']['first_triggers'].get('苏婉青', []))
                self.assertNotIn('首次绝顶', st_after['mechanics']['just_first_triggered'].get('苏婉青', []))
                st_after['location'] = '市中心顶层公寓'
                st_after['cast'] = ['沈知韫', '苏婉青']
                brief_fc = sc.compile_state_qualitative_brief(st_after, text='（抱住沈知韫）', root=ROOT)
                self.assertIn('【生涯首次绝顶余震】', brief_fc)
            finally:
                ic.BASE_DIR = old_base
                ic.MEMORY_FILE = old_mem

    # ---------- 5. 湿润专属关系提案 ----------
    def test_05_wetness_relation_options_dry_high_and_public(self):
        tp = ic.compute_tension_profile('沈知韫', cur_aff=70, cur_shame=45, cur_des=65, cur_dep=35, cur_passive=2, cur_sta=85, privacy='locked_private')
        # 5.1 干涩 (<25) 私密亲密 -> foreplay_moisten
        st_dry = self._fresh_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        st_dry['intimate']['wetness']['沈知韫'] = 10
        ro_dry = ic.relation_options(
            '沈知韫', tp, affection=70, shame=45, depravity=35, passive=2, energy=85,
            privacy='locked_private', room=['徐志北', '沈知韫'], mind=st_dry['npc_mind']['沈知韫'],
            mechanics=st_dry['mechanics'], intimate=st_dry['intimate'], desire=65, orgasm=15,
        )
        self.assertIn('foreplay_moisten', {o['id'] for o in ro_dry['options']})

        # 5.2 泛滥 (>=80) 私密亲密 -> wet_sound_tease
        st_wet = self._fresh_state(scene_active=True, privacy='locked_private', cast=('苏婉青',))
        st_wet['intimate']['wetness']['苏婉青'] = 88
        ro_wet = ic.relation_options(
            '苏婉青', tp, affection=70, shame=45, depravity=35, passive=2, energy=85,
            privacy='locked_private', room=['徐志北', '苏婉青'], mind=st_wet['npc_mind']['苏婉青'],
            mechanics=st_wet['mechanics'], intimate=st_wet['intimate'], desire=75, orgasm=55,
        )
        self.assertIn('wet_sound_tease', {o['id'] for o in ro_wet['options']})

        # 5.3 半公开非亲密高湿 (>=75) -> public_wet_probe；高墙期则严禁开放
        st_pub = self._fresh_state(scene_active=False, privacy='semi_open', cast=('徐念薇',))
        st_pub['intimate']['wetness']['徐念薇'] = 82
        ro_pub = ic.relation_options(
            '徐念薇', tp, affection=70, shame=50, depravity=30, passive=2, energy=85,
            privacy='semi_open', room=['徐志北', '徐念薇'], mind=st_pub['npc_mind']['徐念薇'],
            mechanics=st_pub['mechanics'], intimate=st_pub['intimate'], desire=55, orgasm=0,
        )
        self.assertIn('public_wet_probe', {o['id'] for o in ro_pub['options']})

        ro_wall = ic.relation_options(
            '徐念薇', tp, affection=40, shame=95, depravity=0, passive=0, energy=85,
            privacy='semi_open', room=['徐志北', '徐念薇'], mind=st_pub['npc_mind']['徐念薇'],
            mechanics=st_pub['mechanics'], intimate=st_pub['intimate'], desire=20, orgasm=0,
        )
        self.assertNotIn('public_wet_probe', {o['id'] for o in ro_wall['options']})

    # ---------- 6. Scene Cluster 影子生理推演、撤回回弹、对白防误判与 Zone 1 不变性 ----------
    def test_06_cluster_shadow_physiology_lifecycle_and_zone1_invariance(self):
        base_st = self._fresh_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        base_st['panels']['沈知韫'].update(好感=75, 羞耻=45, 堕落=40, 欲望=70, 高潮=30, 体力=85)
        base_st['intimate']['wetness']['沈知韫'] = 20
        base_snap = copy.deepcopy(base_st)
        z1_flags_before = sc.compute_zone1_persona_flags(base_st)

        # Beat 1: 核心进入推进；Beat 2: 99% 悬停；Beat 3: 仅对白假称“我高潮了”不误判真实绝顶
        cl = scluster.empty_cluster(save_epoch='ep-test', base_revision='rev-1', location='徐家主宅', cast=['沈知韫'])
        cl['beats'] = [
            {
                'id': 'cbeat-1',
                'input': '深入顶弄沈知韫',
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '你掰开沈知韫双腿，将肉棒缓缓顶进她温热小穴深处持续抽插。'},
                ],
            },
            {
                'id': 'cbeat-2',
                'input': '故意放慢半拍吊着沈知韫悬停在临界边缘不许泄',
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '你扣紧沈知韫腰身抵入花心却在临界点骤然放慢半拍，吊着她的呼吸悬停未泄。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别这样……我高潮了……'},
                ],
            },
        ]
        sh12 = scluster.compute_shadow_physiology(base_st, cl)
        self.assertIsNotNone(sh12)
        self.assertTrue(sh12['estimated'])
        self.assertGreater(sh12['wetness']['沈知韫'], 20)
        self.assertGreater(sh12['orgasm']['沈知韫'], 30)
        self.assertGreater(sh12['host_climax'], 0)
        self.assertEqual(sh12['session_orgasms']['沈知韫'], 0, '对白中说高潮不得被误判为真实绝顶')
        self.assertEqual(base_st, base_snap, 'compute_shadow_physiology 严禁污染原 save_state')

        # Beat 3: 真正高潮痉挛 -> session_orgasms = 1, orgasm 归 0, afterglow_turns = 2
        cl['beats'].append({
            'id': 'cbeat-3',
            'input': '不再悬停，加速深顶',
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '你沉腰重重顶撞沈知韫花心，沈知韫忍不住迎来了剧烈的高潮痉挛。'},
            ],
        })
        sh3 = scluster.compute_shadow_physiology(base_st, cl)
        self.assertEqual(sh3['session_orgasms']['沈知韫'], 1)
        self.assertEqual(sh3['orgasm']['沈知韫'], 0)
        self.assertEqual(sh3['afterglow_turns']['沈知韫'], 2)

        # apply_shadow_physiology_to_state 兼容 dict 与 list[str] 两种 panels
        view_st = {
            **copy.deepcopy(base_st),
            'panels': [
                '[沈知韫] 好感 75 | 堕落 40 | 欲望 70 | 羞耻 45 | 体力 85 | 高潮 30% | 内射 0次 | 怀孕 False | 被动 Lv.2',
            ],
        }
        overlaid = scluster.apply_shadow_physiology_to_state(view_st, sh12)
        self.assertIn(f"高潮 {sh12['orgasm']['沈知韫']}%", overlaid['panels'][0])
        self.assertEqual(overlaid['intimate']['wetness']['沈知韫'], sh12['wetness']['沈知韫'])
        self.assertEqual(view_st['intimate']['wetness']['沈知韫'], 20, '原视图不得被原地修改')

        # Zone 1 标志在原态下保持不变
        self.assertEqual(sc.compute_zone1_persona_flags(base_st), z1_flags_before)

        # cluster_summary 附带 shadow_physiology；pop 末拍后立即可回退到 Beat 1-2 状态
        with tempfile.TemporaryDirectory(prefix='tmp_sh_cl-') as td:
            scluster.save_cluster(td, cl)
            summ_full = scluster.cluster_summary(scluster.load_cluster(td, save_epoch='ep-test'), base_state=base_st)
            self.assertEqual(summ_full['shadow_physiology']['session_orgasms']['沈知韫'], 1)
            cl_popped, _ = scluster.pop_last_beat(td, 'ep-test')
            summ_pop = scluster.cluster_summary(cl_popped, base_state=base_st)
            self.assertEqual(summ_pop['shadow_physiology']['session_orgasms']['沈知韫'], 0)

    # ---------- 7. Voice Director 湿润新轨、16-35 软瘫连潮/同频气声与零静态膨胀 ----------
    def test_07_voice_director_wetness_languor_multi_and_zero_static_bloat(self):
        # 7.1 wetness_tiers: 半公开 >=75 -> wet_covert，私密亲密 >=80 -> wet_intimate，sta<=35 静默，零数字
        panels_w = {'沈知韫': {'体力': 80}, '苏婉青': {'体力': 75}, '徐念薇': {'体力': 30}}
        intl_w = {'scene_active': False, 'privacy': 'semi_open', 'wetness': {'沈知韫': 82, '苏婉青': 85, '徐念薇': 95}}
        wt_cov = vd.build_heroine_wetness_voice_tiers(panels_w, intl_w, list(ss.HEROINES), privacy='semi_open', intimate_active=False)
        self.assertEqual(wt_cov['沈知韫']['tier'], 'wet_covert')
        self.assertEqual(wt_cov['苏婉青']['tier'], 'wet_covert')
        self.assertNotIn('徐念薇', wt_cov)
        self.assertNotEqual(wt_cov['沈知韫']['cue'], wt_cov['苏婉青']['cue'])
        for v in wt_cov.values():
            self.assertFalse(any(ch.isdigit() for ch in v['cue']))

        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '把文件放在桌上。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, wetness_tiers=wt_cov))
        sys_no, _ = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free')
        sys_wet, usr_wet = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free', wetness_tiers=wt_cov)
        self.assertEqual(sys_no, sys_wet, 'wetness_tiers 不得增加静态 system_prompt 字节')
        self.assertIn('wetness_cues', json.loads(usr_wet))

        # 7.2 stamina_tiers (16-35): 连潮过载软瘫气声 & 同频绝顶脱力余韵 & sta<=15 静默
        panels_s = {'沈知韫': {'体力': 24}, '苏婉青': {'体力': 28}, '徐念薇': {'体力': 15}}
        intl_s = {
            'scene_active': True,
            'session_orgasms': {'沈知韫': 2, '苏婉青': 1, '徐念薇': 3},
            'afterglow_window': {'沈知韫': {'turns': 1}, '苏婉青': {'turns': 2}, '徐念薇': {'turns': 2}},
            'synced_afterglow': {'沈知韫': 0, '苏婉青': 2, '徐念薇': 0},
        }
        st_tiers = vd.build_heroine_stamina_voice_tiers(panels_s, intl_s, list(ss.HEROINES), intimate_active=True)
        self.assertEqual(st_tiers['沈知韫']['tier'], 'languor_breath')
        self.assertIn('连潮过载软瘫气声', st_tiers['沈知韫']['cue'])
        self.assertEqual(st_tiers['苏婉青']['tier'], 'languor_breath')
        self.assertIn('同频绝顶脱力余韵', st_tiers['苏婉青']['cue'])
        self.assertNotIn('徐念薇', st_tiers)
        for v in st_tiers.values():
            self.assertFalse(any(ch.isdigit() for ch in v['cue']))

        # 7.3 orgasm_tiers (sta>35) multi_orgasm 三女主差分
        o_cues = set()
        for h in ss.HEROINES:
            ot = vd.build_heroine_orgasm_voice_tiers(
                {h: {'体力': 70, '高潮': 20}},
                {'scene_active': True, 'session_orgasms': {h: 2}},
                [h],
                intimate_active=True,
            )
            self.assertEqual(ot[h]['tier'], 'multi_orgasm')
            o_cues.add(ot[h]['cue'])
        self.assertEqual(len(o_cues), 3)

    # ---------- 8. 前端湿润平权、连拍活表、减负分组与 CSS 闭合校验 ----------
    def test_08_frontend_wetness_parity_shadow_and_css_balance(self):
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        css_txt = (ROOT / 'story_client.css').read_text(encoding='utf-8')

        # 8.1 Node 校验 rewardIconFor / changeDisplayPriority 对 '湿润' 生效
        idx_start = js_txt.index('  function rewardIconFor(')
        idx_end = js_txt.index('  function appendChangePillContent(')
        snippet = js_txt[idx_start:idx_end]
        probe = (
            snippet
            + "\nconst rWet = rewardIconFor('湿润');"
            + "\nconst pWet = changeDisplayPriority({ target: '沈知韫', attribute: '湿润' });"
            + "\nconst pOrg = changeDisplayPriority({ target: '沈知韫', attribute: '高潮' });"
            + "\nconsole.log(JSON.stringify({ rWet, pWet, pOrg }));"
        )
        res = subprocess.run(['node', '-e', probe], capture_output=True, text=True, check=True)
        out = json.loads(res.stdout.strip())
        self.assertEqual(out['rWet']['icon'], 'droplet')
        self.assertEqual(out['rWet']['cls'], 'is-heart')
        self.assertEqual(out['pWet'], 6)
        self.assertEqual(out['pWet'], out['pOrg'])

        # 8.2 关键前端契约字符串核查
        for needle in (
            'function getShadowPhysiology()',
            "wet: [12, 42, 16]",
            "ch.attribute === '湿润' || ch.attribute === '高潮'",
            "showOrgasmSlot ? '高潮'",
            "addGroup('躯体火候'",
            "addGroup('禁忌环境'",
            "addGroup('道具催化'",
            "先润前戏",
            "水声破防",
            "深渊易泄刻印",
            "泛滥湿透",
        ):
            self.assertIn(needle, js_txt, f'前端缺少契约片段: {needle}')

        # 8.3 CSS 花括号平衡 & 动画降级守卫
        self.assertEqual(css_txt.count('{'), css_txt.count('}'), 'story_client.css 花括号不平衡')
        for css_needle in (
            '.ic-tactic-warn',
            '.ic-tactic-btn.is-wet-guide',
            '.ic-vital-pill.is-shadow-live',
            '.ic-vitals-group-lbl',
            '[data-stage-motion="off"] .ic-vital-pill.is-shadow-live',
        ):
            self.assertIn(css_needle, css_txt, f'CSS 缺少样式规则: {css_needle}')

    # ---------- 9. 真实 StoryService + material_delivery_v2 端到端：影子只进 Stage1/1.5、Zone1 零抖动、Stage2 守权威原档 ----------
    def test_09_real_material_delivery_v2_shadow_and_wetness_voice(self):
        from flask import Flask
        import story_service as sv
        import 存档清理器 as cleaner

        def _run_delivery(*, with_cluster_beats: bool, stop_this_turn: bool = False):
            with tempfile.TemporaryDirectory(prefix='tmp_mat_v2_sh-') as td:
                root = Path(td)
                for fn in (
                    'injection_core.py', 'round_runtime.py', 'save_store.py', 'story_compiler.py',
                    'relationship_query.py', 'interaction_runtime.py', 'story_progression.py',
                    'story_service.py', 'scene_cluster.py', 'voice_director.py', '存档清理器.py',
                ):
                    if (ROOT / fn).is_file():
                        shutil.copy2(ROOT / fn, root / fn)
                shutil.copytree(ROOT / 'txt文件', root / 'txt文件')
                cache_dir = root / 'txt文件/.story-reading'
                if cache_dir.exists():
                    shutil.rmtree(cache_dir)
                for rel, txt in cleaner._initial_templates().items():
                    p = root / rel
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(txt, encoding='utf-8')

                app = Flask(__name__)
                svc = sv.register_story_routes(app, root)
                st, ly, _ = ss.load_bundle(root, svc.store._files())
                st['presence']['徐志北']['location'] = '市中心顶层公寓'
                st['presence']['苏婉青']['location'] = '市中心顶层公寓'
                st['presence']['沈知韫']['location'] = '徐家主宅'
                st['presence']['徐念薇']['location'] = '工作室'
                st['intimate']['scene_active'] = True
                st['intimate']['room_confirmed'] = True
                st['intimate']['privacy'] = 'locked_private'
                st['intimate']['present_actors'] = ['徐志北', '苏婉青']
                st['intimate']['session_participants'] = ['苏婉青']
                st['intimate']['wetness']['苏婉青'] = 10
                st['panels']['苏婉青'].update(好感=75, 羞耻=45, 堕落=40, 欲望=75, 高潮=25, 体力=85)
                ss.save_bundle(root, st, ly)
                (root / 'data.json').write_text(json.dumps({
                    'round': 0,
                    'sceneTitle': '市中心顶层公寓',
                    'storyNodes': [],
                    'presence': st['presence'],
                    'state_version': 0,
                }, ensure_ascii=False), encoding='utf-8')

                client = app.test_client()
                tok = client.get('/api/story/bridge-info').get_json()['token']
                live = client.get('/api/story/live').get_json()
                epoch = live['save_epoch']

                sh_live = {}
                sel = {'segment_id': '', 'option_id': 'BEGIN'}
                act_txt = '继续当前剧情'
                if with_cluster_beats:
                    last_b = None
                    for b_idx in (1, 2, 3):
                        _, last_b = scluster.append_beat(
                            root,
                            save_epoch=epoch,
                            base_revision=live['revision'],
                            location='市中心顶层公寓',
                            cast=['苏婉青'],
                            last_committed_sequence=0,
                            request_id=f'req-beat-{b_idx}',
                            player_input='深入抽插苏婉青',
                            selection={'option_id': 'C', 'text': '深入'},
                            provisional_cost=3,
                            provisional_vigor=4,
                            foreground_text='[N] 你掰开苏婉青双腿，肉棒缓缓顶进她湿热小穴深处持续抽插。',
                            messages=[{'kind': 'narration', 'speaker': '', 'text': '你掰开苏婉青双腿，肉棒缓缓顶进她湿热小穴深处持续抽插。'}],
                            decision={'prompt': '下一步？', 'options': [
                                {'id': 'A', 'text': '停下来，到此为止'},
                                {'id': 'C', 'text': '继续深顶'},
                            ]},
                        )
                        scluster.update_beat_playback(root, epoch, last_b['id'], 1, True, allow_catchup=True)
                    live_cl = client.get('/api/story/live').get_json()
                    sh_live = (live_cl.get('cluster') or {}).get('shadow_physiology') or {}
                    if stop_this_turn:
                        sel = {'segment_id': last_b['id'], 'option_id': 'A'}
                        act_txt = '停下来，到此为止'
                    else:
                        sel = {'segment_id': last_b['id'], 'option_id': 'C'}
                        act_txt = '继续深顶'

                created = client.post('/api/story/tasks', headers={'X-Story-Client': '1'}, json={
                    'request_id': 'req-shadow-mat-' + ('cl' if with_cluster_beats else 'base'),
                    'base_revision': live['revision'],
                    'save_epoch': epoch,
                    'entry_mode': 'live_interaction',
                    'action': act_txt,
                    'selection': sel,
                }).get_json()
                self.assertEqual((created.get('task') or {}).get('status'), 'queued', created)
                claimed = client.post('/api/story/worker/claim', headers={'X-Story-Bridge': tok}, json={
                    'model': {'key': '["CHAT","p","m"]', 'function_type': 'CHAT', 'provider_id': 'p',
                              'provider_name': 'Prov', 'model_id': 'm', 'pricing_configured': True},
                }).get_json()['task']
                mat = client.post(
                    f"/api/story/worker/{claimed['request_id']}/material",
                    headers={'X-Story-Bridge': tok},
                    json={
                        'lease': claimed['lease'],
                        'chat_id': 'chat-shadow-1',
                        'participant_id': 'card-shadow-1',
                        'delivery_version': 2,
                        'protocol_mode': 'dual_stream_v2',
                        'synced_zone0_sha256': '',
                        'synced_zone1_sha256': '',
                        'last_committed_sequence': 0,
                        'is_fresh_session': True,
                    },
                ).get_json()
                st_disk, _, _ = ss.load_bundle(root)
                disk_wet = int((st_disk.get('intimate') or {}).get('wetness', {}).get('苏婉青', -1))
                return mat, sh_live, disk_wet

        # 1) 无连拍基线交付
        mat_base, _, disk_wet_base = _run_delivery(with_cluster_beats=False)
        self.assertEqual((mat_base.get('voice_context') or {}).get('wetness_tiers'), {})
        self.assertIn('尚处干涩', mat_base.get('input_text', ''))
        self.assertEqual(disk_wet_base, 10)

        # 2) 3 拍亲密高湿连拍（不封箱）下交付：Zone1 零抖动、Stage1/1.5 读影子、Stage2 与磁盘守原档
        mat_cl, sh_live, disk_wet_cl = _run_delivery(with_cluster_beats=True)
        self.assertTrue(sh_live.get('estimated'))
        self.assertGreaterEqual(int((sh_live.get('wetness') or {}).get('苏婉青', 0)), 80)
        self.assertEqual(mat_cl['zone1_sha256'], mat_base['zone1_sha256'])
        self.assertNotIn('尚处干涩', mat_cl.get('input_text', ''))
        self.assertIn('淫水泛滥', mat_cl.get('input_text', ''))
        wt_live = (mat_cl.get('voice_context') or {}).get('wetness_tiers') or {}
        self.assertEqual((wt_live.get('苏婉青') or {}).get('tier'), 'wet_intimate')
        s2_gh = ((mat_cl.get('settlement_spec') or {}).get('user_context') or {}).get('gate_hint') or {}
        self.assertEqual((s2_gh.get('苏婉青') or {}).get('湿润段'), '干爽')
        self.assertEqual(disk_wet_cl, 10)

        # 3) 3 拍高湿亲密连拍后本拍显式叫停：不得被影子翻回 intimate_active=True
        mat_stop, _, _ = _run_delivery(with_cluster_beats=True, stop_this_turn=True)
        self.assertFalse((mat_stop.get('voice_context') or {}).get('intimate_active'))
        self.assertEqual((mat_stop.get('voice_context') or {}).get('wetness_tiers'), {})

    # ---------- 10. 独立排查回归：干涩核心阻力贯穿 apply_story_events 与影子推演（先判拍前 wet < 25） ----------
    def test_10_e2e_dry_core_penalty_in_apply_events_and_shadow(self):
        with tempfile.TemporaryDirectory(prefix='tmp_dry_e2e-') as td:
            root = Path(td)
            for fn in ('injection_core.py', 'save_store.py'):
                shutil.copy2(ROOT / fn, root / fn)
            shutil.copytree(ROOT / 'txt文件', root / 'txt文件')
            old_base, old_mem = ic.BASE_DIR, ic.MEMORY_FILE
            try:
                ic.BASE_DIR = str(root)
                ic.MEMORY_FILE = str(root / rr.FILES[0])
                st, ly, _ = ss.load_bundle(root)
                st['location'] = '市中心顶层公寓'
                st['cast'] = ['苏婉青']
                st['presence']['徐志北']['location'] = '市中心顶层公寓'
                st['presence']['苏婉青']['location'] = '市中心顶层公寓'
                st['intimate']['scene_active'] = True
                st['intimate']['privacy'] = 'locked_private'
                st['intimate']['present_actors'] = ['徐志北', '苏婉青']
                st['intimate']['wetness']['苏婉青'] = 10
                st['panels']['苏婉青'].update(好感=75, 羞耻=45, 堕落=40, 欲望=60, 高潮=10, 体力=90)
                ss.save_bundle(root, st, ly)
                res_dry = ic.apply_story_events(
                    {'ds_events': {'苏婉青': [ic._event_tag('DS_15')]}},
                    '', 1,
                    active_cast=['苏婉青'],
                    privacy='locked_private',
                    action_category='C',
                    body_acts={'苏婉青': ['core']},
                )
                notes_dry = res_dry.get('calc_notes') or []
                self.assertTrue(
                    any('尚处干涩未润(10%)强推核心' in str(n.get('text') or '') for n in notes_dry),
                    f'拍前 wet=10 强推核心应触发干涩阻滞 warn 注记，实得: {notes_dry}',
                )
            finally:
                ic.BASE_DIR, ic.MEMORY_FILE = old_base, old_mem

        # 影子推演同样基于拍前 pre_wet 判干涩阻力
        st_sh_dry = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st_sh_dry['panels']['沈知韫'].update(欲望=50, 堕落=20, 高潮=10, 体力=90)
        st_sh_dry['intimate']['wetness']['沈知韫'] = 10
        st_sh_moist = copy.deepcopy(st_sh_dry)
        st_sh_moist['intimate']['wetness']['沈知韫'] = 30
        cl_core = scluster.empty_cluster(save_epoch='e', base_revision='r', location='徐家主宅', cast=['沈知韫'])
        cl_core['beats'] = [{
            'id': 'b1', 'input': '深入顶弄沈知韫',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '你掰开沈知韫双腿，将肉棒缓缓顶进她小穴深处抽插。'}],
        }]
        sh_dry = scluster.compute_shadow_physiology(st_sh_dry, cl_core)
        sh_moist = scluster.compute_shadow_physiology(st_sh_moist, cl_core)
        self.assertLess(sh_dry['orgasm']['沈知韫'], sh_moist['orgasm']['沈知韫'])

    # ---------- 11. 独立排查回归：独处空 cast、隔室隔离、正文假停手/假寸止/轻触、渐进剧透与停手覆盖 ----------
    def test_11_shadow_isolation_false_triggers_progressive_and_stop_override(self):
        # 11.1 独处空 cast 不得改写任何场外女主
        st_solo = self._fresh_state(scene_active=False, cast=())
        st_solo['intimate']['wetness']['沈知韫'] = 60
        st_solo['panels']['沈知韫']['高潮'] = 40
        cl_solo = scluster.empty_cluster(save_epoch='e', base_revision='r', location='徐家主宅', cast=[])
        cl_solo['beats'] = [{
            'id': 'b-solo', 'input': '独自坐在书房翻看手机',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '你独自坐在桌边，想起沈知韫方才的神色。'}],
        }]
        sh_solo = scluster.compute_shadow_physiology(st_solo, cl_solo)
        self.assertEqual(sh_solo['wetness']['沈知韫'], 60)
        self.assertEqual(sh_solo['orgasm']['沈知韫'], 40)
        self.assertFalse(sh_solo['scene_active'])

        # 11.2 同宅不同室隔离：仅沈知韫在房内，苏婉青同宅异室不得被修改
        st_room = self._fresh_state(scene_active=True, cast=('沈知韫', '苏婉青'))
        st_room['intimate']['present_actors'] = ['徐志北', '沈知韫']
        st_room['intimate']['wetness']['苏婉青'] = 55
        cl_room = scluster.empty_cluster(save_epoch='e', base_revision='r', location='徐家主宅', cast=['沈知韫', '苏婉青'])
        cl_room['beats'] = [{
            'id': 'b-room', 'input': '停手放开',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '你停下动作帮沈知韫理好裙摆。'}],
        }]
        sh_room = scluster.compute_shadow_physiology(st_room, cl_room)
        self.assertFalse(sh_room['scene_active'])
        self.assertEqual(sh_room['wetness']['苏婉青'], 55)
        # 双向 scene_active=False 同步
        overlaid_stop = scluster.apply_shadow_physiology_to_state(st_room, sh_room)
        self.assertFalse(overlaid_stop['intimate']['scene_active'])

        # 11.3 正常性爱正文“松开下唇 / 忍住没叫出声”不误停手：未写实泄锁 99% 悬停，实写高潮痉挛正常触发绝顶且同步降欲/饱足
        st_fp = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st_fp['panels']['沈知韫'].update(欲望=85, 堕落=60, 高潮=88, 体力=85)
        st_fp['intimate']['wetness']['沈知韫'] = 75
        cl_fp = scluster.empty_cluster(save_epoch='e', base_revision='r', location='徐家主宅', cast=['沈知韫'])
        cl_fp['beats'] = [{
            'id': 'b-fp', 'input': '加速深顶沈知韫',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '她松开紧咬的下唇，咬唇忍住没叫出声，你沉腰将肉棒深顶入她湿热小穴持续抽插。'}],
        }]
        sh_fp = scluster.compute_shadow_physiology(st_fp, cl_fp)
        self.assertTrue(sh_fp['scene_active'])
        self.assertEqual(sh_fp['orgasm']['沈知韫'], 99, '未写实泄正文时触顶默认悬停 99% 不越权代演绝顶')
        self.assertEqual(sh_fp['session_orgasms']['沈知韫'], 0)
        cl_fp_peak = copy.deepcopy(cl_fp)
        cl_fp_peak['beats'][0]['messages'][0]['text'] = '她松开紧咬的下唇，咬唇忍住没叫出声，你沉腰将肉棒深顶入她湿热小穴，她失控迎来剧烈的高潮痉挛。'
        sh_fp_peak = scluster.compute_shadow_physiology(st_fp, cl_fp_peak)
        self.assertTrue(sh_fp_peak['scene_active'])
        self.assertEqual(sh_fp_peak['session_orgasms']['沈知韫'], 1, '正常“忍住没叫出声”不得误锁 99% 阻断真实绝顶')
        self.assertLessEqual(sh_fp_peak['desire']['沈知韫'], 35)
        self.assertTrue(sh_fp_peak['afterglow_satiated']['沈知韫'])

        # 11.4 日常轻触不误开 scene_active=True；未揭幕末句不提前剧透
        st_mild = self._fresh_state(scene_active=False, cast=('苏婉青',))
        cl_mild = scluster.empty_cluster(save_epoch='e', base_revision='r', location='徐家主宅', cast=['苏婉青'])
        cl_mild['beats'] = [{
            'id': 'b-mild', 'input': '把茶杯递给苏婉青',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '你递过茶杯时指尖轻触到苏婉青的手背。'}],
        }]
        sh_mild = scluster.compute_shadow_physiology(st_mild, cl_mild)
        self.assertFalse(sh_mild['scene_active'])

        st_rev = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st_rev['panels']['沈知韫'].update(欲望=80, 高潮=85, 体力=85)
        cl_rev = scluster.empty_cluster(save_epoch='e', base_revision='r', location='徐家主宅', cast=['沈知韫'])
        cl_rev['beats'] = [{
            'id': 'b-rev', 'input': '继续深入',
            'playback': {'revealed': 1, 'completed': False},
            'messages': [
                {'kind': 'narration', 'speaker': '', 'text': '房内灯光微暖，呼吸声渐渐沉重。'},
                {'kind': 'narration', 'speaker': '', 'text': '你沉腰重重顶撞沈知韫花心，沈知韫迎来了剧烈的高潮痉挛。'},
            ],
        }]
        sh_rev = scluster.compute_shadow_physiology(st_rev, cl_rev)
        self.assertEqual(sh_rev['session_orgasms']['沈知韫'], 0, '未揭幕第 2 句不得提前剧透绝顶')

        # 11.5 public_wet_probe 在存在 pending 摩擦时被拦截
        tp = ic.compute_tension_profile('徐念薇', cur_aff=70, cur_shame=50, cur_des=55, cur_dep=30, privacy='semi_open')
        st_pub_p = self._fresh_state(scene_active=False, privacy='semi_open', cast=('徐念薇',))
        st_pub_p['intimate']['wetness']['徐念薇'] = 85
        st_pub_p['npc_mind']['徐念薇']['relations'] = {'pending': {'画稿': 1}, 'shared': {}}
        ro_p = ic.relation_options(
            '徐念薇', tp, affection=70, shame=50, depravity=30, passive=2, energy=85,
            privacy='semi_open', room=['徐志北', '徐念薇'], mind=st_pub_p['npc_mind']['徐念薇'],
            mechanics=st_pub_p['mechanics'], intimate=st_pub_p['intimate'], desire=55, orgasm=0,
        )
        self.assertNotIn('public_wet_probe', {o['id'] for o in ro_p['options']})

    # ---------- 12. 独立排查回归：S1-S4 干涩镜头全阶段守卫与口足镜头不误伤 ----------
    def test_12_dry_micro_lens_guard_all_stages_and_oral_non_misclassification(self):
        for h in ss.HEROINES:
            st_dry = self._fresh_state(scene_active=True, cast=(h,))
            st_dry['intimate']['wetness'][h] = 5
            st_dry['panels'][h].update(好感=65, 羞耻=65, 堕落=25, 欲望=45, 高潮=10, 体力=90)
            for stage_cfg in (
                ('neat', '贴近轻蹭'),
                ('half_undressed', '掀开衣衫看'),
                ('half_undressed', '掰开双腿手指探入小穴'),
                ('nude', '沉腰用力深顶抽插进去'),
            ):
                st_dry['intimate']['attire'][h]['state'] = stage_cfg[0]
                for ti in range(1, 7):
                    lens = sc._build_intimate_lens_cue(
                        ROOT, st_dry, [h], stage_cfg[1], None, [],
                        heroines_here=[h], scene_turns=ti, intimate_active=True,
                    )
                    for bad in ('丰沛透明淫水', '底裤裆部洇出大片深色湿痕', '湿亮窄小穴口', '捣出白沫黏腻水声', '丰沛淫水', '色差与水声'):
                        self.assertNotIn(bad, lens, f'{h} {stage_cfg} turn={ti} wet=5 出现穿帮词 {bad}: {lens}')
        # 沈知韫口/足镜头 shen_i3_foot_oral_bare 绝不被干涩核心守卫误伤
        st_oral = self._fresh_state(scene_active=True, cast=('沈知韫',))
        st_oral['intimate']['wetness']['沈知韫'] = 5
        st_oral['intimate']['attire']['沈知韫']['state'] = 'nude'
        st_oral['panels']['沈知韫'].update(好感=70, 羞耻=45, 堕落=35, 欲望=50, 高潮=15, 体力=90)
        seen_oral = False
        for ti in range(1, 10):
            lens = sc._build_intimate_lens_cue(
                ROOT, st_oral, ['沈知韫'], '掰开双腿贴近', None, [],
                heroines_here=['沈知韫'], scene_turns=ti, intimate_active=True,
            )
            if '赤足的高足弓夹着滚烫肉棒' in lens:
                seen_oral = True
                break
        self.assertTrue(seen_oral, 'shen_i3_foot_oral_bare 不应被干涩核心守卫误替换')

    # ---------- 13. 独立排查回归：声演冲突剪枝、隔墙亲密优先 wet_intimate、软瘫同频优先与重修透传 ----------
    def test_13_voice_director_conflicts_languor_priority_and_repolish(self):
        # 13.1 thin_wall 亲密进行中应出 wet_intimate，不误出“表面温软应酬”的 wet_covert
        wt_act = vd.build_heroine_wetness_voice_tiers(
            {'苏婉青': {'体力': 80}},
            {'scene_active': True, 'privacy': 'thin_wall', 'wetness': {'苏婉青': 85}},
            ['苏婉青'], privacy='thin_wall', intimate_active=True,
        )
        self.assertEqual(wt_act['苏婉青']['tier'], 'wet_intimate')

        # 13.2 resentful_cold / exposed_cornered 剪枝 wetness_cues
        msgs = [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '你出去。'}]
        _, u_res = vd.build_voice_director_prompt(
            msgs, target_indices=[0], tier='pro', tts_model='s3-pro',
            wetness_tiers=wt_act,
            hidden_tiers={'苏婉青': {'tier': 'resentful_cold', 'cue': '冷封'}},
        )
        self.assertNotIn('wetness_cues', json.loads(u_res))
        _, u_exp = vd.build_voice_director_prompt(
            msgs, target_indices=[0], tier='pro', tts_model='s3-pro',
            wetness_tiers=wt_act,
            vigilance_tiers={'苏婉青': {'tier': 'exposed_cornered', 'cue': '险露'}},
        )
        self.assertNotIn('wetness_cues', json.loads(u_exp))

        # 13.3 stamina_tiers (16-35): 同频余韵优先于连潮；非亲密余温(scene_on=False)走余温气声而非活跃乞缓
        st_sync = vd.build_heroine_stamina_voice_tiers(
            {'苏婉青': {'体力': 25}, '沈知韫': {'体力': 25}},
            {
                'scene_active': False,
                'session_orgasms': {'苏婉青': 2, '沈知韫': 2},
                'afterglow_window': {'苏婉青': {'turns': 2}, '沈知韫': {'turns': 2}},
                'synced_afterglow': {'苏婉青': 2, '沈知韫': 0},
            },
            ['苏婉青', '沈知韫'], intimate_active=False,
        )
        self.assertIn('同频绝顶脱力余韵', st_sync['苏婉青']['cue'])
        self.assertIn('绝顶脱力余温气声', st_sync['沈知韫']['cue'])

        # 13.4 story_service.repolish_voice_line 已接线 wetness_tiers 与 cluster 影子叠加
        sv_src = (ROOT / 'story_service.py').read_text(encoding='utf-8')
        self.assertIn("'wetness_tiers': vd.build_heroine_wetness_voice_tiers(", sv_src)
        self.assertIn("if source_kind == 'cluster':", sv_src)

    # ---------- 14. 独立排查回归：Node 实跑前端 checkTurnStageEffects / spawnSensoryStamps / buildIntimateConsoleAction ----------
    def test_14_frontend_node_probes_effects_stamps_and_console_action(self):
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        # 抽取 checkTurnStageEffects 与 buildIntimateConsoleAction 到隔离 Node 沙盒实测
        i_chk = js_txt.index('  let lastEffectSegmentId = ')
        i_chk_end = js_txt.index('  function canonical(', i_chk)
        chk_code = js_txt[i_chk:i_chk_end]

        i_act = js_txt.index('  const INTIMATE_ZONE_PROSE = ')
        i_act_end = js_txt.index('  function previewIntimateTacticWeight(', i_act)
        act_code = js_txt[i_act:i_act_end]

        probe = f"""
const PEOPLE = ['沈知韫', '苏婉青', '徐念薇'];
const prefs = {{ stageMotion: 'full' }};
const reducedMotion = () => false;
const isGalgameMobileActive = () => false;
const $ = () => null;
const haptic = () => {{}};
const events = [];
const hapticCue = (k) => events.push('haptic:' + k);
const toast = (m) => events.push('toast:' + m);
{chk_code}
{act_code}

// 1) 未读完(无 settlement)不烧掉 segment id，读完有 settlement 后正常触发
checkTurnStageEffects({{ id: 'seg-2', sequence: 2, settlement: null }});
const afterPartial = events.slice();
checkTurnStageEffects({{
  id: 'seg-2', sequence: 2,
  settlement: {{ changes: [
    {{ target: '沈知韫', attribute: '湿润', before: 70, after: 85, delta: 15 }},
    {{ target: '苏婉青', attribute: '湿润', before: 72, after: 88, delta: 16 }},
    {{ target: '徐志北', attribute: '警惕', before: 0, after: 10, delta: 10 }},
  ], intimate_meta: {{}} }}
}});
const afterWetBoth = events.slice();

// 2) 撤回回退到旧 sequence(1 <= 2) 不重弹旧特效
events.length = 0;
checkTurnStageEffects({{
  id: 'seg-1', sequence: 1,
  settlement: {{ changes: [{{ target: '沈知韫', attribute: '湿润', before: 60, after: 85, delta: 25 }}], intimate_meta: {{}} }}
}});
const afterUndoReplay = events.slice();

// 3) 跨角色优先级：沈湿润跨80 + 苏绝顶清算同回合 -> 绝顶优先，不被湿润 toast 吞掉
events.length = 0;
checkTurnStageEffects({{
  id: 'seg-3', sequence: 3,
  settlement: {{
    changes: [
      {{ target: '沈知韫', attribute: '湿润', before: 70, after: 85, delta: 15 }},
      {{ target: '苏婉青', attribute: '高潮', before: 90, after: 0, delta: -90 }},
    ],
    intimate_meta: {{ climax_heroines: ['苏婉青'] }}
  }}
}});
const afterCrossPrio = events.slice();

// 4) buildIntimateConsoleAction 干涩核心前戏不自相矛盾，foot 泛滥触发水声反差
const dryAct = buildIntimateConsoleAction({{
  target: '沈知韫', zoneId: 'core', zoneLabel: '深处',
  tacticObj: {{ id: 'tease', label: '轻挑慢磨', prose: '挑逗' }}, wetness: 10
}});
const wetFootAct = buildIntimateConsoleAction({{
  target: '苏婉青', zoneId: 'foot', zoneLabel: '足踝',
  tacticObj: {{ id: 'whisper_press', label: '贴耳攻心', prose: '低语' }}, wetness: 85
}});

console.log(JSON.stringify({{ afterPartial, afterWetBoth, afterUndoReplay, afterCrossPrio, dryAct, wetFootAct }}));
"""
        res = subprocess.run(['node', '-e', probe], capture_output=True, text=True, check=True)
        out = json.loads(res.stdout.strip())
        self.assertEqual(out['afterPartial'], [])
        self.assertIn('haptic:wet', out['afterWetBoth'])
        self.assertIn('toast:💧 沈知韫、苏婉青 · 泛滥湿透', out['afterWetBoth'])
        self.assertIn('haptic:alert', out['afterWetBoth'])
        self.assertEqual(out['afterUndoReplay'], [])
        self.assertTrue(any('苏婉青 · 绝顶清算' in e for e in out['afterCrossPrio']), out['afterCrossPrio'])
        self.assertNotIn('温热湿软的深处', out['dryAct'])
        self.assertIn('尚显紧致的腿心敏处', out['dryAct'])
        self.assertIn('清晰水声', out['wetFootAct'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

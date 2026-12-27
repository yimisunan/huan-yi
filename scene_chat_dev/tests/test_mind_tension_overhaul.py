#!/usr/bin/env python3
"""Phase 3 Track 2 overhaul tests: Dark-box psychology (npc_mind), short-lived tension windows,
micro_states Option A activation, resentful body betrayal (Option A), unrendered mind cues,
zero-leak ir.view(), static prefix +0 guard, voice/wager/phone/director integration."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import micro_interaction as mi
import round_runtime as rr
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _make_isolated_workspace() -> tuple[tempfile.TemporaryDirectory, Path, dict, dict, Path]:
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    (root / 'txt文件').mkdir(parents=True, exist_ok=True)
    for fname in (
        '事件注册表.json', '关系称谓库.json', '关系称谓查询.jsonl',
        '隐秘守卫注册表.json', '互动运行配置.json', '系统商城目录.json',
        '世界变故库.json', '商业情报目录.json', '女主常服衣橱池.json',
        '全局执行法典.md', '场景交流规范.md',
    ):
        src = ROOT / 'txt文件' / fname
        if src.is_file():
            shutil.copy2(src, root / 'txt文件' / fname)
    if (ROOT / 'txt文件' / '知识库').is_dir():
        shutil.copytree(ROOT / 'txt文件' / '知识库', root / 'txt文件' / '知识库')
    for pyf in ('injection_core.py', 'save_store.py', 'relationship_query.py'):
        shutil.copy2(ROOT / pyf, root / pyf)
    st = save_store.default_state()
    ly = save_store.default_memory_store()
    save_store.save_bundle(root, st, ly)
    return td, root, st, ly, root / save_store.RENDERED_MEMORY_PATH


class MindTensionOverhaulTests(unittest.TestCase):
    def test_01_default_preoccupation_zero_truncation_on_normalize(self):
        """P0: default_npc_mind() preoccupations survive normalize_state() verbatim with zero truncation."""
        st = save_store.default_state()
        raw_pre = {k: v['preoccupation'] for k, v in st['npc_mind'].items()}
        norm = save_store.normalize_state(st)
        for name in save_store.NPC_MIND_TARGETS:
            self.assertEqual(norm['npc_mind'][name]['preoccupation'], raw_pre[name])
            self.assertLessEqual(len(raw_pre[name]), 64)
            self.assertFalse(raw_pre[name].endswith(('习', '丈')))

    def test_02_ir_view_plugs_resentment_leak_and_js_consumes_desensitized_cues(self):
        """P0 & Option A-3: ir.view() omits raw npc_mind.resentment, exposes greeting_stages & desensitized mind_cues."""
        td, root, st, ly, _ = _make_isolated_workspace()
        try:
            st['mechanics']['depravity_unlocked_caps']['沈知韫'] = 60
            st['panels']['沈知韫'].update({'好感': 72, '羞耻': 60, '堕落': 50, '被动': 1, '欲望': 40})
            st['panels']['苏婉青'].update({'好感': 65, '羞耻': 78, '堕落': 5, '被动': 0, '欲望': 40})
            st['npc_mind']['沈知韫']['resentment'] = 42
            st['npc_mind']['沈知韫']['mood'] = '强压冷怒心潮暗涌'
            st['npc_mind']['沈知韫']['mood_ttl'] = 2
            st['npc_mind']['沈知韫']['impressions'] = [{'text': '私密印象原文绝不可泄前端', 'ttl': 5}]
            st['npc_mind']['苏婉青']['resentment'] = 35
            st['npc_mind']['徐念薇']['last_shift_kind'] = 'coy_fluster'
            st['micro_states']['徐念薇']['confusion_debt'] = True
            st['panels']['徐念薇']['被动'] = 1
            save_store.save_bundle(root, st, ly)

            store = rr.RoundStore(root)
            v = ir.view(store, store._files())
            self.assertNotIn('npc_mind', v)
            dumped = json.dumps(v, ensure_ascii=False)
            self.assertNotIn('私密印象原文绝不可泄前端', dumped)
            self.assertNotIn('强压冷怒心潮暗涌', dumped)
            self.assertIn('greeting_stages', v)
            self.assertEqual(v['greeting_stages']['沈知韫'], 's3')
            self.assertEqual(v['greeting_stages']['苏婉青'], 's1')  # resentment >= 30 holds s1
            mc_shen = v['mind_cues']['沈知韫']
            self.assertEqual(mc_shen['guarded_tier'], 'resentful_yield')
            self.assertTrue(mc_shen['has_mood'])
            self.assertEqual(mc_shen['insight_aura_label'], '强压芥蒂·身软心冷')
            self.assertEqual(v['mind_cues']['苏婉青']['insight_aura_label'], '')  # Lv.0 without social_insight
            self.assertTrue(v['mind_cues']['徐念薇']['dissonance'])
            self.assertEqual(v['mind_cues']['徐念薇']['insight_aura_label'], '心虚难安')

            # Node sandbox: verify real story_client.js resolveGreetingStage & deriveHeroineMindCues
            js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
            node_script = r'''
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
function extractFn(name) {
  const idx = src.indexOf('function ' + name + '(');
  if (idx < 0) throw new Error('missing ' + name);
  let i = src.indexOf('{', idx), depth = 0;
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}') { depth--; if (depth === 0) return src.slice(idx, i + 1); }
  }
  throw new Error('unclosed ' + name);
}
const snapshot = {};
function parsePanels() { return {}; }
eval(extractFn('resolveGreetingStage') + '\n' + extractFn('deriveHeroineMindCues'));
const view = JSON.parse(process.argv[2]);
const out = {
  s_shen: resolveGreetingStage('沈知韫', view),
  s_su: resolveGreetingStage('苏婉青', view),
  c_shen: deriveHeroineMindCues(view, '沈知韫'),
  c_wei: deriveHeroineMindCues(view, '徐念薇'),
};
console.log(JSON.stringify(out));
'''
            res = subprocess.run(
                ['node', '-e', node_script, str(ROOT / 'story_client.js'), json.dumps(v, ensure_ascii=False)],
                capture_output=True, text=True, check=True,
            )
            parsed = json.loads(res.stdout.strip())
            self.assertEqual(parsed['s_shen'], 's3')
            self.assertEqual(parsed['s_su'], 's1')
            self.assertEqual(parsed['c_shen']['guardedTier'], 'resentful_yield')
            self.assertEqual(parsed['c_shen']['insightAuraLabel'], '强压芥蒂·身软心冷')
            self.assertTrue(parsed['c_wei']['dissonance'])
        finally:
            td.cleanup()

    def test_03_compute_tension_profile_activates_dead_params_gradient_and_narrows_neutral(self):
        """P0/P1: has_buff, cur_passive, resentment 1..29 gradient, narrowed neutral, and resentful_body_betrayal."""
        tp_base = ic.compute_tension_profile('沈知韫', cur_aff=68, cur_shame=68, cur_des=35, cur_dep=15, privacy='locked_private')
        tp_buff = ic.compute_tension_profile('沈知韫', cur_aff=68, cur_shame=68, cur_des=35, cur_dep=15, privacy='locked_private', has_buff=True)
        self.assertEqual(tp_buff['approach'], tp_base['approach'] + 8)
        self.assertEqual(tp_buff['inhibition'], tp_base['inhibition'] - 6)

        tp_pas3 = ic.compute_tension_profile('沈知韫', cur_aff=68, cur_shame=68, cur_des=35, cur_dep=15, privacy='locked_private', cur_passive=3)
        self.assertEqual(tp_pas3['approach'], tp_base['approach'] + 5)
        self.assertEqual(tp_pas3['inhibition'], tp_base['inhibition'] - 8)

        # High wall protection: has_buff & cur_passive never bypass high-wall SIS floor
        tp_hw0 = ic.compute_tension_profile('沈知韫', cur_aff=52, cur_shame=95, cur_des=10, cur_dep=0, privacy='open_public')
        tp_hw4 = ic.compute_tension_profile('沈知韫', cur_aff=52, cur_shame=95, cur_des=10, cur_dep=0, privacy='open_public', has_buff=True, cur_passive=4)
        self.assertEqual(tp_hw4['inhibition'], tp_hw0['inhibition'])

        # Resentment 1..29 raises inhibition gently (no longer zero)
        tp_r0 = ic.compute_tension_profile('苏婉青', cur_aff=65, cur_shame=55, cur_des=30, cur_dep=15, resentment=0)
        tp_r18 = ic.compute_tension_profile('苏婉青', cur_aff=65, cur_shame=55, cur_des=30, cur_dep=15, resentment=18)
        self.assertGreater(tp_r18['inhibition'], tp_r0['inhibition'])

        # Narrowed neutral zone: mid-late private no longer falls into neutral blank
        tp_mid = ic.compute_tension_profile('沈知韫', cur_aff=68, cur_shame=48, cur_des=42, cur_dep=12, privacy='locked_private')
        self.assertEqual(tp_mid['quadrant'], 'yielding')

        # Option A-2: resentful_body_betrayal flag for 30<=res<55 and dep>=45
        tp_rb = ic.compute_tension_profile('沈知韫', cur_aff=50, cur_shame=55, cur_des=40, cur_dep=50, resentment=40, privacy='locked_private')
        self.assertEqual(tp_rb['quadrant'], 'resentful')
        self.assertTrue(tp_rb['resentful_body_betrayal'])

    def test_04_advance_npc_mind_lifecycle_micro_states_option_a_and_no_double_heal(self):
        """P0/Option A-1: mood_ttl preserves offstage, fallback mood, pending['空间'] clears overnight,
        recover_left decays overnight, micro_states derives confusion_debt/residual_tension/momentary_ease,
        and aftercare_healed prevents double resentment healing."""
        st = save_store.default_state()
        st['panels']['徐念薇']['堕落'] = 20
        st['npc_mind']['徐念薇']['mood'] = '画室心绪未平'
        st['npc_mind']['徐念薇']['mood_ttl'] = 2
        st['npc_mind']['徐念薇']['relations'] = {'pending': {'空间': 1}}
        st['npc_mind']['徐念薇']['recover_left'] = 2
        st['npc_mind']['苏婉青']['resentment'] = 24

        # 1. Offstage turn: 徐念薇 not in active_cast -> mood_ttl does NOT evaporate
        sp.advance_npc_mind(st, None, active_cast=['沈知韫'], action_category='A', engine=ic)
        self.assertEqual(st['npc_mind']['徐念薇']['mood_ttl'], 2)
        self.assertEqual(st['npc_mind']['徐念薇']['mood'], '画室心绪未平')

        # 2. Coy turn on 苏婉青 without Stage 2 mind_updates -> fallback mood + confusion_debt=True
        sp.advance_npc_mind(
            st, None, active_cast=['苏婉青'], coy_chars=['苏婉青'], action_category='B',
            aff_deltas={'苏婉青': 1}, engine=ic, source_round=2,
        )
        self.assertTrue(st['micro_states']['苏婉青']['confusion_debt'])
        self.assertFalse(st['micro_states']['苏婉青']['residual_tension'])
        self.assertTrue(st['npc_mind']['苏婉青']['mood'])
        self.assertEqual(st['npc_mind']['苏婉青']['mood_ttl'], 2)

        # 3. Next turn C-tier on 苏婉青 with confusion_debt -> flips confusion_debt -> residual_tension
        sp.advance_npc_mind(
            st, None, active_cast=['苏婉青'], action_category='C',
            events={'shame_events': {'苏婉青': [ic._event_tag('SHAME_02')]}, 'affection_events': {}, 'ds_events': {}, 'host_events': []},
            engine=ic, source_round=3,
        )
        self.assertFalse(st['micro_states']['苏婉青']['confusion_debt'])
        self.assertTrue(st['micro_states']['苏婉青']['residual_tension'])

        # 4. aftercare_healed prevents double-healing; idle rest in afterglow preserves P05 contract (0 heal);
        # explicit warm soothing in afterglow without Route A heals resentment cleanly
        st['npc_mind']['沈知韫']['resentment'] = 20
        sp.advance_npc_mind(
            st, None, active_cast=['沈知韫'], action_category='A',
            resting_in_afterglow={'沈知韫': {'effective': 2}},
            aftercare_healed=['沈知韫'],
            events={'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_03')]}, 'shame_events': {}, 'ds_events': {}, 'host_events': []},
            engine=ic, source_round=4,
        )
        self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 20)
        sp.advance_npc_mind(
            st, None, active_cast=['沈知韫'], action_category='A',
            resting_in_afterglow={'沈知韫': {'effective': 2}},
            aftercare_healed=[],
            engine=ic, source_round=5,
        )
        self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 20)
        sp.advance_npc_mind(
            st, None, active_cast=['沈知韫'], action_category='A',
            resting_in_afterglow={'沈知韫': {'effective': 2}},
            aftercare_healed=[],
            events={'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_03')]}, 'shame_events': {}, 'ds_events': {}, 'host_events': []},
            engine=ic, source_round=6,
        )
        self.assertEqual(st['npc_mind']['沈知韫']['resentment'], 8)

        # 5. Overnight clears pending['空间'] (even offstage) & decays recover_left
        sp.advance_npc_mind(st, None, active_cast=['沈知韫'], overnight=True, day_crossed=True, engine=ic, source_round=6)
        self.assertNotIn('空间', (st['npc_mind']['徐念薇'].get('relations') or {}).get('pending') or {})
        self.assertEqual(st['npc_mind']['徐念薇']['recover_left'], 1)
        self.assertEqual(st['npc_mind']['徐念薇']['mood_ttl'], 0)

    def test_05_confusion_debt_and_resentful_body_betrayal_mechanics(self):
        """Option A-1 & A-2: confusion_debt grants extra -1 shame & +8 acute_shame; high-dep resentment 30..54
        keeps mind guard (no AFFECTION_12 / no aff gain) while unlocking resentful_yield_push & +12 acute_shame."""
        td, root, st, ly, mem = _make_isolated_workspace()
        try:
            # A) confusion_debt extra -1 shame on SHAME_19
            st['panels']['苏婉青'].update({'好感': 60, '羞耻': 85, '堕落': 10, '体力': 90})
            save_store.save_bundle(root, st, ly)
            sh_base = ic.process_shame_system({'苏婉青': [ic._event_tag('SHAME_19')]}, str(mem))['苏婉青']
            sh_cd = ic.process_shame_system(
                {'苏婉青': [ic._event_tag('SHAME_19')]}, str(mem),
                micro_states_map={'苏婉青': {'confusion_debt': True}},
            )['苏婉青']
            self.assertEqual(sh_cd, sh_base - 1)

            # B) confusion_debt +8 acute_shame & relation_options dissonance_press
            st['micro_states']['苏婉青']['confusion_debt'] = True
            st['npc_mind']['苏婉青']['resentment'] = 0
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['苏婉青']
            tp_su = ic.compute_tension_profile('苏婉青', cur_aff=60, cur_shame=85, cur_des=35, cur_dep=10, privacy='locked_private')
            ro_su = ic.relation_options(
                '苏婉青', tp_su, affection=60, shame=85, depravity=10, passive=1, energy=90,
                privacy='locked_private', room=['徐志北', '苏婉青'], mind=st['npc_mind']['苏婉青'],
                mechanics=st['mechanics'], intimate=st['intimate'], micro_states=st['micro_states'],
            )
            self.assertIn('dissonance_press', {o['id'] for o in ro_su['options']})

            # C) High-dep resentful body betrayal (Option A-2): 30<=res<55 & dep>=45
            st['panels']['沈知韫'].update({'好感': 55, '羞耻': 55, '堕落': 52, '欲望': 45, '体力': 85})
            st['npc_mind']['沈知韫']['resentment'] = 40
            st['intimate']['privacy'] = 'locked_private'
            st['intimate']['present_actors'] = ['沈知韫']
            st['intimate']['acute_shame']['沈知韫'] = 0
            save_store.save_bundle(root, st, ly)

            # Mind guard: AFFECTION_12 still blocked at resentment=40!
            coy_out = set()
            ic.process_affection_system(
                {'沈知韫': [ic._event_tag('AFFECTION_12')]}, {'沈知韫': [ic._event_tag('SHAME_02')]},
                str(mem), resentment_map={'沈知韫': 40}, privacy='locked_private',
                active_cast=['沈知韫'], coy_out=coy_out,
            )
            self.assertNotIn('沈知韫', coy_out)

            # Proposal unlocks resentful_yield_push
            tp_rb = ic.compute_tension_profile('沈知韫', cur_aff=55, cur_shame=55, cur_des=45, cur_dep=52, resentment=40, privacy='locked_private')
            ro_rb = ic.relation_options(
                '沈知韫', tp_rb, affection=55, shame=55, depravity=52, passive=2, energy=85,
                privacy='locked_private', room=['徐志北', '沈知韫'], mind=st['npc_mind']['沈知韫'],
                mechanics=st['mechanics'], intimate=st['intimate'], micro_states=st['micro_states'],
            )
            self.assertIn('resentful_yield_push', {o['id'] for o in ro_rb['options']})

            # Intimate contact adds +12 acute_shame body-betrayal contrast
            notes_ia = []
            ic.advance_intimate_state(
                st,
                {'shame_events': {'沈知韫': [ic._event_tag('SHAME_02')]}, 'ds_events': {'沈知韫': [ic._event_tag('DS_04')]}, 'affection_events': {}},
                scene_state={'privacy': 'locked_private'}, active_cast=['沈知韫'], category='C',
                prose_text='徐志北扣住沈知韫的腰身贴近她颈侧。', calc_notes_out=notes_ia,
            )
            self.assertTrue(any('带怨沉沦' in str(n.get('text') or '') for n in notes_ia))
            self.assertGreaterEqual(st['intimate']['acute_shame']['沈知韫'], 12)
        finally:
            td.cleanup()

    def test_06_compiler_static_prefix_zero_growth_and_dynamic_mind_brief(self):
        """P0/P1: Static prefixes stay strictly +0 (Z0=6383, Z1=4965/5757, S2=10417);
        Stage 1 Zone 2 differentiates resentment/dissonance/recover/entry/breakout/withdrawal;
        Stage 2 user_context includes dynamic npc_mind_brief & new gate_hint keys."""
        td, root, st, ly, mem = _make_isolated_workspace()
        try:
            # Verify static prefix byte-exact ceilings
            z0 = sc.build_zone0_global(root, mode='dual_stream_v2')
            st_z1_base = save_store.default_state()
            mem_z1_calm = save_store.render_memory_txt(st_z1_base, save_store.default_layers())
            st_z1_calm = {
                'location': '公司', 'cast': ['沈知韫', '苏婉青', '徐念薇'],
                'panels': [ln for ln in mem_z1_calm.splitlines() if ln.startswith('[') and ']' in ln],
                'presence': st_z1_base['presence'], 'intimate': st_z1_base['intimate'],
                'mechanics': st_z1_base['mechanics'], 'npc_mind': st_z1_base['npc_mind'],
            }
            st_z1_vig = copy.deepcopy(st_z1_calm)
            st_z1_vig['location'] = '徐家主宅'
            st_z1_vig['vigilance'] = {'chengye_location': '徐家主宅', 'targets': [{'name': '沈知韫', 'vigilance': 50, 'discovery': 0}]}
            z1_calm = sc.build_zone1_scene(root, st_z1_calm, ['沈知韫', '苏婉青', '徐念薇'], (), mem_z1_calm, mode='dual_stream_v2')
            z1_vig = sc.build_zone1_scene(root, st_z1_vig, ['沈知韫', '苏婉青', '徐念薇'], (), mem_z1_calm, mode='dual_stream_v2')
            st['panels']['沈知韫'].update({'好感': 55, '羞耻': 55, '堕落': 52, '欲望': 45, '体力': 85})
            st['npc_mind']['沈知韫']['resentment'] = 40
            st['npc_mind']['沈知韫']['mood'] = '压着冷怒却呼吸发紧'
            st['npc_mind']['沈知韫']['mood_ttl'] = 2
            st['npc_mind']['沈知韫']['recover_left'] = 1
            st['npc_mind']['沈知韫']['relations'] = {'shared': {'报价': 3}}
            st['micro_states']['苏婉青']['confusion_debt'] = True
            st['just_expired_buffs'] = [{'name': '迷醉熏香', 'domain': 'sensual', 'tier': 'L3', 'scope': 'actor', 'target': '沈知韫', 'effect': '感官催化'}]
            save_store.save_bundle(root, st, ly)
            mem_txt = mem.read_text(encoding='utf-8')

            view_like = {
                'panels': [
                    '[系统宿主] 积分 0 | 经验值 0 | 体力 100 | 商业嗅觉 0 | 魅力 72',
                    '[沈知韫] 好感 55 | 羞耻 55 | 堕落 52 | 欲望 45 | 高潮 0 | 体力 85 | 内射 0次 | 怀孕 False | 被动 Lv.2',
                    '[苏婉青] 好感 62 | 羞耻 60 | 堕落 20 | 欲望 40 | 高潮 0 | 体力 90 | 内射 0次 | 怀孕 False | 被动 Lv.1',
                ],
                'cast': ['沈知韫', '苏婉青'],
                'location': '徐家主宅',
                'buffs': st['buffs'],
                'just_expired_buffs': st['just_expired_buffs'],
                'intimate': st['intimate'],
                'npc_mind': st['npc_mind'],
                'micro_states': st['micro_states'],
                'mechanics': st['mechanics'],
                'presence': st['presence'],
            }
            projection = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
            spec_s2 = sc.build_settlement_spec(
                root, view_like, projection, text='试探沈知韫', selected={'segment_id': 's1', 'option_id': 'C'},
                resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 8},
                runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 2, 'phase': 'ready'},
                memory_text=mem_txt, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'C'},
                output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
            )
            s2_sys = spec_s2['system_prompt']
            s2_ctx = spec_s2['user_context']
            self.assertLessEqual(len(z0), 6383)
            self.assertEqual(len(z1_calm), 4965)
            self.assertEqual(len(z1_vig), 5757)
            self.assertEqual(len(s2_sys), 10417)

            # Dynamic Stage 2 context carries npc_mind_brief & zero-digit gate_hint mind keys
            self.assertIn('npc_mind_brief', s2_ctx)
            self.assertEqual(s2_ctx['npc_mind_brief']['沈知韫']['余绪'], '压着冷怒却呼吸发紧')
            gh = s2_ctx['gate_hint']
            self.assertEqual(gh['沈知韫']['怨怼档'], '带怨沉沦')
            self.assertEqual(gh['沈知韫']['修复窗'], '脆弱可哄')
            self.assertEqual(gh['苏婉青']['心绪余震'], '认知失调')

            # Dynamic Stage 1 Zone 2 carries body betrayal, dissonance, recover, withdrawal contrast, entry snapshot & erotic breakout
            brief = sc.compile_state_qualitative_brief(view_like, mem_txt)
            self.assertIn('带怨沉沦·躯体叛变', brief)
            self.assertIn('脆弱修复窗', brief)
            self.assertIn('认知失调余震', brief)
            self.assertIn('退潮反差', brief)

            entry = sp.build_scene_entry_snapshot(root, '徐家主宅', ['沈知韫'], clock={'day': 1, 'time': '20:00'}, npc_mind=st['npc_mind'])
            self.assertIn('压着冷怒却呼吸发紧', entry['沈知韫'])

            bh = sc.compile_breakout_hint({'破局_张力淤积': 2})
            self.assertTrue(any('气息破冰' in x for x in bh['allowed_accidents']))
        finally:
            td.cleanup()

    def test_07_scale_wager_micro_interaction_and_voice_director_integration(self):
        """P1/P2: scale_wager, micro_interaction (phone/micro-beat), and voice_director (12th track, sta<=35 silent) consume npc_mind & micro_states."""
        st = save_store.default_state()
        st['panels']['沈知韫'].update({'好感': 60, '羞耻': 55, '堕落': 50, '欲望': 40, '体力': 85})
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['present_actors'] = ['沈知韫']

        # Scale wager: baseline vs resentment=60 vs confusion_debt vs recover_left
        st['cast'] = ['沈知韫']
        st['location'] = '徐家主宅'
        ev_base = sw.build_wager_preview(st, action='贴近试探她的防线', selection={'option_id': 'C'})
        self.assertTrue(ev_base.get('triggered'))
        st_r60 = copy.deepcopy(st)
        st_r60['npc_mind']['沈知韫']['resentment'] = 60
        ev_r60 = sw.build_wager_preview(st_r60, action='贴近试探她的防线', selection={'option_id': 'C'})
        self.assertLess(ev_r60['effective_score'], ev_base['effective_score'])

        st_cd = copy.deepcopy(st)
        st_cd['micro_states']['沈知韫']['confusion_debt'] = True
        ev_cd = sw.build_wager_preview(st_cd, action='贴近试探她的防线', selection={'option_id': 'C'})
        self.assertGreater(ev_cd['effective_score'], ev_base['effective_score'])

        st_rec = copy.deepcopy(st)
        st_rec['npc_mind']['沈知韫']['recover_left'] = 2
        ev_rec = sw.build_wager_preview(st_rec, action='贴近试探她的防线', selection={'option_id': 'C'})
        self.assertGreater(ev_rec['effective_score'], ev_base['effective_score'])

        # Micro interaction hints reflect resentment, pending['空间'], confusion_debt, mood & preoccupation
        st_mi = copy.deepcopy(st)
        st_mi['npc_mind']['沈知韫'].update({'resentment': 60, 'mood': '冷封防备', 'mood_ttl': 2, 'relations': {'pending': {'空间': 2}}})
        st_mi['micro_states']['苏婉青']['confusion_debt'] = True
        hints = mi.build_hidden_state_hints(st_mi, ['沈知韫', '苏婉青'])
        self.assertIn('独处留出空间', hints['沈知韫'])
        self.assertIn('积怨甚深', hints['沈知韫'])
        self.assertIn('嘴硬动摇', hints['苏婉青'])

        # Voice director 12th track dark-box cues + stamina <= 35 silent + static +0
        st_vd = copy.deepcopy(st)
        st_vd['npc_mind']['沈知韫']['resentment'] = 40  # dep=50 -> resentful_tremble
        st_vd['panels']['苏婉青'].update({'堕落': 10, '体力': 80})
        st_vd['npc_mind']['苏婉青']['resentment'] = 40  # dep=10 -> resentful_cold
        st_vd['micro_states']['徐念薇']['confusion_debt'] = True
        st_vd['panels']['徐念薇']['体力'] = 80
        ht = vd.build_heroine_hidden_voice_tiers(
            st_vd['panels'], st_vd['intimate'], st_vd['mechanics'], ['沈知韫', '苏婉青', '徐念薇'],
            npc_mind=st_vd['npc_mind'], micro_states=st_vd['micro_states'],
        )
        self.assertEqual(ht['沈知韫']['tier'], 'resentful_tremble')
        self.assertEqual(ht['苏婉青']['tier'], 'resentful_cold')
        self.assertEqual(ht['徐念薇']['tier'], 'coy_dissonance')
        self.assertTrue(vd.should_run_voice_director(
            'smart', tier='free',
            messages=[{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你离我远一点。'}],
            hidden_tiers=ht,
        ))
        # Stamina <= 35 strictly silent
        st_vd['panels']['沈知韫']['体力'] = 30
        ht_low = vd.build_heroine_hidden_voice_tiers(
            st_vd['panels'], st_vd['intimate'], st_vd['mechanics'], ['沈知韫'],
            npc_mind=st_vd['npc_mind'], micro_states=st_vd['micro_states'],
        )
        self.assertNotIn('沈知韫', ht_low)

    def test_08_world_beats_190_and_new_mind_gates(self):
        """P2: 世界变故库.json has 190 beats (137 erotic_accident), all 6 new mind beats valid, no K01 leak, and new gates fire."""
        wb = json.loads((ROOT / 'txt文件' / '世界变故库.json').read_text(encoding='utf-8'))
        beats = wb['beats']
        self.assertEqual(len(beats), 203)
        self.assertEqual(sum(1 for b in beats if b.get('category') == 'erotic_accident'), 150)
        chans = set(wb['channels'].keys())
        new_ids = {
            'BEAT-T2-EROTIC-SHEN-DISSONANCE-CUFF',
            'BEAT-T3-EROTIC-SHEN-RESENTFUL-DESK',
            'BEAT-T2-EROTIC-SU-RECOVER-TEA',
            'BEAT-T3-EROTIC-SU-DISSONANCE-RING',
            'BEAT-T2-EROTIC-WEI-RECOVER-CANVAS',
            'BEAT-T3-EROTIC-WEI-RESENTFUL-STUDIO',
        }
        by_id = {b['id']: b for b in beats}
        self.assertTrue(new_ids.issubset(by_id.keys()))
        for nid in new_ids:
            b = by_id[nid]
            self.assertIn(b['channel'], chans)
            self.assertTrue(b.get('motif'))
            self.assertNotIn('遗嘱', b.get('objective_event', ''))

        # Verify roll_director_beat honors min_resentment even when relation_options marks strained (no hard pending)
        td, root, st, ly, mem = _make_isolated_workspace()
        try:
            st['panels']['沈知韫'].update({'好感': 55, '羞耻': 55, '堕落': 50, '欲望': 40, '体力': 85})
            st['npc_mind']['沈知韫']['resentment'] = 40
            st['director']['global_cooldown'] = 0
            st['director']['turns_since_beat'] = 5
            st['director']['sensual_drought'] = 4
            save_store.save_bundle(root, st, ly)
            mem_txt = mem.read_text(encoding='utf-8')
            rolled = sp.roll_director_beat(
                root,
                {
                    'location': '徐家主宅',
                    'cast': ['沈知韫'],
                    'panels': st['panels'],
                    'intimate': st['intimate'],
                    'npc_mind': st['npc_mind'],
                    'micro_states': st['micro_states'],
                    'relation_options': {'沈知韫': {'strained': True}},
                    'vigilance': st['vigilance'],
                    'mechanics': st['mechanics'],
                },
                mem_txt,
                {'clock': {'day': 2, 'time': '21:00'}, 'memory_round': 5},
                '周二',
            )
            self.assertIsInstance(rolled, dict)
        finally:
            td.cleanup()


if __name__ == '__main__':
    unittest.main()

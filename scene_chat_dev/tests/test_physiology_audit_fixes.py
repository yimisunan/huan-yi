import copy
import subprocess
import tempfile
import unittest
from pathlib import Path

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp

ROOT = Path(__file__).resolve().parents[2]


class PhysiologyAuditFixesTests(unittest.TestCase):
    def test_01_p0_1_withdrawal_never_arms_offstage_heroine(self):
        """P0-1: Plain relocation never arms withdrawal_tracker or starts a withdrawal window for onstage or offstage heroines."""
        st = save_store.default_state()
        st['panels']['徐念薇'].update({'欲望': 72})
        st['panels']['沈知韫'].update({'欲望': 85})  # offstage at another location with fluid lock
        st['intimate']['present_actors'] = ['徐念薇']
        meta = ic.advance_intimate_state(
            st, {}, active_cast=[], location_changed=True, location='公司', category='A',
        )
        self.assertFalse(st['intimate']['withdrawal_tracker']['徐念薇']['armed'])
        self.assertFalse(st['intimate']['withdrawal_tracker']['沈知韫']['armed'])
        self.assertEqual(st['intimate']['withdrawal_tracker']['徐念薇']['turns'], 0)
        self.assertEqual(st['intimate']['withdrawal_tracker']['沈知韫']['turns'], 0)
        self.assertNotIn('徐念薇', meta['withdrawal_triggered'])
        self.assertNotIn('沈知韫', meta['withdrawal_triggered'])

        # Explicit prev_present_actors override also keeps both trackers unarmed and unstarted
        st2 = save_store.default_state()
        st2['panels']['苏婉青'].update({'欲望': 80})
        st2['panels']['沈知韫'].update({'欲望': 80})
        meta2 = ic.advance_intimate_state(
            st2, {}, active_cast=[], location_changed=True, location='大学', category='A',
            prev_present_actors=['苏婉青'],
        )
        self.assertFalse(st2['intimate']['withdrawal_tracker']['苏婉青']['armed'])
        self.assertFalse(st2['intimate']['withdrawal_tracker']['沈知韫']['armed'])
        self.assertEqual(st2['intimate']['withdrawal_tracker']['苏婉青']['turns'], 0)
        self.assertEqual(st2['intimate']['withdrawal_tracker']['沈知韫']['turns'], 0)
        self.assertNotIn('苏婉青', meta2['withdrawal_triggered'])
        self.assertNotIn('沈知韫', meta2['withdrawal_triggered'])

    def test_02_p0_2_stage2_rendered_clauses_intact_and_nap_tag_preserved(self):
        """P0-2: Stage 2 system_prompt compiles without broken sentences, keeps 恢复_小憩 mapping, and stays within the 12K budget."""
        st = save_store.default_state()
        mem_text = save_store.render_memory_txt(st, save_store.default_memory_store())
        proj = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        s2 = sc.build_settlement_spec(
            ROOT, st, proj, text='递一杯温水', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text=mem_text, resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )['system_prompt']
        self.assertNotIn('触发高潮_绝顶清算 时。', s2)
        self.assertIn('触发高潮_绝顶清算(仅正文实泄/潮吹才打)', s2)
        self.assertIn('小憩至少30分钟且有正文依据→「恢复_小憩」，每日限一次。', s2)
        self.assertIn('观察、完成验孕、本人看完验孕报告、本人告诉具体对象须逐件成立。', s2)
        self.assertLess(len(s2), 12000, f'Stage 2 static prompt should stay within 12K budget, got {len(s2)}')

    def test_03_p0_3_and_p1_6_frontend_popover_unclipped_and_afterglow_cues(self):
        """P0-3 & P1-6: collectActiveStageBuffs returns full 4+ items by default for popover/brief, caps only with opts.maxPerHero; deriveHeroineMindCues honors afterglow_turns."""
        js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        # Verify default unclipped return and optional surface cap in Node sandbox
        self.assertIn('if (!(capPerHero > 0)) return out;', js_src)
        self.assertIn('Number(w?.physiology?.[name]?.afterglow_turns || 0) > 0', js_src)

        node_script = r"""
const fs = require('fs');
const src = fs.readFileSync('story_client.js', 'utf8');
function extractFn(name) {
  const start = src.indexOf('function ' + name + '(');
  if (start < 0) throw new Error('missing ' + name);
  let i = src.indexOf('{', start), depth = 0;
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}') { depth--; if (depth === 0) return src.slice(start, i + 1); }
  }
  throw new Error('unterminated ' + name);
}
const fnMind = extractFn('deriveHeroineMindCues');
const fnCollect = extractFn('collectActiveStageBuffs');
const PEOPLE = ['沈知韫', '苏婉青', '徐念薇'];
const BUFF_DOMAIN_META = {
  sensual: { label: '官能', tone: 'is-intimate', accent: 'rose', icon: 'flame' },
  physiology: { label: '生理锁定', tone: 'is-intimate', accent: 'rose', icon: 'lock' },
  medical: { label: '医疗', tone: 'is-ease', accent: 'jade', icon: 'ease' },
  stealth: { label: '潜行', tone: 'is-micro', accent: 'mist', icon: 'shield' },
  proxy: { label: '代行', tone: 'is-host', accent: 'gold', icon: 'chess' },
  mental: { label: '心神', tone: 'is-micro', accent: 'plum', icon: 'mind' },
};
const ATTIRE_STATE_LABELS = { disheveled: '衣衫凌乱', wet: '衣衫湿透' };
const hostBuffList = () => [];
const zoneBuffList = () => [];
const characterBuffList = (w, who) => (w.buffs?.actors?.[who] || []);
const isFluidLock = b => b?.effect_id === 'fluid_lock' && b.domain === 'physiology' && !b.source_item_id && Number(b.turns) > 0;
const effectInfo = (b, target) => [target, b?.effect].filter(Boolean).join(' · ');
const getActiveStageContext = w => ({ cast: w.cast || [], moved: false, location: w.location || '徐家主宅' });
const getLiveCharStats = () => ({ passiveLv: 4, control: 20, depravity: 40, mindCues: { ready: false } });
const formatLocationWithSub = l => l;
const hasHostSkill = () => false;
const parsePanels = () => ({});
const PRIVACY_LABELS = { open_public: '公开', locked_private: '锁门私密' };
const evalCode = fnMind + '\n' + fnCollect + '\nmodule.exports = { deriveHeroineMindCues, collectActiveStageBuffs };';
const m = { exports: {} };
new Function('module', 'PEOPLE', 'BUFF_DOMAIN_META', 'ATTIRE_STATE_LABELS', 'PRIVACY_LABELS', 'hostBuffList', 'zoneBuffList', 'characterBuffList', 'isFluidLock', 'effectInfo', 'getActiveStageContext', 'getLiveCharStats', 'formatLocationWithSub', 'hasHostSkill', 'parsePanels', evalCode)(
  m, PEOPLE, BUFF_DOMAIN_META, ATTIRE_STATE_LABELS, PRIVACY_LABELS, hostBuffList, zoneBuffList, characterBuffList, isFluidLock, effectInfo, getActiveStageContext, getLiveCharStats, formatLocationWithSub, hasHostSkill, parsePanels
);
const w = {
  cast: ['沈知韫'],
  location: '徐家主宅',
  buffs: {
    actors: {
      '沈知韫': [
        { effect_id: 'fluid_lock', id: 'fl', name: '持续_体液锁定', domain: 'physiology', turns: 16, effect: 'lock' },
        { effect_id: 'wine', id: 'wine', name: '微醺叙话', domain: 'sensual', turns: 2, effect: 'wine' },
      ],
    },
  },
  physiology: { '沈知韫': { afterglow_turns: 2 } },
  intimate: {
    scene_active: false,
    attire: { '沈知韫': { state: 'disheveled', outfit: '真丝睡裙' } },
    traces: { '沈知韫': [{ kind: '吻痕', desc: '锁骨红印' }] },
    wetness: { '沈知韫': 82 },
  },
};
const cues = m.exports.deriveHeroineMindCues(w, '沈知韫');
if (!cues.afterglow) throw new Error('expected afterglow=true from afterglow_turns=2 even with no wash-off traces');
const full = m.exports.collectActiveStageBuffs(w, getActiveStageContext(w), '沈知韫');
const capped = m.exports.collectActiveStageBuffs(w, getActiveStageContext(w), '沈知韫', { maxPerHero: 3 });
if (full.length < 6) throw new Error('expected unclipped popover/brief list >= 6 items, got ' + full.length);
if (capped.length !== 3) throw new Error('expected surface cap === 3, got ' + capped.length);
console.log('NODE_SANDBOX_OK', full.length, capped.length);
"""
        proc = subprocess.run(['node', '-e', node_script], cwd=str(ROOT), capture_output=True, text=True, check=True)
        self.assertIn('NODE_SANDBOX_OK', proc.stdout)

    def test_04_p1_1_overnight_decay_auto_assigned_for_long_l3_medical_proxy(self):
        """P1-1: turns >= 3 and (L3 / medical / proxy) -> overnight_decay; L1/L2 short buffs stay presence_or_clock/global_turn."""
        self.assertEqual(sp._resolve_buff_decay_mode('actor', 'sensual', 'L3', 3), 'overnight_decay')
        self.assertEqual(sp._resolve_buff_decay_mode('actor', 'medical', 'L1', 3), 'overnight_decay')
        self.assertEqual(sp._resolve_buff_decay_mode('host', 'proxy', 'L2', 3), 'overnight_decay')
        # Short or L1/L2 sensual/stealth remain overnight-clearing
        self.assertEqual(sp._resolve_buff_decay_mode('actor', 'sensual', 'L1', 2), 'presence_or_clock')
        self.assertEqual(sp._resolve_buff_decay_mode('actor', 'sensual', 'L2', 3), 'presence_or_clock')
        self.assertEqual(sp._resolve_buff_decay_mode('actor', 'medical', 'L1', 2), 'presence_or_clock')
        self.assertEqual(sp._resolve_buff_decay_mode('host', 'proxy', 'L1', 2), 'global_turn')
        self.assertEqual(sp._resolve_buff_decay_mode('actor', 'physiology', 'L3', 24), 'global_turn')

    def test_05_p1_2_interaction_runtime_tension_helper_matches_compiler(self):
        """P1-2: interaction_runtime._compute_tension_from_bundle forwards cur_sta, tipsy, withdrawal, acute_shame, hormone_phase, control."""
        st = save_store.default_state()
        st['panels']['苏婉青'].update({'好感': 72, '羞耻': 78, '欲望': 45, '堕落': 10, '体力': 28})
        st['intimate']['tipsy_turns']['苏婉青'] = 2
        st['intimate']['withdrawal_tracker']['苏婉青'] = {'armed': False, 'turns': 2}
        st['intimate']['acute_shame']['苏婉青'] = 50
        # Day 13: 苏婉青 offset=3 -> (13+3)%10 = 6 -> 排卵高欲期 (SIS -6)
        tp = ir._compute_tension_from_bundle(ic, st, '苏婉青', cur_day=13, privacy='locked_private', has_buff=False)
        self.assertTrue(tp['low_energy'])
        self.assertTrue(tp['tipsy_active'])
        self.assertTrue(tp['withdrawal_active'])
        self.assertEqual(tp['acute_shame'], 50)
        self.assertEqual(tp['hormone_phase'], '排卵高欲期')

    def test_06_p1_3_wash_buff_decay_one_way_desire_cooling_and_skip_guard(self):
        """P1-3: Bathing shortens fluid-lock turns and lowers its restart floor without editing desire; desire stays untouched regardless of skip guard."""
        # Case A: fluid lock 24 -> 16 turns with restart floor 66; desire is not edited by the wash helper
        st = save_store.default_state()
        st['panels']['沈知韫']['欲望'] = 80
        st['buffs']['actors']['沈知韫'] = [
            {'id': 'fl', 'name': '持续_体液锁定', 'domain': 'physiology', 'effect_id': 'fluid_lock', 'tier': 'L3', 'turns': 24, 'decay_mode': 'global_turn', 'effect': 'x'}
        ]
        ic.apply_wash_buff_decay(st, {'沈知韫'})
        self.assertEqual(st['buffs']['actors']['沈知韫'][0]['turns'], 16)
        self.assertIn('66', st['buffs']['actors']['沈知韫'][0]['effect'])
        self.assertEqual(st['panels']['沈知韫']['欲望'], 80)

        # Case B: low desire below the floor is left unchanged
        st_low = save_store.default_state()
        st_low['panels']['沈知韫']['欲望'] = 60
        st_low['buffs']['actors']['沈知韫'] = [
            {'id': 'fl', 'name': '持续_体液锁定', 'domain': 'physiology', 'effect_id': 'fluid_lock', 'tier': 'L3', 'turns': 24, 'decay_mode': 'global_turn', 'effect': 'x'}
        ]
        ic.apply_wash_buff_decay(st_low, {'沈知韫'})
        self.assertEqual(st_low['panels']['沈知韫']['欲望'], 60)
        self.assertEqual(st_low['buffs']['actors']['沈知韫'][0]['turns'], 16)

        # Case C: skip_desire_cool_targets keeps desire untouched while buff decay still applies
        st_skip = save_store.default_state()
        st_skip['panels']['沈知韫']['欲望'] = 90
        st_skip['buffs']['actors']['沈知韫'] = [
            {'id': 'fl', 'name': '持续_体液锁定', 'domain': 'physiology', 'effect_id': 'fluid_lock', 'tier': 'L3', 'turns': 24, 'decay_mode': 'global_turn', 'effect': 'x'}
        ]
        ic.apply_wash_buff_decay(st_skip, {'沈知韫'}, skip_desire_cool_targets={'沈知韫'})
        self.assertEqual(st_skip['panels']['沈知韫']['欲望'], 90)
        self.assertEqual(st_skip['buffs']['actors']['沈知韫'][0]['turns'], 16)

    def test_07_p1_4_derive_lifecycle_respects_natural_cooling_no_false_exhaust(self):
        """P1-4: _derive_lifecycle applies non-intimate natural cooling before projecting >70 desire so cooling turns never falsely trigger 空耗惩罚."""
        with tempfile.TemporaryDirectory() as td:
            st = save_store.default_state()
            st['panels']['沈知韫'].update({'好感': 60, '羞耻': 85, '欲望': 72, '体力': 90})
            st['counters']['空耗_连续未纾解_沈知韫'] = 1  # one step away from triggering DS_11
            save_store.save_bundle(Path(td), st, save_store.default_layers())
            orig_mem = ic.MEMORY_FILE
            orig_base = ic.BASE_DIR
            try:
                ic.BASE_DIR = td
                ic.MEMORY_FILE = str(Path(td) / '存档' / '全局记忆库.txt')
                body = {
                    'current_round': 2,
                    'memory_deltas': {'round_conditions': {'intensity': 'A', 'effective_progress': True, 'scene': '徐家主宅', 'npc': '沈知韫', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': []}},
                    'micro_state_changes': {},
                    'counter_updates': {},
                    'system_log': '',
                    'shame_events': {},
                    'depravity_events': {},
                    'ds_events': {},
                    'affection_events': {},
                    'host_events': [],
                    'vigilance_events': {},
                }
                derived, _, _, counts = rr._derive_lifecycle(
                    ic, body, st, active_cast=['沈知韫'],
                    allow_natural_cooling=True, elapsed_hours=1, action_category='A',
                )
                # 72 - (5 A-cool + 5 hour-cool) = 62 <= 70 -> counter resets to 0, NO DS_11!
                self.assertEqual(counts['空耗_连续未纾解_沈知韫'], 0)
                self.assertNotIn(ic._event_tag('DS_11'), derived['ds_events'].get('沈知韫', []))
            finally:
                ic.MEMORY_FILE = orig_mem
                ic.BASE_DIR = orig_base

    def test_08_p1_5_tipsy_disinfection_negation_and_multi_heroine_isolation(self):
        """P1-5: Alcohol disinfection/negation/scenery never triggers tipsy; multi-heroine rooms isolate drinking & sobering to named heroines."""
        # Disinfection / negation / scenery -> NO tipsy
        for text in ('拿酒精棉片替她消毒伤口', '她笑着摇头说我不喝酒，只喝温水', '酒柜里静静摆着一瓶年份红酒'):
            st = save_store.default_state()
            ic.advance_intimate_state(st, {}, active_cast=['沈知韫'], player_input=text, category='A')
            self.assertEqual(st['intimate']['tipsy_turns']['沈知韫'], 0, f'false tipsy for: {text}')

        # Multi-heroine room: only 沈知韫 drinks -> 徐念薇 stays 0
        st_m = save_store.default_state()
        ic.advance_intimate_state(
            st_m, {}, active_cast=['沈知韫', '徐念薇'],
            prose_text='沈知韫端起红酒抿了一口。徐念薇坐在窗边安静整理画稿。',
            category='A',
        )
        self.assertEqual(st_m['intimate']['tipsy_turns']['沈知韫'], 2)
        self.assertEqual(st_m['intimate']['tipsy_turns']['徐念薇'], 0)

        # Multi-heroine sobering: only 沈知韫 drinks black coffee -> 徐念薇 keeps her tipsy
        st_m['intimate']['tipsy_turns']['徐念薇'] = 2
        ic.advance_intimate_state(
            st_m, {}, active_cast=['沈知韫', '徐念薇'],
            prose_text='沈知韫喝了半杯黑咖啡醒酒。徐念薇靠在沙发上眯着眼笑。',
            category='A',
        )
        self.assertEqual(st_m['intimate']['tipsy_turns']['沈知韫'], 0)
        self.assertEqual(st_m['intimate']['tipsy_turns']['徐念薇'], 1)  # decremented naturally from 2 -> 1, not wiped

    def test_09_p2_1_compiler_four_phase_remote_gate_and_thresholds(self):
        """P2-1: 4-phase somatic cues never leak into remote surveillance briefs and soften warm-rest wording."""
        st = save_store.default_state()
        view_state = {
            'cast': ['沈知韫'],
            'location': '徐家主宅',
            'panels': [
                '[系统宿主] 体力 100 | 积分 0 | 经验值 0 | 商业嗅觉 0 | 魅力 70',
                '[沈知韫] 好感 65 | 羞耻 95 | 欲望 0 | 堕落 0 | 体力 95 | 高潮 0 | 内射 0次 | 怀孕 False | 被动 Lv.0',
            ],
            'intimate': st['intimate'],
            'mechanics': st['mechanics'],
            'npc_mind': st['npc_mind'],
            'presence': st['presence'],
            'physiology': {
                '沈知韫': {
                    'cycle_phase': '安全期',
                    'hormone_phase': '温养休整期',
                    'hormone_short_tag': '温养微倦',
                    'hormone_hint': '小腹微凉喜暖',
                    'afterglow_turns': 0,
                    'acute_shame_active': False,
                    'pregnancy_stage': 'none',
                }
            },
        }
        brief = sc.compile_state_qualitative_brief(view_state, save_store.render_memory_txt(st, save_store.default_layers()))
        self.assertIn('沈知韫当下心理与边界：体力尚可', brief)
        self.assertNotIn('小腹微凉喜暖', brief)  # 4-phase somatic cues are frontend-only, never injected by compiler

        # Remote surveillance brief must NOT emit 4-phase warm-rest somatic cue or onstage heroine line
        view_remote = copy.deepcopy(view_state)
        view_remote['cast'] = []
        view_remote['remote_watch_targets'] = ['沈知韫']
        brief_rem = sc.compile_state_qualitative_brief(view_remote, save_store.render_memory_txt(st, save_store.default_layers()))
        self.assertNotIn('小腹微凉喜暖', brief_rem)
        self.assertNotIn('沈知韫当下心理与边界', brief_rem)

        # Frontend owns the warm-rest 4-phase cue rendering
        js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertIn("st.phys?.hormone_phase === '温养休整期'", js_src)


if __name__ == '__main__':
    unittest.main()

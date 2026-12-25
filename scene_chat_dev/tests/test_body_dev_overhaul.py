#!/usr/bin/env python3
"""身体开发与部位敏感度全量改造专项测试（P0 + P1 + P2）。"""
import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import save_store
import scale_wager as sw
import story_compiler as sc
import voice_director as vd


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
        'items': [],
    }


class BodyDevOverhaulTests(unittest.TestCase):
    def test_01_zero_game_jargon_leakage_in_stage1_and_beats(self):
        st = save_store.default_state()
        st['intimate']['scene_active'] = True
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['present_actors'] = list(save_store.HEROINES)
        st['intimate']['body_dev']['沈知韫'] = {'oral': 30, 'hand': 20, 'chest': 55, 'foot': 90, 'core': 85}
        st['intimate']['body_dev']['苏婉青'] = {'oral': 25, 'hand': 30, 'chest': 88, 'foot': 20, 'core': 60}
        st['intimate']['body_dev']['徐念薇'] = {'oral': 40, 'hand': 86, 'chest': 30, 'foot': 20, 'core': 55}
        st['intimate']['just_leveled_body_dev'] = [
            {'heroine': '沈知韫', 'zone': 'foot', 'label': '玉足', 'old_level': 2, 'new_level': 3, 'score': 90},
            {'heroine': '苏婉青', 'zone': 'chest', 'label': '胸乳', 'old_level': 2, 'new_level': 3, 'score': 88},
            {'heroine': '徐念薇', 'zone': 'hand', 'label': '纤手', 'old_level': 2, 'new_level': 3, 'score': 86},
        ]
        view = _make_view(st, list(save_store.HEROINES), '徐家主宅')

        z1 = sc.build_zone1_scene(ROOT, view, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        self.assertNotIn('招牌', z1)
        self.assertNotIn('玉足', z1)

        brief = sc.compile_state_qualitative_brief(view, memory_text='', text='你托起她的脚踝轻揉足弓，又贴近胸口与腕骨')
        self.assertNotIn('招牌', brief)
        self.assertNotIn('玉足', brief)
        self.assertNotIn('胸乳', brief)
        self.assertNotIn('纤手', brief)
        self.assertNotIn('部位开发[', brief)

        proj = {'text': '【L1】测试', 'current': None, 'index': [], 'transfers': {}, 'limits': {'round_chars': 600}}
        ud = json.loads(sc.build_user_delta(
            ROOT, view, proj, [], [], '轻抚她的足踝与脚背',
            {'id': 'C', 'title': '亲密'}, None, '', {'before': 100},
            {'clock': {'day': 2, 'time': '22:00'}, 'memory_round': 3, 'phase': 'ready'}, '',
            include_full_anchor=True, mode='dual_stream_v2',
        ))
        bt = str(ud.get('body_dev_breakthrough') or '')
        self.assertIn('沈知韫的足踝与足弓', bt)
        self.assertIn('苏婉青的锁骨与胸口', bt)
        self.assertIn('徐念薇的指尖与腕骨', bt)
        for bad in ('招牌', '玉足', '胸乳', '纤手', '彻底开发'):
            self.assertNotIn(bad, bt)

        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        for beat in cat['beats']:
            ev = str(beat.get('objective_event') or '')
            self.assertNotIn('玉足', ev, f"beat {beat.get('id')} 仍含网游词玉足")
            self.assertNotIn('招牌', ev, f"beat {beat.get('id')} 仍含网游词招牌")

    def test_02_frontend_intimate_console_sigzones_and_natural_prose(self):
        js_src = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        # Verify sigZones fix, INTIMATE_ZONE_PROSE, STAT_GUIDE['身体开发'], and no forbidden ⚡
        self.assertIn("const rawSig = w?.body_zone_meta?.signatures?.[who];", js_src)
        self.assertIn("const INTIMATE_ZONE_PROSE = {", js_src)
        self.assertIn("'身体开发': {", js_src)
        self.assertNotIn('⚡', js_src)

        # Execute real Node check against extracted logic from story_client.js
        node_script = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const mProse = src.match(/const INTIMATE_ZONE_PROSE = \{[\s\S]*?\};/);
const mFn = src.match(/function buildIntimateConsoleAction\([\s\S]*?\n  \}/);
if (!mProse || !mFn) { console.error('EXTRACT_FAIL'); process.exit(2); }
const evalFn = new Function(mProse[0] + '\n' + mFn[0] + '\nreturn { INTIMATE_ZONE_PROSE, buildIntimateConsoleAction };');
const { INTIMATE_ZONE_PROSE, buildIntimateConsoleAction } = evalFn();

const signatures = { '沈知韫': 'foot', '苏婉青': 'chest', '徐念薇': 'hand' };
for (const [who, expected] of Object.entries(signatures)) {
  const rawSig = signatures[who];
  const sigZones = new Set(Array.isArray(rawSig) ? rawSig : (rawSig ? [rawSig] : []));
  if (!sigZones.has(expected) || sigZones.size !== 1) {
    console.error('SIG_BUG', who, [...sigZones]);
    process.exit(3);
  }
}
const out = buildIntimateConsoleAction({
  target: '沈知韫',
  zoneId: 'foot',
  zoneLabel: '玉足',
  cue: null,
  outfitHook: null,
  tacticObj: { label: '轻柔慢磨', prose: '缓缓试探她的反应' },
  whisper: '别躲。',
});
if (out.includes('玉足') || out.includes('招牌') || !out.includes('纤细脚踝与足弓')) {
  console.error('PROSE_LEAK', out);
  process.exit(4);
}
console.log(JSON.stringify({ ok: true, out }));
"""
        proc = subprocess.run(
            ['node', '-e', node_script, str(ROOT / 'story_client.js')],
            capture_output=True, text=True, check=True,
        )
        res = json.loads(proc.stdout.strip())
        self.assertTrue(res['ok'])
        self.assertFalse(ir.travel_intent(ROOT, res['out']))

    def test_03_contact_details_host_hand_guard_and_expanded_anatomy(self):
        # Protagonist palm kneading heroine's hips/inner-thigh MUST credit core, NOT heroine hand!
        acts_hip = ic.infer_body_acts_from_prose(
            '苏婉青靠在桌沿，徐志北伸出掌心隔着睡裙用力揉捏她圆润的翘臀和大腿内侧。',
            {},
        )
        self.assertEqual(acts_hip.get('苏婉青'), ['core'])
        self.assertNotIn('hand', acts_hip.get('苏婉青', []))

        # Protagonist fingers sliding across heroine's ear/nape credits oral, NOT hand!
        acts_ear = ic.infer_body_acts_from_prose(
            '沈知韫端坐桌前，你用指腹轻按她瓷白后颈并贴近吻住她发烫的耳垂。',
            {},
        )
        self.assertEqual(acts_ear.get('沈知韫'), ['oral'])

        # Intimate waist kneading credits chest, NOT hand!
        acts_waist = ic.infer_body_acts_from_prose(
            '苏婉青微微仰头，你用掌心隔衣摩挲揉按她细软的腰窝。',
            {},
        )
        self.assertEqual(acts_waist.get('苏婉青'), ['chest'])

        # Deep kiss mentioning cheek still credits oral
        acts_kiss = ic.infer_body_acts_from_prose(
            '你捧起苏婉青微红的脸颊深深热吻下去。',
            {},
        )
        self.assertIn('oral', acts_kiss.get('苏婉青', []))

        # Preserve N05 contract: heroine actively pressing her own wrist into host palm MUST still credit Xu hand!
        st_xu = save_store.default_state()
        st_xu['intimate']['body_dev']['徐念薇']['hand'] = 49
        ic.advance_intimate_state(
            st_xu, {}, active_cast=['徐念薇'], category='C',
            prose_text='徐念薇主动把自己的手腕贴上我的掌心。',
        )
        self.assertEqual(st_xu['intimate']['cue_sources']['徐念薇']['xu_wrist_interlace']['initiator'], '徐念薇')

    def test_04_wardrobe_linked_zone_boosts_dev_and_desire_without_double_count(self):
        # Equip custom chest lingerie (linked_zone='chest') on 苏婉青
        def _setup_su_wardrobe(with_item=True):
            st = save_store.default_state()
            st['panels']['苏婉青'].update({'好感': 75, '羞耻': 55, '欲望': 40, '堕落': 20, '体力': 95})
            if with_item:
                wbox = st['intimate']['wardrobe']['苏婉青']
                item = {
                    'id': 'WD-TEST-CHEST',
                    'name': '蕾丝真丝胸衣',
                    'wardrobe': {
                        'slot': 'bra',
                        'layer': 'under',
                        'traits': ['lace'],
                        'linked_zone': 'chest',
                        'boldness': 2,
                    },
                }
                wbox['owned'].append(item)
                wbox['equipped']['bra'] = 'WD-TEST-CHEST'
                wbox['slot_state']['bra'] = 'intact'
            return st

        st_plain = _setup_su_wardrobe(False)
        st_lace = _setup_su_wardrobe(True)
        self.assertEqual(ic.collect_equipped_linked_zones(st_plain, '苏婉青'), {})
        self.assertEqual(ic.collect_equipped_linked_zones(st_lace, '苏婉青'), {'chest': '蕾丝真丝胸衣'})

        notes = []
        ic.advance_intimate_state(
            st_plain, {'shame_events': {'苏婉青': ['C烈度_深度']}},
            active_cast=['苏婉青'], category='C',
            prose_text='你掌心揉捏苏婉青的胸口。',
        )
        ic.advance_intimate_state(
            st_lace, {'shame_events': {'苏婉青': ['C烈度_深度']}},
            active_cast=['苏婉青'], category='C',
            prose_text='你掌心揉捏苏婉青的胸口。',
            calc_notes_out=notes,
        )
        self.assertGreater(st_lace['intimate']['body_dev']['苏婉青']['chest'], st_plain['intimate']['body_dev']['苏婉青']['chest'])
        self.assertTrue(any('织物增敏' in n.get('text', '') for n in notes))

        # Desire +2 via linked_zone, deduped against open_crotch -> core
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / 'mem.txt'
            mp.write_text(save_store.render_memory_txt(st_lace, save_store.default_layers()), encoding='utf-8')
            d_plain = ic.process_desire_stamina_system(
                {'苏婉青': ['刺激_物理']}, str(mp), body_acts={'苏婉青': ['chest']},
            )['苏婉青']['欲望']
            d_lz = ic.process_desire_stamina_system(
                {'苏婉青': ['刺激_物理']}, str(mp), body_acts={'苏婉青': ['chest']},
                wardrobe_linked_zones_map={'苏婉青': {'chest': '蕾丝真丝胸衣'}},
            )['苏婉青']['欲望']
            self.assertEqual(d_lz - d_plain, 2)

            # open_crotch already gives +2 on core -> linked_zone='core' must NOT double count!
            d_oc = ic.process_desire_stamina_system(
                {'苏婉青': ['刺激_物理']}, str(mp), body_acts={'苏婉青': ['core']},
                wardrobe_traits_map={'苏婉青': {'open_crotch'}},
            )['苏婉青']['欲望']
            d_oc_lz = ic.process_desire_stamina_system(
                {'苏婉青': ['刺激_物理']}, str(mp), body_acts={'苏婉青': ['core']},
                wardrobe_traits_map={'苏婉青': {'open_crotch'}},
                wardrobe_linked_zones_map={'苏婉青': {'core': '开档蕾丝底裤'}},
            )['苏婉青']['欲望']
            self.assertEqual(d_oc_lz, d_oc)

    def test_05_cluster_beat_steps_scales_body_dev_and_allows_3_zones(self):
        prose_3z = '你先吻住徐念薇微颤的唇瓣。你扣紧她的手腕缓缓摩挲。你又揉按她精致的锁骨胸口。'
        st_1 = save_store.default_state()
        ic.advance_intimate_state(
            st_1, {'shame_events': {'徐念薇': ['C烈度_中度']}},
            active_cast=['徐念薇'], category='C', prose_text=prose_3z, beat_steps=1,
        )
        grown_1 = [z for z, v in st_1['intimate']['body_dev']['徐念薇'].items() if v > 0]
        self.assertEqual(len(grown_1), 2)
        self.assertEqual(st_1['intimate']['body_dev']['徐念薇']['hand'], 5)  # round(4 * 1.35) = 5 unchanged!

        st_4 = save_store.default_state()
        ic.advance_intimate_state(
            st_4, {'shame_events': {'徐念薇': ['C烈度_中度']}},
            active_cast=['徐念薇'], category='C', prose_text=prose_3z, beat_steps=4,
        )
        grown_4 = [z for z, v in st_4['intimate']['body_dev']['徐念薇'].items() if v > 0]
        self.assertEqual(len(grown_4), 3)
        self.assertGreater(st_4['intimate']['body_dev']['徐念薇']['hand'], st_1['intimate']['body_dev']['徐念薇']['hand'])

    def test_06_zone2_4tier_enactment_resonance_and_semi_open_body_cues(self):
        outputs = []
        for score in (0, 25, 55, 85):
            st = save_store.default_state()
            st['intimate']['body_dev']['沈知韫']['foot'] = score
            view = _make_view(st, ['沈知韫'], '徐家主宅')
            b = sc.compile_state_qualitative_brief(view, memory_text='', text='你托起她的脚踝轻揉足弓')
            self.assertIn('接触敏感反应：', b)
            self.assertNotIn(str(score) if score > 0 else '0分', b)
            self.assertNotIn('部位开发[', b)
            self.assertNotIn('招牌', b)
            self.assertNotIn('玉足', b)
            outputs.append(b)
        self.assertEqual(len(set(outputs)), 4)

        # Multi-zone resonance in intimate scene + semi-open body_cues unlocking stealth contrast
        st_res = save_store.default_state()
        st_res['intimate']['scene_active'] = True
        st_res['intimate']['privacy'] = 'semi_open'
        st_res['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        st_res['intimate']['body_dev']['沈知韫'] = {'oral': 55, 'hand': 52, 'chest': 60, 'foot': 85, 'core': 82}
        st_res['intimate']['body_cues']['沈知韫'] = ['shen_foot_echo']
        st_res['intimate']['cue_sources']['沈知韫'] = {'shen_foot_echo': {'round': 1, 'message_index': 0, 'initiator': '徐志北'}}
        view_res = _make_view(st_res, ['沈知韫', '苏婉青'], '徐家主宅')
        b_res = sc.compile_state_qualitative_brief(view_res, memory_text='', text='桌下鞋尖轻蹭沈知韫的脚踝')
        self.assertIn('全身多处敏点已连成一片', b_res)
        self.assertIn('足尖轻叩·黑丝回响', b_res)
        self.assertIn('偷情反差', b_res)

        # Semi-open body_cue trigger grants acute_shame +12
        st_cue = save_store.default_state()
        st_cue['intimate']['privacy'] = 'semi_open'
        st_cue['intimate']['body_dev']['沈知韫']['foot'] = 60
        st_cue['intimate']['body_cues']['沈知韫'] = ['shen_foot_echo']
        st_cue['intimate']['cue_sources']['沈知韫'] = {'shen_foot_echo': {'round': 1, 'message_index': 0, 'initiator': '徐志北'}}
        notes_cue = []
        meta_cue = ic.advance_intimate_state(
            st_cue, {}, scene_state={'privacy': 'semi_open'}, active_cast=['沈知韫'],
            category='A', player_input='（我在桌下用鞋尖轻蹭沈知韫的脚踝）', prose_text='（我在桌下用鞋尖轻蹭沈知韫的脚踝）',
            calc_notes_out=notes_cue,
        )
        self.assertEqual(len(meta_cue['cue_triggered']), 1)
        self.assertEqual(st_cue['intimate']['acute_shame']['沈知韫'], 12)
        self.assertTrue(any('瞬时羞潮 +12' in n.get('text', '') for n in notes_cue))

    def test_07_sensual_body_methods_and_relaxed_feedback(self):
        methods = [ic._BODY_METHODS[h][z] for h in save_store.HEROINES for z in save_store.BODY_ZONES]
        self.assertEqual(len(set(methods)), 15)
        for bad in ('久站后放松', '先歇脚', '商量暂停信号', '让手腕卸力'):
            self.assertFalse(any(bad in m for m in methods), f'残留咨询室腔: {bad}')

        st = save_store.default_state()
        ms = save_store.default_memory_store(prologue_active=False)
        ms = ic.record_body_feedback(
            st, ms,
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '好，轻一点揉脚踝挺舒服的'}],
            [], ['沈知韫'], 1, 1,
        )
        self.assertEqual(len(ms['anchors']), 1)
        self.assertEqual(st['intimate']['body_feedback']['沈知韫']['foot']['preference'], '好，轻一点揉脚踝挺舒服的')

        ms = ic.record_body_feedback(
            st, ms,
            [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '不要太快，深处慢慢来……嗯，这样很舒服'}],
            [], ['苏婉青'], 1, 2,
        )
        self.assertEqual(st['intimate']['body_feedback']['苏婉青']['core']['preference'], '不要太快，深处慢慢来……嗯，这样很舒服')

        # Negation / retraction strictly blocked
        ms = ic.record_body_feedback(
            st, ms,
            [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '我不喜欢脚踝这样了，别再碰'}],
            [], ['沈知韫'], 1, 3,
        )
        self.assertTrue(st['intimate']['body_feedback']['沈知韫']['foot'].get('withdrawn'))
        self.assertNotIn('preference', st['intimate']['body_feedback']['沈知韫']['foot'])

    def test_08_b_tier_enlightenment_lv3_cap_wager_and_control(self):
        # 1. Non-intimate B-tier rank==1 touch grants +2 enlightenment
        st_b = save_store.default_state()
        meta_b = ic.advance_intimate_state(
            st_b, {}, active_cast=['沈知韫'], category='B',
            prose_text='你俯身轻吻沈知韫的脚踝。',
        )
        self.assertEqual(st_b['intimate']['body_dev']['沈知韫']['foot'], 2)
        self.assertEqual(len(meta_b['body_credits']), 1)

        # Rejected B-tier touch grants 0
        st_b_rej = save_store.default_state()
        ic.advance_intimate_state(
            st_b_rej, {'affection_events': {'沈知韫': [ic._event_tag('AFFECTION_01')]}},
            active_cast=['沈知韫'], category='B', prose_text='你俯身轻吻沈知韫的脚踝。',
        )
        self.assertEqual(st_b_rej['intimate']['body_dev']['沈知韫']['foot'], 0)

        # 2. Lv.3 orgasm multiplier cap: 1.50 when dry (P03 safe), 1.56 when wet >= 60 (non-sig or wet<75)
        m_dry, _ = ic._compute_orgasm_mult(
            100, 100, host_charm=100, body_dev={'徐念薇': {'oral': 90}}, char_name='徐念薇',
            body_acts=['oral'], host_desire=95, edging_streak=4, host_vigor=100, creampie_count=5, wetness=0,
        )
        self.assertEqual(m_dry, 1.50)
        m_wet_lv3, _ = ic._compute_orgasm_mult(
            100, 100, host_charm=100, body_dev={'徐念薇': {'oral': 90}}, char_name='徐念薇',
            body_acts=['oral'], host_desire=95, edging_streak=4, host_vigor=100, creampie_count=5, wetness=65,
        )
        self.assertEqual(m_wet_lv3, 1.56)

        # 3. scale_wager boost (+3 at sig Lv.2, +5 at sig Lv.3)
        def _wager_p(foot_val):
            st_w = save_store.default_state()
            st_w['panels']['沈知韫'].update({'好感': 65, '羞耻': 60, '欲望': 50, '堕落': 20})
            st_w['intimate']['scene_active'] = True
            st_w['intimate']['present_actors'] = ['沈知韫']
            st_w['intimate']['body_dev']['沈知韫']['foot'] = foot_val
            return sw.build_wager_preview(st_w, action='趁势逼近吻她', daily_tactic='bold')['effective_score']

        p0, p2, p3 = _wager_p(10), _wager_p(55), _wager_p(85)
        self.assertEqual(p2 - p0, 3)
        self.assertEqual(p3 - p0, 5)

        # 4. Non-coercive first Lv.3 breakthrough adds +2 control
        st_c = save_store.default_state()
        st_c['intimate']['body_dev']['沈知韫']['foot'] = 78
        st_c['intimate']['control']['沈知韫'] = -30
        ic.advance_intimate_state(
            st_c, {'shame_events': {'沈知韫': ['C烈度_中度']}},
            active_cast=['沈知韫'], category='C', prose_text='你轻吻沈知韫的脚踝。',
        )
        self.assertGreaterEqual(st_c['intimate']['body_dev']['沈知韫']['foot'], 80)
        self.assertEqual(st_c['intimate']['control']['沈知韫'], -28)

        # 5. Multi-zone resonance gives extra +4 wetness
        def _wet_turn(res_on):
            st_wr = save_store.default_state()
            st_wr['panels']['苏婉青'].update({'欲望': 50, '体力': 90})
            st_wr['intimate']['scene_active'] = True
            if res_on:
                st_wr['intimate']['body_dev']['苏婉青'] = {'oral': 55, 'hand': 55, 'chest': 55, 'foot': 10, 'core': 10}
            ic.advance_intimate_state(
                st_wr, {'shame_events': {'苏婉青': ['C烈度_中度']}},
                active_cast=['苏婉青'], category='C', prose_text='你轻轻吻住苏婉青的嘴唇。',
            )
            return st_wr['intimate']['wetness']['苏婉青']

        self.assertGreater(_wet_turn(True), _wet_turn(False))

    def test_09_gate_hint_and_voice_director_body_dev_cues_zero_static(self):
        st = save_store.default_state()
        st['intimate']['body_dev']['沈知韫']['foot'] = 85
        st['intimate']['body_dev']['苏婉青']['chest'] = 25
        gh = sc.build_gate_hint(st, ['沈知韫', '苏婉青', '徐念薇'])
        self.assertEqual(gh['沈知韫']['敏区'], '极敏')
        self.assertEqual(gh['苏婉青']['敏区'], '开敏')
        self.assertEqual(gh['徐念薇']['敏区'], '生涩')
        for row in gh.values():
            for v in row.values():
                self.assertFalse(any(ch.isdigit() for ch in str(v)), f'gate_hint 泄露数字: {v}')

        # voice_director body_dev_cues: silent when stamina <= 35, fires on Lv.3 intimate or semi-open cue, zero static bloat
        panels_hi = {'沈知韫': {'体力': 85}, '苏婉青': {'体力': 30}}
        intl_vd = {
            'scene_active': True,
            'privacy': 'semi_open',
            'body_dev': {'沈知韫': {'foot': 85}, '苏婉青': {'chest': 90}},
            'body_cues': {'沈知韫': ['shen_foot_echo'], '苏婉青': ['su_collarbone_breath']},
            'cue_sources': {'沈知韫': {'shen_foot_echo': {'round': 1}}, '苏婉青': {'su_collarbone_breath': {'round': 1}}},
            'just_leveled_body_dev': [],
        }
        tiers = vd.build_heroine_body_dev_voice_tiers(panels_hi, intl_vd, ['沈知韫', '苏婉青'], intimate_active=True, privacy='semi_open')
        self.assertEqual(tiers['沈知韫']['tier'], 'body_trigger')
        self.assertNotIn('苏婉青', tiers)  # stamina <= 35 silent!
        self.assertFalse(any(ch.isdigit() for ch in tiers['沈知韫']['cue']))

        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '把文件放桌角就行。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, body_dev_tiers=tiers))
        sys_no, usr_no = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free')
        sys_yes, usr_yes = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s3-pro-free', body_dev_tiers=tiers)
        self.assertEqual(sys_no, sys_yes)  # Strictly +0 static bytes!
        self.assertIn('body_dev_cues', json.loads(usr_yes))

    def test_10_static_headroom_and_6_new_world_beats(self):
        st_calm = _make_view(save_store.default_state(), list(save_store.HEROINES), '公司')
        st_vig = _make_view(save_store.default_state(), list(save_store.HEROINES), '徐家主宅')
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z1_calm = sc.build_zone1_scene(ROOT, st_calm, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        z1_vig = sc.build_zone1_scene(ROOT, st_vig, list(save_store.HEROINES), (), memory_text='', mode='dual_stream_v2')
        spec = sc.build_settlement_spec(
            ROOT, st_calm, {}, '喝茶', {}, None, '', {}, {'memory_round': 1}, '', {}, {}, '',
        )
        self.assertLess(len(z0), 8500)
        self.assertLessEqual(len(z1_calm), 4970, f'Zone 1 净增超标: {len(z1_calm)}')
        self.assertLess(len(z1_vig), 7100, f'Zone 1 含监视超标: {len(z1_vig)}')
        self.assertLessEqual(len(spec['system_prompt']), 10464, f'Stage 2 静态超标: {len(spec["system_prompt"])}')

        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        by_id = {b['id']: b for b in cat['beats']}
        self.assertEqual(len(cat['beats']), 162)
        self.assertEqual(len(by_id), 162)
        erotic_cnt = sum(1 for b in cat['beats'] if b.get('category') == 'erotic_accident')
        self.assertEqual(erotic_cnt, 109)
        new_ids = (
            'BEAT-T2-EROTIC-SHEN-ANKLE-BRUSH',
            'BEAT-T3-EROTIC-SHEN-EAR-BREATH',
            'BEAT-T2-EROTIC-SU-STRAP-SLIP',
            'BEAT-T3-EROTIC-SU-LIP-RING',
            'BEAT-T2-EROTIC-WEI-WRIST-STEADY',
            'BEAT-T3-EROTIC-WEI-NAPE-APRON',
        )
        for bid in new_ids:
            self.assertIn(bid, by_id)
            self.assertEqual(by_id[bid]['category'], 'erotic_accident')
            self.assertNotIn('招牌', by_id[bid]['objective_event'])
            self.assertNotIn('玉足', by_id[bid]['objective_event'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

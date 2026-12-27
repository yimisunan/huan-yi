#!/usr/bin/env python3
"""专项验收：「商业嗅觉 × 权力天平 × 魅力」全链路改造（方案 B · P0 + P1 + P2）。"""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store
import scale_wager as sw
import story_compiler as sc
import story_progression as sp
import voice_director as vd


def _panel_lines(st: dict) -> list[str]:
    h = st['panels']['系统宿主']
    out = [
        f"[系统宿主] 积分 {h['积分']} | 经验值 {h['经验值']} | 体力 {h['体力']} | 商业嗅觉 {h['商业嗅觉']} | 魅力 {h['魅力']}",
    ]
    for name in save_store.HEROINES:
        p = st['panels'][name]
        out.append(
            f"[{name}] 好感 {p['好感']} | 堕落 {p['堕落']} | 欲望 {p['欲望']} | 羞耻 {p['羞耻']} | "
            f"体力 {p['体力']} | 高潮 {p['高潮']}% | 内射 {p['内射']}次 | 怀孕 {p['怀孕']} | 被动 Lv.{p['被动']}"
        )
    return out


class BizControlCharmOverhaulTests(unittest.TestCase):
    def _base_state(self) -> dict:
        st = save_store.default_state()
        st['presence']['徐志北']['location'] = '徐家主宅'
        for h in save_store.HEROINES:
            st['presence'][h]['location'] = '徐家主宅'
        st['intimate'].update(present_actors=['沈知韫'], room_confirmed=True, privacy='locked_private')
        st['panels']['系统宿主'].update(积分=200, 经验值=200, 体力=95, 商业嗅觉=30, 魅力=70)
        st['panels']['沈知韫'].update(好感=70, 羞耻=60, 欲望=40, 堕落=20, 体力=85, 被动=2)
        return st

    # 1. Stage 1 Zone 2: 五阶权力天平分化 + 公开-25双面反差 + 5档具象魅力 + 去数字商业特权
    def test_01_stage1_control_tiers_public_contrast_charm_and_clean_biz(self):
        outputs = []
        for cv in (-80, -30, 0, 30, 80):
            st = self._base_state()
            st['intimate']['control']['沈知韫'] = cv
            view = {
                'panels': _panel_lines(st),
                'cast': ['沈知韫'],
                'location': '徐家主宅',
                'intimate': st['intimate'],
                'presence': st['presence'],
                'vigilance': {'position': '外地', 'targets': []},
            }
            brief = sc.compile_state_qualitative_brief(view)
            self.assertNotIn('权力天平', brief)
            self.assertNotIn(str(cv), brief)
            outputs.append(brief)
        self.assertEqual(len(set(outputs)), 5, '5 个控制档位必须产出 5 份不同的 Stage 1 Zone 2 演绎指引')
        self.assertIn('稳居上位', outputs[0])
        self.assertIn('势均力敌的危险拉锯', outputs[2])
        self.assertIn('彻底主导节奏', outputs[4])

        # Public -25 dual-mask contrast when private control >= +16 drops below +16 in open_public
        st_pub = self._base_state()
        st_pub['intimate']['privacy'] = 'open_public'
        st_pub['intimate']['control']['沈知韫'] = 25
        brief_pub = sc.compile_state_qualitative_brief({
            'panels': _panel_lines(st_pub), 'cast': ['沈知韫'], 'location': '徐家主宅',
            'intimate': st_pub['intimate'], 'presence': st_pub['presence'],
            'vigilance': {'position': '外地', 'targets': []},
        })
        self.assertIn('台面威仪与暗里受制形成强烈偷情反差', brief_pub)

        # 5 Charm tiers all produce concrete sensory copy (including 68-74)
        charm_briefs = set()
        for ch in (62, 70, 78, 88, 98):
            st_c = self._base_state()
            st_c['panels']['系统宿主']['魅力'] = ch
            b = sc.compile_state_qualitative_brief({
                'panels': _panel_lines(st_c), 'cast': ['沈知韫'], 'location': '徐家主宅',
                'intimate': st_c['intimate'], 'presence': st_c['presence'],
                'vigilance': {'position': '外地', 'targets': []},
            })
            self.assertIn('个人气场：', b)
            charm_briefs.add(b)
        self.assertEqual(len(charm_briefs), 5)

        # High biz removes raw digit tier labels and adds private dominance weight
        st_b = self._base_state()
        st_b['panels']['系统宿主']['商业嗅觉'] = 100
        brief_b = sc.compile_state_qualitative_brief({
            'panels': _panel_lines(st_b), 'cast': ['沈知韫'], 'location': '徐家主宅',
            'intimate': st_b['intimate'], 'presence': st_b['presence'],
            'vigilance': {'position': '外地', 'targets': []},
        })
        for raw_num in ('【60阶', '【80阶', '【100阶'):
            self.assertNotIn(raw_num, brief_b)
        self.assertIn('【权柄私密底气】', brief_b)
        self.assertIn('【深局谈判筹码】', brief_b)
        self.assertIn('【继承者令箭】', brief_b)

    # 2. Stage 2 gate_hint 天平段 + host_gate_hint + 静态前缀字节级 +0
    def test_02_stage2_gate_hint_control_host_and_zero_static_bloat(self):
        st = self._base_state()
        st['panels']['系统宿主'].update(商业嗅觉=82, 魅力=88)
        st['mechanics']['charm_scene_used'] = True
        st['intimate']['control']['沈知韫'] = 50
        st['intimate']['privacy'] = 'locked_private'

        gh = sc.build_gate_hint(st, ['沈知韫'])
        self.assertEqual(gh['沈知韫']['天平段'], '你主导节奏')
        for v in gh['沈知韫'].values():
            self.assertFalse(any(ch.isdigit() for ch in str(v)), f'gate_hint 泄露数字: {v}')

        # Open public shifts effective control -25: 50 -> 25 -> 你渐占上风
        st['intimate']['privacy'] = 'open_public'
        self.assertEqual(sc.build_gate_hint(st, ['沈知韫'])['沈知韫']['天平段'], '你渐占上风')

        hgh = sc.build_host_gate_hint(st)
        self.assertEqual(hgh, {'商战段': '深局棋手', '魅力段': '磁吸', '魅力本场': '冷却'})
        for v in hgh.values():
            self.assertFalse(any(ch.isdigit() for ch in str(v)))

        st['cast'] = ['沈知韫']
        spec = sc.build_settlement_spec(
            ROOT, st, {}, '测试行动', {}, None, '', {'kind': 'action'}, {'memory_round': 1}, '', {}, {}, '',
        )
        self.assertEqual(spec['user_context']['host_gate_hint'], hgh)
        self.assertIn('天平段', spec['user_context']['gate_hint_note'])
        self.assertIn('host_gate_hint', spec['user_context']['gate_hint_note'])

        # Strict +0 static prefix headroom check across all 4 zones (using fresh default_state baseline)
        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        st_def = save_store.default_state()
        st3 = {
            'panels': _panel_lines(st_def),
            'cast': ['沈知韫', '苏婉青', '徐念薇'],
            'location': '公司',
            'presence': st_def['presence'],
            'intimate': st_def['intimate'],
            'vigilance': {'position': '外地', 'targets': []},
        }
        z1_calm = sc.build_zone1_scene(ROOT, st3, st3['cast'], (), '', mode='dual_stream_v2')
        z1_vig = sc.build_zone1_scene(ROOT, {**st3, 'location': '徐家主宅'}, st3['cast'], (), '', mode='dual_stream_v2')
        self.assertLessEqual(len(z0), 6383)
        self.assertEqual(len(z1_calm), 4965)
        self.assertEqual(len(z1_vig), 5757)
        self.assertEqual(len(spec['system_prompt']), 10417)

    # 3. scale_wager 读取 effective_control + biz 压迫 + charm_aura_push 筹码与服务端防绕过
    def test_03_scale_wager_control_biz_and_charm_aura_stake(self):
        st = self._base_state()
        st['panels']['系统宿主'].update(商业嗅觉=0, 魅力=70)
        st['intimate']['control']['沈知韫'] = -90
        p_low = sw.build_wager_preview(st, action='逼近施压试探她的底线', selection={'option_id': 'C'})
        st['intimate']['control']['沈知韫'] = 90
        p_high = sw.build_wager_preview(st, action='逼近施压试探她的底线', selection={'option_id': 'C'})
        self.assertTrue(p_low['triggered'] and p_high['triggered'])
        self.assertEqual(p_low['control_mod'], -8)
        self.assertEqual(p_high['control_mod'], 9)
        self.assertGreater(p_high['effective_score'], p_low['effective_score'])

        # Public -25 reduces effective_control in wager
        st['intimate']['privacy'] = 'open_public'
        st['intimate']['control']['沈知韫'] = 20
        p_pub = sw.build_wager_preview(st, action='逼近施压试探她的底线', selection={'option_id': 'C'})
        self.assertEqual(p_pub['effective_control'], -5)

        # Biz 60 (+3) and 80 (+5) boost bold_push
        st['intimate']['privacy'] = 'locked_private'
        st['intimate']['control']['沈知韫'] = 0
        st['panels']['系统宿主']['商业嗅觉'] = 20
        s_b20 = sw.build_wager_preview(st, action='逼近施压试探她的底线', selection={'option_id': 'C'})['effective_score']
        st['panels']['系统宿主']['商业嗅觉'] = 60
        s_b60 = sw.build_wager_preview(st, action='逼近施压试探她的底线', selection={'option_id': 'C'})['effective_score']
        st['panels']['系统宿主']['商业嗅觉'] = 80
        s_b80 = sw.build_wager_preview(st, action='逼近施压试探她的底线', selection={'option_id': 'C'})['effective_score']
        self.assertEqual(s_b60 - s_b20, 3)
        self.assertEqual(s_b80 - s_b20, 5)

        # charm_aura_push requires charm >= 85 and deducts 3 vigor
        st['panels']['系统宿主']['魅力'] = 84
        p_no_aura = sw.build_wager_preview(st, action='逼近施压试探她的底线', selection={'option_id': 'C'})
        self.assertNotIn('charm_aura_push', [s['id'] for s in p_no_aura['available_stakes']])
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                sw.roll_wager_ticket(
                    td, st, save_epoch='ep', base_revision='rev', action_sig='sig',
                    action='逼近施压试探她的底线', selection={'option_id': 'C'},
                    selected_stakes=['charm_aura_push'],
                )
            st['panels']['系统宿主']['魅力'] = 88
            p_aura = sw.build_wager_preview(
                st, action='逼近施压试探她的底线', selection={'option_id': 'C'},
                selected_stakes=['charm_aura_push'],
            )
            self.assertIn('charm_aura_push', [s['id'] for s in p_aura['available_stakes']])
            tk = sw.roll_wager_ticket(
                td, st, save_epoch='ep', base_revision='rev', action_sig='sig',
                action='逼近施压试探她的底线', selection={'option_id': 'C'},
                selected_stakes=['charm_aura_push'],
            )
            self.assertEqual(tk['stakes_committed']['vigor_cost'], 3)
            applied = sw.apply_wager_stakes_to_state(st, tk['stakes_committed'])
            self.assertEqual(applied['vigor_deducted'], 3)
            self.assertEqual(st['intimate']['host_phys']['vigor'], 97)
            sw.refund_wager_stakes_to_state(st, applied)
            self.assertEqual(st['intimate']['host_phys']['vigor'], 100)

    # 4. wager_verdict 结算反哺权力天平（单拍 + 集群多拍 + 封顶）
    def test_04_wager_verdict_control_feedback_single_and_cluster(self):
        st = self._base_state()
        st['intimate']['control']['沈知韫'] = -20
        notes = []
        ic.advance_intimate_state(
            st, {}, active_cast=['沈知韫'],
            scene_state={'privacy': 'locked_private'},
            wager_verdicts={'target': '沈知韫', 'outcome': 'crit_success'},
            calc_notes_out=notes,
        )
        self.assertEqual(st['intimate']['control']['沈知韫'], -16)
        self.assertTrue(any('前置天平大胜破防' in str(n) for n in notes))

        # Rebound pulls back -3 even without safe_ctrl_erotic
        st2 = self._base_state()
        st2['intimate']['control']['沈知韫'] = 10
        ic.advance_intimate_state(
            st2, {}, active_cast=['沈知韫'],
            scene_state={'privacy': 'locked_private'},
            wager_verdicts={'target': '沈知韫', 'outcome': 'rebound'},
        )
        self.assertEqual(st2['intimate']['control']['沈知韫'], 7)

        # Cluster batch of multiple verdicts aggregates cleanly and targets only matching heroine
        st3 = self._base_state()
        st3['intimate']['present_actors'] = ['沈知韫', '苏婉青']
        st3['intimate']['control']['沈知韫'] = 0
        st3['intimate']['control']['苏婉青'] = 0
        ic.advance_intimate_state(
            st3, {}, active_cast=['沈知韫', '苏婉青'],
            scene_state={'privacy': 'locked_private'},
            wager_verdicts=[
                {'target': '沈知韫', 'outcome': 'crit_success'},
                {'target': '沈知韫', 'outcome': 'crit_success'},
                {'target': '苏婉青', 'outcome': 'rebound'},
            ],
        )
        self.assertEqual(st3['intimate']['control']['沈知韫'], 8)
        self.assertEqual(st3['intimate']['control']['苏婉青'], -3)

    # 5. _admit_tags 封堵 HOST_09/10/11/16 零校验 + 战略突破降档
    def test_05_admit_tags_blocks_hallucinated_host_biz_and_charm(self):
        tea_quote = '沈知韫微笑着替你斟了一杯热茶，两人随口聊起天气。'
        all_host = [ic._event_tag(k) for k in ('HOST_09', 'HOST_10', 'HOST_11', 'HOST_16')]
        self.assertEqual(sp._admit_tags(ic, all_host, '系统宿主', tea_quote, [], 'A', False), [])

        # Negated business prose also blocked
        neg_biz = '我对公司账目和合同条款一窍不通，绝口不提商业上的事。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('HOST_09'), ic._event_tag('HOST_11')], '系统宿主', neg_biz, [], 'A', False), [])

        # Simple receipt check reporting HOST_11 is downgraded to HOST_09 (not +20 biz/+12 control!)
        receipt_q = '徐志北仔细核对了那张发票回执上的经手人签名和日期。'
        self.assertEqual(
            sp._admit_tags(ic, [ic._event_tag('HOST_11')], '系统宿主', receipt_q, [], 'B', False),
            [ic._event_tag('HOST_09')],
        )

        # Genuine strategic breakthrough passes HOST_11 in full
        strat_q = '徐志北当众亮牌摊出分部走账密件，直接反客为主拿捏住并购协议与董事会决议的主导权。'
        self.assertEqual(
            sp._admit_tags(ic, [ic._event_tag('HOST_11')], '系统宿主', strat_q, [], 'C', False),
            [ic._event_tag('HOST_11')],
        )

        # HOST_16 passes poised aura/fluster prose and rejects awkward rejection
        charm_ok = '他神色从容不疾不徐地俯身逼视，低哑沉稳的声线瞬间逼得她呼吸一滞、耳根发烫。'
        charm_bad = '他刚想开口却被她冷拒打断，顿时语塞狼狈冷场。'
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('HOST_16')], '系统宿主', charm_ok, [], 'B', False), [ic._event_tag('HOST_16')])
        self.assertEqual(sp._admit_tags(ic, [ic._event_tag('HOST_16')], '系统宿主', charm_bad, [], 'B', False), [])

    # 6. hand_over 自然中文交权 + 否定/反问/心声/胁迫防误判
    def test_06_natural_hand_over_and_adversarial_negation_guards(self):
        def _run_ho(msgs):
            st = self._base_state()
            st['panels']['沈知韫'].update(好感=80, 羞耻=50, 体力=90, 被动=2)
            facts = []
            grouped = {g: {} for g in ('affection_events', 'shame_events', 'ds_events', 'depravity_events')}
            body = {'messages': msgs, 'input': '贴近试探'}
            sp._passive_facts(
                ic, st, body, ['沈知韫'], facts, grouped, 'locked_private',
                None, {'day': 1, 'time': '21:00'},
            )
            return [r for r in facts if r['kind'] == 'hand_over']

        # Natural narration with trailing period & clause now succeeds!
        self.assertTrue(_run_ho([{'kind': 'narration', 'speaker': '', 'text': '沈知韫轻叹一声，主动把主导权交给了徐志北。'}]))
        # Natural dialogue handover succeeds!
        self.assertTrue(_run_ho([{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '今晚的节奏都由你来带吧。'}]))
        # Negation, rhetorical question, thought, hypothetical, and coercion MUST be blocked!
        self.assertFalse(_run_ho([{'kind': 'narration', 'speaker': '', 'text': '沈知韫冷声道绝不会把主导权交给徐志北。'}]))
        self.assertFalse(_run_ho([{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你以为我会把节奏交给你吗？'}]))
        self.assertFalse(_run_ho([{'kind': 'thought', 'speaker': '沈知韫', 'text': '真想把主导权交给你。'}]))
        self.assertFalse(_run_ho([{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '如果是上次，也许会由你来带。'}]))
        self.assertFalse(_run_ho([{'kind': 'narration', 'speaker': '', 'text': '徐志北掐着她威胁逼她把主导权交给了自己。'}]))

    # 7. 方案 B CHARM_TIERS + DS_06 分档门槛 & acute_shame +6 + P03 == 1.50
    def test_07_scheme_b_charm_tiers_ds06_acute_shame_and_p03_cap(self):
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / 'mem.txt'
            st = self._base_state()
            st['panels']['沈知韫'].update(欲望=56, 羞耻=70, 堕落=20, 高潮=0, 体力=90)
            mp.write_text(save_store.render_memory_txt(st, save_store.default_layers()), encoding='utf-8')

            # Charm=70 (bt_floor=70) cannot break through at desire=56; Charm=95 (bt_floor=55) DOES break through!
            bt70 = set()
            r70 = ic.process_desire_stamina_system(
                {'沈知韫': [ic._event_tag('DS_01'), ic._event_tag('DS_06')]}, str(mp),
                host_charm=70, active_cast=['沈知韫'], charm_bt_out=bt70,
            )['沈知韫']
            self.assertLess(r70['欲望'], 100)
            self.assertEqual(bt70, set())

            bt95 = set()
            r95 = ic.process_desire_stamina_system(
                {'沈知韫': [ic._event_tag('DS_01'), ic._event_tag('DS_06')]}, str(mp),
                host_charm=95, active_cast=['沈知韫'], charm_bt_out=bt95,
            )['沈知韫']
            self.assertEqual(r95['欲望'], 100)
            self.assertEqual(bt95, {'沈知韫'})

            # DS_06 hit injects +6 acute_shame in advance_intimate_state
            notes_ac = []
            ic.advance_intimate_state(
                st, {}, active_cast=['沈知韫'], scene_state={'privacy': 'locked_private'},
                charm_bt_heroines=['沈知韫'], calc_notes_out=notes_ac,
            )
            self.assertGreaterEqual(st['intimate']['acute_shame']['沈知韫'], 6)
            self.assertTrue(any('魅力压迫破欲：瞬时羞耻反差 +6' in str(n) for n in notes_ac))

            # Orgasm multiplier reflects Scheme B charm bonus (+0.03/+0.06/+0.09) while preserving P03=1.50 cap
            m70, _ = ic._compute_orgasm_mult(50, 20, host_charm=70)
            m75, _ = ic._compute_orgasm_mult(50, 20, host_charm=75)
            m85, _ = ic._compute_orgasm_mult(50, 20, host_charm=85)
            m95, _ = ic._compute_orgasm_mult(50, 20, host_charm=95)
            self.assertAlmostEqual(m75 - m70, 0.03, places=4)
            self.assertAlmostEqual(m85 - m70, 0.06, places=4)
            self.assertAlmostEqual(m95 - m70, 0.09, places=4)
            self.assertEqual(
                ic._compute_orgasm_mult(
                    100, 100, host_charm=100, host_desire=100, edging_streak=5,
                    session_orgasms=3, acute_shame=90, creampie_count=8, raw_org_add=30,
                    effective_control=100, privacy='locked_private',
                )[0],
                1.50,
            )

    # 8. 权力天平正向色情爬升（项圈/SHAME_20/高堕落绝顶）+ +45 高位支配倍率 +0.04
    def test_08_control_erotic_gains_high_dom_orgasm_bonus_and_passive_lv3_contract(self):
        # +45 private non-coercive gives +0.04; open_public or coercive gives 0
        m_base, d_base = ic._compute_orgasm_mult(50, 20, host_charm=70, effective_control=40, privacy='locked_private')
        m_dom, d_dom = ic._compute_orgasm_mult(50, 20, host_charm=70, effective_control=45, privacy='locked_private')
        m_pub, d_pub = ic._compute_orgasm_mult(50, 20, host_charm=70, effective_control=45, privacy='open_public')
        m_coer, d_coer = ic._compute_orgasm_mult(50, 20, host_charm=70, effective_control=45, privacy='locked_private', coercive=True)
        self.assertAlmostEqual(d_dom['control_dom_bonus'], 0.04)
        self.assertAlmostEqual(m_dom - m_base, 0.04, places=4)
        self.assertEqual(d_pub['control_dom_bonus'], 0.0)
        self.assertEqual(d_coer['control_dom_bonus'], 0.0)

        # Positive erotic pushes: collar_leash (+2), SHAME_20 (+4), dep>=60 consensual climax (+2)
        st = self._base_state()
        st['panels']['沈知韫'].update(堕落=65, 被动=3)
        st['intimate']['control']['沈知韫'] = 0
        collar_item = {
            'id': 'WD-COLLAR', 'name': '真丝颈环',
            'wardrobe': {'slot': 'neck', 'occupies': ['neck'], 'layer': 'outer', 'boldness': 4, 'traits': ['collar_leash']},
        }
        w = ic.add_owned_wardrobe_item(st, '沈知韫', collar_item)
        ic.equip_wardrobe_item(st, '沈知韫', w['id'])
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': [ic._event_tag('SHAME_02'), ic._event_tag('SHAME_20')]}},
            scene_state={'privacy': 'locked_private'},
            active_cast=['沈知韫'],
            category='C',
            climax_heroines=['沈知韫'],
        )
        # +2 collar +4 SHAME_20 +2 dep>=60 climax = +8 (Passive Lv.3 does NOT multiply!)
        self.assertEqual(st['intimate']['control']['沈知韫'], 8)

    # 9. 衣橱门禁联动（魅力>=85 / 天平>=+45 私密放宽；严守 worn_count==0 禁直穿 & 高墙不破）
    def test_09_wardrobe_gate_charm_and_control_boost_preserves_iron_laws(self):
        st = self._base_state()
        st['panels']['沈知韫'].update(好感=50, 羞耻=75, 堕落=5, 欲望=20)
        st['intimate']['control']['沈知韫'] = -30
        b2 = {'wardrobe': {'slot': 'legs', 'layer': 'outer', 'boldness': 2, 'public_ok': False}, 'worn_count': 0}
        # Baseline reluctant
        g0 = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', b2, privacy='locked_private')
        self.assertEqual(g0['story_stance'], 'reluctant_negotiate')
        self.assertFalse(g0['direct_allowed'])

        # High charm (>=85) softens to flustered_comply on first wear, direct_allowed stays False!
        st['panels']['系统宿主']['魅力'] = 88
        g1 = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', b2, privacy='locked_private')
        self.assertEqual(g1['story_stance'], 'flustered_comply')
        self.assertFalse(g1['direct_allowed'])

        # Repeat wear (worn_count>=1) with high control >=+45 reaches willing
        st['panels']['系统宿主']['魅力'] = 70
        st['intimate']['control']['沈知韫'] = 50
        g2 = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', {**b2, 'worn_count': 1}, privacy='locked_private')
        self.assertEqual(g2['story_stance'], 'willing')

        # High shame wall (shame>=90 & dep<10) on boldness 3 still refuses!
        st['panels']['沈知韫'].update(好感=70, 羞耻=92, 堕落=5)
        st['panels']['系统宿主']['魅力'] = 100
        b3 = {'wardrobe': {'slot': 'outfit', 'layer': 'outer', 'boldness': 3, 'public_ok': False}, 'worn_count': 1}
        g_wall = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', b3, privacy='locked_private')
        self.assertEqual(g_wall['story_stance'], 'refuse')

    # 10. relation_options 私密色气提案 + R03 公开/疲惫静默契约
    def test_10_relation_options_charm_and_biz_private_only(self):
        st = self._base_state()
        tp = ic.compute_tension_profile('沈知韫', cur_aff=75, cur_shame=50, cur_des=40, cur_dep=25, cur_sta=90, privacy='locked_private', control=20)
        ro_priv = ic.relation_options(
            '沈知韫', tp, affection=75, shame=50, depravity=25, passive=2, energy=90,
            host_charm=96, host_biz=65, privacy='locked_private', room=['徐志北', '沈知韫'],
            mind={}, mechanics={}, intimate=st['intimate'], location='徐家主宅', clock={'day': 1, 'time': '21:00'},
        )
        ids_priv = {o['id'] for o in ro_priv['options']}
        self.assertTrue({'charm_tease', 'charm_command', 'biz_leverage_tease'} <= ids_priv)

        # Public or tired strictly omits private charm/biz flirt proposals (preserves R03!)
        tp_pub = ic.compute_tension_profile('沈知韫', cur_aff=75, cur_shame=50, cur_des=40, cur_dep=25, cur_sta=90, privacy='open_public', control=20)
        ro_pub = ic.relation_options(
            '沈知韫', tp_pub, affection=75, shame=50, depravity=25, passive=2, energy=90,
            host_charm=96, host_biz=65, privacy='open_public', room=['徐志北', '沈知韫'],
            mind={}, mechanics={}, intimate=st['intimate'], location='徐家主宅', clock={'day': 1, 'time': '21:00'},
        )
        self.assertFalse({'charm_tease', 'charm_command', 'biz_leverage_tease'} & {o['id'] for o in ro_pub['options']})
        ro_tired = ic.relation_options(
            '沈知韫', tp, affection=75, shame=50, depravity=25, passive=2, energy=30,
            host_charm=96, host_biz=65, privacy='locked_private', room=['徐志北', '沈知韫'],
            mind={}, mechanics={}, intimate=st['intimate'], location='徐家主宅', clock={'day': 1, 'time': '21:00'},
        )
        self.assertEqual({o['id'] for o in ro_tired['options']}, {'rest', 'later'})

    # 11. voice_director control_cues 动态注入 + 静态 system_prompt +0 + 体力<=35 静默
    def test_11_voice_director_control_cues_zero_static_and_stamina_guard(self):
        panels = {'沈知韫': {'体力': 80}, '苏婉青': {'体力': 35}}
        intl = {'privacy': 'locked_private', 'scene_active': True, 'control': {'沈知韫': 55, '苏婉青': 60}}
        tiers = vd.build_heroine_control_voice_tiers(panels, intl, ['沈知韫', '苏婉青'], intimate_active=True, privacy='locked_private')
        self.assertEqual(tiers['沈知韫']['tier'], 'dominated_yield')
        self.assertNotIn('苏婉青', tiers, '体力 <= 35 必须静默')

        # Tug-of-war [-20, +20]
        intl_tug = {'privacy': 'locked_private', 'scene_active': True, 'control': {'沈知韫': 0}}
        tiers_tug = vd.build_heroine_control_voice_tiers(panels, intl_tug, ['沈知韫'], intimate_active=True, privacy='locked_private')
        self.assertEqual(tiers_tug['沈知韫']['tier'], 'tug_of_war')

        msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你别得寸进尺。'}]
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, control_tiers=tiers))
        sys_a, usr_a = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s2-pro')
        sys_b, usr_b = vd.build_voice_director_prompt(msgs, tier='free', tts_model='s2-pro', control_tiers=tiers)
        self.assertEqual(sys_a, sys_b, 'voice_director static system_prompt 必须严格 +0')
        self.assertIn('control_cues', json.loads(usr_b))

    # 12. 世界变故库 6 条新变故 + min_charm 过滤 + 前端 STAT_GUIDE 修正
    def test_12_world_beats_min_charm_filter_and_frontend_stat_guide(self):
        cat = json.loads((ROOT / 'txt文件/世界变故库.json').read_text(encoding='utf-8'))
        by_id = {b['id']: b for b in cat['beats']}
        self.assertEqual(len(cat['beats']), 203)
        self.assertEqual(sum(1 for b in cat['beats'] if b.get('category') == 'erotic_accident'), 150)
        new_ids = (
            'BEAT-T3-EROTIC-SHEN-BOARDROOM-LOCK',
            'BEAT-T3-EROTIC-SHEN-CHARM-GAZE',
            'BEAT-T3-EROTIC-SU-CAPITAL-LEVER',
            'BEAT-T3-EROTIC-SU-CHARM-SILENCE',
            'BEAT-T3-EROTIC-XNW-PRIVATE-GALLERY',
            'BEAT-T3-EROTIC-XNW-CHARM-TUG',
        )
        for bid in new_ids:
            self.assertIn(bid, by_id)
            self.assertEqual(by_id[bid]['category'], 'erotic_accident')
            self.assertTrue(by_id[bid].get('min_biz', 0) >= 30 or by_id[bid].get('min_charm', 0) >= 75)

        # Verify roll_director_beat enforces min_charm gate
        import random
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / 'txt文件').mkdir(parents=True, exist_ok=True)
            cfg_src = ROOT / 'txt文件/互动运行配置.json'
            if cfg_src.is_file():
                (tmp / 'txt文件/互动运行配置.json').write_text(cfg_src.read_text(encoding='utf-8'), encoding='utf-8')
            mini_cat = copy.deepcopy(cat)
            mini_cat['beats'] = [copy.deepcopy(by_id['BEAT-T3-EROTIC-SHEN-CHARM-GAZE'])]
            mini_cat['beats'][0]['weight'] = 100
            (tmp / 'txt文件/世界变故库.json').write_text(json.dumps(mini_cat, ensure_ascii=False), encoding='utf-8')

            st_low = self._base_state()
            st_low['panels']['系统宿主']['魅力'] = 70
            st_low['panels']['沈知韫'].update(好感=70, 羞耻=45, 欲望=40, 堕落=35)
            mem_low = save_store.render_memory_txt(st_low, save_store.default_layers())
            st_view = {
                'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': st_low['panels'],
                'intimate': st_low['intimate'], 'deployed_items': [],
            }
            for seed in range(25):
                r_low = sp.roll_director_beat(
                    tmp, st_view, mem_low, {'clock': {'day': 2, 'time': '21:00'}}, '周一',
                    rng=random.Random(seed),
                )
                self.assertNotEqual(r_low.get('event_id'), 'BEAT-T3-EROTIC-SHEN-CHARM-GAZE')
            # Raising charm to 88 unlocks BEAT-T3-EROTIC-SHEN-CHARM-GAZE
            st_hi = copy.deepcopy(st_low)
            st_hi['panels']['系统宿主']['魅力'] = 88
            mem_hi = save_store.render_memory_txt(st_hi, save_store.default_layers())
            st_view_hi = {
                'location': '徐家主宅', 'cast': ['沈知韫'], 'panels': st_hi['panels'],
                'intimate': st_hi['intimate'], 'deployed_items': [],
            }
            hit_hi = any(
                sp.roll_director_beat(
                    tmp, st_view_hi, mem_hi, {'clock': {'day': 2, 'time': '21:00'}}, '周一',
                    rng=random.Random(seed),
                ).get('event_id') == 'BEAT-T3-EROTIC-SHEN-CHARM-GAZE'
                for seed in range(80)
            )
            self.assertTrue(hit_hi, 'charm=88 必须能命中 min_charm=85 的新变故')

        # Frontend STAT_GUIDE copy fixes & zero forbidden emoji
        js_txt = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        self.assertNotIn('每次升阶同时永久奖主角 +1 魅力', js_txt)
        self.assertNotIn('60 可指出尺寸冲突，80 可拆谈费用', js_txt)
        self.assertIn('磁吸气场压阵（-3耐/+8）', js_txt)
        self.assertIn('前置天平押注大胜破防（+4）', js_txt)
        self.assertNotIn('⚡', js_txt)


if __name__ == '__main__':
    unittest.main(verbosity=2)

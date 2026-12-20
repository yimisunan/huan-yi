#!/usr/bin/env python3
"""Focused tests for P1 vitality upgrades (P1-1 sensory, P1-2 intimate console, P1-3 schedule radar & tactics)."""

from pathlib import Path
import re
import unittest

import interaction_runtime as ir
import save_store

REPO = Path(__file__).resolve().parents[2]


class P1VitalityTests(unittest.TestCase):
    def _base_bundle(self, *, passive_shen=0, passive_su=0, passive_wei=0, social_insight=False, pending_arrivals=None):
        st = save_store.default_state() if hasattr(save_store, 'default_state') else {}
        panels = {
            '系统宿主': {'体力': 80, '商业嗅觉': 30, '魅力': 70, '积分': 100, '经验值': 50},
            '沈知韫': {'好感': 60, '羞耻': 85, '堕落': 5, '被动': passive_shen, '体力': 90},
            '苏婉青': {'好感': 55, '羞耻': 80, '堕落': 5, '被动': passive_su, '体力': 90},
            '徐念薇': {'好感': 50, '羞耻': 85, '堕落': 5, '被动': passive_wei, '体力': 90},
        }
        st.update({
            'panels': panels,
            'mechanics': {'host_skills': ['social_insight'] if social_insight else []},
            'arrivals': {'pending': list(pending_arrivals or []), 'landed': []},
            'npc_mind': {
                '沈知韫': {'resentment': 25},
                '苏婉青': {'resentment': 12},
                '徐念薇': {'resentment': 0},
            },
        })
        return st

    def test_schedule_radar_workday_fog_and_clear_isolation(self):
        presence = {
            '沈知韫': {'location': '公司', 'reason': '密谈暗线机密'},
            '苏婉青': {'location': '市中心顶层公寓', 'reason': '居家'},
            '徐念薇': {'location': '大学', 'reason': '上课'},
        }
        clock = {'day': 1, 'time': '15:00'}

        # Fog mode: no passive >= 1, no social_insight
        fog_bundle = self._base_bundle()
        radar_fog = ir.build_schedule_radar(fog_bundle, presence, clock, '周二', '徐家主宅')
        self.assertIsNotNone(radar_fog)
        self.assertEqual(radar_fog['weekday'], '周二')
        self.assertEqual(radar_fog['current_time'], '15:00')
        self.assertEqual(len(radar_fog['slot_labels']), 4)
        by_name_fog = {h['name']: h for h in radar_fog['heroines']}
        self.assertEqual(by_name_fog['沈知韫']['clarity'], 'fog')
        self.assertIsNone(by_name_fog['沈知韫']['arriving_here_min'])
        self.assertTrue(by_name_fog['沈知韫']['arriving_soon'])
        self.assertEqual(by_name_fog['沈知韫']['next_shift']['reason'], '常规时段转场')
        self.assertIsNone(by_name_fog['沈知韫']['next_shift']['in_min'])
        # Ensure zero leakage of secret reason or hidden resentment
        raw_fog = str(radar_fog)
        self.assertNotIn('密谈暗线机密', raw_fog)
        self.assertNotIn('resentment', raw_fog)
        self.assertNotIn('发现几率', raw_fog)

        # Clear mode: passive >= 1 unlocks exact arrival & transition window
        clear_bundle = self._base_bundle(passive_shen=1, passive_su=1)
        radar_clear = ir.build_schedule_radar(clear_bundle, presence, clock, '周二', '徐家主宅')
        by_name_clear = {h['name']: h for h in radar_clear['heroines']}
        self.assertEqual(by_name_clear['沈知韫']['clarity'], 'clear')
        self.assertEqual(by_name_clear['沈知韫']['arriving_here_min'], 60)
        self.assertEqual(by_name_clear['苏婉青']['arriving_here_min'], 30)
        self.assertEqual(by_name_clear['沈知韫']['next_shift']['destination'], '徐家主宅')
        self.assertEqual(by_name_clear['沈知韫']['next_shift']['time'], '16:00')
        # Future slot (+1h = 16:00) shows Shen at main residence, Su at main residence, Wei at studio
        self.assertEqual(by_name_clear['沈知韫']['slots'][1]['location'], '徐家主宅')
        self.assertEqual(by_name_clear['苏婉青']['slots'][1]['location'], '徐家主宅')

    def test_schedule_radar_story_arrival_always_visible_even_in_fog(self):
        presence = {
            '沈知韫': {'location': '公司', 'reason': '工作'},
            '苏婉青': {'location': '市中心顶层公寓', 'reason': '居家'},
            '徐念薇': {'location': '工作室', 'reason': '画画'},
        }
        clock = {'day': 1, 'time': '20:00'}  # minute = 1200
        bundle = self._base_bundle(
            pending_arrivals=[{'who': '苏婉青', 'dest': '徐家主宅', 'eta': 1225, 'reason': '约好来送东西', 'source': 'story'}]
        )
        radar = ir.build_schedule_radar(bundle, presence, clock, '周四', '徐家主宅')
        by_name = {h['name']: h for h in radar['heroines']}
        self.assertEqual(by_name['苏婉青']['clarity'], 'fog')
        self.assertTrue(by_name['苏婉青']['story_arrival'])
        self.assertEqual(by_name['苏婉青']['arriving_here_min'], 25)

    def test_schedule_radar_excludes_xcy_from_solo_window_and_marks_copresent(self):
        presence = {
            '沈知韫': {'location': '公司', 'reason': '工作'},
            '苏婉青': {'location': '市中心顶层公寓', 'reason': '居家'},
            '徐念薇': {'location': '工作室', 'reason': '画画'},
            '徐承邺': {'location': '市中心顶层公寓', 'reason': '回返查岗'},
        }
        clock = {'day': 1, 'time': '14:00'}
        bundle = self._base_bundle(
            passive_su=1,
            pending_arrivals=[{'who': '沈知韫', 'dest': '公司', 'eta': 860, 'reason': '已在场', 'source': 'story'}],
        )
        radar = ir.build_schedule_radar(bundle, presence, clock, '周二', '公司')
        by_name = {h['name']: h for h in radar['heroines']}
        self.assertTrue(by_name['沈知韫']['co_present'])
        # Already co-present heroine must not emit redundant story arrival ETA
        self.assertFalse(by_name['沈知韫']['story_arrival'])
        self.assertIsNone(by_name['沈知韫']['arriving_here_min'])
        # Apartment has Xu Chengye present right now -> must NOT be advertised as a solo window at slot 0
        now_wins = [w for w in radar['opportunity_windows'] if w['is_now'] and w['location'] == '市中心顶层公寓']
        self.assertEqual(now_wins, [])

    def test_p1_synthesized_actions_never_misfire_travel_or_wardrobe_intents(self):
        # Representative outputs of P1-2 buildIntimateConsoleAction & P1-3 daily stance/stake clauses
        samples = [
            '（将手与注意力落在沈知韫的「唇舌与颈侧」，顺势轻牵颈间那枚「蕾丝颈环」将她微微拉近，以「悬停折磨」的节奏故意将刺激精准推到临界边缘却骤然放慢半拍，吊着她的呼吸不肯轻易给个痛快）“看着我。”',
            '（将手与注意力落在苏婉青的「腿根与足踝」，掌心隔着「黑色长筒丝袜」细腻的织物纹理缓缓游走摩挲，以「轻挑慢磨」的节奏指腹若有似无地绕着敏感边缘细碎打转，不急着深入，只一点点撩起她的湿热与轻颤）',
            '（将手与注意力落在徐念薇的「私密核心」，顺着「开档蕾丝底裤」预留的贴身缝隙直接探指轻触，以「强势压迫」的节奏稳稳扣住她的节奏毫不退让地加深力道与频率，强势主导这一拍的起伏直到她再难自持）',
            '顺着话题聊下去 （故意压近半步放缓语调，目光与语气都带着毫不掩饰的越界试探与压迫感）（顺势点出暗中掌握的「账目异常」细节向沈知韫试探施压，观察她的神色变化）',
            '轻声安抚她 （刻意收着分寸与语气，保持礼貌距离温和试探对方反应）',
        ]
        for text in samples:
            self.assertIsNone(ir.travel_intent(REPO, text, cast_here=['沈知韫', '苏婉青', '徐念薇']), f'False travel_intent on: {text}')

    def test_frontend_dom_and_js_hooks_present(self):
        html = (REPO / 'main_template.html').read_text(encoding='utf-8')
        js = (REPO / 'story_client.js').read_text(encoding='utf-8')
        css = (REPO / 'story_client.css').read_text(encoding='utf-8')

        for dom_id in ('id="intimateModeSwitch"', 'id="intimateConsoleDeck"', 'id="dailyTacticStrip"'):
            self.assertIn(dom_id, html)
        for fn in ('function hapticCue(', 'function setAudioSpatialProfile(', 'function renderIntimateConsole(', 'function renderDailyTacticStrip(', 'function submitDecisionOption('):
            self.assertIn(fn, js)
        for sel in ('.subtext-ruby.is-veiled', '.intimate-console-deck', '.daily-tactic-strip', '.schedule-radar-card'):
            self.assertIn(sel, css)
        # Ensure zero forbidden lightning emoji introduced
        self.assertNotIn('⚡', html)
        self.assertNotIn('⚡', js)
        # Ensure zero faux italic in CSS
        self.assertEqual(len(re.findall(r'\bitalic\b', css)), 0)
        # Guard against .deck-peek-btn::before escaping its containing block and hijacking decision deck clicks
        self.assertRegex(
            css,
            r'\.deck-peek-btn\s*\{[^}]*position:\s*relative',
            '.deck-peek-btn must declare position: relative so its ::before touch expansion stays scoped',
        )


if __name__ == '__main__':
    unittest.main()

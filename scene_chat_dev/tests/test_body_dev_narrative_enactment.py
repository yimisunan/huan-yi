#!/usr/bin/env python3
"""Regression tests verifying body development & sensitive zone enactment in Stage 1 Zone 2."""

import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store
import story_compiler as sc


def _save_state_to_view(st, cast, location):
    view = copy.deepcopy(st)
    view['location'] = location
    view['cast'] = list(cast)
    # Convert save_state['panels'] dict into the list-of-panel-lines format consumed by story_compiler
    if isinstance(view.get('panels'), dict):
        panel_rows = []
        for pname, pstats in view['panels'].items():
            if isinstance(pstats, dict):
                parts = ' | '.join(f'{k} {v}' for k, v in pstats.items())
                panel_rows.append(f'[{pname}] {parts}')
        view['panels'] = panel_rows
    return view


def _base_save_state(cast=None, location='徐家主宅', body_dev=None, intimate_active=False):
    st = save_store.default_state()
    cast_list = list(cast or ['沈知韫'])
    st['presence']['徐志北']['location'] = location
    for h in save_store.HEROINES:
        if h in cast_list:
            st['presence'][h]['location'] = location
        elif st['presence'][h]['location'] == location:
            st['presence'][h]['location'] = '公司' if location != '公司' else '大学'
    st['intimate']['scene_active'] = intimate_active
    st['intimate']['present_actors'] = list(cast_list)
    if body_dev:
        for h, zmap in body_dev.items():
            for z, val in zmap.items():
                st['intimate']['body_dev'][h][z] = val
    return st


def _call_delta(view_state, player_input, *, selected=None):
    raw = sc.build_user_delta(
        ROOT,
        view_state,
        {'text': ''},
        [],
        [],
        player_input,
        selected,
        None,
        '',
        {'kind': 'action'},
        {'clock': {'day': 2, 'time': '20:30'}},
        '',
        include_full_anchor=True,
        mode='dual_stream_v2',
    )
    return json.loads(raw)


class BodyDevNarrativeEnactmentTests(unittest.TestCase):
    def test_narrative_json_is_valid_and_contains_tiered_rules(self):
        raw = json.loads((ROOT / 'txt文件' / '知识库' / '叙事判断.json').read_text(encoding='utf-8'))
        entries = raw.get('data', {}).get('entries') or raw.get('entries') or []
        intl_entry = next((e for e in entries if 'narrative.intimate' in str(e.get('content', ''))), None)
        self.assertIsNotNone(intl_entry)
        content = intl_entry['content']
        self.assertIn('禁忌亵渎与双重撕裂', content)
        self.assertIn('触感写实与衣着阻力', content)
        self.assertIn('边喘边说与三阶声息递进', content)
        self.assertIn('L1 压抑漏气', content)
        self.assertIn('L2 边喘边说', content)
        self.assertIn('L3 娇喘破碎', content)
        self.assertIn('主权与收束边界', content)

    def test_qualitative_brief_renders_concrete_tier_cues_and_signature_contrast(self):
        st = _base_save_state(
            cast=['沈知韫'],
            body_dev={'沈知韫': {'foot': 58, 'chest': 24}},
        )
        view = _save_state_to_view(st, ['沈知韫'], '徐家主宅')
        # Physical turn surfaces signature contrast without leaking raw body_dev numbers or tier jargon.
        brief = sc.compile_state_qualitative_brief(view, memory_text='', text='她黑丝足弓被掌心揉捏')
        self.assertIn('个人敏感差异（仅相关接触时参考）：足踝与足弓', brief)
        self.assertIn('接触敏感反应：', brief)
        self.assertNotIn('招牌', brief)
        self.assertNotIn('玉足', brief)
        self.assertNotIn('身体敏感记忆', brief)
        self.assertNotIn('58', brief)
        self.assertNotIn('24', brief)
        self.assertEqual(ic.body_dev_level(58), 2)
        self.assertEqual(ic.BODY_DEV_LEVEL_LABELS[2], '熟稔沉溺')
        self.assertEqual(ic.body_dev_level(24), 1)
        self.assertEqual(ic.BODY_DEV_LEVEL_LABELS[1], '敏感初开')

        # Calm daily turn stays free of body_dev guidance blocks
        brief_daily = sc.compile_state_qualitative_brief(view, memory_text='')
        self.assertNotIn('个人敏感差异', brief_daily)
        self.assertNotIn('身体敏感记忆', brief_daily)

        # Zero development produces no bloated body_dev block in calm daily state
        st_zero = _base_save_state(cast=['沈知韫'], intimate_active=False)
        view_zero = _save_state_to_view(st_zero, ['沈知韫'], '徐家主宅')
        brief_zero = sc.compile_state_qualitative_brief(view_zero, memory_text='')
        self.assertNotIn('身体敏感记忆', brief_zero)
        self.assertNotIn('个人敏感差异', brief_zero)

    def test_targeted_zone_detection_precision_and_no_false_hand_hit(self):
        self.assertEqual(sc._detect_targeted_body_zones('顺手拿起手机回条消息，准备动手吃晚饭'), [])
        self.assertIn('foot', sc._detect_targeted_body_zones('蹲下来替她褪去高跟鞋，指腹慢揉黑丝足弓'))
        self.assertIn('chest', sc._detect_targeted_body_zones('掌心隔着蕾丝贴上她饱满胸口轻揉'))
        self.assertIn('hand', sc._detect_targeted_body_zones('拉住她的纤手十指相扣，指腹摩挲腕骨'))
        self.assertIn('oral', sc._detect_targeted_body_zones('俯身吻住她微颤的唇瓣'))
        self.assertIn('core', sc._detect_targeted_body_zones('指尖隔着底裤轻蹭湿热的腿心'))

    def test_delta_triggers_sensitivity_reaction_and_daily_undertow_and_gaze_weighting(self):
        # Case 1: Direct physical touch loads the intimate craft guide and surfaces signature sensitivity difference.
        st = _base_save_state(
            cast=['沈知韫'],
            body_dev={'沈知韫': {'foot': 85, 'chest': 55}},
            intimate_active=False,
        )
        view = _save_state_to_view(st, ['沈知韫'], '徐家主宅')
        delta_hit = _call_delta(view, '蹲下身隔着黑丝揉捏她的足弓')
        self.assertIn('intimate_craft_guide', delta_hit)
        self.assertIn('边喘边说与三阶声息递进', delta_hit['intimate_craft_guide'])
        self.assertIn('个人敏感差异（仅相关接触时参考）：足踝与足弓', delta_hit['qualitative_state'])
        self.assertNotIn('玉足', delta_hit['qualitative_state'])
        self.assertNotIn('招牌', delta_hit['qualitative_state'])
        self.assertNotIn('body_sensitivity_trigger', delta_hit)

        # Case 2: Everyday conversation (no touch) stays free of intimate guide / sensitivity guidance.
        st_daily = _base_save_state(
            cast=['沈知韫'],
            body_dev={'沈知韫': {'chest': 62}},
            intimate_active=False,
        )
        view_daily = _save_state_to_view(st_daily, ['沈知韫'], '徐家主宅')
        delta_daily = _call_delta(view_daily, '把季度财报递给她，顺口问起下周董事会安排')
        self.assertNotIn('intimate_craft_guide', delta_daily)
        self.assertNotIn('body_sensitivity_trigger', delta_daily)
        self.assertNotIn('个人敏感差异', delta_daily['qualitative_state'])
        self.assertEqual(ic.body_dev_level(62), 2)
        self.assertEqual(ic.BODY_DEV_LEVEL_LABELS[2], '熟稔沉溺')

    def test_one_shot_level_up_breakthrough_echo_and_clear(self):
        st = _base_save_state(
            cast=['苏婉青'],
            location='市中心顶层公寓',
            body_dev={'苏婉青': {'chest': 48}},
            intimate_active=True,
        )
        # Turn 1: chest gains +5 (+4 * 1.35 signature = 5) -> 53, crosses Lv.1 -> Lv.2!
        ic.advance_intimate_state(
            st,
            scene_state={'intimate_active': True, 'body_acts': {'苏婉青': ['chest']}},
            prose_text='你隔着柔软睡裙反复揉捏她饱满的双乳',
            events={'shame_events': {'苏婉青': ['C烈度_中度']}},
            category='C',
            body_acts={'苏婉青': ['chest']},
        )
        jl = st['intimate'].get('just_leveled_body_dev') or []
        self.assertEqual(len(jl), 1)
        self.assertEqual(jl[0]['heroine'], '苏婉青')
        self.assertEqual(jl[0]['zone'], 'chest')
        self.assertEqual(jl[0]['old_level'], 1)
        self.assertEqual(jl[0]['new_level'], 2)

        # normalize_state preserves just_leveled_body_dev cleanly
        norm = save_store.normalize_state(copy.deepcopy(st))
        self.assertEqual(len(norm['intimate'].get('just_leveled_body_dev') or []), 1)

        # Next turn delta surfaces one-shot breakthrough echo
        view_next = _save_state_to_view(norm, ['苏婉青'], '市中心顶层公寓')
        delta_next = _call_delta(view_next, '凑近她耳边低声说话')
        self.assertIn('body_dev_breakthrough', delta_next)
        self.assertIn('苏婉青的锁骨与胸口', delta_next['body_dev_breakthrough'])
        self.assertNotIn('胸乳敏感程度变为', delta_next['body_dev_breakthrough'])

        # Subsequent turn with no level-up clears just_leveled_body_dev (strictly one-shot)
        ic.advance_intimate_state(
            st,
            scene_state={'intimate_active': False},
            prose_text='安静喝茶聊了几句家常',
            events={},
            category='A',
            body_acts={},
        )
        self.assertEqual(st['intimate'].get('just_leveled_body_dev'), [])

    def test_zone0_zone1_kv_cache_and_stage2_12k_budget_invariant(self):
        st_a = _save_state_to_view(_base_save_state(cast=['沈知韫'], body_dev={'沈知韫': {'foot': 0}}), ['沈知韫'], '徐家主宅')
        st_b = _save_state_to_view(_base_save_state(cast=['沈知韫'], body_dev={'沈知韫': {'foot': 95, 'chest': 80}}), ['沈知韫'], '徐家主宅')
        z0_a = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z0_b = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        self.assertEqual(z0_a, z0_b)
        z1_a = sc.build_zone1_scene(ROOT, st_a, ['沈知韫'], (), memory_text='', mode='dual_stream_v2')
        z1_b = sc.build_zone1_scene(ROOT, st_b, ['沈知韫'], (), memory_text='', mode='dual_stream_v2')
        self.assertEqual(z1_a, z1_b)
        spec = sc.build_settlement_spec(
            ROOT, st_b, {'text': ''}, '轻声说话', None, None, '',
            {'kind': 'action'}, {'clock': {'day': 2, 'time': '20:30'}}, '', {}, {}, None,
        )
        self.assertLess(len(spec['system_prompt']), 12000)


if __name__ == '__main__':
    unittest.main()

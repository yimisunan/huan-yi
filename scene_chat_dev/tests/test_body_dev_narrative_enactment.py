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
        self.assertIn('body_sensitivity_trigger', content)
        self.assertIn('body_memory_undertow', content)
        self.assertIn('条件反射先于理智', content)
        self.assertIn('一触即溃', content)

    def test_qualitative_brief_renders_concrete_tier_cues_and_signature_contrast(self):
        st = _base_save_state(
            cast=['沈知韫'],
            body_dev={'沈知韫': {'foot': 58, 'chest': 24}},
        )
        view = _save_state_to_view(st, ['沈知韫'], '徐家主宅')
        brief = sc.compile_state_qualitative_brief(view, memory_text='')
        self.assertIn('身体敏感记忆(招牌=玉足)', brief)
        self.assertIn('玉足★[熟稔沉溺]', brief)
        self.assertIn('脚趾猛蜷', brief)
        self.assertIn('掌权长辈越端着冷傲仪态', brief)
        self.assertIn('胸乳[敏感初开]', brief)
        self.assertIn('乳尖很快发硬发烫', brief)

        # Zero development produces no bloated body_dev block in calm daily state
        st_zero = _base_save_state(cast=['沈知韫'], intimate_active=False)
        view_zero = _save_state_to_view(st_zero, ['沈知韫'], '徐家主宅')
        brief_zero = sc.compile_state_qualitative_brief(view_zero, memory_text='')
        self.assertNotIn('身体敏感记忆', brief_zero)

    def test_targeted_zone_detection_precision_and_no_false_hand_hit(self):
        self.assertEqual(sc._detect_targeted_body_zones('顺手拿起手机回条消息，准备动手吃晚饭'), [])
        self.assertIn('foot', sc._detect_targeted_body_zones('蹲下来替她褪去高跟鞋，指腹慢揉黑丝足弓'))
        self.assertIn('chest', sc._detect_targeted_body_zones('掌心隔着蕾丝贴上她饱满胸口轻揉'))
        self.assertIn('hand', sc._detect_targeted_body_zones('拉住她的纤手十指相扣，指腹摩挲腕骨'))
        self.assertIn('oral', sc._detect_targeted_body_zones('俯身吻住她微颤的唇瓣'))
        self.assertIn('core', sc._detect_targeted_body_zones('指尖隔着底裤轻蹭湿热的腿心'))

    def test_delta_triggers_sensitivity_reaction_and_daily_undertow_and_gaze_weighting(self):
        # Case 1: Player directly touches Shen Zhiyun's Lv.3 developed foot -> mandatory trigger + sensual lock
        st = _base_save_state(
            cast=['沈知韫'],
            body_dev={'沈知韫': {'foot': 85, 'chest': 55}},
            intimate_active=False,
        )
        view = _save_state_to_view(st, ['沈知韫'], '徐家主宅')
        delta_hit = _call_delta(view, '蹲下身捏住她的黑丝脚踝，拇指顺着足弓缓缓按揉')
        self.assertIn('body_sensitivity_trigger', delta_hit)
        self.assertIn('沈知韫·玉足[★招牌敏感带/彻底开发]', delta_hit['body_sensitivity_trigger'])
        self.assertIn('一触即溃级质变', delta_hit['body_sensitivity_trigger'])
        self.assertIn('sensual_pacing_lock', delta_hit)
        # Chest is still Lv.2 and untouched this turn -> daily undertow covers it
        self.assertIn('body_memory_undertow', delta_hit)
        self.assertIn('沈知韫的胸乳已达「熟稔沉溺」', delta_hit['body_memory_undertow'])

        # Case 2: Everyday conversation (no touch) with Lv.2 custom-developed chest -> restrained daily undertow + gaze anchor reflects chest!
        st_daily = _base_save_state(
            cast=['沈知韫'],
            body_dev={'沈知韫': {'chest': 62}},
            intimate_active=False,
        )
        view_daily = _save_state_to_view(st_daily, ['沈知韫'], '徐家主宅')
        delta_daily = _call_delta(view_daily, '把季度财报递给她，顺口问起下周董事会安排')
        self.assertNotIn('body_sensitivity_trigger', delta_daily)
        self.assertIn('body_memory_undertow', delta_daily)
        self.assertIn('沈知韫的胸乳已达「熟稔沉溺」', delta_daily['body_memory_undertow'])
        self.assertIn('段末B/C选项可顺势留出借沈知韫的胸乳弱点试探', delta_daily['body_memory_undertow'])
        self.assertIn('饱满胸线', delta_daily['pov_gaze_anchor'])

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
            prose_text='隔着柔软睡裙反复揉捏她饱满的胸乳',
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
        self.assertIn('苏婉青的胸乳刚破阶步入「熟稔沉溺」', delta_next['body_dev_breakthrough'])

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

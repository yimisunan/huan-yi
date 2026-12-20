import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agy_story_worker as worker
import injection_core as ic
import save_store
import story_compiler as sc


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _sample_view_state():
    st = save_store.default_state()
    st['presence']['徐志北']['location'] = '市中心顶层公寓'
    st['presence']['苏婉青']['location'] = '市中心顶层公寓'
    st['intimate']['sub_location'] = '市中心顶层公寓·主卧大床'
    st['intimate']['privacy'] = 'locked_private'
    st['intimate']['present_actors'] = ['苏婉青']
    st['panels']['系统宿主']['体力'] = 88
    st['panels']['系统宿主']['魅力'] = 95
    st['panels']['系统宿主']['商业嗅觉'] = 100
    st['items']['active'] = [
        {
            'id': 'ITEM-043',
            'name': '渊息恒流黑曜怀表',
            'type': '永久性',
            'category': 'covert',
            'grade': 'T4',
            'usage_mode': 'reusable_tool',
            'quantity': 1,
            'status': '仓库中',
            'location': '随身',
            'desc': '古董铂金镂空怀表，拨动引动深渊潮汐循环',
            'system_effect': 'host_vital:35:L2:体内深渊潮汐恒流，拓宽宿主体力上限并减免日常与亲密耐力消耗',
            'giftable': False,
        },
        {
            'id': 'ITEM-044',
            'name': '瑞士冷萃芦荟积雪草急护凝胶',
            'type': '临时性（消耗品）',
            'category': 'daily',
            'grade': 'T2',
            'usage_mode': 'consumable_target',
            'quantity': 1,
            'status': '仓库中',
            'location': '随身',
            'desc': '纯天然冷萃修护凝胶，瞬间退红止痛',
            'system_effect': 'buff:冷萃急护镇痛:3:L2:medical:actor:即刻降温退红并舒缓烫伤处灼热刺痛',
            'giftable': False,
        },
    ]
    st['items']['delivered'] = [
        {
            'id': 'ITEM-050',
            'name': '渊织·暖脉承息腰封',
            'target': '苏婉青',
            'system_effect': 'aura:暖脉:L2:贴身佩戴时腰腹恒温如暖玉',
            'status': '已交付',
        }
    ]
    owned_waist = ic.add_owned_wardrobe_item(st, '苏婉青', st['items']['delivered'][0])
    ic.equip_wardrobe_item(st, '苏婉青', owned_waist['id'])
    ic.upsert_state_buff(
        st, 'host', '系统宿主',
        {'name': '因果代行', 'domain': 'proxy', 'tier': 'L3', 'turns': 3, 'effect': '异貌人类替身现世履职'},
        clock={'day': 3, 'time': '11:30'},
    )
    ic.upsert_state_buff(
        st, 'zone', '市中心顶层公寓',
        {'name': '玄铁静界', 'domain': 'stealth', 'tier': 'L3', 'turns': 2, 'location': '市中心顶层公寓', 'sub_location': '主卧大床', 'effect': '室内声息彻底隔绝'},
        clock={'day': 3, 'time': '11:30'},
    )
    ic.upsert_state_buff(
        st, 'zone', '徐家主宅',
        {'name': '远房禁制', 'domain': 'stealth', 'tier': 'L2', 'turns': 3, 'location': '徐家主宅', 'sub_location': '我的私人书房', 'effect': '书房隔音'},
        clock={'day': 3, 'time': '10:00'},
    )
    ic.upsert_state_buff(
        st, 'actor', '苏婉青',
        {'name': '冷萃急护镇痛', 'domain': 'medical', 'tier': 'L2', 'turns': 2, 'effect': '即刻降温退红止痛'},
        clock={'day': 3, 'time': '11:30'},
    )
    st['just_expired_buffs'] = [
        {'scope': 'actor', 'target': '苏婉青', 'name': '归声覆目', 'domain': 'stealth', 'effect': '视觉全屏蔽与声纹替律'}
    ]

    host_prof = save_store.compute_host_stamina_profile(st)
    aura_det = ic.collect_passive_aura_detail(
        st, active_cast=['苏婉青'], location='市中心顶层公寓', sub_location='市中心顶层公寓·主卧大床',
    )
    mem_txt = save_store.render_memory_txt(st, save_store.default_memory_store('', prologue_active=False))
    panel_lines = [ln for ln in mem_txt.splitlines() if ln.startswith('[')]
    view_state = {
        'location': '市中心顶层公寓',
        'cast': ['苏婉青'],
        'presence': st['presence'],
        'panels': panel_lines,
        'items': st['items']['active'],
        'deployed_items': st['items']['deployed'],
        'delivered_items': st['items']['delivered'],
        'intimate': st['intimate'],
        'mechanics': st['mechanics'],
        'npc_mind': st['npc_mind'],
        'counters': st['counters'],
        'micro_states': st['micro_states'],
        'buffs': st['buffs']['actors'],
        'host_buffs': st['buffs']['host'],
        'zone_buffs': [
            z for z in st['buffs']['zones']
            if ic.zone_matches_scene(z, '市中心顶层公寓', '市中心顶层公寓·主卧大床')
        ],
        'just_expired_buffs': st['just_expired_buffs'],
        'effective_auras': aura_det['items'],
        'suspended_auras': aura_det['suspended'],
        'progression': {
            'host_laws': host_prof['laws'],
            'stamina_max': host_prof['stamina_max'],
            'endure_level': host_prof['endure_level'],
        },
        'tasks': st['tasks'],
        'intel': st['intel'],
    }
    return view_state, mem_txt


class CompilerAndWorkerV3Tests(unittest.TestCase):
    def test_main_model_brief_exposes_host_laws_three_scopes_and_expired_notice(self):
        self.assertFalse(hasattr(sc, '_parse_buffs_inline'))
        view_state, mem_txt = _sample_view_state()
        brief = sc.compile_state_qualitative_brief(view_state, mem_txt)

        # 1. Host permanent law exposed directly
        self.assertIn('宿主随身常驻体能法则', brief)
        self.assertIn('渊息恒流黑曜怀表', brief)
        # 2. Host active buff exposed
        self.assertIn('宿主当前生效持续法则', brief)
        self.assertIn('因果代行[代行]', brief)
        # 3. Current room zone buff exposed; other building's zone buff excluded
        self.assertIn('当前房间生效环境法则', brief)
        self.assertIn('玄铁静界[潜行]', brief)
        self.assertNotIn('远房禁制', brief)
        # 4. Actor buff carries domain label [医疗] (not aphrodisiac!)
        self.assertIn('冷萃急护镇痛[医疗]', brief)
        # 5. One-shot just_expired_buffs exposed
        self.assertIn('本轮刚刚消退的状态', brief)
        self.assertIn('归声覆目', brief)
        # 6. Single-source effective_auras exposed
        self.assertIn('渊织·暖脉承息腰封', brief)
        # 7. humanize_item_effect uses domain-aware prefix for medical 7-part buff
        hum = sc.humanize_item_effect('buff:冷萃急护镇痛:3:L2:medical:actor:即刻降温退红止痛')
        self.assertIn('医疗舒缓·冷萃急护镇痛', hum)
        self.assertNotIn('进阶催化', hum)

    def test_zone0_and_zone1_kv_prefix_cache_invariant_to_dynamic_v3_buffs(self):
        view_a, mem_a = _sample_view_state()
        view_b = copy.deepcopy(view_a)
        view_b['host_buffs'] = []
        view_b['zone_buffs'] = []
        view_b['just_expired_buffs'] = []
        view_b['progression']['host_laws'] = []

        z0_a = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z0_b = sc.build_zone0_global(ROOT, mode='dual_stream_v2')
        z1_a = sc.build_zone1_scene(ROOT, view_a, ['苏婉青'], (), memory_text=mem_a, mode='dual_stream_v2')
        z1_b = sc.build_zone1_scene(ROOT, view_b, ['苏婉青'], (), memory_text=mem_a, mode='dual_stream_v2')

        self.assertEqual(_sha(z0_a), _sha(z0_b))
        self.assertEqual(_sha(z1_a), _sha(z1_b))

    def test_held_items_guard_exempts_permanent_host_law_items(self):
        view_state, mem_txt = _sample_view_state()
        # Only passive host law item in inventory -> held_items_guard should NOT be emitted!
        only_law_state = copy.deepcopy(view_state)
        only_law_state['items'] = [view_state['items'][0]]
        delta_only = json.loads(sc.build_user_delta(
            ROOT, only_law_state, {'text': ''}, [], [], '轻声和她聊两句', None, None, '',
            {'kind': 'action'}, {'clock': {'day': 3, 'time': '11:50'}}, mem_txt,
            include_full_anchor=True, mode='dual_stream_v2',
        ))
        self.assertNotIn('held_items_guard', delta_only)

        # Mixed inventory -> guard mentions passive host law exemption
        delta_mixed = json.loads(sc.build_user_delta(
            ROOT, view_state, {'text': ''}, [], [], '轻声和她聊两句', None, None, '',
            {'kind': 'action'}, {'clock': {'day': 3, 'time': '11:50'}}, mem_txt,
            include_full_anchor=True, mode='dual_stream_v2',
        ))
        self.assertIn('除已贴身自然生效的常驻宿主法则器物外', delta_mixed.get('held_items_guard', ''))

    def test_stage2_payload_slimming_and_v3_contract(self):
        view_state, mem_txt = _sample_view_state()
        # Stress with 25 inventory items and 55 active anchors
        for i in range(23):
            view_state['items'].append({
                'id': f'ITEM-{100 + i:03d}',
                'name': f'测试闲置道具{i}',
                'quantity': 1,
                'usage_mode': 'gift',
                'giftable': True,
                'desc': '一段很长的无关闲置道具描述文本，正常情况下不应该塞满副模型输入预算' * 2,
                'fields': {'当前状态': '仓库中', '描述': '很长的闲置描述文本'},
            })
        ms = save_store.default_memory_store('', prologue_active=False)
        for i in range(55):
            ms['anchors'].append({
                'id': f'A-{i + 1:03d}',
                'kind': 'clue' if i == 0 else 'milestone',
                'day': 1 if i == 0 else 3,
                'topic_key': '红签并购案' if i == 0 else '',
                'keywords': ['红签并购', '7天豁免'] if i == 0 else [f'杂项{i}'],
                'entities': ['徐志北', '沈知韫'] if i == 0 else ['徐志北', '苏婉青'],
                'known_by': ['徐志北', '沈知韫'] if i == 0 else ['徐志北', '苏婉青'],
                'status': 'active',
                'importance': 4,
                'text': '红签并购案附注第三条不可抗力豁免期缩至7天' if i == 0 else f'第3日公寓闲聊细节锚点{i}，较长的描述文本用于模拟长期膨胀存档状态。',
            })
        mv = save_store.retrieve_memory_view(
            ms, query='红签并购案 7天豁免', cast=['苏婉青'],
            present_actors=['徐志北', '苏婉青'], location='市中心顶层公寓',
        )
        spec = sc.build_settlement_spec(
            ROOT, view_state, {'text': ''}, '聊起红签并购案和今晚安排', None, None, '',
            {'kind': 'action'}, {'clock': {'day': 3, 'time': '11:55'}}, mem_txt,
            {'kind': 'action', 'conditions_required': True, 'intimate_mode': False},
            {}, None, memory_view=mv,
        )
        sys_p = spec['system_prompt']
        uctx = spec['user_context']
        self.assertIn('supersede', sys_p)
        self.assertIn('严禁填女主名', sys_p)
        self.assertIn('禁增basis等未知键', sys_p)
        self.assertLess(len(sys_p), 12000, f'Stage 2 system_prompt exceeded 12k cap: {len(sys_p)}')
        self.assertIn('系统宿主', uctx['active_buffs'])
        self.assertIn('房间环境', uctx['active_buffs'])
        self.assertIn('苏婉青', uctx['active_buffs'])
        self.assertLessEqual(len(uctx['memory_store_context']['active_anchors']), 18)
        self.assertTrue(any('A-001' in a for a in uctx['memory_store_context']['active_anchors']))
        # Untouched items in >6 inventory drop verbose 'hint'
        untouched = [it for it in uctx['items'] if it.get('id') == 'ITEM-105']
        self.assertEqual(len(untouched), 1)
        self.assertNotIn('hint', untouched[0])
        payload_chars = len(json.dumps(uctx, ensure_ascii=False))
        self.assertLess(payload_chars, 13000, f'Stage 2 user_context still too bloated: {payload_chars} chars')

    def test_worker_retry_strategy_steps_down_thinking_on_timeout_and_starvation(self):
        # Attempt 1 with thinking on -> stays enabled, safe cap >= 12288
        t1, m1, sd1 = worker.resolve_settlement_retry_strategy(
            'on', 1, '', base_max_tokens=4096, model_id='deepseek-v4.1-flash-1017',
        )
        self.assertTrue(t1)
        self.assertFalse(sd1)
        self.assertGreaterEqual(m1, 12288)

        # Attempt 2 after read timeout -> automatically steps down thinking to False!
        t2, m2, sd2 = worker.resolve_settlement_retry_strategy(
            'on', 2, 'The read operation timed out', base_max_tokens=4096, model_id='deepseek-v4.1-flash-1017',
        )
        self.assertFalse(t2)
        self.assertTrue(sd2)
        self.assertGreaterEqual(m2, 8192)

        # Attempt 2 after output token limit starvation -> steps down thinking to False!
        t3, m3, sd3 = worker.resolve_settlement_retry_strategy(
            'auto', 2, 'upstream reached the output token limit without response content',
            base_max_tokens=4096, model_id='deepseek-r1',
        )
        self.assertFalse(t3)
        self.assertTrue(sd3)
        self.assertGreaterEqual(m3, 12288)

        # Attempt 2 after normal validation error (NOT timeout/budget) -> auto mode keeps thinking ON for careful fix
        t4, _, sd4 = worker.resolve_settlement_retry_strategy(
            'auto', 2, 'checks: 未知键=[basis]', base_max_tokens=4096, model_id='gemini-4-hydrogen',
        )
        self.assertTrue(t4)
        self.assertFalse(sd4)


if __name__ == '__main__':
    unittest.main()

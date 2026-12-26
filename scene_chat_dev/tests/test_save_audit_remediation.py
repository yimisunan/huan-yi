"""Regression tests for save-audit root-cause fixes across engine, memory, items, and prompts."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import round_runtime as rr
import save_store
import story_compiler as sc
import story_progression as sp


class SaveAuditRemediationTests(unittest.TestCase):
    def test_01_wearable_aura_slot_mutual_exclusion(self):
        """Delivered wearables stay suspended until equipped; equipped wardrobe auras keep per-slot mutual exclusion."""
        state = save_store.default_state()
        state['presence']['徐志北'] = {'location': '公司', 'reason': '测试'}
        state['presence']['沈知韫'] = {'location': '公司', 'reason': '上班'}
        # Delivered list stores newest first
        delivered = [
            {
                'id': 'ITEM-035',
                'name': '法式真丝蕾丝无痕底裤',
                'target': '沈知韫',
                'location': '公司',
                'system_effect': 'aura:贴肤暗韵:L1:轻柔包裹下藏起私密余温，外在依旧端肃自持',
            },
            {
                'id': 'ITEM-031',
                'name': '暗纹温香蕾丝底裤（深渊织物）',
                'target': '沈知韫',
                'location': '公司',
                'system_effect': 'aura:贴身酥麻暖韵:L1:贴肤穿着时持续泛起温热酥麻暗流',
            },
            {
                'id': 'ITEM-036',
                'name': '暗纹超薄黑丝礼盒',
                'target': '沈知韫',
                'location': '公司',
                'system_effect': 'aura:丝韵缠绕:L2:贴肤丝滑暗韵令脚踝与双腿愈发敏感',
            },
        ]
        state['items']['delivered'] = [dict(x) for x in delivered]

        # All wearable delivered items are suspended (not active) until actually equipped in wardrobe.
        detail = ic.collect_passive_aura_detail(state, active_cast=['沈知韫'], location='公司')
        self.assertEqual(detail['levels'], {})
        self.assertEqual(len(detail['suspended']), 3)
        for susp in detail['suspended']:
            self.assertEqual(susp['reason'], '已收下，尚未穿用')

        # Equip old panties + stockings into wardrobe: distinct slots coexist (L2 dominates levels)
        old_panties = ic.add_owned_wardrobe_item(state, '沈知韫', next(x for x in delivered if x['id'] == 'ITEM-031'))
        stockings = ic.add_owned_wardrobe_item(state, '沈知韫', next(x for x in delivered if x['id'] == 'ITEM-036'))
        ic.equip_wardrobe_item(state, '沈知韫', old_panties['id'])
        ic.equip_wardrobe_item(state, '沈知韫', stockings['id'])
        levels, sources = ic.collect_passive_aura_map(state, active_cast=['沈知韫'], location='公司')
        self.assertEqual(levels.get('沈知韫'), 2)
        szy_srcs = sources.get('沈知韫') or []
        self.assertTrue(any('暗纹温香蕾丝底裤' in s for s in szy_srcs))
        self.assertTrue(any('暗纹超薄黑丝礼盒' in s for s in szy_srcs))

        # Equipping newest same-slot panties replaces older panties; stockings slot still coexists.
        new_panties = ic.add_owned_wardrobe_item(state, '沈知韫', next(x for x in delivered if x['id'] == 'ITEM-035'))
        replaced = ic.equip_wardrobe_item(state, '沈知韫', new_panties['id'])
        self.assertIn('暗纹温香蕾丝底裤（深渊织物）', replaced['replaced'])
        levels, sources = ic.collect_passive_aura_map(state, active_cast=['沈知韫'], location='公司')
        self.assertEqual(levels.get('沈知韫'), 2)
        szy_srcs = sources.get('沈知韫') or []
        self.assertTrue(any('法式真丝蕾丝无痕底裤' in s for s in szy_srcs))
        self.assertFalse(any('暗纹温香蕾丝底裤' in s for s in szy_srcs), f'Old panties aura leaked: {szy_srcs}')
        self.assertTrue(any('暗纹超薄黑丝礼盒' in s for s in szy_srcs))

        # Single-source detail surfaces equipped wardrobe auras and skips the superseded delivered entry
        detail = ic.collect_passive_aura_detail(state, active_cast=['沈知韫'], location='公司')
        self.assertEqual(
            {(it['name'], it['level']) for it in detail['items'] if it.get('kind') == 'wardrobe_aura'},
            {('暗纹超薄黑丝礼盒', 2), ('法式真丝蕾丝无痕底裤', 1)},
        )

        # Mirror check in story_compiler Zone 2 view collector: equipped wardrobe auras are now
        # wired into Stage 1/2 auras with exact per-slot mutual exclusion; the superseded panties
        # must never leak through either wardrobe_aura or the delivered_items fallback.
        v_levels, v_cues, v_per_char = sc._collect_view_passive_auras(
            {'world': {'delivered_items': state['items']['delivered'], 'location': '公司', 'intimate': state['intimate']}},
            ['沈知韫'],
            location='公司',
        )
        self.assertEqual(v_levels.get('沈知韫'), 2)
        self.assertTrue(any('法式真丝蕾丝无痕底裤' in c for c in v_cues))
        self.assertTrue(any('暗纹超薄黑丝礼盒' in c for c in v_cues))
        self.assertFalse(any('暗纹温香蕾丝底裤' in c for c in v_cues), f'Superseded panties aura leaked: {v_cues}')
        self.assertEqual(
            set(v_per_char.get('沈知韫') or ()),
            {'法式真丝蕾丝无痕底裤(穿戴L1)', '暗纹超薄黑丝礼盒(穿戴L2)'},
        )

    def test_02_keepsake_owner_aware_default_and_display_dedup(self):
        """taken_intimate defaults to owner_aware=True; stolen stays False; display name avoids duplicate owner prefix."""
        ks_taken = save_store.normalize_keepsake_dict({
            'owner': '沈知韫',
            'name': '沈知韫湿透的深色真丝内裤',
            'kind': 'panties',
            'method': 'taken_intimate',
        }, fallback_id='KS-002')
        self.assertTrue(ks_taken['owner_aware'])

        ks_stolen = save_store.normalize_keepsake_dict({
            'owner': '沈知韫',
            'name': '温热破黑丝',
            'kind': 'stockings',
            'method': 'stolen',
        }, fallback_id='KS-001')
        self.assertFalse(ks_stolen['owner_aware'])

        ks_explicit_false = save_store.normalize_keepsake_dict({
            'owner': '沈知韫',
            'name': '超薄黑丝',
            'kind': 'stockings',
            'method': 'taken_intimate',
            'owner_aware': False,
        }, fallback_id='KS-003')
        self.assertFalse(ks_explicit_false['owner_aware'])

        self.assertEqual(
            save_store.format_keepsake_display_name('沈知韫', '沈知韫湿透的深色真丝内裤'),
            '沈知韫湿透的深色真丝内裤',
        )
        self.assertEqual(
            save_store.format_keepsake_display_name('沈知韫', '温热破黑丝'),
            '沈知韫的温热破黑丝',
        )

    def test_03_pending_buffer_sub_location_and_anchor_known_by(self):
        """pending_buffer updates sub_location on later turns and non-private anchors keep mentioned onscreen witnesses."""
        ms = save_store.default_memory_store(prologue_active=False)
        ms = save_store.record_memory_turn(
            ms,
            fact='徐志北退出门外廊侧等候沈知韫整理。',
            day=2,
            time_str='11:26',
            location='公司',
            sub_location='董事长办公室门外廊侧',
            known_by=['徐志北', '沈知韫'],
        )
        self.assertEqual(ms['pending_buffer']['sub_location'], '董事长办公室门外廊侧')

        ms = save_store.record_memory_turn(
            ms,
            fact='沈知韫唤徐志北重回董事长办公室合严房门。',
            anchor_ops=[
                {
                    'op': 'add',
                    'kind': 'clue',
                    'importance': 3,
                    'text': '沈知韫与徐志北在董事长办公室商定午后风控口径。',
                    'private_host': False,
                },
                {
                    'op': 'add',
                    'kind': 'clue',
                    'importance': 3,
                    'text': '徐志北暗中盘算趁午宴试探苏婉青口风。',
                    'private_host': True,
                    'known_by': ['徐志北'],
                },
            ],
            day=2,
            time_str='11:30',
            location='公司',
            sub_location='董事长办公室',
            known_by=['徐志北', '沈知韫'],
        )
        self.assertEqual(ms['pending_buffer']['sub_location'], '董事长办公室')
        shared_a = next(a for a in ms['anchors'] if '商定午后风控口径' in a['text'])
        private_a = next(a for a in ms['anchors'] if '暗中盘算' in a['text'])
        self.assertIn('沈知韫', shared_a['known_by'])
        self.assertEqual(private_a['known_by'], ['徐志北'])

    def test_04_scene_state_npc_moves_and_temporary_stay_protection(self):
        """npc_moves validates offstage relocation without teleporting co-present NPCs, and temporary event reasons stay put."""
        ss = rr._validate_scene_state(
            {
                'npc_moves': {
                    '苏婉青': {'location': '徐家主宅', 'reason': '临时回主宅张罗中午茶席'},
                    '沈知韫': {'location': '徐家主宅', 'reason': '同场应被忽略'},
                }
            },
            active_cast=['沈知韫'],
            building_cast=['沈知韫'],
        )
        self.assertIn('苏婉青', ss['npc_moves'])
        self.assertNotIn('沈知韫', ss['npc_moves'])

        with tempfile.TemporaryDirectory() as td:
            root_tmp = Path(td)
            st = save_store.default_state()
            st['presence']['徐志北'] = {'location': '公司', 'reason': '玩家明确前往'}
            st['presence']['沈知韫'] = {'location': '公司', 'reason': '工作日上班中'}
            st['presence']['苏婉青'] = {'location': '徐家主宅', 'reason': '临时回主宅张罗中午茶席'}
            ms = save_store.default_memory_store(prologue_active=False)
            save_store.save_bundle(root_tmp, st, ms)
            mem_path = root_tmp / '存档/全局记忆库.txt'

            old_base = ic.BASE_DIR
            old_mem = ic.MEMORY_FILE
            try:
                ic.BASE_DIR = str(root_tmp)
                ic.MEMORY_FILE = str(mem_path)
                moves = sp.reconcile_offstage_presence(
                    ic, mem_path, {'day': 2, 'time': '11:40'}, '周四', '公司',
                    overnight=False, day_crossed=False, player_moved=False,
                )
            finally:
                ic.BASE_DIR = old_base
                ic.MEMORY_FILE = old_mem

            self.assertFalse(any(m.get('name') == '苏婉青' for m in moves), f'Su Wanqing should not be evicted on Thursday noon tea event: {moves}')

    def test_05_consumable_target_empty_effect_synthesizes_buff(self):
        """AI-restocked consumable_target with blank system_effect receives a compliant grade-capped buff."""
        st = save_store.default_state()
        res = sp.apply_scene_shop_adds(
            st,
            ROOT,
            [
                {
                    'name': '舒压甘菊蒸汽热敷贴',
                    'grade': 'T1',
                    'category': 'daily',
                    'usage_mode': 'consumable_target',
                    'price': 12,
                    'pack_qty': 3,
                    'desc': '独立封装恒温草本热敷贴，可温和散寒活血拉近照料距离。',
                    'system_effect': '',
                }
            ],
            query='日常护理贴',
        )
        self.assertEqual(len(res['added']), 1)
        eff = res['added'][0]['system_effect']
        self.assertTrue(eff.startswith('buff:'), f'Expected synthesized buff effect, got: {eff!r}')

    def test_06_edge_hold_climax_guard_prevents_premature_reset(self):
        """When prose explicitly holds at the edge (climax_held_targets), orgasm caps at 99 instead of auto-resetting."""
        with tempfile.TemporaryDirectory() as td:
            root_tmp = Path(td)
            st = save_store.default_state()
            st['panels']['沈知韫'].update({'好感': 95, '欲望': 90, '羞耻': 30, '体力': 30, '高潮': 78, '堕落': 40})
            ms = save_store.default_memory_store(prologue_active=False)
            save_store.save_bundle(root_tmp, st, ms)
            mem_path = str(root_tmp / '存档/全局记忆库.txt')
            climax_out = set()
            res = ic.process_desire_stamina_system(
                {'沈知韫': ['高潮_重度累积']},
                mem_path,
                active_cast=['沈知韫'],
                climax_out=climax_out,
                intimate_active=True,
                climax_held_targets={'沈知韫'},
            )
            self.assertNotIn('沈知韫', climax_out)
            self.assertEqual(res['沈知韫']['高潮'], 99)
            self.assertEqual(res['沈知韫']['体力'], 30)

    def test_07_intimate_exclamation_auto_retag(self):
        """Multi-sentence intimate heroine dialogue auto-retags after ！/。 without touching normal daily speech."""
        raw_climax = '[moaning loudly, crying out, voice breaking] 啊——！太、太深了……志北……'
        fixed = sc._ensure_intimate_sentence_retag(raw_climax, '沈知韫')
        self.assertIn('啊——！[clenched teeth, husky, breathless] 太、太深了', fixed)

        # Already tagged continuation stays untouched
        already = '[moaning loudly] 啊——！[panting heavily] 太深了……'
        self.assertEqual(sc._ensure_intimate_sentence_retag(already, '沈知韫'), already)

        # Non-intimate daily dialogue stays untouched
        daily = '[sharp, amused] 行了！文件放桌上吧。'
        self.assertEqual(sc._ensure_intimate_sentence_retag(daily, '沈知韫'), daily)

        # Protagonist stays untouched
        self.assertEqual(sc._ensure_intimate_sentence_retag(raw_climax, '徐志北'), raw_climax)

    def test_08_stylometry_hairpin_and_meta_turn_jargon_and_budgets(self):
        """Stylometry catches hairpin-cufflink motif repetition and leaked turn-count words; budgets stay under caps."""
        fake_hist = [
            {'messages': [{'kind': 'action', 'speaker': '沈知韫', 'text': '起身时鬓边银发夹意外勾进你的左手袖扣。'}]},
            {'messages': [
                {'kind': 'action', 'speaker': '沈知韫', 'text': '俯身递茶时鬓发和发夹又缠死在袖扣上。'},
                {'kind': 'thought', 'speaker': '徐志北', 'text': '憋了整整十二轮硬生生忍出来的劲儿快绷不住了。'},
            ]},
        ]
        cue = sc.analyze_recent_prose_rhythm(fake_hist, current_cast=['沈知韫'], intimate_active=False)
        self.assertIn('发夹/乌发勾进袖扣', cue)
        self.assertIn('机制轮次词', cue)

        z0 = sc.build_zone0_global(ROOT, mode='dual_stream_v2', protagonist_style='natural')
        self.assertLess(len(z0), 9600)
        spec = sc.build_settlement_spec(
            ROOT, {}, {}, text='坐下', selected={'segment_id': 's1', 'option_id': 'A'},
            resolved_op=None, intent_evidence=None, preview_cost={'kind': 'action', 'before': 100, 'reserved': 2},
            runtime={'clock': {'day': 1, 'time': '09:10'}, 'memory_round': 1, 'phase': 'ready'},
            memory_text='', resolution_policy={'category_policy': 'fixed_option', 'required_category': 'A'},
            output_contract={'operation': '', 'handoff': '', 'checks': {}, 'resolution': {}}, operation_context={},
        )
        self.assertLess(len(spec['system_prompt']), 12000)


if __name__ == '__main__':
    unittest.main()

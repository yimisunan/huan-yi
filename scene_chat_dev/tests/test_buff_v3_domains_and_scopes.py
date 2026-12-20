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
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_progression as sp


class BuffV3DomainsAndScopesTests(unittest.TestCase):
    def test_p0_non_sensual_buffs_never_trigger_sensual_level(self):
        non_sensual_cases = [
            ('冷萃急护镇痛', 'L2', 'daily', '瑞士冷萃芦荟积雪草急护凝胶', '即刻降温退红并舒缓烫伤处灼热刺痛', 'medical'),
            ('思绪清明', 'L1', 'daily', '冰萃雪松醒神滴剂', '夜间审阅文件与对谈时保持专注冷静', 'mental'),
            ('玄铁静界', 'L3', 'covert', '缄默玄铁镇纸（隔界之锚）', '室内声息彻底隔绝，门外人员受认知排斥主动折返', 'stealth'),
            ('因果代行', 'L3', 'covert', '无相代行契偶', '异貌人类替身现世履职，冥冥中赋予其名正言顺的越级决断与代办实权', 'proxy'),
            ('枢机通途', 'L3', 'covert', '万应枢机钥环', '凡常世锁具、门禁、保险柜与私宅暗门应指而开，机关自解且不留撬痕', 'stealth'),
            ('无形承欢', 'L2', 'covert', '渊膜·无形承欢薄茧', '贴合处与体温同化，双方全程无阻隔异感，事后无痕无迹', 'stealth'),
            ('归声覆目', 'L3', 'covert', '归声覆目真丝眼罩', '视觉全屏蔽，你发出的声音在她听感中被替换为丈夫的音色语调', 'stealth'),
        ]
        for bname, tier, cat, item_name, desc, expected_domain in non_sensual_cases:
            # Explicit 7-part v3 format declares domain/scope directly
            raw_eff = f'buff:{bname}:3:{tier}:{expected_domain}:actor:{desc}'
            parsed = sp.parse_buff_effect_v3(raw_eff, item_category=cat, item_blob=f'{item_name} {desc}')
            self.assertIsNotNone(parsed, f'Failed to parse {raw_eff}')
            self.assertEqual(parsed['domain'], expected_domain, f'Wrong domain for {bname}: {parsed}')
            self.assertEqual(parsed['scope'], 'actor', f'Wrong scope for {bname}: {parsed}')
            buff_obj = save_store.normalize_buff_entry(
                {'name': parsed['name'], 'domain': parsed['domain'], 'tier': parsed['tier'], 'turns': parsed['turns'], 'effect': parsed['desc']},
                scope='actor',
            )
            self.assertEqual(
                ic._sensual_buff_level([buff_obj]),
                0,
                f'Non-sensual buff {bname} ({expected_domain}) leaked into _sensual_buff_level!',
            )

        # Legacy 5-part short strings never prose-guess permissions: non-sensual category defaults to mental/actor
        legacy_non_sensual = sp.parse_buff_effect_v3(
            'buff:冷萃急护镇痛:3:L2:即刻降温退红并舒缓烫伤处灼热刺痛',
            item_category='daily',
            item_blob='瑞士冷萃芦荟积雪草急护凝胶 退红止痛',
        )
        self.assertIsNotNone(legacy_non_sensual)
        self.assertEqual(legacy_non_sensual['domain'], 'mental')
        self.assertEqual(legacy_non_sensual['scope'], 'actor')
        legacy_obj = save_store.normalize_buff_entry(
            {'name': legacy_non_sensual['name'], 'domain': legacy_non_sensual['domain'], 'tier': legacy_non_sensual['tier'],
             'turns': legacy_non_sensual['turns'], 'effect': legacy_non_sensual['desc']},
            scope='actor',
        )
        self.assertEqual(ic._sensual_buff_level([legacy_obj]), 0)

        # Legacy 5-part short strings with sensual category default to sensual/actor
        legacy_sensual = sp.parse_buff_effect_v3(
            'buff:息间情潮:3:L1:无色气雾入息即刻引燃燥热与情欲冲动',
            item_category='sensual',
            item_blob='香氛 情潮',
        )
        self.assertIsNotNone(legacy_sensual)
        self.assertEqual(legacy_sensual['domain'], 'sensual')
        self.assertEqual(legacy_sensual['scope'], 'actor')

        # Sensual buffs MUST still return their true tier (1 / 2 / 3)
        for tier, expected_lv in (('L1', 1), ('L2', 2), ('L3', 3)):
            parsed_s = sp.parse_buff_effect_v3(
                f'buff:息间情潮:3:{tier}:sensual:actor:无色气雾入息即刻引燃燥热与情欲冲动'
            )
            self.assertEqual(parsed_s['domain'], 'sensual')
            self.assertEqual(parsed_s['scope'], 'actor')
            b_obj = save_store.normalize_buff_entry(
                {'name': parsed_s['name'], 'domain': 'sensual', 'tier': tier, 'turns': 3, 'effect': parsed_s['desc']},
                scope='actor',
            )
            self.assertEqual(ic._sensual_buff_level([b_obj]), expected_lv)

    def test_p0_host_and_zone_scope_routing_and_expiry_notice(self):
        st = save_store.default_state()
        clk0 = {'day': 2, 'time': '13:00'}

        # 1. Host buff (proxy) mounts cleanly into buffs['host'], never into heroines
        pb_proxy = sp.parse_buff_effect_v3(
            'buff:因果代行:2:L3:proxy:host:异貌人类替身现世履职',
            item_category='covert',
        )
        self.assertEqual(pb_proxy['scope'], 'host')
        ic.upsert_state_buff(
            st, 'host', '系统宿主',
            {'name': pb_proxy['name'], 'domain': pb_proxy['domain'], 'tier': 'L3', 'turns': 2, 'effect': pb_proxy['desc']},
            clock=clk0,
        )

        # 2. Zone buff (stealth) mounts cleanly into buffs['zones'] with location + sub_location
        pb_zone = sp.parse_buff_effect_v3(
            'buff:玄铁静界:1:L3:stealth:zone:室内声息彻底隔绝',
            item_category='covert',
        )
        self.assertEqual(pb_zone['scope'], 'zone')
        ic.upsert_state_buff(
            st, 'zone', '公司',
            {
                'name': pb_zone['name'], 'domain': pb_zone['domain'], 'tier': 'L3', 'turns': 1,
                'location': '公司', 'sub_location': '顶层董事长办公室', 'effect': pb_zone['desc'],
            },
            clock=clk0,
        )

        self.assertEqual(len(st['buffs']['host']), 1)
        self.assertEqual(len(st['buffs']['zones']), 1)
        for h in save_store.HEROINES:
            self.assertEqual(st['buffs']['actors'][h], [])

        # Zone matching: office matches office, does NOT match conference room or home
        z0 = st['buffs']['zones'][0]
        self.assertTrue(ic.zone_matches_scene(z0, '公司', '顶层董事长办公室'))
        self.assertFalse(ic.zone_matches_scene(z0, '公司', '九楼会议室'))
        self.assertFalse(ic.zone_matches_scene(z0, '徐家主宅', '主卧'))

        # Tick 1: zone buff (1->0) expires and emits one-shot just_expired_buffs; host buff (2->1) remains
        exp1 = ic.tick_state_buffs(st, present_actors=[], new_clock={'day': 2, 'time': '13:10'}, clear_prev_expired=True)
        self.assertEqual(len(st['buffs']['zones']), 0)
        self.assertEqual(len(st['buffs']['host']), 1)
        self.assertEqual(st['buffs']['host'][0]['turns'], 1)
        self.assertEqual(len(exp1), 1)
        self.assertEqual(exp1[0]['name'], '玄铁静界')
        self.assertEqual(exp1[0]['scope'], 'zone')

        # Tick 2: previous expired notice is consumed/cleared; host buff (1->0) expires now
        exp2 = ic.tick_state_buffs(st, present_actors=[], new_clock={'day': 2, 'time': '13:20'}, clear_prev_expired=True)
        self.assertEqual(len(st['buffs']['host']), 0)
        self.assertEqual([e['name'] for e in exp2], ['因果代行'])

        # Tick 3: nothing expires -> just_expired_buffs is empty
        exp3 = ic.tick_state_buffs(st, present_actors=[], new_clock={'day': 2, 'time': '13:30'}, clear_prev_expired=True)
        self.assertEqual(exp3, [])

    def test_p2_offstage_actor_buff_decays_by_clock_not_short_turns(self):
        st = save_store.default_state()
        ic.upsert_state_buff(
            st, 'actor', '沈知韫',
            {
                'name': '冷萃急护镇痛',
                'domain': 'medical',
                'tier': 'L2',
                'turns': 3,
                'decay_mode': 'presence_or_clock',
                'effect': '降温退红',
            },
            clock={'day': 2, 'time': '20:00'},
        )
        # Protagonist is offstage talking elsewhere for 3 short turns (total 20 mins < 45m)
        for tm in ('20:05', '20:12', '20:20'):
            ic.tick_state_buffs(st, present_actors=['苏婉青'], new_clock={'day': 2, 'time': tm})
        self.assertEqual(st['buffs']['actors']['沈知韫'][0]['turns'], 3)

        # After 50 minutes elapsed offstage -> decrements by 1 (3 -> 2)
        ic.tick_state_buffs(st, present_actors=['苏婉青'], new_clock={'day': 2, 'time': '20:50'})
        self.assertEqual(st['buffs']['actors']['沈知韫'][0]['turns'], 2)

        # When Shen Zhiyun IS present -> decrements by 1 immediately (2 -> 1)
        ic.tick_state_buffs(st, present_actors=['沈知韫'], new_clock={'day': 2, 'time': '20:55'})
        self.assertEqual(st['buffs']['actors']['沈知韫'][0]['turns'], 1)

        # Overnight: fluid lock decrements by 6, normal temp buff clears
        ic.upsert_state_buff(
            st, 'actor', '沈知韫',
            {'name': '持续_体液锁定', 'domain': 'physiology', 'tier': 'L3', 'turns': 24, 'decay_mode': 'global_turn', 'effect_id': 'fluid_lock', 'effect': '欲望锁底>=85'},
            clock={'day': 2, 'time': '21:00'},
        )
        exp_ov = ic.tick_state_buffs(st, present_actors=[], new_clock={'day': 3, 'time': '07:30'}, overnight=True)
        names_left = {b['name']: b['turns'] for b in st['buffs']['actors']['沈知韫']}
        self.assertEqual(names_left, {'持续_体液锁定': 18})
        self.assertIn('冷萃急护镇痛', [e['name'] for e in exp_ov])

    def test_p1_aroma_room_isolation_and_wearable_aura_attire_suspension(self):
        st = save_store.default_state()
        st['presence']['徐志北']['location'] = '徐家主宅'
        st['presence']['沈知韫']['location'] = '徐家主宅'
        st['presence']['徐念薇']['location'] = '徐家主宅'
        st['items']['deployed'] = [
            {
                'id': 'ITEM-040',
                'name': '静澜白瓷暗香座',
                'location': '徐家主宅',
                'spot': '我的私人书房',
                'system_effect': 'deploy_device:aroma',
                'status': '已部署',
            }
        ]
        st['items']['delivered'] = [
            {
                'id': 'ITEM-035',
                'name': '法式真丝蕾丝无痕底裤',
                'target': '沈知韫',
                'system_effect': 'aura:贴肤暗韵:L1:轻柔包裹下藏起私密余温',
                'status': '已交付',
            },
            {
                'id': 'ITEM-031',
                'name': '暗纹温香蕾丝底裤（深渊织物）',
                'target': '沈知韫',
                'system_effect': 'aura:贴身酥麻暖韵:L1:温热酥麻暗流',
                'status': '已交付',
            },
        ]

        # Equip the latest panties (ITEM-035) in 沈知韫's wardrobe; ITEM-031 stays delivered/unworn (suspended)
        owned_panties = ic.add_owned_wardrobe_item(st, '沈知韫', st['items']['delivered'][0])
        self.assertIsNotNone(owned_panties)
        ic.equip_wardrobe_item(st, '沈知韫', owned_panties['id'])
        equipped_id = owned_panties['id']

        # 1. In dining room (餐厅) -> study aroma MUST NOT leak through walls!
        st['intimate']['sub_location'] = '徐家主宅·一楼餐厅'
        st['intimate']['attire']['沈知韫']['state'] = 'neat'
        det_dining = ic.collect_passive_aura_detail(
            st, active_cast=['沈知韫', '徐念薇'], location='徐家主宅', sub_location='徐家主宅·一楼餐厅',
        )
        self.assertNotIn('徐念薇', det_dining['levels'])
        self.assertEqual(det_dining['levels'].get('沈知韫'), 1)
        # Only equipped panties aura active; unequipped ITEM-031 and out-of-room aroma suspended
        self.assertEqual([x['item_id'] for x in det_dining['items']], [equipped_id])
        self.assertTrue(any(s['item_id'] == 'ITEM-040' for s in det_dining['suspended']))
        unworn = next(s for s in det_dining['suspended'] if s['item_id'] == 'ITEM-031')
        self.assertIn('尚未穿用', unworn['reason'])

        # 2. In study (二楼私人书房) -> study aroma activates!
        det_study = ic.collect_passive_aura_detail(
            st, active_cast=['沈知韫', '徐念薇'], location='徐家主宅', sub_location='二楼私人书房',
        )
        self.assertEqual(det_study['levels'].get('徐念薇'), 1)
        self.assertTrue(any(x['item_id'] == 'ITEM-040' for x in det_study['items']))

        # 3. When Shen Zhiyun attire is 'nude' -> equipped panties wardrobe aura suspends!
        st['intimate']['attire']['沈知韫']['state'] = 'nude'
        save_store.sync_attire_and_wardrobe(st, '沈知韫', direction='from_attire')
        det_nude = ic.collect_passive_aura_detail(
            st, active_cast=['沈知韫'], location='徐家主宅', sub_location='主卧大床',
        )
        self.assertEqual(det_nude['levels'].get('沈知韫', 0), 0)
        self.assertTrue(any(s['item_id'] == equipped_id for s in det_nude['suspended']))

    def test_view_exposes_unified_v3_buffs_and_auras_from_json(self):
        with tempfile.TemporaryDirectory(dir='/data/data/com.termux/files/usr/tmp' if Path('/data/data/com.termux/files/usr/tmp').is_dir() else None) as td:
            root = Path(td)
            # Minimal project files symlinked for RoundStore & policy reads
            (root / 'injection_core.py').symlink_to(ROOT / 'injection_core.py')
            (root / 'txt文件').symlink_to(ROOT / 'txt文件')
            st = save_store.default_state()
            st['presence']['徐志北']['location'] = '市中心顶层公寓'
            st['presence']['苏婉青']['location'] = '市中心顶层公寓'
            st['intimate']['sub_location'] = '市中心顶层公寓·主卧'
            st['micro_states']['苏婉青']['momentary_ease'] = True
            ic.upsert_state_buff(
                st, 'host', '系统宿主',
                {'name': '因果代行', 'domain': 'proxy', 'tier': 'L3', 'turns': 3, 'effect': '替身履职'},
                clock={'day': 3, 'time': '11:00'},
            )
            ic.upsert_state_buff(
                st, 'zone', '市中心顶层公寓',
                {'name': '玄铁静界', 'domain': 'stealth', 'tier': 'L3', 'turns': 2, 'location': '市中心顶层公寓', 'sub_location': '主卧', 'effect': '隔绝声息'},
                clock={'day': 3, 'time': '11:00'},
            )
            ic.upsert_state_buff(
                st, 'actor', '苏婉青',
                {'name': '归声覆目', 'domain': 'stealth', 'tier': 'L3', 'turns': 2, 'effect': '声纹替律'},
                clock={'day': 3, 'time': '11:00'},
            )
            st['just_expired_buffs'] = [
                {'scope': 'actor', 'target': '苏婉青', 'name': '无形承欢', 'domain': 'stealth', 'effect': '无痕薄茧'}
            ]
            st['items']['delivered'] = [
                {'id': 'ITEM-050', 'name': '渊织·暖脉承息腰封', 'target': '苏婉青', 'system_effect': 'aura:暖脉:L2:腰腹恒温如暖玉', 'status': '已交付'}
            ]
            owned_waist = ic.add_owned_wardrobe_item(st, '苏婉青', st['items']['delivered'][0])
            self.assertIsNotNone(owned_waist)
            ic.equip_wardrobe_item(st, '苏婉青', owned_waist['id'])
            ms = save_store.default_memory_store('测试序幕', prologue_active=False)
            data_dict = {'round': 3, 'sceneTitle': '市中心顶层公寓', 'storyNodes': [], 'state_version': 10}
            save_store.save_bundle(root, st, ms, data_dict=data_dict)
            (root / 'data.json').write_text(json.dumps(data_dict, ensure_ascii=False), encoding='utf-8')

            store = rr.RoundStore(root)
            v = ir.view(store)
            self.assertEqual([b['name'] for b in v['host_buffs']], ['因果代行'])
            self.assertEqual([b['name'] for b in v['zone_buffs']], ['玄铁静界'])
            self.assertEqual([b['name'] for b in v['buffs']['苏婉青']], ['归声覆目'])
            self.assertEqual([b['name'] for b in v['just_expired_buffs']], ['无形承欢'])
            self.assertTrue(v['micro_states']['苏婉青']['momentary_ease'])
            self.assertEqual([a['item_id'] for a in v['effective_auras']], [owned_waist['id']])

    def test_custom_forge_and_fusion_emit_7part_v3_buff_format(self):
        raw_forge = json.dumps({
            'scene_diagnosis': '替身稳住外部局势',
            'existing_recommendations': [],
            'custom_items': [
                {
                    'name': '冰露急护凝膏',
                    'shelf': 'concierge',
                    'category': 'daily',
                    'usage_mode': 'consumable_target',
                    'giftable': False,
                    'grade': 'T2',
                    'price': 24,
                    'pack_qty': 2,
                    'desc': '瑞士冷萃修护凝膏，涂抹烫伤处瞬间降温退红止痛，零刺激无异味。',
                    'system_effect': 'buff:冷萃镇痛:3:L2:medical:actor:即刻降温退红并舒缓烫伤处灼热刺痛',
                    'preferred_by': ['沈知韫'],
                    'tactical_tip': '直接用于处理烫伤拉近距离',
                }
            ],
        }, ensure_ascii=False)
        res = sp._validate_custom_shop_forge_output(
            raw_forge,
            max_grade='T3',
            preferred_shelf='auto',
            all_catalog_by_id={},
            existing_names_set=set(),
            um={'host_biz': 30, 'heroine_affs': {}, 'max_depravity': 10, 'host_charm': 75},
            charm_disc=0.9,
        )
        eff = res['items'][0]['system_effect']
        self.assertIn(':medical:actor:', eff)
        self.assertIsNotNone(sp.VALID_SYSTEM_EFFECT_RE.fullmatch(eff))


if __name__ == '__main__':
    unittest.main()

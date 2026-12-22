"""Targeted tests for sensual:zone, custom shop partial/high-grade goal flow, relaxed thresholds, and multi-target use_item."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import round_runtime as rr
import save_store
import story_progression as sp
import story_service as ss


def _bootstrap_workspace(tmp_path: Path, *, biz=0, dep=0, charm=70, points=500):
    st = save_store.default_state()
    st['panels']['系统宿主']['积分'] = points
    st['panels']['系统宿主']['商业嗅觉'] = biz
    st['panels']['系统宿主']['魅力'] = charm
    st['panels']['沈知韫']['好感'] = 50
    st['panels']['沈知韫']['堕落'] = dep
    st['presence']['徐志北']['location'] = '市中心顶层公寓'
    st['presence']['苏婉青']['location'] = '市中心顶层公寓'
    st['presence']['沈知韫']['location'] = '徐家主宅'
    st['intimate']['sub_location'] = '阳光阳台'
    save_store.save_bundle(tmp_path, st, save_store.default_memory_store())
    for fname in ('injection_core.py', 'save_store.py', 'round_runtime.py'):
        (tmp_path / fname).write_bytes((ROOT / fname).read_bytes())
    (tmp_path / 'data.json').write_text(json.dumps({
        'CURRENT_ROUND': 1,
        'SCENE_TITLE': '市中心顶层公寓',
        'STORY_NODES': [],
        'OPTIONS': [],
    }, ensure_ascii=False), encoding='utf-8')
    txt_dir = tmp_path / 'txt文件'
    txt_dir.mkdir(exist_ok=True)
    for rel in (
        'txt文件/系统商城目录.json',
        'txt文件/互动运行配置.json',
        'txt文件/商业情报目录.json',
        'txt文件/世界变故库.json',
        'txt文件/事件注册表.json',
    ):
        src = ROOT / rel
        if src.is_file():
            dst = tmp_path / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    return st


class ShopForgeAndTargetsTests(unittest.TestCase):
    def test_01_sensual_zone_registry_forge_and_room_isolation(self):
        self.assertEqual(save_store.buff_effect_id({'domain': 'sensual'}, 'zone'), 'sensory')
        self.assertEqual(save_store.buff_effect_id({'domain': 'medical'}, 'zone'), 'inactive')

        # Exact real-world failure case from screenshot: sensual:zone consumable bead
        raw = json.dumps({
            'scene_diagnosis': '阳台属半私密空间，适合无声无色氛围暗料。',
            'existing_recommendations': [],
            'custom_items': [{
                'name': '寂息浮岚凝珠',
                'shelf': 'abyss',
                'category': 'sensual',
                'usage_mode': 'consumable_target',
                'giftable': False,
                'grade': 'T2',
                'price': 32,
                'pack_qty': 2,
                'desc': '透明琉璃微珠，捏碎即化为无声无色无味的隐匿雾域，悄悄放大近距暧昧张力。',
                'system_effect': 'buff:寂息暗涌:3:L2:sensual:zone:无色无味暗涌氛围，软化防备并放大近距暧昧张力',
                'preferred_by': ['苏婉青'],
                'tactical_tip': '在阳光阳台独处时悄悄捏碎',
            }],
        }, ensure_ascii=False)
        um_t2 = {'host_biz': 12, 'heroine_affs': {'苏婉青': 55}, 'max_depravity': 8, 'host_charm': 75}
        res = sp._validate_custom_shop_forge_output(
            raw, max_grade='T2', preferred_shelf='auto',
            all_catalog_by_id={}, existing_names_set=set(),
            um=um_t2, charm_disc=1.0,
        )
        self.assertEqual(len(res['items']), 1)
        self.assertIn(':sensual:zone:', res['items'][0]['system_effect'])
        self.assertEqual(res['items'][0]['grade'], 'T2')
        self.assertTrue(res['items'][0]['unlocked'])

        # Room isolation: sensual:zone affects matching room only
        st = save_store.default_state()
        st['presence']['徐志北']['location'] = '市中心顶层公寓'
        st['intimate']['sub_location'] = '阳光阳台'
        st['buffs']['zones'] = [{
            'id': 'BUFF-Z-1',
            'name': '寂息暗涌',
            'domain': 'sensual',
            'effect_id': 'sensory',
            'tier': 'L2',
            'turns': 3,
            'location': '市中心顶层公寓',
            'sub_location': '阳光阳台',
            'effect': '无色无味暗涌氛围',
        }]
        self.assertEqual(ic.collect_sensual_zone_level(st, location='市中心顶层公寓', sub_location='阳光阳台'), 2)
        self.assertEqual(ic.collect_sensual_zone_level(st, location='徐家主宅', sub_location='客厅'), 0)
        self.assertEqual(ic._sensual_buff_level([], zone_level=2), 2)
        self.assertEqual(ic._sensual_buff_level([], zone_level=0), 0)

    def test_02_partial_validation_and_humanized_errors(self):
        raw_mixed = json.dumps({
            'scene_diagnosis': '测试混合方案',
            'existing_recommendations': [],
            'custom_items': [
                {
                    'name': '潜澜无声素戒',
                    'shelf': 'abyss',
                    'category': 'sensual',
                    'usage_mode': 'reusable_tool',
                    'giftable': False,
                    'grade': 'T2',
                    'price': 36,
                    'desc': '素净磨砂铂银尾戒，轻旋暗槽可激发无声暖波，令近距离对视添一分暧昧。',
                    'system_effect': 'buff:潜澜微醺:2:L1:sensual:actor:无声无色激发目标心悸暖意，令接触更添暧昧',
                    'tactical_tip': '并肩倚栏时轻旋戒面',
                },
                {
                    'name': '错配医疗空间雾',
                    'shelf': 'abyss',
                    'category': 'daily',
                    'usage_mode': 'consumable_target',
                    'giftable': False,
                    'grade': 'T2',
                    'price': 28,
                    'desc': '企图把医疗效果挂到整个房间的非法配对测试样本。',
                    'system_effect': 'buff:全室急救:2:L1:medical:zone:企图全室医疗的非支持组合',
                },
            ],
        }, ensure_ascii=False)
        um_t2 = {'host_biz': 12, 'heroine_affs': {}, 'max_depravity': 8, 'host_charm': 75}

        # Attempt 1 (allow_partial=False): raises exact diagnostic naming illegal pair & valid pairs
        with self.assertRaises(rr.RoundError) as cm:
            sp._validate_custom_shop_forge_output(
                raw_mixed, max_grade='T2', preferred_shelf='auto',
                all_catalog_by_id={}, existing_names_set=set(),
                um=um_t2, charm_disc=1.0, allow_partial=False,
            )
        self.assertIn('medical:zone', str(cm.exception))
        self.assertIn('sensual:zone', str(cm.exception))

        # Attempt 2 (allow_partial=True): keeps valid item instead of dropping entire batch
        res = sp._validate_custom_shop_forge_output(
            raw_mixed, max_grade='T2', preferred_shelf='auto',
            all_catalog_by_id={}, existing_names_set=set(),
            um=um_t2, charm_disc=1.0, allow_partial=True,
        )
        self.assertEqual([it['name'] for it in res['items']], ['潜澜无声素戒'])
        self.assertTrue(res.get('partial_notice'))

        # Friendly player error hides raw internal jargon
        player_msg = sp._humanize_shop_forge_error('定制方案「某物」的 buff 组合「medical:zone」不受支持')
        self.assertNotIn('buff', player_msg.lower())
        self.assertNotIn('system_effect', player_msg.lower())
        budget_msg = sp._humanize_shop_forge_error('预算冲突：超出预算上限 30 积分；定制方案「B」buff 语法无效')
        self.assertIn('预算冲突', budget_msg)
        self.assertNotIn('buff', budget_msg.lower())

    def test_03_high_grade_goal_list_allowed_but_buy_blocked_and_grade_guide(self):
        self.assertEqual(sp.host_unlocked_shop_grade(0, 0, 70), 'T1')
        self.assertEqual(sp.host_unlocked_shop_grade(10, 0, 70), 'T2')
        self.assertEqual(sp.host_unlocked_shop_grade(0, 15, 70), 'T3')
        self.assertEqual(sp.host_unlocked_shop_grade(24, 0, 70), 'T3')
        self.assertEqual(sp.host_unlocked_shop_grade(45, 0, 70), 'T4')
        self.assertEqual(sp.host_unlocked_shop_grade(0, 28, 78), 'T4')

        guide = sp.build_shop_grade_guide({'host_biz': 12, 'max_depravity': 8, 'host_charm': 75})
        self.assertEqual(guide['current_grade'], 'T2')
        self.assertEqual(guide['next_grade'], 'T3')
        self.assertIn('12/24', guide['next_progress'])
        self.assertEqual(len(guide['tiers']), 4)

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _bootstrap_workspace(troot, biz=0, dep=0, charm=70, points=500)
            svc = ss.StoryService(troot)
            svc.start()
            cat = svc.shop_view()
            self.assertIn('grade_guide', cat)
            self.assertEqual(cat['grade_guide']['current_grade'], 'T1')

            # Forge a T3 camera while player is T1 -> lifted to T3, price>=55, unlocked=False
            raw_t3 = json.dumps({
                'scene_diagnosis': '高阶监控目标',
                'existing_recommendations': [],
                'custom_items': [{
                    'name': '暗瞳隐秘记录仪',
                    'shelf': 'abyss',
                    'category': 'covert',
                    'usage_mode': 'deployable_device',
                    'giftable': False,
                    'grade': 'T1',
                    'price': 10,
                    'desc': '伪装成电源指示灯的微型隐蔽摄像装置，可长期留驻采集房间画面。',
                    'system_effect': 'deploy_device:camera',
                }],
            }, ensure_ascii=False)
            um_t1 = {'host_biz': 0, 'heroine_affs': {'沈知韫': 50}, 'max_depravity': 0, 'host_charm': 70}
            val = sp._validate_custom_shop_forge_output(
                raw_t3, max_grade='T1', preferred_shelf='auto',
                all_catalog_by_id={}, existing_names_set=set(),
                um=um_t1, charm_disc=1.0,
            )
            item = val['items'][0]
            self.assertEqual(item['grade'], 'T3')
            self.assertGreaterEqual(item['base_price'], 55)
            self.assertFalse(item['unlocked'])
            self.assertTrue(item['above_unlocked_grade'])

            epoch = svc._save_epoch()
            draft_id = svc.save_shop_draft(epoch, [item], query='想要暗中监控装置')

            # Server blocks direct buy of locked T3 item (anti-bypass)
            with self.assertRaises(rr.RoundError) as cm_buy:
                sp.commit_custom_shop_draft(svc, {
                    'request_id': 'buy-locked-t3',
                    'base_revision': cat['revision'],
                    'save_epoch': epoch,
                    'draft_id': draft_id,
                    'draft_index': 0,
                    'mode': 'buy',
                })
            self.assertIn('解锁条件', str(cm_buy.exception))

            # Listing locked T3 item onto shelf as goal succeeds!
            res_list = sp.commit_custom_shop_draft(svc, {
                'request_id': 'list-locked-t3',
                'base_revision': cat['revision'],
                'save_epoch': epoch,
                'draft_id': draft_id,
                'draft_index': 0,
                'mode': 'list',
            })
            self.assertEqual(res_list['status'], 'committed')
            cat2 = svc.shop_view()
            listed = next((x for x in cat2['items'] if x['name'] == '暗瞳隐秘记录仪'), None)
            self.assertIsNotNone(listed)
            self.assertFalse(listed['unlocked'])
            self.assertEqual(listed['grade'], 'T3')

    def test_04_extended_use_item_targets_prompt_and_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            st = _bootstrap_workspace(troot, biz=15, dep=10, charm=75, points=200)
            st['items']['active'] = [
                save_store.normalize_item_dict({
                    'id': 'ITEM-101',
                    'name': '澄影透封薄片',
                    'category': 'covert',
                    'usage_mode': 'consumable_target',
                    'quantity': 2,
                    'type': '临时性（消耗品）',
                    'desc': '贴近即可短时看穿密封纸箱与文件封袋内部轮廓。',
                    'system_effect': 'buff:澄影透视:1:L1:stealth:host:短时看穿单层纸箱与薄封包装内部轮廓与材质',
                }),
                save_store.normalize_item_dict({
                    'id': 'ITEM-102',
                    'name': '蚀骨温感秘油',
                    'category': 'sensual',
                    'usage_mode': 'consumable_target',
                    'quantity': 2,
                    'type': '临时性（消耗品）',
                    'desc': '涂抹在肌肤上的温感暗料。',
                    'system_effect': 'buff:蚀骨温流:2:L1:sensual:actor:涂用后增强有效互动',
                }),
            ]
            save_store.save_bundle(troot, st, save_store.default_memory_store())
            store = rr.RoundStore(troot)
            files = store._files()

            # 1. Host-scope item accepts object target and normalizes target='徐志北'
            op_obj = ir.operation(troot, files, {
                'code': 'use_item',
                'item_id': 'ITEM-101',
                'target': '徐志北',
                'target_kind': 'object',
                'target_object': '茶几下的密封快递盒',
            }, '拿出澄影透封薄片对准快递盒透视', True)
            self.assertEqual(op_obj['target'], '徐志北')
            self.assertEqual(op_obj['target_kind'], 'object')
            self.assertEqual(op_obj['target_object'], '茶几下的密封快递盒')

            # 2. Host-scope item accepts self target
            op_self = ir.operation(troot, files, {
                'code': 'use_item',
                'item_id': 'ITEM-101',
                'target': '徐志北',
                'target_kind': 'self',
            }, '对自身启用澄影透封薄片', True)
            self.assertEqual(op_self['target'], '徐志北')
            self.assertEqual(op_self['target_kind'], 'self')

            # 3. Validation rejects empty/pipe/control/quote target_object
            for bad_obj in ('  ', '坏|目标', '坏｜目标', '带「引号」', '含控制\x07符'):
                with self.assertRaises(rr.RoundError):
                    ir.operation(troot, files, {
                        'code': 'use_item', 'item_id': 'ITEM-101', 'target_kind': 'object', 'target_object': bad_obj,
                    }, '使用', True)

            # 4. Actor-scope item strictly rejects object/self/zone/off-scene bypass (even with omitted target_kind)
            for bad_op in (
                {'code': 'use_item', 'item_id': 'ITEM-102', 'target_kind': 'object', 'target_object': '茶几'},
                {'code': 'use_item', 'item_id': 'ITEM-102', 'target_kind': 'self', 'target': '徐志北'},
                {'code': 'use_item', 'item_id': 'ITEM-102', 'target': '徐志北'},
                {'code': 'use_item', 'item_id': 'ITEM-102', 'target_kind': 'zone', 'target': '室内氛围'},
                {'code': 'use_item', 'item_id': 'ITEM-102', 'target_kind': 'actor', 'target': '沈知韫'},  # off-scene
            ):
                with self.assertRaises(rr.RoundError):
                    ir.operation(troot, files, bad_op, '使用蚀骨温感秘油', True)

            # 5. Stage 1 instruction explicitly scopes to the object (not atmosphere/heroines)
            mem_text = files[rr.FILES[0]].decode('utf-8')
            ctx = ir._describe_operation_context(op_obj, {}, st, mem_text)
            self.assertIn('茶几下的密封快递盒', ctx['instruction'])
            self.assertIn('仅作用于该物件', ctx['instruction'])

            # 6. _target_item_result confirms object use on '扫过'/'透视' and rejects negated prose
            engine = rr._engine(troot, troot)
            item_101 = st['items']['active'][0]
            ok_msgs = [{'kind': 'action', 'text': '徐志北捏住澄影透封薄片，对准茶几下的密封快递盒轻轻扫过，迅速看清了里面叠放的文件字迹。'}]
            self.assertIsNone(sp._target_item_result(engine, op_obj, item_101, ok_msgs, ['苏婉青'], []))
            neg_msgs = [{'kind': 'action', 'text': '徐志北摸了摸口袋里的澄影透封薄片，最终没有使用。'}]
            res_neg = sp._target_item_result(engine, op_obj, item_101, neg_msgs, ['苏婉青'], [])
            self.assertIsNotNone(res_neg)
            self.assertEqual(res_neg['result'], 'unconfirmed')

    def test_05_actor_item_ignores_unrelated_refusal_and_confirms_covert_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            _bootstrap_workspace(troot, biz=16, dep=10, charm=75, points=200)
            engine = rr._engine(troot, troot)
            drops = save_store.normalize_item_dict({
                'id': 'ITEM-003',
                'name': '静澜无痕滴露',
                'category': 'sensual',
                'usage_mode': 'consumable_target',
                'quantity': 1,
                'type': '临时性（消耗品）',
                'desc': '无色无味渊液，轻擦肌肤即悄然渗入放大暧昧悸动。',
                'system_effect': 'buff:静澜暗涌:3:L2:sensual:actor:无声无色渗入肌肤放大暧昧张力',
            })
            op_drops = {'code': 'use_item', 'item_id': 'ITEM-003', 'target': '苏婉青', 'target_kind': 'actor'}

            # Real regression: heroine refuses moving a courier box ("不用不用，别动这个箱子"),
            # then protagonist covertly rubs 静澜无痕滴露 across her wrist/shoulder across commas.
            msgs_real = [
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '哎呀不用不用！志北你快歇着，别动这个！这箱子回头让保洁收就行。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你顺势扶稳她；借着掌心遮掩，将无色无味的「静澜无痕滴露」悄然渗在指腹，借着扶稳她防摔的体贴力道，极轻、极自然地擦过苏婉青微露在裙袖外的纤细腕内肌肤与锁骨下侧的滑嫩肩头。'},
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '志北，这箱子真不用你操心。'},
            ]
            # Even if facts had an unrelated care:refused, covert sensual item is still applied
            res_ok = sp._target_item_result(
                engine, op_drops, drops, msgs_real, ['苏婉青'],
                [{'kind': 'care', 'heroine': '苏婉青', 'result': 'refused'}],
            )
            self.assertEqual(res_ok['result'], 'applied', res_ok)

            # Genuine explicit refusal of the item itself still returns refused
            msgs_refuse_explicit = [
                {'kind': 'action', 'speaker': '徐志北', 'text': '你取出静澜无痕滴露递到苏婉青手边。'},
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '不用了，收起来吧。'},
            ]
            res_ref1 = sp._target_item_result(engine, op_drops, drops, msgs_refuse_explicit, ['苏婉青'], [])
            self.assertEqual(res_ref1['result'], 'refused', res_ref1)

            # Medical item still respects care:refused fact
            med = save_store.normalize_item_dict({
                'id': 'ITEM-004',
                'name': '热敷贴',
                'category': 'daily',
                'usage_mode': 'consumable_target',
                'quantity': 2,
                'type': '临时性（消耗品）',
                'desc': '舒缓烫伤或疲惫的热敷护理贴。',
                'system_effect': 'buff:温热舒缓:2:L1:medical:actor:舒缓疼痛与不适',
            })
            op_med = {'code': 'use_item', 'item_id': 'ITEM-004', 'target': '沈知韫'}
            res_med = sp._target_item_result(
                engine, op_med, med,
                [{'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫拒绝使用热敷贴。'}],
                ['沈知韫'],
                [{'kind': 'care', 'heroine': '沈知韫', 'result': 'refused'}],
            )
            self.assertEqual(res_med['result'], 'refused', res_med)


if __name__ == '__main__':
    unittest.main()

import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import save_store
import story_compiler as sc
import story_progression as sp


def _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=False):
    st = save_store.default_state()
    st['presence']['徐志北']['location'] = location
    for h in cast:
        if h in st['presence']:
            st['presence'][h]['location'] = location
    st['intimate']['present_actors'] = list(cast)
    st['intimate']['privacy'] = privacy
    st['intimate']['scene_active'] = scene_active
    return st


def _view_from_state(st, cast, location='徐家主宅'):
    panels = []
    hp = st['panels']['系统宿主']
    panels.append(
        f"[系统宿主] 体力 {hp['体力']} | 积分 {hp['积分']} | 经验值 {hp['经验值']} | 商业嗅觉 {hp['商业嗅觉']} | 魅力 {hp['魅力']}"
    )
    for h in cast:
        p = st['panels'][h]
        panels.append(
            f"[{h}] 好感 {p['好感']} | 羞耻 {p['羞耻']} | 欲望 {p['欲望']} | 堕落 {p['堕落']} | "
            f"体力 {p['体力']} | 高潮 {p['高潮']} | 内射 {p['内射']}次 | 怀孕 {p['怀孕']} | 被动 Lv.{p['被动']}"
        )
    return {
        'cast': list(cast),
        'location': location,
        'panels': panels,
        'intimate': st['intimate'],
        'mechanics': st['mechanics'],
        'npc_mind': st['npc_mind'],
        'presence': st['presence'],
    }


class TestFrontstageBackendAlignment(unittest.TestCase):
    def test_01_p0_1_nongift_zone_host_host_law_item_verification(self):
        item_zone = save_store.normalize_item_dict({
            'id': 'ITEM-008',
            'name': '无息乱意融散薄片',
            'category': 'sensual',
            'usage_mode': 'consumable_target',
            'quantity': 3,
            'desc': '半透明晶胶薄片，捏碎化作无色无味暗流融散于室内空气。',
            'system_effect': 'buff:无觉春意散:3:L2:sensual:zone:无息扩散催化室内情欲暗流',
        })
        op_zone = {'code': 'use_item', 'item_id': 'ITEM-008', 'target': '室内氛围', 'target_kind': 'zone'}

        # seq=62 real prose (material noun + natural verbs)
        msgs_62 = [{'kind': 'action', 'speaker': '徐志北', 'text': '你拇指与食指极轻地一捻，半透明晶胶薄片在掌心应声化作虚无，无声融散开去。'}]
        self.assertIsNone(sp._target_item_result(ic, op_zone, item_zone, msgs_62, ['沈知韫'], []))

        # seq=64 real prose (quantity=2 + benign '未散' and '没有丝毫烟气')
        op_zone2 = dict(op_zone, quantity=2)
        msgs_64 = [{
            'kind': 'action', 'speaker': '徐志北',
            'text': '你将最后两枚薄如蝉翼的半透明晶胶薄片一并捻进掌心，指腹无声一搓，两片晶胶登时化作虚无，瞬间叠入先前未散的空气里，没有丝毫烟气。',
        }]
        self.assertIsNone(sp._target_item_result(ic, op_zone2, item_zone, msgs_64, ['沈知韫'], []))

        # Cross-2-sentence sliding window
        msgs_win = [{'kind': 'action', 'speaker': '徐志北', 'text': '你悄然摸出那枚薄片。指腹极轻一搓，立刻化作虚无散入空气。'}]
        self.assertIsNone(sp._target_item_result(ic, op_zone, item_zone, msgs_win, ['沈知韫'], []))

        # Anti-hallucination guards: passive mention, explicit negation, hypothetical
        for bad_txt in (
            '你摸了摸口袋里装着的无息乱意融散薄片。',
            '你摸出无息乱意融散薄片，犹豫片刻最终没有使用。',
            '如果现在捻碎薄片，室内空气就会迅速升温。',
        ):
            res_bad = sp._target_item_result(ic, op_zone, item_zone, [{'kind': 'action', 'speaker': '徐志北', 'text': bad_txt}], ['沈知韫'], [])
            self.assertIsNotNone(res_bad, bad_txt)
            self.assertEqual(res_bad['result'], 'unconfirmed', bad_txt)
            self.assertEqual(res_bad['scope'], 'zone', bad_txt)

        # seq=46 host_law item: 墨玉养息扳指
        item_hl = {
            'id': 'ITEM-005',
            'name': '墨玉养息扳指',
            'usage_mode': 'reusable_tool',
            'desc': '温润冰凉的墨玉扳指，摩挲转动可稳心调息。',
            'system_effect': 'host_cap:stamina:10:随身佩戴温润养息',
        }
        op_hl = {'code': 'use_item', 'item_id': 'ITEM-005', 'target': '徐志北', 'target_kind': 'self'}
        msgs_46 = [{'kind': 'action', 'speaker': '徐志北', 'text': '你缓缓转了转指间那枚温润冰凉的墨玉扳指，暗暗稳住呼吸。'}]
        self.assertIsNone(sp._target_item_result(ic, op_hl, item_hl, msgs_46, ['沈知韫'], []))

        # Passive wearing & heroine-only breathing MUST remain unconfirmed
        res_hl_passive = sp._target_item_result(ic, op_hl, item_hl, [{'kind': 'narration', 'text': '墨玉养息扳指静静戴在指间。'}], ['沈知韫'], [])
        self.assertIsNotNone(res_hl_passive)
        self.assertEqual(res_hl_passive['scope'], 'host_law')
        res_hl_heroine = sp._target_item_result(ic, op_hl, item_hl, [{'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫合眼稳住气息。'}], ['沈知韫'], [])
        self.assertIsNotNone(res_hl_heroine)

        # Actor covert item using tail word '滴露' confirms applied
        item_actor = save_store.normalize_item_dict({
            'id': 'ITEM-003',
            'name': '静澜无痕滴露',
            'category': 'sensual',
            'usage_mode': 'consumable_target',
            'quantity': 1,
            'desc': '无色无味滴露，轻擦肌肤即悄然渗入。',
            'system_effect': 'buff:静澜暗涌:3:L2:sensual:actor:放大暧昧张力',
        })
        op_actor = {'code': 'use_item', 'item_id': 'ITEM-003', 'target': '苏婉青', 'target_kind': 'actor'}
        msgs_actor = [{'kind': 'action', 'speaker': '徐志北', 'text': '你借着扶稳的动作，将指腹无色滴露轻轻擦过苏婉青纤细的腕内肌肤。'}]
        res_actor = sp._target_item_result(ic, op_actor, item_actor, msgs_actor, ['苏婉青'], [])
        self.assertEqual(res_actor['result'], 'applied')

    def test_02_p0_2_stop_false_positives_and_side_effects(self):
        # 1. Environmental '避开台灯光圈' and unrealized/softened '原本抬脚就要硬抽回去' / '软得使不出半点硬劲' MUST NOT emit stop
        false_stop_msgs = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你刻意避开台灯光圈，手指悄然探进裤袋深处。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '她原本抬脚就要硬抽回去，可那股温热酸麻瞬间绊住了力道。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '原本想抽回的小腿竟软得使不出半点硬劲，任由你托在掌心。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你指背似无意实有心地轻擦过她细腻滑嫩的小腿内侧边缘。'},
        ]
        facts = ic.action_facts(false_stop_msgs, ['沈知韫'])
        self.assertFalse(any(r['kind'] == 'stop' for r in facts), facts)
        self.assertFalse(any(r['kind'] == 'touch' and r.get('zone') == 'core' for r in facts), facts)
        self.assertFalse(any(r['kind'] == 'local_wipe' for r in facts), facts)

        # 2. Genuine stops, real core penetration, and real local_wipe MUST still work
        for real_stop in ('沈知韫猛地避开他的触碰。', '沈知韫抽回手。', '停一下，别再碰我。'):
            sf = ic.action_facts([{'kind': 'action', 'speaker': '沈知韫', 'text': real_stop}], ['沈知韫'])
            self.assertTrue(any(r['kind'] == 'stop' for r in sf), (real_stop, sf))

        core_f = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': '徐志北手指探进沈知韫小穴深处缓缓顶弄。'}], ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'touch' and r.get('zone') == 'core' for r in core_f), core_f)

        wipe_f = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': '徐志北拿湿巾轻擦苏婉青腿侧水痕。'}], ['苏婉青'])
        self.assertTrue(any(r['kind'] == 'local_wipe' and r['heroine'] == '苏婉青' for r in wipe_f), wipe_f)

    def test_03_p0_2_temporal_stop_does_not_wipe_prior_touches(self):
        msgs = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你刻意避开台灯光圈，俯身托起沈知韫的赤足。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你沿着她柔嫩足底与高足弓不疾不徐地轻抚揉按，指腹轻捏着她圆润微凉的趾腹。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫双腿发软并拢夹紧，胸前饱满的弧度随着愈发沉重紊乱的呼吸在布料下明显起伏，耳根潮红发烫。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你先、先停手歇一会儿……'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你又低头吻上她的脚踝。'},
        ]
        facts = ic.action_facts(msgs, ['沈知韫'])
        for r in facts:
            if r['kind'] == 'touch' and r['result'] == 'confirmed':
                r['eligible'] = ic.permitted_contact(r, 'C', False)
        confirmed_before = [r for r in facts if r['kind'] == 'touch' and r['result'] == 'confirmed' and r['message_index'] <= 1]
        blocked_after = [r for r in facts if r['kind'] == 'touch' and r['result'] == 'blocked' and r['message_index'] == 4]
        self.assertTrue(confirmed_before, facts)
        self.assertTrue(blocked_after, facts)

        # Reaction quote from msg 2 (BEFORE msg 3 stop) MUST admit tags via temporal ordering + corroboration
        grades = {}
        tags_in = [
            ic._event_tag('SHAME_01'),
            ic._event_tag('DS_04'),
            ic._event_tag('DS_14'),
            ic._event_tag('AFFECTION_12'),
            ic._event_tag('DEPRAVITY_08'),
        ]
        admitted = sp._admit_tags(
            ic, tags_in, '沈知韫', msgs[2]['text'], facts, 'C', False,
            grade_out=grades, messages=msgs,
        )
        for t in tags_in:
            self.assertIn(t, admitted, (t, admitted, facts))
        self.assertEqual(grades.get(ic._event_tag('SHAME_01')), 'A')

        # Quote from post-stop msg 4 MUST be rejected
        admitted_post = sp._admit_tags(
            ic, [ic._event_tag('SHAME_01'), ic._event_tag('DS_04')],
            '沈知韫', msgs[4]['text'], facts, 'C', False, messages=msgs,
        )
        self.assertEqual(admitted_post, [])

    def test_04_p0_3_all_8_foot_sentences_and_three_heroine_zones(self):
        foot_sentences = [
            '膝下那只虚悬着的右脚已被你温热干燥的掌心稳稳托住。',
            '你反倒顺势将她那只精致赤足稳稳托进掌心。',
            '你另一手温热的指腹轻轻覆上她右足外侧，画着小圈缓缓推揉起来。',
            '偏偏你温热的拇指恰在此时沿着泛红边缘一路滑过她最敏感的高足弓。',
            '你一边沿着柔嫩足底与泛红处不疾不徐地轻抚揉按。',
            '恰逢你温热的指腹正好在她高挺柔软的足弓凹处不轻不重地一旋。',
            '你借着顺筋的由头顺着她白腻精致的高足弓缓缓向上滑抚。',
            '你指腹轻捏着她圆润微凉的趾腹，蹭过敏感的趾缝，沿着足弓缓缓往上轻揉按压。',
        ]
        for s in foot_sentences:
            f = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': s}], ['沈知韫'])
            touches = [r for r in f if r['kind'] == 'touch' and r['result'] == 'confirmed' and r['heroine'] == '沈知韫']
            self.assertTrue(any(r.get('zone') == 'foot' for r in touches), (s, touches))
            self.assertFalse(any(r.get('zone') == 'hand' for r in touches), f'Host hand leaked into hand zone: {s} -> {touches}')
            acts = ic.infer_body_acts_from_prose('', {}, facts=f)
            self.assertEqual(acts, {'沈知韫': ['foot']}, (s, acts))

        # 苏婉青 gentle chest caress -> chest
        f_su = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': '你掌心覆上苏婉青饱满柔软的胸口，指腹隔衣轻柔揉按。'}], ['苏婉青'])
        self.assertEqual(ic.infer_body_acts_from_prose('', {}, facts=f_su), {'苏婉青': ['chest']})

        # 徐念薇 gentle hand caress -> hand
        f_xu = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': '你指腹缓缓推揉徐念薇冷白的手背与腕骨，顺着她纤细指缝轻轻滑过。'}], ['徐念薇'])
        self.assertEqual(ic.infer_body_acts_from_prose('', {}, facts=f_xu), {'徐念薇': ['hand']})

        # Preserve A1/A3 casual-touch contract (zone == '' for bare 轻触/轻抚/按住/贴上)
        for casual, who in (
            ('我轻触沈知韫的脚踝。', '沈知韫'),
            ('我轻抚苏婉青的唇角。', '苏婉青'),
            ('徐志北按住徐念薇的后颈。', '徐念薇'),
            ('徐念薇主动把自己的手腕贴上我的掌心。', '徐念薇'),
        ):
            fc = ic.action_facts([{'kind': 'narration', 'text': casual}], [who])
            touches_c = [r for r in fc if r['kind'] == 'touch' and r['result'] == 'confirmed']
            self.assertTrue(touches_c, casual)
            self.assertTrue(all(r.get('zone') == '' for r in touches_c), (casual, touches_c))

    def test_05_p0_3_daily_sense_and_admit_tags_corroboration(self):
        # Daily sense widening (visual / olfactory / auditory)
        s_vis = ic.action_facts([{'kind': 'narration', 'text': '她裤管滑落半寸露出半截瓷白圆润小腿，沈知韫脸热心跳一滞。'}], ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 1 for r in s_vis), s_vis)

        s_olf = ic.action_facts([{'kind': 'narration', 'text': '他身上的清冽少年气迎面压过来，沈知韫耳根泛红呼吸微乱。'}], ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 2 for r in s_olf), s_olf)

        s_aud = ic.action_facts([{'kind': 'narration', 'text': '你直白打趣撞进耳膜，一股陌生又滚烫的热血瞬间直冲上双颊与耳根。'}], ['沈知韫'])
        self.assertTrue(any(r['kind'] == 'sense' and r['channel'] == 3 for r in s_aud), s_aud)

        s_neg = ic.action_facts([{'kind': 'narration', 'text': '清冽少年气扑面而来，沈知韫神色如常，心跳平稳。'}], ['沈知韫'])
        self.assertFalse(any(r['kind'] == 'sense' for r in s_neg), s_neg)

        # Turn-level corroboration + HOST_02 + anti-hallucination boundaries
        msgs = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你指腹沿着沈知韫高足弓缓缓推揉。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫墨黛色真丝包裹下的丰满身段微微发虚轻颤，呼吸骤然紊乱。'},
        ]
        facts = ic.action_facts(msgs, ['沈知韫'])
        for r in facts:
            if r['kind'] == 'touch':
                r['eligible'] = ic.permitted_contact(r, 'C', False)
        grades = {}
        sh01 = ic._event_tag('SHAME_01')
        adm = sp._admit_tags(
            ic, [sh01, ic._event_tag('DS_04'), ic._event_tag('DS_14'), ic._event_tag('DEPRAVITY_04'), ic._event_tag('SHAME_06'), ic._event_tag('DS_17')],
            '沈知韫', msgs[1]['text'], facts, 'C', False, grade_out=grades, messages=msgs,
        )
        self.assertIn(sh01, adm)
        self.assertIn(ic._event_tag('DS_04'), adm)
        self.assertIn(ic._event_tag('DS_14'), adm)
        # Hard gates remain intact: passive touch cannot admit DEPRAVITY_04 / SHAME_06 / DS_17
        self.assertNotIn(ic._event_tag('DEPRAVITY_04'), adm)
        self.assertNotIn(ic._event_tag('SHAME_06'), adm)
        self.assertNotIn(ic._event_tag('DS_17'), adm)
        # Grade A means _weaken_b_grade_c will NOT silently drop SHAME_01
        self.assertEqual(grades.get(sh01), 'A')
        self.assertEqual(sp._weaken_b_grade_c(ic, [sh01], grades, '沈知韫', []), [sh01])

        # HOST_02 corroborated when confirmed touch exists in turn
        h02 = ic._event_tag('HOST_02')
        adm_h02 = sp._admit_tags(ic, [h02], '系统宿主', msgs[1]['text'], facts, 'C', False, messages=msgs)
        self.assertEqual(adm_h02, [h02])

        # Polite unrelated quote MUST NOT trigger corroboration
        adm_polite = sp._admit_tags(ic, [sh01, ic._event_tag('DS_04')], '沈知韫', '她低头安静喝了口温水。', facts, 'C', False, messages=msgs)
        self.assertEqual(adm_polite, [])
        # Negated reaction quote MUST NOT trigger corroboration
        adm_neg = sp._admit_tags(ic, [sh01, ic._event_tag('DS_04')], '沈知韫', '沈知韫神色如常，并未动容。', facts, 'C', False, messages=msgs)
        self.assertEqual(adm_neg, [])

    def test_06_p1_sensual_zone_buff_desire_and_wetness_efficacy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            st = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=False)
            st['panels']['沈知韫'].update({'欲望': 0, '羞耻': 95, '好感': 73, '体力': 80})
            st['intimate']['wetness']['沈知韫'] = 0
            st['buffs']['zones'].append({
                'name': '无觉春意散',
                'effect_id': 'sensory',
                'domain': 'sensual',
                'tier': 'L2',
                'turns': 3,
                'location': '徐家主宅',
                'sub_location': '',
                'effect': '无息催化室内情欲暗流',
            })
            save_store.save_bundle(root, st, save_store.default_memory_store())
            mem_file = root / '存档' / '全局记忆库.txt'

            # 1. Non-public B scene with SHAME_19 + active L2 zone buff warms desire (>0, <=55) & wetness (>0, <=35)
            notes = []
            ds_res = ic.process_desire_stamina_system(
                {}, str(mem_file),
                active_cast=['沈知韫'],
                shame_events={'沈知韫': [ic._event_tag('SHAME_19')]},
                sensual_zone_levels={'沈知韫': 2},
                privacy='locked_private',
                action_category='B',
                calc_notes_out=notes,
            )
            self.assertGreater(ds_res['沈知韫']['欲望'], 0)
            self.assertLessEqual(ds_res['沈知韫']['欲望'], 55)

            st['panels']['沈知韫']['欲望'] = ds_res['沈知韫']['欲望']
            ic.advance_intimate_state(
                st, {'shame_events': {'沈知韫': [ic._event_tag('SHAME_19')]}},
                active_cast=['沈知韫'], category='B',
                location='徐家主宅', prose_text='空气里暖意暗涌，沈知韫指尖微蜷。',
            )
            self.assertGreater(st['intimate']['wetness']['沈知韫'], 0)
            self.assertLessEqual(st['intimate']['wetness']['沈知韫'], 35)

            # 2. Ambient cap holds at 55 desire / 35 wetness without physical touch
            st_cap = copy.deepcopy(st)
            st_cap['panels']['沈知韫']['欲望'] = 55
            st_cap['intimate']['wetness']['沈知韫'] = 35
            save_store.save_bundle(root, st_cap, save_store.default_memory_store())
            ds_cap = ic.process_desire_stamina_system(
                {}, str(mem_file),
                active_cast=['沈知韫'],
                shame_events={'沈知韫': [ic._event_tag('SHAME_19')]},
                sensual_zone_levels={'沈知韫': 2},
                privacy='locked_private',
                action_category='B',
            )
            self.assertEqual(ds_cap['沈知韫']['欲望'], 55)
            ic.advance_intimate_state(
                st_cap, {'shame_events': {'沈知韫': [ic._event_tag('SHAME_19')]}},
                active_cast=['沈知韫'], category='B',
                location='徐家主宅', prose_text='空气微暖。',
            )
            self.assertEqual(st_cap['intimate']['wetness']['沈知韫'], 35)

            # 3. Pure polite open_public A chat with L2 zone buff MUST NOT inflate desire
            st_pub = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='open_public', scene_active=False)
            st_pub['panels']['沈知韫']['欲望'] = 0
            save_store.save_bundle(root, st_pub, save_store.default_memory_store())
            ds_pub = ic.process_desire_stamina_system(
                {}, str(mem_file),
                active_cast=['沈知韫'],
                sensual_zone_levels={'沈知韫': 2},
                privacy='open_public',
                action_category='A',
            )
            self.assertEqual(ds_pub.get('沈知韫', {}).get('欲望', 0), 0)

    def test_07_p1_b_tier_signature_and_three_heroine_parity(self):
        # 1. permitted_contact unlocks non-intimate B rank=2 signature zone, keeps rank=1 on B enlightenment (+2), blocks rank=2 non-signature
        self.assertFalse(ic.permitted_contact({'heroine': '沈知韫', 'zone': 'foot', 'rank': 1}, 'B', False))
        self.assertTrue(ic.permitted_contact({'heroine': '沈知韫', 'zone': 'foot', 'rank': 2}, 'B', False))
        self.assertTrue(ic.permitted_contact({'heroine': '苏婉青', 'zone': 'chest', 'rank': 2}, 'B', False))
        self.assertTrue(ic.permitted_contact({'heroine': '徐念薇', 'zone': 'hand', 'rank': 2}, 'B', False))
        self.assertFalse(ic.permitted_contact({'heroine': '沈知韫', 'zone': 'chest', 'rank': 2}, 'B', False))
        self.assertFalse(ic.permitted_contact({'heroine': '沈知韫', 'zone': 'foot', 'rank': 2}, 'A', False))

        # 2. Non-intimate B signature touch grows body_dev & wetness (+12 = 8+4) without forcing scene_active=True
        st_b = _fresh_state(cast=('沈知韫',), privacy='locked_private', scene_active=False)
        prose_b = '你温热的指腹覆上沈知韫右足外侧，沿着高足弓缓缓推揉。'
        facts_b = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': prose_b}], ['沈知韫'])
        for r in facts_b:
            if r['kind'] == 'touch':
                r['eligible'] = ic.permitted_contact(r, 'B', False)
        notes_b = []
        ic.advance_intimate_state(
            st_b, {}, active_cast=['沈知韫'], category='B',
            facts=facts_b, prose_text=prose_b, calc_notes_out=notes_b,
        )
        self.assertGreater(st_b['intimate']['body_dev']['沈知韫']['foot'], 0)
        self.assertGreaterEqual(st_b['intimate']['wetness']['沈知韫'], 12)
        self.assertFalse(st_b['intimate']['scene_active'])
        self.assertTrue(any('招牌敏感带' in n['text'] and '+4' in n['text'] for n in notes_b), notes_b)

        # 3. All 3 heroines have symmetric signature orgasm bonuses & signature wetness estimation
        for h, sig_z in (('沈知韫', 'foot'), ('苏婉青', 'chest'), ('徐念薇', 'hand')):
            _, d0 = ic._compute_orgasm_mult(50, 20, char_name=h, body_acts=[sig_z], wetness=0)
            _, d75 = ic._compute_orgasm_mult(50, 20, char_name=h, body_acts=[sig_z], wetness=75)
            self.assertAlmostEqual(d0['sig_orgasm_bonus'], 0.04, places=4, msg=h)
            self.assertGreaterEqual(d75['wet_sig_bonus'], 0.03, msg=h)

            st_est = _fresh_state(cast=(h,), scene_active=True)
            other_z = 'oral'
            w_sig = ic._estimate_turn_wetness(st_est, {}, {}, {h: [sig_z]}, [h])[h]
            w_oth = ic._estimate_turn_wetness(st_est, {}, {}, {h: [other_z]}, [h])[h]
            self.assertGreater(w_sig, w_oth, (h, w_sig, w_oth))

    def test_08_p1_zone2_early_mid_signature_prose_and_zero_static_bloat(self):
        prompts = {
            '沈知韫': ('foot', '蹲下身托起她的赤足，沿着足底和高足弓缓缓推揉'),
            '苏婉青': ('chest', '掌心隔衣覆上她饱满胸口轻揉按压'),
            '徐念薇': ('hand', '扣住她冷白手腕，指腹慢搓手背与指缝'),
        }
        for h, (sig_z, act_txt) in prompts.items():
            self.assertIn(sig_z, sc._detect_targeted_body_zones(act_txt), (h, act_txt))
            for lv, score in ((0, 0), (1, 25), (2, 55), (3, 85)):
                st = _fresh_state(cast=(h,), scene_active=False)
                st['intimate']['body_dev'][h][sig_z] = score
                view = _view_from_state(st, [h])
                brief = sc.compile_state_qualitative_brief(view, memory_text='', text=act_txt)
                expected_prose = sc._SIG_ZONE_PROSE[(h, sig_z)][lv]
                self.assertIn(expected_prose, brief, (h, lv, brief))
                self.assertNotIn('招牌', brief)
                self.assertNotIn('玉足', brief)
                if score > 0:
                    self.assertNotIn(str(score), brief)

        # Calm daily turn remains clean
        st_calm = _fresh_state(cast=('沈知韫',), scene_active=False)
        st_calm['intimate']['body_dev']['沈知韫']['foot'] = 40
        brief_calm = sc.compile_state_qualitative_brief(_view_from_state(st_calm, ['沈知韫']), memory_text='', text='把财务报表递给她签字')
        self.assertNotIn('接触敏感反应', brief_calm)


if __name__ == '__main__':
    unittest.main()

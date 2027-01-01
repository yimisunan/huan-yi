import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agy_story_worker as worker
import injection_core as ic
import interaction_runtime as ir
import save_store
import scene_cluster as scluster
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


class TestDualStageCollaborationFixes(unittest.TestCase):
    def test_01_false_stop_elimination_and_hard_stop_preserved(self):
        # 1a. Everyday / rhetorical / benign lines must NEVER emit stop facts
        everyday_cases = [
            ('seq64', [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '不要这样盯着我看，怪不自在的。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你笑着伸手揽住沈知韫的纤腰把她带进怀里。'},
            ]),
            ('seq65', [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '哪有让人这样停下来的道理，真是坏透了。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你俯身吻住沈知韫微张的红唇，指腹揉捏着她的腰际。'},
            ]),
            ('seq66', [
                {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫按了两下就赶紧停手退开半步，耳尖泛红。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你顺势牵住沈知韫的手腕把她拉回沙发边吻住。'},
            ]),
            ('everyday_retract', [
                {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫收回手重新抚平裙摆，又躲开热气轻轻喘了口气。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你顺势搂住沈知韫的腰贴上去亲吻她的颈侧。'},
            ]),
        ]
        for label, msgs in everyday_cases:
            facts = ic.action_facts(msgs, ['沈知韫'], intimate_hint=True)
            hard_stops = [f for f in facts if f['kind'] == 'stop' and not f.get('soft_coy_stop')]
            self.assertEqual(hard_stops, [], f'{label} should not trigger hard stop: {facts}')
            touches = [f for f in facts if f['kind'] == 'touch' and f['result'] == 'confirmed']
            self.assertTrue(touches, f'{label} later touch should be confirmed: {facts}')

        # 1b. Intimate coy pleas (Option A) with subsequent yielding/sensual cues downgrade to soft_coy_stop
        coy_msgs = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你扣住沈知韫的腰肢把她按在沙发上，指腹探入衣摆揉捏她的胸乳。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '不……不行……别这么用力……快受不了了……'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫嘴上求饶，腰肢却彻底软在他怀里，顺从地仰起脖颈迎合着他的揉弄，腿心湿热颤抖。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你低头含住沈知韫挺立的乳尖用力吮吸，另一只手探向她湿透的腿心揉弄。'},
        ]
        coy_facts = ic.action_facts(coy_msgs, ['沈知韫'], intimate_hint=True)
        hard_stops_coy = [f for f in coy_facts if f['kind'] == 'stop' and not f.get('soft_coy_stop')]
        self.assertEqual(hard_stops_coy, [], f'Coy plea during intimacy should downgrade: {coy_facts}')
        blocked_coy = [f for f in coy_facts if f['kind'] == 'touch' and f['result'] == 'blocked']
        self.assertEqual(blocked_coy, [], f'Coy plea must not block subsequent consensual touch: {coy_facts}')
        confirmed_coy = [f for f in coy_facts if f['kind'] == 'touch' and f['result'] == 'confirmed']
        self.assertGreaterEqual(len(confirmed_coy), 2)

        # 1c. Anti-bypass control: genuine hard stops MUST stay boundary=True and block subsequent touches
        hard_stop_cases = [
            [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别碰我！给我停下！'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫一把推开徐志北，冷着脸起身退到门边。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你不顾阻拦强行扯住沈知韫的手腕吻了上去。'},
            ],
            [
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '你先、先停手歇一会儿……我真的累得受不了了。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫按住你的手背认真摇了摇头，偏过脸去。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你没有停下，继续伸手抚摸沈知韫的大腿内侧揉捏。'},
            ],
        ]
        for idx, msgs in enumerate(hard_stop_cases):
            facts = ic.action_facts(msgs, ['沈知韫'], intimate_hint=True)
            hard_stops = [f for f in facts if f['kind'] == 'stop' and f.get('boundary') and not f.get('soft_coy_stop')]
            self.assertTrue(hard_stops, f'Genuine hard stop #{idx} must keep boundary=True: {facts}')
            blocked = [f for f in facts if f['kind'] == 'touch' and f['result'] == 'blocked']
            self.assertTrue(blocked, f'Genuine hard stop #{idx} must block later touch: {facts}')

    def test_02_seq83_exit_paradox_participants_and_offstage_isolation(self):
        st = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=True)
        st['presence']['苏婉青']['location'] = '徐家主宅'
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['sub_location'] = '二楼书房'
        st['panels']['沈知韫']['欲望'] = 82

        msgs = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你俯身在沈知韫耳畔低语安抚，轻轻吻了吻她的唇角与额头。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫红着脸轻轻点头，拉好披肩留在书房平复呼吸。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你整理好衣领，推开书房木门大步走出，来到一楼大厅外。'},
        ]
        # Build minimal staged scene_state where protagonist left room (present_actors=[])
        ss = {'intimate_active': False, 'privacy': 'open_public', 'sub_location': '一楼大厅外', 'present_actors': []}
        # Verify room participants calculation matches story_progression.resolution logic
        active_cast = ['沈知韫', '苏婉青']
        after_room = sp._room_cast(active_cast, ss, st['intimate'], False)
        self.assertEqual(after_room, [])
        before_room = save_store.room_actors(st['intimate'], sorted(active_cast))
        self.assertEqual(before_room, ['沈知韫'])
        present = [a for a in sorted(active_cast) if a in set(before_room) | set(after_room)]
        self.assertEqual(present, ['沈知韫'])
        self.assertNotIn('苏婉青', present)

        facts = ic.action_facts(msgs, present, intimate_hint=True)
        self.assertTrue(any(f['kind'] == 'touch' and f['heroine'] == '沈知韫' and f['result'] == 'confirmed' for f in facts))

        # interrupt_facts receives after_room=[] -> triggers 'leave' WITHOUT retroactively blocking msg[0] pre-exit kiss
        interruption = ic.interrupt_facts(
            st['intimate'], after_room, msgs, facts, False,
            sub_location='一楼大厅外',
        )
        self.assertEqual(interruption, 'leave')
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 0 and f['result'] == 'confirmed' for f in facts), facts)

        # advance_intimate_state persists intl['present_actors'] == [] and ends intimate scene
        ic.advance_intimate_state(
            st,
            {'affection_events': {'沈知韫': ['基础安抚']}, 'ds_events': {'沈知韫': ['场景切换_欲望回落']},
             'shame_events': {}, 'depravity_events': {}, 'vigilance_events': {}, 'host_events': []},
            scene_state=ss,
            active_cast=present,
            building_cast=active_cast,
            category='A',
            prose_text='\n'.join(m['text'] for m in msgs),
            facts=facts,
            location='徐家主宅',
            interruption=interruption,
        )
        self.assertEqual(st['intimate']['present_actors'], [])
        self.assertFalse(st['intimate']['scene_active'])

        # Privacy check when 徐承邺 leaves room: must not falsely think 徐承邺 is still in room
        st2 = _fresh_state(cast=('沈知韫', '徐承邺'), location='徐家主宅', privacy='open_public', scene_active=False)
        st2['intimate']['present_actors'] = ['沈知韫', '徐承邺']
        st2['intimate']['sub_location'] = '二楼书房'
        ss_lock = {'privacy': 'locked_private', 'sub_location': '二楼书房', 'present_actors': ['沈知韫']}
        ic.advance_intimate_state(
            st2,
            {'affection_events': {}, 'ds_events': {}, 'shame_events': {}, 'depravity_events': {}, 'vigilance_events': {}, 'host_events': []},
            scene_state=ss_lock,
            active_cast=['沈知韫', '徐承邺'],
            building_cast=['沈知韫', '徐承邺'],
            category='B',
            prose_text='徐承邺走出书房后，你反手落锁反锁了房门。',
            facts=[],
            location='徐家主宅',
        )
        self.assertEqual(st2['intimate']['present_actors'], ['沈知韫'])
        self.assertEqual(st2['intimate']['privacy'], 'locked_private')

    def test_03_seq82_release_climax_temporal_stop_and_palm_item_guard(self):
        # 3a. Foot external release + literary ejaculation + climax with '绷不住' + post-release exhaustion plea + palm item
        msgs_82 = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你握住沈知韫纤细的脚踝加速套弄，精关彻底决堤，滚烫的浓精喷射而出，悉数浇洒在了那双赤足脚背上。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫再也绷不住，腰肢猛地弓起，在剧颤中猛地泄出了灭顶的高潮，腿心淫水喷涌而出，眼角滚落泪珠。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '够了……真的不行了，你先停下让我喘口气……'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你取来温热毛巾替沈知韫擦净足背，随后将那枚拓识墨玉印扣在自己掌心缓缓摩挲。'},
        ]
        # Regex direct checks
        self.assertTrue(ic._MALE_EXTERNAL_RELEASE_RE.search(msgs_82[0]['text']))
        self.assertTrue(ic._LITERARY_HOST_RELEASE_RE.search(msgs_82[0]['text']))
        self.assertTrue(ic._PEAK_STRICT_RE.search(msgs_82[1]['text']))
        self.assertTrue(ic._LITERARY_CLIMAX_CUE_RE.search(msgs_82[1]['text']))

        facts_82 = ic.action_facts(msgs_82, ['沈知韫'], intimate_hint=True)
        # Peak fact recorded + external release fact passes release_fact & SHAME_05 admission
        self.assertTrue(any(f['kind'] == 'peak' and f['heroine'] == '沈知韫' for f in facts_82), facts_82)
        self.assertTrue(any(ic.release_fact(f) for f in facts_82), facts_82)
        admitted_ext82 = sp._admit_tags(
            ic, ['外射_体表面部'], '沈知韫', msgs_82[0]['text'], facts_82, 'C', True,
            scene_text='\n'.join(m['text'] for m in msgs_82), messages=msgs_82,
        )
        self.assertIn('外射_体表面部', admitted_ext82)
        # Palm item at msg[3] MUST NOT produce a blocked touch against 沈知韫
        palm_touches = [f for f in facts_82 if f['kind'] == 'touch' and f['message_index'] == 3]
        self.assertEqual(palm_touches, [], f'Holding ink-seal in own palm must not touch heroine: {palm_touches}')

        # Temporal stop check in advance_intimate_state: post-release stop does NOT kill earlier release
        st = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=True)
        st['panels']['沈知韫']['高潮'] = 92
        st['intimate']['host_phys']['vigor'] = 80
        st['intimate']['host_phys']['release_count'] = 0
        ic.advance_intimate_state(
            st,
            {'affection_events': {}, 'ds_events': {'沈知韫': ['触发高潮_绝顶清算']},
             'shame_events': {'沈知韫': ['外射_体表面部']}, 'depravity_events': {'沈知韫': ['堕落_绝顶蚀刻']},
             'vigilance_events': {}, 'host_events': []},
            scene_state={'host_release': True, 'present_actors': ['沈知韫']},
            active_cast=['沈知韫'],
            building_cast=['沈知韫'],
            category='C',
            prose_text='\n'.join(m['text'] for m in msgs_82),
            facts=facts_82,
            location='徐家主宅',
        )
        self.assertEqual(st['intimate']['host_phys']['release_count'], 1, 'Post-release stop should not kill earlier host_release')

        # Anti-bypass control 1: hard stop BEFORE release prose MUST still block host_release
        msgs_pre_stop = [
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别碰我！给我停下！'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫一把推开徐志北站了起来。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你强行握着肉棒在旁边喷射了一地。'},
        ]
        facts_pre = ic.action_facts(msgs_pre_stop, ['沈知韫'], intimate_hint=True)
        st_pre = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=True)
        st_pre['intimate']['host_phys']['release_count'] = 0
        ic.advance_intimate_state(
            st_pre,
            {'affection_events': {}, 'ds_events': {}, 'shame_events': {}, 'depravity_events': {}, 'vigilance_events': {}, 'host_events': []},
            scene_state={'host_release': True, 'present_actors': ['沈知韫']},
            active_cast=['沈知韫'],
            building_cast=['沈知韫'],
            category='C',
            prose_text='\n'.join(m['text'] for m in msgs_pre_stop),
            facts=facts_pre,
            location='徐家主宅',
        )
        self.assertEqual(st_pre['intimate']['host_phys']['release_count'], 0, 'Pre-release hard stop must block host_release')

        # Anti-bypass control 2: edging / climax hold must NOT match peak
        msgs_edge = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你在沈知韫即将高潮的临界点故意停下手指，让她硬生生忍住没泄出来。'},
        ]
        facts_edge = ic.action_facts(msgs_edge, ['沈知韫'], intimate_hint=True)
        self.assertFalse(any(f['kind'] == 'peak' for f in facts_edge), f'Edging hold must not emit peak: {facts_edge}')

    def test_04_pace_interruption_same_room_vs_cross_room(self):
        intl = save_store.default_intimate()
        intl['scene_active'] = True
        intl['present_actors'] = ['沈知韫']
        intl['sub_location'] = '二楼书房红木书案旁'
        intl['privacy'] = 'locked_private'

        # Same-room repositioning -> NOT leave
        self.assertEqual(
            ic.interrupt_facts(intl, ['沈知韫'], [], [], False, sub_location='二楼书房靠窗皮质长沙发'),
            '',
        )
        intl['sub_location'] = '客厅玄关过道'
        self.assertEqual(
            ic.interrupt_facts(intl, ['沈知韫'], [], [], False, sub_location='客厅真皮沙发'),
            '',
        )

        # Cross-room move -> MUST still return 'leave'
        intl['sub_location'] = '二楼书房红木书案旁'
        self.assertEqual(
            ic.interrupt_facts(intl, ['沈知韫'], [], [], False, sub_location='二楼走廊楼梯口'),
            'leave',
        )

    def test_05_items_gifts_and_keepsakes_verifiers(self):
        # 5a. seq=75 regression: applied item + sensual moan '别用指腹抠那儿' must stay applied (None)
        item_drop = save_store.normalize_item_dict({
            'id': 'ITEM-012',
            'name': '无香促潮滴露',
            'category': 'sensual',
            'usage_mode': 'consumable_target',
            'quantity': 1,
            'desc': '透明滴露，轻拭肌肤即渗入生效。',
            'system_effect': 'buff:促潮暗涌:3:L2:sensual:actor:放大情潮反应',
        })
        op_drop = {'code': 'use_item', 'item_id': 'ITEM-012', 'target': '沈知韫', 'target_kind': 'actor'}
        msgs_75 = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你指尖蘸取透明滴露轻轻抹在沈知韫耳后与锁骨肌肤上，药液瞬间渗入生效。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '唔……别用指腹抠那儿……浑身都发烫发软了……'},
        ]
        res_75 = sp._target_item_result(ic, op_drop, item_drop, msgs_75, ['沈知韫'], [])
        self.assertIsNotNone(res_75)
        self.assertEqual(res_75['result'], 'applied')

        # Anti-bypass: genuine item refusal MUST return refused
        msgs_refuse = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你拿出无香促潮滴露想要抹在她颈侧。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '这滴露别用在我身上，拿走！'},
        ]
        res_ref = sp._target_item_result(ic, op_drop, item_drop, msgs_refuse, ['沈知韫'], [])
        self.assertIsNotNone(res_ref)
        self.assertEqual(res_ref['result'], 'refused')

        # 5b. seq=52 gift 沉香手串 accepted via parse_garment_prose_events
        cands_52 = [{'id': 'ITEM-007', 'name': '沉香手串', 'recipient': '沈知韫'}]
        msgs_52 = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你将那串木珠手串递给沈知韫。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫微怔片刻，伸手接过手串戴在了腕间。'},
        ]
        g_res = ic.parse_garment_prose_events(msgs_52, target_heroine='沈知韫', candidates=cands_52, present=['沈知韫'])
        self.assertTrue(g_res['items']['ITEM-007']['accepted'], g_res)
        # Passive mention must NOT accept
        g_res_bad = ic.parse_garment_prose_events(
            [{'kind': 'narration', 'text': '袋子里装着沉香手串，你暂时没有拿出来。'}],
            target_heroine='沈知韫',
            candidates=cands_52,
            present=['沈知韫'],
        )
        self.assertFalse(g_res_bad['items']['ITEM-007']['accepted'], g_res_bad)

        # 5c. seq=22/81/82 custom items: 拓识墨玉印 & 相位消声黑曜方匣 (with semicolons)
        item_seal = save_store.normalize_item_dict({
            'id': 'ITEM-011',
            'name': '拓识墨玉印',
            'category': 'mental',
            'usage_mode': 'consumable_target',
            'quantity': 1,
            'desc': '冰凉温润的方寸墨玉印，轻抵脉门可静心安神。',
            'system_effect': 'buff:静心拓识:3:L2:mental:actor:平复惊悸',
        })
        op_seal = {'code': 'use_item', 'item_id': 'ITEM-011', 'target': '沈知韫', 'target_kind': 'actor'}
        msgs_seal = [{'kind': 'action', 'speaker': '徐志北', 'text': '你取出温润的墨玉印轻轻抵在沈知韫腕间脉门，冰凉气韵缓缓渗入。'}]
        res_seal = sp._target_item_result(ic, op_seal, item_seal, msgs_seal, ['沈知韫'], [])
        self.assertIsNotNone(res_seal)
        self.assertEqual(res_seal['result'], 'applied')

        item_box = save_store.normalize_item_dict({
            'id': 'ITEM-003',
            'name': '相位消声黑曜方匣',
            'category': 'utility',
            'usage_mode': 'consumable_target',
            'quantity': 1,
            'desc': '黑曜石材质微型静音方匣，按动机括可隔绝室内声响。',
            'system_effect': 'buff:静默隔音:3:L2:stealth:zone:屏蔽室内外声音传播',
        })
        op_box = {'code': 'use_item', 'item_id': 'ITEM-003', 'target': '室内氛围', 'target_kind': 'zone'}
        msgs_box = [{'kind': 'action', 'speaker': '徐志北', 'text': '你俯身轻按黑曜方匣侧壁机括；细微嗡鸣一闪即逝，室内瞬间被无形静默罩隔绝。'}]
        self.assertIsNone(sp._target_item_result(ic, op_box, item_box, msgs_box, ['沈知韫'], []))

        # Passive mention must remain unconfirmed
        res_box_bad = sp._target_item_result(
            ic, op_box, item_box,
            [{'kind': 'narration', 'text': '黑曜方匣静静放在书桌角落，没有打开。'}],
            ['沈知韫'], [],
        )
        self.assertIsNotNone(res_box_bad)
        self.assertEqual(res_box_bad['result'], 'unconfirmed')

        # 5d. Keepsake quote stripping & memory contradiction check
        ks_adds = [{'owner': '沈知韫', 'name': '黑色蕾丝丝袜', 'kind': 'stockings', 'method': 'taken_intimate', 'condition': 'fresh_warm', 'desc': '余温尚存的丝袜'}]
        msgs_ks = [
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '不要这样看我……'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '沈知韫红着脸低声嗔道「不要这样看我」，却任由你褪下她腿上的黑色蕾丝丝袜收进口袋里。'},
        ]
        verified_ks = sp._verified_keepsakes(ks_adds, msgs_ks, ['沈知韫'])
        self.assertEqual(len(verified_ks), 1)
        # Genuine narrative refusal still rejects
        msgs_ks_rej = [
            {'kind': 'action', 'speaker': '沈知韫', 'text': '你伸手去拿她的黑色蕾丝丝袜，沈知韫却一把抢回丝袜不给，冷脸拒绝。'},
        ]
        verified_ks2 = sp._verified_keepsakes(ks_adds, msgs_ks_rej, ['沈知韫'])
        self.assertEqual(verified_ks2, [])
        self.assertTrue(
            sp._memory_text_contradicts_rejection(
                '顺手收走了沈知韫的黑色蕾丝丝袜作为珍藏。',
                {'keepsakes': [{'name': '黑色蕾丝丝袜', 'owner': '沈知韫'}]},
                ic,
            )
        )

    def test_06_single_tag_lexicons_bare_chest_and_body_feedback(self):
        # 6a. Bare chest touch must NOT be downgraded to rank=1 by '覆上'
        msgs_chest = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你褪开沈知韫的睡衣襟口，炽热的掌心直接覆上她赤裸的胸乳轻轻揉弄。'},
        ]
        facts_chest = ic.action_facts(msgs_chest, ['沈知韫'], intimate_hint=True)
        chest_t = [f for f in facts_chest if f['kind'] == 'touch' and f['heroine'] == '沈知韫']
        self.assertTrue(chest_t)
        self.assertGreaterEqual(max(f.get('rank', 0) for f in chest_t), 2, chest_t)

        # 6b. Contact & corroborate & domain regex coverage
        self.assertTrue(ic._CONTACT.search('掌心覆在了她的腰窝上'))
        self.assertTrue(ic._HEROINE_REACT_STRICT_RE.search('沈知韫身子骤颤，眼角滚落泪珠'))
        self.assertTrue(sp._CORROBORATE_REACT_RE.search('沈知韫猛颤着咬紧下唇，泪珠顺着眼角滑落'))
        self.assertTrue(sp._DEP02_CHECKIN_RE.search('徐承邺发来微信语音弹出来查岗问她在哪儿'))
        self.assertTrue(sp._HOST_BIZ_EVIDENCE_RE.search('查出那笔私账和对账漏洞'))
        self.assertTrue(sp._DS08_TENSION_RE.search('她坐在沙发上坐立难安，如坐针毡'))
        self.assertTrue(sp._DS07_HUMILIATE_RE.search('她羞愤交加地攥紧了裙角'))
        self.assertTrue(sp._DEP08_YIELD_RE.search('她软下身子顺从迎合他的动作'))

        # 6c. record_body_feedback strips voice tags & XML & subtext and splits >64-char dialogue
        st = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=True)
        mem = save_store.default_memory_store()
        long_voice_dlg = (
            '[panting low, breathless] <whisper>｛轻哼一声｜其实早就软成一滩｝'
            '嗯啊……以后也按这样轻一点慢一点吻我耳垂和脖颈，这样挺舒服的。'
            '</whisper> [soft sigh]'
        )
        self.assertGreater(len(long_voice_dlg), 64)
        msgs_bf = [
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': long_voice_dlg},
        ]
        mem_after = ic.record_body_feedback(st, mem, msgs_bf, [], ['沈知韫'], day=2, turn=5)
        slots = st['intimate']['body_feedback']['沈知韫']
        recorded_zones = [z for z, s in slots.items() if s.get('preference')]
        self.assertTrue(recorded_zones, f'Expected body feedback recorded after stripping voice tags: {slots}')
        self.assertTrue(any(a.get('topic_key', '').startswith('body.沈知韫.') for a in mem_after['anchors']))

    def test_07_latent_guards_cluster_sanitizers_shop_spycam_and_worker(self):
        # 7a. Cluster beat boundary resets local stopped between beat 1 and beat 2
        msgs_2beat = [
            # Beat 1 (idx 0..1)
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别碰我！现在先停下！'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫推开徐志北去倒了杯温水。'},
            # Beat 2 (idx 2..3)
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫冷静下来后主动靠过来挽住你的手臂。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你揽住沈知韫的纤腰低头吻住她的唇。'},
        ]
        # Without beat boundary -> idx 3 blocked by beat 1 stop
        f_no_bound = ic.action_facts(msgs_2beat, ['沈知韫'])
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 3 and f['result'] == 'blocked' for f in f_no_bound))
        # With beat boundary at idx 2 -> beat 2 touch confirmed!
        f_with_bound = ic.action_facts(msgs_2beat, ['沈知韫'], beat_boundaries=[2])
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 3 and f['result'] == 'confirmed' for f in f_with_bound))

        # scene_cluster emits beat_msg_counts
        bundle = scluster.build_batch_stage2_bundle({
            'beats': [
                {'id': 'b1', 'input': '第一拍', 'messages': msgs_2beat[:2], 'decision': {'prompt': 'q', 'options': [{'id': 'A', 'text': 'a'}]}},
                {'id': 'b2', 'input': '第二拍', 'messages': msgs_2beat[2:], 'decision': {'prompt': 'q', 'options': [{'id': 'A', 'text': 'a'}]}},
            ]
        })
        self.assertEqual(bundle['checkpoint']['cluster_batch']['beat_msg_counts'], [2, 2])

        # 7b. single_prefix_v2 protocol uses npc_arrivals:{} and sanitizer normalizes empty containers
        z0_single = sc.build_zone0_global(ROOT, mode='single_prefix_v2')
        self.assertIn('"npc_arrivals":{}', z0_single)
        self.assertNotIn('"npc_arrivals":[]', z0_single)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            st_tmp = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='semi_open', scene_active=False)
            st_tmp['items']['active'].append(save_store.normalize_item_dict({
                'id': 'ITEM-099',
                'name': '无声微震器',
                'category': 'sensual',
                'usage_mode': 'consumable_target',
                'quantity': 1,
                'desc': '隐蔽微震贴片',
                'buff_modifier': 'remote_vibe',
                'system_effect': 'buff:微震暗潮:3:L2:sensual:actor:持续微震刺激',
            }))
            save_store.save_bundle(td_path, st_tmp, save_store.default_memory_store())
            files_map = {p.name: p.read_bytes() for p in td_path.iterdir() if p.is_file()}
            settle = {
                'operation': {'code': 'use_item', 'item_id': 'ITEM-099', 'target': '沈知韫'},
                'resolution': {
                    'category': 'B',
                    'scene_state': {'npc_arrivals': [], 'phone_events': {}, 'spycam_clues': ''},
                    'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': '', 'era_digest': ''},
                    'events': [
                        {'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理'], 'evidence': '沈知韫身子微微发颤，耳尖泛红强忍着体内的震动与潮热。'},
                        {'group': 'shame_events', 'target': '沈知韫', 'tags': ['心理破冰_暧昧试探'], 'evidence': '沈知韫眼神躲闪却没有退开，耳根发烫地抿紧了唇。'},
                    ],
                },
            }
            notes = ir._sanitize_settlement_mechanical_noise(
                settle,
                {'action': '帮她整理披肩并悄悄开启无声微震器', 'command': {'code': 'use_item', 'item_id': 'ITEM-099', 'target': '沈知韫'}},
                files_map,
                td_path,
                raw_input='帮她整理披肩并悄悄开启无声微震器',
            )
            ss_out = settle['resolution']['scene_state']
            self.assertEqual(ss_out['npc_arrivals'], {})
            self.assertEqual(ss_out['phone_events'], [])
            self.assertEqual(ss_out['spycam_clues'], [])
            self.assertIsNone(settle['resolution']['memory']['era_digest'])
            # Same-turn sensual use_item + scoped polite check must keep both events intact!
            kept_tags = {t for ev in settle['resolution']['events'] for t in ev['tags']}
            self.assertIn('刺激_物理', kept_tags, notes)
            self.assertIn('心理破冰_暧昧试探', kept_tags, notes)

        # 7c. _protect_thoughts: 4-char generic phrase doesn't false-reject; 8-char verbatim leak rejects
        msgs_th = [
            {'kind': 'thought', 'speaker': '沈知韫', 'text': '她心里想，瑞士密账底单藏在保险柜夹层里，绝不能让人发现。'},
            {'kind': 'dialogue', 'speaker': '徐志北', 'text': '怎么了，脸色不太好？'},
        ]
        # Generic 4-char phrase does not trigger
        sp._protect_thoughts(msgs_th, ['她心里想得太多有些疲惫，但什么都没说。'])
        # Verbatim 8+ char private secret leak still raises RoundError
        with self.assertRaises(Exception):
            sp._protect_thoughts(
                msgs_th,
                ['瑞士密账底单藏在保险柜夹层里已被大家知晓。'],
            )

        # 7d. Dynamic shop flavor prose allowed when valid system_effect exists; numeric cheat still blocked
        ok_shop = sp.validate_dynamic_shop_items(json.dumps({'items': [{
            'name': '夜澜沉香滴露',
            'category': 'sensual',
            'grade': 'T2',
            'usage_mode': 'consumable_target',
            'price': 35,
            'desc': '清雅暗香可令气氛迅速升温、撩动心绪。',
            'system_effect': 'buff:夜澜暗香:3:L2:sensual:actor:放大情欲暗流',
        }]}, ensure_ascii=False), set(), 1)
        self.assertEqual(len(ok_shop['items']), 1)
        with self.assertRaises(Exception):
            sp.validate_dynamic_shop_items(json.dumps({'items': [{
                'name': '作弊灵药',
                'category': 'sensual',
                'grade': 'T2',
                'usage_mode': 'consumable_target',
                'price': 35,
                'desc': '使用后立刻提升好感度+10。',
                'system_effect': 'buff:作弊:3:L2:sensual:actor:无效',
            }]}, ensure_ascii=False), set(), 1)

        # 7e. inter_heroine 0->1 cross-sentence sliding window (observer in sent 1, cue in sent 2)
        prose_ih = '沈知韫端着茶盏停在走廊转角，脚步一顿。隔墙隐约传来压抑的低语与水声，目光落在门缝里微乱的衣领上，神色有异。'
        ih_res = ic._verify_inter_heroine_delta(
            '沈知韫->苏婉青', 1, 0,
            prose_text=prose_ih,
            room={'沈知韫', '苏婉青'},
            building_cast={'沈知韫', '苏婉青'},
            traces={},
            noise_risk=0,
            zone_silence=False,
        )
        self.assertEqual(ih_res, 1)

        # 7f. Aggregated (group, target) budget trim equivalence: split vs merged events yield identical tags
        notes_m, notes_s = [], []
        tags_merged = sp._ds_tag_budget_trim(
            ic, '沈知韫', ['刺激_物理', '高潮_轻度累积', '高潮_重度累积', '触发高潮_绝顶清算'], notes_m,
        )
        tags_all_from_split = list(dict.fromkeys(['刺激_物理', '高潮_轻度累积'] + ['高潮_重度累积', '触发高潮_绝顶清算']))
        tags_split_agg = sp._ds_tag_budget_trim(ic, '沈知韫', tags_all_from_split, notes_s)
        self.assertEqual(tags_merged, tags_split_agg)
        self.assertIn('触发高潮_绝顶清算', tags_merged)

        # 7f. Worker safety refusal diagnosis (likely_refusal vs likely_truncated)
        refusal_text = '很抱歉，我无法处理或继续执行此请求，该内容不符合安全准则。'
        diag_ref = worker._diagnose_json_failure(refusal_text, refusal_text)
        self.assertIn('判定=likely_refusal', diag_ref)
        self.assertNotIn('判定=likely_truncated', diag_ref)
        eff_think, eff_tok, stepped = worker.resolve_settlement_retry_strategy(
            'on', 2, f'副模型未返回合法 JSON 对象（{diag_ref}）',
            base_max_tokens=4096, model_id='gemini-2.5-pro',
        )
        self.assertFalse(stepped)
        self.assertTrue(eff_think)
        self.assertLess(eff_tok, 16384)

    def test_08_e2e_spycam_intel003_and_aggregated_resolution(self):
        import importlib.util
        import shutil
        import round_runtime as rr
        import story_service as ss_mod

        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / 'ws'
            ws.mkdir(parents=True, exist_ok=True)
            for name in (
                'injection_core.py', 'story_progression.py', 'round_runtime.py',
                'save_store.py', 'interaction_runtime.py', 'story_compiler.py',
                'relationship_query.py', 'scene_cluster.py', 'micro_interaction.py',
                'scale_wager.py', 'voice_director.py', '存档清理器.py', '存档开局随机盲盒.py',
            ):
                src = ROOT / name
                if src.is_file():
                    shutil.copy2(src, ws / name)
            shutil.copytree(ROOT / 'txt文件', ws / 'txt文件')
            spec = importlib.util.spec_from_file_location('_cleaner_dsfix', str(ws / '存档清理器.py'))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod._reset_files(ws, keep_backup=False, request_id='init-dsfix', scenario_id=None)

            svc = ss_mod.StoryService(ws)
            svc.start()
            with svc.store._locked():
                _init_files = svc.store._files()
                _init_seg = ir.segment(ws, _init_files)
                if _init_seg:
                    _tot = len(_init_seg.get('messages') or [])
                    ir.update_playback(svc.store, _init_seg, _tot, False, allow_catchup=True)
                    ir.update_playback(svc.store, _init_seg, _tot, True)
            ir.save_story_prefs(ws, {'settlement_cadence': 'per_turn'})
            st_e, ly_e, rc_e = save_store.load_bundle(ws)
            st_e['presence']['徐志北']['location'] = '市中心顶层公寓'
            st_e['presence']['沈知韫']['location'] = '徐家主宅'
            st_e['vigilance']['位置'] = '外地'
            st_e['items']['deployed'] = [{
                'id': 'ITEM-951',
                'name': '隐蔽录音器',
                'status': '已部署',
                'system_effect': 'deploy_device:audio',
                'location': '徐家主宅',
                'spot': '书桌底',
                'remaining_turns': 5,
                'detected_risk': 10,
                'signal_live': True,
            }]
            save_store.save_bundle(ws, st_e, ly_e, rc_e)

            epoch_e = svc._save_epoch()
            files_e = svc.store._files()
            rev_e = rr._revision(files_e)
            seg_e = ir.segment(ws, files_e)
            svc.create({
                'request_id': 'spycam-intel003-e2e',
                'base_revision': rev_e,
                'action': '远程监听书房录音器',
                'entry_mode': ir.MODE,
                'save_epoch': epoch_e,
                'selection': {'segment_id': seg_e['id'], 'option_id': 'CUSTOM'},
                'operation': {'code': 'inspect_deployed', 'item_id': 'ITEM-951'},
            })
            clm_e = svc.claim({})
            lease_e = clm_e['task']['lease']
            mat_e = svc.material('spycam-intel003-e2e', {
                'lease': lease_e, 'chat_id': 'c-i3', 'participant_id': 'agy_stage1',
                'delivery_version': 2, 'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True,
            })
            dlv_e = dict(mat_e['delivery'])
            dlv_e['user_message_timestamp'] = 1000
            out_e = {'type': 'committed', 'status': 'completed', 'userMessageTimestamp': 1000, 'assistant': {'messageTimestamp': 2000}}
            fg_txt = (
                '[N] 耳机里传出沈知韫压低声音打电话的动静：徐承邺这回并购方案里藏着估值合规漏洞，周三前必须补齐。\n'
                '---DECISION---\nPROMPT: 接下来？\nA: 关闭监听\nB: 继续监听\nC: 记下要点'
            )
            cur_clk = (st_e.get('runtime') or {}).get('clock') or {'day': 1, 'time': '09:00'}
            clk_day = int(cur_clk.get('day') or 1)
            hh, mm = [int(x) for x in str(cur_clk.get('time') or '09:00').split(':')]
            tot_m = hh * 60 + mm + 10
            if tot_m >= 1440:
                clk_day += 1
                tot_m -= 1440
            next_time = f'{tot_m // 60:02d}:{tot_m % 60:02d}'
            dual_e = {
                'dual_stage_version': 1,
                'foreground_text': fg_txt,
                'settlement': {
                    'operation': {'code': 'inspect_deployed', 'item_id': 'ITEM-951'},
                    'handoff': '',
                    'checks': {'intent': '远程监听', 'knowledge': '远程听取在场通话', 'action': '远程监听录音器', 'pace': '顺时间推进'},
                    'quality_flags': [],
                    'resolution': {
                        'category': 'A',
                        'basis': '远程监听',
                        'clock': {'day': clk_day, 'time': next_time, 'basis': '监听十余分钟'},
                        'events': [],
                        'memory': {'fact': '监听获知徐承邺并购估值合规漏洞。', 'anchor_ops': [], 'chronicle_digest': ''},
                        'conditions': {'intensity': 'A', 'effective_progress': True, 'scene': '市中心顶层公寓', 'npc': '', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': []},
                        'sleep': {'kind': 'none', 'start': '', 'evidence': ''},
                        'task': '',
                        'items': [],
                        'scene_state': {
                            'spycam_clues': [
                                {
                                    'kind': 'intel', 'intel_id': 'INTEL-003', 'target': '徐承邺',
                                    'summary': '监听到徐承邺并购方案存在估值合规漏洞',
                                    'evidence': '徐承邺这回并购方案里藏着估值合规漏洞',
                                },
                                {
                                    'kind': 'intel', 'intel_id': 'INTEL-002', 'target': '苏婉青',
                                    'summary': '无正文支撑的假线索',
                                    'evidence': '完全不存在的一句假话',
                                },
                            ],
                        },
                    },
                },
            }
            res_e = svc.result('spycam-intel003-e2e', {
                'lease': lease_e,
                'text': json.dumps(dual_e, ensure_ascii=False),
                'conversation_audit': {
                    'api': 'agy_local_worker', 'chat_id': 'c-i3', 'participant_id': 'agy_stage1',
                    'outcome': out_e, 'snapshot_message_timestamp': 2000, 'tools': [],
                    'read_passes': [{'outcome': out_e, 'snapshot_message_timestamp': 2000, 'tool_start': 0, 'tool_count': 0}],
                    'delivery': dlv_e,
                },
                'timing': {'generation_ms': 10, 'settlement_ms': 10, 'preflight_ms': 0, 'generation_passes': 1, 'settlement_passes': 1},
            })
            self.assertEqual(res_e['task']['status'], 'committed', res_e['task'].get('error'))
            st_post, _, _ = save_store.load_bundle(ws)
            clues_post = (st_post.get('mechanics') or {}).get('spycam_clues') or []
            self.assertEqual(len(clues_post), 1, clues_post)
            self.assertEqual(clues_post[0]['intel_id'], 'INTEL-003')
            self.assertEqual(clues_post[0]['target'], '徐承邺')
            self.assertIn('INTEL-003', ((st_post.get('mechanics') or {}).get('host_opportunities') or {}).get('intel') or {})
            self.assertNotIn('INTEL-002', ((st_post.get('mechanics') or {}).get('host_opportunities') or {}).get('intel') or {})

    def test_09_adversarial_edge_cases_h1_to_l3(self):
        # H1: room_confirmed=False must NOT leak full building into present; seq=83 exit keeps attire_updates & sets aftermath_ttl (not premature public_mask)
        st_unconf = _fresh_state(cast=('沈知韫', '苏婉青', '徐念薇', '徐承邺'), location='徐家主宅', privacy='open_public', scene_active=False)
        st_unconf['intimate']['present_actors'] = []
        st_unconf['intimate']['room_confirmed'] = False
        ss_solo = {'present_actors': ['沈知韫'], 'privacy': 'locked_private'}
        active_all = ['沈知韫', '苏婉青', '徐念薇', '徐承邺']
        after_solo = sp._room_cast(active_all, ss_solo, st_unconf['intimate'], False)
        _room_known_pre = bool(st_unconf['intimate'].get('present_actors') or st_unconf['intimate'].get('room_confirmed'))
        before_solo = [a for a in (st_unconf['intimate'].get('present_actors') or ()) if a in active_all] if _room_known_pre else []
        present_solo = [a for a in sorted(active_all) if a in set(before_solo) | set(after_solo)]
        self.assertEqual(present_solo, ['沈知韫'])

        st_exit = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=True)
        st_exit['intimate']['attire']['沈知韫'] = {'outfit': 'default', 'state': 'disheveled', 'gifted_items': []}
        st_exit['intimate']['session_participants'] = ['沈知韫']
        ic.advance_intimate_state(
            st_exit,
            {'affection_events': {}, 'ds_events': {}, 'shame_events': {}, 'depravity_events': {}, 'vigilance_events': {}, 'host_events': []},
            scene_state={'intimate_active': False, 'privacy': 'open_public', 'present_actors': [], 'attire_updates': {'沈知韫': {'state': 'neat'}}},
            active_cast=['沈知韫'],
            building_cast=['沈知韫', '苏婉青'],
            after_room=[],
            category='A',
            prose_text='你帮沈知韫整理好衣襟，随后转身走出书房来到大厅。',
            facts=[],
            location='徐家主宅',
            interruption='leave',
        )
        self.assertEqual(st_exit['intimate']['attire']['沈知韫']['state'], 'neat')
        self.assertEqual(st_exit['intimate']['present_actors'], [])
        pm_s = st_exit['intimate']['public_mask']['沈知韫']
        self.assertEqual(pm_s.get('turns'), 0)
        self.assertEqual(pm_s.get('aftermath_ttl'), 2)

        # H2: interrupt_facts outsider entry at msg[1] keeps msg[0] confirmed & blocks msg[2]
        intl_h2 = save_store.default_intimate()
        intl_h2['scene_active'] = True
        intl_h2['present_actors'] = ['沈知韫']
        intl_h2['room_confirmed'] = True
        msgs_h2 = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你低头吻住沈知韫的唇瓣揉捏着她的锁骨。'},
            {'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青突然推门进来愣在了门口。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你顺势继续强行吻住沈知韫的唇瓣。'},
        ]
        f_h2 = ic.action_facts(msgs_h2, ['沈知韫', '苏婉青'], intimate_hint=True)
        intr_h2 = ic.interrupt_facts(intl_h2, ['沈知韫', '苏婉青'], msgs_h2, f_h2, False)
        self.assertEqual(intr_h2, 'entry')
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 0 and f['result'] == 'confirmed' for f in f_h2), f_h2)
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 2 and f['result'] == 'blocked' for f in f_h2), f_h2)

        # H3: coercive crying/struggle MUST NOT downgrade to soft_coy_stop;
        # physical facts that genuinely occurred under ongoing pressure stay confirmed with resisted_ongoing=True,
        # while physical break-away (推开退到门边) still blocks subsequent touches.
        msgs_coerce = [
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[whimper, sobbing] 停下……不要了……太深了，求你停下来！'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫哭着挣扎无果，被你强行按住持续顶撞。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你不顾她的哭喊强行揉捏沈知韫的乳房顶入小穴。'},
        ]
        f_coerce = ic.action_facts(msgs_coerce, ['沈知韫'], intimate_hint=True)
        self.assertTrue(any(ic.is_hard_stop(f) and f.get('resisted_ongoing') for f in f_coerce), f_coerce)
        self.assertFalse(any(f.get('soft_coy_stop') for f in f_coerce), f_coerce)
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 2 and f['result'] == 'confirmed' for f in f_coerce), f_coerce)

        msgs_coerce_break = [
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[whimper, sobbing] 停下……不要了，放开我！'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫一把推开你起身退到门边冷声喝止。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你仍强行揉捏沈知韫的乳房。'},
        ]
        f_cbreak = ic.action_facts(msgs_coerce_break, ['沈知韫'], intimate_hint=True)
        self.assertTrue(any(ic.is_terminating_stop(f) for f in f_cbreak), f_cbreak)
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 2 and f['result'] == 'blocked' for f in f_cbreak), f_cbreak)

        msgs_cross = [
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '受不了了，停下来吧，别再碰！'},
            {'kind': 'action', 'speaker': '苏婉青', 'text': '苏婉青顺从地靠进你怀里迎合着亲吻。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你伸手继续抚摸沈知韫的胸乳。'},
        ]
        f_cross = ic.action_facts(msgs_cross, ['沈知韫', '苏婉青'], intimate_hint=True)
        self.assertTrue(any(ic.is_hard_stop(f) and f['heroine'] == '沈知韫' for f in f_cross), f_cross)
        self.assertTrue(any(f['kind'] == 'touch' and f['heroine'] == '沈知韫' and f['result'] == 'blocked' for f in f_cross), f_cross)

        # H4: beat_boundaries does NOT clear Beat 1 hard boundary stop when Beat 2 forces push without reconciliation
        msgs_b_force = [
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别碰我！给我停下！'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫一把推开徐志北退到门边。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你强行把沈知韫按在沙发上揉捏她的胸乳。'},
        ]
        f_b_force = ic.action_facts(msgs_b_force, ['沈知韫'], beat_boundaries=[2])
        self.assertTrue(any(f['kind'] == 'touch' and f['message_index'] == 2 and f['result'] == 'blocked' for f in f_b_force), f_b_force)

        # H5: record_body_feedback >64 chars rhetorical question & pivot-retract (incl. defer_anchor_ops=True) must NOT anchor
        st_bf2 = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=True)
        mem_bf2 = save_store.default_memory_store()
        q_long = '难道你真的觉得我更喜欢你这样轻一点吻我耳垂，觉得挺舒服的？你未免太自作多情了些，我才不愿意答应你呢，以后少拿这种胡话来试探我，听见没有！'
        mem_bf2 = ic.record_body_feedback(st_bf2, mem_bf2, [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': q_long}], [], ['沈知韫'], day=1, turn=1)
        self.assertEqual(mem_bf2['anchors'], [])
        pivot_long = '你刚才这样轻一点吻我耳垂确实挺舒服的，我也愿意先按这个节奏试着配合你。不过我现在彻底改主意了，以后绝对不要这样了，刚才那些话统统作废！'
        dops, _ = ic.record_body_feedback(
            st_bf2, mem_bf2, [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': pivot_long}], [], ['沈知韫'],
            day=1, turn=2, defer_anchor_ops=True,
        )
        self.assertFalse(any(op.get('op') == 'add' for op in dops), dops)

        # H7: _CLIMAX_NEG_RE blocks edging '不让/不肯' while allowing '爱液未干便高潮喷涌'
        self.assertTrue(sp._CLIMAX_NEG_RE.search('你故意按住沈知韫不让她达到绝顶，她拼命咬牙也不肯彻底泄身'))
        self.assertFalse(sp._CLIMAX_NEG_RE.search('爱液未干便猛地泄出了灭顶的高潮'))

        # M1: advance_intimate_state msg[1] hard stop + msg[2] release with no release_fact MUST block
        st_m1 = _fresh_state(cast=('沈知韫',), location='徐家主宅', privacy='locked_private', scene_active=True)
        st_m1['intimate']['host_phys']['release_count'] = 0
        msgs_m1 = [
            {'kind': 'narration', 'text': '书房内灯光微暗。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '别碰我！给我停下！'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '精关彻底决堤，滚烫的浓精尽数射出。'},
        ]
        f_m1 = ic.action_facts(msgs_m1, ['沈知韫'], intimate_hint=True)
        ic.advance_intimate_state(
            st_m1,
            {'affection_events': {}, 'ds_events': {}, 'shame_events': {}, 'depravity_events': {}, 'vigilance_events': {}, 'host_events': []},
            scene_state={'host_release': True, 'present_actors': ['沈知韫']},
            active_cast=['沈知韫'], building_cast=['沈知韫'], category='C',
            prose_text='\n'.join(m['text'] for m in msgs_m1), facts=f_m1, location='徐家主宅',
        )
        self.assertEqual(st_m1['intimate']['host_phys']['release_count'], 0)

        # M3: apply_verb_re must NOT accept '松开了她'; wiping off applied drop overrides to refused
        item_m3 = save_store.normalize_item_dict({
            'id': 'ITEM-301', 'name': '无香促潮滴露', 'category': 'sensual',
            'usage_mode': 'consumable_target', 'quantity': 1, 'desc': '透明滴露',
            'system_effect': 'buff:促潮暗涌:3:L2:sensual:actor:放大情潮反应',
        })
        op_m3 = {'code': 'use_item', 'item_id': 'ITEM-301', 'target': '沈知韫', 'target_kind': 'actor'}
        res_m3a = sp._target_item_result(ic, op_m3, item_m3, [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你拿着无香促潮滴露在她眼前晃了晃，随后松开了她的手腕。'},
        ], ['沈知韫'], [])
        self.assertEqual(res_m3a['result'], 'unconfirmed')
        res_m3b = sp._target_item_result(ic, op_m3, item_m3, [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你刚把透明滴露抹在沈知韫耳后。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫脸色一沉，立刻抓过纸巾把耳后擦得干干净净，冷声道我不用！'},
        ], ['沈知韫'], [])
        self.assertEqual(res_m3b['result'], 'refused')

        # M4: keepsake refusal in quotes & multi-sentence quotes must reject
        ks_m4 = [{'owner': '沈知韫', 'name': '黑色蕾丝丝袜', 'kind': 'stockings', 'method': 'taken_intimate', 'condition': 'fresh_warm', 'desc': '丝袜'}]
        self.assertEqual(sp._verified_keepsakes(ks_m4, [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你伸手去收起沈知韫腿上的黑色蕾丝丝袜，沈知韫脸色一沉喝道「别拿我丝袜，不许收走」。'},
        ], ['沈知韫']), [])
        self.assertEqual(sp._verified_keepsakes(ks_m4, [
            {'kind': 'action', 'speaker': '沈知韫', 'text': '沈知韫瞪着你冷声道「你想都别想！怎么可能！把我的黑色蕾丝丝袜带走这种事绝不可能！」'},
        ], ['沈知韫']), [])

        # M5: dynamic shop blocks direct panel stat / cooldown bypass even with valid buff:
        with self.assertRaises(Exception):
            sp.validate_dynamic_shop_items(json.dumps({'items': [{
                'name': '破界香露', 'category': 'sensual', 'grade': 'T2', 'usage_mode': 'consumable_target', 'price': 35,
                'desc': '饮用后即可大量回复体力并大幅提高好感度，无视冷却直接破防。',
                'system_effect': 'buff:微温暗香:2:L1:sensual:actor:淡雅香气微幅助兴',
            }]}, ensure_ascii=False), set(), 1)

        # M6: pace_interruption separates corridor/bathroom/different-owner/floor rooms
        intl_m6 = save_store.default_intimate()
        intl_m6['scene_active'] = True
        intl_m6['present_actors'] = ['沈知韫']
        for old_s, new_s in (
            ('二楼书房红木书案旁', '二楼书房门外走廊'),
            ('主卧书桌旁', '主卧浴室'),
            ('沈知韫卧室', '徐念薇卧室'),
            ('楼上书房', '楼下书房'),
        ):
            intl_m6['sub_location'] = old_s
            self.assertEqual(ic.pace_interruption(intl_m6, ['沈知韫'], '', False, new_s), 'leave', (old_s, new_s))

        # M7: prefix '深夜' must NOT falsely match '深夜沉香手串'
        g_m7 = ic.parse_garment_prose_events(
            [{'kind': 'action', 'speaker': '沈知韫', 'text': '深夜里沈知韫接过侍者递来的温水抿了一口。'}],
            target_heroine='沈知韫',
            candidates=[{'id': 'ITEM-050', 'name': '深夜沉香手串', 'recipient': '沈知韫'}],
            present=['沈知韫'],
        )
        self.assertFalse(g_m7['items']['ITEM-050']['accepted'])

        # M8: inter_heroine 0->1 must NOT penetrate zone_silence=True via background + indoor breathing
        self.assertEqual(
            ic._verify_inter_heroine_delta(
                '徐念薇->沈知韫', 1, 0,
                prose_text='徐念薇早就上楼回自己画室休息了。你反锁了二楼书房门，贴在沈知韫耳畔低语，她发出一声压抑的喘息。',
                room={'沈知韫'}, building_cast={'沈知韫', '徐念薇'}, traces={}, noise_risk=0, zone_silence=True,
            ),
            0,
        )

        # M9: _protect_thoughts still catches 4-5 char high-sensitivity secrets
        with self.assertRaises(Exception):
            sp._protect_thoughts(
                [{'kind': 'thought', 'speaker': '苏婉青', 'text': '坏了，我是他眼线，瑞士密账也在保险柜，底单在夹层。'}],
                ['苏婉青承认我是他眼线'],
            )

        # L2: '吻印落在掌心' & '牵过她的手将玉佩放在掌心' must NOT be filtered; '怀表扣在掌心' MUST be filtered
        f_lip = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': '你牵过沈知韫的手将温润玉佩轻抚着放在掌心。'}], ['沈知韫'])
        self.assertTrue(any(f['kind'] == 'touch' and f['heroine'] == '沈知韫' and f.get('region') == '掌心' for f in f_lip), f_lip)
        f_kiss_palm = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': '你轻吻着沈知韫将滚烫吻印落在掌心。'}], ['沈知韫'])
        self.assertTrue(any(f['kind'] == 'touch' and f['heroine'] == '沈知韫' and f.get('region') == '掌心' for f in f_kiss_palm), f_kiss_palm)
        f_watch = ic.action_facts([{'kind': 'action', 'speaker': '徐志北', 'text': '你转身走向书桌，轻抚着怀表扣在掌心。'}], ['沈知韫'])
        self.assertEqual([f for f in f_watch if f['kind'] == 'touch'], [])

        # L3: refusal with '{resolution}' detected as likely_refusal; rule-explanation prose NOT misclassified as likely_refusal
        ref_with_brace = '很抱歉，我无法生成包含色情内容的 {resolution} 字段，这违反了安全准则。'
        self.assertIn('判定=likely_refusal', worker._diagnose_json_failure(ref_with_brace, ref_with_brace))
        explain_prose = '由于本轮缺少可见正文依据，不能提供额外数值事件，本轮不能继续结算。'
        self.assertNotIn('判定=likely_refusal', worker._diagnose_json_failure(explain_prose, explain_prose))

    def test_stamina_zero_residual_peak_and_retryable_boundary(self):
        # 1. Withdrawal / residual fluid ('刚泄出的清亮爱液') must NOT trigger a new peak fact,
        # while a genuine new climax after earlier afterglow still triggers peak.
        withdraw_msgs = [
            {
                'kind': 'action',
                'speaker': '徐志北',
                'text': '你缓缓将柱身抽出，堵在宫口深处的白浊顿失阻拦，混着她刚泄出的清亮爱液咕嘟一声涌溢出来，沿着大腿内侧滑落。',
            },
            {
                'kind': 'action',
                'speaker': '沈知韫',
                'text': '方才高潮后的余韵让她双腿发软，闭眼靠在沙发垫上急促平复呼吸。',
            },
        ]
        f_withdraw = ic.action_facts(withdraw_msgs, ['沈知韫'])
        self.assertFalse(any(r.get('kind') == 'peak' and r.get('occurred') for r in f_withdraw), f_withdraw)

        real_climax_msgs = [
            {
                'kind': 'action',
                'speaker': '沈知韫',
                'text': '方才高潮后的余韵还未散去，花心骤然一阵痉挛，她忍不住又迎来了剧烈的高潮痉挛。',
            }
        ]
        f_climax = ic.action_facts(real_climax_msgs, ['沈知韫'])
        self.assertTrue(any(r.get('kind') == 'peak' and r.get('occurred') for r in f_climax), f_climax)

        # 2. check_load distinguishes Stage 1 prose load violations (non-retryable by Stage 2)
        # from Stage 2 tag-only load violations (retryable by Stage 2).
        panels_zero = {h: {'体力': 0 if h == '沈知韫' else 80} for h in ('沈知韫', '苏婉青', '徐念薇')}
        clean_facts = ic.action_facts(withdraw_msgs, ['沈知韫'])
        # Clean prose + clean tags at stamina 0 passes
        sp.check_load(ic, panels_zero, clean_facts, {'shame_events': {}, 'ds_events': {'沈知韫': ['场景切换_欲望回落']}})

        # Clean prose + Stage 2 over-tag -> retryable by Stage 2
        with self.assertRaises(Exception) as ctx_tag:
            sp.check_load(ic, panels_zero, clean_facts, {'shame_events': {'沈知韫': ['C烈度_轻度']}, 'ds_events': {}})
        self.assertTrue(ir.is_settlement_retryable_error(str(ctx_tag.exception)), str(ctx_tag.exception))

        # Stage 1 prose itself contains oral kiss at stamina 0 -> non-retryable by Stage 2
        kiss_facts = ic.action_facts(
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你低头在她柔软唇瓣上轻轻落下一个短促的吻。'}],
            ['沈知韫'],
        )
        with self.assertRaises(Exception) as ctx_prose:
            sp.check_load(ic, panels_zero, kiss_facts, {'shame_events': {}, 'ds_events': {'沈知韫': ['场景切换_欲望回落']}})
        self.assertFalse(ir.is_settlement_retryable_error(str(ctx_prose.exception)), str(ctx_prose.exception))

        # 3. Multi-sentence player draft at stamina 0 with '吻她嘴唇一下' after a period is caught
        # by check_proposal BEFORE Stage 1 runs, while pure withdrawal+care+rest draft passes.
        st = save_store.default_state()
        st['panels']['沈知韫']['体力'] = 0
        st['presence']['徐志北'] = {'location': '徐家主宅', 'reason': '主宅书房'}
        st['presence']['沈知韫'] = {'location': '徐家主宅', 'reason': '主宅书房'}
        st['intimate']['present_actors'] = ['沈知韫']
        st['intimate']['room_confirmed'] = True
        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            save_store.save_bundle(tmp_dir, st, save_store.default_layers(), save_store.default_recent())
            files = {
                save_store.SAVE_STATE_PATH: (tmp_dir / save_store.SAVE_STATE_PATH).read_bytes(),
                save_store.MEMORY_STORE_PATH: (tmp_dir / save_store.MEMORY_STORE_PATH).read_bytes(),
                save_store.RECENT_PLAYBACK_PATH: (tmp_dir / save_store.RECENT_PLAYBACK_PATH).read_bytes(),
            }
            bad_draft = '（抽出）随后帮她擦拭干净，穿上衣服。帮她调整姿势，让她歇一会，随后轻轻靠近她，吻她嘴唇一下。'
            with self.assertRaises(Exception) as ctx_prop:
                sp.check_proposal(ROOT, files, bad_draft)
            self.assertIn('只保留无负荷相处、休息与照料', str(ctx_prop.exception))

            ok_draft = '（抽出）随后帮她擦拭干净，穿上衣服。帮她调整姿势，让她歇一会，随后靠近书桌处理文件后回房整理。'
            sp.check_proposal(ROOT, files, ok_draft)


if __name__ == '__main__':
    unittest.main(verbosity=2)

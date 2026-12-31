"""专项回归：内射与重度性交实证放行、_STOP防误杀与亲密态保活、aff_hist回合号统一、催情减罚、SHAME_14门禁、权力天平与禁忌成人引导。"""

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


SHEN = '沈知韫'
SU = '苏婉青'


def _fresh_state(*, cast=(SHEN,), location='徐家主宅', privacy='locked_private', scene_active=True):
    st = save_store.default_state()
    st['presence']['徐志北']['location'] = location
    for h in save_store.HEROINES:
        st['presence'][h]['location'] = location if h in cast else '外地'
    st['intimate']['privacy'] = privacy
    st['intimate']['present_actors'] = list(cast)
    st['intimate']['room_confirmed'] = True
    st['intimate']['scene_active'] = scene_active
    st['intimate']['session_participants'] = list(cast) if scene_active else []
    st['intimate']['session_beats'] = 1 if scene_active else 0
    return st


class TestIntimateCreampieAndCoercionFixes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._orig_base = ic.BASE_DIR
        self._orig_mem = ic.MEMORY_FILE
        ic.BASE_DIR = self.root
        ic.MEMORY_FILE = self.root / '存档' / '全局记忆库.txt'

    def tearDown(self):
        ic.BASE_DIR = self._orig_base
        ic.MEMORY_FILE = self._orig_mem
        self._tmp.cleanup()

    def _save(self, st):
        save_store.save_bundle(self.root, st, save_store.default_layers())

    # 1. 实案 #82：内射「射入」「射进.{9}深处」「贯通撞在宫口」「绝不许露出半点马脚」全量放行；外射/口爆/寸止严防误判
    def test_01_seq82_creampie_heavy_complicity_admitted_and_negatives_blocked(self):
        msgs = [
            {'kind': 'narration', 'speaker': '', 'text': '毫无缓冲的蛮横贯通正撞在已经攀至顶峰的敏感宫口上。'},
            {'kind': 'action', 'speaker': SHEN, 'text': '灭顶的快感混着破界绝望在同一瞬彻底炸开，沈知韫浑身猛地僵直绷紧，剧烈痉挛起来！'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '顶死最深处的嫩肉重重一沉腰——肿胀到极点的紫红龟头猛地一跳，滚烫粘稠的浓精冲破精关，化作一股接一股强劲灼热的激流，直射进她剧烈抽搐的小穴最深处！直到最后一滴也尽数射入她体内。'},
            {'kind': 'dialogue', 'speaker': SHEN, 'text': '十点钟老周和念薇一到，绝不许露出半点马脚。'},
            {'kind': 'action', 'speaker': SHEN, 'text': '可下一秒她便猛地咬紧下唇彻底清醒过来，眼底迅速覆上一层混杂着羞愤与戒备的冷霜，抬手抵开你的下颌。'},
        ]
        facts = ic.action_facts(msgs, [SHEN], intimate_hint=True)
        self.assertTrue(any(r['kind'] == 'touch' and ic.internal_release(r) for r in facts), facts)
        self.assertTrue(ic.prose_has_internal_release(msgs, SHEN, facts=facts))

        ss = {'intimate_active': True, 'host_release': True, 'present_actors': [SHEN], 'privacy': 'locked_private'}
        adm_cp = sp._admit_tags(
            ic, [ic._event_tag('SHAME_06')], SHEN, '直到最后一滴也尽数射入她体内。',
            facts, 'C', True, messages=msgs, scene_state=ss, active_sensual_lv=3, has_turn_climax_or_cp=True,
        )
        self.assertEqual(adm_cp, [ic._event_tag('SHAME_06')])

        adm_heavy = sp._admit_tags(
            ic, [ic._event_tag('SHAME_04')], SHEN, '毫无缓冲的蛮横贯通正撞在已经攀至顶峰的敏感宫口上。',
            facts, 'C', True, messages=msgs, scene_state=ss,
        )
        self.assertEqual(adm_heavy, [ic._event_tag('SHAME_04')])

        adm_phys = sp._admit_tags(
            ic, [ic._event_tag('DS_04')], SHEN, '毫无缓冲的蛮横贯通正撞在已经攀至顶峰的敏感宫口上。',
            facts, 'C', True, messages=msgs, scene_state=ss,
        )
        self.assertEqual(adm_phys, [ic._event_tag('DS_04')])

        adm_comp = sp._admit_tags(
            ic, [ic._event_tag('DEPRAVITY_07')], SHEN, '十点钟老周和念薇一到，绝不许露出半点马脚。',
            facts, 'C', True, messages=msgs, scene_state=ss,
        )
        self.assertEqual(adm_comp, [ic._event_tag('DEPRAVITY_07')])

        # 高潮/内射亲密或 L3 催情当场的短暂慌乱善后，不触发 SHAME_14 耻感反弹
        sh14_notes = []
        adm_reb = sp._admit_tags(
            ic, [ic._event_tag('SHAME_14')], SHEN,
            '可下一秒她便猛地咬紧下唇彻底清醒过来，眼底迅速覆上一层混杂着羞愤与戒备的冷霜，抬手抵开你的下颌。',
            facts, 'C', True, messages=msgs, scene_state=ss, active_sensual_lv=3,
            has_turn_climax_or_cp=True, adjust_notes=sh14_notes,
        )
        self.assertEqual(adm_reb, [])
        self.assertTrue(any('不触发' in n['text'] for n in sh14_notes))

        # 脱离亲密且无高潮/内射时的清醒反弹仍照常放行
        adm_reb_ok = sp._admit_tags(
            ic, [ic._event_tag('SHAME_14')], SHEN,
            '可下一秒她便猛地咬紧下唇彻底清醒过来，眼底迅速覆上一层混杂着羞愤与戒备的冷霜，抬手推开你。',
            [], 'B', False, messages=msgs, scene_state={'intimate_active': False}, active_sensual_lv=0,
            has_turn_climax_or_cp=False,
        )
        self.assertEqual(adm_reb_ok, [ic._event_tag('SHAME_14')])

        # 反误判：口爆、外射、寸止忍住、嘴炮「我要射进里面」绝不判为内射
        neg_cases = [
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你在最后一刻抽身出来，将滚烫精液全部外射在她雪白大腿根与小腹上。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你按住她的后脑将浓精尽数口爆射入她温热口腔里。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你生生忍住没射进她体内，在临界边缘强行悬停下来。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你贴在她耳畔低声喘道：“妈，我要射进你里面了！”'}],
        ]
        for idx, nmsgs in enumerate(neg_cases):
            nf = ic.action_facts(nmsgs, [SHEN], intimate_hint=True)
            self.assertFalse(ic.prose_has_internal_release(nmsgs, SHEN, facts=nf), f'neg case #{idx} misdetected')

        # 端到端验证：内射_常规 自动升级为 内射_首次核爆 且 panels[SHEN]['内射'] == 1
        st = _fresh_state(cast=(SHEN,), scene_active=True)
        st['panels'][SHEN].update(好感=60, 羞耻=68, 堕落=19, 欲望=57, 体力=53)
        self._save(st)
        measures = ic.release_measures(facts, state=st, messages=msgs, active_cast=[SHEN])
        self.assertEqual(measures.get(SHEN), [False])
        ic.apply_story_events(
            {'shame_events': {SHEN: [ic._event_tag('SHAME_06'), ic._event_tag('SHAME_04')]},
             'depravity_events': {SHEN: [ic._event_tag('DEPRAVITY_09')]},
             'ds_events': {SHEN: [ic._event_tag('DS_17')]},
             'affection_events': {}, 'host_events': [], 'vigilance_events': {}},
            '', 1, current_day=1, active_cast=[SHEN], action_index=52,
            privacy='locked_private', body_acts={SHEN: ['core']}, action_category='C',
            messages=msgs, release_proofs=measures,
        )
        st_after, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st_after['panels'][SHEN]['内射'], 1)
        self.assertGreaterEqual(st_after['panels'][SHEN]['堕落'], 30)  # 首次内射核爆 +15 突破
        self.assertLess(st_after['panels'][SHEN]['羞耻'], 68)

    # 2. 实案 #66/#77/#79/#80/#81：消除 _STOP 误杀并保活亲密进行态；真实推开退离仍 hard terminate
    def test_02_stop_false_positives_fixed_and_intimate_scene_stays_active(self):
        cases = [
            ('seq66_host_release_hand', [
                {'kind': 'action', 'speaker': '徐志北', 'text': '你极听话地顺着她的话头松开手，俯身把沈知韫公主抱到沙发上继续揉捏玉足。'},
            ]),
            ('seq77_tease_and_coy', [
                {'kind': 'dialogue', 'speaker': '徐志北', 'text': '哪有一点想让我停下的意思。'},
                {'kind': 'dialogue', 'speaker': SHEN, 'text': '[shaky breath] 志北……停下……里头好胀……'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你手掌牢牢掐住沈知韫白腻丰腴的腰臀沉腰顶入深处。'},
            ]),
            ('seq79_dodge_breath', [
                {'kind': 'action', 'speaker': SHEN, 'text': '沈知韫拼命偏过头想躲开你的热气。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '你双臂紧紧拥抱住沈知韫，低头揉捏她的双乳缓慢抽插。'},
            ]),
            ('seq81_host_avoid_ankle', [
                {'kind': 'action', 'speaker': '徐志北', 'text': '你借着将沈知韫整个人托抱悬空的巧劲彻底避开她微肿的右脚踝，沉腰狠顶起来！'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '顶弄的力道与频率一浪快过一浪，狠狠撞实小穴深处。'},
            ]),
        ]
        for label, msgs in cases:
            facts = ic.action_facts(msgs, [SHEN], intimate_hint=True)
            term_stops = [r for r in facts if ic.is_terminating_stop(r)]
            blocked = [r for r in facts if r.get('result') == 'blocked']
            self.assertEqual(term_stops, [], f'{label} should not trigger terminating stop: {facts}')
            self.assertEqual(blocked, [], f'{label} should not block touches: {facts}')

            st = _fresh_state(cast=(SHEN,), scene_active=True)
            meta = ic.advance_intimate_state(
                st, {'shame_events': {SHEN: [ic._event_tag('SHAME_04')]}, 'ds_events': {}, 'host_events': []},
                category='C', active_cast=[SHEN], facts=facts,
                scene_state={'intimate_active': True, 'present_actors': [SHEN], 'privacy': 'locked_private'},
            )
            self.assertTrue(st['intimate']['scene_active'], f'{label} should keep scene_active=True: {meta}')
            self.assertEqual(meta['pace'], 'active', label)
            self.assertEqual(st['intimate']['session_beats'], 2, label)

        # 对照：真实物理推开退离必须触发 terminating_stop 并结束亲密态
        break_msgs = [
            {'kind': 'dialogue', 'speaker': SHEN, 'text': '别碰我！给我停下！'},
            {'kind': 'action', 'speaker': SHEN, 'text': '沈知韫一把推开徐志北，冷着脸起身退到门边。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你仍伸手抓揉沈知韫的胸乳。'},
        ]
        bf = ic.action_facts(break_msgs, [SHEN], intimate_hint=True)
        self.assertTrue(any(ic.is_terminating_stop(r) for r in bf), bf)
        self.assertTrue(any(r['kind'] == 'touch' and r['result'] == 'blocked' for r in bf), bf)
        st_b = _fresh_state(cast=(SHEN,), scene_active=True)
        meta_b = ic.advance_intimate_state(
            st_b, {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            category='C', active_cast=[SHEN], facts=bf,
            scene_state={'intimate_active': True, 'present_actors': [SHEN], 'privacy': 'locked_private'},
        )
        self.assertFalse(st_b['intimate']['scene_active'])
        self.assertEqual(meta_b['pace'], 'ended')

    # 3. aff_hist 回合号对齐（memory_round=1 但 action_index=45..52 时 3 回合冷却与 ≤10 上限必须生效）
    def test_03_aff_hist_uses_action_index_and_3turn_cap_works(self):
        st = _fresh_state(cast=(SHEN,), scene_active=True)
        st['panels'][SHEN].update(好感=78, 羞耻=80, 堕落=15, 欲望=60)
        st['runtime']['memory_round'] = 1
        st['runtime']['action_index'] = 50
        self._save(st)

        # Round 50: 记一笔 -8（memory_round=1，但 hist_round=50）
        sp.advance_npc_mind(
            st, active_cast=[SHEN], action_category='C', engine=ic,
            aff_deltas={SHEN: -8}, source_round=1, hist_round=50,
            events={'affection_events': {SHEN: [ic._event_tag('AFFECTION_02')]}, 'shame_events': {}, 'ds_events': {}},
        )
        self.assertEqual(st['npc_mind'][SHEN]['aff_hist'][-1]['round'], 50)

        # Round 51: 3 回合内再次触发 AFFECTION_02，受冷却降档且受 3 回合窗口 ≤10 封顶（最多再扣 2）
        st['panels'][SHEN]['好感'] = 70
        self._save(st)
        notes = []
        changes = ic.process_affection_system(
            {SHEN: [ic._event_tag('AFFECTION_02')]}, {SHEN: [ic._event_tag('SHAME_04')]},
            str(ic.MEMORY_FILE), active_cast=[SHEN], privacy='locked_private',
            consent_map={SHEN: {'state': ic.CONSENT_COERCED, 'blocked_rank': 0}},
            aff_hist_map={SHEN: st['npc_mind'][SHEN]['aff_hist']},
            current_round=51, calc_notes_out=notes,
        )
        self.assertEqual(changes.get(SHEN), 68, f'3回合窗口上限应限制本轮最多再扣2: {changes} {notes}')

    # 4. L3 催情道具缓和强压好感损耗、怨怼降温、权力天平不倒扣、主模型不再灌输「先停手道歉」
    def test_04_sensual_buff_mitigates_coercion_control_not_inverted_and_taboo_prompt(self):
        st = _fresh_state(cast=(SHEN,), scene_active=True)
        st['panels'][SHEN].update(好感=60, 羞耻=68, 堕落=20, 欲望=65)
        st['intimate']['control'][SHEN] = -40
        st['buffs']['actors'][SHEN] = [{
            'id': 'BUFF-L3', 'name': '原欲溃堤', 'domain': 'sensual', 'tier': 'L3',
            'effect_id': 'sensory', 'turns': 2,
        }]
        self._save(st)

        # L3 催情下 AFFECTION_02 由 -8 缓和为 -4（不再被 min(-3, -8) 覆盖归零）
        notes = []
        changes = ic.process_affection_system(
            {SHEN: [ic._event_tag('AFFECTION_02')]}, {SHEN: [ic._event_tag('SHAME_03')]},
            str(ic.MEMORY_FILE), active_cast=[SHEN], privacy='locked_private',
            actor_buffs_map=st['buffs']['actors'],
            consent_map={SHEN: {'state': ic.CONSENT_COERCED, 'blocked_rank': 0}},
            current_round=10, calc_notes_out=notes,
        )
        self.assertEqual(changes.get(SHEN), 56, f'L3催情应将-8缓和至-4: {changes} {notes}')

        # 私密强压高潮+内射：权力天平不再倒扣 -12，反而正向推进且不扣魅力
        st['panels']['系统宿主']['魅力'] = 70
        meta = ic.advance_intimate_state(
            st,
            {'shame_events': {SHEN: [ic._event_tag('SHAME_06'), ic._event_tag('SHAME_04')]},
             'depravity_events': {SHEN: [ic._event_tag('DEPRAVITY_07'), ic._event_tag('DEPRAVITY_09')]},
             'ds_events': {SHEN: [ic._event_tag('DS_17')]},
             'affection_events': {SHEN: [ic._event_tag('AFFECTION_02')]},
             'host_events': []},
            category='C', active_cast=[SHEN],
            prose_text='你按住沈知韫狠狠顶入最深处，伴随她高潮痉挛将滚烫浓精尽数射入她体内。',
            scene_state={'intimate_active': True, 'host_release': True, 'present_actors': [SHEN], 'privacy': 'locked_private'},
        )
        self.assertGreater(st['intimate']['control'][SHEN], -40, f'私密高潮内射不应倒扣权力天平: {st["intimate"]["control"][SHEN]}')
        self.assertEqual(st['panels']['系统宿主']['魅力'], 70)

        # 怨怼叠加在催情+高潮下温和化（非 +30 直接拉爆）
        st['npc_mind'][SHEN]['resentment'] = 0
        sp.advance_npc_mind(
            st, active_cast=[SHEN], action_category='C', engine=ic,
            aff_deltas={SHEN: -4}, source_round=1, hist_round=10,
            climax_heroines=[SHEN],
            events={'affection_events': {SHEN: [ic._event_tag('AFFECTION_02')]}, 'shame_events': {}, 'ds_events': {}},
        )
        self.assertLessEqual(st['npc_mind'][SHEN]['resentment'], 18)

        # story_compiler 高怨怼下不再输出纯爱化「先停手道歉」命令
        st['npc_mind'][SHEN]['resentment'] = 85
        st['npc_mind'][SHEN]['last_shift_kind'] = 'true_friction'
        self._save(st)
        st_view = copy.deepcopy(st)
        st_view['cast'] = [SHEN]
        st_view['location'] = '徐家主宅'
        brief = sc.compile_state_qualitative_brief(
            st_view, memory_text=ic.MEMORY_FILE.read_text(encoding='utf-8'), root=ROOT,
        )
        self.assertNotIn('先停手道歉', brief)
        self.assertIn('羞愤抗拒×躯体失守', brief)

    # 5. 红队对抗边界：非性语境/套内/口爆/否定/双女主串号/遮衣退开/对白嘴炮/杠杆充能/旧档高回合上界
    def test_05_redteam_adversarial_guards_and_multi_heroine_isolation(self):
        # 5a. 非性语境、避孕套、口腔深处、否定中出、引号对白均不得误判为内射
        false_cp_cases = [
            [{'kind': 'narration', 'speaker': '', 'text': '一股滚烫的药力涌入她体内。'}],
            [{'kind': 'narration', 'speaker': '', 'text': '夜风呼啸着灌进走廊里面。'}],
            [{'kind': 'narration', 'speaker': '', 'text': '午后的阳光射进客厅深处。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你将浓精全射在避孕套里面。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '滚烫浓精尽数灌进她口腔深处。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你射进她滚烫的口腔深处。'}],
            [{'kind': 'action', 'speaker': '徐志北', 'text': '你终究没有中出，更不敢内射在她体内。'}],
            [{'kind': 'action', 'speaker': SHEN, 'text': '她红着脸怒道：“别提内射！”'}],
        ]
        for idx, cmsgs in enumerate(false_cp_cases):
            cf = ic.action_facts(cmsgs, [SHEN], intimate_hint=True)
            self.assertFalse(ic.prose_has_internal_release(cmsgs, SHEN, facts=cf), f'false cp #{idx}')
        self.assertFalse(ic.prose_has_internal_release([], SHEN, quote='她红着脸怒道：“别提内射！”'))

        # 5b. 双女主同场裸「她」不串号给另一女主
        dual_msgs = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '徐志北按住沈知韫狠狠冲撞。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '滚烫白浊尽数射进她体内深处。'},
        ]
        df = ic.action_facts(dual_msgs, [SHEN, SU], intimate_hint=True)
        self.assertTrue(ic.prose_has_internal_release(dual_msgs, SHEN, facts=df, active_cast=[SHEN, SU]))
        self.assertFalse(ic.prose_has_internal_release(dual_msgs, SU, facts=df, active_cast=[SHEN, SU]))

        # 5c. 遮衣退开与对白嘴炮不得绕过真实叫停；双女主场沈知韫喊停不得因苏婉青抽插而绕过
        cover_msgs = [
            {'kind': 'dialogue', 'speaker': SHEN, 'text': '住手！别再碰我！'},
            {'kind': 'narration', 'speaker': '', 'text': '沈知韫冷着脸拉起衣襟遮住乳房，向后退开两步。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '你仍伸手揉捏沈知韫的胸乳。'},
        ]
        cf_cov = ic.action_facts(cover_msgs, [SHEN], intimate_hint=True)
        self.assertTrue(any(ic.is_terminating_stop(r) for r in cf_cov), cf_cov)
        self.assertTrue(any(r['kind'] == 'touch' and r['message_index'] == 2 and r['result'] == 'blocked' for r in cf_cov))

        dual_stop_msgs = [
            {'kind': 'dialogue', 'speaker': SHEN, 'text': '住手！别再碰我！'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '沈知韫冷眼看着，徐志北继续按住苏婉青抽插。'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '徐志北顺手去揉捏沈知韫的手腕。'},
        ]
        df_stop = ic.action_facts(dual_stop_msgs, [SHEN, SU], intimate_hint=True)
        self.assertTrue(any(ic.is_terminating_stop(r) and r['heroine'] == SHEN for r in df_stop), df_stop)
        self.assertTrue(any(r['kind'] == 'touch' and r['heroine'] == SHEN and r['result'] == 'blocked' for r in df_stop), df_stop)
        self.assertTrue(any(r['kind'] == 'touch' and r['heroine'] == SU and r['result'] == 'confirmed' for r in df_stop), df_stop)

        # 双女主场一人喊停、另一人继续：亲密态保持 active 且参与者仅保留未喊停者
        st_dual = _fresh_state(cast=(SHEN, SU), scene_active=True)
        ic.advance_intimate_state(
            st_dual, {'shame_events': {SU: [ic._event_tag('SHAME_04')]}, 'ds_events': {}, 'host_events': []},
            category='C', active_cast=[SHEN, SU], facts=df_stop,
            scene_state={'intimate_active': True, 'present_actors': [SHEN, SU], 'privacy': 'locked_private'},
        )
        self.assertTrue(st_dual['intimate']['scene_active'])
        self.assertEqual(st_dual['intimate']['session_participants'], [SU])

        # 5d. 否定/假设句不得借同幕互证放行 SHAME_06 或 SHAME_04；阴道内射不串放 DEPRAVITY_01
        cp_msgs = [
            {'kind': 'action', 'speaker': '徐志北', 'text': '你吻住沈知韫的唇，沉腰狠狠顶入小穴并将浓精尽数射入她体内。'},
        ]
        cp_facts = ic.action_facts(cp_msgs, [SHEN], intimate_hint=True)
        self.assertEqual(
            sp._admit_tags(ic, [ic._event_tag('SHAME_06')], SHEN, '你强忍着没有内射。', cp_facts, 'C', True, messages=cp_msgs, active_cast=[SHEN]),
            [],
        )
        self.assertEqual(
            sp._admit_tags(ic, [ic._event_tag('DEPRAVITY_01')], SHEN, '你吻住沈知韫的唇并将浓精射入小穴深处。', cp_facts, 'C', True, messages=cp_msgs, active_cast=[SHEN]),
            [],
        )

        # 5e. 权力天平不豁免 AFFECTION_01 / SHAME_09，商业杠杆缓和 AFFECTION_02 须记录 applied=True
        st_lev = _fresh_state(cast=(SHEN,), scene_active=True)
        st_lev['panels'][SHEN].update(好感=60, 羞耻=70, 堕落=20, 欲望=50)
        self._save(st_lev)
        lev_meta = {'applied': False, 'targets': []}
        ic.process_affection_system(
            {SHEN: [ic._event_tag('AFFECTION_02')]}, {}, str(ic.MEMORY_FILE),
            business_leverage=True, leverage_meta=lev_meta, active_cast=[SHEN], privacy='locked_private',
            consent_map={SHEN: {'state': ic.CONSENT_COERCED, 'blocked_rank': 0}}, current_round=5,
        )
        self.assertTrue(lev_meta['applied'])

        # 旧档 memory_round(8) > action_index(2) 不得永久锁死 3 回合冷却与上限
        st_old = _fresh_state(cast=(SHEN,), scene_active=True)
        st_old['panels'][SHEN].update(好感=70, 羞耻=75, 堕落=10, 欲望=40)
        self._save(st_old)
        ch_old = ic.process_affection_system(
            {SHEN: [ic._event_tag('AFFECTION_02')]}, {}, str(ic.MEMORY_FILE),
            active_cast=[SHEN], privacy='locked_private',
            aff_hist_map={SHEN: [{'round': 8, 'delta': -10, 'tags': [ic._event_tag('AFFECTION_02')]}]},
            consent_map={SHEN: {'state': ic.CONSENT_COERCED, 'blocked_rank': 0}}, current_round=2,
        )
        self.assertEqual(ch_old.get(SHEN), 62)

        # 区域催情 L2 Buff 经 collect_sensual_zone_level 正确被 advance_npc_mind 与 story_compiler 识别
        st_z = _fresh_state(cast=(SHEN,), scene_active=False)
        st_z['intimate']['sub_location'] = '二楼书房'
        st_z['buffs']['zones'] = [{
            'id': 'Z-L2', 'name': '无觉春意散', 'domain': 'sensual', 'tier': 'L2',
            'effect_id': 'sensory', 'location': '徐家主宅', 'sub_location': '二楼书房', 'turns': 2,
        }]
        st_z['npc_mind'][SHEN]['resentment'] = 0
        sp.advance_npc_mind(
            st_z, active_cast=[SHEN], action_category='C', engine=ic,
            aff_deltas={SHEN: -5}, source_round=1, hist_round=5,
            events={'affection_events': {SHEN: [ic._event_tag('AFFECTION_02')]}, 'shame_events': {}, 'ds_events': {}},
        )
        self.assertLessEqual(st_z['npc_mind'][SHEN]['resentment'], 18)


if __name__ == '__main__':
    unittest.main()

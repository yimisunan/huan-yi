#!/usr/bin/env python3
"""好感、高潮（男女主）与男女主欲望全链路协同改造与边界对抗回归测试（覆盖 P0-1~4、P1-1~7、P2-1~3）。"""
import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import injection_core as ic
import interaction_runtime as ir
import micro_interaction as mi
import save_store
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp


def _write_stage(td, state):
    root = Path(td)
    save_dir = root / '存档'
    save_dir.mkdir(parents=True, exist_ok=True)
    layers = save_store.default_memory_store()
    save_store.save_bundle(root, state, layers)
    return root, save_dir / '全局记忆库.txt'


def _resolution_body(text_msgs, events, *, category='C', input_txt='测试行动', scene_state=None, npc='沈知韫', total_cost=20):
    return {
        'input': input_txt,
        'selection': {'segment_id': 'seg-0', 'option_id': category},
        'messages': text_msgs,
        'operation': None,
        'resolution': {
            'category': category,
            'basis': '依本幕实质互动烈度按规定档位结算',
            'clock': {'day': 1, 'time': '21:20', 'basis': '本幕互动持续约十分钟'},
            'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
            'conditions': {
                'intensity': category,
                'action_changed': True,
                'effective_progress': True,
                'npc': npc,
                'scene': '徐家主宅',
                'stress_signals': 0,
                'breakout_triggered': [],
            },
            'events': events,
            'items': [],
            'task': None,
            'memory': {'fact': '', 'transfers': {}, 'compact': ''},
            **({'scene_state': scene_state} if scene_state is not None else {}),
        },
        'audit': {
            'player_input': input_txt,
            'reservation': {
                'status': 'held',
                'quote': {'kind': 'action', 'before': 80, 'reserved': total_cost, 'base': total_cost, 'total': total_cost, 'category': category, 'vigor_before': 85},
            },
        },
    }


def _files_from_stage(root):
    out = {}
    for p in (
        save_store.SAVE_STATE_PATH,
        save_store.MEMORY_STORE_PATH,
        save_store.RENDERED_MEMORY_PATH,
        save_store.RENDERED_ITEMS_PATH,
    ):
        fp = root / p
        if fp.is_file():
            out[p] = fp.read_bytes()
    out['data.json'] = b'{}'
    return out


class AffectionClimaxDesireSynergyTests(unittest.TestCase):
    def _base_state(self, *, scene_active=True, privacy='locked_private', cast=('沈知韫',)):
        st = save_store.default_state()
        st['cast'] = list(cast)
        st['location'] = '徐家主宅'
        for h in save_store.HEROINES:
            st['presence'][h]['location'] = '徐家主宅' if h in cast else '市中心顶层公寓'
        st['presence']['徐志北']['location'] = '徐家主宅'
        st['intimate']['scene_active'] = scene_active
        st['intimate']['privacy'] = privacy
        st['intimate']['present_actors'] = list(cast)
        st['intimate']['room_confirmed'] = True
        st['intimate']['session_participants'] = list(cast) if scene_active else []
        st['runtime']['clock'] = {'day': 1, 'time': '21:10'}
        st['lifecycle']['clock'] = {'day': 1, 'time': '21:10'}
        return st

    # ── P0-1: host_release 口爆/文学释放协同 + 防绕过 + host_gate_hint 宿主生理 ──
    def test_01_p0_1_host_release_oral_literary_sync_and_host_gate_hint(self):
        # 1a. 口交口爆：release_fact 命中，但 internal_release 必须为 False（绝不误判内射致孕）
        facts_oral = ic.action_facts(
            [{'kind': 'narration', 'speaker': '', 'text': '沈知韫跪在腿间含住肉棒吞吐，徐志北低喘着口爆射进她口中，她全数吞精咽下。'}],
            ['沈知韫'],
        )
        rel_rows = [r for r in facts_oral if ic.release_fact(r)]
        self.assertTrue(rel_rows, '口爆/射进口中必须命中 release_fact')
        self.assertFalse(any(ic.internal_release(r) for r in rel_rows), '口爆不得误判为 internal_release')

        # 1b. 文学化释放经 scene_state.host_release=True 通过 resolution 校验并在 advance_intimate_state 触发同频绝顶
        st = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        st['panels']['沈知韫'].update({'好感': 85, '羞耻': 35, '堕落': 50, '欲望': 90, '高潮': 85, '体力': 80})
        st['intimate']['host_phys'].update({'desire': 90, 'climax': 92, 'vigor': 85, 'refractory': 0, 'edging_streak': 2})
        with tempfile.TemporaryDirectory() as td:
            root, _ = _write_stage(td, st)
            files = _files_from_stage(root)
            msgs = [
                {'kind': 'narration', 'speaker': '', 'text': '徐志北扣紧沈知韫腰肢整根没入花穴深处抽插，在她迎向高潮痉挛的刹那闷哼着彻底交了底，滚烫热流尽数倾泻。'},
            ]
            body = _resolution_body(
                msgs,
                [{'group': 'ds_events', 'target': '沈知韫', 'tags': ['触发高潮_绝顶清算'], 'evidence': msgs[0]['text']}],
                category='C',
                scene_state={'intimate_active': True, 'host_release': True},
            )
            parsed = sp.resolution(ROOT, files, body, check_memory_consistency=False)
            self.assertTrue((parsed.get('scene_state') or {}).get('host_release'), '文学释出 + 核心接触应保留 host_release=True')

            meta = ic.advance_intimate_state(
                st,
                {'shame_events': {'沈知韫': ['C烈度_重度']}, 'ds_events': {'沈知韫': ['触发高潮_绝顶清算']}, 'host_events': []},
                scene_state=parsed['scene_state'],
                active_cast=['沈知韫'],
                building_cast=['沈知韫'],
                category='C',
                prose_text=msgs[0]['text'],
                facts=parsed['facts'],
                climax_heroines=['沈知韫'],
            )
            self.assertEqual(st['intimate']['host_phys']['climax'], 0)
            self.assertEqual(st['intimate']['host_phys']['release_count'], 1)
            self.assertGreaterEqual(st['intimate']['host_phys']['refractory'], 1)
            self.assertTrue(meta['synced_climax'], '文学释出与女主绝顶同拍应正常达成同频绝顶')

        # 1c. 对抗拦截：A 档日常或寸止未射伪造 host_release=True 必须被 pop 并写入 soft_adjustments
        st_adv = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        with tempfile.TemporaryDirectory() as td:
            root, _ = _write_stage(td, st_adv)
            files = _files_from_stage(root)
            msgs_edge = [
                {'kind': 'narration', 'speaker': '', 'text': '徐志北将肉棒抵在花穴深处抽插，但在射精临界边缘硬生生忍住没射，稳住呼吸寸止控场。'},
            ]
            body_edge = _resolution_body(
                msgs_edge, [], category='C', scene_state={'intimate_active': True, 'host_release': True},
            )
            parsed_edge = sp.resolution(ROOT, files, body_edge, check_memory_consistency=False)
            self.assertNotIn('host_release', parsed_edge.get('scene_state') or {}, '寸止未射不得放行 host_release')
            self.assertTrue(any('host_release' in str(n.get('text', '')) for n in parsed_edge.get('soft_adjustments') or ()))

        # 1d. build_host_gate_hint 活跃态暴露纯中文零数字宿主生理段，平静态保持紧凑
        st_calm = save_store.default_state()
        h_calm = sc.build_host_gate_hint(st_calm)
        self.assertNotIn('欲火段', h_calm)
        self.assertNotIn('射精临界段', h_calm)

        st_hot = save_store.default_state()
        st_hot['intimate']['scene_active'] = True
        st_hot['intimate']['host_phys'].update({'desire': 88, 'climax': 85, 'refractory': 2, 'edging_streak': 3, 'vigor': 20})
        h_hot = sc.build_host_gate_hint(st_hot)
        self.assertEqual(h_hot.get('欲火段'), '控欲边缘')
        self.assertEqual(h_hot.get('射精临界段'), '临射边缘')
        self.assertEqual(h_hot.get('不应期'), '重度恢复')
        self.assertEqual(h_hot.get('控场'), '极限控场')
        self.assertEqual(h_hot.get('亲密耐力段'), '偏紧')
        self.assertFalse(re.search(r'\d', json.dumps(h_hot, ensure_ascii=False)), 'host_gate_hint 严禁泄露数字')

    # ── P0-2: C 档未实泄默认 99% 悬停 + ds_events 分轴排序 + 文学实泄与无证据降级 ──
    def test_02_p0_2_c_tier_unreleased_hold_ds_priority_and_literary_climax(self):
        # 2a. C 档未写高潮、副模型仅报 DS_16 -> resolution 纳入 climax_held_targets，计算引擎锁 99% 不代演绝顶
        st = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        st['panels']['沈知韫'].update({'好感': 80, '羞耻': 35, '堕落': 45, '欲望': 85, '高潮': 75, '体力': 80})
        with tempfile.TemporaryDirectory() as td:
            root, mem = _write_stage(td, st)
            files = _files_from_stage(root)
            msgs = [
                {'kind': 'narration', 'speaker': '', 'text': '徐志北扣住沈知韫腰肢整根顶进小穴深处持续抽插，她仰起白皙脖颈喘息愈发急促却尚未溃堤。'},
            ]
            body = _resolution_body(
                msgs,
                [{'group': 'ds_events', 'target': '沈知韫', 'tags': ['高潮_重度累积'], 'evidence': msgs[0]['text']}],
                category='C',
                scene_state={'intimate_active': True},
            )
            parsed = sp.resolution(ROOT, files, body, check_memory_consistency=False)
            self.assertIn('沈知韫', parsed['climax_held_targets'])
            orig_base, orig_mem = ic.BASE_DIR, ic.MEMORY_FILE
            try:
                ic.BASE_DIR, ic.MEMORY_FILE = str(root), str(mem)
                ev_meta = ic.apply_story_events(
                    parsed['events'], '', 5,
                    active_cast=['沈知韫'],
                    privacy='locked_private',
                    action_category='C',
                    climax_held_targets=parsed['climax_held_targets'],
                )
            finally:
                ic.BASE_DIR, ic.MEMORY_FILE = orig_base, orig_mem
            st_after, _, _ = save_store.load_bundle(root)
            self.assertEqual(st_after['panels']['沈知韫']['高潮'], 99, 'C 档未实泄触顶必须稳锁 99% 而非强制绝顶')
            self.assertEqual(ev_meta['auto_climax'], [])
            self.assertIn('沈知韫', ev_meta['held_climax'])
            self.assertGreaterEqual(st_after['panels']['沈知韫']['欲望'], 80, '未绝顶不得把欲望砍回 35')
            self.assertNotIn('首次绝顶', st_after['mechanics']['first_triggers']['沈知韫'])

        # 2b. _ds_tag_budget_trim 分轴优先级：DS_17 不被轻/中度挤掉；DS_06/DS_04 不被感官挤掉
        notes = []
        t_org = sp._ds_tag_budget_trim(
            ic, '沈知韫',
            ['高潮_轻度累积', '高潮_中度累积', '触发高潮_绝顶清算'],
            notes, axis_limit=2, total_limit=4,
        )
        self.assertIn('触发高潮_绝顶清算', t_org)
        self.assertIn('高潮_中度累积', t_org)
        self.assertNotIn('高潮_轻度累积', t_org)

        notes_d = []
        t_des = sp._ds_tag_budget_trim(
            ic, '沈知韫',
            ['刺激_视觉', '刺激_嗅觉', '刺激_物理', '临界突破_魅力压迫'],
            notes_d, axis_limit=2, total_limit=4,
        )
        self.assertEqual(t_des, ['刺激_物理', '临界突破_魅力压迫'])

        # 2c. 文学化实泄放行 DS_17；无实泄伪报 DS_17 降级为 DS_16 + 锁悬停
        lit_quote = '她忽然弓起脊背死死咬住你肩头，喉咙里溢出破碎长吟，整个人骤然绷紧又彻底瘫软进被褥。'
        admitted_lit = sp._admit_tags(ic, ['触发高潮_绝顶清算'], '沈知韫', lit_quote, [], 'C', True)
        self.assertEqual(admitted_lit, ['触发高潮_绝顶清算'])

        held_set = set()
        adj = []
        touch_fact = [{
            'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '徐志北揉按她腰际',
            'kind': 'touch', 'heroine': '沈知韫', 'initiator': '徐志北', 'target': '沈知韫',
            'zone': 'waist', 'stim': '', 'rank': 3, 'occurred': True, 'result': 'confirmed', 'eligible': True,
        }]
        admitted_fake = sp._admit_tags(
            ic, ['触发高潮_绝顶清算'], '沈知韫', '徐志北揉按她腰际，她呼吸略微发急。',
            touch_fact, 'C', True, held_out=held_set, adjust_notes=adj,
        )
        self.assertEqual(admitted_fake, ['高潮_重度累积'])
        self.assertIn('沈知韫', held_set)
        self.assertTrue(any('安全降级' in str(n.get('text', '')) for n in adj))

    # ── P0-3: 娇嗔分流 + 局部问号应允 + 苏婉青 85→95 跨句/微醺松绑 + gate_hint 细化 ──
    def test_03_p0_3_consent_coy_local_question_and_su_85_95_unlock(self):
        # 3a. 娇嗔修饰语不再误判口头拒绝，真硬拒绝与疑问句依然严守
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '别急，轻一点，进来吧。'}], '苏婉青'), 'yes')
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '别开灯，别让人听见，过来吻我。'}], '苏婉青'), 'yes')
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '不要太重……算了，进来吧，我愿意。'}], '苏婉青'), 'yes')
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '住手，放开我！'}], '苏婉青'), 'no')
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '可以……不对，别碰我！'}], '苏婉青'), 'no')
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '进来？'}], '苏婉青'), '')

        # 3b. _consent_claim_ok 仅检目标分句问号，不因前句问号整条否决
        msgs_q = [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '门反锁好了吗？锁好了就过来吧，我愿意。'}]
        self.assertTrue(sp._consent_claim_ok(msgs_q, '苏婉青', '我愿意'))
        self.assertFalse(sp._consent_claim_ok(msgs_q, '苏婉青', '门反锁好了吗'))

        # 3c. 苏婉青跨两句吐露真相/托付 + 轻度微醺放行 vs 重度醉倒拦截
        facts_su = []
        msgs_su = [{
            'kind': 'dialogue', 'speaker': '苏婉青',
            'text': '其实我有件事瞒了你很久。承邺一直让我回主宅替他留意婆婆的动向。',
        }]
        sp._relation_facts(msgs_su, ['徐志北', '苏婉青'], ['徐志北', '苏婉青'], facts_su)
        self.assertTrue(any(r['kind'] == 'disclose' and r['heroine'] == '苏婉青' for r in facts_su))

        st_su = self._base_state(scene_active=False, privacy='locked_private', cast=('苏婉青',))
        st_su['panels']['苏婉青'].update({'好感': 85, '体力': 80})
        st_su['intimate']['tipsy_turns']['苏婉青'] = 1  # 轻度微醺
        grouped_mild = {
            'affection_events': {'苏婉青': ['苏婉青_真相揭露']},
            'depravity_events': {}, 'shame_events': {}, 'ds_events': {},
        }
        notes_mild = []
        sp._gate_relations(ic, grouped_mild, facts_su, st_su, 'B', False, notes_mild, messages=msgs_su)
        self.assertIn('苏婉青_真相揭露', grouped_mild['affection_events'].get('苏婉青', []), '轻度微醺应放行苏婉青 85→95 解锁')

        st_su_drunk = copy.deepcopy(st_su)
        st_su_drunk['intimate']['tipsy_turns']['苏婉青'] = 3
        st_su_drunk['panels']['苏婉青']['体力'] = 15  # 触发 heavy_drunk
        st_su_drunk['buffs']['actors']['苏婉青'] = [{'name': '微醺红酒', 'modifier': 'wine', 'turns': 3}]
        grouped_drunk = {
            'affection_events': {'苏婉青': ['苏婉青_真相揭露']},
            'depravity_events': {}, 'shame_events': {}, 'ds_events': {},
        }
        notes_drunk = []
        sp._gate_relations(ic, grouped_drunk, facts_su, st_su_drunk, 'B', False, notes_drunk, messages=msgs_su)
        self.assertNotIn('苏婉青_真相揭露', grouped_drunk['affection_events'].get('苏婉青', []), '重度醉倒仍须拦截 85→95 解锁')
        self.assertTrue(notes_drunk)

        # 3d. build_gate_hint 细化 80+ 极高/社交微幅已满/苏婉青好感锁/悬停段（全零数字）
        gh_su = sc.build_gate_hint(st_su, ['苏婉青'])['苏婉青']
        self.assertEqual(gh_su['好感段'], '极高')
        self.assertEqual(gh_su.get('社交微幅'), '已满')
        self.assertEqual(gh_su.get('好感锁'), '临锁待破')
        self.assertFalse(re.search(r'\d', json.dumps(gh_su, ensure_ascii=False)))

    # ── P0-4 & P2-1: 男主欲望日常暧昧承接、冷却对称与 Zone 2 [20,29] 补洞 ──
    def test_04_p0_4_and_p2_1_host_desire_flirt_cooling_and_zone2_gap(self):
        # 4a. A 档日常暧昧 SHAME_19 不倒扣男主欲火且给 +2
        st = self._base_state(scene_active=False, privacy='semi_open', cast=('沈知韫',))
        st['intimate']['host_phys']['desire'] = 25
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['心理破冰_暧昧试探']}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
            active_cast=['沈知韫'], building_cast=['沈知韫'], category='A',
            prose_text='他低声调侃一句，沈知韫耳尖泛红。', facts=[],
        )
        self.assertEqual(st['intimate']['host_phys']['desire'], 27)

        # 4b. 1 小时跨时与 B 档非亲密冷静对话：对称降温（1h 跨时 -5；0h B 档低欲 -1 / 高欲 -3）
        st_cool = self._base_state(scene_active=False, privacy='open_public', cast=('沈知韫',))
        st_cool['intimate']['host_phys']['desire'] = 30
        ic.advance_intimate_state(
            st_cool,
            {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
            active_cast=['沈知韫'], building_cast=['沈知韫'], category='B',
            elapsed_hours=1, prose_text='两人核对完季度报表。', facts=[],
        )
        self.assertEqual(st_cool['intimate']['host_phys']['desire'], 25)
        ic.advance_intimate_state(
            st_cool,
            {'shame_events': {}, 'ds_events': {}, 'affection_events': {}, 'host_events': []},
            active_cast=['沈知韫'], building_cast=['沈知韫'], category='B',
            elapsed_hours=0, prose_text='两人继续平静核对材料。', facts=[],
        )
        self.assertEqual(st_cool['intimate']['host_phys']['desire'], 24)

        # 4c. Zone 2 在 physical=True 且 h_des=22 时不再落空
        st_z2 = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        st_z2['intimate']['host_phys'].update({'desire': 22, 'climax': 0, 'refractory': 0})
        brief = sc.compile_state_qualitative_brief(st_z2, '', text='贴近低语')
        self.assertIn('余温', brief)

    # ── P1-1 & P1-7: AFFECTION_12/03/06 协同松绑 + advance_npc_mind 芥蒂修复与摩擦保留 ──
    def test_05_p1_1_and_p1_7_affection_tags_and_npc_mind(self):
        # 5a. 轻度非硬边界闪躲不误杀 AFFECTION_12；硬边界推开依然拦截
        soft_stop_fact = [{
            'order': 0, 'message_index': 0, 'offset': 0, 'evidence': '她轻轻躲开半寸',
            'kind': 'stop', 'heroine': '苏婉青', 'initiator': '苏婉青', 'target': '苏婉青',
            'occurred': True, 'result': 'confirmed', 'boundary': False,
        }]
        hard_stop_fact = [{**soft_stop_fact[0], 'boundary': True, 'evidence': '她一把推开喊停'}]
        coy_quote = '她轻轻躲开半寸，耳尖却泛红发烫、终究没真推开。'
        self.assertEqual(sp._admit_tags(ic, ['欲拒还迎_嘴硬心软'], '苏婉青', coy_quote, soft_stop_fact, 'B', False), ['欲拒还迎_嘴硬心软'])
        self.assertEqual(sp._admit_tags(ic, ['欲拒还迎_嘴硬心软'], '苏婉青', coy_quote, hard_stop_fact, 'B', False), [])

        # 5b. AFFECTION_03 带“茶”字温和安抚通过，显式拒绝拦截
        self.assertEqual(sp._admit_tags(ic, ['基础安抚'], '苏婉青', '他递过热茶轻声安慰，苏婉青垂眸静静听着。', [], 'A', False), ['基础安抚'])
        self.assertEqual(sp._admit_tags(ic, ['基础安抚'], '苏婉青', '她没接那杯茶，直接婉拒离开。', [], 'A', False), [])

        # 5c. 80+ 好感时 AFFECTION_06 预移出预算，不再挤占有效好感槽位
        st_85 = self._base_state(scene_active=False, privacy='locked_private', cast=('沈知韫',))
        st_85['panels']['沈知韫']['好感'] = 85
        with tempfile.TemporaryDirectory() as td:
            root, _ = _write_stage(td, st_85)
            files = _files_from_stage(root)
            msgs = [{'kind': 'narration', 'speaker': '', 'text': '夜深静谧，你轻声安抚她的疲惫并与她坦诚交心。'}]
            body = _resolution_body(
                msgs,
                [{'group': 'affection_events', 'target': '沈知韫', 'tags': ['社交微幅回馈', '基础安抚', '情感共振_深度交心'], 'evidence': msgs[0]['text']}],
                category='B',
            )
            parsed = sp.resolution(ROOT, files, body, check_memory_consistency=False)
            aff_admitted = parsed['events']['affection_events'].get('沈知韫', [])
            self.assertEqual(aff_admitted, ['基础安抚', '情感共振_深度交心'])

        # 5d. advance_npc_mind：SHAME_19 不阻断芥蒂修复；净差值 0 但 violation_drops < 0 保留 true_friction
        st_m = self._base_state(scene_active=False, privacy='locked_private', cast=('沈知韫',))
        st_m['npc_mind']['沈知韫']['resentment'] = 30
        sp.advance_npc_mind(
            st_m,
            active_cast=['沈知韫'],
            action_category='B',
            events={'shame_events': {'沈知韫': ['心理破冰_暧昧试探']}, 'affection_events': {'沈知韫': ['基础安抚']}, 'ds_events': {}, 'host_events': []},
            aff_deltas={'沈知韫': 1},
            engine=ic,
        )
        self.assertLess(st_m['npc_mind']['沈知韫']['resentment'], 30, '良性 SHAME_19 不应阻断基础安抚修复芥蒂')

        st_m2 = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        sp.advance_npc_mind(
            st_m2,
            active_cast=['沈知韫'],
            action_category='C',
            events={'shame_events': {'沈知韫': ['C烈度_中度']}, 'affection_events': {}, 'ds_events': {}, 'host_events': []},
            aff_deltas={'沈知韫': 0},
            violation_drops={'沈知韫': -1},
            engine=ic,
        )
        self.assertEqual(st_m2['npc_mind']['沈知韫']['last_shift_kind'], 'true_friction')
        self.assertEqual(st_m2['npc_mind']['沈知韫']['aff_delta_last'], -1)

    # ── P1-2, P1-4, P1-5, P1-6: 影子生理 / 隐私隔离 / 净化器时序 / 欲望破百 / 快探防线 ──
    def test_06_p1_2_p1_4_p1_5_p1_6_shadow_privacy_sanitizer_desire_and_micro(self):
        # 6a. 影子生理：实泄降欲至<=35 且 fluid_relief_grace=True；无实泄触顶锁 99% 悬停；宿主控场与连射不应期
        st_sh = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        st_sh['panels']['沈知韫'].update({'欲望': 88, '高潮': 90, '堕落': 50, '体力': 80})
        st_sh['intimate']['wetness']['沈知韫'] = 80
        st_sh['intimate']['host_phys'].update({'desire': 80, 'climax': 85, 'edging_streak': 1, 'session_releases': 1})
        cl_hold = scluster.empty_cluster(save_epoch='e1', base_revision='r1', location='徐家主宅', cast=['沈知韫'])
        cl_hold['beats'] = [{
            'id': 'b1', 'input': '继续深入抽插',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '徐志北扣住沈知韫腰肢将肉棒顶进花穴深处持续抽插。'}],
        }]
        sh_hold = scluster.compute_shadow_physiology(st_sh, cl_hold)
        self.assertEqual(sh_hold['orgasm']['沈知韫'], 99)
        self.assertIn('沈知韫', sh_hold['climax_held_targets'])
        self.assertEqual(sh_hold['session_orgasms']['沈知韫'], 0)
        self.assertEqual(sh_hold['host_edging_streak'], 2)

        cl_peak = copy.deepcopy(cl_hold)
        cl_peak['beats'].append({
            'id': 'b2', 'input': '彻底送她绝顶并释放',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '沈知韫迎来剧烈的高潮痉挛彻底泄身，徐志北同时内射在她深处。'}],
        })
        sh_peak = scluster.compute_shadow_physiology(st_sh, cl_peak)
        self.assertEqual(sh_peak['orgasm']['沈知韫'], 0)
        self.assertLessEqual(sh_peak['desire']['沈知韫'], 35)
        self.assertTrue(sh_peak['afterglow_satiated']['沈知韫'])
        self.assertEqual(sh_peak['host_refractory'], 2, '本场第 2 次释放无专长应进入 2 轮不应期')
        overlaid = scluster.apply_shadow_physiology_to_state(st_sh, sh_peak)
        self.assertTrue(overlaid['intimate']['afterglow_window']['沈知韫']['fluid_relief_grace'])
        self.assertEqual(overlaid['intimate']['host_phys']['refractory'], 2)

        # 6b. B2 隐私隔离：ds_events 情欲子集触发隐私标记，纯日常体力/睡眠不误触发
        st_priv = self._base_state(scene_active=False, privacy='semi_open', cast=('沈知韫', '苏婉青'))
        st_priv['intimate']['present_actors'] = ['徐志北', '沈知韫']
        priv_hit = ir.build_privacy_guard_meta(
            st_priv, text='沈知韫面颊微红。',
            resolution={'events': [{'group': 'ds_events', 'target': '沈知韫', 'tags': ['刺激_物理']}]},
        )
        self.assertTrue(priv_hit['sensitive'])
        self.assertIn('intimate_events', priv_hit['reasons'])

        priv_daily = ir.build_privacy_guard_meta(
            st_priv, text='沈知韫忙完一天有些疲倦。',
            resolution={'events': [{'group': 'ds_events', 'target': '沈知韫', 'tags': ['消耗_日常劳作']}]},
        )
        self.assertFalse(priv_daily['sensitive'])

        # 6c. 女主欲望：soft_sense_targets 阻止自然冷却并温和 +3；中段深湿高潮自然突破 90->100
        st_ds = self._base_state(scene_active=False, privacy='locked_private', cast=('徐念薇',))
        st_ds['panels']['徐念薇'].update({'好感': 58, '羞耻': 50, '堕落': 35, '欲望': 20, '高潮': 10, '体力': 80})
        with tempfile.TemporaryDirectory() as td:
            _, mem = _write_stage(td, st_ds)
            res_soft = ic.process_desire_stamina_system(
                {}, str(mem), active_cast=['徐念薇'], allow_natural_cooling=True, action_category='A',
                soft_sense_targets={'徐念薇'},
            )
            self.assertEqual(res_soft['徐念薇']['欲望'], 23)

            st_ds['panels']['徐念薇'].update({'欲望': 82, '高潮': 60})
            _, mem2 = _write_stage(td, st_ds)
            res_nat = ic.process_desire_stamina_system(
                {'徐念薇': ['刺激_物理']}, str(mem2), active_cast=['徐念薇'], intimate_active=True,
                shame_events={'徐念薇': ['C烈度_深度']}, body_acts={'徐念薇': ['core']},
                wetness_map={'徐念薇': 88},
            )
            self.assertGreater(res_nat['徐念薇']['欲望'], 90, '中段深度高湿应允许自然突破 90')

        # 6d. 快探微拍：已破防高好感角色在非亲密日常态不再收到 scene_mode="未破防"
        st_mb = self._base_state(scene_active=False, privacy='semi_open', cast=('沈知韫',))
        st_mb['panels']['沈知韫'].update({'好感': 85, '堕落': 60, '羞耻': 30})
        _, user_json = mi.build_micro_beat_prompt(
            ROOT, st_mb, location='徐家主宅', cast=['沈知韫'],
            recent_lines=['旁白：客厅里很安静。'], player_text='轻声叫她一声',
            prior_micro_items=[], defense_hints={'沈知韫': '防线已松动'}, intimate_active=False,
        )
        u_obj = json.loads(user_json)
        self.assertEqual(u_obj['defense_and_boundary']['scene_mode'], '日常相处态')
        self.assertNotIn('未破防', u_obj['defense_and_boundary']['scene_mode'])

    # ── P1-3: 前端口径统一（Node 语法 + 关键逻辑源码核验） ──
    def test_07_p1_3_frontend_js_parity_checks(self):
        js_path = ROOT / 'story_client.js'
        res = subprocess.run(['node', '--check', str(js_path)], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        src = js_path.read_text(encoding='utf-8')
        self.assertIn('function isHeroineClimaxEdged(', src)
        self.assertNotIn('Number(st.orgasm || 0) >= 95', src, '亲密控制台不得把 95-98% 谎报为 99% 临界悬停')
        self.assertNotIn("(desireVal >= 85 && edgeVal > 0) ? (' · 控场'", src, '控场 X 轮不得误挂宿主欲望栏')
        self.assertIn('const spHost = (w === snapshot?.world) ? getShadowPhysiology() : null;', src)
        self.assertIn('const spRoster = (w === snapshot?.world && PEOPLE.includes(name)) ? getShadowPhysiology() : null;', src)
        self.assertIn('shadowPhys: (w === snapshot?.world) ? getShadowPhysiology() : null,', src)

    # ── 独立对抗复查补强：6 项边界异常路径回归 ──
    def test_08_adversarial_boundary_review_hardening(self):
        # A1. 女主自身「彻底释放/缴械」或假设句不得伪造 host_release=True
        st_a1 = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        with tempfile.TemporaryDirectory() as td:
            root, _ = _write_stage(td, st_a1)
            files = _files_from_stage(root)
            msgs_her = [
                {'kind': 'narration', 'speaker': '', 'text': '徐志北扣住沈知韫抽插，沈知韫再也忍耐不住彻底释放缴械，假如刚才徐志北也倾泻出来后果不堪设想。'},
            ]
            body_her = _resolution_body(
                msgs_her, [], category='C', scene_state={'intimate_active': True, 'host_release': True},
            )
            parsed_her = sp.resolution(ROOT, files, body_her, check_memory_consistency=False)
            self.assertNotIn('host_release', parsed_her.get('scene_state') or {}, '女主释放与假设句不得放行 host_release')

        # A2. 娇嗔前缀（进来吧，你不要太重）不误判口头拒绝；同句含硬拒绝（别说出去住手放开我）绝不被话题词绕过
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '进来吧，你不要太重。'}], '苏婉青'), 'yes')
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '可以，先不要开灯。'}], '苏婉青'), 'yes')
        self.assertEqual(ic.consent_dialogue_signal([{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '别说出去住手放开我！'}], '苏婉青'), 'no')

        # A3. 含否定/悬停的文学化描写（险些抽搐瘫软却硬生生忍住没泄）必须仍锁入 climax_held_targets
        st_a3 = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        with tempfile.TemporaryDirectory() as td:
            root, _ = _write_stage(td, st_a3)
            files = _files_from_stage(root)
            msgs_hold = [
                {'kind': 'narration', 'speaker': '', 'text': '徐志北深顶花心，她弓起脊背险些抽搐瘫软，却在临界点硬生生忍住没泄。'},
            ]
            body_hold = _resolution_body(
                msgs_hold,
                [{'group': 'ds_events', 'target': '沈知韫', 'tags': ['高潮_重度累积'], 'evidence': msgs_hold[0]['text']}],
                category='C', scene_state={'intimate_active': True},
            )
            parsed_hold = sp.resolution(ROOT, files, body_hold, check_memory_consistency=False)
            self.assertIn('沈知韫', parsed_hold['climax_held_targets'], '含否定悬停的文学高潮描写不得跳过 climax_held_targets')

        # A4. 递茶安慰说「不用担心」不得被 _CARE_NO 误杀 AFFECTION_03
        self.assertEqual(
            sp._admit_tags(ic, ['基础安抚'], '苏婉青', '他递过热茶轻声安慰说不用担心，苏婉青垂眸安静听着。', [], 'A', False),
            ['基础安抚'],
        )

        # A5. 连拍遇停手 stop 同步清空 host_edging_streak / session_releases 并回落 host_climax
        st_a5 = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        st_a5['intimate']['host_phys'].update({'desire': 80, 'climax': 90, 'edging_streak': 2, 'session_releases': 1, 'refractory': 1})
        cl_stop = scluster.empty_cluster(save_epoch='e5', base_revision='r5', location='徐家主宅', cast=['沈知韫'])
        cl_stop['beats'] = [{
            'id': 'b-stop', 'input': '停手放开',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '徐志北立刻停手退开。'}],
        }]
        sh_stop = scluster.compute_shadow_physiology(st_a5, cl_stop)
        self.assertFalse(sh_stop['scene_active'])
        self.assertEqual(sh_stop['host_edging_streak'], 0)
        self.assertEqual(sh_stop['host_session_releases'], 0)
        self.assertEqual(sh_stop['host_climax'], 50)
        self.assertEqual(sh_stop['host_refractory'], 0)

        # A6. advance_intimate_state 直调带 stop 事实时不得放行 scene_state.host_release
        st_a6 = self._base_state(scene_active=True, privacy='locked_private', cast=('沈知韫',))
        st_a6['intimate']['host_phys'].update({'desire': 85, 'climax': 90, 'release_count': 0})
        stop_facts = [{'order': 0, 'kind': 'stop', 'heroine': '沈知韫', 'occurred': True, 'result': 'confirmed', 'boundary': True, 'evidence': '沈知韫喊停推开'}]
        ic.advance_intimate_state(
            st_a6, {'shame_events': {}, 'ds_events': {}, 'host_events': []},
            scene_state={'host_release': True, 'intimate_active': True},
            active_cast=['沈知韫'], building_cast=['沈知韫'], category='C',
            prose_text='沈知韫喊停推开。', facts=stop_facts,
        )
        self.assertEqual(st_a6['intimate']['host_phys']['release_count'], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)

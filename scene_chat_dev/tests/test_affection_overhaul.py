#!/usr/bin/env python3
"""好感属性全链路重构（P0/P1/P2）与五类边界专项回归测试。

全在隔离临时目录运行，零触碰项目现用 存档/、data.json、.round-runtime/。
"""
import json
import os
import re
import shutil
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
import story_compiler as sc
import story_progression as sp
import story_service as ss


def _link_project_assets(tmp_root: Path):
    """在隔离目录拷贝只读资产（避免 symlink 触发工作区越界校验），绝不写回原工作区。"""
    for rel in ('txt文件', '知识库'):
        src = ROOT / rel
        dst = tmp_root / rel
        if src.is_dir() and not dst.exists():
            shutil.copytree(src, dst)
    for rel in ('injection_core.py', 'relationship_query.py'):
        src = ROOT / rel
        dst = tmp_root / rel
        if src.is_file() and not dst.exists():
            shutil.copy2(src, dst)


class _IsolatedSaveTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(prefix='tmp_aff_overhaul-')
        self.root = Path(self.tmp_dir.name)
        _link_project_assets(self.root)
        self.prev_ic = (ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = self.prev_ic
        self.tmp_dir.cleanup()

    def _bind(self):
        ic.BASE_DIR = str(self.root)
        ic.MEMORY_FILE = str(self.root / save_store.RENDERED_MEMORY_PATH)
        ic.ITEM_FILE = str(self.root / save_store.RENDERED_ITEMS_PATH)
        ic.DATA_JSON_FILE = str(self.root / 'data.json')

    def _init_save(self, mutator=None):
        st = save_store.default_state()
        layers = save_store.default_layers()
        if mutator:
            mutator(st, layers)
        save_store.save_bundle(self.root, st, layers)
        self._bind()
        return st, layers

    def _files_dict(self):
        out = {}
        for rel in (
            save_store.RENDERED_MEMORY_PATH,
            save_store.RENDERED_ITEMS_PATH,
            save_store.SAVE_STATE_PATH,
            save_store.MEMORY_STORE_PATH,
            save_store.RECENT_PLAYBACK_PATH,
        ):
            p = self.root / rel
            if p.is_file():
                out[rel] = p.read_bytes()
        return out


class P0Zone1StageHotSwitchTests(unittest.TestCase):
    """P0-1: interaction_runtime Zone 1 阶段缓存错键修复（char_stage / unlocked_secrets 热切）。"""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(prefix='tmp_z1_stage-')
        self.root = Path(self.tmp_dir.name)
        _link_project_assets(self.root)
        self.prev_ic = (ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
        ic.BASE_DIR = str(self.root)
        ic.MEMORY_FILE = str(self.root / save_store.RENDERED_MEMORY_PATH)
        ic.ITEM_FILE = str(self.root / save_store.RENDERED_ITEMS_PATH)
        ic.DATA_JSON_FILE = str(self.root / 'data.json')
        st = save_store.default_state()
        st['cast'] = ['沈知韫']
        st['panels']['沈知韫'].update({'好感': 52, '堕落': 0, '羞耻': 95})
        save_store.save_bundle(self.root, st, save_store.default_layers())
        self.svc = ss.StoryService(self.root)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        ic.BASE_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = self.prev_ic
        self.tmp_dir.cleanup()

    def _begin_game(self):
        snap = self.svc.interaction_snapshot()
        sp.create(self.svc, {
            'request_id': 'z1-begin',
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'action': '继续当前剧情',
            'entry_mode': ir.MODE,
            'operation': None,
            'selection': {'segment_id': '', 'option_id': 'BEGIN'},
            'model_key': None,
        })
        tasks = self.svc._read()
        job = tasks['jobs']['z1-begin']
        job['status'] = 'validating'
        self.svc._write(tasks)
        payload = {
            'schema_version': 3,
            'entry_mode': ir.MODE,
            'request_id': 'z1-begin',
            'base_revision': job['working_revision'],
            'input': '继续当前剧情',
            'messages': [{'kind': 'narration', 'speaker': '', 'text': '清晨阳光照进主宅客厅，沈知韫正低头翻阅日程。'}],
            'decision': {
                'prompt': '客厅里安静下来，你准备如何继续？',
                'options': [
                    {'id': 'A', 'text': '问问今天家里的安排'},
                    {'id': 'B', 'text': '顺手帮她递过茶杯'},
                    {'id': 'C', 'text': '试探她的真实想法'},
                ],
            },
            'selection': {'segment_id': '', 'option_id': 'BEGIN'},
            'operation': None,
            'handoff': '',
            'resolution': {
                'category': 'SYSTEM',
                'basis': '开场',
                'clock': {'day': 1, 'time': '09:30', 'basis': '开场时间'},
                'events': [],
                'memory': {'fact': '', 'transfers': {}, 'compact': ''},
                'conditions': None,
                'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                'task': None,
                'items': [],
            },
            'audit': {
                'required_reads_verified': True,
                'origin': 'model',
                'reservation': job['reservation'],
                'checks': {'intent': '开场', 'knowledge': '开场', 'action': '无', 'pace': '开场'},
                'quality_flags': [],
            },
        }
        self.svc.store.submit(payload)
        row = ir.segment(self.svc.store.root, self.svc.store._files())
        total = len(row.get('messages') or [])
        for step in range(1, total + 1):
            ir.update_playback(self.svc.store, row, step, False)
        ir.update_playback(self.svc.store, row, total, True)

    def _prepare_turn(self, req_id):
        snap = self.svc.interaction_snapshot()
        row = ir.segment(self.svc.store.root, self.svc.store._files())
        sp.create(self.svc, {
            'request_id': req_id,
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
            'action': row['decision']['options'][0]['text'],
            'entry_mode': ir.MODE,
            'operation': None,
            'selection': {'segment_id': row['id'], 'option_id': 'A'},
            'model_key': None,
        })
        tasks = self.svc._read()
        job = tasks['jobs'][req_id]
        job['status'] = 'generating'
        job['lease'] = 'lease-' + req_id
        self.svc._write(tasks)
        return job

    def test_01_same_stage_reuses_zone1_while_stage_jump_invalidates_cache(self):
        self._begin_game()
        job1 = self._prepare_turn('z1-stage-1')
        mat1 = ir.material_delivery_v2(
            self.svc, 'z1-stage-1', job1, 'chat-z1', 'part-1',
            options={'protocol_mode': 'dual_stream_v2', 'is_fresh_session': True},
        )
        z0_sha_1 = mat1['zone0_sha256']
        z1_sha_1 = mat1['zone1_sha256']
        flags_1 = mat1['session_meta']['zone1_flags']
        self.assertEqual((flags_1.get('char_stage') or {}).get('沈知韫'), 'stage1')

        # Clear open test job before mutating save_state on disk for next turn check
        t_clear = self.svc._read()
        t_clear['jobs'].pop('z1-stage-1', None)
        self.svc._write(t_clear)

        # Same stage (aff 52 -> 56, still stage1): MUST reuse Zone 1 SHA unchanged
        st, layers, _ = save_store.load_bundle(self.root)
        st['panels']['沈知韫']['好感'] = 56
        save_store.save_bundle(self.root, st, layers)
        job_same = self._prepare_turn('z1-stage-same')
        mat_same = ir.material_delivery_v2(
            self.svc, 'z1-stage-same', job_same, 'chat-z1', 'part-1',
            options={
                'protocol_mode': 'dual_stream_v2',
                'is_fresh_session': False,
                'last_committed_sequence': max(1, mat1['last_committed_sequence']),
                'synced_zone0_sha256': z0_sha_1,
                'synced_zone1_sha256': z1_sha_1,
                'synced_zone1_flags': flags_1,
            },
        )
        self.assertEqual(mat_same['zone1_sha256'], z1_sha_1)
        self.assertFalse(mat_same['include_full_anchor'])

        t_clear2 = self.svc._read()
        t_clear2['jobs'].pop('z1-stage-same', None)
        self.svc._write(t_clear2)

        # Stage jump (aff 56->74, shame 95->68, stage1 -> stage2): MUST invalidate Zone 1 cache and refresh anchor!
        st, layers, _ = save_store.load_bundle(self.root)
        st['panels']['沈知韫'].update({'好感': 74, '羞耻': 68})
        save_store.save_bundle(self.root, st, layers)
        job_jump = self._prepare_turn('z1-stage-jump')
        mat_jump = ir.material_delivery_v2(
            self.svc, 'z1-stage-jump', job_jump, 'chat-z1', 'part-1',
            options={
                'protocol_mode': 'dual_stream_v2',
                'is_fresh_session': False,
                'last_committed_sequence': max(1, mat1['last_committed_sequence']),
                'synced_zone0_sha256': z0_sha_1,
                'synced_zone1_sha256': z1_sha_1,
                'synced_zone1_flags': flags_1,
            },
        )
        self.assertEqual((mat_jump['session_meta']['zone1_flags'].get('char_stage') or {}).get('沈知韫'), 'stage2')
        self.assertNotEqual(mat_jump['zone1_sha256'], z1_sha_1)
        self.assertTrue(mat_jump['include_full_anchor'])


class P0ConsentAndEngineBoundaryTests(_IsolatedSaveTestCase):
    """P0-2: v2 同意态两端修复（高墙期含混承受设防 + 高好感显式违背不归零 + 杠杆/Buff 复活）。"""

    def test_01_high_wall_ambiguous_penalizes_and_honors_leverage(self):
        # 沈知韫高墙（羞耻100/堕落0/好感52<65）+ 含混承受 -> 不可零扣分
        def mut(st, _):
            st['panels']['沈知韫'].update({'好感': 52, '羞耻': 100, '堕落': 0})

        self._init_save(mut)
        res_plain = ic.process_affection_system(
            {}, {'沈知韫': [ic._event_tag('SHAME_02')]},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            privacy='private_alone', active_cast=['沈知韫'],
            settlement_policy='v2',
            consent_map={'沈知韫': {'state': ic.CONSENT_AMBIGUOUS}},
        )
        self.assertLess(res_plain['沈知韫'], 52, '高墙期含混承受不得零扣分穿透')

        # 商业杠杆介入后应减免高墙期含混承受惩罚
        self._init_save(mut)
        res_lev = ic.process_affection_system(
            {}, {'沈知韫': [ic._event_tag('SHAME_02')]},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            business_leverage=True,
            privacy='private_alone', active_cast=['沈知韫'],
            settlement_policy='v2',
            consent_map={'沈知韫': {'state': ic.CONSENT_AMBIGUOUS}},
        )
        self.assertGreater(res_lev['沈知韫'], res_plain['沈知韫'], '商业杠杆应对高墙期含混承受生效')

        # 破墙后（羞耻85/堕落20）含混承受保持零扣分，兼容既有中段体验
        def mut_broken(st, _):
            st['panels']['苏婉青'].update({'好感': 16, '羞耻': 85, '堕落': 20})

        self._init_save(mut_broken)
        res_broken = ic.process_affection_system(
            {}, {'苏婉青': [ic._event_tag('SHAME_02')]},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            privacy='private_alone', active_cast=['苏婉青'],
            settlement_policy='v2',
            consent_map={'苏婉青': {'state': ic.CONSENT_AMBIGUOUS}},
        )
        self.assertEqual(res_broken.get('苏婉青', 16), 16)

    def test_02_high_affection_explicit_violation_never_zeros(self):
        # aff=82, shame=35 (低羞耻): 显式口头拒绝 + C烈度_中度 必须走 (1,2,4,6) -> -2，不得归零
        def mut(st, _):
            st['panels']['苏婉青'].update({'好感': 82, '羞耻': 35, '堕落': 25})

        self._init_save(mut)
        res_verbal = ic.process_affection_system(
            {}, {'苏婉青': [ic._event_tag('SHAME_02')]},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            privacy='private_alone', active_cast=['苏婉青'],
            settlement_policy='v2',
            consent_map={'苏婉青': {'state': ic.CONSENT_VERBAL_NO}},
        )
        self.assertEqual(res_verbal['苏婉青'], 80)

        # aff=90, shame=25: 胁迫违背必须走全额矩阵 (-4/-6/-6/-8)
        def mut_90(st, _):
            st['panels']['沈知韫'].update({'好感': 90, '羞耻': 25, '堕落': 40})

        self._init_save(mut_90)
        res_coerced = ic.process_affection_system(
            {}, {'沈知韫': [ic._event_tag('SHAME_01')]},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            privacy='private_alone', active_cast=['沈知韫'],
            settlement_policy='v2',
            consent_map={'沈知韫': {'state': ic.CONSENT_COERCED}},
        )
        self.assertEqual(res_coerced['沈知韫'], 86)


class P0Zone2FourQuadrantsTests(unittest.TestCase):
    """P0-3: Zone 2 全周期四象限、SES/SIS 象限激活、>=75 察觉信号、零数字与零咨询室词。"""

    BANNED_THERAPIST = (
        '不能据此推断同意',
        '私下可直接商量需要或纠正做法',
        '举手就停',
        '独处和数值不代表愿意',
        '重新开始须另有双方意愿',
        '余温中可安静休息，照料须有明确接纳',
    )

    def _brief(self, name, aff, dep, shame, *, desire=20, res=0, intimate_active=False):
        st = save_store.default_state()
        st['cast'] = [name]
        st['panels'][name].update({'好感': aff, '堕落': dep, '羞耻': shame, '欲望': desire, '体力': 90})
        st['npc_mind'][name]['resentment'] = res
        st['intimate']['scene_active'] = intimate_active
        st['intimate']['privacy'] = 'private_alone'
        mem = save_store.render_memory_txt(st, save_store.default_layers())
        return sc.compile_state_qualitative_brief(
            {
                'location': '徐家主宅',
                'cast': [name],
                'panels': [ln for ln in mem.splitlines() if ln.startswith('[') and ']' in ln],
                'presence': {},
                'intimate': st['intimate'],
                'npc_mind': st['npc_mind'],
                'mechanics': st['mechanics'],
            },
            mem,
        )

    def test_01_four_quadrants_differentiated_in_daily_and_intimate(self):
        quadrants = [
            ('Q1_early_wall', 35, 0, 95, 10),
            ('Q2_low_aff_high_dep', 28, 38, 45, 55),
            ('Q3_high_aff_low_dep', 82, 8, 72, 40),
            ('Q4_high_aff_high_dep', 86, 48, 30, 75),
        ]
        for intimate_active in (False, True):
            for qname, aff, dep, shame, des in quadrants:
                seen_lines = {}
                for h in save_store.HEROINES:
                    brief = self._brief(h, aff, dep, shame, desire=des, intimate_active=intimate_active)
                    self.assertIn(h, brief)
                    for phrase in self.BANNED_THERAPIST:
                        self.assertNotIn(phrase, brief, f'{qname}/{h}/intimate={intimate_active} 含禁词: {phrase}')
                    sanitized = re.sub(r'近期关系变化[+\-]?\d+，未消芥蒂\d+[^；。\n]*', '', brief)
                    self.assertIsNone(re.search(r'(?:好感|堕落|羞耻|欲望)\s*[=：:]?\s*\d+', sanitized),
                                      f'不得泄露原始数值: {sanitized}')
                    seen_lines[h] = brief
                if qname != 'Q1_early_wall':
                    self.assertEqual(len(set(seen_lines.values())), 3,
                                     f'{qname} (intimate={intimate_active}) 三女主定性应有差异')

    def test_02_ses_sis_quadrant_and_75_sensitivity_cue(self):
        # Q3 高好感+高欲+中高羞耻 -> 激活欲拒还迎张力提示 + >=75 极为敏锐察觉
        b75 = self._brief('沈知韫', 80, 12, 68, desire=72, res=0, intimate_active=False)
        self.assertIn('极为敏锐', b75)
        self.assertIn('欲拒还迎', b75)
        # 高芥蒂(>=30) 应抑制 >=75 敏锐纵容锚
        b75_res = self._brief('沈知韫', 80, 12, 68, desire=72, res=35, intimate_active=False)
        self.assertNotIn('极为敏锐', b75_res)


class P0WhitelistBudgetAndP1FactsTests(_IsolatedSaveTestCase):
    """P0-4 + P1-1 + P2-3: v2 白名单、预算过滤顺序、AFFECTION_13/12 解死、苏婉青自然交底与场次簇扩容。"""

    def test_01_v2_event_catalog_omits_affection_07_while_v1_keeps_it(self):
        cat_v2 = sc.compile_event_catalog(ROOT, settlement_policy='v2')
        cat_v1 = sc.compile_event_catalog(ROOT, settlement_policy='v1')
        self.assertNotIn('暴跌回升_恢复中', cat_v2['affection_events'])
        self.assertIn('暴跌回升_恢复中', cat_v1['affection_events'])

    def test_02_resolution_v2_strips_derived_and_consent_before_budget_trim(self):
        self._init_save(lambda st, _: (
            st['panels']['苏婉青'].update({'好感': 65, '羞耻': 60, '堕落': 20}),
            st['presence']['苏婉青'].update({'location': '徐家主宅'}),
            st.update({'cast': ['苏婉青']}),
            st['intimate'].update({'privacy': 'private_alone', 'present_actors': ['苏婉青']}),
        ))
        files = self._files_dict()
        body = {
            'input': '轻声安抚她并倾听她的委屈',
            'selection': {'segment_id': 's1', 'option_id': 'B'},
            'messages': [
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '我愿意，今晚留下来陪我聊聊吧。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '徐志北伸手搂住苏婉青的腰，低声安抚并倾听她压抑许久的心事。'},
            ],
            'resolution': {
                'category': 'B',
                'basis': '私下安抚与深度交心',
                'clock': {'day': 1, 'time': '10:00', 'basis': '交谈半小时'},
                'events': [
                    {
                        'group': 'affection_events',
                        'target': '苏婉青',
                        'tags': ['明确应允', '暴跌回升_恢复中', '基础安抚', '情感共振_深度交心'],
                        'evidence': '我愿意，今晚留下来陪我聊聊吧。',
                    },
                ],
                'memory': {'fact': '苏婉青倾诉委屈并应允留下陪伴。', 'transfers': {}, 'compact': ''},
                'conditions': {
                    'intensity': 'B', 'effective_progress': True, 'scene': '徐家主宅',
                    'npc': '苏婉青', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
                },
                'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                'task': None,
                'items': [],
            },
            'audit': {
                'player_input': '轻声安抚她并倾听她的委屈',
                'privacy': 'private_alone',
                'reservation': {'status': 'held', 'quote': {'kind': 'action', 'before': 100, 'reserved': 5, 'base': 5, 'total': 5, 'category': 'B'}},
            },
        }
        parsed = sp.resolution(self.root, files, body)
        aff_tags = parsed['events'].get('affection_events', {}).get('苏婉青', [])
        self.assertNotIn('暴跌回升_恢复中', aff_tags)
        self.assertNotIn('明确应允', aff_tags)
        self.assertIn('基础安抚', aff_tags)
        self.assertIn('情感共振_深度交心', aff_tags)
        self.assertEqual((parsed['consent'].get('苏婉青') or {}).get('state'), ic.CONSENT_YES)

    def test_03_cluster_batch_widens_tag_budget(self):
        self._init_save(lambda st, _: (
            st['panels']['苏婉青'].update({'好感': 65, '羞耻': 60, '堕落': 20}),
            st['presence']['苏婉青'].update({'location': '徐家主宅'}),
            st.update({'cast': ['苏婉青']}),
            st['intimate'].update({'privacy': 'private_alone', 'present_actors': ['苏婉青']}),
        ))
        files = self._files_dict()
        body = {
            'input': '替她解围并轻声安抚',
            'selection': {'segment_id': 's1', 'option_id': 'B'},
            'messages': [
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '你今天真的替我撑腰了，这份心意我记着。'},
                {'kind': 'action', 'speaker': '徐志北', 'text': '我替她解围并温柔安抚，随后陪她聊了许久。'},
            ],
            'resolution': {
                'category': 'B',
                'basis': '多拍场次簇合并结算',
                'clock': {'day': 1, 'time': '10:30', 'basis': '4拍长段互动'},
                'events': [
                    {
                        'group': 'affection_events',
                        'target': '苏婉青',
                        'tags': ['基础安抚', '情感共振_深度交心', '危机并肩_实质破局'],
                        'evidence': '你今天真的替我撑腰了，这份心意我记着。',
                    },
                ],
                'memory': {'fact': '多拍场次簇内持续照拂并替苏婉青解围。', 'transfers': {}, 'compact': ''},
                'conditions': {
                    'intensity': 'B', 'effective_progress': True, 'scene': '徐家主宅',
                    'npc': '苏婉青', 'action_changed': True, 'stress_signals': 0, 'breakout_triggered': [],
                },
                'sleep': {'kind': 'none', 'start': None, 'evidence': ''},
                'task': None,
                'items': [],
            },
            'audit': {
                'player_input': '替她解围并轻声安抚',
                'privacy': 'private_alone',
                'reservation': {
                    'status': 'held',
                    'quote': {
                        'kind': 'action', 'before': 100, 'reserved': 5, 'base': 5, 'total': 5, 'category': 'B',
                        'cluster_seal': True, 'cluster_beat_count': 4,
                    },
                },
            },
        }
        parsed = sp.resolution(self.root, files, body)
        aff_tags = parsed['events'].get('affection_events', {}).get('苏婉青', [])
        self.assertEqual(len(aff_tags), 3, f'4拍场次簇应保留3个合法好感标签，实际: {aff_tags}')

    def test_04_affection_13_player_repair_and_boundary_guards(self):
        st = save_store.default_state()
        st['npc_mind']['苏婉青']['relations']['pending'] = ['接触']
        msgs = [{'kind': 'action', 'speaker': '徐志北', 'text': '我立刻松开手退后一步，低声道：抱歉，刚才是我唐突了。'}]

        # 1) 正常停手致歉 -> 合法生成 repair(heroine='苏婉青', topic='接触')
        facts_ok = []
        sp._player_contact_repair_facts('抱歉，刚才是我唐突了，我立刻停手退开', msgs, ['苏婉青'], facts_ok, st)
        self.assertTrue(any(f['kind'] == 'repair' and f['heroine'] == '苏婉青' and f['topic'] == '接触' for f in facts_ok),
                        facts_ok)

        # 2) 否定句 -> 不得误触发
        facts_neg = []
        sp._player_contact_repair_facts('我没打算停手，也不会道歉',
                                        [{'kind': 'dialogue', 'speaker': '徐志北', 'text': '我不会退开，更不会道歉。'}],
                                        ['苏婉青'], facts_neg, st)
        self.assertEqual(facts_neg, [])

        # 3) 反问句 -> 不得误触发
        facts_q = []
        sp._player_contact_repair_facts('我凭什么要停手道歉？',
                                        [{'kind': 'dialogue', 'speaker': '徐志北', 'text': '我凭什么道歉？'}],
                                        ['苏婉青'], facts_q, st)
        self.assertEqual(facts_q, [])

        # 4) 同时出现新触碰事实 -> 拦截
        facts_touch = [{'kind': 'touch', 'heroine': '苏婉青', 'result': 'confirmed', 'initiator': '徐志北'}]
        sp._player_contact_repair_facts('抱歉，我退开一点', msgs, ['苏婉青'], facts_touch, st)
        self.assertFalse(any(f['kind'] == 'repair' for f in facts_touch))

    def test_05_affection_12_coy_decoupled_without_opening_depravity_04(self):
        st, _ = self._init_save(lambda s, _: s['panels']['沈知韫'].update({'好感': 72, '羞耻': 75, '堕落': 5}))
        st['intimate']['privacy'] = 'private_alone'
        engine = rr._engine(self.root, self.root)
        facts = [{'kind': 'touch', 'heroine': '沈知韫', 'result': 'confirmed', 'initiator': '徐志北', 'region': '手'}]
        groups = {g: {} for g in engine._load_event_registry()['groups']}
        groups['affection_events']['沈知韫'] = [ic._event_tag('AFFECTION_12')]
        groups['shame_events']['沈知韫'] = [ic._event_tag('SHAME_01')]
        groups['depravity_events']['沈知韫'] = [ic._event_tag('DEPRAVITY_04')]
        notes = []
        coy_out = set()
        msgs_soft = [
            {'kind': 'action', 'speaker': '沈知韫', 'text': '她耳根泛红，嘴上低声嗔怪一句没规矩，肩头却软下来没有推开。'},
        ]
        initiated = sp._gate_relations(engine, groups, facts, st, 'C', False, notes,
                                       messages=msgs_soft, coy_eligible_out=coy_out)
        self.assertNotIn('沈知韫', initiated, '非女主主动发起时 initiated 必须保持空，防止误开 DEPRAVITY_04')
        self.assertIn('沈知韫', coy_out, '软化拉扯语境应允许 AFFECTION_12 通过 coy_eligible')
        self.assertIn(ic._event_tag('AFFECTION_12'), groups['affection_events'].get('沈知韫', []))
        self.assertNotIn(ic._event_tag('DEPRAVITY_04'), groups['depravity_events'].get('沈知韫', []))

        # 硬拒正文必须拦截 AFFECTION_12
        groups2 = {g: {} for g in engine._load_event_registry()['groups']}
        groups2['affection_events']['沈知韫'] = [ic._event_tag('AFFECTION_12')]
        coy_out2 = set()
        msgs_hard = [{'kind': 'action', 'speaker': '沈知韫', 'text': '她冷着脸一把推开，厉声喝道滚开，别碰我。'}]
        sp._gate_relations(engine, groups2, facts, st, 'C', False, [], messages=msgs_hard, coy_eligible_out=coy_out2)
        self.assertNotIn('沈知韫', coy_out2)
        self.assertNotIn(ic._event_tag('AFFECTION_12'), groups2['affection_events'].get('沈知韫', []))

    def test_06_su_85_95_natural_confiding_vs_vague_trust(self):
        # 自然口语交底 + 托付 -> 抽取 disclose + trust
        facts_ok = []
        msgs_ok = [
            {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '不瞒你说，承邺让我留意主宅动向，这些底细和账本我只敢说给你听，往后这屋里也托付给你了。'},
        ]
        sp._relation_facts(msgs_ok, ['苏婉青'], ['苏婉青'], facts_ok)
        kinds = {f['kind'] for f in facts_ok if f['heroine'] == '苏婉青'}
        self.assertIn('disclose', kinds, facts_ok)
        self.assertIn('trust', kinds, facts_ok)

        # 泛泛客套/否定 -> 不得触发
        facts_bad = []
        msgs_bad = [
            {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '我相信你，不过我才不会把心里话托付给你。'},
        ]
        sp._relation_facts(msgs_bad, ['苏婉青'], ['苏婉青'], facts_bad)
        self.assertFalse(any(f['kind'] in ('disclose', 'trust') for f in facts_bad), facts_bad)


class P1IntimateFeedbackAndOldSaveTests(_IsolatedSaveTestCase):
    """P1-2 + 旧档归一: 非强迫绝顶 +1(场限3)、招牌敏感带里程碑 +2(永久一次)、强迫阻断、旧档兼容。"""

    def test_01_climax_feedback_cap_and_reset(self):
        st, _ = self._init_save(lambda s, _: (
            s['panels']['沈知韫'].update({'好感': 70, '羞耻': 50, '堕落': 20, '欲望': 80, '高潮': 95, '体力': 80}),
            s['intimate'].update({'scene_active': True, 'privacy': 'private_alone'}),
        ))
        # 连发 4 次非强迫高潮：前 3 次各 +1 (70->71->72->73)，第 4 次触及场上限 3 不再涨
        climax_tag = ic._event_tag('DS_17')
        intimate_facts = [{
            'kind': 'touch', 'heroine': '沈知韫', 'zone': 'waist', 'stim': 'fondle',
            'initiator': '徐志北', 'occurred': True, 'eligible': True, 'result': 'confirmed',
            'evidence': '在私密房间内贴身拥吻并持续爱抚腰际',
        }]
        for _ in range(4):
            st['panels']['沈知韫']['高潮'] = 0
            st['panels']['沈知韫']['体力'] = 80
            st['panels']['沈知韫']['欲望'] = 85
            ic.advance_intimate_state(
                st,
                {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {'沈知韫': [climax_tag]}, 'affection_events': {}},
                active_cast=['沈知韫'],
                category='C',
                facts=intimate_facts,
                consent_map={'沈知韫': {'state': ic.CONSENT_YES}},
            )
        self.assertTrue(st['intimate']['scene_active'])
        self.assertEqual(st['panels']['沈知韫']['好感'], 73)
        self.assertEqual(st['intimate']['session_intimate_aff']['沈知韫'], 3)

        # 切地点退出亲密态后 session_intimate_aff 清零
        ic.advance_intimate_state(st, {}, active_cast=['沈知韫'], location_changed=True, category='A')
        self.assertEqual(st['intimate']['session_intimate_aff']['沈知韫'], 0)

    def test_02_coercive_climax_and_low_stamina_blocked(self):
        st, _ = self._init_save(lambda s, _: (
            s['panels']['沈知韫'].update({'好感': 70, '羞耻': 50, '堕落': 20, '欲望': 85, '高潮': 0, '体力': 80}),
            s['intimate'].update({'scene_active': True, 'privacy': 'private_alone'}),
        ))
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_深度']}, 'ds_events': {'沈知韫': [ic._event_tag('DS_17')]}, 'affection_events': {}},
            active_cast=['沈知韫'],
            category='C',
            facts=[{
                'kind': 'touch', 'heroine': '沈知韫', 'zone': 'waist', 'stim': 'fondle',
                'initiator': '徐志北', 'occurred': True, 'eligible': True, 'result': 'confirmed',
                'evidence': '强行压住腰身不让抽离',
            }],
            consent_map={'沈知韫': {'state': ic.CONSENT_COERCED}},
        )
        self.assertEqual(st['panels']['沈知韫']['好感'], 70, '强迫态高潮严禁涨好感')

    def test_03_signature_zone_milestone_one_time_bonus(self):
        st, _ = self._init_save(lambda s, _: (
            s['panels']['沈知韫'].update({'好感': 70, '羞耻': 55, '堕落': 15, '欲望': 60, '高潮': 10, '体力': 85}),
            s['intimate'].update({'scene_active': True, 'privacy': 'private_alone'}),
        ))
        st['intimate']['body_dev']['沈知韫']['foot'] = 17  # Lv.0 -> Lv.1 (threshold 20)
        facts = [{
            'order': 0, 'kind': 'touch', 'heroine': '沈知韫', 'zone': 'foot', 'initiator': '徐志北',
            'occurred': True, 'eligible': True, 'result': 'confirmed', 'evidence': '轻吻她的玉足脚踝',
        }]
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_中度']}, 'affection_events': {}},
            scene_state={'body_acts': {'沈知韫': ['foot']}},
            active_cast=['沈知韫'],
            category='C',
            facts=facts,
            consent_map={'沈知韫': {'state': ic.CONSENT_YES}},
        )
        self.assertGreaterEqual(st['intimate']['body_dev']['沈知韫']['foot'], 20)
        self.assertEqual(st['panels']['沈知韫']['好感'], 72)
        self.assertIn('aff_sig:foot:1', st['mechanics']['first_triggers'].get('沈知韫', []))

        # 重置开发度再跨一次 Lv.1，永久去重键必须防止重复领取 +2
        st['intimate']['body_dev']['沈知韫']['foot'] = 17
        ic.advance_intimate_state(
            st,
            {'shame_events': {'沈知韫': ['C烈度_中度']}, 'affection_events': {}},
            scene_state={'body_acts': {'沈知韫': ['foot']}},
            active_cast=['沈知韫'],
            category='C',
            facts=facts,
            consent_map={'沈知韫': {'state': ic.CONSENT_YES}},
        )
        self.assertEqual(st['panels']['沈知韫']['好感'], 72)

    def test_04_old_save_without_session_intimate_aff_normalizes_cleanly(self):
        self.assertEqual(save_store.SAVE_SCHEMA_VERSION, 4)
        old = save_store.default_state()
        old['intimate'].pop('session_intimate_aff', None)
        norm = save_store.normalize_state(old)
        self.assertEqual(norm['intimate']['session_intimate_aff'], {h: 0 for h in save_store.HEROINES})


class P2LateBeatsVigilanceShopAndWalTests(_IsolatedSaveTestCase):
    """P2-1/2 + WAL: 6条80+变故门槛、高好感监视掩护放大、商城平行解锁/动态下限与苏解锁WAL隔离。"""

    NEW_BEAT_IDS = (
        'BEAT-T3-EROTIC-SHEN-STUDY-LOCK-FOOT',
        'BEAT-T3-EROTIC-SHEN-MUTE-CALL-CLAIM',
        'BEAT-T3-EROTIC-SU-RING-OFF-ZIPPER',
        'BEAT-T3-EROTIC-SU-UNLOCKED-CLOSET-TIPOFF',
        'BEAT-T3-EROTIC-WEI-PORTRAIT-CORNER-CLAIM',
        'BEAT-T3-EROTIC-WEI-MIDNIGHT-DOOR-BOLT',
    )

    @staticmethod
    def _parse_vig(val):
        m = re.search(r'警惕\s*(\d+)', str(val))
        return int(m.group(1)) if m else -1

    def test_01_six_new_late_beats_schema_and_su_86_gate(self):
        cat = sp.load_world_beats(ROOT, optional=False)
        by_id = {b['id']: b for b in cat['beats']}
        self.assertEqual(len(by_id), len(cat['beats']), '世界变故库 id 必须全局唯一')
        for bid in self.NEW_BEAT_IDS:
            self.assertIn(bid, by_id, f'缺少新增变故: {bid}')
            b = by_id[bid]
            self.assertEqual(b['category'], 'erotic_accident')
            self.assertEqual(b['tier'], 'tier3')
            for forbidden in ('好感', '堕落', '羞耻', '系统', '属性'):
                self.assertNotIn(forbidden, b['objective_event'], f'{bid} 正文不得含系统词 {forbidden}')
        su_unlock_beat = by_id['BEAT-T3-EROTIC-SU-UNLOCKED-CLOSET-TIPOFF']
        self.assertEqual(su_unlock_beat['min_affection'], 86, '苏婉青解封专属变故门槛应高于85封顶')

    def test_02_high_affection_vigilance_cover_requires_explicit_reduction_tag(self):
        def mut(st, _):
            st['vigilance']['目标']['苏婉青'].update({'警惕': 40, '发现': 1, '发现几率': 30})
            st['vigilance']['目标']['沈知韫'].update({'警惕': 40, '发现': 1, '发现几率': 30})

        # 1) 无显式降警惕标签：aff=90 与 aff=40 警惕变化完全一致（不得凭空触发额外掩护降警惕）
        self._init_save(mut)
        out_idle_hi = ic.process_vigilance_system(
            {}, {}, str(self.root / save_store.RENDERED_MEMORY_PATH),
            roll_home=False, active_cast=['沈知韫'],
            heroine_affs={'沈知韫': 90}, resentment_map={'沈知韫': 0},
        )
        self._init_save(mut)
        out_idle_lo = ic.process_vigilance_system(
            {}, {}, str(self.root / save_store.RENDERED_MEMORY_PATH),
            roll_home=False, active_cast=['沈知韫'],
            heroine_affs={'沈知韫': 40}, resentment_map={'沈知韫': 0},
        )
        self.assertEqual(self._parse_vig(out_idle_hi['徐承邺_沈知韫']), self._parse_vig(out_idle_lo['徐承邺_沈知韫']))

        # 2) 有显式降警惕标签 + aff>=75 + 低芥蒂 -> 相比 aff=40 额外再降 -3
        self._init_save(mut)
        out_base = ic.process_vigilance_system(
            {'沈知韫': [ic._event_tag('VIGILANCE_05')]}, {},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            roll_home=False, active_cast=['沈知韫'],
            heroine_affs={'沈知韫': 40}, resentment_map={'沈知韫': 0},
        )
        self._init_save(mut)
        notes = []
        out_cover = ic.process_vigilance_system(
            {'沈知韫': [ic._event_tag('VIGILANCE_05')]}, {},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            roll_home=False, active_cast=['沈知韫'],
            heroine_affs={'沈知韫': 82}, resentment_map={'沈知韫': 0},
            calc_notes_out=notes,
        )
        self.assertEqual(
            self._parse_vig(out_base['徐承邺_沈知韫']) - self._parse_vig(out_cover['徐承邺_沈知韫']),
            3,
        )
        self.assertTrue(any('掩护' in n['text'] for n in notes), notes)

        # 3) 苏婉青未倒戈(su_defection_confirmed=False)即使 aff=90+解锁 也不得走 -5 倒戈挡位
        self._init_save(mut)
        out_su_nodef = ic.process_vigilance_system(
            {'苏婉青': [ic._event_tag('VIGILANCE_05')]}, {},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            roll_home=False, active_cast=['苏婉青'],
            intel_state={'su_defection_confirmed': False},
            heroine_affs={'苏婉青': 90}, resentment_map={'苏婉青': 0},
            su_85_unlocked=True,
        )
        self._init_save(mut)
        out_su_def = ic.process_vigilance_system(
            {'苏婉青': [ic._event_tag('VIGILANCE_05')]}, {},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            roll_home=False, active_cast=['苏婉青'],
            intel_state={'su_defection_confirmed': True},
            heroine_affs={'苏婉青': 90}, resentment_map={'苏婉青': 0},
            su_85_unlocked=True,
        )
        self.assertEqual(
            self._parse_vig(out_su_nodef['徐承邺_苏婉青']) - self._parse_vig(out_su_def['徐承邺_苏婉青']),
            2,
        )

    def test_03_dynamic_shop_adds_affection_floor_and_wardrobe_and_options(self):
        st, _ = self._init_save()
        # 动态定制 sensual T2 提交过低 min_any_affection=40 时，服务端硬钳制至 >=72
        # covert 项必须保持 min_any_affection=0
        sp.apply_scene_shop_adds(st, ROOT, [
            {
                'name': '定制真丝吊带睡裙', 'category': 'sensual', 'grade': 'T2', 'price': 36,
                'desc': '柔滑真丝定制睡裙',
                'unlock_req': {'min_any_affection': 40, 'min_max_depravity': 5},
            },
            {
                'name': '定制高阶丝绒礼服', 'category': 'sensual', 'grade': 'T3', 'price': 68,
                'desc': '华贵贴身定制丝绒礼服',
                'unlock_req': {'min_any_affection': 50, 'min_max_depravity': 15},
            },
            {
                'name': '微型隐蔽窃听扣', 'category': 'covert', 'grade': 'T2', 'price': 40,
                'desc': '隐蔽监听设备',
                'unlock_req': {'min_any_affection': 40, 'min_biz': 15},
            },
        ])
        added = {it['name']: it for it in st['shop']['dynamic_catalog']}
        self.assertEqual(added['定制真丝吊带睡裙']['unlock_req']['min_any_affection'], 72)
        self.assertEqual(added['定制真丝吊带睡裙']['unlock_req']['mode'], 'any')
        self.assertEqual(added['定制高阶丝绒礼服']['unlock_req']['min_any_affection'], 82)
        self.assertEqual(added['微型隐蔽窃听扣']['unlock_req'].get('min_any_affection', 0), 0)

        # 衣橱高好感穿戴通道 (boldness=3: aff>=85 & dep>=15; boldness=4: aff>=90 & dep>=45)
        st['panels']['沈知韫'].update({'好感': 86, '羞耻': 60, '堕落': 16})
        gate3 = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', {'boldness': 3, 'name': '蕾丝吊带'}, privacy='private_alone')
        self.assertIn(gate3['story_stance'], ('comply', 'flustered_comply'), gate3)
        st['panels']['沈知韫'].update({'好感': 91, '羞耻': 50, '堕落': 46})
        gate4 = ic.evaluate_wardrobe_wear_gate(st, '沈知韫', {'boldness': 4, 'name': '兔女郎装'}, privacy='private_alone')
        self.assertIn(gate4['story_stance'], ('comply', 'flustered_comply'), gate4)

        # relation_options 高好感私密快捷选项（反锁留人 / 私密唤名 / 苏婉青共谋）
        st['panels']['苏婉青'].update({'好感': 86, '羞耻': 55, '堕落': 18})
        st['mechanics']['su_affection_85_unlocked'] = True
        prof_su = ir._compute_tension_from_bundle(ic, st, '苏婉青', privacy='locked_private')
        opts_su = ic.relation_options(
            '苏婉青', prof_su, affection=86, shame=55, depravity=18,
            passive=2, energy=80, privacy='locked_private', room=['苏婉青'],
            mind={'resentment': 0, 'relations': {'pending': [], 'recent': []}},
            mechanics={'su_affection_85_unlocked': True},
            intimate={'scene_active': False},
        )
        labels = [o['label'] for o in opts_su['options']]
        self.assertTrue(any('反锁留人' in lb for lb in labels), labels)
        self.assertTrue(any('婉青' in lb for lb in labels), labels)
        self.assertTrue(any('共谋' in lb for lb in labels), labels)

    def test_04_su_unlock_with_unlock_out_does_not_bypass_wal(self):
        self._init_save(lambda st, _: (
            st['panels']['苏婉青'].update({'好感': 85, '羞耻': 60, '堕落': 15}),
            st['mechanics'].update({'su_affection_85_unlocked': False}),
        ))
        unlock_out = {}
        ic.process_affection_system(
            {'苏婉青': [ic._event_tag('AFFECTION_08'), ic._event_tag('AFFECTION_09')]},
            {},
            str(self.root / save_store.RENDERED_MEMORY_PATH),
            su_85_unlocked=False,
            unlock_out=unlock_out,
            privacy='private_alone',
            active_cast=['苏婉青'],
        )
        self.assertTrue(unlock_out.get('su_affection_85_unlocked'))
        # 磁盘 save_state.json 中的 su_affection_85_unlocked 必须仍为 False（等待外层 WAL 提交）
        disk_st, _, _ = save_store.load_bundle(self.root)
        self.assertFalse(disk_st['mechanics'].get('su_affection_85_unlocked'),
                         '传了 unlock_out 时不得旁路直写 save_state.json')


if __name__ == '__main__':
    unittest.main(verbosity=2)

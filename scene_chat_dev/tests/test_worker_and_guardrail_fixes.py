"""Regression tests for DeepSeek/reasoning settlement max_tokens escalation and Tier-2 guardrail false-positive remediation."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import agy_story_worker as worker
import interaction_runtime as ir
import story_compiler as sc


class WorkerAndGuardrailFixesTests(unittest.TestCase):
    def test_01_reasoning_model_max_tokens_and_english_truncation_detection(self):
        self.assertTrue(worker._is_reasoning_model_id('deepseek-v4.1-flash-1017'))
        self.assertTrue(worker._is_reasoning_model_id('deepseek-reasoner'))
        self.assertFalse(worker._is_reasoning_model_id('gpt-4o-mini'))

        eng_err = (
            "HTTP 400 https://eazydata.org/v1/chat/completions: "
            "{'message': 'upstream reached the output token limit without response content or tool calls; "
            "increase max_completion_tokens', 'code': 'empty_response'}"
        )
        self.assertTrue(worker._is_truncation_error(eng_err))

        # DeepSeek attempt 1 gets >= 12288; truncation retry escalates to >= 16384
        t1 = worker._resolve_settlement_max_tokens(
            4096, model_id='deepseek-v4.1-flash-1017', enable_thinking=False, attempt=1, last_err=''
        )
        self.assertEqual(t1, 12288)
        t2 = worker._resolve_settlement_max_tokens(
            4096, model_id='deepseek-v4.1-flash-1017', enable_thinking=True, attempt=2, last_err=eng_err
        )
        self.assertEqual(t2, 16384)

        # Non-reasoning model preserves 4096 on attempt 1, escalates on truncation
        n1 = worker._resolve_settlement_max_tokens(
            4096, model_id='gpt-4o-mini', enable_thinking=False, attempt=1, last_err=''
        )
        self.assertEqual(n1, 4096)
        n2 = worker._resolve_settlement_max_tokens(
            4096, model_id='gpt-4o-mini', enable_thinking=False, attempt=2, last_err=eng_err
        )
        self.assertEqual(n2, 8192)

    def test_02_guardrail_exempts_host_document_and_offstage_call_narration(self):
        # Real seq=168 false positive: protagonist picking up his own folders
        msgs_168 = [{
            'kind': 'narration',
            'speaker': '',
            'text': (
                '一夜沉静过去，周五清晨的薄光悄无声息斜切进徐家主宅。'
                '七点二十八分，你换上一身剪裁利落的深色长袖衬衫与西裤，'
                '拿起案头那两份分别标着深圳分部隐秘走账明细与徐承邺外地并购漏洞的牛皮纸袋，'
                '步履从容地走到主卧门前，抬指在虚掩的厚重木门上轻叩两声，随即推门走了进去。'
            ),
        }]
        res_168 = sc.guardrail_check(
            ROOT, '徐家主宅', ['沈知韫'], msgs_168,
            secrets_unlocked=(), held_intel=('INTEL-001', 'INTEL-003'),
        )
        self.assertFalse(
            any(sig.get('code') == 'S02_SHEN_LEDGER' for sig in (res_168.get('review_signals') or ())),
            res_168,
        )

        # Real seq=159 false positive: offstage CFO urgent phone call
        msgs_159 = [{
            'kind': 'narration',
            'speaker': '',
            'text': (
                '她背对着你按下接听键，单手死死按在微凉的落地窗玻璃上稳住发抖的膝盖，另一只手把手机贴到耳边。'
                '寂静的主卧里，听筒那边压低却焦灼的男声隐约漏出几句——正是财务总监在急报深圳分部那笔异常走账的对账缺口还没补齐，问她要不要立刻冻住审批权限。'
            ),
        }]
        res_159 = sc.guardrail_check(
            ROOT, '徐家主宅', ['沈知韫'], msgs_159,
            secrets_unlocked=(),
        )
        self.assertFalse(
            any(sig.get('code') == 'S02_SHEN_LEDGER' for sig in (res_159.get('review_signals') or ())),
            res_159,
        )

        # Director beat BEAT-T2-SHEN-URGENT-AUDIT-CALL unlocks INTEL-001 for that turn
        eff = ir._effective_guardrail_secrets(
            {'mechanics': {'secrets_unlocked': []}},
            None,
            {'director_roll': {'event_id': 'BEAT-T2-SHEN-URGENT-AUDIT-CALL'}},
        )
        self.assertIn('INTEL-001', eff)

        # Player broaching secret in input exempts NPC reaction
        msgs_reply = [{
            'kind': 'dialogue',
            'speaker': '沈知韫',
            'text': '深圳分部隐秘走账的事，你是从哪儿查到的？',
        }]
        res_broach = sc.guardrail_check(
            ROOT, '徐家主宅', ['沈知韫'], msgs_reply,
            secrets_unlocked=(),
            player_input='我直接摊开深圳分部隐秘走账的资料问她。',
        )
        self.assertFalse(
            any(sig.get('code') == 'S02_SHEN_LEDGER' for sig in (res_broach.get('review_signals') or ())),
            res_broach,
        )

    def test_03_genuine_secret_leaks_still_detected(self):
        # Genuine Shen Zhiyun unprompted dialogue leak MUST still trigger S02_SHEN_LEDGER
        msgs_real_leak = [{
            'kind': 'dialogue',
            'speaker': '沈知韫',
            'text': '其实深圳分部隐秘走账是我故意留的缺口，我全告诉你吧。',
        }]
        res_leak = sc.guardrail_check(
            ROOT, '徐家主宅', ['沈知韫'], msgs_real_leak,
            secrets_unlocked=(),
        )
        self.assertTrue(
            any(sig.get('code') == 'S02_SHEN_LEDGER' for sig in (res_leak.get('review_signals') or ())),
            res_leak,
        )

        # Genuine Su Wanqing narration leak MUST still trigger S01_SU_SPY
        res_su = sc.guardrail_check(
            ROOT, '徐家主宅', ['苏婉青'],
            [{'kind': 'narration', 'speaker': '', 'text': '苏婉青刚刚发完那条向承邺汇报主宅动向的短信，屏幕还亮着。'}],
            secrets_unlocked=(),
        )
        self.assertTrue(
            any(sig.get('code') == 'S01_SU_SPY' for sig in (res_su.get('review_signals') or ())),
            res_su,
        )

    def test_04_settlement_unregistered_npc_conditions_and_chinese_group_reroute(self):
        import copy
        import round_runtime as rr

        base_settlement = {
            'operation': '',
            'handoff': '',
            'checks': {'intent': 'ok', 'knowledge': 'ok', 'action': 'ok', 'pace': 'ok'},
            'resolution': {
                'category': 'B',
                'basis': '配角对峙',
                'clock': {'day': 3, 'time': '08:00', 'basis': '推进至八点整'},
                'events': [
                    {'group': '商业_权力博弈', 'target': '系统宿主', 'tags': ['商业_权力博弈'], 'evidence': '稳稳往后压了半小时'},
                ],
                'memory': {'fact': '', 'anchor_ops': [], 'chronicle_digest': ''},
                'conditions': {
                    'intensity': 'B',
                    'effective_progress': True,
                    'scene': '公司',
                    'npc': '林秘书',
                    'action_changed': True,
                    'stress_signals': 3,
                    'breakout_triggered': [],
                },
                'sleep': {'kind': 'none', 'start': '', 'evidence': ''},
                'task': '',
                'items': [],
            },
            'quality_flags': [],
        }

        # 1. Unregistered NPC ('林秘书') + stress_signals=3 + Chinese group name -> sanitized & passes validation
        s1 = copy.deepcopy(base_settlement)
        cleaned1 = ir._sanitize_settlement_mechanical_noise(s1, {}, files={}, root=ROOT)
        self.assertIsNone(s1['resolution']['conditions']['npc'])
        self.assertEqual(s1['resolution']['conditions']['stress_signals'], 0)
        self.assertEqual(s1['resolution']['events'][0]['group'], 'host_events')
        self.assertTrue(any('unregistered_to_none:林秘书' in c for c in cleaned1))
        self.assertTrue(any('zeroed_for_none_npc' in c for c in cleaned1))
        rr._round_conditions(s1['resolution']['conditions'], {'shame_events': {}})

        # 2. Empty npc '' + stress_signals=3 -> zeroed & passes validation
        s2 = copy.deepcopy(base_settlement)
        s2['resolution']['conditions']['npc'] = ''
        s2['resolution']['events'] = []
        ir._sanitize_settlement_mechanical_noise(s2, {}, files={}, root=ROOT)
        self.assertIsNone(s2['resolution']['conditions']['npc'])
        self.assertEqual(s2['resolution']['conditions']['stress_signals'], 0)
        rr._round_conditions(s2['resolution']['conditions'], {'shame_events': {}})

        # 3. Registered main character ('沈知韫') preserves npc & stress_signals
        s3 = copy.deepcopy(base_settlement)
        s3['resolution']['conditions']['npc'] = '沈知韫'
        s3['resolution']['conditions']['stress_signals'] = 2
        s3['resolution']['events'] = []
        ir._sanitize_settlement_mechanical_noise(s3, {}, files={}, root=ROOT)
        self.assertEqual(s3['resolution']['conditions']['npc'], '沈知韫')
        self.assertEqual(s3['resolution']['conditions']['stress_signals'], 2)
        rr._round_conditions(s3['resolution']['conditions'], {'shame_events': {}})

    def test_05_stage2_json_failure_diagnostics_and_meta_brief(self):
        # Truncated JSON -> likely_truncated with positive brace_depth
        trunc_raw = '{"operation":"","checks":{"intent":"test","knowledge":"cut off'
        with self.assertRaises(ValueError) as ctx1:
            worker.normalize_settlement_json(trunc_raw)
        msg1 = str(ctx1.exception)
        self.assertIn('副模型未返回合法 JSON 对象', msg1)
        self.assertIn('判定=likely_truncated', msg1)
        self.assertIn('brace_depth=2', msg1)
        self.assertIn('in_str=True', msg1)
        self.assertIn('尾部=', msg1)

        # Syntax error (unescaped quote inside complete braces) -> likely_syntax_error
        syntax_raw = '{"operation":"","checks":{"intent":"她说"你好""},"resolution":{}}'
        with self.assertRaises(ValueError) as ctx2:
            worker.normalize_settlement_json(syntax_raw)
        msg2 = str(ctx2.exception)
        self.assertIn('副模型未返回合法 JSON 对象', msg2)
        self.assertIn('判定=likely_syntax_error', msg2)
        self.assertIn('json_err=', msg2)
        self.assertIn('出错附近=', msg2)

        # API meta brief formatting
        brief = worker._format_api_meta_brief({
            'finish_reason': 'stop',
            'max_tokens': 12288,
            'usage': {
                'prompt_tokens': 5000,
                'completion_tokens': 1800,
                'completion_tokens_details': {'reasoning_tokens': 900},
            },
            'content_len': 2345,
            'reasoning_len': 1200,
            'elapsed_ms': 42100,
        })
        self.assertIn('finish=stop', brief)
        self.assertIn('usage(in=5000,out=1800,reason=900)', brief)
        self.assertIn('content_len=2345', brief)

    def test_06_worker_control_accepts_session_pending_rollover(self):
        import json
        import shutil
        import tempfile
        import importlib.util
        import round_runtime as rr
        import story_service as ss

        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / 'ws'
            ws.mkdir()
            for fname in (
                'injection_core.py', 'story_progression.py', 'round_runtime.py',
                'save_store.py', 'interaction_runtime.py', 'story_compiler.py',
                'relationship_query.py', 'scene_cluster.py', 'micro_interaction.py',
                'scale_wager.py', 'voice_director.py', '存档清理器.py', '存档开局随机盲盒.py',
            ):
                if (ROOT / fname).is_file():
                    shutil.copy2(ROOT / fname, ws / fname)
            shutil.copytree(ROOT / 'txt文件', ws / 'txt文件')
            spec = importlib.util.spec_from_file_location('_c_wc', str(ws / '存档清理器.py'))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod._reset_files(ws, keep_backup=False, request_id='init-wc', scenario_id=None)

            svc = ss.StoryService(ws)
            m_obj = {
                'key': json.dumps(['CHAT', 'antigravity', 'gemini-4-neon-high'], separators=(',', ':')),
                'function_type': 'CHAT',
                'provider_id': 'antigravity',
                'provider_name': 'Antigravity',
                'model_id': 'gemini-4-neon-high',
                'pricing_configured': True,
            }
            res = svc.worker_control({
                'runtime': {
                    'phase': 'ready',
                    'running': True,
                    'busy': False,
                    'last_error': '',
                    'plugin_version': '2.3.5',
                    'worker_kind': 'agy',
                    'model': m_obj,
                    'dual_stage': True,
                    'session': {
                        'policy': 'continuous',
                        'chat_id': 'agy:live',
                        'generation': 1,
                        'reset_reason': '',
                        'turn_count': 3,
                        'max_turns': 8,
                        'pending_rollover': True,
                    },
                }
            })
            self.assertEqual(res['active_runner'], 'agy')
            st = svc.status()
            self.assertTrue(st['bridge_connected'])
            self.assertIs(st['bridge']['session']['pending_rollover'], True)
            with self.assertRaises(rr.RoundError):
                svc.worker_control({
                    'runtime': {
                        'phase': 'ready',
                        'running': True,
                        'busy': False,
                        'last_error': '',
                        'plugin_version': '2.3.5',
                        'worker_kind': 'agy',
                        'model': m_obj,
                        'session': {
                            'policy': 'continuous',
                            'chat_id': 'agy:live',
                            'generation': 1,
                            'reset_reason': '',
                            'pending_rollover': 'yes',
                        },
                    }
                })


if __name__ == '__main__':
    unittest.main()

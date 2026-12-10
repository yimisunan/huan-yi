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


if __name__ == '__main__':
    unittest.main()

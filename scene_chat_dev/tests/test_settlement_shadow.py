#!/usr/bin/env python3
"""P2-3 回归：影子模式（v1/v2 并行、账本幂等、窗口截断、报告字段）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = Path(__file__).resolve().parents[1] / 'evals'
for _p in (str(ROOT), str(EVAL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import replay_settlement as rs
import settlement_shadow as sh


def _record_from_case(case):
    """把黄金集卡还原成 interaction 快照的最小外形（只含影子抽取要读的字段）。"""
    p = case['panel']
    row = ('[%s] 好感 %d | 堕落 %d | 欲望 %d | 羞耻 %d | 体力 %d | 高潮 %d%% | 内射 %d次 | 怀孕 %s | 被动 Lv.%d'
           % (case['target'], p.get('好感', 0), p.get('堕落', 0), p.get('欲望', 0),
              p.get('羞耻', 0), p.get('体力', 100), p.get('高潮', 0), p.get('内射', 0),
              bool(p.get('怀孕', False)), p.get('被动', 0)))
    changes = []
    if case.get('recorded_delta') is not None:
        changes.append({'attribute': '好感', 'target': case['target'],
                        'delta': case['recorded_delta']})
    return {
        'sequence': case['seq'],
        'resolution': {'category': case['category'], 'events': case['raw_events']},
        'settlement': {'action_evidence': {'facts': case['facts']}, 'changes': changes},
        'before_world': {
            'panels': [row],
            'npc_mind': {case['target']: {'resentment': case['resentment']}},
            'intimate': {'privacy': case['privacy'], 'scene_active': case['intimate_active']},
        },
        'messages': case['messages'],
    }


class SettlementShadowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = rs.load_cases()

    def test_01_evaluate_record_runs_both_policies(self):
        case = self.cases[0]
        recs = sh.evaluate_record(_record_from_case(case), case['seq'])
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        self.assertEqual(rec['id'], case['id'])
        self.assertEqual(rec['shadow_old']['policy'], 'v1')
        self.assertEqual(rec['shadow_new']['policy'], 'v2')
        v1 = rs.replay_case(case, 'v1')
        v2 = rs.replay_case(case, 'v2')
        self.assertEqual(rec['shadow_old']['delta'], v1['delta'])
        self.assertEqual(rec['shadow_new']['delta'], v2['delta'])
        self.assertEqual(rec['shadow_new']['delta'], case['expect']['delta'])
        self.assertEqual(rec['shadow_new']['consent'], case['expect']['consent'])

    def test_02_ingest_is_idempotent_and_window_trimmed(self):
        with tempfile.TemporaryDirectory(prefix='shadow-') as td:
            tdir = Path(td)
            inter = tdir / 'interaction'
            inter.mkdir()
            picked = []
            seen_seq = set()
            for case in self.cases:
                if case['seq'] in seen_seq:
                    continue
                seen_seq.add(case['seq'])
                picked.append(case)
                if len(picked) == 3:
                    break
            self.assertEqual(len({c['seq'] for c in picked}), 3)
            for case in picked:
                (inter / ('%012d.json' % case['seq'])).write_text(
                    json.dumps(_record_from_case(case), ensure_ascii=False), encoding='utf-8')
            ledger_path = tdir / 'shadow.json'
            added, ledger = sh.ingest(inter, ledger_path, window=2)
            self.assertEqual(added, 3)
            self.assertEqual(len(ledger['rounds']), 2, '窗口 2：只留最近 2 条')
            self.assertEqual(ledger['rounds'][-1]['id'], picked[-1]['id'])
            added2, ledger2 = sh.ingest(inter, ledger_path, window=2)
            self.assertEqual(added2, 0, '同一 id 不重复入账')
            self.assertEqual(len(ledger2['rounds']), 2)

    def test_03_summary_ready_flag_and_fields(self):
        led = {'version': 1, 'window': 3, 'rounds': []}
        for i in range(2):
            led['rounds'].append({'id': 'x%d' % i, 'seq': i, 'target': '苏婉青',
                                  'shadow_old': {'policy': 'v1', 'delta': -6, 'consent': '', 'tags': {}},
                                  'shadow_new': {'policy': 'v2', 'delta': -3, 'consent': '叫停推开', 'tags': {}}})
        s = sh.summarize(led)
        self.assertFalse(s['ready'])
        self.assertEqual(s['rounds'], 2)
        self.assertEqual(s['changed'], 2)
        self.assertEqual(s['old_total_loss'], 12)
        self.assertEqual(s['new_total_loss'], 6)
        self.assertEqual(s['worst_old'], -6)
        self.assertEqual(s['worst_new'], -3)
        led['rounds'].append(led['rounds'][0])
        s2 = sh.summarize(led)
        self.assertTrue(s2['ready'], '满 window 条 → ready')

    def test_04_summary_handles_empty_ledger(self):
        s = sh.summarize(sh._blank())
        self.assertEqual(s['rounds'], 0)
        self.assertFalse(s['ready'])
        self.assertEqual(s['delta_gap_mean'], 0.0)


if __name__ == '__main__':
    unittest.main(verbosity=2)

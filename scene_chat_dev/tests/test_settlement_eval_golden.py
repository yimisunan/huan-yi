#!/usr/bin/env python3
"""P2-1/P2-2/P2-6 回归：黄金集结构、脱敏自包含、v2 回放一致、指标看板字段。"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = Path(__file__).resolve().parents[1] / 'evals'
for _p in (str(ROOT), str(EVAL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import replay_settlement as rs

HEROINES = ('苏婉青', '徐念薇', '沈知韫')


class SettlementGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = rs.GOLDEN_PATH.read_text(encoding='utf-8')
        cls.lines = cls.raw.splitlines()
        cls.cases = rs.load_cases()
        cls._v2 = None

    @classmethod
    def v2_results(cls):
        if cls._v2 is None:
            cls._v2 = [rs.replay_case(c, 'v2') for c in cls.cases]
        return cls._v2

    def test_01_meta_and_case_shape(self):
        meta = json.loads(self.lines[0])
        self.assertEqual(meta.get('kind'), 'meta')
        self.assertEqual(meta.get('dataset'), 'settlement_golden')
        self.assertEqual(meta.get('cases'), len(self.cases))
        self.assertGreaterEqual(len(self.cases), 30)
        ids = [c['id'] for c in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        for c in self.cases:
            for k in ('id', 'seq', 'target', 'category', 'privacy', 'panel', 'resentment',
                      'messages', 'facts', 'raw_events', 'expect'):
                self.assertIn(k, c, c['id'])
            self.assertIn(c['target'], HEROINES, c['id'])
            exp = c['expect']
            for k in ('intensity', 'consent', 'blocked_rank', 'tags', 'delta', 'delta_range'):
                self.assertIn(k, exp, c['id'])
            self.assertLessEqual(exp['delta_range'][0], exp['delta'], c['id'])
            self.assertLessEqual(exp['delta'], exp['delta_range'][1], c['id'])

    def test_02_golden_is_self_contained_deidentified(self):
        for needle in ('.round-runtime', '存档/', '/storage', 'sdcard', 'data.json'):
            self.assertNotIn(needle, self.raw)

    def test_03_v2_replay_matches_golden(self):
        for c, r in zip(self.cases, self.v2_results()):
            exp = c['expect']
            self.assertTrue(rs._tags_equal(r['tags'], exp['tags']), c['id'])
            self.assertEqual(r['delta'], exp['delta'], c['id'])
            self.assertEqual(r['consent'], exp['consent'], c['id'])
            self.assertEqual(r['blocked_rank'], exp['blocked_rank'], c['id'])

    def test_04_summary_metrics_present_and_bounded(self):
        s = rs.summarize(self.cases, self.v2_results(), 'v2')
        for k in ('tag_keep_rate', 'stop_false_positive', 'c_mid_false_positive',
                  'aff_loss_per_round', 'three_round_death_spiral_rate',
                  'recovery_success_rate', 'max_single_turn_loss',
                  'tag_agreement_rate', 'delta_mean_abs_dev'):
            self.assertIn(k, s)
        self.assertEqual(s['tag_agreement_rate'], 1.0)
        self.assertEqual(s['delta_mean_abs_dev'], 0.0)
        self.assertEqual(s['stop_false_positive'], 0.0)
        self.assertGreaterEqual(s['max_single_turn_loss'], -8)

    def test_05_intensity_matches_tags(self):
        for c in self.cases:
            c_tags = [t for t in (c['expect']['tags'].get('shame_events') or [])
                      if t.startswith('C烈度_')]
            self.assertEqual(c['expect']['intensity'], c_tags[0] if c_tags else '', c['id'])

    def test_06_v1_replay_diverges_from_v2_golden(self):
        diff = sum(1 for c in self.cases
                   if rs.replay_case(c, 'v1')['delta'] != c['expect']['delta'])
        self.assertGreaterEqual(diff, 1, '黄金集应能区分 v1 与 v2 的 delta')


if __name__ == '__main__':
    unittest.main(verbosity=2)

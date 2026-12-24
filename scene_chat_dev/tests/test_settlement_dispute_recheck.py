#!/usr/bin/env python3
"""P2-4 回归：争议标签确定性对账、两次一致才用、不一致取轻并标 ambiguous。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import round_runtime as rr
import story_progression as sp

AFF01 = '阻止侵犯_成功'
AFF02 = '强逼胁迫'


def _facts(stop=False, boundary=True):
    rows = [{'kind': 'touch', 'heroine': '苏婉青', 'initiator': '徐志北', 'occurred': True,
             'result': 'confirmed', 'rank': 2, 'evidence': '拇指擦过'}]
    if stop:
        rows.append({'kind': 'stop', 'heroine': '苏婉青', 'initiator': '苏婉青', 'occurred': True,
                     'result': 'stopped', 'boundary': boundary, 'evidence': '快松开'})
    return rows


class SettlementDisputeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = rr._engine(ROOT, ROOT)

    def _grouped(self, tags):
        return {'affection_events': {'苏婉青': list(tags)}, 'shame_events': {}, 'ds_events': {}}

    def test_01_aff01_without_her_stop_is_dispute(self):
        g = self._grouped([AFF01])
        d = sp._settlement_disputes(self.engine, g, _facts(stop=False), {})
        self.assertEqual([x['code'] for x in d], ['stop_no_boundary'])
        # 她有叫停事实（哪怕 boundary=False）→ 不算冲突
        d2 = sp._settlement_disputes(self.engine, g, _facts(stop=True, boundary=False), {})
        self.assertEqual(d2, [])

    def test_02_aff02_vs_permissive_consent_is_dispute(self):
        g = self._grouped([AFF02])
        for label in ('清醒主动', '明确应允', '含混承受'):
            d = sp._settlement_disputes(self.engine, g, _facts(), {'苏婉青': {'state': label}})
            self.assertEqual([x['code'] for x in d], ['coerce_vs_consent'], label)
        for label in ('叫停推开', '口头拒绝', '强逼胁迫', '无意识_断电', ''):
            d = sp._settlement_disputes(self.engine, g, _facts(), {'苏婉青': {'state': label}})
            self.assertEqual(d, [], label)

    def test_03_no_hook_lightens_and_marks_ambiguous(self):
        g = self._grouped([AFF01])
        disputes = sp._settlement_disputes(self.engine, g, _facts(), {})
        notes = []
        n = sp._resolve_settlement_disputes(self.engine, g, disputes, notes)
        self.assertEqual(n, 1)
        self.assertNotIn(AFF01, g['affection_events'].get('苏婉青') or [])
        self.assertTrue(disputes[0].get('ambiguous'))
        self.assertEqual(disputes[0]['verdict'], 'ambiguous')
        self.assertTrue(any('ambiguous' in x['text'] for x in notes))

    def test_04_hook_support_keeps_tag(self):
        g = self._grouped([AFF01])
        disputes = sp._settlement_disputes(self.engine, g, _facts(), {})
        old = sp.SETTLEMENT_DISPUTE_ADJUDICATOR
        sp.SETTLEMENT_DISPUTE_ADJUDICATOR = lambda ds, ctx: {('苏婉青', AFF01): 'support'}
        try:
            notes = []
            n = sp._resolve_settlement_disputes(self.engine, g, disputes, notes)
        finally:
            sp.SETTLEMENT_DISPUTE_ADJUDICATOR = old
        self.assertEqual(n, 0)
        self.assertIn(AFF01, g['affection_events']['苏婉青'], '两次一致 → 采用')
        self.assertEqual(disputes[0]['verdict'], 'support')
        self.assertFalse(notes)

    def test_05_hook_reject_or_error_lightens(self):
        for hook in (lambda ds, ctx: {('苏婉青', AFF01): 'reject'},
                     lambda ds, ctx: (_ for _ in ()).throw(RuntimeError('model down'))):
            g = self._grouped([AFF01])
            disputes = sp._settlement_disputes(self.engine, g, _facts(), {})
            old = sp.SETTLEMENT_DISPUTE_ADJUDICATOR
            sp.SETTLEMENT_DISPUTE_ADJUDICATOR = hook
            try:
                n = sp._resolve_settlement_disputes(self.engine, g, disputes, [])
            finally:
                sp.SETTLEMENT_DISPUTE_ADJUDICATOR = old
            self.assertEqual(n, 1)
            self.assertNotIn(AFF01, g['affection_events'].get('苏婉青') or [])
            self.assertTrue(disputes[0].get('ambiguous'))
            self.assertEqual(g['affection_events'], {}, '空桶要清掉')


if __name__ == '__main__':
    unittest.main(verbosity=2)

"""Recovery-budget scope: base 100 + deterministic points upgrade ladder (cap 500)."""
from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))
from test_interaction import fixture
from test_progression import _ProgressionBase
from story_service import StoryService, register_story_routes
from flask import Flask
import round_runtime as rr
import save_store
import story_progression as sp


class ItemBudgetUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tmp_item_budget-')
        self.root = fixture(self.temp.name, progression=True)
        self.service = StoryService(self.root)
        self.app = Flask('item-budget')
        register_story_routes(self.app, self.root)
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def live(self):
        return self.client.get('/api/story/live').get_json()

    def progression(self):
        return self.live()['world']['progression']

    def post_upgrade(self, request_id):
        snap = self.live()
        body = {'request_id': request_id, 'base_revision': snap['revision'], 'save_epoch': snap['save_epoch']}
        return self.client.post('/api/story/item-budget/upgrade', headers={'X-Story-Client': '1'}, json=body)

    def set_points(self, n):
        st, ly, rc = save_store.load_bundle(self.root)
        st['panels']['系统宿主']['积分'] = n
        save_store.save_bundle(self.root, st, ly, rc)

    def item_budget_level(self):
        st, _, _ = save_store.load_bundle(self.root)
        return st['mechanics']['item_budget_level']

    def test_01_cap_table_and_cost_ladder(self):
        self.assertEqual(sp.ITEM_BUDGET_MAX_LEVEL, 20)
        self.assertEqual(sp.ITEM_BUDGET_MAX_LEVEL, save_store.ITEM_BUDGET_MAX_LEVEL)
        caps = [sp.item_budget_cap(i) for i in range(21)]
        self.assertEqual(caps[:4], [100, 130, 150, 170])
        self.assertEqual(caps[-2:], [490, 500])
        self.assertEqual(sp.item_budget_cap(99), 500)
        self.assertEqual(sp.item_budget_next(0), {'level': 1, 'gain': 30, 'cost': 0, 'free': True})
        costs = [sp.item_budget_next(i)['cost'] for i in range(20)]
        self.assertEqual(costs[:4], [0, 40, 65, 90])
        self.assertEqual(costs[-1], 540)
        self.assertEqual(sum(costs), 5310)
        self.assertIsNone(sp.item_budget_next(20))
        self.assertEqual(save_store.default_mechanics()['item_budget_level'], 0)
        # Milestones at Lv.3 / Lv.6 / Lv.10
        self.assertEqual(sp.item_budget_milestones(0), {'extra_vigor': 0, 'vigor_cap_single': 50, 'refractory_trim': 0, 'overflow_to_vigor': 0})
        self.assertEqual(sp.item_budget_milestones(3), {'extra_vigor': 8, 'vigor_cap_single': 60, 'refractory_trim': 0, 'overflow_to_vigor': 0})
        self.assertEqual(sp.item_budget_milestones(6), {'extra_vigor': 8, 'vigor_cap_single': 60, 'refractory_trim': 1, 'overflow_to_vigor': 0})
        self.assertEqual(sp.item_budget_milestones(10), {'extra_vigor': 15, 'vigor_cap_single': 65, 'refractory_trim': 1, 'overflow_to_vigor': 15})
        # Legacy level > 20 clamps to 20 with full 500 cap (zero regression)
        norm_legacy = save_store.normalize_state({'mechanics': {'item_budget_level': 30}})
        self.assertEqual(norm_legacy['mechanics']['item_budget_level'], 20)
        self.assertEqual(sp.item_budget_cap(norm_legacy['mechanics']['item_budget_level']), 500)

    def test_02_legacy_save_defaults_to_level_zero(self):
        st, ly, rc = save_store.load_bundle(self.root)
        st['mechanics'].pop('item_budget_level', None)
        save_store.save_bundle(self.root, st, ly, rc)
        pg = self.progression()
        self.assertEqual((pg['item_budget_cap'], pg['item_budget_level']), (100, 0))
        self.assertEqual(pg['item_budget_next']['cost'], 0)

    def test_03_free_first_upgrade_then_paid_ladder(self):
        pg = self.progression()
        self.assertEqual((pg['item_budget_cap'], pg['item_budget'], pg['item_budget_level']), (100, 100, 0))
        self.assertEqual(pg['item_budget_next'], {'level': 1, 'gain': 30, 'cost': 0, 'free': True})

        snap = self.live()
        body1 = {'request_id': 'ib-1', 'base_revision': snap['revision'], 'save_epoch': snap['save_epoch']}
        r = self.client.post('/api/story/item-budget/upgrade', headers={'X-Story-Client': '1'}, json=body1)
        self.assertEqual(r.status_code, 200, r.get_json())
        rcpt = r.get_json()['receipt']
        self.assertEqual((rcpt['level_before'], rcpt['level_after'], rcpt['gain'], rcpt['cost_points'], rcpt['free']),
                         (0, 1, 30, 0, True))
        self.assertEqual((rcpt['cap_before'], rcpt['cap_after']), (100, 130))
        pg = r.get_json()['snapshot']['world']['progression']
        self.assertEqual((pg['item_budget_cap'], pg['item_budget'], pg['item_budget_level']), (130, 130, 1))
        self.assertEqual(pg['item_budget_next']['cost'], 40)
        self.assertEqual(self.item_budget_level(), 1)

        # Same request_id replayed verbatim -> no second upgrade, no charge
        again = self.client.post('/api/story/item-budget/upgrade', headers={'X-Story-Client': '1'}, json=body1).get_json()
        self.assertTrue(again['replayed'])
        self.assertEqual(self.item_budget_level(), 1)

        # Insufficient points: 39 < 40 -> rejected, state untouched
        self.set_points(39)
        r = self.post_upgrade('ib-2')
        self.assertEqual(r.status_code, 400, r.get_json())
        self.assertIn('积分不足', r.get_json()['error'])
        self.assertEqual(self.item_budget_level(), 1)

        # Exactly 40 -> level 2 / cap 150 / points 0
        self.set_points(40)
        r = self.post_upgrade('ib-3')
        self.assertEqual(r.status_code, 200, r.get_json())
        rcpt = r.get_json()['receipt']
        self.assertEqual((rcpt['cost_points'], rcpt['points_before'], rcpt['points_after'], rcpt['cap_after']),
                         (40, 40, 0, 150))
        self.assertEqual(self.item_budget_level(), 2)

        # Third upgrade costs 65
        self.set_points(64)
        self.assertEqual(self.post_upgrade('ib-4').status_code, 400)
        self.set_points(65)
        r = self.post_upgrade('ib-5')
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()['receipt']['cost_points'], 65)
        self.assertEqual(self.progression()['item_budget_cap'], 170)

    def test_04_tail_and_cap(self):
        st, ly, rc = save_store.load_bundle(self.root)
        st['mechanics']['item_budget_level'] = 19
        save_store.save_bundle(self.root, st, ly, rc)
        self.set_points(540)
        pg = self.progression()
        self.assertEqual((pg['item_budget_cap'], pg['item_budget_next']['cost']), (490, 540))
        r = self.post_upgrade('ib-tail')
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()['receipt']['cap_after'], 500)
        self.assertEqual(r.get_json()['receipt']['points_after'], 0)

        pg = self.progression()
        self.assertEqual((pg['item_budget_level'], pg['item_budget_cap'], pg['item_budget_next']), (20, 500, None))

        # Capped: rejected, even with points available
        self.set_points(99999)
        r = self.post_upgrade('ib-over')
        self.assertEqual(r.status_code, 400, r.get_json())
        self.assertIn('上限', r.get_json()['error'])
        self.assertEqual(self.item_budget_level(), 20)

    def test_05_upgrade_keeps_used_budget_and_does_not_touch_clock(self):
        data = json.loads((self.root / 'data.json').read_text(encoding='utf-8'))
        if 'story_runtime' not in data:
            data['story_runtime'] = sp.state(self.root, self.service.store._files())
        data['story_runtime']['item_recovered'] = 30
        (self.root / 'data.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        pg = self.progression()
        self.assertEqual((pg['item_budget'], pg['item_budget_cap']), (70, 100))
        clock_before = pg['runtime']['clock']
        r = self.post_upgrade('ib-used')
        self.assertEqual(r.status_code, 200, r.get_json())
        pg = r.get_json()['snapshot']['world']['progression']
        self.assertEqual((pg['item_budget'], pg['item_budget_cap'], pg['item_budget_level']), (100, 130, 1))
        self.assertEqual(pg['runtime']['clock'], clock_before)
        st, _, _ = save_store.load_bundle(self.root)
        self.assertEqual(st['panels']['系统宿主']['体力'], 100)

    def test_06_stale_revision_rejected(self):
        snap = self.live()
        body = {'request_id': 'ib-stale', 'base_revision': snap['revision'], 'save_epoch': snap['save_epoch']}
        # change state after grabbing the snapshot (points edit moves the revision)
        self.set_points(500)
        r = self.client.post('/api/story/item-budget/upgrade', headers={'X-Story-Client': '1'}, json=body)
        self.assertEqual(r.status_code, 409, r.get_json())
        self.assertEqual(self.item_budget_level(), 0)


class ItemBudgetFlowTests(_ProgressionBase):
    def test_10_item_use_follows_dynamic_cap_after_upgrade(self):
        self.begin(); self.edit_energy(10); self.item(quantity=5, effect=10)
        data = json.loads((self.root / 'data.json').read_text(encoding='utf-8'))
        data['story_runtime']['item_recovered'] = 90
        (self.root / 'data.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        r = self.service.create(self.request('CUSTOM', '使用恢复道具 ITEM-001'))
        self.assertEqual(r['task']['status'], 'committed', r)
        self.assertEqual(self.energy(), 20)
        self.play()
        with self.assertRaises(rr.RoundError):
            self.service.create(self.request('CUSTOM', '使用恢复道具 ITEM-001'))

        # Free first upgrade raises cap 100 -> 130; the +30 room is immediately usable
        snap = self.service.interaction_snapshot()
        res = self.service.upgrade_item_budget({'request_id': 'ib-flow-1', 'base_revision': snap['revision'],
                                                'save_epoch': snap['save_epoch']})
        self.assertEqual(res['status'], 'committed', res)
        self.assertEqual(res['snapshot']['world']['progression']['item_budget'], 30)

        r = self.service.create(self.request('CUSTOM', '使用恢复道具 ITEM-001'))
        self.assertEqual(r['task']['status'], 'committed', r)
        self.assertEqual(self.energy(), 30)
        self.play()
        self.assertEqual(sp.state(self.root, self.store._files())['item_recovered'], 110)

        # 130 - 110 = 20 left -> two more uses (120, 130), then the next refuses
        for expected in (40, 50):
            r = self.service.create(self.request('CUSTOM', '使用恢复道具 ITEM-001'))
            self.assertEqual(r['task']['status'], 'committed', r)
            self.assertEqual(self.energy(), expected)
            self.play()
        self.assertEqual(sp.state(self.root, self.store._files())['item_recovered'], 130)
        with self.assertRaises(rr.RoundError):
            self.service.create(self.request('CUSTOM', '使用恢复道具 ITEM-001'))

    def test_11_recovered_above_old_20_stays_valid_and_state_check(self):
        self.begin()
        files = self.store._files()
        data = json.loads(files['data.json'].decode('utf-8'))
        data['story_runtime']['item_recovered'] = 120
        files['data.json'] = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.assertEqual(sp.state(self.root, files)['item_recovered'], 120)
        data['story_runtime']['item_recovered'] = 501
        files['data.json'] = json.dumps(data, ensure_ascii=False).encode('utf-8')
        with self.assertRaises(rr.RecoveryError):
            sp.state(self.root, files)


if __name__ == '__main__':
    unittest.main(verbosity=2)

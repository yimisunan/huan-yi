"""Regression suite for zero-stamina item discard and keepsake discard/seal/unseal management."""
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scene_chat_dev/tests'))

from test_interaction import fixture
import injection_core as ic
import round_runtime as rr
import save_store
import story_compiler as sc
import story_service as ss


def _bind_engine(root: Path):
    prev = (ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE)
    ic.BASE_DIR = str(root)
    ic.DATA_DIR = str(root / '存档')
    ic.MEMORY_FILE = str(root / save_store.RENDERED_MEMORY_PATH)
    ic.ITEM_FILE = str(root / save_store.RENDERED_ITEMS_PATH)
    ic.DATA_JSON_FILE = str(root / 'data.json')
    return prev


def _restore_engine(prev):
    ic.BASE_DIR, ic.DATA_DIR, ic.MEMORY_FILE, ic.ITEM_FILE, ic.DATA_JSON_FILE = prev


class BagAndKeepsakeMgmtTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = fixture(Path(self.tmp.name), progression=True)
        self.prev = _bind_engine(self.root)
        self.app = Flask('bag-ks-test')
        self.service = ss.register_story_routes(self.app, self.root)
        self.client = self.app.test_client()

    def tearDown(self):
        _restore_engine(self.prev)
        self.tmp.cleanup()

    def _headers(self):
        return {'X-Story-Client': '1'}

    def _base_tx(self, req_id):
        snap = self.service.interaction_snapshot()
        return {
            'request_id': req_id,
            'base_revision': snap['revision'],
            'save_epoch': snap['save_epoch'],
        }

    def test_01_item_discard_partial_full_and_host_cap_clamp(self):
        st, ly, rc = save_store.load_bundle(self.root)
        st['items']['active'].insert(0, save_store.normalize_item_dict({
            'id': 'ITEM-088',
            'name': '测试喷雾',
            'type': '临时性（消耗品）',
            'category': 'sensual',
            'usage_mode': 'consumable_target',
            'quantity': 3,
            'status': '仓库中',
            'location': '随身',
            'desc': '测试多份清理。',
            'giftable': False,
        }))
        st['items']['active'].insert(0, save_store.normalize_item_dict({
            'id': 'ITEM-089',
            'name': '测试上限怀表',
            'type': '永久性',
            'category': 'covert',
            'usage_mode': 'reusable_tool',
            'quantity': 1,
            'status': '仓库中',
            'location': '随身',
            'system_effect': 'host_cap:stamina:35:测试上限',
            'desc': '丢弃后需回落体力上限并夹紧当前体力。',
            'giftable': False,
        }))
        st['panels']['系统宿主']['体力'] = 125
        save_store.save_bundle(self.root, st, ly, rc)

        # 1. Partial discard 1 of 3
        payload1 = {**self._base_tx('req-disc-1'), 'item_id': 'ITEM-088', 'quantity': 1}
        r1 = self.client.post(
            '/api/story/item/discard',
            json=payload1,
            headers=self._headers(),
        )
        self.assertEqual(r1.status_code, 200, r1.get_json())
        d1 = r1.get_json()
        self.assertEqual(d1['receipt']['discarded_qty'], 1)
        self.assertEqual(d1['receipt']['remaining_qty'], 2)

        # Idempotent replay with original payload returns same receipt without discarding again
        r1_dup = self.client.post(
            '/api/story/item/discard',
            json=payload1,
            headers=self._headers(),
        )
        self.assertEqual(r1_dup.status_code, 200)
        self.assertTrue(r1_dup.get_json().get('replayed'))

        # 2. Discard host_cap item -> clamps stamina_max 135->100 and stamina 125->100
        r2 = self.client.post(
            '/api/story/item/discard',
            json={**self._base_tx('req-disc-2'), 'item_id': 'ITEM-089'},
            headers=self._headers(),
        )
        self.assertEqual(r2.status_code, 200, r2.get_json())
        d2 = r2.get_json()
        self.assertEqual(d2['receipt']['remaining_qty'], 0)
        self.assertEqual(d2['receipt']['stamina_max_after'], 100)
        self.assertEqual(d2['receipt']['stamina_after'], 100)
        self.assertEqual(d2['snapshot']['world']['progression']['stamina'], 100)
        self.assertEqual(d2['snapshot']['world']['progression']['stamina_max'], 100)

        # Item archived in history as 已丢弃
        st_after, _, _ = save_store.load_bundle(self.root)
        self.assertFalse(any(it.get('id') == 'ITEM-089' for it in st_after['items']['active']))
        hist = next((it for it in st_after['items']['history'] if it.get('id') == 'ITEM-089'), None)
        self.assertIsNotNone(hist)
        self.assertEqual(hist['status'], '已丢弃')

    def test_02_keepsake_seal_unseal_discard_and_compiler_filter(self):
        st, ly, rc = save_store.load_bundle(self.root)
        st['intimate']['keepsakes'] = [
            save_store.normalize_keepsake_dict({
                'id': 'KS-001',
                'owner': '沈知韫',
                'name': '破损超薄黑丝',
                'kind': 'stockings',
                'method': 'stolen',
                'condition': 'fresh_warm',
                'location': '公司',
                'owner_aware': False,
                'desc': '勾裂的黑丝。',
            }),
            save_store.normalize_keepsake_dict({
                'id': 'KS-002',
                'owner': '沈知韫',
                'name': '深色真丝内裤',
                'kind': 'panties',
                'method': 'taken_intimate',
                'condition': 'stained_damp',
                'location': '徐家主宅',
                'owner_aware': True,
                'desc': '主卧留存。',
            }),
        ]
        save_store.save_bundle(self.root, st, ly, rc)

        # 1. Seal KS-002
        r_seal = self.client.post(
            '/api/story/keepsake/manage',
            json={**self._base_tx('req-ks-seal'), 'keepsake_id': 'KS-002', 'action': 'seal'},
            headers=self._headers(),
        )
        self.assertEqual(r_seal.status_code, 200, r_seal.get_json())
        self.assertTrue(r_seal.get_json()['receipt']['sealed'])
        st1, _, _ = save_store.load_bundle(self.root)
        ks2 = next(k for k in st1['intimate']['keepsakes'] if k['id'] == 'KS-002')
        self.assertTrue(ks2['sealed'])

        # Compiler compact settlement strips sealed keepsake
        comp = sc._compact_intimate_for_settlement(st1['intimate'], ['沈知韫'])
        self.assertEqual([k['id'] for k in comp.get('keepsakes', [])], ['KS-001'])

        # 2. Unseal KS-002
        r_unseal = self.client.post(
            '/api/story/keepsake/manage',
            json={**self._base_tx('req-ks-unseal'), 'keepsake_id': 'KS-002', 'action': 'unseal'},
            headers=self._headers(),
        )
        self.assertEqual(r_unseal.status_code, 200, r_unseal.get_json())
        self.assertFalse(r_unseal.get_json()['receipt']['sealed'])

        # 3. Discard KS-001 (破损黑丝毁迹丢弃)
        r_disc = self.client.post(
            '/api/story/keepsake/manage',
            json={**self._base_tx('req-ks-disc'), 'keepsake_id': 'KS-001', 'action': 'discard'},
            headers=self._headers(),
        )
        self.assertEqual(r_disc.status_code, 200, r_disc.get_json())
        st2, _, _ = save_store.load_bundle(self.root)
        self.assertEqual([k['id'] for k in st2['intimate']['keepsakes']], ['KS-002'])


if __name__ == '__main__':
    unittest.main()

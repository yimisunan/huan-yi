"""Regression tests for frontend-backend audit fixes (Batches 1–4 + adversarial hardening)."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flask import Flask
import agy_story_worker as agy_w
import interaction_runtime as ir
import round_runtime as rr
import save_store
import scale_wager
import scene_cluster as scluster
import story_progression as sp
import story_service as ss


def _setup_isolated_workspace(dst: Path):
    for fn in (
        'injection_core.py', 'round_runtime.py', 'save_store.py', 'story_service.py',
        'story_progression.py', 'interaction_runtime.py', 'story_compiler.py',
        'relationship_query.py', 'scene_cluster.py', 'scale_wager.py',
        'voice_director.py', 'micro_interaction.py', '存档清理器.py', '存档开局随机盲盒.py',
        'main_template.html', 'story_client.js', 'voice_client.js',
    ):
        src = ROOT / fn
        if src.is_file():
            shutil.copy2(src, dst / fn)
    shutil.copytree(ROOT / 'txt文件', dst / 'txt文件')
    (dst / '存档').mkdir(parents=True, exist_ok=True)
    st = save_store.default_state()
    ly = save_store.default_layers('测试序幕', prologue_active=True)
    rc = save_store.default_recent()
    save_store.save_bundle(dst, st, ly, rc)


class FrontendAuditFixesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='test_audit_fixes_'))
        _setup_isolated_workspace(self.tmp)
        self.app = Flask(__name__)
        self.svc = ss.register_story_routes(self.app, self.tmp)
        self.client = self.app.test_client()

    def tearDown(self):
        try:
            self.svc.stop()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_scale_wager_semi_open_presence_schema_and_empty_guard(self):
        st = save_store.default_state()
        st['location'] = '徐家主宅'
        st['presence'] = {
            '徐志北': {'location': '徐家主宅'},
            '沈知韫': {'location': '徐家主宅'},
            '苏婉青': {'location': '徐家主宅'},
            '徐念薇': {'location': '校外画室'},
        }
        st['intimate']['privacy'] = 'semi_open'
        st['intimate']['noise_risk'] = 0
        st['vigilance'] = {'目标': {'沈知韫': {'警惕': 0}}}
        trig_two = scale_wager.detect_wager_triggers(
            st,
            action='趁着半掩的门缝靠近沈知韫轻声试探',
            selection={'option_id': 'C'},
            operation=None,
        )
        self.assertIsInstance(trig_two, dict)
        self.assertTrue(trig_two.get('triggered'))
        self.assertIn('vigilance_evade', [r.get('kind') for r in (trig_two.get('reasons') or [])])

        # With only 1 heroine in semi_open and low noise/vigilance, vigilance_evade must NOT trigger
        st['presence']['苏婉青']['location'] = '校外画室'
        trig_one = scale_wager.detect_wager_triggers(
            st,
            action='顺手递上一杯温茶',
            selection={'option_id': 'C'},
            operation=None,
        )
        self.assertNotIn('vigilance_evade', [r.get('kind') for r in (trig_one.get('reasons') or [])])

        # Empty protagonist location must never match empty heroine locations
        st['presence'] = {'徐志北': {'location': ''}, '沈知韫': {'location': ''}, '苏婉青': {'location': ''}}
        self.assertEqual(scale_wager._present_heroines(st), [])

    def test_02_retake_voice_director_cluster_persist_seal_and_conflict(self):
        cur_epoch = self.svc._save_epoch()
        cluster = {
            'version': 1,
            'active': True,
            'cluster_id': 'cl-test-01',
            'save_epoch': cur_epoch,
            'location': '徐家主宅',
            'cast': ['沈知韫'],
            'beats': [{
                'id': 'cbeat-001',
                'request_id': 'req-cbeat-001',
                'input': '靠近她',
                'messages': [
                    {'id': 'cbeat-001:0', 'kind': 'dialogue', 'speaker': '沈知韫', 'text': '站住，把门带上。'},
                ],
                'decision': {'prompt': '接下来？', 'options': [
                    {'id': 'A', 'label': '退一步', 'summary': '退开'},
                    {'id': 'B', 'label': '上前', 'summary': '靠近'},
                    {'id': 'C', 'label': '关门', 'summary': '反手关门'},
                ]},
            }],
        }
        scluster.save_cluster(self.tmp, cluster)
        fake_cfg = {
            'voice_director': {'mode': 'smart', 'provider': 'custom_api', 'api_key': 'sk-test', 'model_id': 'flash-test'},
            'settlement': {'protocol': 'openai', 'api_key': 'sk-test', 'model_id': 'flash-test'},
        }
        with patch.object(agy_w, 'load_config', return_value=fake_cfg), \
             patch.object(agy_w, 'resolve_voice_director_channel', return_value={'ready': True, 'kind': 'custom_api', 'model_id': 'flash-test'}), \
             patch.object(agy_w, 'run_voice_director_pass', return_value={'ok': True, 'accepted': {0: '[cold, firm] 站住，把门带上。'}, 'duration_ms': 15}):
            res = self.svc.retake_voice_director_line({
                'segment_id': 'cbeat-001',
                'message_index': 0,
                'save_epoch': cur_epoch,
                'tier': 'pro',
                'intimate_level': 2,
                'tts_model': 's3-pro',
            })
        self.assertTrue(res.get('ok'))
        reloaded = scluster.load_cluster(self.tmp, save_epoch=cur_epoch)
        msg = reloaded['beats'][0]['messages'][0]
        self.assertEqual(msg.get('voice_script'), '[cold, firm] 站住，把门带上。')
        self.assertTrue(msg.get('voice_director_polished'))
        self.assertEqual((msg.get('voice_scripts') or {}).get('pro'), '[cold, firm] 站住，把门带上。')

        # Bundle & Stage 1 checkpoint must preserve voice_scripts across cluster seal
        bundle = scluster.build_batch_stage2_bundle(reloaded)
        cp_vs = (bundle.get('checkpoint') or {}).get('voice_scripts') or {}
        self.assertEqual(cp_vs.get('tier'), 'pro')
        self.assertEqual(cp_vs.get('tts_model'), 's3-pro')
        self.assertEqual((cp_vs.get('scripts') or [{}])[0].get('voice_script'), '[cold, firm] 站住，把门带上。')
        cp_job = {'request_id': 'seal-vs-01', 'save_epoch': cur_epoch, 'base_revision': 'rev-1', 'cluster_seal': True, 'cluster_beat_count': 1}
        saved_ok = ir.save_stage1_checkpoint(self.svc, 'seal-vs-01', cp_job, {'cluster_seal': True, 'cluster_beat_count': 1}, bundle['checkpoint'])
        self.assertTrue(saved_ok)
        loaded_cp = ir.load_stage1_checkpoint(self.svc, 'seal-vs-01', cp_job)
        self.assertIsInstance(loaded_cp, dict)
        self.assertEqual(((loaded_cp.get('voice_scripts') or {}).get('scripts') or [{}])[0].get('voice_script'), '[cold, firm] 站住，把门带上。')

        # Concurrent cluster seal/clear during retake must raise ConflictError instead of silent ok
        def _clear_mid_flight(*args, **kwargs):
            scluster.clear_cluster(self.tmp)
            return {'ok': True, 'accepted': {0: '[cold] 站住，把门带上。'}, 'duration_ms': 10}

        with patch.object(agy_w, 'load_config', return_value=fake_cfg), \
             patch.object(agy_w, 'resolve_voice_director_channel', return_value={'ready': True, 'kind': 'custom_api', 'model_id': 'flash-test'}), \
             patch.object(agy_w, 'run_voice_director_pass', side_effect=_clear_mid_flight):
            with self.assertRaises(rr.ConflictError):
                self.svc.retake_voice_director_line({
                    'segment_id': 'cbeat-001',
                    'message_index': 0,
                    'save_epoch': cur_epoch,
                    'tier': 'free',
                })

        # Epoch change between lock acquisitions must raise ConflictError without wiping new epoch's cluster
        new_epoch = 'epoch-switched-999'
        new_cluster = dict(cluster, save_epoch=new_epoch)
        scluster.save_cluster(self.tmp, new_cluster)
        epoch_seq = iter([cur_epoch, new_epoch])
        with patch.object(agy_w, 'load_config', return_value=fake_cfg), \
             patch.object(agy_w, 'resolve_voice_director_channel', return_value={'ready': True, 'kind': 'custom_api', 'model_id': 'flash-test'}), \
             patch.object(self.svc, '_save_epoch', side_effect=lambda: next(epoch_seq, new_epoch)):
            with self.assertRaises(rr.ConflictError):
                self.svc.retake_voice_director_line({
                    'segment_id': 'cbeat-001',
                    'message_index': 0,
                    'save_epoch': cur_epoch,
                    'tier': 'free',
                })
        survived = scluster.load_cluster(self.tmp, save_epoch=new_epoch)
        self.assertEqual(len(survived.get('beats') or []), 1, 'Stale retake must not delete new-epoch pending cluster')

    def test_03_redeem_shop_wardrobe_and_dynamic_delete_http_guards(self):
        st, ly, rc = save_store.load_bundle(self.tmp)
        st['panels']['系统宿主']['积分'] = 500
        st.setdefault('shop', {}).setdefault('dynamic_catalog', []).extend([
            {'id': 'DYN-001', 'name': '暗纹丝带', 'price': 20, 'desc': '测试动态货架1'},
            {'id': 'DYN-002', 'name': '银质发簪', 'price': 30, 'desc': '测试动态货架2'},
        ])
        save_store.save_bundle(self.tmp, st, ly, rc)
        live = self.svc.interaction_snapshot()
        cat = self.svc.shop_view()
        wearable = next(
            (it for it in (cat.get('items') or []) if isinstance(it.get('wardrobe'), dict) and it.get('unlocked', True) and int(it.get('effective_price', it.get('price', 999))) <= 500),
            None,
        )
        self.assertIsNotNone(wearable, 'Expected at least one unlocked wearable shop item')
        res = sp.redeem_shop_item(self.svc, {
            'request_id': 'req-wd-shop-01',
            'base_revision': live['revision'],
            'save_epoch': live['save_epoch'],
            'item_id': wearable['id'],
        })
        receipt = res.get('receipt') or {}
        self.assertIsInstance(receipt.get('wardrobe'), dict)
        self.assertEqual(receipt['wardrobe'].get('slot'), wearable['wardrobe'].get('slot'))

        # DELETE /api/story/shop/dynamic/DYN-001 with stripped body (query params only) + idempotent replay
        live2 = self.svc.interaction_snapshot()
        qs = f"?save_epoch={live2['save_epoch']}&base_revision={live2['revision']}&request_id=req-del-dyn-01"
        hdrs = {'X-Story-Client': '1'}
        r1 = self.client.delete('/api/story/shop/dynamic/DYN-001' + qs, headers=hdrs)
        self.assertEqual(r1.status_code, 200, r1.get_data(as_text=True))
        r2 = self.client.delete('/api/story/shop/dynamic/DYN-001' + qs, headers=hdrs)
        self.assertEqual(r2.status_code, 200, r2.get_data(as_text=True))
        self.assertTrue(r2.get_json().get('replayed'))

        # Pending cluster beat must block dynamic delete with 409 cluster_seal_required
        live3 = self.svc.interaction_snapshot()
        scluster.save_cluster(self.tmp, {
            'version': 1, 'active': True, 'save_epoch': live3['save_epoch'], 'location': '徐家主宅',
            'beats': [{'id': 'cbeat-block', 'messages': [{'kind': 'narration', 'text': '未落印'}]}],
        })
        r3 = self.client.delete(
            f"/api/story/shop/dynamic/DYN-002?save_epoch={live3['save_epoch']}&base_revision={live3['revision']}&request_id=req-del-dyn-02",
            headers=hdrs,
        )
        self.assertEqual(r3.status_code, 409)
        self.assertIn('cluster_seal_required', r3.get_data(as_text=True))

    def test_04_undo_summary_reads_refund_and_legacy_recycle_points(self):
        fake_key = 'req-turn-01'
        key_hash = self.svc._undo_key_hash(fake_key)
        fake_ledger = {
            'receipts': {
                fake_key: {'receipt': {'request_id': fake_key, 'kind': 'turn', 'state_version': 5}},
                'req-discard-01': {
                    'receipt': {
                        'request_id': 'req-discard-01',
                        'kind': 'item_discard',
                        'item_name': '银质袖扣',
                        'refund_points': 42,
                        'state_version': 6,
                    }
                },
                'req-discard-02': {
                    'receipt': {
                        'request_id': 'req-discard-02',
                        'kind': 'item_discard',
                        'item_name': '旧式怀表',
                        'recycle_points': 18,
                        'state_version': 7,
                    }
                },
                'req-discard-03': {
                    'receipt': {
                        'request_id': 'req-discard-03',
                        'kind': 'item_discard',
                        'item_name': '空白信封',
                        'refund_points': 0,
                        'state_version': 8,
                    }
                },
            }
        }
        fake_snap = [{'id': 'undo-01', 'key_hash': key_hash, 'round': 3, 'location': '徐家主宅', 'player_input': '测试'}]
        cleaner = self.svc._load_cleaner_module()
        with patch.object(cleaner, 'list_undo_snapshots', return_value=fake_snap), \
             patch.object(self.svc.store, '_ledger', return_value=fake_ledger):
            summary = self.svc.undo_summary()
        self.assertTrue(summary.get('available'))
        ops = summary.get('affected_zero_turn_ops') or []
        self.assertTrue(any('42' in str(x) and '银质袖扣' in str(x) for x in ops), f'Expected refund_points 42 in {ops}')
        self.assertTrue(any('18' in str(x) and '旧式怀表' in str(x) for x in ops), f'Expected legacy recycle_points 18 in {ops}')
        self.assertTrue(any('清理' in str(x) and '空白信封' in str(x) and '+0' not in str(x) for x in ops), f'Expected clean label for 0-refund discard in {ops}')

    def test_05_voice_client_audio_url_store_remove_and_pin_guard(self):
        script = r"""
const fs = require('fs');
const vm = require('vm');
const revoked = [];
let seq = 0;
const ctx = {
  window: {},
  URL: {
    createObjectURL: (b) => `blob:test/${++seq}`,
    revokeObjectURL: (u) => { revoked.push(u); },
  },
  AbortController,
  Headers,
  fetch: async () => { throw new Error('no network'); },
  setTimeout,
  clearTimeout,
  console,
  Date,
  Map,
  Set,
  Math,
  Number,
  String,
  Boolean,
  Array,
  Object,
  JSON,
  Error,
  Promise,
};
ctx.globalThis = ctx;
vm.runInNewContext(fs.readFileSync('voice_client.js', 'utf8'), ctx);
const VoiceClient = ctx.window.VoiceClient;
const store = new VoiceClient.AudioUrlStore(10, 10000);
const u1 = store.add({ size: 120 }, 't1');
const u2 = store.add({ size: 250 }, 't2');
store.pin(u2);
if (store.bytes !== 370) throw new Error('bad initial bytes ' + store.bytes);
if (!store.remove(u1)) throw new Error('expected remove(u1) true');
if (store.has(u1) || store.tags.has(u1) || !store.has(u2)) throw new Error('bad membership/tags after remove(u1)');
if (store.bytes !== 250) throw new Error('bad bytes after remove(u1) ' + store.bytes);
if (store.remove(u1)) throw new Error('expected second remove(u1) false');
// Pinned URL must be protected unless force: true
if (store.remove(u2)) throw new Error('expected remove(u2) without force to return false');
if (!store.has(u2) || store.pinned !== u2 || store.bytes !== 250) throw new Error('pinned URL should remain alive');
if (!store.remove(u2, { force: true })) throw new Error('expected remove(u2, { force: true }) true');
if (store.pinned !== null || store.bytes !== 0 || store.tags.has(u2)) throw new Error('pinned/bytes/tags not cleared');
if (revoked.length !== 2 || revoked[0] !== u1 || revoked[1] !== u2) throw new Error('bad revoked ' + JSON.stringify(revoked));
console.log('OK');
"""
        proc = subprocess.run(['node', '-e', script], cwd=str(ROOT), capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f'Node AudioUrlStore.remove check failed:\n{proc.stderr}')
        self.assertIn('OK', proc.stdout)

    def test_06_static_contracts_for_audit_fixes(self):
        cfg_ex = json.loads((ROOT / 'agy_worker_config.example.json').read_text(encoding='utf-8'))
        self.assertIn(cfg_ex['settlement']['thinking_mode'], ('auto', 'off', 'on'))

        html = (ROOT / 'main_template.html').read_text(encoding='utf-8')
        for marker in (
            'rel="icon"',
            'id="agyClearSettleKeyBtn"',
            'id="agyClearMbKeyBtn"',
            'id="agyClearVdKeyBtn"',
            'id="agyVdToggleKeyVis"',
            'id="curtainReviewAcceptPlainBtn"',
            'id="giveQuantity"',
            'inputmode="numeric"',
            'id="giveWearAfter"',
        ):
            self.assertIn(marker, html, f'Missing HTML marker: {marker}')
        self.assertIn('id="phoneOpenModelCfgBtn" class="phone-link-pill" type="button" aria-label="模型通道状态与设置" hidden>', html)

        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        for required in (
            'clearFreeAudioCache', 'isFreeAudioCacheKey', 'task_interrupt',
            'phone-offline-banner', 'stat-guide-more', 'phoneOpSeq', 'confirmedStakes',
            'wardrobePendingCtx', 'is-quota-warn',
        ):
            self.assertIn(required, js, f'Missing JS marker: {required}')
        for forbidden in ('SHAME_15', 'SHAME_08', 'DEPRAVITY_02', 'linked_zone 增敏', 'linked_zone:', 'AI 融合炼成', 'AI 融合炼制', '（落点 '):
            self.assertNotIn(forbidden, js, f'Leaked internal token still present in story_client.js: {forbidden}')

        vm_html = (ROOT / 'voice_manager.html').read_text(encoding='utf-8')
        self.assertIn('applyStudioRoutingPatch', vm_html)
        self.assertIn('变更全局语音路由将同步已保存配置并丢弃未保存草稿', vm_html)


if __name__ == '__main__':
    unittest.main()

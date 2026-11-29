"""End-to-end tests for Scheme 2: O(1) Turn Undo Stack, Pre-Turn Stamina Restore, and Bridge Cleanup Controls."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from flask import Flask
import save_store
import story_service as ss
import story_progression as sp
import interaction_runtime as ir


def _load_cleaner():
    spec = importlib.util.spec_from_file_location('archive_cleaner_mod', ROOT / '存档清理器.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _copy_minimal_workspace(dst: Path):
    """Copy minimal project files needed by StoryService + 存档清理器.py into an isolated temp workspace."""
    for fn in (
        'injection_core.py', 'round_runtime.py', 'save_store.py', 'story_service.py',
        'story_progression.py', 'interaction_runtime.py', 'story_compiler.py',
        'story_reading.py', 'relationship_query.py', '存档清理器.py', '存档开局随机盲盒.py',
        'main_template.html', 'story_client.js',
    ):
        src = ROOT / fn
        if src.is_file():
            shutil.copy2(src, dst / fn)
    shutil.copytree(ROOT / 'txt文件', dst / 'txt文件')
    # Create clean initial save bundle
    cleaner = _load_cleaner()
    (dst / '存档').mkdir(parents=True, exist_ok=True)
    st = save_store.default_state()
    ly = save_store.default_layers('测试序幕', prologue_active=True)
    rc = save_store.default_recent()
    save_store.save_bundle(dst, st, ly, rc)
    return cleaner


class UndoAndCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='test_undo_'))
        self.cleaner = _load_cleaner()
        _copy_minimal_workspace(self.tmp)
        self.app = Flask(__name__)
        self.svc = ss.register_story_routes(self.app, self.tmp)
        self.client = self.app.test_client()
        self.headers = {'Origin': 'http://127.0.0.1:5000', 'Host': '127.0.0.1:5000', 'X-Story-Client': '1'}
        self.sample_model = {
            'key': json.dumps(['CHAT', 'p1', 'm1'], separators=(',', ':')),
            'function_type': 'CHAT',
            'provider_id': 'p1',
            'provider_name': 'P1',
            'model_id': 'm1',
            'pricing_configured': False,
        }

    def tearDown(self):
        try:
            self.svc.stop()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_fake_segment(self, seq: int, seg_id: str, text: str):
        inter_dir = self.tmp / '.round-runtime' / 'interaction'
        inter_dir.mkdir(parents=True, exist_ok=True)
        seg = {
            'id': seg_id,
            'sequence': seq,
            'round': seq,
            'messages': [{'id': f'{seg_id}:0', 'kind': 'narration', 'speaker': '', 'text': text}],
            'decision': {'prompt': '下一步？', 'choices': [{'id': 'A', 'label': '继续', 'hint': '继续前进'}]},
            'handoff': '',
        }
        (inter_dir / f'{seq:012d}.json').write_text(json.dumps(seg, ensure_ascii=False), encoding='utf-8')
        (inter_dir / 'playback.json').write_text(
            json.dumps({'segment_id': seg_id, 'revealed': 1, 'total': 1, 'completed': True}, ensure_ascii=False),
            encoding='utf-8',
        )

    def _simulate_committed_turn(self, key: str, *, player_input: str, stamina_cost: int, new_seq: int, new_text: str):
        """Simulate exact ordering: stage pre-turn undo BEFORE stamina deduction -> deduct stamina -> write segment -> promote undo."""
        st_before, ly_before, rc_before = save_store.load_bundle(self.tmp)
        cur_round = int((st_before.get('runtime') or {}).get('memory_round', 0) or 0)
        self.svc._stage_pending_undo(
            key,
            player_input=player_input,
            selection={'id': 'CUSTOM', 'label': player_input},
            current_round=cur_round,
        )
        # Deduct stamina + bump memory round + add memory anchor + write new segment
        st_before['panels']['系统宿主']['体力'] = max(0, int(st_before['panels']['系统宿主']['体力']) - stamina_cost)
        st_before['panels']['系统宿主']['积分'] = int(st_before['panels']['系统宿主'].get('积分', 0)) + 10
        st_before['runtime']['memory_round'] = cur_round + 1
        ly_before['anchors'].append({'id': f'a-{new_seq}', 'text': f'第{new_seq}幕事件', 'scope': 'global'})
        save_store.save_bundle(self.tmp, st_before, ly_before, rc_before)
        self._write_fake_segment(new_seq, f'seg-{new_seq}', new_text)
        self.svc._promote_pending_undo(key)

    def test_01_undo_restores_stamina_state_segments_epoch_and_keeps_bridge(self):
        # Seed initial segment 1 and online bridge monitor
        self._write_fake_segment(1, 'seg-1', '开场第一幕')
        st0, _, _ = save_store.load_bundle(self.tmp)
        self.assertEqual(st0['panels']['系统宿主']['体力'], 100)

        # Report bridge online via worker_control
        self.svc.worker_control({
            'runtime': {
                'phase': 'ready', 'running': True, 'busy': False,
                'last_error': '', 'plugin_version': '2.3.4',
                'model': self.sample_model,
                'auto_delete_old_chats': True,
            }
        })

        # Simulate Turn 2 (costs 15 stamina, adds segment 2)
        self._simulate_committed_turn('req-turn-2', player_input='拉住沈知韫的手腕', stamina_cost=15, new_seq=2, new_text='偏差过大的第二幕')
        st_after, _, _ = save_store.load_bundle(self.tmp)
        self.assertEqual(st_after['panels']['系统宿主']['体力'], 85)
        self.assertTrue((self.tmp / '.round-runtime/interaction/000000000002.json').is_file())

        # GET /api/story/live exposes undo.available == True
        live_before = self.client.get('/api/story/live', headers=self.headers).get_json()
        self.assertTrue(live_before['undo']['available'])
        self.assertEqual(live_before['undo']['count'], 1)
        self.assertEqual(live_before['undo']['latest']['player_input'], '拉住沈知韫的手腕')
        epoch_before = live_before['save_epoch']

        # Execute POST /api/story/undo
        resp = self.client.post('/api/story/undo', headers=self.headers, json={
            'save_epoch': epoch_before,
            'confirm': 'undo_last_turn',
            'request_id': 'undo-req-1',
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data['status'], 'undone')
        self.assertEqual(data['restored_input'], '拉住沈知韫的手腕')
        self.assertNotEqual(data['save_epoch'], epoch_before, 'save_epoch must rotate so Operit 2 opens a clean window')
        self.assertFalse(data['undo']['available'])

        # Verify exact pre-turn stamina, points, memory, and trimmed segment 2
        st_restored, ly_restored, _ = save_store.load_bundle(self.tmp)
        self.assertEqual(st_restored['panels']['系统宿主']['体力'], 100, 'pre-turn stamina must be restored bit-for-bit')
        self.assertEqual(st_restored['panels']['系统宿主']['积分'], 0)
        self.assertFalse(any(a.get('id') == 'a-2' for a in ly_restored.get('anchors', [])))
        self.assertTrue((self.tmp / '.round-runtime/interaction/000000000001.json').is_file(), 'segment 1 must remain')
        self.assertFalse((self.tmp / '.round-runtime/interaction/000000000002.json').exists(), 'segment 2 must be trimmed')

        # Verify bridge telemetry stayed intact (no offline blink)
        live_after = self.client.get('/api/story/live', headers=self.headers).get_json()
        self.assertTrue(live_after['bridge_connected'], 'bridge must stay connected across undo')

        # Idempotent replay with same request_id returns 200 replayed=True
        replay = self.client.post('/api/story/undo', headers=self.headers, json={
            'save_epoch': epoch_before,
            'confirm': 'undo_last_turn',
            'request_id': 'undo-req-1',
        })
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.get_json()['replayed'])

    def test_02_multi_step_undo_and_discard_pending_and_clear_on_new_game(self):
        self._write_fake_segment(1, 'seg-1', '开场')
        self._simulate_committed_turn('k1', player_input='第一步', stamina_cost=15, new_seq=2, new_text='第二幕')
        self._simulate_committed_turn('k2', player_input='第二步', stamina_cost=15, new_seq=3, new_text='第三幕')
        self._simulate_committed_turn('k3', player_input='第三步', stamina_cost=15, new_seq=4, new_text='第四幕')

        # Cancelled/discarded pending turn must NOT enter undo stack
        self.svc._stage_pending_undo('k-cancel', player_input='取消的输入', current_round=3)
        self.svc._discard_pending_undo('k-cancel')

        self.assertEqual(self.svc.undo_summary()['count'], 3)
        st_cur, _, _ = save_store.load_bundle(self.tmp)
        self.assertEqual(st_cur['panels']['系统宿主']['体力'], 55)

        # Undo 3 times in sequence -> back to stamina 100
        for expected_input, expected_stam in [('第三步', 70), ('第二步', 85), ('第一步', 100)]:
            epoch = self.svc._save_epoch()
            res = self.svc.undo_last_turn({'save_epoch': epoch, 'confirm': 'undo_last_turn'})
            self.assertEqual(res['restored_input'], expected_input)
            st_now, _, _ = save_store.load_bundle(self.tmp)
            self.assertEqual(st_now['panels']['系统宿主']['体力'], expected_stam)

        # 4th undo fails cleanly with 400
        resp = self.client.post('/api/story/undo', headers=self.headers, json={
            'save_epoch': self.svc._save_epoch(),
            'confirm': 'undo_last_turn',
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn('没有可撤回', resp.get_json()['error'])

        # Stage & commit one more turn, then verify new_game clears undo stack
        self._simulate_committed_turn('k4', player_input='新的一步', stamina_cost=15, new_seq=2, new_text='第二幕B')
        self.assertTrue(self.svc.undo_summary()['available'])
        self.svc.new_game({
            'request_id': 'ng-clear-undo',
            'save_epoch': self.svc._save_epoch(),
            'confirm': 'new_game',
        })
        self.assertFalse(self.svc.undo_summary()['available'])

    def test_03_bridge_control_auto_delete_and_cleanup_actions(self):
        # Enable/disable auto_delete_old_chats
        res1 = self.client.post('/api/story/bridge/control', headers=self.headers, json={
            'action': 'auto_delete_old_chats',
            'auto_delete_old_chats': False,
        })
        self.assertEqual(res1.status_code, 200)
        cmd1 = res1.get_json()['bridge']['control']
        self.assertEqual(cmd1['action'], 'auto_delete_old_chats')
        self.assertFalse(cmd1['auto_delete_old_chats'])

        # Invalid type rejected
        bad = self.client.post('/api/story/bridge/control', headers=self.headers, json={
            'action': 'auto_delete_old_chats',
            'auto_delete_old_chats': 'yes',
        })
        self.assertEqual(bad.status_code, 400)

        # cleanup_old_chats action
        res2 = self.client.post('/api/story/bridge/control', headers=self.headers, json={
            'action': 'cleanup_old_chats',
        })
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.get_json()['bridge']['control']['action'], 'cleanup_old_chats')

        # Worker reports back auto_delete_old_chats + last_cleanup
        self.svc.worker_control({
            'runtime': {
                'phase': 'ready', 'running': True, 'busy': False,
                'last_error': '', 'plugin_version': '2.3.4',
                'model': self.sample_model,
                'auto_delete_old_chats': True,
                'last_cleanup': {'deleted': 82, 'skipped_busy': 0, 'matched': 82, 'at': 1700000000000, 'error': ''},
            }
        })
        live = self.client.get('/api/story/live', headers=self.headers).get_json()
        self.assertTrue(live['bridge']['auto_delete_old_chats'])
        self.assertEqual(live['bridge']['last_cleanup']['deleted'], 82)

    def test_04_frontend_markers_present(self):
        html = (ROOT / 'main_template.html').read_text(encoding='utf-8')
        js = (ROOT / 'story_client.js').read_text(encoding='utf-8')
        for marker in ('id="undoTurnBtn"', 'id="undoConfirmDialog"', 'id="confirmUndoTurnBtn"',
                       'id="storyAutoDeleteOldChats"', 'id="storyCleanupOldChats"'):
            self.assertIn(marker, html, f'Missing {marker} in main_template.html')
        for marker in ("api('undo'", "action: 'auto_delete_old_chats'", "action: 'cleanup_old_chats'", 'openUndoConfirmDialog'):
            self.assertIn(marker, js, f'Missing {marker} in story_client.js')


if __name__ == '__main__':
    unittest.main(verbosity=2)

import json
import shutil
import unittest
from pathlib import Path

import interaction_runtime as ir
import story_service as ss
from scene_chat_dev.tests._workspace_helpers import make_isolated_workspace


def _agy_runtime(phase='ready', running=True, last_error='', model_id='gemini-4-neon-high'):
    return {
        'phase': phase,
        'running': running,
        'busy': False,
        'last_error': last_error,
        'plugin_version': '2.3.7-agy',
        'worker_kind': 'agy',
        'model': {
            'key': json.dumps(['CHAT', 'antigravity', model_id], separators=(',', ':')),
            'function_type': 'CHAT',
            'provider_id': 'antigravity',
            'provider_name': 'Antigravity CLI',
            'model_id': model_id,
            'pricing_configured': True,
        },
    }


def _operit_runtime(phase='ready', running=True, last_error='', model_id='gemini-2.5-pro'):
    return {
        'phase': phase,
        'running': running,
        'busy': False,
        'last_error': last_error,
        'plugin_version': '2.3.7',
        'model': {
            'key': json.dumps(['CHAT', 'custom_openai', model_id], separators=(',', ':')),
            'function_type': 'CHAT',
            'provider_id': 'custom_openai',
            'provider_name': 'Operit API',
            'model_id': model_id,
            'pricing_configured': True,
        },
    }


class RunnerRoutingTests(unittest.TestCase):
    def setUp(self):
        self.ws = make_isolated_workspace()
        self.svc = ss.StoryService(self.ws)
        self.svc.start()

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)

    def _enqueue_dummy_job(self):
        with self.svc.store._locked():
            st = self.svc._read()
            rev = ss.rr._revision(self.svc.store._files())
            req_id = 'req-runner-test-001'
            ctx_path = self.svc._blob(req_id, '.context.json')
            ss.rr._atomic(ctx_path, ss.rr._json({
                'protocol': ss.STORY_PROTOCOL,
                'reading_policy': {'version': ir.READING_VERSION},
                'entry_mode': ir.MODE,
                'interaction_protocol': 3 if ss.sp.enabled(self.ws) else 2,
                'turns': 1,
                'interaction_scope': 'live',
            }))
            st['jobs'][req_id] = {
                'request_id': req_id,
                'status': 'queued',
                'entry_mode': ir.MODE,
                'base_revision': rev,
                'working_revision': rev,
                'save_epoch': self.svc._save_epoch(),
                'current_round': 1,
                'attempt': 0,
                'created_at': 1000.0,
            }
            st['latest'] = req_id
            self.svc._write(st)
            return req_id

    def test_dual_runners_isolated_no_fighting_and_explicit_switch(self):
        agy_rt = _agy_runtime()
        op_rt = _operit_runtime()

        # Both runners report simultaneously; neither overwrites the other's bucket.
        self.svc.worker_control({'runtime': agy_rt})
        self.svc.worker_control({'runtime': op_rt})
        st = self.svc.status()
        self.assertEqual(st['bridge']['worker_runner'], 'auto')
        self.assertEqual(st['bridge']['active_runner'], 'agy')
        self.assertEqual(st['bridge_model']['model_id'], 'gemini-4-neon-high')
        self.assertTrue(st['bridge']['runners']['agy']['online'])
        self.assertTrue(st['bridge']['runners']['operit']['online'])
        self.assertEqual(st['bridge']['runners']['operit']['model_id'], 'gemini-2.5-pro')

        # Enqueue a task: in auto mode (agy healthy), Operit MUST NOT steal the task or overwrite bridge_model.
        req_id = self._enqueue_dummy_job()
        op_claim = self.svc.claim({'model': op_rt['model']})
        self.assertIsNone(op_claim['task'])
        self.assertEqual(self.svc.status()['bridge_model']['model_id'], 'gemini-4-neon-high')

        # Worker wait for muted runner 'operit' reports has_task=False (no busy spin).
        has_task_op, _, has_aux_op = self.svc._pending_flags(runner='operit')
        self.assertFalse(has_task_op)
        self.assertFalse(has_aux_op)
        has_task_agy, _, _ = self.svc._pending_flags(runner='agy')
        self.assertTrue(has_task_agy)

        # User explicitly switches to Operit 2 (e.g., Antigravity quota exhausted).
        res = self.svc.update_preferences({'worker_runner': 'operit'})
        self.assertEqual(res['preferences']['worker_runner'], 'operit')
        self.assertEqual(res['bridge']['active_runner'], 'operit')
        self.assertEqual(res['bridge_model']['model_id'], 'gemini-2.5-pro')

        # Now Antigravity is muted and Operit claims the queued task cleanly.
        self.assertIsNone(self.svc.claim({'model': agy_rt['model']})['task'])
        has_task_agy2, _, _ = self.svc._pending_flags(runner='agy')
        self.assertFalse(has_task_agy2)
        op_claimed = self.svc.claim({'model': op_rt['model']})
        self.assertIsNotNone(op_claimed['task'])
        self.assertEqual(op_claimed['task']['request_id'], req_id)

    def test_auto_mode_fallback_on_agy_error_and_control_isolation(self):
        agy_rt = _agy_runtime(phase='error', running=True, last_error='Antigravity 额度已耗尽')
        op_rt = _operit_runtime()
        self.svc.worker_control({'runtime': agy_rt})
        self.svc.worker_control({'runtime': op_rt})

        # In auto mode, unhealthy agy automatically falls back to healthy operit.
        st = self.svc.status()
        self.assertEqual(st['bridge']['active_runner'], 'operit')
        self.assertEqual(st['bridge_model']['model_id'], 'gemini-2.5-pro')

        # Control isolation (while idle): refresh_quota targets ONLY agy; Operit must NOT receive it.
        self.svc.bridge_control({'action': 'refresh_quota'})
        op_ctrl = self.svc.worker_control({'runtime': op_rt})
        self.assertIsNone(op_ctrl['command'])
        agy_ctrl = self.svc.worker_control({'runtime': agy_rt})
        self.assertIsNotNone(agy_ctrl['command'])
        self.assertEqual(agy_ctrl['command']['action'], 'refresh_quota')

        # cleanup_old_chats targets ONLY operit; agy must NOT receive it.
        self.svc.worker_control({'runtime': agy_rt, 'ack_id': agy_ctrl['command']['id']})
        self.svc.bridge_control({'action': 'cleanup_old_chats'})
        self.assertIsNone(self.svc.worker_control({'runtime': agy_rt})['command'])
        op_ctrl2 = self.svc.worker_control({'runtime': op_rt})
        self.assertIsNotNone(op_ctrl2['command'])
        self.assertEqual(op_ctrl2['command']['action'], 'cleanup_old_chats')

        # Auto-fallback task claim: agy is unhealthy so operit claims cleanly.
        req_id = self._enqueue_dummy_job()
        self.assertIsNone(self.svc.claim({'model': agy_rt['model']})['task'])
        op_claimed = self.svc.claim({'model': op_rt['model']})
        self.assertIsNotNone(op_claimed['task'])
        self.assertEqual(op_claimed['task']['request_id'], req_id)


if __name__ == '__main__':
    unittest.main()

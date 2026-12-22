"""Unit tests for Antigravity official quota fetching, worker cooldown refresh, and service sanitization."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

import agy_story_worker as agy_w
import round_runtime as rr
import story_service as ss


SAMPLE_TWO_GROUP_JSON = {
    'conversation_id': '',
    'status': 'SUCCESS',
    'response': 'Gemini Models\tWeekly Limit Remaining\t4%\t2026-12-12T22:18:12Z',
    'command': {
        'name': 'usage',
        'data': {
            'description': 'Within each group, models share a weekly limit and a 5-hour limit.',
            'groups': [
                {
                    'name': 'Gemini Models',
                    'description': 'Models within this group: Gemini 4 Neon, Gemini 4 Carbon',
                    'buckets': [
                        {
                            'id': 'gemini-weekly',
                            'name': 'Weekly Limit Remaining',
                            'window': 'weekly',
                            'remaining_fraction': 0.0447,
                            'reset_time': '2026-12-12T22:18:12Z',
                            'description': 'Weekly usage remaining.',
                        },
                        {
                            'id': 'gemini-5h',
                            'name': 'Five Hour Limit Remaining',
                            'window': '5h',
                            'remaining_fraction': 0.6126,
                            'reset_time': '2026-12-09T18:42:26Z',
                            'description': '5h usage remaining.',
                        },
                    ],
                },
                {
                    'name': 'Claude and GPT models',
                    'description': 'Models within this group: Claude Opus 5.5, Claude Sonnet 5.5',
                    'buckets': [
                        {
                            'id': '3p-weekly',
                            'name': 'Weekly Limit Remaining',
                            'window': 'weekly',
                            'remaining_fraction': 0.85,
                            'reset_time': '2026-12-11T05:36:47Z',
                            'description': 'Weekly usage remaining.',
                        },
                        {
                            'id': '3p-5h',
                            'name': 'Five Hour Limit Remaining',
                            'window': '5h',
                            'disabled': True,
                            'remaining_fraction': 1.0,
                            'description': '5h disabled when weekly exhausted.',
                        },
                    ],
                },
            ],
        },
    },
}


class TestFetchAgyUsage(unittest.TestCase):
    def test_parses_with_google_init_noise_and_two_groups(self):
        noisy_stdout = (
            '\x1b[33mERROR: logging before google.Init: I1209 15:38:07.994527 1 server_zerog.go:66] '
            'Initialized Android local timezone to Asia/Shanghai\x1b[0m\n'
            + json.dumps(SAMPLE_TWO_GROUP_JSON)
            + '\n'
        )
        fake_res = subprocess.CompletedProcess(
            args=['agy', 'usage', '--json'],
            returncode=0,
            stdout=noisy_stdout,
            stderr='',
        )
        with mock.patch.object(agy_w.subprocess, 'run', return_value=fake_res) as m_run:
            snap = agy_w.fetch_agy_usage('agy', timeout=15.0)
        m_run.assert_called_once()
        self.assertEqual(m_run.call_args.args[0], ['agy', 'usage', '--json'])
        self.assertTrue(snap['available'])
        self.assertFalse(snap['refreshing'])
        self.assertEqual(snap['error'], '')
        self.assertGreater(snap['fetched_at'], 0)
        self.assertEqual(len(snap['groups']), 2)
        self.assertEqual(snap['groups'][0]['name'], 'Gemini Models')
        b0 = snap['groups'][0]['buckets'][0]
        self.assertEqual(b0['id'], 'gemini-weekly')
        self.assertEqual(b0['window'], 'weekly')
        self.assertAlmostEqual(b0['remaining_fraction'], 0.0447, places=4)
        self.assertEqual(b0['reset_time'], '2026-12-12T22:18:12Z')
        self.assertFalse(b0['disabled'])
        b_dis = snap['groups'][1]['buckets'][1]
        self.assertTrue(b_dis['disabled'])
        self.assertEqual(b_dis['reset_time'], '')

    def test_degrades_gracefully_on_timeout(self):
        with mock.patch.object(
            agy_w.subprocess,
            'run',
            side_effect=subprocess.TimeoutExpired(cmd=['agy', 'usage', '--json'], timeout=20),
        ):
            snap = agy_w.fetch_agy_usage('agy', timeout=20.0)
        self.assertFalse(snap['available'])
        self.assertFalse(snap['refreshing'])
        self.assertEqual(snap['groups'], [])
        self.assertIn('超时', snap['error'])

    def test_degrades_gracefully_on_api_key_or_empty_groups(self):
        fake_res = subprocess.CompletedProcess(
            args=['agy', 'usage', '--json'],
            returncode=0,
            stdout=json.dumps({
                'status': 'SUCCESS',
                'command': {'name': 'usage', 'data': {'groups': []}},
            }),
            stderr='',
        )
        with mock.patch.object(agy_w.subprocess, 'run', return_value=fake_res):
            snap = agy_w.fetch_agy_usage('agy')
        self.assertFalse(snap['available'])
        self.assertEqual(snap['groups'], [])
        self.assertTrue(bool(snap['error']))

    def test_degrades_gracefully_on_invalid_output(self):
        fake_res = subprocess.CompletedProcess(
            args=['agy', 'usage', '--json'],
            returncode=1,
            stdout='ERROR: logging before google.Init: not authenticated',
            stderr='please login',
        )
        with mock.patch.object(agy_w.subprocess, 'run', return_value=fake_res):
            snap = agy_w.fetch_agy_usage('agy')
        self.assertFalse(snap['available'])
        self.assertIn('exit=1', snap['error'])


class TestWorkerQuotaRefresh(unittest.TestCase):
    def _make_worker(self, tmp: Path) -> agy_w.AgyStoryWorker:
        cfg_path = tmp / 'agy_worker_config.json'
        cfg_path.write_text(json.dumps(agy_w.default_config()), encoding='utf-8')
        with mock.patch.object(agy_w, 'resolve_agy_bin', return_value='/usr/bin/agy'), \
             mock.patch.object(agy_w, 'fetch_agy_models', return_value=[
                 {'provider_id': 'antigravity', 'provider_name': 'Antigravity CLI', 'model_id': 'gemini-4-neon-high'},
             ]):
            return agy_w.AgyStoryWorker(cfg_path)

    def test_async_refresh_cooldown_and_control_command(self):
        with tempfile.TemporaryDirectory() as td:
            worker = self._make_worker(Path(td))
            done = threading.Event()
            reported = []

            def fake_fetch(_bin):
                return {
                    'available': True,
                    'fetched_at': 1765265000.0,
                    'refreshing': False,
                    'error': '',
                    'groups': [{
                        'name': 'Gemini Models',
                        'description': 'Gemini',
                        'buckets': [{
                            'id': 'gemini-weekly',
                            'name': 'Weekly Limit Remaining',
                            'window': 'weekly',
                            'remaining_fraction': 0.25,
                            'reset_time': '2026-12-12T22:18:12Z',
                            'description': '',
                            'disabled': False,
                        }],
                    }],
                }

            def fake_report_control(ack_id=None, ack_error='', *, allow_commands=True):
                reported.append((allow_commands, worker._build_runtime_report()['quota']))
                done.set()

            with mock.patch.object(agy_w, 'fetch_agy_usage', side_effect=fake_fetch) as m_fetch, \
                 mock.patch.object(worker, 'report_control', side_effect=fake_report_control):
                ok, _ = worker.trigger_quota_refresh(force=False, reason='startup')
                self.assertTrue(ok)
                self.assertTrue(done.wait(timeout=3.0))
                self.assertEqual(m_fetch.call_count, 1)
                self.assertEqual(len(reported), 1)
                self.assertFalse(reported[0][0])  # background thread passes allow_commands=False
                self.assertTrue(reported[0][1]['available'])
                self.assertFalse(reported[0][1]['refreshing'])

                # Immediate auto refresh blocked by 120s cooldown
                ok2, msg2 = worker.trigger_quota_refresh(force=False, reason='auto')
                self.assertFalse(ok2)
                self.assertIn('冷却中', msg2)

                # Immediate manual refresh blocked by 30s cooldown, and command returns no error
                cid, cerr = worker._apply_control_command({'id': 'a' * 32, 'action': 'refresh_quota'})
                self.assertEqual(cid, 'a' * 32)
                self.assertEqual(cerr, '')
                self.assertEqual(m_fetch.call_count, 1)

                # Simulate 31s elapsed -> manual refresh succeeds
                done.clear()
                worker._quota_last_attempt_at -= 31.0
                cid2, cerr2 = worker._apply_control_command({'id': 'b' * 32, 'action': 'refresh_quota'})
                self.assertEqual(cid2, 'b' * 32)
                self.assertEqual(cerr2, '')
                self.assertTrue(done.wait(timeout=3.0))
                self.assertEqual(m_fetch.call_count, 2)


class TestStoryServiceQuota(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / 'injection_core.py').write_text('# test root marker\n', encoding='utf-8')
        (self.root / 'data.json').write_text(json.dumps({
            'round': 0,
            'sceneTitle': '徐家主宅',
            'storyNodes': [],
            'presence': {},
            'state_version': 0,
        }), encoding='utf-8')
        self.svc = ss.StoryService(self.root)

    def tearDown(self):
        self.td.cleanup()

    def _base_runtime(self, **extra):
        rt = {
            'phase': 'ready',
            'running': True,
            'busy': False,
            'last_error': '',
            'plugin_version': '2.3.5-agy',
            'model': {
                'key': '["CHAT","antigravity","gemini-4-neon-high"]',
                'function_type': 'CHAT',
                'provider_id': 'antigravity',
                'provider_name': 'Antigravity CLI',
                'model_id': 'gemini-4-neon-high',
                'pricing_configured': True,
            },
        }
        rt.update(extra)
        return rt

    def test_sanitize_quota_clamps_and_strips_malformed_fields(self):
        dirty = {
            'available': True,
            'fetched_at': 1765265000.123456,
            'refreshing': False,
            'error': 'x' * 500,
            'evil_key': 'drop_me',
            'groups': [
                {
                    'name': 'Gemini Models',
                    'description': 'd' * 600,
                    'extra_group_key': 123,
                    'buckets': [
                        {
                            'id': 'gemini-weekly',
                            'name': 'Weekly Limit Remaining',
                            'window': 'WEEKLY',
                            'remaining_fraction': 1.75,
                            'reset_time': '2026-12-12T22:18:12Z',
                            'description': 'ok',
                            'disabled': False,
                            'evil_bucket_key': 'drop',
                        },
                        {
                            'id': 'gemini-5h',
                            'name': '5h',
                            'window': '5h',
                            'remaining_fraction': -0.4,
                            'reset_time': '',
                            'description': '',
                            'disabled': 'not_a_bool',
                        },
                        {
                            'id': 'bad-nan',
                            'remaining_fraction': float('nan'),
                        },
                    ],
                },
                {'name': '', 'buckets': []},  # empty name skipped
            ] + [{'name': f'G{i}', 'buckets': []} for i in range(15)],
        }
        clean = ss.StoryService._sanitize_quota(dirty)
        self.assertEqual(set(clean.keys()), {'available', 'fetched_at', 'refreshing', 'error', 'groups'})
        self.assertTrue(clean['available'])
        self.assertEqual(clean['fetched_at'], 1765265000.123)
        self.assertEqual(len(clean['error']), 240)
        self.assertLessEqual(len(clean['groups']), 10)
        g0 = clean['groups'][0]
        self.assertEqual(set(g0.keys()), {'name', 'description', 'buckets'})
        self.assertEqual(len(g0['description']), 360)
        self.assertEqual(len(g0['buckets']), 2)
        self.assertEqual(g0['buckets'][0]['window'], 'weekly')
        self.assertEqual(g0['buckets'][0]['remaining_fraction'], 1.0)
        self.assertNotIn('evil_bucket_key', g0['buckets'][0])
        self.assertEqual(g0['buckets'][1]['remaining_fraction'], 0.0)
        self.assertFalse(g0['buckets'][1]['disabled'])

        with self.assertRaises(rr.RoundError):
            ss.StoryService._sanitize_quota(['not', 'a', 'dict'])

    def test_worker_control_persists_and_forwards_quota_and_refresh_action(self):
        quota_payload = {
            'available': True,
            'fetched_at': 1765265000.0,
            'refreshing': False,
            'error': '',
            'groups': [{
                'name': 'Gemini Models',
                'description': 'Gemini models',
                'buckets': [{
                    'id': 'gemini-weekly',
                    'name': 'Weekly Limit Remaining',
                    'window': 'weekly',
                    'remaining_fraction': 0.0447,
                    'reset_time': '2026-12-12T22:18:12Z',
                    'description': '',
                    'disabled': False,
                }],
            }],
        }
        self.svc.worker_control({'runtime': self._base_runtime(quota=quota_payload)})
        status = self.svc.status()
        self.assertIn('quota', status['bridge'])
        self.assertTrue(status['bridge']['quota']['available'])
        self.assertAlmostEqual(
            status['bridge']['quota']['groups'][0]['buckets'][0]['remaining_fraction'],
            0.0447,
            places=4,
        )

        # Bridge control accepts refresh_quota with no extra args
        ctrl_res = self.svc.bridge_control({'action': 'refresh_quota'})
        self.assertEqual(ctrl_res['bridge']['control']['action'], 'refresh_quota')
        self.assertEqual(ctrl_res['bridge']['control']['status'], 'requested')

        # Extra parameters on refresh_quota must be rejected
        with self.assertRaises(rr.RoundError):
            self.svc.bridge_control({'action': 'refresh_quota', 'max_turns': 8})

        # Worker control without quota (Operit compatibility) remains intact
        operit_rt = self._base_runtime(plugin_version='2.3.5')
        self.svc.worker_control({'runtime': operit_rt})
        st_operit = self.svc.status()
        self.assertNotIn('quota', st_operit['bridge'])

    def test_worker_control_publishes_sse_when_quota_changes(self):
        q1 = {
            'available': True,
            'fetched_at': 1765265000.0,
            'refreshing': False,
            'error': '',
            'groups': [{'name': 'Gemini Models', 'description': '', 'buckets': [
                {'id': 'gemini-weekly', 'name': 'Weekly', 'window': 'weekly', 'remaining_fraction': 0.5, 'reset_time': '', 'description': '', 'disabled': False}
            ]}],
        }
        q2 = {
            'available': True,
            'fetched_at': 1765265120.0,
            'refreshing': False,
            'error': '',
            'groups': [{'name': 'Gemini Models', 'description': '', 'buckets': [
                {'id': 'gemini-weekly', 'name': 'Weekly', 'window': 'weekly', 'remaining_fraction': 0.48, 'reset_time': '', 'description': '', 'disabled': False}
            ]}],
        }
        self.svc.worker_control({'runtime': self._base_runtime(quota=q1)})
        seq_after_1 = self.svc.hub.seq
        # Identical quota does not publish redundant bridge_state event
        self.svc.worker_control({'runtime': self._base_runtime(quota=q1)})
        self.assertEqual(self.svc.hub.seq, seq_after_1)
        # Updated quota publishes bridge_state SSE event
        self.svc.worker_control({'runtime': self._base_runtime(quota=q2)})
        self.assertGreater(self.svc.hub.seq, seq_after_1)


class TestFetchAgyModels(unittest.TestCase):
    def test_parses_tab_and_multispace_models_including_helium(self):
        fake_stdout = (
            'ERROR: logging before google.Init: I1222 17:23:47.954086 1 server_zerog.go:64] tz\n'
            'Fetching available models...\n'
            'gemini-4-neon-high\tGemini Neon (High)\n'
            'gemini-helium-high\tGemini Helium (High)\n'
            'gemini-helium-xhigh\tGemini Helium (XHigh)\n'
            'gemini-helium-high\tGemini Helium (High)\n'
            'gemini-4-hydrogen-xhigh  Gemini Hydrogen (XHigh)\n'
            'gemini-pro-orchestrator-neon\tOrchestrator (Neon)\n'
        )
        fake_res = subprocess.CompletedProcess(
            args=['agy', 'models'],
            returncode=0,
            stdout=fake_stdout,
            stderr='',
        )
        with mock.patch.object(agy_w.subprocess, 'run', return_value=fake_res):
            models = agy_w.fetch_agy_models('agy')
        ids = [m['model_id'] for m in models]
        self.assertEqual(ids, [
            'gemini-4-neon-high',
            'gemini-helium-high',
            'gemini-helium-xhigh',
            'gemini-4-hydrogen-xhigh',
            'gemini-pro-orchestrator-neon',
        ])

    def test_no_fallback_returns_empty_on_failure(self):
        with mock.patch.object(agy_w.subprocess, 'run', side_effect=OSError('no agy')):
            self.assertEqual(agy_w.fetch_agy_models('agy', fallback_to_default=False), [])
            fallback = agy_w.fetch_agy_models('agy', fallback_to_default=True)
            self.assertIn('gemini-helium-high', [m['model_id'] for m in fallback])

    def test_manual_quota_refresh_also_refreshes_available_models(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / 'agy_worker_config.json'
            cfg_path.write_text(json.dumps(agy_w.default_config()), encoding='utf-8')
            with mock.patch.object(agy_w, 'resolve_agy_bin', return_value='/usr/bin/agy'), \
                 mock.patch.object(agy_w, 'fetch_agy_models', return_value=[
                     {'provider_id': 'antigravity', 'provider_name': 'Antigravity CLI', 'model_id': 'gemini-4-neon-high'},
                 ]):
                worker = agy_w.AgyStoryWorker(cfg_path)

            done = threading.Event()
            reported_models = []

            def fake_usage(_bin):
                return {'available': True, 'fetched_at': 1.0, 'refreshing': False, 'error': '', 'groups': []}

            def fake_models(_bin, *, fallback_to_default=True):
                self.assertFalse(fallback_to_default)
                return [
                    {'provider_id': 'antigravity', 'provider_name': 'Antigravity CLI', 'model_id': 'gemini-4-neon-high'},
                    {'provider_id': 'antigravity', 'provider_name': 'Antigravity CLI', 'model_id': 'gemini-helium-high'},
                ]

            def fake_report_control(ack_id=None, ack_error='', *, allow_commands=True):
                reported_models.append([m['model_id'] for m in worker._build_runtime_report()['available_models']])
                done.set()

            with mock.patch.object(agy_w, 'fetch_agy_usage', side_effect=fake_usage), \
                 mock.patch.object(agy_w, 'fetch_agy_models', side_effect=fake_models) as m_models, \
                 mock.patch.object(worker, 'report_control', side_effect=fake_report_control):
                cid, err = worker._apply_control_command({'id': 'c' * 32, 'action': 'refresh_quota'})
                self.assertEqual(cid, 'c' * 32)
                self.assertEqual(err, '')
                self.assertTrue(done.wait(timeout=3.0))
                m_models.assert_called_once()
                self.assertEqual(reported_models[-1], ['gemini-4-neon-high', 'gemini-helium-high'])


if __name__ == '__main__':
    unittest.main()

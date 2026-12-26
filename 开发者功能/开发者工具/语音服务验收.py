"""语音服务定向验收：使用工作区内临时目录与模拟接口，不调用外部语音服务。"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import copy
import hashlib
import io
import json
import sys
import tempfile
import threading
import time
import types
import unittest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SOURCE = ROOT / '语音运行.py'
module = types.ModuleType('voice_service_verification')
module.__file__ = str(SOURCE)
exec(compile(SOURCE.read_text(encoding='utf-8'), str(SOURCE), 'exec'), module.__dict__)
module.FISH_API_KEY = 'test-placeholder'


class VoiceServiceChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='voice-check-', dir=ROOT / '开发者功能' / '开发者工具')
        self.directory = Path(self.temp.name)
        self.old_config = module.CONFIG_FILE
        self.old_disk_cache = module.TTS_DISK_CACHE_DIR
        module.CONFIG_FILE = str(self.directory / 'voice_config.json')
        module.TTS_DISK_CACHE_DIR = str(self.directory / 'tts_audio')
        self.config = copy.deepcopy(module.default_config)
        Path(module.CONFIG_FILE).write_text(json.dumps(self.config, ensure_ascii=False), encoding='utf-8')
        with module.TTS_STATE_LOCK:
            module.TTS_CACHE.clear()
            module.TTS_INFLIGHT.clear()
            module.TTS_CACHE_BYTES = 0
        module._record_fish_ok()
        self.client = module.app.test_client()
        self.network = patch.object(module.requests, 'post', side_effect=AssertionError('禁止真实网络请求'))
        self.network.start()

    def tearDown(self):
        self.network.stop()
        module.CONFIG_FILE = self.old_config
        module.TTS_DISK_CACHE_DIR = self.old_disk_cache
        module._record_fish_ok()
        self.temp.cleanup()

    def test_import_and_read_are_readonly(self):
        path = Path(module.CONFIG_FILE)
        original = path.read_bytes()
        module._initialize_config()
        module._load_config()
        self.assertEqual(path.read_bytes(), original)
        path.unlink()
        first = module._load_config()
        first['旁白']['voice_ids'].append('test')
        self.assertFalse(path.exists())
        self.assertEqual(module._load_config()['旁白']['voice_ids'], [])

    def test_damaged_config_is_never_overwritten(self):
        path = Path(module.CONFIG_FILE)
        for damaged in [b'{invalid', b'[]', b'{}', b'{"__settings__": 123}']:
            path.write_bytes(damaged)
            self.assertEqual(self.client.get('/api/config').status_code, 503)
            self.assertEqual(self.client.post('/api/config', json=self.config).status_code, 403)
            self.assertEqual(self.client.post('/api/config', json=self.config, headers={'X-Voice-Client': '1'}).status_code, 409)
            self.assertEqual(path.read_bytes(), damaged)

    def test_atomic_failure_preserves_original_and_cleans_temp(self):
        path = Path(module.CONFIG_FILE)
        original = path.read_bytes()
        with patch.object(module.os, 'replace', side_effect=OSError('simulated full storage')):
            result = self.client.post('/api/config', json=self.config, headers={'X-Voice-Client': '1'})
        self.assertEqual(result.status_code, 503)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(self.directory.glob('*.tmp')), [])

    def test_save_validates_and_preserves_future_fields(self):
        original = Path(module.CONFIG_FILE).read_bytes()
        for invalid in [None, {}, [], {'旁白': None}, {'__settings__': {}}]:
            self.assertEqual(self.client.post('/api/config', json=invalid, headers={'X-Voice-Client': '1'}).status_code, 400)
            self.assertEqual(Path(module.CONFIG_FILE).read_bytes(), original)
        self.config['__settings__']['future_setting'] = 'keep'
        self.config['旁白']['future_parameter'] = {'value': 4}
        self.config['旁白']['emotion'] = 'angry'
        result = self.client.post('/api/config', json=self.config, headers={'X-Voice-Client': '1'})
        self.assertEqual(result.status_code, 200)
        saved = json.loads(Path(module.CONFIG_FILE).read_text(encoding='utf-8'))
        self.assertEqual(saved['旁白']['emotion'], '')
        self.assertEqual(saved['旁白']['future_parameter'], {'value': 4})
        self.assertEqual(saved['__settings__']['future_setting'], 'keep')

    def test_public_files_allowlist(self):
        for path in ['/', '/admin', '/voice_client.js', '/data.json', '/存档/全局记忆库.txt', '/txt文件/image/徐志北/into.png']:
            self.assertEqual(self.client.get(path).status_code, 200, path)
        for path in ['/语音运行.py', '/voice_config.json', '/AGENTS.md', '/injection_core.py', '/txt文件/场景交流规范.md', '/开发者功能/开发者工具/语音服务验收.py', '/.backup/data.json', '/../语音运行.py']:
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_http_cache_reuses_only_matching_parameters(self):
        calls = []
        def fake_fish(payload, model, **_kwargs):
            calls.append((payload, model))
            return b'ID3-audio'
        request = {'text': '[whispers] 测试文字', 'voice': 'fish:test', 'tts_model': 's2.1-pro-free'}
        with patch.object(module, '_fish_audio', side_effect=fake_fish):
            for _ in range(2):
                result = self.client.post('/api/tts', json=request)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.data, b'ID3-audio')
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0]['text'], request['text'])
            self.assertEqual(calls[0][0]['latency'], 'balanced')
            self.assertEqual(calls[0][0]['chunk_length'], 180)
            self.client.post('/api/tts', json={**request, 'temperature': 0.9})
            self.assertEqual(len(calls), 2)
            self.client.post('/api/tts', json={**request, 'tts_model': 's2.1-pro', 'speed': 1.2})
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[2][0]['prosody']['speed'], 1.2)
        self.assertEqual(self.client.post('/api/tts', json={'text': ''}).status_code, 400)
        self.assertEqual(self.client.post('/api/tts', json={'text': '字' * 12001}).status_code, 413)

    def test_concurrent_identical_requests_share_one_generation(self):
        calls = []
        started, finish = threading.Event(), threading.Event()
        def produce():
            calls.append(True)
            started.set()
            self.assertTrue(finish.wait(2))
            return b'shared-audio'
        with ThreadPoolExecutor(max_workers=2) as workers:
            one = workers.submit(module._cached_tts, 'same-key', produce)
            self.assertTrue(started.wait(1))
            two = workers.submit(module._cached_tts, 'same-key', produce)
            finish.set()
            self.assertEqual(one.result(), b'shared-audio')
            self.assertEqual(two.result(), b'shared-audio')
        self.assertEqual(len(calls), 1)
        self.assertEqual(module.TTS_INFLIGHT, {})

    def test_failed_generation_can_retry_and_cache_is_bounded(self):
        def fail():
            raise module.TtsError('test failure')
        with self.assertRaises(module.TtsError):
            module._cached_tts('retry', fail)
        self.assertEqual(module._cached_tts('retry', lambda: b'ok'), b'ok')
        with patch.object(module, 'TTS_CACHE_MAX_BYTES', 8), patch.object(module, 'TTS_CACHE_MAX_ENTRIES', 2):
            for key in ['one', 'two', 'three']:
                module._cached_tts(key, lambda: b'1234')
            self.assertLessEqual(module.TTS_CACHE_BYTES, 8)
            self.assertLessEqual(len(module.TTS_CACHE), 2)

    def test_disk_cache_prefetch_and_429_cooldown(self):
        # 1. Disk cache hit survives full memory cache clear.
        calls = []
        done = threading.Event()
        def fake_fish(payload, model, **_kwargs):
            calls.append(payload['text'])
            done.set()
            return b'ID3-disk-cached'
        with patch.object(module, '_fish_audio', side_effect=fake_fish):
            r1 = self.client.post('/api/tts', json={'text': '磁盘缓存测试', 'speaker': '沈知韫'})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(len(calls), 1)
            with module.TTS_STATE_LOCK:
                module.TTS_CACHE.clear()
                module.TTS_CACHE_BYTES = 0
            r2 = self.client.post('/api/tts', json={'text': '磁盘缓存测试', 'speaker': '沈知韫'})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.data, b'ID3-disk-cached')
            self.assertEqual(len(calls), 1, 'Disk LRU cache must satisfy request without re-calling Fish')

            # 2. /api/tts/prefetch enforces X-Voice-Client CSRF and warms cache with identical key.
            self.assertEqual(self.client.post('/api/tts/prefetch', json={'items': []}).status_code, 403)
            done.clear()
            pf = self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'items': [{'text': '预热这一句', 'speaker': '沈知韫'}]
            })
            self.assertEqual(pf.status_code, 202)
            self.assertEqual(pf.get_json()['scheduled'], 1)
            self.assertTrue(done.wait(2.0), 'Background prefetch thread should synthesize item')
            time.sleep(0.05)
            r3 = self.client.post('/api/tts', json={'text': '预热这一句', 'speaker': '沈知韫'})
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(len(calls), 2, 'Live /api/tts must hit exact prewarmed cache key')

            # 3. 429 cooldown pauses background prewarm cleanly.
            module._record_fish_429()
            self.assertTrue(module._in_fish_429_cooldown())
            pf_cool = self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'items': [{'text': '冷却期间不预热', 'speaker': '沈知韫'}]
            })
            self.assertEqual(pf_cool.status_code, 202)
            self.assertEqual(pf_cool.get_json()['scheduled'], 0)
            self.assertTrue(pf_cool.get_json()['cooldown'])

    def test_edge_tags_and_fish_failures(self):
        with patch.object(module, '_edge_audio', return_value=b'edge-audio') as edge:
            result = self.client.post('/api/tts', json={'text': '[低声] 测试', 'voice': 'edge:test'})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(edge.call_args.args[0], '测试')
        class FakeResponse:
            status_code = 200
            content = b'{"error":"not audio"}'
            headers = {'Content-Type': 'application/json'}
            def close(self):
                pass
        with patch.object(module.requests, 'post', return_value=FakeResponse()):
            with self.assertRaises(module.TtsError):
                module._fish_audio({'text': 'test'}, 's2.1-pro')
        with patch.object(module.requests, 'post', side_effect=module.requests.Timeout()):
            result = self.client.post('/api/tts', json={'text': 'timeout test', 'voice': 'fish:test'})
            self.assertEqual(result.status_code, 504)

    def test_drama3_directing_params_header_and_s2_alias_mapping(self):
        captured = []
        def fake_fish_audio(payload, tts_model, on_chunk=None, api_key=None):
            captured.append((tts_model, dict(payload)))
            return b'fake-mp3-audio'

        with patch.object(module, '_fish_audio', side_effect=fake_fish_audio):
            # 1. Drama 3 keeps director brief + paired XML tags, omits S2-only/no-op params
            #    (chunk_length, min_chunk_length, condition_on_previous_chunks, early_stop_threshold, repetition_penalty),
            #    defaults quality-guard OFF, lifts legacy <0.80/<0.82 to >=0.92/>=0.88, and returns X-Fish-Model header.
            r_d3 = self.client.post('/api/tts', json={
                'text': '[icy authority, restrained] 账得<slow>先算清楚</slow>。[pause] <whisper>别声张。</whisper>',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
                'temperature': 0.58,
                'top_p': 0.68,
                'chunk_length': 180,
                'latency': 'balanced',
            })
            self.assertEqual(r_d3.status_code, 200)
            self.assertEqual(r_d3.headers.get('X-Fish-Model'), 'drama-3')
            m_d3, p_d3 = captured[-1]
            self.assertEqual(m_d3, 'drama-3')
            self.assertIn('[icy authority, restrained]', p_d3['text'])
            self.assertIn('<slow>先算清楚</slow>', p_d3['text'])
            self.assertIn('<whisper>别声张。</whisper>', p_d3['text'])
            for omitted in ('chunk_length', 'min_chunk_length', 'condition_on_previous_chunks',
                            'early_stop_threshold', 'repetition_penalty', 'features'):
                self.assertNotIn(omitted, p_d3)
            self.assertEqual(p_d3['latency'], 'normal')
            self.assertGreaterEqual(p_d3['temperature'], 0.92)
            self.assertGreaterEqual(p_d3['top_p'], 0.88)

            # 1b. raw_params=True preserves legacy low temperature/top_p for A/B blind testing.
            r_raw = self.client.post('/api/tts', json={
                'text': '[低声克制] 旧参数对照组。',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
                'temperature': 0.68,
                'top_p': 0.75,
                'quality_guard': True,
                'raw_params': True,
            })
            self.assertEqual(r_raw.status_code, 200)
            _, p_raw = captured[-1]
            self.assertEqual(p_raw['temperature'], 0.68)
            self.assertEqual(p_raw['top_p'], 0.75)
            self.assertEqual(p_raw.get('features'), ['quality-guard'])

            # 2. Non-Drama-3 (s2.1-pro-free) degrades [pause]->[break], XML->S2 tags, maps Chinese aliases,
            #    passes English cues through untouched, and prevents antonym collision on 克制不住.
            r_s2 = self.client.post('/api/tts', json={
                'text': '[低声, 微颤] 别再问了。[pause] <whisper>回房睡吧。</whisper>',
                'voice': 'fish:test',
                'tts_model': 's2.1-pro-free',
            })
            self.assertEqual(r_s2.status_code, 200)
            self.assertEqual(r_s2.headers.get('X-Fish-Model'), 's2.1-pro-free')
            m_s2, p_s2 = captured[-1]
            self.assertEqual(m_s2, 's2.1-pro-free')
            self.assertNotIn('<whisper>', p_s2['text'])
            self.assertNotIn('</whisper>', p_s2['text'])
            self.assertIn('[break]', p_s2['text'])
            self.assertIn('[low restrained voice, voice trembling]', p_s2['text'])
            self.assertIn('[whispering] 回房睡吧。', p_s2['text'])

            # 2b. English cue passthrough + antonym-safe Chinese mapping on S2.1.
            r_s2_antonym = self.client.post('/api/tts', json={
                'text': '[sharp, amused] 你觉得呢？[声音发涩破音，克制不住低下来] 别碰我！',
                'voice': 'fish:test',
                'tts_model': 's2.1-pro-free',
            })
            self.assertEqual(r_s2_antonym.status_code, 200)
            _, p_s2_ant = captured[-1]
            self.assertIn('[sharp, amused]', p_s2_ant['text'])
            self.assertNotIn('low restrained voice', p_s2_ant['text'])
            self.assertIn('voice cracking', p_s2_ant['text'])

            # 2c. Physiological prosody modulation adjusts temperature/top_p up to 1.00/0.95 without forcing slowdown.
            r_pros = self.client.post('/api/tts', json={
                'text': '慢一点，别这么急。',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
                'speed': 1.0,
                'temperature': 0.94,
                'top_p': 0.90,
                'speed_scale': 0.95,
                'expressive_boost': 0.08,
            })
            self.assertEqual(r_pros.status_code, 200)
            _, p_pros = captured[-1]
            self.assertEqual(p_pros['prosody']['speed'], 0.95)
            self.assertEqual(p_pros['temperature'], 1.0)
            self.assertEqual(p_pros['top_p'], 0.95)

        # 3. VOICE_TIERS['drama'] routes all 3 heroines to drama-3 while keeping narrator free,
        #    and DRAMA3_ROLE_PROFILES / S2_ROLE_PROFILES differentiate all 3 heroines.
        self.assertEqual(module.VOICE_TIERS['drama']['heroine_model'], 'drama-3')
        self.assertEqual(module.VOICE_TIERS['drama']['narrator_model'], 's3-pro-free')
        self.assertEqual(set(module.VOICED_HEROINES), {'沈知韫', '苏婉青', '徐念薇'})
        self.assertEqual(module.DRAMA3_ROLE_PROFILES['苏婉青']['temperature'], 0.98)
        self.assertEqual(module.DRAMA3_ROLE_PROFILES['徐念薇']['speed'], 1.02)
        self.assertFalse(module.DRAMA3_ROLE_PROFILES['沈知韫']['quality_guard'])

    def test_drama3_subtext_context_hint_retake_and_voice_design(self):
        captured = []
        counter = {'n': 0}
        def fake_fish_audio(payload, tts_model, on_chunk=None, api_key=None):
            counter['n'] += 1
            captured.append((tts_model, dict(payload)))
            return f'ID3-take-{counter["n"]}'.encode('utf-8')

        with patch.object(module, '_fish_audio', side_effect=fake_fish_audio):
            # 1. Subtext safety: Drama 3 NEVER leaks raw Chinese subtext or 'hiding:' into brackets;
            #    it only maps whitelisted vocal signals into short ASCII cues; S2 speaks surface only.
            line_sub = '[composed] ｛没事，只是有点累｜手心都在发凉，紧张得怕他再追问｝。'
            r_d3 = self.client.post('/api/tts', json={'text': line_sub, 'voice': 'fish:test', 'tts_model': 'drama-3'})
            self.assertEqual(r_d3.status_code, 200)
            _, p_d3 = captured[-1]
            self.assertIn('[composed, slightly flustered]', p_d3['text'])
            self.assertNotIn('hiding:', p_d3['text'])
            self.assertNotIn('手心都在发凉', p_d3['text'])
            self.assertIn('没事，只是有点累', p_d3['text'])
            self.assertNotIn('｛', p_d3['text'])

            r_d3_bare = self.client.post('/api/tts', json={
                'text': '｛没事，不用担心｜其实紧张极了｝。',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
            })
            self.assertEqual(r_d3_bare.status_code, 200)
            self.assertIn('[slightly flustered]', captured[-1][1]['text'])
            self.assertNotIn('hiding:', captured[-1][1]['text'])
            self.assertNotIn('其实紧张极了', captured[-1][1]['text'])

            r_s2 = self.client.post('/api/tts', json={'text': line_sub, 'voice': 'fish:test', 'tts_model': 's2.1-pro-free'})
            self.assertEqual(r_s2.status_code, 200)
            _, p_s2 = captured[-1]
            self.assertNotIn('手心都在发凉', p_s2['text'])
            self.assertIn('没事，只是有点累', p_s2['text'])

            # 2. Drama 3 safe vocal cue whitelist & strict thought isolation:
            #    - Bare line with vocal signal gets short ASCII cue (no raw Chinese prose / acting cue:)
            #    - Thin single tag (<=22 chars) merges non-duplicate ASCII vocal cue only, ignoring subtext_hint
            #    - Multi-tag or rich lines stay untouched; physical-only actions inject nothing
            r_ctx_plain = self.client.post('/api/tts', json={
                'text': '把文件放下。',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
                'context_hint': '她指节发白，合上文件夹',
            })
            self.assertEqual(r_ctx_plain.status_code, 200)
            self.assertTrue(captured[-1][1]['text'].startswith('[tense restrained tone] '))
            self.assertNotIn('她指节发白', captured[-1][1]['text'])
            self.assertEqual(captured[-1][1]['prosody']['speed'], 0.95)

            r_ctx_tagged = self.client.post('/api/tts', json={
                'text': '[cool, lightly teasing] 把文件放下。',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
                'context_hint': '回眸看你时眼尾带着一丝倦后的柔和',
                'subtext_hint': '华东那块地皮的并购底价我上周就让法务锁死了',
            })
            self.assertEqual(r_ctx_tagged.status_code, 200)
            self.assertNotIn('acting cue:', captured[-1][1]['text'])
            self.assertNotIn('hiding:', captured[-1][1]['text'])
            self.assertNotIn('华东那块地皮', captured[-1][1]['text'])
            self.assertNotIn('回眸看你', captured[-1][1]['text'])
            self.assertIn('[cool, lightly teasing, faintly weary]', captured[-1][1]['text'])

            r_ctx_multi = self.client.post('/api/tts', json={
                'text': '[wry chuckle] 犯规倒不至于，只是徐氏这点风浪还远轮不到让我为难。[matter-of-fact] 别站风口里傻吹着，进屋吧。',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
                'context_hint': '她轻哼了一声，嘴角却极浅地勾了一下，伸手接过薄披肩',
                'subtext_hint': '华东那块地皮的并购底价我上周就让法务锁死了',
            })
            self.assertEqual(r_ctx_multi.status_code, 200)
            self.assertNotIn('华东那块地皮', captured[-1][1]['text'])
            self.assertNotIn('薄披肩', captured[-1][1]['text'])
            self.assertTrue(captured[-1][1]['text'].startswith('[wry chuckle] 犯规倒不至于'))

            r_ctx_rich = self.client.post('/api/tts', json={
                'text': '[cool irony, deliberately slow; calm] 把这份红签文件先放到左手边去吧。',
                'voice': 'fish:test',
                'tts_model': 'drama-3',
                'context_hint': '她指节发白，合上文件夹',
                'subtext_hint': '不应该覆盖已有潜台词',
            })
            self.assertEqual(r_ctx_rich.status_code, 200)
            self.assertNotIn('她指节发白', captured[-1][1]['text'])
            self.assertNotIn('不应该覆盖', captured[-1][1]['text'])
            self.assertEqual(captured[-1][1]['prosody']['speed'], 1.0)

            # 3. retake=True bypasses & overwrites memory + disk cache cleanly with X-TTS-Retake header.
            req_take = {'text': '[warm teasing] 重录测试台词。', 'voice': 'fish:test', 'tts_model': 'drama-3'}
            t1 = self.client.post('/api/tts', json=req_take)
            t1_cached = self.client.post('/api/tts', json=req_take)
            self.assertEqual(t1.data, t1_cached.data)
            t2 = self.client.post('/api/tts', json={**req_take, 'retake': True})
            self.assertEqual(t2.status_code, 200)
            self.assertEqual(t2.headers.get('X-TTS-Retake'), '1')
            self.assertNotEqual(t2.data, t1.data)
            # Clear memory cache -> disk cache must return new take t2.data
            with module.TTS_STATE_LOCK:
                module.TTS_CACHE.clear()
                module.TTS_CACHE_BYTES = 0
            t2_disk = self.client.post('/api/tts', json=req_take)
            self.assertEqual(t2_disk.data, t2.data)

        # 4. POST /api/voice_design enforces X-Voice-Client CSRF, validates inputs, and proxies model=voice-design-1.
        self.assertEqual(
            self.client.post('/api/voice_design', json={'description': 'warm female', 'text': '你好世界试音'}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post('/api/voice_design', headers={'X-Voice-Client': '1'}, json={'description': 'a', 'text': 'b'}).status_code,
            400,
        )
        design_calls = []
        class FakeDesignResp:
            status_code = 200
            def json(self):
                return {'candidates': [
                    {'id': 'c0', 'index': 0, 'audio_base64': 'UklGRg==', 'sample_rate': 44100, 'duration_ms': 4200},
                    {'id': 'c1', 'index': 1, 'audio_base64': 'UklGRh==', 'sample_rate': 44100, 'duration_ms': 4500},
                ]}
        def fake_post(url, json=None, headers=None, timeout=None):
            design_calls.append((url, json, headers, timeout))
            return FakeDesignResp()
        with patch.object(module, '_fish_http_post', side_effect=fake_post):
            vd = self.client.post(
                '/api/voice_design',
                headers={'X-Voice-Client': '1'},
                json={'description': 'Composed 38yo Chinese female CEO with dry warmth', 'text': '把合同拿进来，放在桌上。', 'count': 3},
            )
        self.assertEqual(vd.status_code, 200)
        vd_body = vd.get_json()
        self.assertEqual(vd_body['count'], 2)
        self.assertTrue(design_calls[0][0].endswith('/v1/voice-design'))
        self.assertEqual(design_calls[0][2]['model'], 'voice-design-1')
        self.assertEqual(design_calls[0][1]['count'], 3)

    def test_local_ambient_audio_assets(self):
        # Isolate BASE_DIR to temp workspace with txt文件/audio/ambient/
        audio_base = self.directory / 'txt文件' / 'audio'
        (audio_base / 'ambient').mkdir(parents=True, exist_ok=True)
        (audio_base / 'ambient' / 'rain_night.ogg').write_bytes(b'OggS-RAIN-AMBIENT')
        (audio_base / 'ambient' / 'calm_home.mp3').write_bytes(b'ID3-CALM-AMBIENT')
        (audio_base / 'ambient' / 'secret.txt').write_text('blocked', encoding='utf-8')

        old_base = module.BASE_DIR
        module.BASE_DIR = str(self.directory)
        module._AUDIO_ASSETS_CACHE.clear()
        try:
            # 1. GET /api/audio_assets discovers ambient tracks only
            res = self.client.get('/api/audio_assets')
            self.assertEqual(res.status_code, 200)
            info = res.get_json()
            self.assertIn('rain_night', info['ambient'])
            self.assertIn('calm_home', info['ambient'])
            self.assertNotIn('sfx', info)
            self.assertNotIn('samples', info)
            self.assertNotIn('prologues_count', info)

            # 2. Static audio serving allows whitelisted audio extensions and blocks non-audio / traversal
            self.assertEqual(self.client.get('/txt文件/audio/ambient/rain_night.ogg').data, b'OggS-RAIN-AMBIENT')
            self.assertEqual(self.client.get('/txt文件/audio/ambient/calm_home.mp3').data, b'ID3-CALM-AMBIENT')
            self.assertEqual(self.client.get('/txt文件/audio/ambient/secret.txt').status_code, 404)
            self.assertEqual(self.client.get('/txt文件/audio/../voice_config.json').status_code, 404)
        finally:
            module.BASE_DIR = old_base
            module._AUDIO_ASSETS_CACHE.clear()

    def test_protagonist_and_action_voice_routing_and_inheritance(self):
        # 1. /api/voice_routing enforces X-Voice-Client and updates routing atomically
        self.assertEqual(self.client.post('/api/voice_routing', json={'protagonist_voice_enabled': True}).status_code, 403)
        self.assertEqual(
            self.client.post('/api/voice_routing', headers={'X-Voice-Client': '1'}, json={'action_voice_mode': 'bad'}).status_code,
            400,
        )
        res = self.client.post(
            '/api/voice_routing',
            headers={'X-Voice-Client': '1'},
            json={'protagonist_voice_enabled': True, 'action_voice_mode': 'separate', 'action_voice_scope': 'heroines'},
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body['routing'], {
            'protagonist_voice_enabled': True,
            'action_voice_mode': 'separate',
            'action_voice_scope': 'heroines',
        })

        # 2. /api/voice_tier keeps 旁白 / 动作 / 徐志北 on s2.1-pro-free and applies DRAMA3_ROLE_PROFILES to 3 heroines
        tier_res = self.client.post('/api/voice_tier', headers={'X-Voice-Client': '1'}, json={'tier': 'drama'})
        self.assertEqual(tier_res.status_code, 200)
        tcfg = tier_res.get_json()['config']
        for h in ('沈知韫', '苏婉青', '徐念薇'):
            self.assertEqual(tcfg[h]['tts_model'], 'drama-3')
            self.assertEqual(tcfg[h]['temperature'], module.DRAMA3_ROLE_PROFILES[h]['temperature'])
            self.assertEqual(tcfg[h]['quality_guard'], False)
        for r in ('旁白', '动作', '徐志北'):
            self.assertEqual(tcfg[r]['tts_model'], 's3-pro-free')

        # 3. 动作 with empty voice inherits 旁白 Fish voice ID; free model strips restricted prosody.speed/volume
        cfg = module._load_config()
        cfg['旁白']['voice'] = 'fish:narrator-id-123'
        cfg['动作']['voice'] = ''
        module._save_config(cfg)
        captured = []
        def fake_fish(payload, tts_model, **_kwargs):
            captured.append((tts_model, dict(payload)))
            return b'ID3-action-fish'
        with patch.object(module, '_fish_audio', side_effect=fake_fish):
            r_act = self.client.post('/api/tts', json={'text': '她把茶杯放回桌面。', 'speaker': '动作'})
            self.assertEqual(r_act.status_code, 200)
            self.assertEqual(captured[-1][0], 's3-pro-free')
            self.assertEqual(captured[-1][1]['reference_id'], 'narrator-id-123')
            self.assertNotIn('speed', captured[-1][1]['prosody'])
            self.assertNotIn('volume', captured[-1][1]['prosody'])
            self.assertEqual(captured[-1][1]['temperature'], 0.64)

        # 4. 动作 inherits Edge voice when 旁白 uses edge: with distinct Edge prosody (+0% / -2Hz / -10%)
        cfg2 = module._load_config()
        cfg2['旁白'] = {'voice': 'edge:zh-CN-YunyangNeural', 'rate': '-8%', 'pitch': '-4Hz', 'volume': '+0%', 'emotion': ''}
        cfg2['动作']['voice'] = ''
        module._save_config(cfg2)
        with patch.object(module, '_edge_audio', return_value=b'ID3-action-edge') as mock_edge:
            r_edge = self.client.post('/api/tts', json={'text': '他合上文件。', 'speaker': '动作'})
            self.assertEqual(r_edge.status_code, 200)
            self.assertEqual(mock_edge.call_args.args[1], 'zh-CN-YunyangNeural')
            self.assertEqual(mock_edge.call_args.args[2], '+0%')
            self.assertEqual(mock_edge.call_args.args[4], '-10%')

        # 5. StoryService._trigger_tts_prewarm matches voice_config routing, tension expressive_boost (no speed crush), & context_hint
        import story_service as ss
        warmed = []
        svc = ss.StoryService.__new__(ss.StoryService)
        svc.root = self.directory
        svc._tts_prewarmer = lambda items: warmed.extend(items)
        svc._stream_lock = threading.Lock()
        svc._prewarmed_keys = set()
        vcfg_for_svc = {
            '__settings__': {
                'protagonist_voice_enabled': True,
                'action_voice_mode': 'separate',
                'action_voice_scope': 'all',
            },
            '旁白': {'voice': 'fish:narr123'},
            '动作': {'voice': ''},
            '徐志北': {'voice': 'fish:male123'},
            '沈知韫': {'voice': 'fish:shen123'},
        }
        (self.directory / 'voice_config.json').write_text(json.dumps(vcfg_for_svc, ensure_ascii=False), encoding='utf-8')
        svc._trigger_tts_prewarm([
            {'kind': 'action', 'speaker': '沈知韫', 'text': '她放下钢笔，指尖轻敲桌面。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '<whisper>别声张。</whisper>'},
            {'kind': 'dialogue', 'speaker': '徐志北', 'text': '妈，趁热喝。'},
        ], dedup_prefix='test-warm')
        self.assertEqual(len(warmed), 3)
        self.assertEqual(warmed[0]['speaker'], '动作')
        self.assertEqual(warmed[1]['speaker'], '沈知韫')
        self.assertNotIn('speed_scale', warmed[1])
        self.assertEqual(warmed[1]['expressive_boost'], 0.08)
        self.assertEqual(warmed[1].get('context_hint'), '她放下钢笔，指尖轻敲桌面。')
        self.assertEqual(warmed[2]['speaker'], '徐志北')
        # Moderate tension cue gets 0.04 boost without speed_scale; exhaustion (stam <= 15) is the sole path lowering speed_scale to 0.95
        self.assertEqual(svc._compute_prewarm_prosody('[sharp, dry] 坐下。', '沈知韫', {}), {'expressive_boost': 0.04})
        exhausted = svc._compute_prewarm_prosody('别碰了。', '沈知韫', {'panels': {'沈知韫': {'体力': 12}}})
        self.assertEqual(exhausted, {'speed_scale': 0.95, 'expressive_boost': 0.08})

    def test_greeting_audio_assets_scan_and_serve(self):
        # 1. Empty / missing greetings dir returns empty dict without affecting ambient
        amb_dir = self.directory / 'txt文件' / 'audio' / 'ambient'
        amb_dir.mkdir(parents=True, exist_ok=True)
        (amb_dir / 'calm_home.mp3').write_bytes(b'ID3-ambient')

        with patch.object(module, 'BASE_DIR', str(self.directory)):
            module._AUDIO_ASSETS_CACHE.clear()
            r0 = self.client.get('/api/audio_assets')
            self.assertEqual(r0.status_code, 200)
            b0 = r0.get_json()
            self.assertIn('calm_home', b0['ambient'])
            self.assertEqual(b0['greetings'], {})
            self.assertEqual(b0['greetings_root'], 'txt文件/audio/greetings/')

            # 2. Populate grouped files for two heroines and verify hot cache invalidation + URL encoding
            shen_dir = self.directory / 'txt文件' / 'audio' / 'greetings' / '沈知韫'
            su_dir = self.directory / 'txt文件' / 'audio' / 'greetings' / '苏婉青'
            shen_dir.mkdir(parents=True, exist_ok=True)
            su_dir.mkdir(parents=True, exist_ok=True)
            (shen_dir / 's1_01.mp3').write_bytes(b'ID3-shen-s1')
            (shen_dir / 'stage2-a.mp3').write_bytes(b'ID3-shen-s2')
            (shen_dir / 'night_01.mp3').write_bytes(b'ID3-shen-night')
            (shen_dir / 'hello.mp3').write_bytes(b'ID3-shen-def')
            (shen_dir / '.hidden.mp3').write_bytes(b'ID3-ignore')
            (shen_dir / 'readme.txt').write_text('ignore', encoding='utf-8')
            (su_dir / 's3_01.mp3').write_bytes(b'ID3-su-s3')

            r1 = self.client.get('/api/audio_assets')
            self.assertEqual(r1.status_code, 200)
            b1 = r1.get_json()
            shen_g = b1['greetings']['沈知韫']
            self.assertEqual([x['id'] for x in shen_g['s1']], ['s1_01'])
            self.assertEqual([x['id'] for x in shen_g['s2']], ['stage2-a'])
            self.assertEqual([x['id'] for x in shen_g['s3']], [])
            self.assertEqual([x['id'] for x in shen_g['night']], ['night_01'])
            self.assertEqual([x['id'] for x in shen_g['default']], ['hello'])
            self.assertEqual([x['id'] for x in b1['greetings']['苏婉青']['s3']], ['s3_01'])

            # 3. Incremental addition invalidates directory signature automatically
            (su_dir / 's1_02.mp3').write_bytes(b'ID3-su-s1')
            r2 = self.client.get('/api/audio_assets')
            self.assertEqual(r2.status_code, 200)
            self.assertEqual([x['id'] for x in r2.get_json()['greetings']['苏婉青']['s1']], ['s1_02'])

            # 4. Static audio route serves nested greeting MP3 and blocks traversal / non-audio
            url_s1 = shen_g['s1'][0]['url']
            dl = self.client.get(url_s1)
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.data, b'ID3-shen-s1')
            self.assertEqual(self.client.get('/txt文件/audio/greetings/沈知韫/readme.txt').status_code, 404)
            self.assertEqual(self.client.get('/txt文件/audio/greetings/沈知韫/.hidden.mp3').status_code, 404)
            self.assertEqual(self.client.get('/txt文件/audio/greetings/../../voice_config.json').status_code, 404)

    def test_voice_tier_edge_narrator_paid_free_role_and_concurrent_writes(self):
        # 1. Edge narrator + uniform heroines must resolve to free / pro / drama (not custom)
        for expected_tier, heroine_model in (
            ('free', 's2.1-pro-free'),
            ('pro', 's2.1-pro'),
            ('drama', 'drama-3'),
        ):
            cfg = {
                '__settings__': {'fish_tts_model': heroine_model},
                '旁白': {'voice': 'edge:zh-CN-YunyangNeural', 'rate': '+0%', 'pitch': '-2Hz'},
                '动作': {'voice': '', 'tts_model': 's2.1-pro-free'},
                '徐志北': {'voice': 'edge:zh-CN-YunxiNeural'},
                '沈知韫': {'voice': 'fish:shen', 'tts_model': heroine_model},
                '苏婉青': {'voice': 'fish:su', 'tts_model': heroine_model},
                '徐念薇': {'voice': 'fish:wei', 'tts_model': heroine_model},
            }
            self.assertEqual(module._infer_voice_tier(cfg), expected_tier)

        # 2. Paid model on 动作 or 徐志北 must be reported as 'custom' (cannot bypass paid gate)
        for free_role in ('动作', '徐志北'):
            cfg_paid_free = {
                '__settings__': {'fish_tts_model': 's2.1-pro-free'},
                '旁白': {'voice': 'fish:narr', 'tts_model': 's2.1-pro-free'},
                '动作': {'voice': 'fish:act', 'tts_model': 's2.1-pro-free'},
                '徐志北': {'voice': 'fish:mc', 'tts_model': 's2.1-pro-free'},
                '沈知韫': {'voice': 'fish:shen', 'tts_model': 's2.1-pro-free'},
                '苏婉青': {'voice': 'fish:su', 'tts_model': 's2.1-pro-free'},
                '徐念薇': {'voice': 'fish:wei', 'tts_model': 's2.1-pro-free'},
            }
            cfg_paid_free[free_role]['tts_model'] = 'drama-3'
            self.assertEqual(module._infer_voice_tier(cfg_paid_free), 'custom')

        # 3. Concurrent /api/voice_tier and /api/voice_routing writes preserve both mutations atomically
        errors = []
        def set_tier():
            try:
                c = module.app.test_client()
                for _ in range(8):
                    r = c.post('/api/voice_tier', headers={'X-Voice-Client': '1'}, json={'tier': 'pro'})
                    if r.status_code != 200:
                        errors.append(f'tier:{r.status_code}')
            except Exception as exc:
                errors.append(str(exc))

        def set_routing():
            try:
                c = module.app.test_client()
                for _ in range(8):
                    r = c.post('/api/voice_routing', headers={'X-Voice-Client': '1'}, json={
                        'protagonist_voice_enabled': True,
                        'action_voice_mode': 'separate',
                        'action_voice_scope': 'heroines',
                    })
                    if r.status_code != 200:
                        errors.append(f'routing:{r.status_code}')
            except Exception as exc:
                errors.append(str(exc))

        t1 = threading.Thread(target=set_tier)
        t2 = threading.Thread(target=set_routing)
        t1.start(); t2.start()
        t1.join(); t2.join()
        self.assertEqual(errors, [])
        final_cfg = module._load_config()
        self.assertEqual(module._infer_voice_tier(final_cfg), 'pro')
        s = final_cfg.get('__settings__', {})
        self.assertTrue(s.get('protagonist_voice_enabled'))
        self.assertEqual(s.get('action_voice_mode'), 'separate')
        self.assertEqual(s.get('action_voice_scope'), 'heroines')

    def test_s3_fallback_http_e2e_prosody_400_guard_inflight_stream_and_diagnostics(self):
        # 1. Full /api/tts S3->S2.1 fallback must NOT raise NameError (_put_cached_tts) and caches cleanly
        with module._S3_FALLBACK_LOCK:
            module._S3_FALLBACK_ACTIVE.clear()
        with module.TTS_DIAG_LOCK:
            module.TTS_DIAG_RING.clear()

        class FakeResp:
            def __init__(self, status, body=b'', text='', ct='audio/mpeg'):
                self.status_code = status
                self._body = body
                self.text = text
                self.headers = {'Content-Type': ct}
            def iter_content(self, chunk_size=4096):
                if self._body:
                    yield self._body
            def close(self):
                pass

        seen_calls = []
        def fake_post_s3_fb(_url, json=None, headers=None, **_kwargs):
            m = (headers or {}).get('model', '')
            seen_calls.append((m, dict(json or {})))
            if m == 's3-pro-free':
                return FakeResp(400, text='{"error":"model s3-pro-free not found"}', ct='application/json')
            return FakeResp(200, body=b'ID3-s21-ok')

        with patch.object(module, '_fish_http_post', side_effect=fake_post_s3_fb):
            r = self.client.post('/api/tts', json={'text': '回退缓存测试。', 'speaker': '旁白'})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.data, b'ID3-s21-ok')
            self.assertEqual(r.headers.get('X-Fish-Model'), 's2.1-pro-free')
            self.assertEqual(r.headers.get('X-TTS-Fallback'), '1')
            self.assertEqual([m for m, _ in seen_calls], ['s3-pro-free', 's2.1-pro-free'])
            # Second call hits cached s2.1-pro-free key with 0 upstream calls
            r2 = self.client.post('/api/tts', json={'text': '回退缓存测试。', 'speaker': '旁白'})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.headers.get('X-TTS-Cache'), 'mem')
            self.assertEqual(len(seen_calls), 2)

        # 2. Free model 400 rejecting prosody strips prosody (0 billing) and does NOT poison _S3_FALLBACK_ACTIVE
        with module._S3_FALLBACK_LOCK:
            module._S3_FALLBACK_ACTIVE.clear()
        pros_calls = []
        def fake_post_pros400(_url, json=None, headers=None, **_kwargs):
            pros_calls.append(dict(json or {}))
            if 'prosody' in (json or {}):
                return FakeResp(400, text='{"error":"invalid prosody on free model"}', ct='application/json')
            return FakeResp(200, body=b'ID3-pros-stripped')

        with patch.object(module, '_fish_http_post', side_effect=fake_post_pros400):
            r_p = self.client.post('/api/tts', json={'text': '动作参数兜底测试。', 'speaker': '动作'})
            self.assertEqual(r_p.status_code, 200)
            self.assertEqual(r_p.data, b'ID3-pros-stripped')
            self.assertEqual(len(pros_calls), 2)
            self.assertIn('prosody', pros_calls[0])
            self.assertNotIn('prosody', pros_calls[1])
            with module._S3_FALLBACK_LOCK:
                self.assertNotIn('s3-pro-free', module._S3_FALLBACK_ACTIVE)

        # 3. Non-model 400 (e.g. invalid reference_id) returns HTTP 400 + error_code='upstream_400' without downgrading S3
        def fake_post_bad_ref(_url, json=None, headers=None, **_kwargs):
            return FakeResp(400, text='{"error":"invalid reference_id Bearer secret_tok_999999"}', ct='application/json')

        with patch.object(module, '_fish_http_post', side_effect=fake_post_bad_ref):
            r_bad = self.client.post('/api/tts', json={'text': '坏音色测试。', 'voice': 'fish:badref', 'tts_model': 's3-pro-free'})
            self.assertEqual(r_bad.status_code, 400)
            self.assertEqual(r_bad.get_json().get('error_code'), 'upstream_400')
            self.assertEqual(r_bad.headers.get('X-TTS-Error-Code'), 'upstream_400')
            with module._S3_FALLBACK_LOCK:
                self.assertNotIn('s3-pro-free', module._S3_FALLBACK_ACTIVE)

        # 4. Prewarm-to-live streaming handoff: live stream receives chunk 1 BEFORE prewarm finishes chunk 2 (1 upstream call)
        chunk1_sent = threading.Event()
        release_chunk2 = threading.Event()
        stream_calls = []

        def fake_slow_fish(payload, tts_model, on_chunk=None, **_kwargs):
            stream_calls.append(payload['text'])
            if on_chunk:
                on_chunk(b'CHUNK1-')
            chunk1_sent.set()
            release_chunk2.wait(3.0)
            if on_chunk:
                on_chunk(b'CHUNK2')
            return b'CHUNK1-CHUNK2'

        with patch.object(module, '_fish_audio', side_effect=fake_slow_fish):
            pf = self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'items': [{'text': '在途预热转流式验证。', 'speaker': '旁白'}]
            })
            self.assertEqual(pf.status_code, 202)
            self.assertTrue(chunk1_sent.wait(2.0), 'Prewarm should emit first chunk')
            # Live streaming request joins the in-flight prewarm job immediately!
            live_resp = self.client.post('/api/tts', json={'text': '在途预热转流式验证。', 'speaker': '旁白', 'stream': True}, buffered=False)
            self.assertEqual(live_resp.status_code, 200)
            self.assertEqual(live_resp.headers.get('X-TTS-Cache'), 'inflight_stream')
            it = live_resp.iter_encoded()
            first_bytes = next(it)
            self.assertEqual(first_bytes, b'CHUNK1-', 'Live stream must receive chunk 1 before chunk 2 finishes')
            release_chunk2.set()
            rest = b''.join(it)
            live_resp.close()
            self.assertEqual(first_bytes + rest, b'CHUNK1-CHUNK2')
            self.assertEqual(len(stream_calls), 1, 'Prewarm + live stream must share 1 upstream call')

        # 5. cache_only=True hits cache or returns 404 without calling upstream
        with patch.object(module, '_fish_audio', side_effect=AssertionError('cache_only must never call Fish')):
            r_hit = self.client.post('/api/tts', json={'text': '在途预热转流式验证。', 'speaker': '旁白', 'cache_only': True})
            self.assertEqual(r_hit.status_code, 200)
            self.assertEqual(r_hit.data, b'CHUNK1-CHUNK2')
            r_miss = self.client.post('/api/tts', json={'text': '绝对未缓存的新句子。', 'speaker': '旁白', 'cache_only': True})
            self.assertEqual(r_miss.status_code, 404)
            self.assertEqual(r_miss.get_json().get('error_code'), 'cache_miss')

        # 6. GET /api/tts/diagnostics returns structured records and scrubs secrets
        diag_res = self.client.get('/api/tts/diagnostics?limit=20')
        self.assertEqual(diag_res.status_code, 200)
        diag_body = diag_res.get_json()
        self.assertTrue(diag_body['ok'])
        raw_dump = json.dumps(diag_body, ensure_ascii=False)
        self.assertNotIn('secret_tok_999999', raw_dump, 'Diagnostics must redact Bearer tokens')
        self.assertIn('[REDACTED]', raw_dump)
        self.assertTrue(any(row.get('cache_hit') == 'inflight_stream' for row in diag_body['recent']))

    def test_timeout_floors_live_priority_and_free_prefetch_serialization(self):
        # 1. Backend upstream & stream timeouts comfortably cover real Fish free-tier latency
        self.assertGreaterEqual(module.FISH_HTTP_TIMEOUT[1], 45)
        self.assertGreaterEqual(module.TTS_STREAM_FIRST_TIMEOUT, 45)
        self.assertGreaterEqual(module.TTS_STREAM_CHUNK_TIMEOUT, 30)

        # 2. Live TTS holds priority: background /api/tts/prefetch waits (never dropped) & client prefetch=True yields 429
        live_entered = threading.Event()
        release_live = threading.Event()
        prefetch_started_while_live = []
        prefetch_done = threading.Event()

        def fake_fish_live_priority(payload, tts_model, on_chunk=None, **_kwargs):
            txt = payload['text']
            if '实时句' in txt:
                live_entered.set()
                release_live.wait(3.0)
                if on_chunk:
                    on_chunk(b'LIVE-AUDIO')
                return b'LIVE-AUDIO'
            if not release_live.is_set():
                prefetch_started_while_live.append(txt)
            if on_chunk:
                on_chunk(b'PF-AUDIO')
            prefetch_done.set()
            return b'PF-AUDIO'

        live_result = {}
        with patch.object(module, '_fish_audio', side_effect=fake_fish_live_priority):
            def run_live():
                c = module.app.test_client()
                r = c.post('/api/tts', json={'text': '实时句优先测试。', 'speaker': '旁白'})
                live_result['status'] = r.status_code
                live_result['data'] = r.data

            t_live = threading.Thread(target=run_live)
            t_live.start()
            self.assertTrue(live_entered.wait(2.0), 'Live TTS should enter upstream producer')

            # Queue background prewarm while live is active: must wait, NOT run concurrently
            r_pf = self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'items': [{'text': '后台排队预热句。', 'speaker': '旁白'}]
            })
            self.assertEqual(r_pf.status_code, 202)
            # Client prefetch=True for uncached item yields immediately with 429 prefetch_deferred
            r_cli_pf = self.client.post('/api/tts', json={
                'text': '前端预取礼让句。', 'speaker': '旁白', 'prefetch': True
            })
            self.assertEqual(r_cli_pf.status_code, 429)
            self.assertEqual(r_cli_pf.get_json().get('error_code'), 'prefetch_deferred')
            time.sleep(0.15)
            self.assertEqual(prefetch_started_while_live, [], 'Background prewarm must NOT compete with active live TTS')

            # Once live finishes, queued prewarm wakes automatically and completes
            release_live.set()
            t_live.join(timeout=3.0)
            self.assertEqual(live_result.get('status'), 200)
            self.assertTrue(prefetch_done.wait(3.0), 'Deferred prewarm job must resume automatically once live completes')

        # 3. Free Fish background prewarm serializes strictly 1-at-a-time (prevents free-tier queue choking)
        active_free = 0
        max_concurrent_free = 0
        free_done_count = 0
        free_lock = threading.Lock()
        all_free_done = threading.Event()

        def fake_fish_free_serial(payload, tts_model, on_chunk=None, **_kwargs):
            nonlocal active_free, max_concurrent_free, free_done_count
            with free_lock:
                active_free += 1
                max_concurrent_free = max(max_concurrent_free, active_free)
            time.sleep(0.12)
            with free_lock:
                active_free -= 1
                free_done_count += 1
                if free_done_count >= 2:
                    all_free_done.set()
            if on_chunk:
                on_chunk(b'SERIAL-OK')
            return b'SERIAL-OK'

        with patch.object(module, '_fish_audio', side_effect=fake_fish_free_serial):
            r_ser = self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'items': [
                    {'text': '免费串行预热一。', 'speaker': '旁白'},
                    {'text': '免费串行预热二。', 'speaker': '动作'},
                ]
            })
            self.assertEqual(r_ser.status_code, 202)
            self.assertTrue(all_free_done.wait(3.0), 'Both serialized free prewarm jobs should complete')
            self.assertEqual(max_concurrent_free, 1, 'Free Fish prewarm must run strictly 1-at-a-time')


if __name__ == '__main__':
    protected = ['voice_config.json', 'data.json', '存档/全局记忆库.txt', 'injection_core.py']
    before = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in protected}
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(VoiceServiceChecks)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    after = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in protected}
    assert before == after, '受保护文件发生变化'
    print('受保护文件 SHA-256 一致；外部语音调用：0')
    raise SystemExit(0 if result.wasSuccessful() else 1)

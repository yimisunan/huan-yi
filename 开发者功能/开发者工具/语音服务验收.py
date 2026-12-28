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


def _make_valid_mp3(tag=b'ok', frames=3):
    raw_tag = tag if isinstance(tag, (bytes, bytearray)) else str(tag).encode('utf-8')
    # MPEG1 Layer III, 128kbps, 44.1kHz, no padding -> 417 bytes/frame (~26.1ms/frame)
    frame = b'\xff\xfb\x90\x00' + raw_tag[:32].ljust(32, b'\x00') + b'\x00' * (417 - 36)
    return frame * max(2, int(frames))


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
        sample_mp3 = _make_valid_mp3(b'http-cache')
        def fake_fish(payload, model, **_kwargs):
            calls.append((payload, model))
            return sample_mp3
        request = {'text': '[whispers] 测试文字', 'voice': 'fish:test', 'tts_model': 's2.1-pro-free'}
        with patch.object(module, '_fish_audio', side_effect=fake_fish):
            for _ in range(2):
                result = self.client.post('/api/tts', json=request)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.data, sample_mp3)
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
        disk_mp3 = _make_valid_mp3(b'disk-cached')
        def fake_fish(payload, model, **_kwargs):
            calls.append(payload['text'])
            done.set()
            return disk_mp3
        with patch.object(module, '_fish_audio', side_effect=fake_fish):
            r1 = self.client.post('/api/tts', json={'text': '磁盘缓存测试', 'speaker': '沈知韫'})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(len(calls), 1)
            with module.TTS_STATE_LOCK:
                module.TTS_CACHE.clear()
                module.TTS_CACHE_BYTES = 0
            r2 = self.client.post('/api/tts', json={'text': '磁盘缓存测试', 'speaker': '沈知韫'})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.data, disk_mp3)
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
        with patch.object(module, '_edge_audio', return_value=_make_valid_mp3(b'edge-audio')) as edge:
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
            return _make_valid_mp3(b'd3-map')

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
            return _make_valid_mp3(f'take-{counter["n"]}'.encode('utf-8'))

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
            'free_tts_model': 's3-pro-free',
            'paid_prefetch_mode': 'lookahead_1',
            'free_mp3_bitrate': 64,
        })

        # 1b. Update new routing options: free_tts_model, paid_prefetch_mode, free_mp3_bitrate
        res2 = self.client.post(
            '/api/voice_routing',
            headers={'X-Voice-Client': '1'},
            json={'free_tts_model': 's2.1-pro-free', 'paid_prefetch_mode': 'off', 'free_mp3_bitrate': 128},
        )
        self.assertEqual(res2.status_code, 200)
        b2 = res2.get_json()
        self.assertEqual(b2['routing']['free_tts_model'], 's2.1-pro-free')
        self.assertEqual(b2['routing']['paid_prefetch_mode'], 'off')
        self.assertEqual(b2['routing']['free_mp3_bitrate'], 128)
        self.assertEqual(b2['config']['旁白']['tts_model'], 's2.1-pro-free')
        self.assertEqual(b2['config']['旁白']['mp3_bitrate'], 128)
        # Switch back to default s3-pro-free & 64kbps before tier checks
        res3 = self.client.post(
            '/api/voice_routing',
            headers={'X-Voice-Client': '1'},
            json={'free_tts_model': 's3-pro-free', 'paid_prefetch_mode': 'lookahead_1', 'free_mp3_bitrate': 64},
        )
        self.assertEqual(res3.status_code, 200)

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
            return _make_valid_mp3(b'action-fish')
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
        with patch.object(module, '_edge_audio', return_value=_make_valid_mp3(b'action-edge')) as mock_edge:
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
        s21_ok_mp3 = _make_valid_mp3(b's21-ok')
        def fake_post_s3_fb(_url, json=None, headers=None, **_kwargs):
            m = (headers or {}).get('model', '')
            seen_calls.append((m, dict(json or {})))
            if m == 's3-pro-free':
                return FakeResp(400, text='{"error":"model s3-pro-free not found"}', ct='application/json')
            return FakeResp(200, body=s21_ok_mp3)

        with patch.object(module, '_fish_http_post', side_effect=fake_post_s3_fb):
            r = self.client.post('/api/tts', json={'text': '回退缓存测试。', 'speaker': '旁白'})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.data, s21_ok_mp3)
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
        pros_stripped_mp3 = _make_valid_mp3(b'pros-stripped')
        def fake_post_pros400(_url, json=None, headers=None, **_kwargs):
            pros_calls.append(dict(json or {}))
            if 'prosody' in (json or {}):
                return FakeResp(400, text='{"error":"invalid prosody on free model"}', ct='application/json')
            return FakeResp(200, body=pros_stripped_mp3)

        with patch.object(module, '_fish_http_post', side_effect=fake_post_pros400):
            r_p = self.client.post('/api/tts', json={'text': '动作参数兜底测试。', 'speaker': '动作'})
            self.assertEqual(r_p.status_code, 200)
            self.assertEqual(r_p.data, pros_stripped_mp3)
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

        chunk1_bytes = _make_valid_mp3(b'chunk1', frames=2)
        chunk2_bytes = _make_valid_mp3(b'chunk2', frames=2)
        full_stream_bytes = chunk1_bytes + chunk2_bytes

        def fake_slow_fish(payload, tts_model, on_chunk=None, **_kwargs):
            stream_calls.append(payload['text'])
            if on_chunk:
                on_chunk(chunk1_bytes)
            chunk1_sent.set()
            release_chunk2.wait(3.0)
            if on_chunk:
                on_chunk(chunk2_bytes)
            return full_stream_bytes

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
            self.assertEqual(first_bytes, chunk1_bytes, 'Live stream must receive chunk 1 before chunk 2 finishes')
            release_chunk2.set()
            rest = b''.join(it)
            live_resp.close()
            self.assertEqual(first_bytes + rest, full_stream_bytes)
            self.assertEqual(len(stream_calls), 1, 'Prewarm + live stream must share 1 upstream call')

        # 5. cache_only=True hits cache or returns 404 without calling upstream
        with patch.object(module, '_fish_audio', side_effect=AssertionError('cache_only must never call Fish')):
            r_hit = self.client.post('/api/tts', json={'text': '在途预热转流式验证。', 'speaker': '旁白', 'cache_only': True})
            self.assertEqual(r_hit.status_code, 200)
            self.assertEqual(r_hit.data, full_stream_bytes)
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

    def test_timeout_floors_aimd_parallel_prewarm_and_turn_eviction(self):
        # 1. Backend upstream & stream timeouts comfortably cover real Fish free-tier latency
        self.assertGreaterEqual(module.FISH_HTTP_TIMEOUT[1], 45)
        self.assertGreaterEqual(module.TTS_STREAM_FIRST_TIMEOUT, 45)
        self.assertGreaterEqual(module.TTS_STREAM_CHUNK_TIMEOUT, 30)

        # 2. S3 Pro / S3 Pro Free legacy latency='normal' upgrades to low / balanced; Drama 3 stays 'normal'
        p_s3_pro = module._build_fish_payload('测试', 'vid', {'latency': 'normal'}, tts_model='s3-pro')
        p_s3_free = module._build_fish_payload('测试', 'vid', {'latency': 'normal'}, tts_model='s3-pro-free')
        p_d3 = module._build_fish_payload('测试', 'vid', {'latency': 'normal'}, tts_model='drama-3')
        self.assertEqual(p_s3_pro['latency'], 'low')
        self.assertEqual(p_s3_free['latency'], 'balanced')
        self.assertEqual(p_d3['latency'], 'normal')

        # 3. AIMD parallel free prewarm runs >= 2 concurrently (no longer starved at 1) AND continues alongside live TTS
        module._reset_fish_aimd(4)
        active_free = 0
        max_concurrent_free = 0
        free_done_count = 0
        free_lock = threading.Lock()
        all_free_done = threading.Event()
        barrier = threading.Event()

        def fake_fish_parallel(payload, tts_model, on_chunk=None, **_kwargs):
            nonlocal active_free, max_concurrent_free, free_done_count
            with free_lock:
                active_free += 1
                max_concurrent_free = max(max_concurrent_free, active_free)
                if max_concurrent_free >= 2:
                    barrier.set()
            barrier.wait(1.2)
            time.sleep(0.05)
            with free_lock:
                active_free -= 1
                free_done_count += 1
                if free_done_count >= 4:
                    all_free_done.set()
            par_mp3 = _make_valid_mp3(b'parallel-ok')
            if on_chunk:
                on_chunk(par_mp3)
            return par_mp3

        with patch.object(module, '_fish_audio', side_effect=fake_fish_parallel):
            r_par = self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'turn_id': 'turn-par-1',
                'cursor': 0,
                'items': [
                    {'text': '并行预热一。', 'speaker': '旁白', 'seq_index': 0, 'priority': 1, 'kind': 'narration'},
                    {'text': '并行预热二。', 'speaker': '动作', 'seq_index': 1, 'priority': 1, 'kind': 'action'},
                    {'text': '并行预热三。', 'speaker': '旁白', 'seq_index': 2, 'priority': 2, 'kind': 'narration'},
                    {'text': '并行预热四。', 'speaker': '动作', 'seq_index': 3, 'priority': 2, 'kind': 'action'},
                ]
            })
            self.assertEqual(r_par.status_code, 202)
            self.assertTrue(all_free_done.wait(4.0), 'All 4 parallel free prewarm jobs should complete')
            self.assertGreaterEqual(max_concurrent_free, 2, 'AIMD free Fish prewarm must run concurrently (>=2)')

        # 4. /api/tts/turn_status & /api/tts/turn_cursor report readiness accurately
        st_res = self.client.get('/api/tts/turn_status?turn_id=turn-par-1&cursor=0')
        self.assertEqual(st_res.status_code, 200)
        st = st_res.get_json()
        self.assertEqual(st['turn_id'], 'turn-par-1')
        self.assertEqual(st['total'], 4)
        self.assertEqual(st['free_ready'], 4)
        self.assertEqual(st['head_ready_count'], 4)

        cur_res = self.client.post('/api/tts/turn_cursor', headers={'X-Voice-Client': '1'}, json={
            'turn_id': 'turn-par-1', 'cursor': 2,
        })
        self.assertEqual(cur_res.status_code, 200)
        self.assertEqual(cur_res.get_json()['cursor'], 2)
        self.assertEqual(cur_res.get_json()['turn_status']['head_ready_count'], 2)

        # 5. AIMD multiplicative decrease on 429 & additive recovery on consecutive OKs
        module._reset_fish_aimd(4)
        module._record_fish_429()
        self.assertEqual(module._get_fish_aimd_limit(), 2)
        module._record_fish_429()
        self.assertEqual(module._get_fish_aimd_limit(), 1)
        for _ in range(module._FISH_AIMD_RECOVER_STREAK):
            module._record_fish_ok()
        self.assertEqual(module._get_fish_aimd_limit(), 2)
        module._reset_fish_aimd(4)

        # 6. Turn-aware free eviction cleans turns older than keep_turns=2 while preserving paid cache 100%
        k_t1 = '1' * 64
        k_t2 = '2' * 64
        k_t3 = '3' * 64
        k_paid = '9' * 64
        module._store_tts_cache(k_t1, b'FREE-T1-AUDIO', is_paid=False, turn_id='seg-ev-1')
        module._store_tts_cache(k_t2, b'FREE-T2-AUDIO', is_paid=False, turn_id='seg-ev-2')
        module._store_tts_cache(k_paid, b'PAID-D3-AUDIO', is_paid=True, turn_id='seg-ev-1')
        module._store_tts_cache(k_t3, b'FREE-T3-AUDIO', is_paid=False, turn_id='seg-ev-3')
        ev = module.evict_old_free_turns('seg-ev-3', keep_turns=2)
        self.assertGreaterEqual(ev['removed_files'], 1)
        self.assertEqual(module._tts_key_state(k_t1, is_paid=False), 'none', 'Turn 1 free audio must be evicted on Turn 3')
        self.assertEqual(module._tts_key_state(k_t2, is_paid=False), 'ready', 'Turn 2 (prev) free audio must be preserved')
        self.assertEqual(module._tts_key_state(k_t3, is_paid=False), 'ready', 'Turn 3 (curr) free audio must be preserved')
        self.assertEqual(module._tts_key_state(k_paid, is_paid=True), 'ready', 'Paid D3 audio MUST survive turn eviction')

        # 7. /api/tts/cache/clear free clears free only, leaving paid intact; all clears both
        clr_free = self.client.post('/api/tts/cache/clear', headers={'X-Voice-Client': '1'}, json={'scope': 'free'})
        self.assertEqual(clr_free.status_code, 200)
        self.assertEqual(module._tts_key_state(k_t3, is_paid=False), 'none')
        self.assertEqual(module._tts_key_state(k_paid, is_paid=True), 'ready')
        clr_all = self.client.post('/api/tts/cache/clear', headers={'X-Voice-Client': '1'}, json={'scope': 'all'})
        self.assertEqual(clr_all.status_code, 200)
        self.assertEqual(module._tts_key_state(k_paid, is_paid=True), 'none')

    def test_story_service_split_track_paid_locks_and_thought_prewarm(self):
        import story_service as ss
        dispatched = []
        with tempfile.TemporaryDirectory() as td:
            svc = ss.StoryService.__new__(ss.StoryService)
            svc.root = Path(td)
            svc._tts_prewarmer = lambda items: dispatched.extend(items)
            svc._tts_controller = None
            svc._stream_lock = threading.Lock()
            svc._prewarmed_keys = set()

            (svc.root / 'voice_config.json').write_text(json.dumps({
                '__settings__': {
                    'voice_tier': 'drama',
                    'fish_tts_model': 'drama-3',
                    'free_tts_model': 's3-pro-free',
                    'paid_prefetch_mode': 'lookahead_1',
                    'protagonist_voice_enabled': True,
                    'action_voice_mode': 'follow_narrator',
                    'action_voice_scope': 'all',
                },
                '旁白': {'voice': 'fish:narr1', 'tts_model': 's3-pro-free'},
                '徐志北': {'voice': 'fish:protag1', 'tts_model': 's3-pro-free'},
                '徐志北·心声': {'voice': '', 'tts_model': 's3-pro-free'},
                '沈知韫': {'voice': 'fish:shen1', 'tts_model': 'drama-3'},
                '苏婉青': {'voice': 'fish:su1', 'tts_model': 'drama-3'},
            }, ensure_ascii=False), encoding='utf-8')

            msgs = [
                {'kind': 'narration', 'speaker': '', 'text': '夜风吹过窗棂。'},
                {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '过来坐。'},
                {'kind': 'thought', 'speaker': '沈知韫', 'text': '他今天眼神不太一样。'},
                {'kind': 'thought', 'speaker': '苏婉青', 'text': '我还没解锁洞察，绝不能预热！'},
                {'kind': 'thought', 'speaker': '徐志北', 'text': '先试探她的态度。'},
                {'kind': 'action', 'speaker': '沈知韫', 'text': '她推过来一杯热茶。'},
                {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '第二句付费对白。'},
            ]
            # Only 沈知韫 has 被动 >= 1; 苏婉青 has 被动 == 0 (locked)
            bundle = ({'panels': {'沈知韫': {'被动': 1, '体力': 90}, '苏婉青': {'被动': 0, '体力': 90}}}, None, None)

            # A. During streaming on Drama 3: ALL free lines (narration, action, protag thought, unlocked 沈知韫 thought) prewarm immediately;
            #    paid dialogues & locked 苏婉青 thought are strictly excluded!
            with patch.object(ss.ir, 'load_story_prefs', return_value={'voice_playback_enabled': True, 'insight_thoughts_enabled': True}), \
                 patch.object(ss.save_store, 'load_bundle', return_value=bundle):
                svc._trigger_tts_prewarm(msgs, dedup_prefix='turn-split-1', stage='streaming')
            stream_speakers = [(x['kind'], x['speaker']) for x in dispatched]
            self.assertIn(('narration', '旁白'), stream_speakers)
            self.assertIn(('action', '旁白'), stream_speakers)
            self.assertIn(('thought', '徐志北·心声'), stream_speakers)
            self.assertIn(('thought', '沈知韫'), stream_speakers)
            self.assertNotIn(('thought', '苏婉青'), stream_speakers, 'Locked heroine thought MUST NOT prewarm')
            self.assertNotIn(('dialogue', '沈知韫'), stream_speakers, 'Paid dialogue MUST NOT prewarm during streaming')
            self.assertNotIn(('dialogue', '苏婉青'), stream_speakers)
            shen_th = [x for x in dispatched if x['kind'] == 'thought' and x['speaker'] == '沈知韫'][0]
            self.assertEqual(shen_th['tts_model'], 's3-pro-free')
            self.assertEqual(shen_th['emotion'], 'soft')

            # B. On settling (director finished) with lookahead_1: ONLY immediate next paid heroine (沈知韫) prewarms, NOT 苏婉青!
            dispatched.clear()
            with patch.object(ss.ir, 'load_story_prefs', return_value={'voice_playback_enabled': True, 'insight_thoughts_enabled': True}), \
                 patch.object(ss.save_store, 'load_bundle', return_value=bundle):
                svc._trigger_tts_prewarm(msgs, dedup_prefix='turn-split-1', stage='settling', voice_director_pending=False)
            settled_dlgs = [(x['kind'], x['speaker']) for x in dispatched if x['kind'] == 'dialogue']
            self.assertEqual(settled_dlgs, [('dialogue', '沈知韫')], 'lookahead_1 must prewarm strictly 1 immediate paid line')

            # C. When paid_prefetch_mode == 'off': ZERO paid dialogues prewarm even on settling!
            dispatched.clear()
            svc._prewarmed_keys.clear()
            cfg_off = json.loads((svc.root / 'voice_config.json').read_text(encoding='utf-8'))
            cfg_off['__settings__']['paid_prefetch_mode'] = 'off'
            (svc.root / 'voice_config.json').write_text(json.dumps(cfg_off, ensure_ascii=False), encoding='utf-8')
            with patch.object(ss.ir, 'load_story_prefs', return_value={'voice_playback_enabled': True, 'insight_thoughts_enabled': True}), \
                 patch.object(ss.save_store, 'load_bundle', return_value=bundle):
                svc._trigger_tts_prewarm(msgs, dedup_prefix='turn-split-off', stage='settling', voice_director_pending=False)
            self.assertEqual([x for x in dispatched if x['kind'] == 'dialogue'], [], 'paid_prefetch_mode=off must schedule 0 paid lines')

    def test_audio_validation_prewarm_retry_paid_zero_retry_and_full_curtain_gate(self):
        # 1. Pure ID3-only 26B packet, truncated bytes, and corrupt disk cache are strictly rejected & cleaned
        id3_only_26 = b'ID3\x04\x00\x00\x00\x00\x00\x10' + b'\x00' * 16
        ok_id3, _, reason_id3 = module._validate_audio_bytes(id3_only_26, 'mp3')
        self.assertFalse(ok_id3)
        self.assertEqual(reason_id3, 'id3_only_no_frames')
        ok_mp3, dur_mp3, _ = module._validate_audio_bytes(_make_valid_mp3(b'good', frames=3), 'mp3')
        self.assertTrue(ok_mp3)
        self.assertGreater(dur_mp3, 40.0)
        # Valid & invalid WAV / Opus checks
        pcm_data = b'\x00\x00' * 2205  # 50ms 44.1kHz mono 16-bit
        wav_fmt = (1).to_bytes(2, 'little') + (1).to_bytes(2, 'little') + (44100).to_bytes(4, 'little') + (88200).to_bytes(4, 'little') + (2).to_bytes(2, 'little') + (16).to_bytes(2, 'little')
        wav_ok = b'RIFF' + (36 + len(pcm_data)).to_bytes(4, 'little') + b'WAVEfmt ' + (16).to_bytes(4, 'little') + wav_fmt + b'data' + len(pcm_data).to_bytes(4, 'little') + pcm_data
        wav_stream_csize0 = b'RIFF' + (0).to_bytes(4, 'little') + b'WAVEfmt ' + (16).to_bytes(4, 'little') + wav_fmt + b'data' + (0).to_bytes(4, 'little') + pcm_data
        self.assertTrue(module._validate_audio_bytes(wav_ok, 'wav')[0])
        self.assertTrue(module._validate_audio_bytes(wav_stream_csize0, 'wav')[0], 'Streaming WAV with data csize==0 must be accepted')
        self.assertFalse(module._validate_audio_bytes(b'RIFF\x24\x00\x00\x00WAVEfmt ', 'wav')[0])
        opus_header_only_2pages = b'OggS' + b'\x00' * 24 + b'OpusHead' + b'\x00' * 20 + b'OggS' + b'\x00' * 24 + b'OpusTags' + b'\x00' * 200
        opus_valid_3pages = opus_header_only_2pages + b'OggS' + b'\x00' * 80
        self.assertFalse(module._validate_audio_bytes(opus_header_only_2pages, 'opus')[0], 'Header-only 2-page Opus must be rejected')
        self.assertTrue(module._validate_audio_bytes(opus_valid_3pages, 'opus')[0], '3-page Ogg/Opus must be accepted')
        self.assertFalse(module._validate_audio_bytes(b'not-ogg', 'opus')[0])

        class BadId3Resp:
            status_code = 200
            headers = {'Content-Type': 'audio/mpeg'}
            def iter_content(self, chunk_size=4096):
                yield id3_only_26
            def close(self):
                pass

        with patch.object(module, '_fish_http_post', return_value=BadId3Resp()):
            r_bad = self.client.post('/api/tts', json={'text': '纯ID3残包测试。', 'speaker': '旁白'})
            self.assertEqual(r_bad.status_code, 502)
            self.assertEqual(r_bad.get_json().get('error_code'), 'invalid_audio')
            self.assertEqual(len(module.TTS_CACHE), 0, 'Invalid audio MUST never enter memory cache')

        # Corrupt disk cache file is auto-deleted on read/state check
        corrupt_key = 'c' * 64
        corrupt_path = Path(module._disk_cache_path(corrupt_key, 'free'))
        corrupt_path.parent.mkdir(parents=True, exist_ok=True)
        corrupt_path.write_bytes(id3_only_26)
        self.assertEqual(module._tts_key_state(corrupt_key, is_paid=False, audio_fmt='mp3'), 'none')
        self.assertFalse(corrupt_path.exists(), 'Corrupt disk cache must be unlinked automatically')

        # 2. Free prewarm auto-retries transient timeout up to 2 times without dropping AIMD concurrency;
        #    slot_busy deferral requeues cleanly (zero zombie pending); heroine insight thought does not block curtain
        module.clear_prewarm_queue()
        module._reset_fish_aimd(4)
        attempts_by_text = {}
        ok_mp3_bytes = _make_valid_mp3(b'retry-ok', frames=3)

        def flaky_free_fish(payload, tts_model, on_chunk=None, **_kwargs):
            txt = payload['text']
            attempts_by_text[txt] = attempts_by_text.get(txt, 0) + 1
            if '重试恢复句' in txt and attempts_by_text[txt] < 3:
                raise module.TtsError('read timeout', 504, error_code='timeout', error_stage='upstream_timeout')
            if '洞察心声失败句' in txt:
                raise module.TtsError('read timeout', 504, error_code='timeout', error_stage='upstream_timeout')
            if on_chunk:
                on_chunk(ok_mp3_bytes)
            return ok_mp3_bytes

        with patch.object(module, '_fish_audio', side_effect=flaky_free_fish), \
             patch.object(module, '_PREWARM_RETRY_BACKOFFS', (0.05, 0.05)):
            pf = self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'turn_id': 'turn-retry-ok',
                'cursor': 0,
                'seal_plan': True,
                'items': [
                    {'text': '主线稳句。', 'speaker': '旁白', 'seq_index': 0, 'priority': 1, 'kind': 'narration', 'curtain_required': True},
                    {'text': '重试恢复句。', 'speaker': '动作', 'seq_index': 1, 'priority': 1, 'kind': 'action', 'curtain_required': True},
                    {'text': '洞察心声失败句。', 'speaker': '沈知韫', 'seq_index': 2, 'priority': 3, 'kind': 'thought', 'tts_model': 's3-pro-free', 'curtain_required': False},
                ],
            })
            self.assertEqual(pf.status_code, 202)
            deadline = time.monotonic() + 5.0
            final_st = None
            while time.monotonic() < deadline:
                final_st = self.client.get('/api/tts/turn_status?turn_id=turn-retry-ok').get_json()
                if final_st.get('all_verified_ready') and final_st.get('failed', 0) >= 1:
                    break
                time.sleep(0.05)
            self.assertIsNotNone(final_st)
            self.assertTrue(final_st['all_verified_ready'], f'Main lines should succeed & ignore heroine thought: {final_st}')
            self.assertEqual(final_st['required_total'], 2)
            self.assertEqual(final_st['verified_ready'], 2)
            self.assertEqual(final_st['remaining'], 0)
            self.assertEqual(final_st['required_failed'], 0)
            self.assertEqual(final_st['pending'], 0, 'No zombie pending allowed')
            self.assertEqual(attempts_by_text.get('重试恢复句。'), 3, 'Free line should retry twice (3 total attempts)')
            self.assertEqual(module._get_fish_aimd_limit(), 4, 'Timeouts MUST NOT lower AIMD concurrency (429 only)')

        # 2b. Non-failure skip_slot_busy requeues instead of leaving zombie pending
        module.clear_prewarm_queue()
        orig_cached = module._cached_tts
        busy_once = {'done': False}

        def busy_first_cached(key, producer, **kw):
            if kw.get('is_prefetch') and not busy_once['done']:
                busy_once['done'] = True
                if isinstance(kw.get('meta_out'), dict):
                    kw['meta_out']['cache_hit'] = 'skip_slot_busy'
                return None
            return orig_cached(key, producer, **kw)

        with patch.object(module, '_cached_tts', side_effect=busy_first_cached), \
             patch.object(module, '_fish_audio', return_value=ok_mp3_bytes):
            self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'turn_id': 'turn-slot-defer',
                'seal_plan': True,
                'items': [{'text': '忙槽重入队验证。', 'speaker': '旁白', 'seq_index': 0, 'kind': 'narration'}],
            })
            deadline = time.monotonic() + 5.0
            st_defer = None
            while time.monotonic() < deadline:
                st_defer = self.client.get('/api/tts/turn_status?turn_id=turn-slot-defer').get_json()
                if st_defer.get('all_verified_ready'):
                    break
                time.sleep(0.08)
            self.assertTrue(st_defer and st_defer['all_verified_ready'], f'skip_slot_busy must requeue cleanly: {st_defer}')
            self.assertEqual(st_defer['pending'], 0)

        # 3. Paid model timeout has ZERO auto-retry (max_retries=0) and turn_retry_failed skips paid timeout (no double billing)
        module.clear_prewarm_queue()
        paid_calls = []
        def paid_timeout_fish(payload, tts_model, **_kwargs):
            paid_calls.append((tts_model, payload['text']))
            raise module.TtsError('paid timeout', 504, error_code='timeout', error_stage='upstream_timeout')

        with patch.object(module, '_fish_audio', side_effect=paid_timeout_fish), \
             patch.object(module, '_PREWARM_RETRY_BACKOFFS', (0.05, 0.05)):
            self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'turn_id': 'turn-paid-timeout',
                'seal_plan': True,
                'items': [{'text': '付费台词超时零重发。', 'speaker': '沈知韫', 'voice': 'fish:shen-id', 'tts_model': 'drama-3', 'seq_index': 0, 'kind': 'dialogue'}],
            })
            deadline = time.monotonic() + 3.0
            st_paid = None
            while time.monotonic() < deadline:
                st_paid = self.client.get('/api/tts/turn_status?turn_id=turn-paid-timeout').get_json()
                if st_paid.get('curtain_failed_terminal'):
                    break
                time.sleep(0.05)
            time.sleep(0.15)
            self.assertTrue(st_paid and st_paid['curtain_failed_terminal'])
            self.assertFalse(st_paid['all_verified_ready'])
            self.assertEqual(len(paid_calls), 1, 'Paid timeout MUST NEVER auto-retry')
            # CSRF guard on /api/tts/turn_retry_failed
            self.assertEqual(self.client.post('/api/tts/turn_retry_failed', json={'turn_id': 'turn-paid-timeout'}).status_code, 403)
            r_paid_retry = self.client.post('/api/tts/turn_retry_failed', headers={'X-Voice-Client': '1'}, json={'turn_id': 'turn-paid-timeout'})
            self.assertEqual(r_paid_retry.status_code, 200)
            body_pr = r_paid_retry.get_json()
            self.assertEqual(body_pr['retried'], 0)
            self.assertEqual(body_pr['skipped_paid_timeout'], 1)
            self.assertEqual(len(paid_calls), 1, 'Manual batch retry must not re-bill timed-out paid line')

        # 4. POST /api/tts/turn_retry_failed re-fetches ONLY failed free lines (0 extra calls for already-ready lines)
        module.clear_prewarm_queue()
        selective_calls = []
        fail_flag = {'fail_line2': True}

        def selective_fish(payload, tts_model, on_chunk=None, **_kwargs):
            txt = payload['text']
            selective_calls.append(txt)
            if '待补救失败句' in txt and fail_flag['fail_line2']:
                raise module.TtsError('upstream timeout', 504, error_code='timeout', error_stage='upstream_timeout')
            if on_chunk:
                on_chunk(ok_mp3_bytes)
            return ok_mp3_bytes

        with patch.object(module, '_fish_audio', side_effect=selective_fish), \
             patch.object(module, '_PREWARM_RETRY_BACKOFFS', (0.04, 0.04)):
            self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'turn_id': 'turn-partial-fail',
                'seal_plan': True,
                'items': [
                    {'text': '已就绪一。', 'speaker': '旁白', 'seq_index': 0, 'kind': 'narration'},
                    {'text': '已就绪二。', 'speaker': '动作', 'seq_index': 1, 'kind': 'action'},
                    {'text': '待补救失败句。', 'speaker': '旁白', 'seq_index': 2, 'kind': 'narration'},
                ],
            })
            deadline = time.monotonic() + 4.0
            st_pf = None
            while time.monotonic() < deadline:
                st_pf = self.client.get('/api/tts/turn_status?turn_id=turn-partial-fail').get_json()
                if st_pf.get('curtain_failed_terminal') and st_pf.get('verified_ready') == 2:
                    break
                time.sleep(0.05)
            self.assertTrue(st_pf and st_pf['curtain_failed_terminal'])
            self.assertFalse(st_pf['all_verified_ready'])
            self.assertEqual(st_pf['remaining'], 1)
            self.assertEqual(st_pf['required_failed'], 1)

            # Now recover only the failed line
            calls_before = list(selective_calls)
            fail_flag['fail_line2'] = False
            r_retry = self.client.post('/api/tts/turn_retry_failed', headers={'X-Voice-Client': '1'}, json={'turn_id': 'turn-partial-fail'})
            self.assertEqual(r_retry.status_code, 200)
            self.assertEqual(r_retry.get_json()['retried'], 1)
            deadline = time.monotonic() + 4.0
            st_after = None
            while time.monotonic() < deadline:
                st_after = self.client.get('/api/tts/turn_status?turn_id=turn-partial-fail').get_json()
                if st_after.get('all_verified_ready'):
                    break
                time.sleep(0.05)
            self.assertTrue(st_after and st_after['all_verified_ready'])
            self.assertEqual(st_after['verified_ready'], 3)
            self.assertEqual(st_after['remaining'], 0)
            new_calls = selective_calls[len(calls_before):]
            self.assertEqual(new_calls, ['待补救失败句。'], 'turn_retry_failed must ONLY call upstream for the failed line')

        # 5. Adversarial regression checks:
        #    (a) unsealed plan never returns all_verified_ready=True;
        #    (b) seal_plan=True prunes stale streaming draft keys & their failures;
        #    (c) _PREWARM_ACTIVE_COUNTS eliminates false dropped_from_queue / duplicate enqueue during worker gap;
        #    (d) clear_prewarm_queue blocks orphaned worker requeue;
        #    (e) paid queue_overflow / slot_starved are safe for manual retry;
        #    (f) _cached_tts distinguishes skip_inflight vs skip_cached.
        module.clear_prewarm_queue()
        with patch.object(module, '_fish_audio', return_value=ok_mp3_bytes):
            # Unsealed draft turn with 1 ready item must NOT claim all_verified_ready=True
            self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'turn_id': 'turn-draft-prune',
                'seal_plan': False,
                'items': [{'text': '草稿旧句。', 'speaker': '旁白', 'seq_index': 0, 'kind': 'narration'}],
            })
            deadline = time.monotonic() + 3.0
            st_draft = None
            while time.monotonic() < deadline:
                st_draft = self.client.get('/api/tts/turn_status?turn_id=turn-draft-prune').get_json()
                if st_draft.get('verified_ready') == 1:
                    break
                time.sleep(0.05)
            self.assertEqual(st_draft['verified_ready'], 1)
            self.assertFalse(st_draft['plan_sealed'])
            self.assertFalse(st_draft['all_verified_ready'], 'Unsealed turn MUST NOT report all_verified_ready=True')

            # Inject a stale failed draft key, then seal with committed final text -> stale draft pruned!
            with module._PREWARM_QUEUE_COND:
                p_dp = module._TURN_PLANS['turn-draft-prune']
                p_dp['failed_keys']['stale-draft-key'] = {'error_code': 'timeout', 'error_detail': 'draft', 'attempts': 3}
            self.client.post('/api/tts/prefetch', headers={'X-Voice-Client': '1'}, json={
                'turn_id': 'turn-draft-prune',
                'seal_plan': True,
                'items': [{'text': '定稿新句。', 'speaker': '旁白', 'seq_index': 0, 'kind': 'narration'}],
            })
            deadline = time.monotonic() + 3.0
            st_sealed = None
            while time.monotonic() < deadline:
                st_sealed = self.client.get('/api/tts/turn_status?turn_id=turn-draft-prune').get_json()
                if st_sealed.get('all_verified_ready'):
                    break
                time.sleep(0.05)
            self.assertTrue(st_sealed and st_sealed['all_verified_ready'], f'Sealed turn must prune stale drafts: {st_sealed}')
            self.assertEqual(st_sealed['required_total'], 1, 'Stale draft line must be pruned on seal_plan=True')
            self.assertEqual(st_sealed['failed'], 0)

        # (c) Active worker gap: key in _PREWARM_ACTIVE_COUNTS reports inflight (not dropped_from_queue) & blocks dup enqueue
        module.clear_prewarm_queue()
        job_gap = module._prepare_tts_job({'text': '活跃间隙防误判句。', 'speaker': '旁白'})
        gap_key = job_gap['key']
        with module._PREWARM_QUEUE_COND:
            module._TURN_PLANS['turn-gap'] = {
                'turn_id': 'turn-gap',
                'cursor': 0,
                'items': [{
                    'key': gap_key, 'idx': 0, 'priority': 1, 'kind': 'narration',
                    'speaker': '旁白', 'is_paid': False, 'audio_fmt': 'mp3',
                    'curtain_required': True, 'job_spec': job_gap,
                }],
                'failed_keys': {},
                'retrying_keys': {},
                'plan_sealed': True,
            }
            module._PREWARM_ACTIVE_COUNTS[gap_key] = 1
        try:
            st_gap = module.get_turn_tts_status('turn-gap')
            self.assertEqual(st_gap['inflight'], 1, f'Active worker key must report inflight, not dropped_from_queue: {st_gap}')
            self.assertEqual(st_gap['failed'], 0)
            self.assertFalse(st_gap['curtain_failed_terminal'])
            dup_sched = module.prewarm_tts_items(
                [{'text': '活跃间隙防误判句。', 'speaker': '旁白', 'seq_index': 0}],
                turn_id='turn-gap',
                seal_plan=True,
            )
            self.assertEqual(dup_sched, 0, 'Active worker key must NOT be duplicate-enqueued')
        finally:
            with module._PREWARM_QUEUE_COND:
                module._PREWARM_ACTIVE_COUNTS.pop(gap_key, None)

        # (d) Orphaned active worker does NOT requeue after clear_prewarm_queue()
        module.clear_prewarm_queue()
        orphan_job = dict(job_gap)
        orphan_job['turn_id'] = 'turn-discarded'
        self.assertFalse(
            module._requeue_or_fail_prewarm_job(orphan_job, is_failure=True, error_code='timeout'),
            'Discarded turn job must not requeue after clear_prewarm_queue()',
        )
        self.assertEqual(len(module._PREWARM_DEQUE), 0)

        # (e) Paid queue_overflow / slot_starved are safe for manual retry
        self.assertIn('queue_overflow', module._SAFE_MANUAL_PAID_RETRY_ERRORS)
        self.assertIn('slot_starved', module._SAFE_MANUAL_PAID_RETRY_ERRORS)

        # (f) _cached_tts reports skip_inflight when key is currently inflight (not skip_cached)
        inflight_meta = {}
        with module.TTS_STATE_LOCK:
            module.TTS_INFLIGHT[gap_key] = module._InflightTtsJob(is_prefetch=False, is_paid=False)
        try:
            module._cached_tts(gap_key, lambda: ok_mp3_bytes, is_prefetch=True, meta_out=inflight_meta, audio_fmt='mp3')
            self.assertEqual(inflight_meta.get('cache_hit'), 'skip_inflight')
        finally:
            with module.TTS_STATE_LOCK:
                module.TTS_INFLIGHT.pop(gap_key, None)

        module.clear_prewarm_queue()


if __name__ == '__main__':
    protected = ['voice_config.json', 'data.json', '存档/全局记忆库.txt', 'injection_core.py']
    before = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in protected}
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(VoiceServiceChecks)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    after = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in protected}
    assert before == after, '受保护文件发生变化'
    print('受保护文件 SHA-256 一致；外部语音调用：0')
    raise SystemExit(0 if result.wasSuccessful() else 1)

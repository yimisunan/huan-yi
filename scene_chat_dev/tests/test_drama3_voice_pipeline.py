"""Drama 3 & S2.1 voice expressivity overhaul unit tests (stdlib unittest, zero live network calls)."""
import copy
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SOURCE = ROOT / '语音运行.py'
voice_mod = types.ModuleType('voice_runtime_drama3_test')
voice_mod.__file__ = str(SOURCE)
exec(compile(SOURCE.read_text(encoding='utf-8'), str(SOURCE), 'exec'), voice_mod.__dict__)
voice_mod.FISH_API_KEY = 'test-key-placeholder'


def _make_valid_mp3(tag=b'ok', frames=3):
    raw_tag = tag if isinstance(tag, (bytes, bytearray)) else str(tag).encode('utf-8')
    frame = b'\xff\xfb\x90\x00' + raw_tag[:32].ljust(32, b'\x00') + b'\x00' * (417 - 36)
    return frame * max(2, int(frames))

import story_service as ss
import 存档开局随机盲盒 as blind_box


class TestDrama3VoicePipeline(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='drama3-unit-')
        self.tmpdir = Path(self.temp.name)
        self.old_cfg = voice_mod.CONFIG_FILE
        self.old_disk = voice_mod.TTS_DISK_CACHE_DIR
        voice_mod.CONFIG_FILE = str(self.tmpdir / 'voice_config.json')
        voice_mod.TTS_DISK_CACHE_DIR = str(self.tmpdir / 'tts_audio')
        self.cfg = copy.deepcopy(voice_mod.default_config)
        for hero, vid in (('沈知韫', 'fish:shen-id'), ('苏婉青', 'fish:su-id'), ('徐念薇', 'fish:wei-id')):
            self.cfg[hero]['voice'] = vid
        Path(voice_mod.CONFIG_FILE).write_text(json.dumps(self.cfg, ensure_ascii=False), encoding='utf-8')
        with voice_mod.TTS_STATE_LOCK:
            voice_mod.TTS_CACHE.clear()
            voice_mod.TTS_CACHE_PAID_KEYS.clear()
            voice_mod.TTS_INFLIGHT.clear()
            voice_mod.TTS_CACHE_BYTES = 0
        voice_mod._record_fish_ok()
        self.client = voice_mod.app.test_client()
        self.net_guard = patch.object(voice_mod.requests, 'post', side_effect=AssertionError('禁止真实网络请求'))
        self.net_guard.start()

    def tearDown(self):
        self.net_guard.stop()
        voice_mod.CONFIG_FILE = self.old_cfg
        voice_mod.TTS_DISK_CACHE_DIR = self.old_disk
        voice_mod._record_fish_ok()
        self.temp.cleanup()

    def test_drama3_vs_s2_payload_liberation_for_all_three_heroines(self):
        # Switch tier to drama -> verify per-role Drama 3 profiles & clean payload without no-op fields
        r_tier = self.client.post('/api/voice_tier', headers={'X-Voice-Client': '1'}, json={'tier': 'drama'})
        self.assertEqual(r_tier.status_code, 200)
        captured = []

        def fake_fish(payload, tts_model, **_kwargs):
            captured.append((tts_model, dict(payload)))
            return _make_valid_mp3(b'drama3')

        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish):
            for hero, exp_temp, exp_top_p, exp_speed in (
                ('沈知韫', 0.94, 0.90, 1.00),
                ('苏婉青', 0.98, 0.93, 1.00),
                ('徐念薇', 0.92, 0.88, 1.02),
            ):
                res = self.client.post('/api/tts', json={'text': '[dry amusement] 外头风大，先坐下喝口热茶歇会儿吧。', 'speaker': hero})
                self.assertEqual(res.status_code, 200)
                model, payload = captured[-1]
                self.assertEqual(model, 'drama-3')
                self.assertEqual(payload['temperature'], exp_temp)
                self.assertEqual(payload['top_p'], exp_top_p)
                self.assertEqual(payload['prosody']['speed'], exp_speed)
                self.assertEqual(payload['prosody']['volume'], 0.0)
                self.assertFalse(payload['prosody']['normalize_loudness'])
                self.assertEqual(payload['latency'], 'normal')
                for forbidden in (
                    'chunk_length', 'min_chunk_length', 'condition_on_previous_chunks',
                    'early_stop_threshold', 'repetition_penalty', 'features',
                ):
                    self.assertNotIn(forbidden, payload, f'{hero} drama-3 must omit {forbidden}')

        # Switch back to free -> verify S2_ROLE_PROFILES & quality-guard restored for S2.1
        r_free = self.client.post('/api/voice_tier', headers={'X-Voice-Client': '1'}, json={'tier': 'free'})
        self.assertEqual(r_free.status_code, 200)
        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish):
            res = self.client.post('/api/tts', json={'text': '[warm teasing] 喝口茶。', 'speaker': '苏婉青'})
            self.assertEqual(res.status_code, 200)
            model, payload = captured[-1]
            self.assertEqual(model, 's3-pro-free')
            self.assertEqual(payload['temperature'], 0.84)
            self.assertEqual(payload['top_p'], 0.87)
            self.assertNotIn('speed', payload['prosody'])  # Fish 免费模型拒绝 prosody.speed
            self.assertEqual(payload.get('features'), ['quality-guard'])
            self.assertIn('chunk_length', payload)

    def test_subtext_directing_context_hint_and_phase2_voice_script_hook(self):
        captured = []

        def fake_fish(payload, tts_model, **_kwargs):
            captured.append((tts_model, dict(payload)))
            return _make_valid_mp3(b'subtext')

        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish):
            # 1. Drama 3 strips ｛surface｜subtext｝ without leaking raw Chinese subtext or 'hiding:' into brackets
            raw = '[soft, flustered] ｛哥，你别误会｜其实怕他看出手抖｝，我先回屋了。'
            res_d3 = self.client.post('/api/tts', json={'text': raw, 'voice': 'fish:su-id', 'tts_model': 'drama-3'})
            self.assertEqual(res_d3.status_code, 200)
            p_d3 = captured[-1][1]['text']
            self.assertNotIn('hiding:', p_d3)
            self.assertNotIn('其实怕他看出手抖', p_d3)
            self.assertIn('哥，你别误会，我先回屋了。', p_d3)
            self.assertNotIn('｛', p_d3)
            self.assertNotIn('｜', p_d3)

            res_d3_bare = self.client.post('/api/tts', json={
                'text': '｛真没事｜其实紧张极了｝，先喝茶。',
                'voice': 'fish:su-id',
                'tts_model': 'drama-3',
            })
            self.assertEqual(res_d3_bare.status_code, 200)
            self.assertIn('[slightly flustered]', captured[-1][1]['text'])
            self.assertNotIn('hiding:', captured[-1][1]['text'])
            self.assertNotIn('其实紧张极了', captured[-1][1]['text'])

            # 2. S2.1 speaks surface text only (never leaks subtext into spoken audio)
            res_s2 = self.client.post('/api/tts', json={'text': raw, 'voice': 'fish:su-id', 'tts_model': 's2.1-pro-free'})
            self.assertEqual(res_s2.status_code, 200)
            p_s2 = captured[-1][1]['text']
            self.assertNotIn('其实怕他看出手抖', p_s2)
            self.assertIn('哥，你别误会', p_s2)

            # 3. Phase 2 voice_script takes precedence over display text when supplied
            res_vs = self.client.post('/api/tts', json={
                'text': '画面显示用的干净台词。',
                'voice_script': '[sharp, biting] 专门给声优的独立剧本。[pause] 听懂了？',
                'voice': 'fish:wei-id',
                'tts_model': 'drama-3',
            })
            self.assertEqual(res_vs.status_code, 200)
            self.assertIn('专门给声优的独立剧本', captured[-1][1]['text'])
            self.assertNotIn('画面显示用的干净台词', captured[-1][1]['text'])

            # 4. context_hint uses safe ASCII vocal-cue whitelist; pure physical actions stay clean; subtext_hint is ignored
            res_hint = self.client.post('/api/tts', json={
                'text': '别站门口吹风。',
                'context_hint': '她轻叹一声，眼尾带着一丝倦后的柔和',
                'subtext_hint': '华东那块地皮的并购底价我上周就让法务锁死了',
                'voice': 'fish:shen-id',
                'tts_model': 'drama-3',
            })
            self.assertEqual(res_hint.status_code, 200)
            self.assertTrue(captured[-1][1]['text'].startswith('[faintly weary, soft gentle tone] '))
            self.assertNotIn('华东那块地皮', captured[-1][1]['text'])
            self.assertNotIn('她轻叹一声', captured[-1][1]['text'])

            res_phys = self.client.post('/api/tts', json={
                'text': '别站门口吹风。',
                'context_hint': '她侧身让开半步，指尖摩挲着茶杯',
                'voice': 'fish:shen-id',
                'tts_model': 'drama-3',
            })
            self.assertEqual(res_phys.status_code, 200)
            self.assertEqual(captured[-1][1]['text'], '别站门口吹风。')

        # Edge also strips subtext cleanly
        with patch.object(voice_mod, '_edge_audio', return_value=_make_valid_mp3(b'edge-clean')) as mock_edge:
            res_edge = self.client.post('/api/tts', json={'text': raw, 'voice': 'edge:zh-CN-XiaoxiaoNeural'})
            self.assertEqual(res_edge.status_code, 200)
            self.assertEqual(mock_edge.call_args.args[0], '哥，你别误会，我先回屋了。')

    def test_retake_bypasses_and_overwrites_memory_and_disk_cache(self):
        take_one = _make_valid_mp3(b'take-one')
        take_two = _make_valid_mp3(b'take-two')
        takes = iter([take_one, take_two])

        def fake_fish(_payload, _model, **_kwargs):
            return next(takes)

        req = {'text': '[cool irony] 重录验证。', 'voice': 'fish:shen-id', 'tts_model': 'drama-3'}
        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish):
            r1 = self.client.post('/api/tts', json=req)
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r1.data, take_one)
            # Second normal call hits cache
            r1_hit = self.client.post('/api/tts', json=req)
            self.assertEqual(r1_hit.data, take_one)
            # Retake forces fresh synthesis & overwrites cache
            r2 = self.client.post('/api/tts', json={**req, 'retake': True})
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.headers.get('X-TTS-Retake'), '1')
            self.assertEqual(r2.data, take_two)
            # Subsequent normal call gets take-two from memory
            r2_mem = self.client.post('/api/tts', json=req)
            self.assertEqual(r2_mem.data, take_two)
            # Clear memory -> disk cache must also hold take-two
            with voice_mod.TTS_STATE_LOCK:
                voice_mod.TTS_CACHE.clear()
                voice_mod.TTS_CACHE_BYTES = 0
            r2_disk = self.client.post('/api/tts', json=req)
            self.assertEqual(r2_disk.data, take_two)

    def test_s2_degradation_and_chinese_antonym_safety(self):
        # [pause] -> [break], [long pause] -> [long-break], <forceful> -> [firm tone]
        degraded = voice_mod._degrade_drama3_for_s2(
            '[sharp, amused] 话说到这份上。[pause] <forceful>够了。</forceful>[long pause] 滚吧。'
        )
        self.assertIn('[break]', degraded)
        self.assertIn('[long-break]', degraded)
        self.assertIn('[firm tone] 够了。', degraded)
        self.assertNotIn('[pause]', degraded)

        # Pure English passes untouched; mixed & negation phrases never collide with low restrained voice
        norm_en = voice_mod._normalize_s2_chinese_aliases('[warm teasing, small laugh] 别躲了。')
        self.assertEqual(norm_en, '[warm teasing, small laugh] 别躲了。')

        norm_antonym = voice_mod._normalize_s2_chinese_aliases('[声音发涩破音，克制不住抖了一下] 别逼我。')
        self.assertNotIn('low restrained voice', norm_antonym)
        self.assertIn('voice cracking', norm_antonym)

        norm_mixed = voice_mod._normalize_s2_chinese_aliases('[icy authority, 压低声音] 过来。')
        self.assertIn('icy authority', norm_mixed)
        self.assertIn('hushed low voice', norm_mixed)

    def test_voice_design_endpoint_csrf_validation_and_proxy(self):
        self.assertEqual(
            self.client.post('/api/voice_design', json={'description': 'Warm alto', 'text': '你好，请进。'}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post('/api/voice_design', headers={'X-Voice-Client': '1'}, json={'description': '短', 'text': '短'}).status_code,
            400,
        )
        seen = []

        class FakeResp:
            status_code = 200
            def json(self):
                return {'candidates': [
                    {'id': 'cand-a', 'index': 0, 'audio_base64': 'UklGRAAA', 'sample_rate': 44100, 'duration_ms': 3800},
                ]}

        def fake_http_post(url, json=None, headers=None, timeout=None):
            seen.append((url, json, headers, timeout))
            return FakeResp()

        with patch.object(voice_mod, '_fish_http_post', side_effect=fake_http_post):
            res = self.client.post('/api/voice_design', headers={'X-Voice-Client': '1'}, json={
                'description': 'Crisp 24yo Chinese heiress voice, sharp wit with fragile tremor underneath',
                'text': '这事我管定了，你别插手。',
                'count': 4,
                'temperature': 0.92,
            })
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body['status'], 'success')
        self.assertEqual(body['count'], 1)
        self.assertEqual(body['candidates'][0]['id'], 'cand-a')
        self.assertTrue(seen[0][0].endswith('/v1/voice-design'))
        self.assertEqual(seen[0][2]['model'], 'voice-design-1')
        self.assertEqual(seen[0][1]['count'], 4)

    def test_utf8_byte_efficiency_and_trimmed_phoneme_map(self):
        # Trimmed phoneme map must keep 沈知韫/徐承邺 but NOT inflate 董事长/徐家主宅
        phoneme_text = voice_mod._apply_fish_phonemes('董事长今天在徐家主宅见了沈知韫和徐承邺。')
        self.assertIn('沈知<|phoneme_start|>', phoneme_text)
        self.assertIn('徐承<|phoneme_start|>', phoneme_text)
        self.assertNotIn('董<|phoneme_start|>', phoneme_text)
        self.assertNotIn('主<|phoneme_start|>', phoneme_text)

        # Concise English cue costs fewer UTF-8 bytes than verbose Chinese director paragraph
        new_line = '[dry amusement] 董事长今天不在徐家主宅。[pause] 你找错人了。'
        old_line = '[强压着倦意，声音稳而微冷，带着上位者的克制] 董事长今天不在徐家主宅。[break] 你找错人了。'
        self.assertLess(
            len(voice_mod._apply_fish_phonemes(new_line).encode('utf-8')),
            len(old_line.encode('utf-8')),
        )

    def test_opening_blind_box_lines_clean_of_legacy_break_and_flat_tags(self):
        banned = ('[break]', '[低声克制]', '[清冷平淡]', '[声音轻柔]', '[沉稳从容]')
        self.assertGreaterEqual(len(blind_box.OPENING_LINES), 10)
        for key, line in blind_box.OPENING_LINES.items():
            for bad in banned:
                self.assertNotIn(bad, line, f'OPENING_LINES[{key}] must not contain legacy tag {bad}')

    def test_story_service_prewarm_prosody_and_adjacent_action_hint(self):
        svc = ss.StoryService.__new__(ss.StoryService)
        # 1. Explicit peak tag boosts expressive_boost to 0.08 WITHOUT crushing speed; plain text stays calm (no room-level desire override)
        self.assertEqual(
            svc._compute_prewarm_prosody('别再逼我了。', '苏婉青', {'panels': {'苏婉青': {'欲望': 90, '体力': 60}}}),
            {},
        )
        self.assertEqual(
            svc._compute_prewarm_prosody('[shaky breath] 停下来……', '徐念薇', {'panels': {'徐念薇': {'体力': 80}}}),
            {'expressive_boost': 0.08},
        )
        # 2. Moderate tension boosts expressive_boost to 0.04 WITHOUT speed_scale
        self.assertEqual(
            svc._compute_prewarm_prosody('[icy, sarcastic] 你倒是敢说。', '沈知韫', {'panels': {'沈知韫': {'体力': 90}}}),
            {'expressive_boost': 0.04},
        )
        # 3. Exhaustion (stam <= 15) is the only path applying speed_scale 0.95
        self.assertEqual(
            svc._compute_prewarm_prosody('好累。', '苏婉青', {'panels': {'苏婉青': {'体力': 15}}}),
            {'speed_scale': 0.95, 'expressive_boost': 0.08},
        )
        # 4. Adjacent same-speaker action yields cleaned context_hint; different speaker stops scan
        msgs = [
            {'kind': 'action', 'speaker': '沈知韫', 'text': '她把签字笔轻轻扣在文件夹上。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '说完了？'},
            {'kind': 'action', 'speaker': '徐志北', 'text': '他往后退了半步。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '站住。'},
        ]
        self.assertEqual(ss.StoryService._find_adjacent_action_hint(msgs, 1, '沈知韫'), '她把签字笔轻轻扣在文件夹上。')
        self.assertEqual(ss.StoryService._find_adjacent_action_hint(msgs, 3, '沈知韫'), '')

    def test_intimate_vocal_continuity_s2_quality_guard_and_four_tier_parity(self):
        captured = []

        def fake_fish(payload, tts_model, **_kwargs):
            captured.append((tts_model, dict(payload)))
            return _make_valid_mp3(b'intimate')

        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish):
            # 1. Seg 5 [9]: <fast> inside intimate/gasping line must NOT wipe [choked up] into crisp [speaking fast]
            r1 = self.client.post('/api/tts', json={
                'text': '[sharp gasp] 嘶——[choked up] <fast>别动。</fast>',
                'speaker': '沈知韫',
                'tts_model': 's2.1-pro-free',
                'intimate_level': 1,
            })
            self.assertEqual(r1.status_code, 200)
            p1 = captured[-1][1]
            self.assertIn('[hurried, breathless] 别动。', p1['text'])
            self.assertNotIn('[speaking fast]', p1['text'])
            self.assertNotIn('features', p1, 'S2.1 intimate line must release quality-guard')

            # 2. Seg 6 [5]: follow-up clause after period must carry continuity cue instead of snapping to neutral
            r2 = self.client.post('/api/tts', json={
                'text': '[muffled, breaking] 嗯——[gasp] [voice cracking] 出去。出、去……',
                'speaker': '沈知韫',
                'tts_model': 's2.1-pro-free',
                'intimate_level': 2,
            })
            self.assertEqual(r2.status_code, 200)
            p2 = captured[-1][1]['text']
            self.assertIn('出去。[breathy, panting, voice trembling] 出、去……', p2)

            # 3. Seg 6 [13]: L2 active thrusting preserves cold/biting attitude while blending breathless floor & avoiding [break]
            r3 = self.client.post('/api/tts', json={
                'text': '[hoarse, cold] 感觉。[pause] [low, biting] 感觉我白养了你二十年。',
                'speaker': '沈知韫',
                'tts_model': 's2.1-pro-free',
                'intimate_level': 2,
            })
            self.assertEqual(r3.status_code, 200)
            p3 = captured[-1][1]['text']
            self.assertIn('[hoarse, cold, breathless, panting lightly]', p3)
            self.assertIn('[low, biting, breathless, panting]', p3)
            self.assertNotIn('[break]', p3)
            self.assertNotIn('[moaning', p3, 'L2 resistance must not force sweet moaning')

            # 4. L1 early stage-1 cold shock with explicit tag must NOT be polluted into moaning
            r4 = self.client.post('/api/tts', json={
                'text': '[shocked, razor cold] 徐志北。',
                'speaker': '沈知韫',
                'tts_model': 's2.1-pro-free',
                'intimate_level': 1,
            })
            self.assertEqual(r4.status_code, 200)
            p4 = captured[-1][1]['text']
            self.assertEqual(p4, '[shocked, razor cold] 徐志北。')

            # 5. L3 long intimate sentence gets mid-clause breath reinforcement on S2.1
            r5 = self.client.post('/api/tts', json={
                'text': '[moaning softly, breathless] 嗯啊……志北你别顶那么深，我整个人都在发抖快撑不住了啊……',
                'speaker': '苏婉青',
                'tts_model': 's2.1-pro-free',
                'intimate_level': 3,
            })
            self.assertEqual(r5.status_code, 200)
            p5 = captured[-1][1]['text']
            self.assertIn('[moaning softly]', p5)

            # 6. Afterglow (-1, stam <= 15) applies soft whisper without heavy panting
            r6 = self.client.post('/api/tts', json={
                'text': '别闹了。先歇会儿。',
                'speaker': '苏婉青',
                'tts_model': 's2.1-pro-free',
                'intimate_level': -1,
            })
            self.assertEqual(r6.status_code, 200)
            p6 = captured[-1][1]['text']
            self.assertIn('[exhausted, soft breathy whisper] 别闹了。', p6)
            self.assertIn('[soft breathy whisper] 先歇会儿。', p6)
            self.assertNotIn('panting', p6)

            # 7. Daily dialogue on S2.1 stays 100% untouched with quality-guard ON
            r7 = self.client.post('/api/tts', json={
                'text': '[warm, calm] 晚饭做好了。过来吃吧。',
                'speaker': '苏婉青',
                'tts_model': 's2.1-pro-free',
            })
            self.assertEqual(r7.status_code, 200)
            p7 = captured[-1][1]
            self.assertEqual(p7['text'], '[warm, calm] 晚饭做好了。过来吃吧。')
            self.assertEqual(p7.get('features'), ['quality-guard'])

            # 8. Narrator / non-heroine never receives intimate continuity injection
            r8 = self.client.post('/api/tts', json={
                'text': '她喘了口气。房间很安静。',
                'speaker': '旁白',
                'tts_model': 's2.1-pro-free',
                'intimate_level': 3,
            })
            self.assertEqual(r8.status_code, 200)
            self.assertEqual(captured[-1][1]['text'], '她喘了口气。房间很安静。')

        # 9. Expanded Chinese moan/panting aliases map cleanly for S2.1
        self.assertEqual(
            voice_mod._normalize_s2_chinese_aliases('[呻吟, 边喘边说] 慢一点……'),
            '[moaning softly, breathy, panting while speaking, breathy] 慢一点……',
        )
        self.assertIn('sobbing, panting', voice_mod._normalize_s2_chinese_aliases('[哭喘着求饶] 别这样……'))

        # 10. Line-scoped prosody parity in story_service._compute_prewarm_prosody (only explicit tags & low stamina drive prosody)
        svc = ss.StoryService.__new__(ss.StoryService)
        self.assertEqual(
            svc._compute_prewarm_prosody('别碰我。', '沈知韫', {
                'panels': {'沈知韫': {'欲望': 20, '高潮': 10, '体力': 80}},
                'intimate': {'scene_active': True, 'session_beats': 0},
            }),
            {},
        )
        self.assertEqual(
            svc._compute_prewarm_prosody('[breathless] 别这样……', '沈知韫', {
                'panels': {'沈知韫': {'欲望': 50, '高潮': 20, '体力': 70}},
                'intimate': {'scene_active': True, 'session_beats': 2},
            }),
            {'expressive_boost': 0.08},
        )
        self.assertEqual(
            svc._compute_prewarm_prosody('[moaning] 啊……', '苏婉青', {
                'panels': {'苏婉青': {'欲望': 60, '高潮': 40, '体力': 60}},
                'intimate': {'scene_active': True, 'session_beats': 2},
            }),
            {'expressive_boost': 0.08},
        )
        self.assertEqual(
            svc._compute_prewarm_prosody('好累……', '苏婉青', {
                'panels': {'苏婉青': {'欲望': 80, '高潮': 50, '体力': 14}},
                'intimate': {'scene_active': True, 'session_beats': 4},
            }),
            {'speed_scale': 0.95, 'expressive_boost': 0.08},
        )

    def test_paid_free_disk_and_mem_cache_isolation_and_legacy_fallback(self):
        # 1. Paid and free models write to isolated buckets; free bloat never evicts paid audio
        calls = []

        def fake_fish(payload, tts_model, **_kwargs):
            calls.append((tts_model, payload['text']))
            return _make_valid_mp3(b'paid' if tts_model == 'drama-3' else b'free', frames=2)

        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish), \
             patch.object(voice_mod, 'TTS_DISK_CACHE_PAID_MAX_BYTES', 2048), \
             patch.object(voice_mod, 'TTS_DISK_CACHE_FREE_MAX_BYTES', 1000):
            r_paid = self.client.post('/api/tts', json={
                'text': '付费缓存保护验证。', 'speaker': '沈知韫', 'tts_model': 'drama-3',
            })
            self.assertEqual(r_paid.status_code, 200)
            # Write multiple free clips exceeding free bucket limit (100 B)
            for idx in range(4):
                rf = self.client.post('/api/tts', json={
                    'text': f'免费旁白挤压验证第{idx}句。', 'speaker': '旁白', 'tts_model': 's2.1-pro-free',
                })
                self.assertEqual(rf.status_code, 200)
            # Clear memory cache -> paid clip must still hit paid/ disk bucket with 0 extra Fish calls
            with voice_mod.TTS_STATE_LOCK:
                voice_mod.TTS_CACHE.clear()
                voice_mod.TTS_CACHE_PAID_KEYS.clear()
                voice_mod.TTS_CACHE_BYTES = 0
            r_paid_again = self.client.post('/api/tts', json={
                'text': '付费缓存保护验证。', 'speaker': '沈知韫', 'tts_model': 'drama-3',
            })
            self.assertEqual(r_paid_again.status_code, 200)
            self.assertEqual(r_paid_again.data, r_paid.data)
            self.assertEqual(sum(1 for m, _ in calls if m == 'drama-3'), 1)
            self.assertTrue((Path(voice_mod.TTS_DISK_CACHE_DIR) / 'paid').is_dir())
            self.assertTrue((Path(voice_mod.TTS_DISK_CACHE_DIR) / 'free').is_dir())

        # 2. Legacy flat <key>.bin file remains readable seamlessly
        job = voice_mod._prepare_tts_job({'text': '旧版扁平缓存读取。', 'speaker': '沈知韫', 'tts_model': 'drama-3'})
        flat_path = Path(voice_mod.TTS_DISK_CACHE_DIR) / f"{job['key']}.bin"
        flat_path.write_bytes(b'ID3-legacy-flat')
        self.assertEqual(voice_mod._read_disk_tts_cache(job['key'], is_paid=True), b'ID3-legacy-flat')

        # 3. Memory cache eviction prefers dropping free entries before paid entries
        with voice_mod.TTS_STATE_LOCK:
            voice_mod.TTS_CACHE.clear()
            voice_mod.TTS_CACHE_PAID_KEYS.clear()
            voice_mod.TTS_CACHE_BYTES = 0
        with patch.object(voice_mod, 'TTS_CACHE_MAX_ENTRIES', 2):
            with voice_mod.TTS_STATE_LOCK:
                voice_mod._store_mem_tts_cache_locked('k_paid', b'1234', is_paid=True)
                voice_mod._store_mem_tts_cache_locked('k_free1', b'1234', is_paid=False)
                voice_mod._store_mem_tts_cache_locked('k_free2', b'1234', is_paid=False)
                self.assertIn('k_paid', voice_mod.TTS_CACHE)
                self.assertNotIn('k_free1', voice_mod.TTS_CACHE)

    def test_prefetch_busy_slots_never_poison_inflight_and_stale_keepalive_retries_once(self):
        # 1. Busy TTS_SLOTS during prefetch must silently skip without registering/poisoning TTS_INFLIGHT
        held = []
        while voice_mod.TTS_SLOTS.acquire(blocking=False):
            held.append(1)
        self.assertGreaterEqual(len(held), 4)
        try:
            res = voice_mod._cached_tts(
                'a' * 64,
                lambda: (_ for _ in ()).throw(AssertionError('should not call producer')),
                slot_timeout=0.01,
                is_prefetch=True,
            )
            self.assertIsNone(res)
            self.assertNotIn('a' * 64, voice_mod.TTS_INFLIGHT)
        finally:
            for _ in held:
                voice_mod.TTS_SLOTS.release()

        # 2. Pre-response ConnectionError (stale keep-alive) resets session & retries once; Timeout never retries
        attempts = []

        recovered_mp3 = _make_valid_mp3(b'recovered')

        class FakeOkResp:
            status_code = 200
            headers = {'Content-Type': 'audio/mpeg'}
            def iter_content(self, chunk_size=4096):
                yield recovered_mp3
            def close(self):
                pass

        def flaky_post(*_args, **_kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise voice_mod.requests.exceptions.ConnectionError('RemoteDisconnected')
            return FakeOkResp()

        with patch.object(voice_mod, '_fish_http_post', side_effect=flaky_post):
            audio = voice_mod._fish_audio({'text': '重连测试', 'format': 'mp3'}, 'drama-3')
            self.assertEqual(audio, recovered_mp3)
            self.assertEqual(len(attempts), 2)

        timeout_attempts = []
        def always_timeout(*_args, **_kwargs):
            timeout_attempts.append(1)
            raise voice_mod.requests.Timeout('read timeout')

        with patch.object(voice_mod, '_fish_http_post', side_effect=always_timeout):
            with self.assertRaises(voice_mod.TtsError) as ctx:
                voice_mod._fish_audio({'text': '超时不重发', 'format': 'mp3'}, 'drama-3')
            self.assertEqual(ctx.exception.status, 504)
            self.assertEqual(len(timeout_attempts), 1, 'Timeout must never retry to avoid double billing')

    def test_present_actors_intimate_guard_cross_stage_prewarm_dedup_and_thought_emotion_parity(self):
        # 1. Heroine NOT in intimate.present_actors must NOT receive intimate_level panting (keeps daily playful boost only)
        svc = ss.StoryService.__new__(ss.StoryService)
        self.assertEqual(
            svc._compute_prewarm_prosody('[warm, playful] 志北回来啦？', '苏婉青', {
                'panels': {'苏婉青': {'欲望': 20, '高潮': 0, '体力': 95}},
                'intimate': {'scene_active': True, 'session_beats': 13, 'present_actors': ['沈知韫']},
            }),
            {'expressive_boost': 0.04},
        )
        # Heroine with explicit peak tag still gets line-scoped prosody boost
        self.assertEqual(
            svc._compute_prewarm_prosody('[breathless] 别这样……', '沈知韫', {
                'panels': {'沈知韫': {'欲望': 50, '高潮': 20, '体力': 70}},
                'intimate': {'scene_active': True, 'session_beats': 2, 'present_actors': ['沈知韫']},
            }),
            {'expressive_boost': 0.08},
        )

        # 2. Cross-stage settling -> committed must NOT re-prewarm same line even if panels/intimate changed
        import threading
        dispatched = []
        svc = ss.StoryService.__new__(ss.StoryService)
        svc.root = self.tmpdir
        svc._tts_prewarmer = lambda items: dispatched.extend(items)
        svc._stream_lock = threading.Lock()
        svc._prewarmed_keys = set()
        (self.tmpdir / 'voice_config.json').write_text(json.dumps({
            '__settings__': {'voice_tier': 'drama', 'fish_tts_model': 'drama-3'},
            '苏婉青': {'voice': 'fish:su-id', 'tts_model': 'drama-3'},
        }, ensure_ascii=False), encoding='utf-8')
        msgs = [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '[warm] 晚饭好了。'}]
        bundles = iter([
            ({'panels': {'苏婉青': {'欲望': 60, '高潮': 40, '体力': 80}}, 'intimate': {'scene_active': True, 'session_beats': 3}}, None, None),
            ({'panels': {'苏婉青': {'欲望': 10, '高潮': 0, '体力': 95}}, 'intimate': {'scene_active': False, 'session_beats': 0}}, None, None),
        ])
        with patch.object(ss.ir, 'load_story_prefs', return_value={'voice_playback_enabled': True}), \
             patch.object(ss.save_store, 'load_bundle', side_effect=lambda _root: next(bundles)):
            svc._trigger_tts_prewarm(msgs, dedup_prefix='req-drift-1', stage='settling')
            svc._trigger_tts_prewarm(msgs, dedup_prefix='req-drift-1', stage='committed')
        self.assertEqual(len(dispatched), 1, 'Committed stage must not re-prewarm already-prewarmed line after prosody drift')

        # 3. 徐志北·心声 emotion='soft' yields 100% identical cache key between prefetchBatch and live /api/tts
        self.cfg['徐志北']['voice'] = 'fish:protag-id'
        Path(voice_mod.CONFIG_FILE).write_text(json.dumps(self.cfg, ensure_ascii=False), encoding='utf-8')
        j_pre = voice_mod._prepare_tts_job({'speaker': '徐志北·心声', 'text': '今晚先按兵不动。', 'emotion': 'soft'})
        j_live = voice_mod._prepare_tts_job({
            'speaker': '徐志北·心声', 'voice': 'fish:protag-id', 'text': '今晚先按兵不动。',
            'emotion': 'soft', 'tts_model': voice_mod.FISH_FREE_TTS_MODEL,
            'speed': 0.94, 'volume': -2.5, 'normalize_loudness': False,
            'temperature': 0.56, 'top_p': 0.68, 'latency': 'balanced',
            'chunk_length': 200, 'min_chunk_length': 35, 'repetition_penalty': 1.18,
            'condition_on_previous_chunks': True, 'normalize': True, 'language': 'zh-CN',
            'format': 'mp3', 'mp3_bitrate': self.cfg['徐志北·心声']['mp3_bitrate'], 'opus_bitrate': -1000, 'sample_rate': 44100,
            'max_new_tokens': 1024, 'early_stop_threshold': 1.0, 'quality_guard': True,
        })
        self.assertEqual(j_pre['key'], j_live['key'])


if __name__ == '__main__':
    unittest.main()

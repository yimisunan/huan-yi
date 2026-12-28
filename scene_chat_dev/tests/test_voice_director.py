"""Phase 1 (S3 Pro + Zone 2 tier/anti-repeat + S2.1 scope fix) & Phase 2 (Stage 1.5 Voice Director) unit tests."""
import copy
import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agy_story_worker as agy_w
import interaction_runtime as ir
import story_compiler as sc
import story_service as ss
import voice_director as vd

VOICE_SRC = ROOT / '语音运行.py'
voice_mod = types.ModuleType('voice_runtime_vd_test')
voice_mod.__file__ = str(VOICE_SRC)
exec(compile(VOICE_SRC.read_text(encoding='utf-8'), str(VOICE_SRC), 'exec'), voice_mod.__dict__)
voice_mod.FISH_API_KEY = 'test-key-placeholder'


def _make_valid_mp3(tag=b'ok', frames=3):
    raw_tag = tag if isinstance(tag, (bytes, bytearray)) else str(tag).encode('utf-8')
    frame = b'\xff\xfb\x90\x00' + raw_tag[:32].ljust(32, b'\x00') + b'\x00' * (417 - 36)
    return frame * max(2, int(frames))


class TestVoiceDirectorAndPhase1Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='vd-unit-')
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
        with voice_mod._S3_FALLBACK_LOCK:
            voice_mod._S3_FALLBACK_ACTIVE.clear()
        voice_mod._record_fish_ok()
        self.client = voice_mod.app.test_client()
        self.net_guard = patch.object(voice_mod.requests, 'post', side_effect=AssertionError('禁止真实网络请求'))
        self.net_guard.start()

    def tearDown(self):
        self.net_guard.stop()
        voice_mod.CONFIG_FILE = self.old_cfg
        voice_mod.TTS_DISK_CACHE_DIR = self.old_disk
        with voice_mod._S3_FALLBACK_LOCK:
            voice_mod._S3_FALLBACK_ACTIVE.clear()
        self.temp.cleanup()

    def test_s3_pro_native_xml_preservation_and_auto_fallback_to_s21(self):
        captured = []

        def fake_fish(payload, tts_model, **_kwargs):
            captured.append((tts_model, dict(payload)))
            return _make_valid_mp3(b's3')

        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish):
            res = self.client.post('/api/tts', json={
                'text': '[warm, teasing] <whisper>把门带上，</whisper>别让外头听见。',
                'speaker': '苏婉青',
                'tts_model': 's3-pro-free',
            })
            self.assertEqual(res.status_code, 200)
            model, payload = captured[-1]
            self.assertEqual(model, 's3-pro-free')
            self.assertIn('<whisper>把门带上，</whisper>', payload['text'])
            self.assertNotIn('repetition_penalty', payload)

        # Auto-fallback when Fish returns 400/404 model unsupported for s3-pro-free
        http_models = []

        class Fake400:
            status_code = 400
            text = '{"error":"model s3-pro-free not found"}'
            headers = {}
            def close(self):
                pass

        s21_fb_mp3 = _make_valid_mp3(b's21-fallback')

        class Fake200:
            status_code = 200
            headers = {'Content-Type': 'audio/mpeg'}
            def iter_content(self, chunk_size=4096):
                yield s21_fb_mp3
            def close(self):
                pass

        def fake_http_post(_url, json=None, headers=None, **_kwargs):
            m = (headers or {}).get('model', '')
            http_models.append((m, (json or {}).get('text', '')))
            if m == 's3-pro-free':
                return Fake400()
            return Fake200()

        with patch.object(voice_mod, '_fish_http_post', side_effect=fake_http_post):
            audio = voice_mod._fish_audio(
                {'text': '<whisper>轻点说，</whisper>别被听见。', 'format': 'mp3'},
                's3-pro-free',
            )
            self.assertEqual(audio, s21_fb_mp3)
            self.assertEqual([m for m, _ in http_models], ['s3-pro-free', 's2.1-pro-free'])
            self.assertNotIn('<whisper>', http_models[1][1])
            self.assertIn('[whispering]', http_models[1][1])
            self.assertEqual(voice_mod._resolve_effective_fish_model('s3-pro-free'), 's2.1-pro-free')

    def test_s2_degradation_scope_restore_and_skip_auto_cue(self):
        # 1. Closing </whisper> mid-sentence restores leading attitude instead of leaking whisper to sentence end
        degraded = voice_mod._degrade_drama3_for_s2('[warm] <whisper>把门带上，</whisper>别让外头听见。')
        self.assertIn('[whispering] 把门带上， [warm] 别让外头听见。', degraded)

        degraded_bare = voice_mod._degrade_drama3_for_s2('<whisper>把门带上，</whisper>别让外头听见。')
        self.assertIn('[whispering] 把门带上， [normal tone] 别让外头听见。', degraded_bare)

        # 2. Unmapped concise Chinese tag is preserved cleanly rather than wiped to empty string
        kept = voice_mod._normalize_s2_chinese_aliases('[眼尾带钩，故意拖尾] 你猜呢？')
        self.assertIn('眼尾带钩', kept)

        # 3. skip_auto_cue=True bypasses mechanical context_hint / intimate_continuity while keeping phoneme map
        captured = []

        def fake_fish(payload, tts_model, **_kwargs):
            captured.append((tts_model, dict(payload)))
            return _make_valid_mp3(b'polished')

        with patch.object(voice_mod, '_fish_audio', side_effect=fake_fish):
            res = self.client.post('/api/tts', json={
                'text': '原句显示文本。',
                'voice_script': '[dry, amused] 沈知韫不在书房。',
                'context_hint': '她轻叹一声，眼尾带着一丝倦意',
                'intimate_level': 2,
                'skip_auto_cue': True,
                'speaker': '沈知韫',
                'tts_model': 'drama-3',
            })
            self.assertEqual(res.status_code, 200)
            sent_text = captured[-1][1]['text']
            self.assertTrue(sent_text.startswith('[dry, amused] '))
            self.assertNotIn('faintly weary', sent_text)
            self.assertNotIn('panting', sent_text)
            self.assertIn('沈知<|phoneme_start|>', sent_text)

    def test_zone2_voice_cue_anti_repeat_and_director_active(self):
        history = [
            {'messages': [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '[exhausted, soft breathy whisper] 唔……先歇会儿。'}]},
            {'messages': [{'kind': 'dialogue', 'speaker': '苏婉青', 'text': '[exhausted, soft breathy whisper] 别闹了嘛。'}]},
        ]
        # Free tier with repeated tag
        cue = vd.build_zone2_voice_cue(self.tmpdir, history, voice_director_active=False)
        self.assertIn('S3', cue)
        self.assertIn('exhausted, soft breathy whisper', cue)
        self.assertLessEqual(len(cue), 100)

        # When Voice Director is active, main model gets lightened handoff cue
        cue_active = vd.build_zone2_voice_cue(self.tmpdir, history, voice_director_active=True)
        self.assertIn('后台语音导演', cue_active)

    def test_voice_director_guardrails_zero_tamper_utf8_bloat_and_xml_clean(self):
        msgs = [
            {'kind': 'narration', 'speaker': '', 'text': '客厅灯光微暗。'},
            {'kind': 'action', 'speaker': '沈知韫', 'text': '她合上文件夹，指尖轻敲桌面。'},
            {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '[calm] ｛没事，回房睡吧｜其实心里还绷着｝，明天还要开会。'},
            {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '小叔，你今天回来得挺早呀。'},
        ]
        # Valid polish for idx 2 (keeps surface words, strips subtext, valid XML), tampered idx 3 rejected
        raw_out = json.dumps({
            'scripts': [
                {'idx': 2, 'voice_script': '[low, restrained] 没事，<soft>回房睡吧</soft>，明天还要开会。<bogus attr="1">'},
                {'idx': 3, 'voice_script': '[warm] 小叔，你今天回来得真早啊。'},  # tampered: 挺->真, 呀->啊
            ]
        }, ensure_ascii=False)
        res = vd.validate_and_apply_voice_scripts(msgs, raw_out, tier='drama', tts_model='drama-3')
        self.assertIn(2, res['accepted'])
        self.assertNotIn('<bogus', res['accepted'][2])
        self.assertIn('<soft>回房睡吧</soft>', res['accepted'][2])
        self.assertEqual(res['rejected'].get(3), 'spoken_text_tampered')
        # Original text stays untouched
        self.assertEqual(res['patched_messages'][2]['text'], msgs[2]['text'])
        self.assertTrue(res['patched_messages'][2]['voice_director_polished'])
        self.assertEqual(res['patched_messages'][2]['voice_scripts']['drama'], res['accepted'][2])

        # UTF-8 bloat lock rejects overly verbose Chinese essay director tag
        bloat_out = json.dumps({
            'scripts': [
                {'idx': 3, 'voice_script': '[强压着心里头那点说不清道不明的慌乱却故意装作若无其事地拖长了尾音轻轻一笑] 小叔，你今天回来得挺早呀。'},
            ]
        }, ensure_ascii=False)
        res_bloat = vd.validate_and_apply_voice_scripts(msgs, bloat_out, tier='drama', tts_model='drama-3')
        self.assertNotIn(3, res_bloat['accepted'])
        self.assertTrue(str(res_bloat['rejected'].get(3) or '').startswith(('tag_too_long', 'utf8_byte_bloat')))

        # S2.1 legacy strips XML cleanly
        s2_out = json.dumps({
            'scripts': [{'idx': 3, 'voice_script': '[warm, playful] <soft>小叔</soft>，你今天回来得挺早呀。'}]
        }, ensure_ascii=False)
        res_s2 = vd.validate_and_apply_voice_scripts(msgs, s2_out, tier='pro', tts_model='s2.1-pro')
        self.assertIn(3, res_s2['accepted'])
        self.assertNotIn('<soft>', res_s2['accepted'][3])

    def test_worker_channel_defaults_off_and_protects_antigravity_quota(self):
        cfg = agy_w.default_config()
        self.assertEqual(cfg['voice_director']['mode'], 'off')
        self.assertEqual(cfg['voice_director']['provider'], 'follow_settlement')

        # When settlement uses antigravity, follow_settlement MUST NOT silently burn Antigravity quota
        cfg['voice_director']['mode'] = 'always'
        cfg['settlement']['protocol'] = 'antigravity'
        ch = agy_w.resolve_voice_director_channel(cfg)
        self.assertFalse(ch['ready'])
        self.assertIn('Antigravity', ch['reason'])

        # When settlement uses external OpenAI API, follow_settlement reuses it cleanly with thinking=False
        cfg['settlement']['protocol'] = 'openai'
        cfg['settlement']['api_key'] = 'sk-test-123'
        cfg['settlement']['model_id'] = 'gemini-2.5-flash-lite'
        ch_ext = agy_w.resolve_voice_director_channel(cfg)
        self.assertTrue(ch_ext['ready'])
        self.assertEqual(ch_ext['kind'], 'api')
        self.assertEqual(ch_ext['model_id'], 'gemini-2.5-flash-lite')

        # Mock run_voice_director_pass verifies enable_thinking=False
        msgs = [
            {'kind': 'narration', 'speaker': '', 'text': '茶香弥漫。'},
            {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '先喝口热茶吧。'},
        ]
        seen_kwargs = {}

        def fake_api(_scfg, _sys, _usr, **kwargs):
            seen_kwargs.update(kwargs)
            return '{"scripts":[{"idx":1,"voice_script":"[warm, gentle] 先喝口<soft>热茶</soft>吧。"}]}'

        with patch.object(agy_w, 'call_settlement_api', side_effect=fake_api):
            out = agy_w.run_voice_director_pass(cfg, msgs, tier='drama', tts_model='drama-3')
        self.assertTrue(out['ok'])
        self.assertIs(seen_kwargs.get('enable_thinking'), False)
        self.assertEqual(out['accepted'][1], '[warm, gentle] 先喝口<soft>热茶</soft>吧。')

    def test_should_run_modes_and_prewarm_defers_heroine_while_pending(self):
        msgs = [
            {'kind': 'narration', 'speaker': '', 'text': '窗外细雨未停。'},
            {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '晚饭做好了。'},
        ]
        self.assertFalse(vd.should_run_voice_director('off', tier='drama', messages=msgs, intimate_active=True))
        self.assertFalse(vd.should_run_voice_director('smart', tier='free', messages=msgs, intimate_active=False))
        self.assertTrue(vd.should_run_voice_director('smart', tier='drama', messages=msgs, intimate_active=False))
        self.assertTrue(vd.should_run_voice_director('smart', tier='free', messages=msgs, intimate_active=True))
        self.assertTrue(vd.should_run_voice_director('always', tier='free', messages=msgs, intimate_active=False))

        # Paid prewarm holds back unpolished heroine line while voice_director_pending=True,
        # then dispatches with skip_auto_cue=True once polished revision arrives
        dispatched = []
        svc = ss.StoryService.__new__(ss.StoryService)
        svc.root = self.tmpdir
        svc._tts_prewarmer = lambda items: dispatched.extend(items)
        svc._stream_lock = threading.Lock()
        svc._prewarmed_keys = set()
        (self.tmpdir / 'voice_config.json').write_text(json.dumps({
            '__settings__': {'voice_tier': 'drama', 'fish_tts_model': 'drama-3'},
            '旁白': {'voice': 'fish:narr-id', 'tts_model': 's3-pro-free'},
            '苏婉青': {'voice': 'fish:su-id', 'tts_model': 'drama-3'},
        }, ensure_ascii=False), encoding='utf-8')
        with patch.object(ss.ir, 'load_story_prefs', return_value={'voice_playback_enabled': True}), \
             patch.object(ss.save_store, 'load_bundle', return_value=({'panels': {}}, None, None)):
            svc._trigger_tts_prewarm(msgs, dedup_prefix='req-vd-1', stage='settling', voice_director_pending=True)
            self.assertEqual([x['speaker'] for x in dispatched], ['旁白'])

            polished_msgs = copy.deepcopy(msgs)
            polished_msgs[1]['voice_script'] = '[warm, soft] 晚饭做好了。'
            polished_msgs[1]['voice_director_polished'] = True
            svc._trigger_tts_prewarm(polished_msgs, dedup_prefix='req-vd-1', stage='settling', voice_director_pending=False)
            hero_items = [x for x in dispatched if x['speaker'] == '苏婉青']
            self.assertEqual(len(hero_items), 1)
            self.assertTrue(hero_items[0].get('skip_auto_cue'))
            self.assertEqual(hero_items[0].get('voice_script'), '[warm, soft] 晚饭做好了。')

    def test_agy_config_voice_director_crud_and_single_line_retake(self):
        from scene_chat_dev.tests._workspace_helpers import make_isolated_workspace
        ws = make_isolated_workspace()
        try:
            svc = ss.StoryService(ws)
            svc.start()
            # 1. Default view starts with voice_director.mode == 'off'
            v0 = svc.agy_config_view()
            self.assertEqual(v0['voice_director']['mode'], 'off')
            self.assertEqual(v0['voice_director']['provider'], 'follow_settlement')
            self.assertFalse(v0['voice_director']['channel_ready'])

            # 2. Configure external settlement API + switch voice_director to smart -> channel_ready becomes True
            v1 = svc.update_agy_config({
                'settlement': {
                    'protocol': 'openai',
                    'base_url': 'https://api.example.com/v1',
                    'model_id': 'gemini-2.5-flash-lite',
                    'api_key': 'sk-secret-key-9999',
                },
                'voice_director': {
                    'mode': 'smart',
                    'provider': 'follow_settlement',
                },
            })
            self.assertEqual(v1['voice_director']['mode'], 'smart')
            self.assertTrue(v1['voice_director']['channel_ready'])
            self.assertEqual(v1['voice_director']['channel_kind'], 'api')
            self.assertEqual(v1['voice_director']['channel_model_id'], 'gemini-2.5-flash-lite')

            # 3. Single-line retake on active preview persists voice_scripts[tier] cleanly
            svc._stream_preview['req-retake-1'] = {
                'request_id': 'req-retake-1',
                'stage': 'settling',
                'revision': 2,
                'stage1_ready': True,
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '雨声敲打着玻璃。'},
                    {'kind': 'dialogue', 'speaker': '沈知韫', 'text': '把文件放桌上。'},
                ],
            }
            with patch.object(
                agy_w,
                'call_settlement_api',
                return_value='{"scripts":[{"idx":1,"voice_script":"[cool, composed] 把文件<soft>放桌上</soft>。"}]}',
            ):
                ret = svc.retake_voice_director_line({
                    'request_id': 'req-retake-1',
                    'message_index': 1,
                    'tier': 'drama',
                })
            self.assertTrue(ret['ok'])
            self.assertEqual(ret['tier'], 'drama')
            self.assertEqual(ret['voice_script'], '[cool, composed] 把文件<soft>放桌上</soft>。')
            pm = svc._stream_preview['req-retake-1']['messages'][1]
            self.assertEqual(pm['text'], '把文件放桌上。')
            self.assertEqual(pm['voice_scripts']['drama'], ret['voice_script'])
            self.assertTrue(pm['voice_director_polished'])

            # 4. Persisted disk record (.round-runtime/interaction/*.json) AND 存档/近期演播.json both update on segment retake
            seg_path = ws / '.round-runtime' / 'interaction' / '000000000001.json'
            seg_path.parent.mkdir(parents=True, exist_ok=True)
            seg_obj = {
                'id': 'seg-disk-01',
                'sequence': 1,
                'messages': [
                    {'kind': 'narration', 'speaker': '', 'text': '雨停了。'},
                    {'kind': 'dialogue', 'speaker': '苏婉青', 'text': '小叔，先喝口水。'},
                ],
            }
            seg_path.write_text(json.dumps(seg_obj, ensure_ascii=False), encoding='utf-8')
            recent_path = ws / '存档' / '近期演播.json'
            recent_path.write_text(
                json.dumps({'version': 1, 'segments': [copy.deepcopy(seg_obj)], 'playback': {}}, ensure_ascii=False),
                encoding='utf-8',
            )
            with patch.object(
                agy_w,
                'call_settlement_api',
                return_value='{"scripts":[{"idx":1,"voice_script":"[warm, soft] 小叔，<soft>先喝口水</soft>。"}]}',
            ):
                ret_seg = svc.retake_voice_director_line({
                    'segment_id': 'seg-disk-01',
                    'message_index': 1,
                    'tier': 'pro',
                })
            self.assertTrue(ret_seg['ok'])
            # Verify disk record (which recent_rows_page prioritizes over 近期演播.json!) was updated!
            disk_after = json.loads(seg_path.read_text(encoding='utf-8'))
            self.assertEqual(disk_after['messages'][1]['voice_scripts']['pro'], ret_seg['voice_script'])
            self.assertTrue(disk_after['messages'][1]['voice_director_polished'])
            recent_after = json.loads(recent_path.read_text(encoding='utf-8'))
            self.assertEqual(recent_after['segments'][0]['messages'][1]['voice_scripts']['pro'], ret_seg['voice_script'])
        finally:
            import shutil
            shutil.rmtree(ws, ignore_errors=True)

    def test_adversarial_history_metadata_strip_phoneme_signature_and_skip_auto_cue_xml_guard(self):
        # 1. sanitize_history_for_context strips voice_script/voice_scripts/voice_director_polished so Stage 1 never bloats
        raw_hist = [{
            'messages': [{
                'kind': 'dialogue',
                'speaker': '沈知韫',
                'text': '[cool] 坐下。',
                'voice_script': '[icy, restrained] <slow>坐下。</slow>',
                'voice_scripts': {'drama': '[icy, restrained] <slow>坐下。</slow>'},
                'voice_director_polished': True,
            }]
        }]
        sanitized = sc.sanitize_history_for_context(raw_hist, keep_thought_turns=2)
        m_out = sanitized[0]['messages'][0]
        self.assertEqual(m_out['text'], '[cool] 坐下。')
        self.assertNotIn('voice_script', m_out)
        self.assertNotIn('voice_scripts', m_out)
        self.assertNotIn('voice_director_polished', m_out)

        # 2. Phoneme spans inside original or candidate text never break spoken zero-tamper signature
        self.assertEqual(
            vd._spoken_core_signature('沈知<|phoneme_start|>yun4<|phoneme_end|>在书房。'),
            vd._spoken_core_signature('沈知在书房。'),
        )

        # 3. Direct /api/tts with skip_auto_cue=True still strips hallucinated XML tags as defense-in-depth
        captured = []
        with patch.object(voice_mod, '_fish_audio', side_effect=lambda p, m, **_kw: (captured.append((m, dict(p))), _make_valid_mp3(b'xml-guard'))[1]):
            r = self.client.post('/api/tts', json={
                'text': '[warm] <bogus attr="x">别站门口，</bogus><soft>进来吧。</soft>',
                'speaker': '苏婉青',
                'tts_model': 's3-pro-free',
                'skip_auto_cue': True,
            })
            self.assertEqual(r.status_code, 200)
            sent = captured[-1][1]['text']
            self.assertNotIn('<bogus', sent)
            self.assertIn('<soft>进来吧。</soft>', sent)

        # 4. Worker module imports `copy` so Stage 1.5 config snapshotting never raises NameError
        self.assertTrue(hasattr(agy_w, 'copy'))
        self.assertEqual(agy_w.copy.deepcopy({'voice_director': {'mode': 'on'}}), {'voice_director': {'mode': 'on'}})

    def test_aux_settlement_custom_rules_toggle_for_fusion_and_voice_director(self):
        from scene_chat_dev.tests._workspace_helpers import make_isolated_workspace
        ws = make_isolated_workspace()
        try:
            # 1. Default prefs have settlement_custom_rules_aux_enabled == False
            p0 = ir.load_story_prefs(ws)
            self.assertFalse(p0['settlement_custom_rules_aux_enabled'])

            # 2. When aux switch is OFF, neither fusion nor voice director receives settlement custom rules
            p_off = ir.save_story_prefs(ws, {
                'settlement_custom_rules_enabled': True,
                'settlement_custom_rules_aux_enabled': False,
                'settlement_custom_rules_position': 'prepend',
                'settlement_custom_rules_text': '测试副模型自定义规则正文XYZ',
            })
            self.assertEqual(sc.apply_aux_settlement_custom_rules('BASE_PROMPT', p_off, task_label='融合推演'), 'BASE_PROMPT')
            msgs = [{'kind': 'dialogue', 'speaker': '沈知韫', 'text': '把文件放桌上。'}]
            sys_off, _ = vd.build_voice_director_prompt(msgs, tier='drama', tts_model='drama-3', custom_rules=p_off)
            self.assertNotIn('测试副模型自定义规则正文XYZ', sys_off)

            # 3. When aux switch is ON, both fusion (call_fusion_llm) and voice director inject custom rules at chosen position
            p_on = ir.save_story_prefs(ws, {'settlement_custom_rules_aux_enabled': True})
            merged_fusion = sc.apply_aux_settlement_custom_rules('BASE_PROMPT', p_on, task_label='融合推演')
            self.assertTrue(merged_fusion.startswith('【玩家自定义副模型规则'))
            self.assertIn('测试副模型自定义规则正文XYZ', merged_fusion)
            self.assertIn('BASE_PROMPT', merged_fusion)

            sys_on, _ = vd.build_voice_director_prompt(msgs, tier='drama', tts_model='drama-3', custom_rules=p_on)
            self.assertTrue(sys_on.startswith('【玩家自定义副模型规则'))
            self.assertIn('测试副模型自定义规则正文XYZ', sys_on)

            # 4. End-to-end call_fusion_llm forwards injected system prompt to call_settlement_api
            svc = ss.StoryService(ws)
            svc.start()
            svc.update_agy_config({
                'settlement': {
                    'protocol': 'openai',
                    'base_url': 'https://api.example.com/v1',
                    'model_id': 'deepseek-chat',
                    'api_key': 'sk-test-aux',
                },
            })
            seen_sys = []
            seen_usr = []
            with patch.object(agy_w, 'call_settlement_api', side_effect=lambda _cfg, sp_txt, u_txt, **_kw: (seen_sys.append(sp_txt), seen_usr.append(u_txt), '{"ok":true}')[2]):
                svc.call_fusion_llm('FUSION_BASE', '{"items":[]}', kind='item_fusion', op_label='融合')
            self.assertEqual(len(seen_sys), 1)
            self.assertIn('测试副模型自定义规则正文XYZ', seen_sys[0])
            self.assertEqual(seen_usr[0], '{"items":[]}')

            # 5. user_tail mode moves custom rule from system_prompt to the very end of user_content (fusion + voice director)
            p_tail = ir.save_story_prefs(ws, {'settlement_custom_rules_position': 'user_tail'})
            self.assertEqual(sc.apply_aux_settlement_custom_rules('BASE_PROMPT', p_tail, task_label='融合推演'), 'BASE_PROMPT')
            tail_usr = sc.apply_aux_settlement_custom_rules_user_tail('{"items":[]}', p_tail, task_label='融合推演')
            self.assertTrue(tail_usr.startswith('{"items":[]}\n\n【玩家自定义副模型规则（消息末尾补充'))
            self.assertTrue(tail_usr.endswith('测试副模型自定义规则正文XYZ'))

            sys_tail, vd_usr_tail = vd.build_voice_director_prompt(msgs, tier='drama', tts_model='drama-3', custom_rules=p_tail)
            self.assertNotIn('测试副模型自定义规则正文XYZ', sys_tail)
            self.assertIn('【玩家自定义副模型规则（消息末尾补充', vd_usr_tail)
            self.assertTrue(vd_usr_tail.endswith('测试副模型自定义规则正文XYZ'))

            seen_sys2, seen_usr2 = [], []
            with patch.object(agy_w, 'call_settlement_api', side_effect=lambda _cfg, sp_txt, u_txt, **_kw: (seen_sys2.append(sp_txt), seen_usr2.append(u_txt), '{"ok":true}')[2]):
                svc.call_fusion_llm('FUSION_BASE', '{"items":[]}', kind='item_fusion', op_label='融合')
            self.assertEqual(seen_sys2[0], 'FUSION_BASE')
            self.assertTrue(seen_usr2[0].startswith('{"items":[]}\n\n【玩家自定义副模型规则（消息末尾补充'))
            self.assertTrue(seen_usr2[0].endswith('测试副模型自定义规则正文XYZ'))
            self.assertIn('FUSION_BASE', seen_sys[0])
        finally:
            import shutil
            shutil.rmtree(ws, ignore_errors=True)

    def test_prewarm_infers_missing_voice_tier_from_heroine_model(self):
        dispatched = []
        svc = ss.StoryService.__new__(ss.StoryService)
        svc.root = self.tmpdir
        svc._tts_prewarmer = lambda items: dispatched.extend(items)
        svc._stream_lock = threading.Lock()
        svc._prewarmed_keys = set()
        # voice_config.json omits explicit __settings__.voice_tier but heroines use drama-3
        (self.tmpdir / 'voice_config.json').write_text(json.dumps({
            '__settings__': {'fish_tts_model': 'drama-3'},
            '苏婉青': {'voice': 'fish:su-id', 'tts_model': 'drama-3'},
        }, ensure_ascii=False), encoding='utf-8')
        msgs = [{
            'kind': 'dialogue',
            'speaker': '苏婉青',
            'text': '晚饭做好了。',
            'voice_scripts': {
                'free': '[warm] 晚饭做好了。',
                'drama': '[warm, teasing] <soft>晚饭</soft>做好了。',
            },
            'voice_director_polished': True,
        }]
        with patch.object(ss.ir, 'load_story_prefs', return_value={'voice_playback_enabled': True}), \
             patch.object(ss.save_store, 'load_bundle', return_value=({'panels': {}}, None, None)):
            svc._trigger_tts_prewarm(msgs, dedup_prefix='req-infer-tier', stage='settling')
        self.assertEqual(len(dispatched), 1)
        self.assertEqual(dispatched[0]['voice_script'], '[warm, teasing] <soft>晚饭</soft>做好了。')


if __name__ == '__main__':
    unittest.main()

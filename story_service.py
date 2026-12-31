"""Persistent story jobs and a local Operit worker; all game writes use RoundStore."""
import copy
import hashlib
import hmac
import json
import math
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from flask import Response, abort, jsonify, request, stream_with_context
from werkzeug.exceptions import HTTPException
import round_runtime as rr
import save_store
import interaction_runtime as ir
import micro_interaction as mi
import scale_wager as sw
import scene_cluster as scluster
import story_compiler as sc
import story_progression as sp
import voice_director as vd

STORY_PROTOCOL = 3
LEASE_SECONDS = 120
ACTIVE = {'preparing', 'queued', 'generating', 'validating', 'awaiting_review', 'refund_pending'}


_SECRET_URL_PARAM_RE = re.compile(r'([?&](?:key|api_key|apikey|token|access_token)=)[^&\s\'"\]]+', re.I)


def _redact_secret_text(text):
    return _SECRET_URL_PARAM_RE.sub(r'\1***', str(text or ''))


class _EventHub:
    """In-memory pub/sub for instant worker Long-Polling and browser SSE notifications."""

    def __init__(self, max_events=256):
        self._cond = threading.Condition()
        self._max_events = max_events
        self.seq = 0
        self.worker_seq = 0
        self._events = []

    def publish(self, event_type, payload=None, wake_worker=False):
        with self._cond:
            self.seq += 1
            if wake_worker:
                self.worker_seq += 1
            self._events.append((self.seq, event_type, payload if payload is not None else {}))
            if len(self._events) > self._max_events:
                self._events = self._events[-self._max_events:]
            self._cond.notify_all()
            return self.seq

    def wait_worker(self, since_seq, timeout=25.0):
        deadline = time.monotonic() + max(0.2, min(float(timeout), 25.0))
        with self._cond:
            if since_seq > self.worker_seq:
                return self.worker_seq
            while self.worker_seq <= since_seq:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            return self.worker_seq

    def wait_client(self, since_seq, timeout=15.0):
        deadline = time.monotonic() + max(0.2, min(float(timeout), 20.0))
        with self._cond:
            # Handle server restart (client cursor ahead of in-memory seq) or ring-buffer gap immediately.
            if since_seq > self.seq or (self._events and since_seq > 0 and since_seq < self._events[0][0] - 1):
                return [(self.seq, 'resync', {'seq': self.seq})], self.seq
            while self.seq <= since_seq:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            missed = [item for item in self._events if item[0] > since_seq]
            return missed, self.seq


def _sanitize_public_settlement(settlement):
    """Strip dark-box raw resentment integers before exposing settlement JSON to HTTP/SSE clients."""
    if not isinstance(settlement, dict):
        return settlement
    out = copy.deepcopy(settlement)
    im = out.get('intimate_meta')
    if isinstance(im, dict) and isinstance(im.get('aftercare_triggered'), list):
        for row in im['aftercare_triggered']:
            if isinstance(row, dict) and 'res_healed' in row:
                healed = int(row.pop('res_healed', 0) or 0)
                row['res_eased'] = healed > 0
    gb = out.get('gift_bonus')
    if isinstance(gb, dict):
        drop_v = int(gb.pop('resentment_drop', 0) or 0)
        delta_v = int(gb.pop('resentment_delta', 0) or 0)
        if drop_v > 0 or delta_v < 0:
            gb['resentment_eased'] = True
    gbs = out.get('gift_bonuses')
    if isinstance(gbs, list):
        for g_item in gbs:
            if isinstance(g_item, dict):
                drop_v = int(g_item.pop('resentment_drop', 0) or 0)
                delta_v = int(g_item.pop('resentment_delta', 0) or 0)
                if drop_v > 0 or delta_v < 0:
                    g_item['resentment_eased'] = True
    return out


def _sanitize_public_payload(payload):
    """Recursively strip dark-box raw resentment integers from HTTP/SSE response payloads."""
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    if isinstance(out.get('settlement'), dict):
        out['settlement'] = _sanitize_public_settlement(out['settlement'])
    if isinstance(out.get('history'), list):
        out['history'] = [
            ({**seg, 'settlement': _sanitize_public_settlement(seg['settlement'])}
             if isinstance(seg, dict) and isinstance(seg.get('settlement'), dict) else seg)
            for seg in out['history']
        ]
    if isinstance(out.get('snapshot'), dict):
        out['snapshot'] = _sanitize_public_payload(out['snapshot'])
    return out


class StoryService:
    def __init__(self, root, *, tts_prewarmer=None, tts_controller=None):
        self.store = rr.RoundStore(root)
        self.root = self.store.root
        self.directory = self.store._path('.round-runtime/story')
        self.start_lock = threading.Lock()
        self.started = False
        self.service_epoch = secrets.token_hex(16)
        self.hub = _EventHub()
        self._stream_lock = threading.Lock()
        self._stream_preview = {}
        self._aux_lock = threading.Lock()
        self._aux_jobs = {}
        self._shop_drafts_lock = threading.Lock()
        self._shop_drafts = {}
        self._tts_prewarmer = tts_prewarmer
        self._tts_controller = tts_controller
        self._prewarmed_keys = set()
        if tts_controller is not None:
            try:
                if hasattr(tts_controller, 'set_progress_callback'):
                    tts_controller.set_progress_callback(self._publish_tts_progress)
                if hasattr(tts_controller, 'set_cursor_hook'):
                    tts_controller.set_cursor_hook(self._on_tts_turn_cursor)
            except Exception:
                pass

    def _publish_tts_progress(self, summary):
        if not isinstance(summary, dict) or not summary.get('turn_id'):
            return
        try:
            self.hub.publish('tts_progress', summary)
        except Exception:
            pass

    def _on_tts_turn_cursor(self, turn_id, cursor):
        """响应前端游标推进：在先行揭幕定稿且导演完工后触发 Lookahead-1 付费微预拉与队列补齐。"""
        tid = str(turn_id or '').strip()
        cur = max(0, int(cursor or 0))
        if not tid:
            return
        pv = None
        with self._stream_lock:
            pv = self._stream_preview.get(tid)
            if isinstance(pv, dict):
                pv = dict(pv)
        if isinstance(pv, dict) and pv.get('messages'):
            pv_stage = str(pv.get('stage') or 'streaming')
            eff_stage = 'playback' if (pv_stage in ('settling', 'settling_retry') and pv.get('stage1_ready') is not False) else 'streaming'
            self._trigger_tts_prewarm(
                pv['messages'],
                dedup_prefix=tid,
                turn_id=tid,
                stage=eff_stage,
                voice_director_pending=bool(pv.get('voice_director_pending', False)),
                start_index=cur,
            )
            return
        try:
            with self.store._locked():
                cur_epoch = self._save_epoch()
                cur_cluster = scluster.load_cluster(self.root, save_epoch=cur_epoch)
                c_last = scluster.latest_beat(cur_cluster)
                if c_last and str(c_last.get('id') or '') == tid and c_last.get('messages'):
                    msgs = list(c_last.get('messages') or [])
                else:
                    row = ir.segment(self.root, self.store._files())
                    msgs = list(row.get('messages') or []) if (row and str(row.get('id') or '') == tid) else []
            if msgs:
                self._trigger_tts_prewarm(
                    msgs,
                    dedup_prefix=tid,
                    turn_id=tid,
                    stage='playback',
                    start_index=cur,
                )
        except Exception:
            pass

    def _on_turn_committed_tts(self, req_key, seg_id, messages):
        """新幕提交时无缝承接预热键映射、补齐整幕预热并清理旧幕免费区缓存（绝不删付费区）。"""
        final_tid = str(seg_id or req_key or '').strip()
        ctrl = self._tts_controller
        if ctrl is not None and req_key and seg_id and str(req_key) != str(seg_id):
            try:
                ctrl.alias_turn(str(req_key), str(seg_id))
            except Exception:
                pass
        if messages:
            self._trigger_tts_prewarm(
                messages,
                dedup_prefix=final_tid,
                turn_id=final_tid,
                stage='committed',
                start_index=0,
            )
        if ctrl is not None and final_tid:
            try:
                ctrl.evict_old_free_turns(final_tid, keep_turns=2)
            except Exception:
                pass

    _PREWARM_PEAK_TAG_RE = re.compile(
        r'<whisper>|\[(?:[^\]\r\n]*(?:shaky|trembl|crack|chok|sob|breathless|breathy|pant|moan|groan|whimper|plead|gasp|ragged|muffled|破音|哽咽|哭腔|发颤|喘息|气喘|娇喘|呻吟|低吟|呜咽|哭喘|带喘|抽气)[^\]\r\n]*)\]',
        re.I,
    )
    _PREWARM_TENSION_TAG_RE = re.compile(
        r'<whisper>|<soft>|<forceful>|<fast>|[｛{][^｜|}\r\n]+[｜|][^｝}\r\n]+[｝}]|'
        r'\[(?:[^\]\r\n]*(?:sharp|cutting|sarcas|deadpan|amused|playful|fluster|caught off guard|cover up|defensive|shaky|trembl|crack|husky|whisper|breathless|breathy|pant|moan|groan|whimper|chok|sob|plead|gasp|ragged|muffled|dangerously|voice drops|耳语|气音|气声|喘|呻吟|低吟|呜咽|轻哼|颤|沙哑|发紧|发虚|发涩|破音|冷锋|嘲讽|慌乱|打岔|哽咽)[^\]\r\n]*)\]',
        re.I,
    )
    _PREWARM_STRIP_BRACKET_RE = re.compile(r'\[[^\]\r\n]{1,180}\]')
    _PREWARM_STRIP_XML_RE = re.compile(r'</?[a-zA-Z0-9_-]{1,24}>')
    _PREWARM_SUBTEXT_RE = re.compile(r'[｛{]([^｜|}\r\n]+)[｜|][^｝}\r\n]+[｝}]')
    _PREWARM_ACTION_CUE_RE = re.compile(
        r'呼吸|气息|喉|耳根|耳朵|发红|泛红|泛粉|脚趾|蜷|僵|抽|颤|攥|抓紧|别过脸|移开|避开|咬唇|压低|轻笑|笑意|冷意|瞪|愣|停在|缩|烫|咽|叹|眉|眼尾|指节|指尖'
    )

    @staticmethod
    def _has_usable_voice_slot(slot_cfg):
        if not isinstance(slot_cfg, dict):
            return False
        v = str(slot_cfg.get('voice') or '').strip()
        return (v.startswith('edge:') and len(v) > 5) or (v.startswith('fish:') and len(v) > 5)

    @classmethod
    def _clean_prewarm_hint_text(cls, raw):
        cleaned = cls._PREWARM_SUBTEXT_RE.sub(r'\1', str(raw or ''))
        cleaned = cls._PREWARM_STRIP_BRACKET_RE.sub('', cleaned)
        cleaned = cls._PREWARM_STRIP_XML_RE.sub('', cleaned)
        return re.sub(r'\s+', ' ', cleaned).strip()

    @staticmethod
    def _trim_hint_clause(text, max_len):
        s = str(text or '').strip()
        if len(s) <= max_len:
            return s
        sub = s[:max_len]
        for sep in ('，', ',', '、', '；', ';'):
            pos = sub.rfind(sep)
            if pos >= 14:
                return sub[:pos].strip()
        return sub.strip()

    @classmethod
    def _find_adjacent_action_hint(cls, messages, index, speaker):
        if not speaker or index <= 0:
            return ''
        for j in range(index - 1, max(-1, index - 3), -1):
            prev = messages[j]
            if not isinstance(prev, dict):
                continue
            p_kind = prev.get('kind')
            p_who = (prev.get('speaker') or '').strip()
            if p_kind == 'action' and p_who == speaker:
                cleaned = cls._clean_prewarm_hint_text(prev.get('text') or '')
                if len(cleaned) <= 32:
                    return cleaned
                sents = [seg.strip() for seg in re.split(r'[。！？!?]+', cleaned) if seg.strip()]
                best_sent = ''
                best_score = 0
                for sent in sents:
                    score = len(cls._PREWARM_ACTION_CUE_RE.findall(sent))
                    if score > 0 and score >= best_score:
                        best_score = score
                        best_sent = sent
                if best_sent:
                    return cls._trim_hint_clause(best_sent, 32)
                return cls._trim_hint_clause(cleaned, 32)
            if p_kind == 'dialogue' or (p_kind == 'action' and p_who and p_who != speaker):
                break
        return ''

    def _compute_prewarm_prosody(self, text, who, state_bundle):
        if who not in ('沈知韫', '苏婉青', '徐念薇'):
            return {}
        panels = (state_bundle or {}).get('panels') if isinstance(state_bundle, dict) else {}
        stats = panels.get(who) if isinstance(panels, dict) else {}
        stats = stats if isinstance(stats, dict) else {}
        # Match computeProsodyMod. An explicit voice tag can shape this line, never the whole room.
        try:
            stam = int(stats.get('体力', 100) if stats.get('体力') is not None else 100)
        except (TypeError, ValueError):
            stam = 100
        s = text or ''
        has_peak_tag = bool(self._PREWARM_PEAK_TAG_RE.search(s))
        has_tension_tag = has_peak_tag or bool(self._PREWARM_TENSION_TAG_RE.search(s))
        if stam <= 15:
            return {'speed_scale': 0.95, 'expressive_boost': 0.08}
        if has_peak_tag:
            return {'expressive_boost': 0.08}
        if has_tension_tag:
            return {'expressive_boost': 0.04}
        return {}

    def _trigger_tts_prewarm(
        self,
        messages,
        *,
        dedup_prefix='',
        turn_id='',
        stage='streaming',
        voice_director_pending=False,
        start_index=0,
    ):
        ctrl = getattr(self, '_tts_controller', None)
        fn = getattr(self, '_tts_prewarmer', None)
        if (ctrl is None and not callable(fn)) or not messages:
            return
        start = max(0, int(start_index or 0))
        if start >= len(messages):
            return
        eff_turn_id = str(turn_id or dedup_prefix or '').strip()
        voice_cfg = {}
        voice_cfg_path = self.root / 'voice_config.json'
        try:
            voice_cfg_rev = str(voice_cfg_path.stat().st_mtime_ns)
            raw_vcfg = json.loads(voice_cfg_path.read_text(encoding='utf-8'))
            if isinstance(raw_vcfg, dict):
                voice_cfg = raw_vcfg
        except (OSError, ValueError):
            voice_cfg_rev = '0'
        v_settings = voice_cfg.get('__settings__') if isinstance(voice_cfg.get('__settings__'), dict) else {}
        raw_voice_tier = str(v_settings.get('voice_tier') or '').strip().lower()
        voice_tier = raw_voice_tier or vd.read_active_voice_profile(self.root).get('tier', 'free')
        free_model = str(v_settings.get('free_tts_model') or '').strip()
        if free_model not in ('s3-pro-free', 's2.1-pro-free'):
            narr_m = str((voice_cfg.get('旁白') or {}).get('tts_model') or '').strip() if isinstance(voice_cfg.get('旁白'), dict) else ''
            free_model = narr_m if narr_m in ('s3-pro-free', 's2.1-pro-free') else 's3-pro-free'
        paid_mode = str(v_settings.get('paid_prefetch_mode') or 'lookahead_1').strip().lower()
        if paid_mode not in ('off', 'lookahead_1', 'lookahead_2'):
            paid_mode = 'lookahead_1'

        story_prefs = ir.load_story_prefs(self.root)
        voice_playback_on = bool(story_prefs.get('voice_playback_enabled', True))
        insight_thoughts_on = bool(story_prefs.get('insight_thoughts_enabled', True))
        if not voice_playback_on:
            # 玩家全局静音时停止预热，既不浪费免费队列也绝不消耗付费额度
            return

        protag_enabled = bool(v_settings.get('protagonist_voice_enabled', False))
        protag_usable = protag_enabled and self._has_usable_voice_slot(voice_cfg.get('徐志北'))
        protag_thought_usable = protag_enabled and (
            self._has_usable_voice_slot(voice_cfg.get('徐志北·心声')) or self._has_usable_voice_slot(voice_cfg.get('徐志北'))
        )
        action_mode = str(v_settings.get('action_voice_mode') or 'follow_narrator').strip().lower()
        if action_mode not in ('follow_narrator', 'separate', 'muted'):
            action_mode = 'follow_narrator'
        action_scope = str(v_settings.get('action_voice_scope') or 'all').strip().lower()
        if action_scope not in ('all', 'heroines'):
            action_scope = 'all'

        def _is_explicit_empty_slot(who):
            if who == '动作':
                act_cfg = voice_cfg.get('动作')
                if isinstance(act_cfg, dict) and str(act_cfg.get('voice') or '').strip():
                    return not self._has_usable_voice_slot(act_cfg)
                narr_cfg = voice_cfg.get('旁白')
                return isinstance(narr_cfg, dict) and not self._has_usable_voice_slot(narr_cfg)
            if who == '徐志北·心声':
                th_cfg = voice_cfg.get('徐志北·心声')
                if isinstance(th_cfg, dict) and str(th_cfg.get('voice') or '').strip() not in ('', 'fish:'):
                    return not self._has_usable_voice_slot(th_cfg)
                pr_cfg = voice_cfg.get('徐志北')
                return isinstance(pr_cfg, dict) and not self._has_usable_voice_slot(pr_cfg)
            role_cfg = voice_cfg.get(who)
            return isinstance(role_cfg, dict) and not self._has_usable_voice_slot(role_cfg)

        def _is_role_paid(who, kind_str):
            if kind_str == 'thought' or who in ('旁白', '动作', '徐志北', '徐志北·心声'):
                return False
            rcfg = voice_cfg.get(who) if isinstance(voice_cfg.get(who), dict) else {}
            rv = str(rcfg.get('voice') or '').strip()
            if rv.startswith('edge:'):
                return False
            explicit_m = str(rcfg.get('tts_model') or v_settings.get('fish_tts_model') or '').strip().lower()
            if explicit_m:
                return bool(explicit_m != 'edge' and not explicit_m.endswith('-free'))
            if who in ('沈知韫', '苏婉青', '徐念薇') and voice_tier not in ('', 'free'):
                return True
            return False

        state_bundle = None
        try:
            state_bundle, _, _ = save_store.load_bundle(self.root)
        except Exception:
            state_bundle = None
        panels_map = (state_bundle.get('panels') if isinstance(state_bundle, dict) else {}) or {}

        def _heroine_insight_unlocked(heroine_name):
            if not insight_thoughts_on or heroine_name not in ('沈知韫', '苏婉青', '徐念薇'):
                return False
            h_panel = panels_map.get(heroine_name) if isinstance(panels_map, dict) else None
            if not isinstance(h_panel, dict):
                return False
            try:
                return int(h_panel.get('被动', 0) or 0) >= 1
            except (TypeError, ValueError):
                return False

        candidates = []
        paid_scheduled = 0
        main_voiced_offset = 0
        # 始终全幕扫描已闭合消息：免费轨整幕铺满，付费轨严格按四重安全锁 + paid_prefetch_mode 精准裁剪
        for idx in range(0, len(messages)):
            m = messages[idx]
            if not isinstance(m, dict):
                continue
            kind = m.get('kind')
            speaker = m.get('speaker', '')
            vmap = m.get('voice_scripts') if isinstance(m.get('voice_scripts'), dict) else {}
            tiered_vs = str(vmap.get(voice_tier) or '').strip() if voice_tier in vd.VALID_TIERS else ''
            voice_script = tiered_vs or (m.get('voice_script') or '').strip()
            polished = bool(voice_script) and (m.get('voice_director_polished') is True or bool(tiered_vs))
            text = (voice_script or m.get('text') or '').strip()
            if not text:
                continue

            is_npc_thought = False
            is_protag_thought = False
            if kind == 'thought':
                if speaker == '徐志北' and protag_thought_usable:
                    voice_who = '徐志北·心声'
                    is_protag_thought = True
                elif speaker in ('沈知韫', '苏婉青', '徐念薇') and _heroine_insight_unlocked(speaker):
                    voice_who = speaker
                    is_npc_thought = True
                else:
                    continue
            elif kind == 'narration':
                voice_who = '旁白'
            elif kind == 'dialogue':
                if speaker in ('沈知韫', '苏婉青', '徐念薇'):
                    voice_who = speaker
                elif speaker == '徐志北' and protag_usable:
                    voice_who = '徐志北'
                else:
                    continue
            elif kind == 'action':
                if action_mode == 'muted':
                    continue
                allowed_actor = (
                    speaker in ('沈知韫', '苏婉青', '徐志北', '徐念薇')
                    if action_scope == 'all'
                    else speaker in ('沈知韫', '苏婉青', '徐念薇')
                )
                if not allowed_actor:
                    continue
                voice_who = '动作' if action_mode == 'separate' else '旁白'
            else:
                continue
            if _is_explicit_empty_slot(voice_who):
                continue

            line_is_paid = _is_role_paid(voice_who, kind)
            in_ahead_window = idx >= start
            cur_offset = main_voiced_offset if (in_ahead_window and not is_npc_thought) else -1
            if in_ahead_window and not is_npc_thought:
                main_voiced_offset += 1

            # 付费轨四重安全锁：1) 未静音(已验) 2) 非流式未定稿 3) 语音导演已完工 4) 严格遵守 paid_prefetch_mode
            if line_is_paid:
                if stage == 'streaming':
                    continue
                if voice_director_pending and not polished:
                    continue
                if not in_ahead_window:
                    continue
                if paid_mode == 'off':
                    continue
                if paid_mode == 'lookahead_1':
                    # settling/committed 时 start=0 是首句，offset=1 为首句后的紧邻下一句；playback 时 start=revealed 本身即下一句（严格封顶 1 句）
                    max_off = 1 if stage in ('settling', 'committed') else 0
                    if cur_offset < 0 or cur_offset > max_off or paid_scheduled >= 1:
                        continue
                elif paid_mode == 'lookahead_2':
                    if cur_offset < 0 or cur_offset > 2 or paid_scheduled >= 2:
                        continue
                paid_scheduled += 1
            elif kind == 'dialogue' and voice_who in ('沈知韫', '苏婉青', '徐念薇'):
                # 免费档下若语音导演正在精修本幕对白，也暂缓未精修女主对白以省去重复免费队列占用
                if voice_director_pending and not polished:
                    continue

            prosody = self._compute_prewarm_prosody(text, voice_who, state_bundle) if kind == 'dialogue' else {}
            is_heroine_dialogue = kind == 'dialogue' and voice_who in ('沈知韫', '苏婉青', '徐念薇')
            ctx_hint = self._find_adjacent_action_hint(messages, idx, speaker) if is_heroine_dialogue else ''
            eff_model_sig = free_model if is_npc_thought else str((voice_cfg.get(voice_who) or {}).get('tts_model') or '')
            p_sig = f"{prosody.get('speed_scale', '')}:{prosody.get('expressive_boost', '')}:{prosody.get('intimate_level', 0)}:{ctx_hint[:16]}:{int(polished)}:{eff_model_sig}:{kind}"
            txt_hash = hashlib.sha1(text.encode('utf-8')).hexdigest()[:12]
            sig = f'{dedup_prefix}:{voice_cfg_rev}:{voice_who}:{p_sig}:{txt_hash}'
            line_sig = f'line:{dedup_prefix}:{voice_cfg_rev}:{voice_who}:{int(polished)}:{eff_model_sig}:{kind}:{txt_hash}' if dedup_prefix else ''
            # 有中控且进入 committed 定稿封口时，交由后端 prewarm_tts_items 按缓存/在途/队列幂等去重，避免曾失败句被 _prewarmed_keys 永久跳过
            bypass_local_dedup = bool(ctrl is not None and stage == 'committed')
            with self._stream_lock:
                already_prewarmed = (not bypass_local_dedup) and (
                    sig in self._prewarmed_keys or (line_sig and line_sig in self._prewarmed_keys)
                )
                if not already_prewarmed:
                    if len(self._prewarmed_keys) > 512:
                        self._prewarmed_keys.clear()
                    self._prewarmed_keys.add(sig)
                    if line_sig:
                        self._prewarmed_keys.add(line_sig)
            if already_prewarmed:
                continue

            if is_npc_thought:
                priority = 3
            elif in_ahead_window and cur_offset in (0, 1):
                priority = 1
            else:
                priority = 2

            item = {
                'speaker': voice_who,
                'text': text,
                'kind': kind,
                'seq_index': idx,
                'priority': priority,
                'curtain_required': not is_npc_thought,
            }
            if is_npc_thought:
                h_voice = str((voice_cfg.get(voice_who) or {}).get('voice') or '').strip()
                if h_voice.startswith('edge:'):
                    item.update({'rate': '-6%', 'pitch': '-2Hz', 'volume': '-15%'})
                else:
                    item.update({
                        'tts_model': free_model,
                        'normalize_loudness': False,
                        'emotion': 'soft',
                    })
            elif is_protag_thought:
                th_slot = voice_cfg.get('徐志北·心声') if isinstance(voice_cfg.get('徐志北·心声'), dict) else {}
                pr_slot = voice_cfg.get('徐志北') if isinstance(voice_cfg.get('徐志北'), dict) else {}
                th_v = str(th_slot.get('voice') or '').strip()
                pr_v = str(pr_slot.get('voice') or '').strip()
                inherits_or_same = (not th_v or th_v == 'fish:' or (pr_v and th_v == pr_v))
                if not (th_v.startswith('edge:') or (inherits_or_same and pr_v.startswith('edge:'))):
                    if inherits_or_same:
                        item['emotion'] = 'soft'
                    item['normalize_loudness'] = False
            else:
                if voice_script:
                    item['voice_script'] = voice_script
                if polished:
                    item['skip_auto_cue'] = True
                if ctx_hint and not polished:
                    item['context_hint'] = ctx_hint
                if prosody:
                    item.update(prosody)
            candidates.append(item)
            if len(candidates) >= 40:
                break
        if candidates or (ctrl is not None and stage == 'committed' and eff_turn_id):
            try:
                if ctrl is not None:
                    ctrl.prewarm(
                        candidates,
                        turn_id=eff_turn_id,
                        cursor=start,
                        seal_plan=(stage == 'committed'),
                    )
                elif candidates:
                    fn(candidates)
            except Exception as exc:
                print(f'⚠️ TTS 预热派发失败: {type(exc).__name__}: {exc}')

    def _clear_preview(self, key=None):
        with self._stream_lock:
            if key is None:
                self._stream_preview.clear()
            else:
                self._stream_preview.pop(key, None)

    def _path(self, name):
        return self.store._path('.round-runtime/story/' + name)

    def _read(self):
        path = self._path('tasks.json')
        if not path.exists():
            return {'version': 1, 'latest': None, 'jobs': {}, 'bridge_seen': 0}
        value = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=rr._pairs)
        if value.get('version') != 1 or not isinstance(value.get('jobs'), dict):
            raise rr.RecoveryError('故事任务记录损坏，已停止任务写入')
        return value

    def _write(self, value):
        sp.prune_tasks_state(value)
        rr._atomic(self._path('tasks.json'), rr._json(value))

    def _blob(self, request_id, suffix):
        return self._path(hashlib.sha256(request_id.encode()).hexdigest() + suffix)

    def _gc_runtime_artifacts(self, state, keep_recent=3):
        """Remove orphaned per-turn cache dirs under txt文件/.story-reading/ and old .round-runtime/story blobs."""
        try:
            jobs = (state or {}).get('jobs') if isinstance(state, dict) else {}
            latest_id = (state or {}).get('latest') if isinstance(state, dict) else None
            keep_ids = set()
            terminal = []
            for jid, job in (jobs or {}).items():
                if not isinstance(job, dict):
                    continue
                st_str = str(job.get('status') or '')
                if jid == latest_id or st_str in sp.ACTIVE_JOB_STATUSES or st_str == 'refund_pending':
                    keep_ids.add(jid)
                else:
                    ts = float(job.get('committed_at') or job.get('returned_at') or job.get('created_at') or 0)
                    terminal.append((ts, jid))
            terminal.sort(key=lambda pair: (pair[0], pair[1]))
            for _, jid in terminal[-max(1, int(keep_recent)):]:
                keep_ids.add(jid)
            keep_full = {hashlib.sha256(jid.encode()).hexdigest() for jid in keep_ids}
            keep_short = {h[:32] for h in keep_full}

            story_dir = self.store._path('.round-runtime/story')
            blob_rx = re.compile(r'^([0-9a-f]{64})\.(?:context\.json|result\.txt|read-audit\.json|assembled\.json|delivery\.json|stage1\.json)$')
            if story_dir.is_dir():
                for child in story_dir.iterdir():
                    m = blob_rx.fullmatch(child.name)
                    if m and m.group(1) not in keep_full and child.is_file() and not child.is_symlink():
                        try:
                            child.unlink()
                        except OSError:
                            pass

            cache_dir = self.store._path(ir.READING_CACHE)
            if cache_dir.is_dir():
                for child in cache_dir.iterdir():
                    if re.fullmatch(r'[0-9a-f]{32}', child.name) and child.name not in keep_short and child.is_dir() and not child.is_symlink():
                        try:
                            shutil.rmtree(child, ignore_errors=True)
                        except OSError:
                            pass
        except Exception:
            pass

    def _expire(self, state):
        changed = False
        now = time.time()
        for job in state['jobs'].values():
            if job.get('status') == 'awaiting_review':
                # awaiting_review waits indefinitely for player decision (lease already released).
                continue
            if job.get('reservation') and job['status']=='generating' and job.get('lease_until',0)<now:
                sp.refund(self,state,job,'interrupted','生成超时，预扣已全额返还，可原编号重试。')
                changed = True
                continue
            if job['status'] == 'generating' and job.get('lease_until', 0) < now:
                job.update(status='interrupted', error='生成连接已中断。原行动已保留，可重试。', lease=None)
                changed = True
                continue
            # 兜底回收因进程崩溃/未捕获异常滞留超时的 validating 任务，防止预扣永久锁死存档
            if job['status'] == 'validating':
                val_since = float(job.get('validating_since') or job.get('updated_at') or 0)
                if val_since > 0 and (now - val_since) > max(180.0, float(LEASE_SECONDS) * 1.5):
                    if job.get('reservation'):
                        sp.refund(self, state, job, 'failed', '结算校验意外中断超时，预扣已自动退还，请重试。')
                    else:
                        job.update(status='failed', error='结算校验意外中断超时，请重试。', lease=None)
                    changed = True
        if changed:
            self._write(state)

    def _reset_guard(self):
        if self.store._path('.round-runtime/reset-journal.json').exists():
            raise rr.RecoveryError('新档清理尚未恢复，请停止服务并运行存档清理器.py --recover')

    def _save_epoch(self):
        path = self.store._path('.round-runtime/save-epoch.json')
        if not path.exists():
            return 'legacy'
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            if value.get('version') != 1 or not re.fullmatch(r'[0-9a-f]{32}', value.get('epoch', '')):
                raise ValueError('invalid save epoch')
            return value['epoch']
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise rr.RecoveryError('新档标识无效，请检查清理器恢复记录') from exc

    def _prefs_epoch(self):
        prefs = ir.load_story_prefs(self.root)
        z0_slice = {
            'protagonist_style': prefs.get('protagonist_style', 'natural'),
            'custom_rules_enabled': bool(prefs.get('custom_rules_enabled', False)),
            'custom_rules_position': prefs.get('custom_rules_position', 'append'),
            'custom_rules_text': prefs.get('custom_rules_text', ''),
        }
        return rr._digest(rr._json(z0_slice))[:16]

    def start(self):
        self._reset_guard()
        with self.start_lock:
            if self.started:
                return
            with self.store._locked():
                state = self._read()
                try:
                    cur_epoch = self._save_epoch()
                    cl = scluster.load_cluster(self.root, save_epoch=cur_epoch)
                    cluster_req_ids = {
                        str(b.get('request_id') or '')
                        for b in (cl.get('beats') or [])
                        if isinstance(b, dict) and b.get('request_id')
                    }
                    cluster_beat_ids = {
                        str(b.get('id') or '')
                        for b in (cl.get('beats') or [])
                        if isinstance(b, dict) and b.get('id')
                    }
                except Exception:
                    cluster_req_ids = set()
                    cluster_beat_ids = set()
                # Crash-recovery reconciliation 1: if a committed cluster_seal already settled these beats, clear stale pending-cluster.json
                if cluster_req_ids or cluster_beat_ids:
                    already_sealed = False
                    for job in state['jobs'].values():
                        if job.get('status') == 'committed' and job.get('cluster_seal'):
                            cb = job.get('cluster_batch') if isinstance(job.get('cluster_batch'), dict) else {}
                            cb_bids = {str(x) for x in (cb.get('beat_ids') or ()) if x}
                            cb_rids = {str(x) for x in (cb.get('request_ids') or ()) if x}
                            if (cb_bids and (cb_bids & cluster_beat_ids)) or (cb_rids and (cb_rids & cluster_req_ids)):
                                already_sealed = True
                                break
                    if already_sealed:
                        scluster.clear_cluster(self.root)
                        cluster_req_ids = set()
                # Crash-recovery reconciliation 2: promote orphaned undo-pending snapshot of latest committed job (never for cluster_buffered beats)
                latest_id_rec = state.get('latest')
                latest_job_rec = (state.get('jobs') or {}).get(latest_id_rec) if latest_id_rec else None
                if isinstance(latest_job_rec, dict) and latest_job_rec.get('status') == 'committed' and self._has_pending_undo(latest_id_rec):
                    if latest_job_rec.get('cluster_buffered'):
                        self._discard_pending_undo(latest_id_rec)
                    else:
                        self._promote_pending_undo(latest_id_rec)
                if cluster_req_ids:
                    for job in list(state['jobs'].values()):
                        if (
                            str(job.get('request_id') or '') in cluster_req_ids
                            and job.get('status') in ('preparing', 'queued', 'generating', 'interrupted')
                        ):
                            try:
                                sp.release_cluster_beat_reservation(self, state, job)
                            except Exception:
                                res = job.get('reservation')
                                if isinstance(res, dict):
                                    res['status'] = 'buffered'
                                    res.pop('before_memory', None)
                                    res.pop('before_save_state', None)
                                job.update(status='committed', error='', lease=None, cluster_buffered=True)
                                self._write(state)
                            jrid_cl = str(job.get('request_id') or '')
                            if jrid_cl and self._has_pending_undo(jrid_cl):
                                self._discard_pending_undo(jrid_cl)
                for job in state['jobs'].values():
                    if job.get('reservation') and job['status']=='preparing':
                        sp.refund(self,state,job,'interrupted','准备过程被中断，预扣已返还。')
                pending = [key for key, job in state['jobs'].items() if job['status'] == 'validating']
            for key in pending:
                self._finish(key)
            self.started = True

    def _public(self, job):
        if job is None:
            return None
        value = {key: val for key, val in job.items()
                if key not in {'lease', 'lease_until', 'before_panel', 'reservation', 'settlement', 'generation_model', 'created_at', 'claimed_at', 'returned_at', 'validation_started_at', 'committed_at', 'timing', 'drift_retry_guidance'}}
        timing = job.get('timing') or {}
        if isinstance(timing, dict):
            safe_timing = {key: timing[key] for key in ('queue_ms', 'generation_ms', 'settlement_ms', 'preflight_ms', 'acceptance_ms', 'generation_passes', 'settlement_passes', 'model_id', 'settlement_model_id') if key in timing}
            if safe_timing:
                value['timing'] = safe_timing
        if job.get('reservation'):
            value['reservation'] = {'status':job['reservation']['status'], 'quote':job['reservation']['quote']}
        return value

    def _expected_plugin_version(self):
        manifest_path = self.root / 'scene_chat_dev/local.story.operit_bridge/manifest.json'
        try:
            st = manifest_path.stat()
        except OSError:
            return '2.3.7'
        cached = getattr(self, '_plugin_ver_cache', None)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]
        try:
            ver = str(json.loads(manifest_path.read_text(encoding='utf-8')).get('version') or '').strip() or '2.3.7'
        except Exception:
            ver = '2.3.7'
        self._plugin_ver_cache = (st.st_mtime_ns, st.st_size, ver)
        return ver

    @staticmethod
    def _identify_runner(runtime=None, model=None):
        rt = runtime if isinstance(runtime, dict) else {}
        md = model if isinstance(model, dict) else (rt.get('model') if isinstance(rt.get('model'), dict) else {})
        if str(rt.get('worker_kind') or '').strip().lower() == 'agy':
            return 'agy'
        if str(rt.get('plugin_version') or '').strip().endswith('-agy'):
            return 'agy'
        if str((md or {}).get('provider_id') or '').strip().lower() == 'antigravity':
            return 'agy'
        return 'operit'

    def _get_runners_map(self, state):
        raw = state.get('bridge_runners')
        runners = {}
        if isinstance(raw, dict):
            for k in ('agy', 'operit'):
                if isinstance(raw.get(k), dict):
                    runners[k] = dict(raw[k])
        if not runners:
            mon = state.get('bridge_monitor')
            mod = state.get('bridge_model')
            seen = float(state.get('bridge_seen') or 0)
            if isinstance(mon, dict) or mod or seen > 0:
                kind = self._identify_runner(runtime=mon, model=mod)
                runners[kind] = {
                    'monitor': dict(mon) if isinstance(mon, dict) else None,
                    'model': mod,
                    'seen': seen,
                }
        return runners

    def _runner_presence(self, bucket, now, runner_key=None):
        wait_ts = float(getattr(self, '_runner_wait_at', {}).get(runner_key, 0.0)) if runner_key else 0.0
        if not isinstance(bucket, dict):
            present = (now - wait_ts < 40) if wait_ts > 0 else False
            return present, present
        mon = bucket.get('monitor') if isinstance(bucket.get('monitor'), dict) else None
        seen = float(bucket.get('seen') or 0)
        if mon:
            recv = float(mon.get('received_at') or 0)
            present = (now - recv < 45) or (now - seen < 45) or (wait_ts > 0 and now - wait_ts < 40)
            healthy = (
                present
                and bool(mon.get('running'))
                and mon.get('phase') in ('ready', 'generating')
                and not str(mon.get('last_error') or '').strip()
            )
            return present, healthy
        present = (seen > 0 and now - seen < 45) or (wait_ts > 0 and now - wait_ts < 40)
        return present, present

    def _resolve_active_runner(self, state, now=None):
        now = time.time() if now is None else now
        pref = ir.load_story_prefs(self.root).get('worker_runner', 'auto')
        if pref in ('agy', 'operit'):
            return pref
        runners = self._get_runners_map(state)
        agy_present, agy_healthy = self._runner_presence(runners.get('agy'), now, 'agy')
        op_present, op_healthy = self._runner_presence(runners.get('operit'), now, 'operit')
        if agy_healthy:
            return 'agy'
        if op_healthy:
            return 'operit'
        if agy_present:
            return 'agy'
        if op_present:
            return 'operit'
        return 'agy' if self._agy_config_path().is_file() else 'operit'

    def _runner_summary(self, bucket, now, runner_key=None):
        present, healthy = self._runner_presence(bucket, now, runner_key)
        mon = bucket.get('monitor') if isinstance(bucket, dict) and isinstance(bucket.get('monitor'), dict) else None
        mod = bucket.get('model') if isinstance(bucket, dict) and isinstance(bucket.get('model'), dict) else None
        if not mod and mon and isinstance(mon.get('model'), dict):
            mod = mon.get('model')
        return {
            'present': bool(present),
            'online': bool(healthy),
            'phase': (mon.get('phase') if (mon and present) else ('legacy' if present else 'offline')),
            'model_id': str((mod or {}).get('model_id') or ''),
            'plugin_version': str((mon or {}).get('plugin_version') or ''),
            'last_error': str((mon or {}).get('last_error') or '') if present else '',
        }

    def _bridge_view(self, state):
        now = time.time()
        expected_ver = self._expected_plugin_version()
        pref = ir.load_story_prefs(self.root).get('worker_runner', 'auto')
        runners = self._get_runners_map(state)
        active_runner = self._resolve_active_runner(state, now=now)
        active_bucket = runners.get(active_runner) or {}
        monitor = active_bucket.get('monitor') if isinstance(active_bucket.get('monitor'), dict) else None
        active_seen = float(active_bucket.get('seen') or 0)
        active_wait = float(getattr(self, '_runner_wait_at', {}).get(active_runner, 0.0))
        command = dict(state['bridge_control']) if state.get('bridge_control') else None
        if command and command['status'] == 'requested' and now - command['issued_at'] > 120:
            command['status'] = 'expired'
        runners_summary = {
            'agy': self._runner_summary(runners.get('agy'), now, 'agy'),
            'operit': self._runner_summary(runners.get('operit'), now, 'operit'),
        }
        route_meta = {
            'worker_runner': pref,
            'active_runner': active_runner,
            'runners': runners_summary,
        }
        if not monitor:
            connected = (now - active_seen < 45) or (active_wait > 0 and now - active_wait < 40)
            return {'present': connected, 'phase': 'legacy' if connected else 'offline',
                    'running': connected, 'busy': False, 'last_error': '',
                    'worker_kind': 'agy' if active_runner == 'agy' else 'operit',
                    'expected_plugin_version': expected_ver, 'control': command,
                    **route_meta}
        present = (
            (now - float(monitor.get('received_at') or 0) < 45)
            or (now - active_seen < 45)
            or (active_wait > 0 and now - active_wait < 40)
        )
        extra = {}
        for opt_key in (
            'worker_kind', 'dual_stage', 'primary_model_mode', 'primary_function_type',
            'settlement_function_type', 'settlement_model', 'settlement_fallback',
            'settlement_thinking', 'settlement_thinking_mode', 'available_models', 'function_bindings',
            'auto_delete_old_chats', 'last_cleanup', 'quota',
        ):
            if opt_key in monitor:
                extra[opt_key] = monitor[opt_key]
        if 'worker_kind' not in extra:
            extra['worker_kind'] = 'agy' if active_runner == 'agy' else 'operit'
        if 'settlement_thinking_mode' not in extra and 'settlement_thinking' in extra:
            extra['settlement_thinking_mode'] = 'on' if extra['settlement_thinking'] else 'off'
        return {'present': present,
                **{key: monitor[key] for key in ('running', 'busy', 'last_error', 'plugin_version')},
                'expected_plugin_version': expected_ver,
                'session': monitor.get('session'), **extra,
                'phase': monitor['phase'] if present else 'offline', 'control': command,
                **route_meta}

    def _agy_config_path(self):
        return self.root / 'agy_worker_config.json'

    @staticmethod
    def _mask_secret(raw):
        s = str(raw or '').strip()
        if not s:
            return ''
        if len(s) <= 8:
            return s[:2] + '••••'
        return s[:4] + '••••' + s[-4:]

    def agy_config_view(self):
        import agy_story_worker as agy_w
        cfg_path = self._agy_config_path()
        cfg = agy_w.load_config(cfg_path)
        p = cfg.get('primary') or {}
        s = cfg.get('session') or {}
        st = cfg.get('settlement') or {}
        fu = cfg.get('fusion') or {}
        mb_cfg = cfg.get('micro_beat') or {}
        vd_cfg = cfg.get('voice_director') or {}
        rule_files = [name for name, _body in agy_w.collect_project_rule_files()]
        api_key = str(st.get('api_key') or '').strip()
        mb_api_key = str(mb_cfg.get('api_key') or '').strip()
        vd_api_key = str(vd_cfg.get('api_key') or '').strip()
        fu_target = str(fu.get('target') or 'secondary').strip().lower()
        if fu_target not in ('secondary', 'primary'):
            fu_target = 'secondary'
        mb_prov = str(mb_cfg.get('provider') or 'follow_settlement').strip().lower()
        if mb_prov == 'custom':
            mb_prov = 'custom_api'
        if mb_prov not in ('follow_settlement', 'custom_api', 'antigravity'):
            mb_prov = 'follow_settlement'
        mb_channel = agy_w.resolve_micro_beat_channel(cfg)
        vd_channel = agy_w.resolve_voice_director_channel(cfg)
        return {
            'config_exists': cfg_path.is_file(),
            'primary': {
                'model_id': str(p.get('model_id') or 'gemini-4-neon-high'),
                'include_project_rules': bool(p.get('include_project_rules', True)),
                'rules_token_budget': int(p.get('rules_token_budget') or 16500),
                'turn_timeout_seconds': int(p.get('turn_timeout_seconds') or 300),
                'project_rules_files': rule_files,
            },
            'session': {
                'policy': str(s.get('policy') or 'continuous'),
                'max_turns': int(s.get('max_turns') or 12),
            },
            'settlement': {
                'protocol': str(st.get('protocol') or 'openai').lower(),
                'agy_model_id': str(st.get('agy_model_id') or 'gemini-4-carbon-low'),
                'agy_max_turns': int(st.get('agy_max_turns') or 8),
                'base_url': str(st.get('base_url') or ''),
                'model_id': str(st.get('model_id') or ''),
                'provider_name': str(st.get('provider_name') or '副模型 API'),
                'thinking_mode': str(st.get('thinking_mode') or 'auto'),
                'temperature': st.get('temperature', 0.2),
                'max_tokens': int(st.get('max_tokens') or 4096),
                'api_key_configured': bool(api_key),
                'api_key_masked': self._mask_secret(api_key),
            },
            'fusion': {
                'target': fu_target,
                'timeout_seconds': int(fu.get('timeout_seconds') or 90),
            },
            'micro_beat': {
                'provider': mb_prov,
                'agy_model_id': str(mb_cfg.get('agy_model_id') or 'gemini-4-carbon-low'),
                'protocol': str(mb_cfg.get('protocol') or 'openai').strip().lower(),
                'base_url': str(mb_cfg.get('base_url') or ''),
                'model_id': str(mb_cfg.get('model_id') or ''),
                'timeout_seconds': int(mb_cfg.get('timeout_seconds') or 24),
                'max_tokens': int(mb_cfg.get('max_tokens') or 360),
                'temperature': mb_cfg.get('temperature', 0.65),
                'api_key_configured': bool(mb_api_key),
                'api_key_masked': self._mask_secret(mb_api_key),
                'channel_ready': bool(mb_channel.get('ready')),
                'channel_kind': str(mb_channel.get('kind') or 'none'),
                'channel_model_id': str(mb_channel.get('model_id') or ''),
                'channel_reason': str(mb_channel.get('reason') or ''),
            },
            'voice_director': {
                'mode': vd.normalize_mode(vd_cfg.get('mode'), default='off'),
                'provider': vd.normalize_provider(vd_cfg.get('provider'), default='follow_settlement'),
                'agy_model_id': str(vd_cfg.get('agy_model_id') or 'gemini-4-carbon-low'),
                'protocol': str(vd_cfg.get('protocol') or 'openai').strip().lower(),
                'base_url': str(vd_cfg.get('base_url') or ''),
                'model_id': str(vd_cfg.get('model_id') or ''),
                'timeout_seconds': int(vd_cfg.get('timeout_seconds') or 12),
                'max_tokens': int(vd_cfg.get('max_tokens') or 1400),
                'temperature': vd_cfg.get('temperature', 0.45),
                'api_key_configured': bool(vd_api_key),
                'api_key_masked': self._mask_secret(vd_api_key),
                'channel_ready': bool(vd_channel.get('ready')),
                'channel_kind': str(vd_channel.get('kind') or 'none'),
                'channel_model_id': str(vd_channel.get('model_id') or ''),
                'channel_reason': str(vd_channel.get('reason') or ''),
            },
        }

    def update_agy_config(self, body):
        import agy_story_worker as agy_w
        if not isinstance(body, dict):
            raise rr.RoundError('Antigravity 配置载荷必须为 JSON 对象')
        allowed_top = {'primary', 'session', 'settlement', 'fusion', 'micro_beat', 'voice_director'}
        if set(body) - allowed_top:
            raise rr.RoundError('Antigravity 配置包含未知字段')
        cfg_path = self._agy_config_path()
        with self.store._locked():
            cfg = agy_w.load_config(cfg_path)
            if isinstance(body.get('primary'), dict):
                pin = body['primary']
                if 'model_id' in pin:
                    mid = str(pin['model_id'] or '').strip()
                    if not mid or len(mid) > 128:
                        raise rr.RoundError('主模型标识无效')
                    cfg['primary']['model_id'] = mid
                if 'include_project_rules' in pin:
                    if type(pin['include_project_rules']) is not bool:
                        raise rr.RoundError('项目规则同步开关须为布尔值')
                    cfg['primary']['include_project_rules'] = pin['include_project_rules']
            if isinstance(body.get('session'), dict):
                sin = body['session']
                if 'policy' in sin:
                    pol = str(sin['policy'] or '')
                    if pol not in ('continuous', 'service_restart', 'per_action'):
                        raise rr.RoundError('会话策略无效')
                    cfg['session']['policy'] = pol
                if 'max_turns' in sin:
                    mt = sin['max_turns']
                    if type(mt) is not int or not 2 <= mt <= 30:
                        raise rr.RoundError('自动切窗轮数须为 2～30 的整数')
                    cfg['session']['max_turns'] = mt
            if isinstance(body.get('settlement'), dict):
                stin = body['settlement']
                if 'protocol' in stin:
                    proto = str(stin['protocol'] or '').strip().lower()
                    if proto not in ('antigravity', 'openai', 'gemini', 'anthropic'):
                        raise rr.RoundError('副模型协议须为 antigravity / openai / gemini / anthropic')
                    cfg['settlement']['protocol'] = proto
                if 'agy_model_id' in stin:
                    amid = str(stin['agy_model_id'] or '').strip()
                    if not amid or len(amid) > 128:
                        raise rr.RoundError('Antigravity 副模型标识无效')
                    cfg['settlement']['agy_model_id'] = amid
                if 'agy_max_turns' in stin:
                    amt = stin['agy_max_turns']
                    if type(amt) is not int or not 1 <= amt <= 20:
                        raise rr.RoundError('Antigravity 副模型自动清窗轮数须为 1～20 的整数')
                    cfg['settlement']['agy_max_turns'] = amt
                if 'base_url' in stin:
                    bu = str(stin['base_url'] or '').strip()
                    if len(bu) > 512 or (bu and not re.match(r'^https?://', bu, re.I)):
                        raise rr.RoundError('副模型 API Base URL 须以 http:// 或 https:// 开头')
                    cfg['settlement']['base_url'] = bu
                if 'model_id' in stin:
                    sm = str(stin['model_id'] or '').strip()
                    if len(sm) > 256:
                        raise rr.RoundError('副模型名称过长')
                    cfg['settlement']['model_id'] = sm
                if 'provider_name' in stin:
                    pn = str(stin['provider_name'] or '').strip()
                    if len(pn) > 80:
                        raise rr.RoundError('副模型渠道名称过长')
                    cfg['settlement']['provider_name'] = pn or '副模型 API'
                if 'thinking_mode' in stin:
                    tm = str(stin['thinking_mode'] or '').strip().lower()
                    if tm not in ('auto', 'off', 'on'):
                        raise rr.RoundError('副模型思考模式须为 auto / off / on')
                    cfg['settlement']['thinking_mode'] = tm
                if stin.get('clear_api_key') is True:
                    cfg['settlement']['api_key'] = ''
                elif 'api_key' in stin:
                    ak = str(stin['api_key'] or '').strip()
                    if ak:
                        if len(ak) > 512:
                            raise rr.RoundError('副模型 API Key 过长')
                        cfg['settlement']['api_key'] = ak
            if isinstance(body.get('fusion'), dict):
                fuin = body['fusion']
                cfg.setdefault('fusion', {'target': 'secondary', 'timeout_seconds': 90})
                if 'target' in fuin:
                    ft = str(fuin['target'] or '').strip().lower()
                    if ft not in ('secondary', 'primary'):
                        raise rr.RoundError('道具融合模型目标须为 secondary（副模型）或 primary（主模型）')
                    cfg['fusion']['target'] = ft
                if 'timeout_seconds' in fuin:
                    ts = fuin['timeout_seconds']
                    if type(ts) is not int or not 15 <= ts <= 180:
                        raise rr.RoundError('融合超时时间须为 15～180 秒的整数')
                    cfg['fusion']['timeout_seconds'] = ts
            if isinstance(body.get('micro_beat'), dict):
                mbin = body['micro_beat']
                cfg.setdefault('micro_beat', agy_w.default_config()['micro_beat'])
                if 'provider' in mbin:
                    mp = str(mbin['provider'] or '').strip().lower()
                    if mp == 'custom':
                        mp = 'custom_api'
                    if mp not in ('follow_settlement', 'custom_api', 'antigravity'):
                        raise rr.RoundError('快探与手机通道须为 follow_settlement / antigravity / custom_api')
                    cfg['micro_beat']['provider'] = mp
                if 'agy_model_id' in mbin:
                    ma = str(mbin['agy_model_id'] or '').strip()
                    if not ma or len(ma) > 128:
                        raise rr.RoundError('快探与手机 Antigravity 模型标识无效')
                    cfg['micro_beat']['agy_model_id'] = ma
                if 'protocol' in mbin:
                    mproto = str(mbin['protocol'] or '').strip().lower()
                    if mproto not in ('openai', 'gemini', 'anthropic'):
                        raise rr.RoundError('快探与手机独立 API 协议须为 openai / gemini / anthropic')
                    cfg['micro_beat']['protocol'] = mproto
                if 'base_url' in mbin:
                    mbu = str(mbin['base_url'] or '').strip()
                    if len(mbu) > 512 or (mbu and not re.match(r'^https?://', mbu, re.I)):
                        raise rr.RoundError('快探与手机 API Base URL 须以 http:// 或 https:// 开头')
                    cfg['micro_beat']['base_url'] = mbu
                if 'model_id' in mbin:
                    mmid = str(mbin['model_id'] or '').strip()
                    if len(mmid) > 256:
                        raise rr.RoundError('快探与手机模型名称过长')
                    cfg['micro_beat']['model_id'] = mmid
                if 'timeout_seconds' in mbin:
                    mts = mbin['timeout_seconds']
                    if type(mts) is not int or not 8 <= mts <= 60:
                        raise rr.RoundError('快探与手机超时时间须为 8～60 秒的整数')
                    cfg['micro_beat']['timeout_seconds'] = mts
                if 'max_tokens' in mbin:
                    mmt = mbin['max_tokens']
                    if type(mmt) is not int or not 180 <= mmt <= 600:
                        raise rr.RoundError('快探与手机最大输出 Token 须为 180～600 的整数')
                    cfg['micro_beat']['max_tokens'] = mmt
                if mbin.get('clear_api_key') is True:
                    cfg['micro_beat']['api_key'] = ''
                elif 'api_key' in mbin:
                    mak = str(mbin['api_key'] or '').strip()
                    if mak:
                        if len(mak) > 512:
                            raise rr.RoundError('快探与手机 API Key 过长')
                        cfg['micro_beat']['api_key'] = mak
            if isinstance(body.get('voice_director'), dict):
                vdin = body['voice_director']
                cfg.setdefault('voice_director', agy_w.default_config()['voice_director'])
                if 'mode' in vdin:
                    vm = str(vdin['mode'] or '').strip().lower()
                    if vm not in vd.VALID_MODES:
                        raise rr.RoundError('语音导演开关须为 off / smart / always')
                    cfg['voice_director']['mode'] = vm
                if 'provider' in vdin:
                    vp = str(vdin['provider'] or '').strip().lower()
                    if vp not in vd.VALID_PROVIDERS:
                        raise rr.RoundError('语音导演通道须为 follow_settlement / custom_api / antigravity')
                    cfg['voice_director']['provider'] = vp
                if 'agy_model_id' in vdin:
                    va = str(vdin['agy_model_id'] or '').strip()
                    if not va or len(va) > 128:
                        raise rr.RoundError('语音导演 Antigravity 模型标识无效')
                    cfg['voice_director']['agy_model_id'] = va
                if 'protocol' in vdin:
                    vproto = str(vdin['protocol'] or '').strip().lower()
                    if vproto not in ('openai', 'gemini', 'anthropic'):
                        raise rr.RoundError('语音导演独立 API 协议须为 openai / gemini / anthropic')
                    cfg['voice_director']['protocol'] = vproto
                if 'base_url' in vdin:
                    vbu = str(vdin['base_url'] or '').strip()
                    if len(vbu) > 512 or (vbu and not re.match(r'^https?://', vbu, re.I)):
                        raise rr.RoundError('语音导演 API Base URL 须以 http:// 或 https:// 开头')
                    cfg['voice_director']['base_url'] = vbu
                if 'model_id' in vdin:
                    vmid = str(vdin['model_id'] or '').strip()
                    if len(vmid) > 256:
                        raise rr.RoundError('语音导演模型名称过长')
                    cfg['voice_director']['model_id'] = vmid
                if 'timeout_seconds' in vdin:
                    vts = vdin['timeout_seconds']
                    if type(vts) is not int or not 5 <= vts <= 60:
                        raise rr.RoundError('语音导演超时时间须为 5～60 秒的整数')
                    cfg['voice_director']['timeout_seconds'] = vts
                if vdin.get('clear_api_key') is True:
                    cfg['voice_director']['api_key'] = ''
                elif 'api_key' in vdin:
                    vak = str(vdin['api_key'] or '').strip()
                    if vak:
                        if len(vak) > 512:
                            raise rr.RoundError('语音导演 API Key 过长')
                        cfg['voice_director']['api_key'] = vak
            agy_w.save_config(cfg_path, cfg)
        self.hub.publish('bridge_control', {'action': 'reload_agy_config'}, wake_worker=True)
        return self.agy_config_view()

    def retake_voice_director_line(self, body):
        """On-demand single-line Voice Director polish for a specific tier (works on preview or persisted history)."""
        import agy_story_worker as agy_w
        self.start()
        if not isinstance(body, dict):
            raise rr.RoundError('单句精修请求体无效')
        msg_idx = body.get('message_index')
        if type(msg_idx) is not int or msg_idx < 0:
            raise rr.RoundError('message_index 须为非负整数')
        seg_id = str(body.get('segment_id') or '').strip()
        req_id = str(body.get('request_id') or '').strip()
        req_epoch = str(body.get('save_epoch') or '').strip()
        with self.store._locked():
            cur_epoch_before = self._save_epoch()
            if req_epoch and req_epoch != cur_epoch_before:
                raise rr.ConflictError('存档已切换，请刷新后再执行导演精修')
        voice_prof = vd.read_active_voice_profile(self.root)
        tier = vd.normalize_tier(body.get('tier') or voice_prof['tier'], default=voice_prof['tier'])
        tts_model = str(body.get('tts_model') or '').strip()
        if not tts_model:
            if tier == 'drama':
                tts_model = 'drama-3'
            elif tier == 'pro':
                tts_model = 's3-pro' if voice_prof.get('is_xml_native', True) else 's2.1-pro'
            else:
                tts_model = 's3-pro-free' if voice_prof.get('is_xml_native', True) else 's2.1-pro-free'

        cfg = agy_w.load_config(self._agy_config_path())
        channel = agy_w.resolve_voice_director_channel(cfg)
        if not channel.get('ready'):
            raise rr.RoundError(str(channel.get('reason') or '请先在「AI 连接」配置外部副模型 API 或语音导演通道'))

        target_msgs = None
        source_kind = ''
        disk_record_path = None
        if req_id:
            with self._stream_lock:
                pv = self._stream_preview.get(req_id)
                if isinstance(pv, dict) and isinstance(pv.get('messages'), list):
                    target_msgs = copy.deepcopy(pv['messages'])
                    source_kind = 'preview'
        if target_msgs is None and seg_id:
            with self.store._locked():
                if self._save_epoch() != cur_epoch_before:
                    raise rr.ConflictError('存档已切换，请刷新后再执行导演精修')
                # 优先查 .round-runtime/interaction/*.json（与 recent_rows_page 读取优先级保持一致）
                for p in reversed(ir.records(self.store)):
                    try:
                        row = rr.load_request(p.read_text(encoding='utf-8'))
                    except Exception:
                        continue
                    if isinstance(row, dict) and str(row.get('id') or '') == seg_id and isinstance(row.get('messages'), list):
                        target_msgs = copy.deepcopy(row['messages'])
                        source_kind = 'segment'
                        disk_record_path = p
                        break
                if target_msgs is None:
                    _, _, recent = save_store.load_bundle(self.root)
                    segs = recent.get('segments') if isinstance(recent, dict) else []
                    for seg in segs or []:
                        if isinstance(seg, dict) and str(seg.get('id') or '') == seg_id and isinstance(seg.get('messages'), list):
                            target_msgs = copy.deepcopy(seg['messages'])
                            source_kind = 'segment'
                            break
                if target_msgs is None:
                    cl_now = scluster.load_cluster(self.root, save_epoch=cur_epoch_before)
                    for beat in (cl_now.get('beats') or []):
                        if isinstance(beat, dict) and str(beat.get('id') or '') == seg_id and isinstance(beat.get('messages'), list):
                            target_msgs = copy.deepcopy(beat['messages'])
                            source_kind = 'cluster'
                            break
        if target_msgs is None or msg_idx >= len(target_msgs):
            raise rr.RoundError('未找到目标台词节点')
        target_msg = target_msgs[msg_idx]
        if target_msg.get('kind') != 'dialogue' or target_msg.get('speaker') not in vd.VOICED_HEROINES:
            raise rr.RoundError('仅支持对三大女主对白执行导演精修')

        raw_il = body.get('intimate_level', 0)
        try:
            intimate_level = max(0, min(4, int(raw_il or 0)))
        except (TypeError, ValueError):
            raise rr.RoundError('intimate_level 须为 0～4 的整数')
        story_prefs = ir.load_story_prefs(self.root)
        eff_agy_bin = None
        if channel.get('kind') == 'antigravity':
            try:
                eff_agy_bin = agy_w.resolve_agy_bin(str((cfg.get('primary') or {}).get('agy_bin') or 'agy'))
            except Exception as exc:
                raise rr.RoundError(f'语音导演通道需要本地 agy 可执行文件：{exc}') from exc
        vd_rt_kwargs = {}
        try:
            with self.store._locked():
                rt_files = self.store._files()
                rt_bundle, _, rt_recent = save_store.load_bundle(self.root, rt_files)
                rt_view = ir.view(self.store)
            rt_cast = [str(m.get('speaker') or '') for m in target_msgs if isinstance(m, dict) and m.get('kind') == 'dialogue']
            rt_cast = list(dict.fromkeys([c for c in rt_cast if c in save_store.HEROINES] + list(rt_view.get('cast') or ())))
            rt_intl = rt_view.get('intimate') if isinstance(rt_view.get('intimate'), dict) else (rt_bundle.get('intimate') or {})
            rt_panels = rt_bundle.get('panels') or rt_view.get('panels')
            if source_kind == 'cluster':
                rt_cl = scluster.load_cluster(self.root, save_epoch=self._save_epoch())
                rt_sh = scluster.compute_shadow_physiology(rt_bundle, rt_cl) if (rt_cl and rt_cl.get('beats')) else None
                if rt_sh:
                    rt_sh_st = scluster.apply_shadow_physiology_to_state(rt_bundle, rt_sh)
                    if isinstance(rt_sh_st.get('intimate'), dict):
                        rt_intl = rt_sh_st['intimate']
                    if rt_sh_st.get('panels'):
                        rt_panels = rt_sh_st['panels']
            rt_priv = str(rt_intl.get('privacy') or 'open_public')
            rt_int_act = bool(intimate_level > 0 or rt_intl.get('scene_active'))
            rt_buffs = rt_bundle.get('buffs') or rt_view.get('buffs')
            rt_phys = rt_view.get('physiology')
            rt_vig = rt_bundle.get('vigilance') or rt_view.get('vigilance')
            rt_skills = set((rt_bundle.get('mechanics') or {}).get('host_skills') or ())
            rt_eng = rr._engine(self.root, self.root)
            vd_rt_kwargs = {
                'recent_tags': vd.extract_recent_repeated_tags((rt_recent or {}).get('segments') or ()),
                'desire_tiers': vd.build_heroine_desire_voice_tiers(rt_panels, rt_cast),
                'depravity_tiers': vd.build_heroine_depravity_voice_tiers(rt_panels, rt_cast, privacy=rt_priv, intimate_active=rt_int_act),
                'shame_tiers': vd.build_heroine_shame_voice_tiers(rt_panels, rt_cast, acute_shame_map=rt_intl.get('acute_shame'), intimate_active=rt_int_act),
                'orgasm_tiers': vd.build_heroine_orgasm_voice_tiers(rt_panels, rt_intl, rt_cast, intimate_active=rt_int_act),
                'wetness_tiers': vd.build_heroine_wetness_voice_tiers(rt_panels, rt_intl, rt_cast, privacy=rt_priv, intimate_active=rt_int_act),
                'creampie_tiers': vd.build_heroine_creampie_voice_tiers(rt_panels, rt_buffs, rt_phys, rt_cast, privacy=rt_priv),
                'body_dev_tiers': vd.build_heroine_body_dev_voice_tiers(rt_panels, rt_intl, rt_cast, intimate_active=rt_int_act, privacy=rt_priv),
                'stamina_tiers': vd.build_heroine_stamina_voice_tiers(rt_panels, rt_intl, rt_cast, intimate_active=rt_int_act),
                'control_tiers': vd.build_heroine_control_voice_tiers(rt_panels, rt_intl, rt_cast, intimate_active=rt_int_act, privacy=rt_priv, has_social_insight=('social_insight' in rt_skills)),
                'vigilance_tiers': vd.build_heroine_vigilance_voice_tiers(rt_panels, rt_vig, rt_intl, rt_cast, location=str(rt_view.get('location') or ''), intimate_active=rt_int_act),
                'item_tiers': vd.build_heroine_item_voice_tiers(
                    rt_panels, rt_buffs, rt_intl, rt_cast,
                    wardrobe_traits={h: rt_eng.collect_equipped_wardrobe_traits(rt_bundle, h) for h in save_store.HEROINES},
                    privacy=rt_priv,
                    just_expired_buffs=rt_bundle.get('just_expired_buffs'),
                    abyss_temper=(rt_bundle.get('mechanics') or {}).get('abyss_temper'),
                ),
                'cycle_tiers': vd.build_heroine_cycle_voice_tiers(rt_panels, rt_phys, rt_intl, rt_cast, intimate_active=rt_int_act),
                'hidden_tiers': vd.build_heroine_hidden_voice_tiers(rt_panels, rt_intl, rt_bundle.get('mechanics'), rt_cast, privacy=rt_priv, npc_mind=rt_bundle.get('npc_mind'), micro_states=rt_bundle.get('micro_states')),
            }
        except Exception:
            vd_rt_kwargs = {}
        res = agy_w.run_voice_director_pass(
            cfg,
            target_msgs,
            tier=tier,
            tts_model=tts_model,
            intimate_level=intimate_level,
            target_indices=[msg_idx],
            agy_bin=eff_agy_bin,
            force=True,
            custom_rules=story_prefs,
            **vd_rt_kwargs,
        )
        if not res.get('ok') or msg_idx not in (res.get('accepted') or {}):
            raise rr.RoundError(f'导演精修未通过校验：{res.get("reason") or res.get("status")}')
        polished_script = res['accepted'][msg_idx]

        # Persist back into preview OR both .round-runtime/interaction/*.json and 存档/近期演播.json
        if source_kind == 'preview' and req_id:
            with self._stream_lock:
                pv = self._stream_preview.get(req_id)
                if isinstance(pv, dict) and isinstance(pv.get('messages'), list) and msg_idx < len(pv['messages']):
                    pm = pv['messages'][msg_idx]
                    pm['voice_script'] = polished_script
                    vmap = dict(pm.get('voice_scripts') or {}) if isinstance(pm.get('voice_scripts'), dict) else {}
                    vmap[tier] = polished_script
                    pm['voice_scripts'] = vmap
                    pm['voice_director_polished'] = True
        elif source_kind == 'segment' and seg_id:
            with self.store._locked():
                if self._save_epoch() != cur_epoch_before:
                    raise rr.ConflictError('导演精修期间存档已切换或撤回，已放弃回写以防污染新档')
                wal_updates = {}
                if disk_record_path is not None and disk_record_path.is_file():
                    try:
                        drow = rr.load_request(disk_record_path.read_text(encoding='utf-8'))
                        dmsgs = drow.get('messages') if isinstance(drow, dict) else None
                        if isinstance(dmsgs, list) and msg_idx < len(dmsgs):
                            dm = dmsgs[msg_idx]
                            dm['voice_script'] = polished_script
                            vmap = dict(dm.get('voice_scripts') or {}) if isinstance(dm.get('voice_scripts'), dict) else {}
                            vmap[tier] = polished_script
                            dm['voice_scripts'] = vmap
                            dm['voice_director_polished'] = True
                            rel_disk = str(disk_record_path.resolve().relative_to(self.root.resolve())).replace('\\', '/')
                            wal_updates[rel_disk] = rr._json(drow)
                    except Exception:
                        pass
                _, _, recent = save_store.load_bundle(self.root)
                segs = recent.get('segments') if isinstance(recent, dict) else []
                changed = False
                for seg in segs or []:
                    if isinstance(seg, dict) and str(seg.get('id') or '') == seg_id:
                        smsgs = seg.get('messages')
                        if isinstance(smsgs, list) and msg_idx < len(smsgs):
                            sm = smsgs[msg_idx]
                            sm['voice_script'] = polished_script
                            vmap = dict(sm.get('voice_scripts') or {}) if isinstance(sm.get('voice_scripts'), dict) else {}
                            vmap[tier] = polished_script
                            sm['voice_scripts'] = vmap
                            sm['voice_director_polished'] = True
                            changed = True
                        break
                if changed:
                    wal_updates[rr.RECENT_PLAYBACK] = rr._json(recent)
                if wal_updates:
                    self.store._commit_files(wal_updates)
        elif source_kind == 'cluster' and seg_id:
            with self.store._locked():
                if self._save_epoch() != cur_epoch_before:
                    raise rr.ConflictError('导演精修期间存档已切换或撤回，已放弃回写以防污染新档')
                cl_save = scluster.load_cluster(self.root, save_epoch=cur_epoch_before)
                cl_changed = False
                for beat in (cl_save.get('beats') or []):
                    if isinstance(beat, dict) and str(beat.get('id') or '') == seg_id:
                        bmsgs = beat.get('messages')
                        if isinstance(bmsgs, list) and msg_idx < len(bmsgs):
                            bm = bmsgs[msg_idx]
                            bm['voice_script'] = polished_script
                            vmap = dict(bm.get('voice_scripts') or {}) if isinstance(bm.get('voice_scripts'), dict) else {}
                            vmap[tier] = polished_script
                            bm['voice_scripts'] = vmap
                            bm['voice_director_polished'] = True
                            bvs = dict(beat.get('voice_scripts') or {}) if isinstance(beat.get('voice_scripts'), dict) else {}
                            b_entries = [
                                dict(r) for r in (bvs.get('scripts') or [])
                                if isinstance(r, dict) and isinstance(r.get('idx'), int) and r.get('idx') != msg_idx
                            ]
                            b_entries.append({'idx': msg_idx, 'voice_script': polished_script})
                            b_entries.sort(key=lambda r: int(r['idx']))
                            beat['voice_scripts'] = {
                                'tier': tier,
                                'tts_model': tts_model,
                                'scripts': b_entries,
                            }
                            cl_changed = True
                        break
                if not cl_changed:
                    raise rr.ConflictError('本场连拍已落印或撤回，请刷新后再执行导演精修')
                scluster.save_cluster(self.root, cl_save)

        return {
            'ok': True,
            'tier': tier,
            'tts_model': tts_model,
            'voice_script': polished_script,
            'polished': True,
            'duration_ms': int(res.get('duration_ms') or 0),
            'stats': res.get('stats') or {},
        }

    def test_agy_settlement(self, body):
        import agy_story_worker as agy_w
        cfg = agy_w.load_config(self._agy_config_path())
        scfg = dict(cfg.get('settlement') or {})
        if isinstance(body, dict):
            over = body.get('settlement') if isinstance(body.get('settlement'), dict) else body
            for k in ('protocol', 'agy_model_id', 'base_url', 'model_id', 'provider_name'):
                if isinstance(over.get(k), str) and over[k].strip():
                    scfg[k] = over[k].strip()
            if isinstance(over.get('api_key'), str) and over['api_key'].strip():
                scfg['api_key'] = over['api_key'].strip()
        proto = str(scfg.get('protocol') or 'openai').strip().lower()
        scfg['timeout_seconds'] = min(45, int(scfg.get('timeout_seconds') or 45))
        t0 = time.monotonic()
        try:
            if proto == 'antigravity':
                agy_bin = agy_w.resolve_agy_bin((cfg.get('primary') or {}).get('agy_bin', 'agy'))
                target_model = str(scfg.get('agy_model_id') or 'gemini-4-carbon-low').strip()
                raw = agy_w.call_settlement_via_agy_oneshot(
                    agy_bin,
                    target_model,
                    'You are a JSON echo validator. Return ONLY valid JSON: {"ok": true}',
                    'Return {"ok": true}',
                    timeout=45.0,
                )
            else:
                target_model = str(scfg.get('model_id') or '')
                raw = agy_w.call_settlement_api(
                    scfg,
                    'You are a JSON echo validator. Return ONLY valid JSON: {"ok": true}',
                    'Return {"ok": true}',
                    enable_thinking=False,
                )
            parsed = agy_w.normalize_settlement_json(raw)
            ms = max(1, int((time.monotonic() - t0) * 1000))
            return {
                'ok': True,
                'latency_ms': ms,
                'protocol': proto,
                'model_id': target_model,
                'echo': parsed,
            }
        except Exception as exc:
            ms = max(1, int((time.monotonic() - t0) * 1000))
            target_model = (
                str(scfg.get('agy_model_id') or 'gemini-4-carbon-low')
                if proto == 'antigravity'
                else str(scfg.get('model_id') or '')
            )
            return {
                'ok': False,
                'latency_ms': ms,
                'protocol': proto,
                'model_id': target_model,
                'error': _redact_secret_text(exc)[:420],
            }

    def _is_agy_worker_online(self):
        """Return True if an Antigravity worker recently polled and is ready (not paused)."""
        now = time.time()
        with self.store._locked():
            state = self._read()
            runners = self._get_runners_map(state)
            agy_bucket = runners.get('agy')
        if agy_bucket is not None:
            present, _ = self._runner_presence(agy_bucket, now, 'agy')
            if not present:
                return False
            mon = agy_bucket.get('monitor') if isinstance(agy_bucket.get('monitor'), dict) else {}
            if mon.get('running') is False or str(mon.get('phase') or '') == 'paused':
                return False
            return True
        last_wait = float(getattr(self, '_runner_wait_at', {}).get('agy', 0.0) or getattr(self, '_last_worker_wait_at', 0.0) or 0.0)
        return (now - last_wait) <= 45.0 if last_wait > 0 else False

    def claim_aux_task(self, body=None):
        """Claim the oldest queued lightweight auxiliary LLM task (e.g., item fusion) for Antigravity worker."""
        self.start()
        now = time.time()
        with self._aux_lock:
            stale = [aid for aid, j in self._aux_jobs.items() if now - float(j.get('created_at') or 0) > 240.0]
            for aid in stale:
                old = self._aux_jobs.pop(aid, None)
                if old and isinstance(old.get('event'), threading.Event):
                    old['error'] = '旁路任务超时过期'
                    old['event'].set()
            queued = [j for j in self._aux_jobs.values() if j.get('status') == 'queued']
            if not queued:
                return {'aux_task': None}
            queued.sort(key=lambda x: float(x.get('created_at') or 0))
            job = queued[0]
            job['status'] = 'running'
            job['claimed_at'] = now
            return {
                'aux_task': {
                    'id': job['id'],
                    'kind': job['kind'],
                    'target': job['target'],
                    'system_prompt': job['system_prompt'],
                    'user_content': job['user_content'],
                    'timeout': job['timeout'],
                    'attempt': job['attempt'],
                }
            }

    def submit_aux_result(self, aux_id, body):
        """Receive result of a claimed auxiliary LLM task from Antigravity worker."""
        self.start()
        if not isinstance(body, dict):
            raise rr.RoundError('旁路任务结果须为 JSON 对象')
        with self._aux_lock:
            job = self._aux_jobs.get(str(aux_id or ''))
            if not job:
                return {'ok': False, 'ignored': True}
            err = str(body.get('error') or '').strip()
            job['error'] = err
            job['text'] = str(body.get('text') or '')
            job['model_id'] = str(body.get('model_id') or '')
            job['protocol'] = str(body.get('protocol') or '')
            job['duration_ms'] = int(body.get('duration_ms') or 0)
            job['status'] = 'failed' if err else 'done'
            ev = job.get('event')
            if isinstance(ev, threading.Event):
                ev.set()
            return {'ok': True}

    def _dispatch_aux_to_worker(
        self,
        kind,
        target,
        system_prompt,
        user_content,
        *,
        timeout=90.0,
        attempt=1,
        op_label='融合',
        no_loss_note='（未消耗材料）',
    ):
        aux_id = 'aux-' + secrets.token_hex(8)
        ev = threading.Event()
        job = {
            'id': aux_id,
            'kind': kind,
            'target': target,
            'system_prompt': system_prompt,
            'user_content': user_content,
            'timeout': float(timeout),
            'attempt': int(attempt),
            'status': 'queued',
            'created_at': time.time(),
            'event': ev,
            'text': '',
            'error': '',
            'model_id': '',
            'protocol': '',
            'duration_ms': 0,
        }
        with self._aux_lock:
            self._aux_jobs[aux_id] = job
        try:
            self.hub.publish('aux_task', {'aux_id': aux_id, 'kind': kind}, wake_worker=True)
            # First give the live worker a short claim window so we don't hang 90s if worker is offline/busy
            claim_window = min(6.0, float(timeout))
            fired = ev.wait(timeout=claim_window)
            if not fired:
                with self._aux_lock:
                    cur = self._aux_jobs.get(aux_id)
                    if not cur or cur.get('status') == 'queued':
                        self._aux_jobs.pop(aux_id, None)
                        return {'claimed': False}
                remaining = max(1.0, float(timeout) - claim_window)
                fired = ev.wait(timeout=remaining)
            if not fired:
                return {
                    'claimed': True,
                    'error': f'等待 Antigravity Worker 执行{op_label}超时（>{int(timeout)}s）{no_loss_note}',
                }
            return {
                'claimed': True,
                'text': job.get('text') or '',
                'error': job.get('error') or '',
                'model_id': job.get('model_id') or '',
                'protocol': job.get('protocol') or 'antigravity',
                'duration_ms': int(job.get('duration_ms') or 0),
            }
        finally:
            with self._aux_lock:
                self._aux_jobs.pop(aux_id, None)

    def save_shop_draft(self, save_epoch, items, *, query='', meta=None, bought_indices=None):
        """Store server-validated custom shop draft items in a short-lived tamper-proof memory cache."""
        now = time.monotonic()
        draft_id = 'draft-' + secrets.token_hex(8)
        with self._shop_drafts_lock:
            # Prune expired (>30 min) or excess (>32) drafts
            expired = [k for k, v in self._shop_drafts.items() if now - float(v.get('created_at', 0)) > 1800.0]
            for k in expired:
                self._shop_drafts.pop(k, None)
            if len(self._shop_drafts) >= 32:
                oldest = sorted(self._shop_drafts.items(), key=lambda kv: float(kv[1].get('created_at', 0)))
                for k, _ in oldest[:len(self._shop_drafts) - 31]:
                    self._shop_drafts.pop(k, None)
            self._shop_drafts[draft_id] = {
                'save_epoch': str(save_epoch or ''),
                'query': str(query or ''),
                'items': copy.deepcopy(list(items or [])),
                'bought_indices': set(int(i) for i in (bought_indices or ())),
                'offer_ids': [f'{draft_id}.{i}' for i in range(len(items))],
                'meta': copy.deepcopy(meta) if isinstance(meta, dict) else {},
                'created_at': now,
            }
        return draft_id

    def get_shop_draft_entry(self, draft_id, save_epoch):
        now = time.monotonic()
        with self._shop_drafts_lock:
            entry = self._shop_drafts.get(str(draft_id or '').strip())
            if not entry or now - float(entry.get('created_at', 0)) > 1800.0:
                self._shop_drafts.pop(str(draft_id or '').strip(), None)
                raise rr.RoundError('该定制草案已过期或不存在，已保留你的手填要求，请重新点击「拟定方案」')
            if entry.get('save_epoch') and str(save_epoch or '') and entry['save_epoch'] != str(save_epoch):
                raise rr.ConflictError('存档已切换，旧定制草案已失效，请重新推演')
            return copy.deepcopy(entry)

    def get_shop_draft_item(self, draft_id, save_epoch, index):
        now = time.monotonic()
        with self._shop_drafts_lock:
            entry = self._shop_drafts.get(str(draft_id or '').strip())
            if not entry or now - float(entry.get('created_at', 0)) > 1800.0:
                self._shop_drafts.pop(str(draft_id or '').strip(), None)
                raise rr.RoundError('该定制草案已过期或不存在，请重新点击「推演方案」')
            if entry.get('save_epoch') and str(save_epoch or '') and entry['save_epoch'] != str(save_epoch):
                raise rr.ConflictError('存档已切换，旧定制草案已失效，请重新推演')
            items = entry.get('items') or []
            idx = int(index)
            if not (0 <= idx < len(items)):
                raise rr.RoundError('指定的定制方案序号越界，请重新推演')
            out = copy.deepcopy(items[idx])
            out['_draft_query'] = str(entry.get('query') or '')
            out['_already_bought'] = idx in (entry.get('bought_indices') or set())
            return out

    def link_shop_draft_siblings(self, parent_id, child_id, revised):
        # Unchanged offers share a purchase across open versions of the same draft.
        with self._shop_drafts_lock:
            parent = self._shop_drafts.get(parent_id)
            child = self._shop_drafts[child_id]
            if not parent:
                raise rr.ConflictError('原草案过期，请重新拟定')
            for idx, offer in enumerate(parent['offer_ids']):
                if idx != revised:
                    child['offer_ids'][idx] = offer

    def mark_shop_draft_item_bought(self, draft_id, index):
        """Mark a draft item index as bought via direct forge commit to block duplicate buy replays."""
        with self._shop_drafts_lock:
            entry = self._shop_drafts.get(str(draft_id or '').strip())
            if entry is not None:
                offer = entry['offer_ids'][int(index)]
                for draft in self._shop_drafts.values():
                    if offer in draft['offer_ids']:
                        draft['bought_indices'].add(draft['offer_ids'].index(offer))

    def call_fusion_llm(self, system_prompt, user_content, *, target=None, attempt=1, timeout=None, kind='item_fusion', op_label='融合'):
        """Invoke configured secondary or primary model seamlessly for isolated aux tasks (fusion / custom shop forge)."""
        import agy_story_worker as agy_w
        story_prefs = ir.load_story_prefs(self.root)
        system_prompt = sc.apply_aux_settlement_custom_rules(
            system_prompt,
            story_prefs,
            task_label=f'{op_label}推演',
        )
        user_content = sc.apply_aux_settlement_custom_rules_user_tail(
            user_content,
            story_prefs,
            task_label=f'{op_label}推演',
        )
        cfg = agy_w.load_config(self._agy_config_path())
        fcfg = cfg.get('fusion') or {}
        eff_target = str(target or fcfg.get('target') or 'secondary').strip().lower()
        if eff_target not in ('secondary', 'primary'):
            eff_target = 'secondary'
        eff_timeout = max(15.0, min(180.0, float(timeout or fcfg.get('timeout_seconds') or 90)))
        scfg = dict(cfg.get('settlement') or {})
        proto = str(scfg.get('protocol') or 'openai').strip().lower()
        think_mode = str(scfg.get('thinking_mode') or 'auto').strip().lower()
        t0 = time.monotonic()
        no_loss_note = '（未消耗材料）' if kind == 'item_fusion' else '（未消耗积分与回合）'

        # Path A: Secondary model configured as external HTTP API (works directly in both Pydroid3 and Termux)
        if eff_target == 'secondary' and proto in ('openai', 'gemini', 'anthropic'):
            if not str(scfg.get('base_url') or '').strip() or not str(scfg.get('model_id') or '').strip() or not str(scfg.get('api_key') or '').strip():
                raise rr.RoundError(
                    f'副模型独立 API 尚未配置完整（请在设置中填写 Base URL / 模型 ID / API Key，或将副模型切换为 Antigravity CLI），本次{op_label}未生效{no_loss_note}'
                )
            scfg['timeout_seconds'] = min(int(eff_timeout), int(scfg.get('timeout_seconds') or 120))
            enable_thinking = (think_mode == 'on') or (think_mode == 'auto' and int(attempt) >= 2)
            mid_str = str(scfg.get('model_id') or '').strip()
            aux_max_tokens = (
                max(8192, int(scfg.get('max_tokens') or 4096))
                if (enable_thinking or agy_w._is_reasoning_model_id(mid_str))
                else max(2048, min(4096, int(scfg.get('max_tokens') or 2048)))
            )
            try:
                raw = agy_w.call_settlement_api(
                    scfg,
                    system_prompt,
                    user_content,
                    enable_thinking=enable_thinking,
                    max_tokens_override=aux_max_tokens,
                )
            except Exception as exc:
                raise rr.RoundError(f'副模型{op_label}调用失败：{str(exc)[:260]}{no_loss_note}') from exc
            return {
                'text': raw,
                'target': 'secondary',
                'protocol': proto,
                'model_id': mid_str,
                'duration_ms': max(1, int((time.monotonic() - t0) * 1000)),
            }

        # Path B: Antigravity CLI (primary model OR secondary model with protocol == 'antigravity')
        role_label = '主模型' if eff_target == 'primary' else '副模型'
        if self._is_agy_worker_online():
            res = self._dispatch_aux_to_worker(
                kind,
                eff_target,
                system_prompt,
                user_content,
                timeout=eff_timeout,
                attempt=attempt,
                op_label=op_label,
                no_loss_note=no_loss_note,
            )
            if res.get('claimed'):
                if res.get('error'):
                    raise rr.RoundError(f'{role_label}{op_label}失败：{res["error"]}{no_loss_note}')
                return {
                    'text': res.get('text') or '',
                    'target': eff_target,
                    'protocol': res.get('protocol') or 'antigravity',
                    'model_id': res.get('model_id') or '',
                    'duration_ms': int(res.get('duration_ms') or max(1, int((time.monotonic() - t0) * 1000))),
                }

        # Local Antigravity CLI fallback (when story_service itself runs in Termux/Linux with agy installed)
        try:
            agy_bin = agy_w.resolve_agy_bin((cfg.get('primary') or {}).get('agy_bin', 'agy'))
        except Exception as exc:
            raise rr.RoundError(
                f'无法调用 Antigravity {role_label}进行{op_label}：未检测到在线的 Antigravity Worker，且本机无可用 agy 命令。'
                f'请先启动 agy_story_worker.py（或在设置中配置外部副模型 API）后重试{no_loss_note}。'
            ) from exc

        if eff_target == 'primary':
            model_id = str((cfg.get('primary') or {}).get('model_id') or 'gemini-4-neon-high').strip()
        else:
            base_mid = str(scfg.get('agy_model_id') or 'gemini-4-carbon-low').strip()
            model_id = agy_w.resolve_agy_settlement_model(base_mid, int(attempt), think_mode)
        try:
            raw = agy_w.call_fusion_via_agy_oneshot(
                agy_bin,
                model_id,
                system_prompt,
                user_content,
                timeout=eff_timeout,
                kind=kind,
            )
        except Exception as exc:
            raise rr.RoundError(f'{role_label}{op_label}调用失败：{str(exc)[:260]}{no_loss_note}') from exc
        return {
            'text': raw,
            'target': eff_target,
            'protocol': 'antigravity',
            'model_id': model_id,
            'duration_ms': max(1, int((time.monotonic() - t0) * 1000)),
        }

    def bridge_control(self, body):
        self.start()
        allowed_keys = {
            'action', 'session_policy', 'dual_stage', 'settlement_function_type',
            'settlement_thinking', 'settlement_thinking_mode', 'primary_model_mode', 'primary_function_type',
            'primary_provider_id', 'primary_model_id',
            'slot', 'provider_id', 'model_id', 'use_as_settlement', 'max_turns',
            'auto_delete_old_chats',
        }
        rr._keys(body, allowed_keys, '桥接控制', {'action'})
        action = body['action']
        valid_actions = (
            'start', 'stop', 'reset_session', 'session_policy', 'dual_stage',
            'settlement_slot', 'settlement_thinking', 'primary_model',
            'bind_function_slot', 'max_turns',
            'auto_delete_old_chats', 'cleanup_old_chats', 'refresh_quota',
        )
        if action not in valid_actions:
            raise rr.RoundError('桥接控制操作无效')
        payload = {}
        if action == 'session_policy':
            if body.get('session_policy') not in ('continuous', 'service_restart', 'per_action'):
                raise rr.RoundError('会话方式无效')
            payload['session_policy'] = body['session_policy']
        elif 'session_policy' in body:
            raise rr.RoundError('仅会话设置接收session_policy')

        if action == 'dual_stage':
            if type(body.get('dual_stage')) is not bool:
                raise rr.RoundError('双阶段模式开关须为布尔值')
            payload['dual_stage'] = body['dual_stage']
        elif 'dual_stage' in body:
            raise rr.RoundError('仅双阶段控制接收dual_stage')

        if action == 'settlement_slot':
            slot = body.get('settlement_function_type')
            if not isinstance(slot, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', slot):
                raise rr.RoundError('后台结算模型槽名称无效')
            payload['settlement_function_type'] = slot
            if 'settlement_thinking_mode' in body:
                mode_val = body['settlement_thinking_mode']
                if mode_val not in ('auto', 'off', 'on'):
                    raise rr.RoundError('副模型思考模式须为 auto/off/on')
                payload['settlement_thinking_mode'] = mode_val
                payload['settlement_thinking'] = (mode_val == 'on')
            elif 'settlement_thinking' in body:
                if type(body['settlement_thinking']) is not bool:
                    raise rr.RoundError('副模型思考开关须为布尔值')
                payload['settlement_thinking'] = body['settlement_thinking']
                payload['settlement_thinking_mode'] = 'on' if body['settlement_thinking'] else 'off'
        elif 'settlement_function_type' in body:
            raise rr.RoundError('仅结算槽设置接收settlement_function_type')

        if action == 'settlement_thinking':
            if 'settlement_thinking_mode' in body:
                mode_val = body['settlement_thinking_mode']
                if mode_val not in ('auto', 'off', 'on'):
                    raise rr.RoundError('副模型思考模式须为 auto/off/on')
                payload['settlement_thinking_mode'] = mode_val
                payload['settlement_thinking'] = (mode_val == 'on')
            else:
                if type(body.get('settlement_thinking')) is not bool:
                    raise rr.RoundError('副模型思考开关须为布尔值')
                payload['settlement_thinking'] = body['settlement_thinking']
                payload['settlement_thinking_mode'] = 'on' if body['settlement_thinking'] else 'off'
        elif action != 'settlement_slot' and ('settlement_thinking' in body or 'settlement_thinking_mode' in body):
            raise rr.RoundError('仅副模型设置接收settlement_thinking')

        if action == 'primary_model':
            mode = body.get('primary_model_mode')
            if mode not in ('slot', 'fixed'):
                raise rr.RoundError('主模型模式须为slot或fixed')
            payload['primary_model_mode'] = mode
            if mode == 'slot':
                slot = body.get('primary_function_type', 'CHAT')
                if not isinstance(slot, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', slot):
                    raise rr.RoundError('主模型功能槽名称无效')
                payload['primary_function_type'] = slot
            else:
                prov = body.get('primary_provider_id')
                mod = body.get('primary_model_id')
                if not isinstance(prov, str) or not prov.strip() or len(prov) > 256:
                    raise rr.RoundError('主模型服务商标识无效')
                if not isinstance(mod, str) or not mod.strip() or len(mod) > 256:
                    raise rr.RoundError('主模型标识无效')
                payload['primary_provider_id'] = prov.strip()
                payload['primary_model_id'] = mod.strip()
        elif any(k in body for k in ('primary_model_mode', 'primary_function_type', 'primary_provider_id', 'primary_model_id')):
            raise rr.RoundError('仅主模型设置接收主模型参数')

        if action == 'bind_function_slot':
            slot = body.get('slot')
            prov = body.get('provider_id')
            mod = body.get('model_id')
            if not isinstance(slot, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', slot):
                raise rr.RoundError('目标功能槽名称无效')
            if not isinstance(prov, str) or not prov.strip() or len(prov) > 256:
                raise rr.RoundError('目标服务商标识无效')
            if not isinstance(mod, str) or not mod.strip() or len(mod) > 256:
                raise rr.RoundError('目标模型标识无效')
            payload['slot'] = slot
            payload['provider_id'] = prov.strip()
            payload['model_id'] = mod.strip()
            if 'use_as_settlement' in body:
                if type(body['use_as_settlement']) is not bool:
                    raise rr.RoundError('use_as_settlement须为布尔值')
                payload['use_as_settlement'] = body['use_as_settlement']
        elif any(k in body for k in ('slot', 'provider_id', 'model_id', 'use_as_settlement')):
            raise rr.RoundError('仅功能槽绑定操作接收slot/provider_id/model_id')

        if action == 'max_turns':
            turns = body.get('max_turns')
            if type(turns) is not int or turns < 2 or turns > 30:
                raise rr.RoundError('自动切窗轮数须为2～30之间的整数')
            payload['max_turns'] = turns
        elif 'max_turns' in body:
            raise rr.RoundError('仅切窗设置接收max_turns')

        if action == 'auto_delete_old_chats':
            if type(body.get('auto_delete_old_chats')) is not bool:
                raise rr.RoundError('自动删除旧窗开关须为布尔值')
            payload['auto_delete_old_chats'] = body['auto_delete_old_chats']
        elif 'auto_delete_old_chats' in body:
            raise rr.RoundError('仅旧窗设置接收auto_delete_old_chats')

        # Ensure no unexpected leftover keys for actions without extra fields.
        if set(body.keys()) - {'action', *payload.keys()}:
            raise rr.RoundError('桥接控制包含不支持的参数组合')

        idle_only_actions = (
            'reset_session', 'session_policy', 'dual_stage', 'settlement_slot',
            'settlement_thinking', 'primary_model', 'bind_function_slot', 'max_turns',
            'auto_delete_old_chats', 'cleanup_old_chats',
        )
        with self.store._locked():
            state = self._read()
            if action in idle_only_actions and any(
                    j['status'] in ACTIVE or j['status'] in ('preparing', 'refund_pending') for j in state['jobs'].values()):
                raise rr.ConflictError('请等待当前行动结束后调整会话或模型配置')
            target_runner = (
                'agy' if action in ('refresh_quota', 'reload_agy_config')
                else ('operit' if action in ('cleanup_old_chats', 'auto_delete_old_chats')
                      else self._resolve_active_runner(state))
            )
            previous = state.get('bridge_control')
            prev_payload = {k: v for k, v in previous.items() if k not in ('id', 'action', 'issued_at', 'status', 'completed_at', 'error', 'target_runner')} if isinstance(previous, dict) else None
            same_cmd = (previous and previous['action'] == action
                        and previous.get('target_runner') == target_runner
                        and prev_payload == payload
                        and previous['status'] == 'requested'
                        and time.time() - previous['issued_at'] <= 120)
            if not same_cmd:
                state['bridge_control'] = {
                    'id': secrets.token_hex(16), 'action': action,
                    'issued_at': time.time(), 'status': 'requested',
                    'target_runner': target_runner,
                    **payload,
                }
                self._write(state)
            result = self._status(state)
        self.hub.publish('bridge_control', {'action': action}, wake_worker=True)
        return result

    @staticmethod
    def _sanitize_quota(raw):
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise rr.RoundError('额度快照格式无效')
        avail = raw.get('available')
        clean_avail = avail if type(avail) is bool else False
        refreshing = raw.get('refreshing')
        clean_refreshing = refreshing if type(refreshing) is bool else False
        fetched_raw = raw.get('fetched_at')
        if (
            isinstance(fetched_raw, (int, float))
            and not isinstance(fetched_raw, bool)
            and math.isfinite(fetched_raw)
            and 0.0 <= float(fetched_raw) <= 4102444800.0
        ):
            clean_fetched = round(float(fetched_raw), 3)
        else:
            clean_fetched = 0.0
        err_raw = raw.get('error')
        clean_err = err_raw.strip()[:240] if isinstance(err_raw, str) else ''

        clean_groups = []
        raw_groups = raw.get('groups')
        if isinstance(raw_groups, list):
            for g in raw_groups[:10]:
                if not isinstance(g, dict):
                    continue
                g_name_raw = g.get('name')
                g_name = g_name_raw.strip()[:120] if isinstance(g_name_raw, str) else ''
                if not g_name:
                    continue
                g_desc_raw = g.get('description')
                g_desc = g_desc_raw.strip()[:360] if isinstance(g_desc_raw, str) else ''
                clean_buckets = []
                raw_buckets = g.get('buckets')
                if isinstance(raw_buckets, list):
                    for b in raw_buckets[:8]:
                        if not isinstance(b, dict):
                            continue
                        rf_raw = b.get('remaining_fraction')
                        if isinstance(rf_raw, bool) or not isinstance(rf_raw, (int, float)):
                            continue
                        rf_val = float(rf_raw)
                        if not math.isfinite(rf_val):
                            continue
                        clean_rf = max(0.0, min(1.0, round(rf_val, 6)))
                        b_id = b.get('id').strip()[:80] if isinstance(b.get('id'), str) else ''
                        b_name = b.get('name').strip()[:120] if isinstance(b.get('name'), str) else ''
                        b_win = b.get('window').strip().lower()[:32] if isinstance(b.get('window'), str) else ''
                        b_reset = b.get('reset_time').strip()[:64] if isinstance(b.get('reset_time'), str) else ''
                        b_desc = b.get('description').strip()[:360] if isinstance(b.get('description'), str) else ''
                        b_dis = b.get('disabled') if type(b.get('disabled')) is bool else False
                        clean_buckets.append({
                            'id': b_id,
                            'name': b_name,
                            'window': b_win,
                            'remaining_fraction': clean_rf,
                            'reset_time': b_reset,
                            'description': b_desc,
                            'disabled': b_dis,
                        })
                clean_groups.append({
                    'name': g_name,
                    'description': g_desc,
                    'buckets': clean_buckets,
                })
        return {
            'available': clean_avail,
            'fetched_at': clean_fetched,
            'refreshing': clean_refreshing,
            'error': clean_err,
            'groups': clean_groups,
        }

    def worker_control(self, body):
        self.start()
        rr._keys(body, {'runtime', 'ack_id', 'ack_error'}, '桥接状态', {'runtime'})
        runtime = body['runtime']
        fields = {'phase', 'running', 'busy', 'last_error', 'plugin_version', 'model'}
        opt_fields = {
            'worker_kind', 'session', 'dual_stage', 'primary_model_mode', 'primary_function_type',
            'settlement_function_type', 'settlement_model', 'settlement_fallback',
            'settlement_thinking', 'settlement_thinking_mode', 'available_models', 'function_bindings',
            'auto_delete_old_chats', 'last_cleanup', 'quota',
        }
        rr._keys(runtime, fields | opt_fields, 'runtime', fields)
        if runtime.get('session') is not None:
            session = runtime['session']
            sf = {'policy', 'chat_id', 'generation', 'reset_reason'}
            sf_opt = {'turn_count', 'max_turns', 'pending_rollover'}
            rr._keys(session, sf | sf_opt, 'session', sf)
            if session['policy'] not in ('continuous', 'service_restart', 'per_action') or type(session['generation']) is not int or session['generation'] < 0:
                raise rr.RoundError('桥接会话状态无效')
            if any(not isinstance(session[k], str) or len(session[k]) > 200 for k in ('chat_id', 'reset_reason')):
                raise rr.RoundError('桥接会话标识无效')
            for k in ('turn_count', 'max_turns'):
                if k in session and (type(session[k]) is not int or session[k] < 0):
                    raise rr.RoundError('桥接会话计数无效')
            if 'pending_rollover' in session and type(session['pending_rollover']) is not bool:
                raise rr.RoundError('桥接会话切窗标记须为布尔值')
        if 'dual_stage' in runtime and type(runtime['dual_stage']) is not bool:
            raise rr.RoundError('双阶段状态须为布尔值')
        if 'auto_delete_old_chats' in runtime and type(runtime['auto_delete_old_chats']) is not bool:
            raise rr.RoundError('自动删旧窗状态须为布尔值')
        clean_last_cleanup = None
        if 'last_cleanup' in runtime and runtime['last_cleanup'] is not None:
            lc = runtime['last_cleanup']
            if not isinstance(lc, dict):
                raise rr.RoundError('旧窗清理结果无效')
            rr._keys(lc, {'deleted', 'skipped_busy', 'matched', 'at', 'error'}, 'last_cleanup', set())
            clean_last_cleanup = {
                'deleted': max(0, int(lc.get('deleted', 0) or 0)),
                'skipped_busy': max(0, int(lc.get('skipped_busy', 0) or 0)),
                'matched': max(0, int(lc.get('matched', 0) or 0)),
                'at': int(lc.get('at', 0) or 0),
                'error': str(lc.get('error', '') or '')[:200],
            }
        if 'settlement_fallback' in runtime and type(runtime['settlement_fallback']) is not bool:
            raise rr.RoundError('后台结算回退标记须为布尔值')
        if 'settlement_thinking' in runtime and type(runtime['settlement_thinking']) is not bool:
            raise rr.RoundError('副模型思考标记须为布尔值')
        if 'settlement_thinking_mode' in runtime and runtime['settlement_thinking_mode'] not in ('auto', 'off', 'on'):
            raise rr.RoundError('副模型思考模式无效')
        if 'primary_model_mode' in runtime and runtime['primary_model_mode'] not in ('slot', 'fixed'):
            raise rr.RoundError('主模型模式无效')
        if 'primary_function_type' in runtime:
            pft = runtime['primary_function_type']
            if not isinstance(pft, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', pft):
                raise rr.RoundError('主模型槽位标识无效')
        if 'settlement_function_type' in runtime:
            sft = runtime['settlement_function_type']
            if not isinstance(sft, str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', sft):
                raise rr.RoundError('后台结算槽位标识无效')
        clean_available_models = None
        if 'available_models' in runtime:
            raw_models = runtime['available_models']
            if not isinstance(raw_models, list) or len(raw_models) > 120:
                raise rr.RoundError('可用模型列表无效')
            clean_available_models = []
            for item in raw_models:
                if not isinstance(item, dict):
                    raise rr.RoundError('可用模型项无效')
                rr._keys(item, {'provider_id', 'provider_name', 'model_id'}, '可用模型项', {'provider_id', 'provider_name', 'model_id'})
                if any(not isinstance(item[k], str) or not item[k] or len(item[k]) > 256 for k in ('provider_id', 'provider_name', 'model_id')):
                    raise rr.RoundError('可用模型字段无效')
                clean_available_models.append({k: item[k] for k in ('provider_id', 'provider_name', 'model_id')})
        clean_function_bindings = None
        if 'function_bindings' in runtime:
            raw_bindings = runtime['function_bindings']
            if not isinstance(raw_bindings, list) or len(raw_bindings) > 32:
                raise rr.RoundError('功能槽绑定列表无效')
            clean_function_bindings = []
            for item in raw_bindings:
                if not isinstance(item, dict):
                    raise rr.RoundError('功能槽绑定项无效')
                rr._keys(item, {'function_type', 'provider_id', 'provider_name', 'model_id'}, '功能槽绑定项', {'function_type', 'provider_id', 'provider_name', 'model_id'})
                if not isinstance(item['function_type'], str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', item['function_type']):
                    raise rr.RoundError('功能槽名称无效')
                if any(not isinstance(item[k], str) or len(item[k]) > 256 for k in ('provider_id', 'provider_name', 'model_id')):
                    raise rr.RoundError('功能槽模型字段无效')
                clean_function_bindings.append({k: item[k] for k in ('function_type', 'provider_id', 'provider_name', 'model_id')})
        clean_quota = None
        has_quota = 'quota' in runtime
        if has_quota:
            clean_quota = self._sanitize_quota(runtime['quota'])
        if runtime['phase'] not in ('ready', 'paused', 'starting', 'generating', 'error'):
            raise rr.RoundError('桥接运行阶段无效')
        if type(runtime['running']) is not bool or type(runtime['busy']) is not bool:
            raise rr.RoundError('桥接运行状态须为布尔值')
        for key, limit in (('last_error', 500), ('plugin_version', 64)):
            if not isinstance(runtime[key], str) or len(runtime[key]) > limit:
                raise rr.RoundError('桥接' + key + '无效')
        if body.get('ack_id') is not None and (not isinstance(body['ack_id'], str)
                or not re.fullmatch('[0-9a-f]{32}', body['ack_id'])):
            raise rr.RoundError('桥接控制回执无效')
        if not isinstance(body.get('ack_error', ''), str) or len(body.get('ack_error', '')) > 500:
            raise rr.RoundError('桥接控制错误回执无效')
        model = self._model(runtime['model'])
        settlement_model = self._model(runtime.get('settlement_model')) if runtime.get('settlement_model') is not None else None
        changed = False
        with self.store._locked():
            state = self._read()
            clean_runtime = {**runtime, 'model': model}
            if 'settlement_model' in runtime:
                clean_runtime['settlement_model'] = settlement_model
            if clean_available_models is not None:
                clean_runtime['available_models'] = clean_available_models
            if clean_function_bindings is not None:
                clean_runtime['function_bindings'] = clean_function_bindings
            if clean_last_cleanup is not None:
                clean_runtime['last_cleanup'] = clean_last_cleanup
            if has_quota:
                clean_runtime['quota'] = clean_quota
            now = time.time()
            caller = self._identify_runner(runtime=clean_runtime, model=model)
            runners = self._get_runners_map(state)
            prev_bucket = runners.get(caller) or {}
            prev = prev_bucket.get('monitor') if isinstance(prev_bucket.get('monitor'), dict) else {}
            changed = any(prev.get(k) != clean_runtime.get(k) for k in (
                'worker_kind', 'phase', 'running', 'busy', 'last_error', 'plugin_version', 'model',
                'session', 'dual_stage', 'primary_model_mode', 'primary_function_type',
                'settlement_function_type', 'settlement_model', 'settlement_fallback',
                'settlement_thinking', 'settlement_thinking_mode', 'available_models', 'function_bindings',
                'auto_delete_old_chats', 'last_cleanup', 'quota',
            ))
            new_seen = (
                now if (runtime['running'] and runtime['phase'] in ('ready', 'generating') and not runtime['last_error'])
                else float(prev_bucket.get('seen') or 0)
            )
            runners[caller] = {
                'monitor': {**clean_runtime, 'received_at': now},
                'model': model,
                'seen': new_seen,
            }
            state['bridge_runners'] = runners
            active_runner = self._resolve_active_runner(state, now=now)
            if caller == active_runner:
                state['bridge_monitor'] = runners[caller]['monitor']
                state['bridge_model'] = model
                if new_seen == now:
                    state['bridge_seen'] = now
            command = state.get('bridge_control')
            cmd_target = command.get('target_runner') if isinstance(command, dict) else None
            cmd_for_caller = (
                isinstance(command, dict)
                and command.get('status') == 'requested'
                and (cmd_target is None or cmd_target == caller)
            )
            if cmd_for_caller and command['id'] == body.get('ack_id'):
                command.update(status='failed' if body.get('ack_error') else 'applied', completed_at=now)
                if body.get('ack_error'):
                    command['error'] = body['ack_error']
                changed = True
            self._write(state)
            pending = self._bridge_view(state)['control']
            pending_for_caller = (
                pending if (
                    pending and pending.get('status') == 'requested'
                    and (pending.get('target_runner') is None or pending.get('target_runner') == caller)
                ) else None
            )
            response = {'command': pending_for_caller,
                        'active_runner': active_runner,
                        'story_protocol': STORY_PROTOCOL, 'service_epoch': self.service_epoch}
        if changed:
            self.hub.publish('bridge_state', {'phase': runtime['phase'], 'running': runtime['running'], 'runner': caller})
        return response

    def _status(self, state):
        bridge = self._bridge_view(state)
        connected = bridge['present'] and bridge['running'] and bridge['phase'] in ('ready', 'generating', 'legacy') and not bridge['last_error']
        runners = self._get_runners_map(state)
        active_bucket = runners.get(bridge.get('active_runner')) or {}
        active_model = active_bucket.get('model')
        if active_model is None and isinstance(active_bucket.get('monitor'), dict):
            active_model = active_bucket['monitor'].get('model')
        return {'task': self._public(state['jobs'].get(state['latest'])),
                'bridge_connected': bool(connected), 'bridge': bridge,
                'reading_preflight': 1, 'live_reading_revision': 2, 'action_contract_revision':1,
                'material_delivery_revision': 1, 'material_delivery_v2': 1,
                'dual_stage_protocol': 1, 'worker_wait_supported': True, 'sse_supported': True,
                'service_epoch':self.service_epoch,
                'story_protocol': STORY_PROTOCOL, 'bridge_model': active_model,
                'save_epoch': self._save_epoch(), 'interaction_protocol': 3 if sp.enabled(self.root) else 2}

    def status(self, request_id=None):
        self.start()
        with self.store._locked():
            state = self._read()
            self._expire(state)
            if request_id is not None:
                if request_id not in state['jobs']:
                    abort(404)
                return {'task': self._public(state['jobs'][request_id])}
            return self._status(state)

    def _load_cached_script_module(self, cache_key, module_name, rel_filename):
        script_path = self.root / rel_filename
        try:
            st = script_path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        cache = getattr(self, '_script_module_cache', None)
        if cache is None:
            cache = {}
            self._script_module_cache = cache
        cached = cache.get(cache_key)
        if cached is not None and cached[0] == sig and sig is not None:
            return cached[1]
        import importlib.util
        spec = importlib.util.spec_from_file_location(module_name, script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if sig is not None:
            cache[cache_key] = (sig, mod)
        return mod

    def _load_cleaner_module(self):
        return self._load_cached_script_module('cleaner', '_game_cleaner', '存档清理器.py')

    def _load_opening_module(self):
        return self._load_cached_script_module('opening', '_registered_opening', '存档开局随机盲盒.py')

    def _assert_idle_for_save_mutation(self, state, experimental, action_label):
        if experimental is not None:
            with experimental.db() as db:
                experimental.expire(db)
                if db.execute("SELECT 1 FROM jobs WHERE status IN ('queued','generating')").fetchone():
                    raise rr.ConflictError(f'实验入口仍有请求在处理，请结束后再{action_label}')
        blocking_statuses = ACTIVE - {'refund_pending'}
        if any(j['status'] in blocking_statuses for j in state['jobs'].values()) or self._bridge_view(state).get('busy'):
            raise rr.ConflictError(f'仍有行动在处理，请等待完成并暂停桥接后再{action_label}')

    def _clear_tts_prewarm_state(self):
        with self._stream_lock:
            self._prewarmed_keys.clear()
        ctrl = getattr(self, '_tts_controller', None)
        if ctrl is not None and hasattr(ctrl, 'clear_prewarm'):
            try:
                ctrl.clear_prewarm()
            except Exception:
                pass

    def new_game(self, body):
        self.start()
        rr._keys(
            body,
            {'request_id', 'save_epoch', 'confirm', 'scenario_id', 'reroll_only', 'discard_pending_cluster'},
            'new_game',
            {'request_id', 'save_epoch', 'confirm'},
        )
        if body['confirm'] != 'new_game' or not isinstance(body['request_id'], str) or not re.fullmatch(r'[A-Za-z0-9-]{1,100}', body['request_id']):
            raise rr.RoundError('新档确认信息无效')
        raw_sid = body.get('scenario_id')
        if raw_sid is not None and not isinstance(raw_sid, str):
            raise rr.RoundError('开局剧本编号无效')
        scenario_id = (raw_sid or '').strip()
        if scenario_id in ('', 'random'):
            scenario_id = None
        elif not re.fullmatch(r'[a-z0-9_]{1,64}', scenario_id):
            raise rr.RoundError('开局剧本编号格式无效')
        reroll_only = bool(body.get('reroll_only', False))
        if 'reroll_only' in body and not isinstance(body['reroll_only'], bool):
            raise rr.RoundError('reroll_only 须为布尔值')
        discard_pending_cluster = bool(body.get('discard_pending_cluster', False))
        if 'discard_pending_cluster' in body and not isinstance(body['discard_pending_cluster'], bool):
            raise rr.RoundError('discard_pending_cluster 须为布尔值')

        experimental = getattr(self, 'experimental', None)
        from contextlib import nullcontext
        exp_ctx = experimental.lock if experimental is not None else nullcontext()
        with exp_ctx:
            with self.store._locked():
                epoch = self._save_epoch()
                ep = self.store._path('.round-runtime/save-epoch.json')
                if ep.exists() and json.loads(ep.read_bytes()).get('request_id') == body['request_id']:
                    data = json.loads(self.store._files().get('data.json') or b'{}')
                    return {'status': 'reset', 'save_epoch': epoch, 'replayed': True, 'prologue': data.get('prologue')}
                if epoch != body['save_epoch']:
                    raise rr.ConflictError('当前存档已改变，请刷新后重新确认新档')
                state = self._read()
                self._expire(state)
                self._assert_idle_for_save_mutation(state, experimental, '开新档')
                has_pending_beats = scluster.has_pending_beats(self.root, epoch)
                if has_pending_beats and not discard_pending_cluster:
                    raise rr.ConflictError('当前尚有未落印的本场交锋，请先落印结算或确认放弃后再开新档 [cluster_seal_required]')
                cleaner = self._load_cleaner_module()
                opening = self._load_opening_module()
                scenarios = opening.list_scenarios()
                valid_ids = [s['id'] for s in scenarios]
                if scenario_id is not None and scenario_id not in valid_ids:
                    raise rr.RoundError('未知开局剧本：' + scenario_id)
                cur_summary = cleaner.current_save_summary(self.root)
                keep_backup = True
                chosen_sid = scenario_id
                if reroll_only:
                    if cur_summary['incompatible']:
                        raise rr.ConflictError('当前档案不能免费重摇，请确认留档后开启新档')
                    if int(cur_summary.get('actions') or 0) > 0 or has_pending_beats:
                        raise rr.ConflictError('已有正式行动，无法免费重摇序幕，请使用重开新档')
                    keep_backup = False
                    if chosen_sid is None:
                        cur_sid = cur_summary.get('scenario_id')
                        pool = [sid for sid in valid_ids if sid != cur_sid] or valid_ids
                        idx = int(hashlib.sha256(body['request_id'].encode('utf-8')).hexdigest()[:8], 16) % len(pool)
                        chosen_sid = pool[idx]
                keep_bridge = {
                    k: state[k]
                    for k in ('bridge_monitor', 'bridge_seen', 'bridge_model', 'bridge_control', 'bridge_runners')
                    if k in state
                }
                try:
                    reset_res = cleaner._reset_files(
                        self.root,
                        keep_backup=keep_backup,
                        request_id=body['request_id'],
                        scenario_id=chosen_sid,
                        reroll_only=reroll_only,
                    )
                except ValueError as exc:
                    raise rr.RoundError(str(exc)) from exc
                except RuntimeError as exc:
                    raise rr.ConflictError(str(exc)) from exc
                if keep_bridge:
                    fresh_state = self._read()
                    fresh_state.update(keep_bridge)
                    self._write(fresh_state)
                data = json.loads(self.store._files()['data.json'] or b'{}')
                self._clear_preview()
                self._clear_tts_prewarm_state()
                ir.clear_persona_correction(self.root)
                sp.clear_shop_undo_record(self)
                scluster.clear_cluster(self.root)
                mi.clear_micro_state(self.root)
                mi.clear_phone_runtime(self.root, keep_empty_file=True)
                sw.clear_tickets(self.root)
                result = {
                    'status': 'reset',
                    'save_epoch': self._save_epoch(),
                    'replayed': False,
                    'reroll_only': reroll_only,
                    'prologue': data.get('prologue'),
                    'slot': reset_res.get('slot'),
                }
        self.hub.publish('save_reset', {'save_epoch': result['save_epoch']})
        return result

    def list_prologues(self):
        self.start()
        with self.store._locked():
            cleaner = self._load_cleaner_module()
            opening = self._load_opening_module()
            summary = cleaner.current_save_summary(self.root)
            data = json.loads(self.store._files().get('data.json') or b'{}')
            actions = int(summary.get('actions') or 0)
            epoch = self._save_epoch()
            has_pending_beats = scluster.has_pending_beats(self.root, epoch)
            return {
                'scenarios': opening.list_scenarios(),
                'current': data.get('prologue'),
                'actions': actions,
                'can_reroll': actions == 0 and not summary['incompatible'] and not has_pending_beats,
                'incompatible': summary['incompatible'],
                'schema_label': save_store.schema_label(),
                'save_epoch': epoch,
            }

    def list_saves(self):
        self.start()
        with self.store._locked():
            cleaner = self._load_cleaner_module()
            return {
                'current': cleaner.current_save_summary(self.root),
                'slots': cleaner.list_save_slots(self.root),
                'save_epoch': self._save_epoch(),
            }

    def snapshot_save(self, body):
        self.start()
        rr._keys(body, {'save_epoch', 'label'}, 'snapshot_save', {'save_epoch'})
        label = body.get('label', '')
        if label is not None and not isinstance(label, str):
            raise rr.RoundError('存档备注须为字符串')
        if len(str(label or '').strip()) > 60:
            raise rr.RoundError('存档备注不能超过 60 字')
        with self.store._locked():
            epoch = self._save_epoch()
            if epoch != body['save_epoch']:
                raise rr.ConflictError('当前存档已改变，请刷新后重试')
            state = self._read()
            self._expire(state)
            self._assert_idle_for_save_mutation(state, getattr(self, 'experimental', None), '保存档槽')
            if scluster.has_pending_beats(self.root, epoch):
                raise rr.ConflictError('当前尚有未落印的本场交锋，请先落印结算后再创建档槽 [cluster_seal_required]')
            cleaner = self._load_cleaner_module()
            try:
                slot = cleaner.create_save_slot(self.root, label=str(label or '').strip(), kind='manual')
            except ValueError as exc:
                raise rr.RoundError(str(exc)) from exc
            return {
                'status': 'saved',
                'slot': slot,
                'slots': cleaner.list_save_slots(self.root),
                'save_epoch': epoch,
            }

    def restore_save(self, body):
        self.start()
        rr._keys(
            body,
            {'save_epoch', 'slot_id', 'confirm', 'request_id', 'discard_pending_cluster'},
            'restore_save',
            {'save_epoch', 'slot_id', 'confirm'},
        )
        if body['confirm'] != 'restore_save' or not isinstance(body['slot_id'], str) or not body['slot_id'].strip():
            raise rr.RoundError('回档确认信息无效')
        discard_pending_cluster = bool(body.get('discard_pending_cluster', False))
        if 'discard_pending_cluster' in body and not isinstance(body['discard_pending_cluster'], bool):
            raise rr.RoundError('discard_pending_cluster 须为布尔值')
        req_id = body.get('request_id')
        if req_id is not None and (not isinstance(req_id, str) or not re.fullmatch(r'[A-Za-z0-9-]{1,100}', req_id)):
            raise rr.RoundError('回档请求编号无效')
        slot_id = body['slot_id'].strip()
        experimental = getattr(self, 'experimental', None)
        from contextlib import nullcontext
        exp_ctx = experimental.lock if experimental is not None else nullcontext()
        with exp_ctx:
            with self.store._locked():
                epoch = self._save_epoch()
                ep = self.store._path('.round-runtime/save-epoch.json')
                cleaner = self._load_cleaner_module()
                if req_id and ep.exists() and json.loads(ep.read_bytes()).get('request_id') == req_id:
                    return {
                        'status': 'restored',
                        'slot_id': slot_id,
                        'save_epoch': epoch,
                        'replayed': True,
                        'summary': cleaner.current_save_summary(self.root),
                    }
                if epoch != body['save_epoch']:
                    raise rr.ConflictError('当前存档已改变，请刷新后重新确认回档')
                state = self._read()
                self._expire(state)
                self._assert_idle_for_save_mutation(state, experimental, '回档')
                if scluster.has_pending_beats(self.root, epoch) and not discard_pending_cluster:
                    raise rr.ConflictError('当前尚有未落印的本场交锋，请先落印结算或确认放弃后再回档 [cluster_seal_required]')
                keep_bridge = {
                    k: state[k]
                    for k in ('bridge_monitor', 'bridge_seen', 'bridge_model', 'bridge_control', 'bridge_runners')
                    if k in state
                }
                try:
                    res = cleaner.restore_save_slot(
                        self.root,
                        slot_id,
                        auto_backup_current=True,
                        request_id=req_id,
                    )
                except ValueError as exc:
                    raise rr.RoundError(str(exc)) from exc
                except RuntimeError as exc:
                    raise rr.ConflictError(str(exc)) from exc
                if keep_bridge:
                    fresh_state = self._read()
                    fresh_state.update(keep_bridge)
                    self._write(fresh_state)
                self._clear_preview()
                self._clear_tts_prewarm_state()
                ir.clear_persona_correction(self.root)
                sp.clear_shop_undo_record(self)
                scluster.clear_cluster(self.root)
                mi.clear_micro_state(self.root)
                sw.clear_tickets(self.root)
                result = {
                    **res,
                    'replayed': False,
                    'slots': cleaner.list_save_slots(self.root),
                }
        self.hub.publish('save_reset', {'save_epoch': result['save_epoch']})
        return result

    def delete_save(self, slot_id, body):
        self.start()
        if not isinstance(body, dict) or not body.get('save_epoch'):
            raise rr.RoundError('缺少 save_epoch')
        with self.store._locked():
            epoch = self._save_epoch()
            if epoch != body['save_epoch']:
                raise rr.ConflictError('当前存档已改变，请刷新后重试')
            state = self._read()
            self._expire(state)
            self._assert_idle_for_save_mutation(state, getattr(self, 'experimental', None), '删除档槽')
            cleaner = self._load_cleaner_module()
            try:
                cleaner.delete_save_slot(self.root, slot_id)
            except ValueError as exc:
                raise rr.RoundError(str(exc)) from exc
            return {
                'status': 'deleted',
                'slot_id': slot_id,
                'slots': cleaner.list_save_slots(self.root),
                'save_epoch': epoch,
            }

    @staticmethod
    def _undo_key_hash(key):
        return hashlib.sha256(str(key).encode('utf-8')).hexdigest()[:32]

    def _has_pending_undo(self, key):
        try:
            cleaner = self._load_cleaner_module()
            pend_dir = self.root / cleaner.UNDO_PENDING / self._undo_key_hash(key)
            return pend_dir.is_dir() and (pend_dir / 'undo_meta.json').is_file()
        except Exception:
            return False

    def _stage_pending_undo(self, key, *, player_input='', selection=None, operation=None, current_round=0):
        try:
            cleaner = self._load_cleaner_module()
            pend_root = self.root / cleaner.UNDO_PENDING
            if pend_root.is_dir():
                for child in list(pend_root.iterdir()):
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
            cleaner.stage_undo_snapshot(
                self.root,
                self._undo_key_hash(key),
                player_input=player_input,
                selection=selection,
                operation=operation,
                current_round=current_round,
            )
        except Exception:
            pass

    def _promote_pending_undo(self, key):
        try:
            cleaner = self._load_cleaner_module()
            cleaner.promote_undo_snapshot(self.root, self._undo_key_hash(key))
        except Exception as exc:
            try:
                self.record_diagnostic(key, stage='undo_promote', status='failed', error=f'{type(exc).__name__}: {exc}')
            except Exception:
                pass

    def _discard_pending_undo(self, key):
        try:
            cleaner = self._load_cleaner_module()
            cleaner.discard_undo_pending(self.root, self._undo_key_hash(key))
        except Exception:
            pass

    def undo_summary(self):
        try:
            cleaner = self._load_cleaner_module()
            items = cleaner.list_undo_snapshots(self.root)
        except Exception:
            items = []
        try:
            cur_epoch = self._save_epoch()
            cl = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            c_beats = cl.get('beats') or []
        except Exception:
            c_beats = []
            cl = {}
        if c_beats:
            last_b = c_beats[-1]
            return {
                'available': True,
                'mode': 'cluster_pop',
                'count': len(c_beats) + len(items),
                'cluster_count': len(c_beats),
                'max_steps': 5,
                'refund_preview': max(0, int(last_b.get('provisional_cost') or 0)),
                'affected_zero_turn_ops': [],
                'latest': {
                    'id': str(last_b.get('id') or ''),
                    'round': int(last_b.get('sequence') or len(c_beats)),
                    'location': str(cl.get('location') or ''),
                    'player_input': str(last_b.get('input') or '')[:120],
                    'created_at': str(last_b.get('created_at') or ''),
                },
            }
        latest = items[0] if items else None
        affected_zero_turn_ops = []
        if latest:
            rows = self.store._ledger()['receipts']
            boundary = next((v['receipt']['state_version'] for k,v in rows.items()
                             if self._undo_key_hash(k) == latest.get('key_hash')), None)
            if boundary is None:
                affected_zero_turn_ops.append('本幕之后的购物及上架记录也将回退，明细可能不完整')
            else:
                operations = sorted((v['receipt'] for v in rows.values() if v['receipt']['state_version'] > boundary),
                                    key=lambda r:r['state_version'])
                undone = {r.get('undone_request_id') for r in operations if r.get('kind') == 'shop_purchase_undo'}
                for r in operations:
                    if r.get('request_id') in undone:
                        continue
                    if r.get('kind') in ('shop_redeem','shop_custom_buy'):
                        affected_zero_turn_ops.append(f"商城购买「{r['item_name']}」（-{r['price']}积分）")
                    elif r.get('kind') in ('shop_custom_list','shop_proposal','shop_dynamic_delete'):
                        affected_zero_turn_ops.append(f"货架变更「{r.get('item_name','定制商品')}」")
                    elif r.get('kind') == 'concierge_service':
                        affected_zero_turn_ops.append(f"黑卡私享调度「{r.get('service_name', r.get('service_id', '调度'))}」（-{r.get('price', 0)}积分）")
                    elif r.get('kind') == 'abyss_temper':
                        affected_zero_turn_ops.append(f"深渊淬炼「{r.get('mode', '淬炼')}」（-{r.get('cost_exp', 0)}经验）")
                    elif r.get('kind') == 'item_combine':
                        affected_zero_turn_ops.append(f"道具融合「{r.get('item_name', '新器物')}」")
                    elif r.get('kind') == 'item_discard':
                        rec_p = int(r.get('refund_points') or r.get('recycle_points') or 0)
                        affected_zero_turn_ops.append(f"行囊{'拆解回收' if rec_p > 0 else '清理'}「{r.get('item_name', '道具')}」" + (f"（+{rec_p}积分）" if rec_p > 0 else ''))
                    elif r.get('kind') == 'task_claim':
                        affected_zero_turn_ops.append(f"领取委托奖励「{r.get('item_name', '委托赠礼')}」")
                    elif r.get('kind') == 'item_budget_upgrade':
                        affected_zero_turn_ops.append(f"道具恢复额度扩容至 {r.get('cap_after', '')}")
                    elif r.get('kind') == 'passive_upgrade':
                        affected_zero_turn_ops.append(
                            f"被动技能升级「{r.get('target', '')}·{r.get('skill_name', '')}」（{r.get('level_before', '')}→{r.get('level_after', '')}）"
                        )
                    elif r.get('kind') == 'host_skill_unlock':
                        affected_zero_turn_ops.append(
                            f"解锁全局专长「{r.get('skill_name', r.get('skill_id', '专长'))}」（-{r.get('cost_exp', 0)}经验）"
                        )
                    elif r.get('kind') == 'specialize':
                        sp_mode_lbl = {'buy': '解锁', 'try': '试用', 'equip': '装备'}.get(str(r.get('mode') or ''), str(r.get('mode') or ''))
                        affected_zero_turn_ops.append(
                            f"横向专精{sp_mode_lbl}「{r.get('spec_id', '')}」" + (f"（-{r.get('cost_exp', 0)}经验）" if int(r.get('cost_exp') or 0) > 0 else '')
                        )
                    elif r.get('kind') == 'wardrobe_equip':
                        affected_zero_turn_ops.append(f"衣橱换穿「{r.get('heroine', '')}·{r.get('item_name', '衣饰')}」")
                    elif r.get('kind') == 'wardrobe_unequip':
                        affected_zero_turn_ops.append(f"衣橱收回「{r.get('heroine', '')}·{r.get('item_name', '衣饰')}」")
                    elif r.get('kind') == 'wardrobe_to_keepsake':
                        affected_zero_turn_ops.append(f"衣橱转入珍藏「{r.get('heroine', '')}·{r.get('item_name', '衣饰')}」")
                    elif r.get('kind') == 'wardrobe_cycle_daily':
                        affected_zero_turn_ops.append(f"切换今日常服「{r.get('heroine', '')}·{r.get('outfit_name', '常服')}」")
                    elif r.get('kind') == 'wardrobe_pin':
                        affected_zero_turn_ops.append(f"{'固定' if r.get('pinned') else '解除固定'}衣饰「{r.get('heroine', '')}·{r.get('item_name', '衣饰')}」")
                    elif r.get('kind') == 'wardrobe_pending_wear':
                        affected_zero_turn_ops.append(
                            f"{'清空' if r.get('cleared') else '预约'}下次更衣「{r.get('heroine', '')}{('·' + r['item_name']) if r.get('item_name') else ''}」"
                        )
                    elif r.get('kind') == 'item_rename':
                        affected_zero_turn_ops.append(f"道具重命名「{r.get('old_name', '')}」→「{r.get('new_name', '')}」")
                    elif r.get('kind') == 'keepsake_manage':
                        affected_zero_turn_ops.append(f"私密珍藏处置「{r.get('owner', '')}·{r.get('name', '藏品')}」({r.get('action', '')})")
                    elif r.get('kind') == 'intel_acquire':
                        affected_zero_turn_ops.append(f"录入商业情报「{r.get('intel_name', r.get('intel_id', '情报'))}」")
                    elif r.get('kind') == 'business_leverage':
                        affected_zero_turn_ops.append(
                            f"{'启用' if r.get('action') == 'arm' else '撤下'}商业杠杆「{r.get('intel_name', r.get('leverage_armed', ''))}」"
                        )
                    elif r.get('kind') == 'intel_pr_suppress':
                        affected_zero_turn_ops.append(f"资本公关压制风声（第{r.get('day', '')}天）")
                    elif r.get('kind') == 'intel_leverage_refill':
                        affected_zero_turn_ops.append(f"再生商战暗牌充能（+{r.get('charges', 0)}）")
        return {
            'available': bool(latest),
            'mode': 'undo_snapshot',
            'count': len(items),
            'max_steps': 5,
            'affected_zero_turn_ops': affected_zero_turn_ops,
            'latest': {
                'id': latest.get('id', ''),
                'round': int(latest.get('round') or 0),
                'location': str(latest.get('location') or latest.get('scene_title') or ''),
                'player_input': str(latest.get('player_input') or '')[:120],
                'created_at': str(latest.get('created_at') or ''),
            } if latest else None,
        }

    def undo_last_turn(self, body):
        self.start()
        rr._keys(
            body,
            {'save_epoch', 'confirm', 'request_id'},
            'undo_last_turn',
            {'save_epoch', 'confirm'},
        )
        if body['confirm'] != 'undo_last_turn':
            raise rr.RoundError('撤回确认信息无效')
        req_id = body.get('request_id')
        if req_id is not None and (not isinstance(req_id, str) or not re.fullmatch(r'[A-Za-z0-9-]{1,100}', req_id)):
            raise rr.RoundError('撤回请求编号无效')
        experimental = getattr(self, 'experimental', None)
        from contextlib import nullcontext
        exp_ctx = experimental.lock if experimental is not None else nullcontext()
        with exp_ctx:
            with self.store._locked():
                epoch = self._save_epoch()
                ep = self.store._path('.round-runtime/save-epoch.json')
                cleaner = self._load_cleaner_module()
                if req_id and ep.exists() and json.loads(ep.read_bytes()).get('request_id') == req_id:
                    return {
                        'status': 'undone',
                        'save_epoch': epoch,
                        'replayed': True,
                        'restored_input': '',
                        'undo': self.undo_summary(),
                        'summary': cleaner.current_save_summary(self.root),
                    }
                if epoch != body['save_epoch']:
                    raise rr.ConflictError('当前存档已改变，请刷新后重新确认撤回')
                state = self._read()
                self._expire(state)
                self._assert_idle_for_save_mutation(state, experimental, '撤回上一幕')
                # O(1) cluster beat pop when unsealed beats exist (zero save_epoch churn; request_id idempotent)
                if (
                    req_id
                    and state.get('last_cluster_pop_req_id') == req_id
                    and state.get('last_cluster_pop_epoch') == epoch
                ):
                    cur_cl_rep = scluster.load_cluster(self.root, save_epoch=epoch)
                    st_rep_cl, _, _ = save_store.load_bundle(self.root, self.store._files())
                    return {
                        'status': 'undone',
                        'mode': 'cluster_pop',
                        'save_epoch': epoch,
                        'replayed': True,
                        'restored_input': str(state.get('last_cluster_pop_input') or ''),
                        'cluster': scluster.cluster_summary(cur_cl_rep, base_state=st_rep_cl),
                        'undo': self.undo_summary(),
                        'summary': cleaner.current_save_summary(self.root),
                    }
                cur_cluster = scluster.load_cluster(self.root, save_epoch=epoch)
                if cur_cluster.get('beats'):
                    new_cl, popped = scluster.pop_last_beat(self.root, save_epoch=epoch)
                    restored_in_pop = str((popped or {}).get('input') or '')
                    state['primary_session_nonce'] = secrets.token_hex(6)
                    if req_id:
                        state['last_cluster_pop_req_id'] = req_id
                        state['last_cluster_pop_epoch'] = epoch
                        state['last_cluster_pop_input'] = restored_in_pop
                    self._write(state)
                    self._clear_preview()
                    self._clear_tts_prewarm_state()
                    mi.clear_micro_state(self.root)
                    sw.clear_tickets(self.root)
                    popped_pm = (popped or {}).get('consumed_phone_meta') if isinstance(popped, dict) else None
                    popped_bid = str((popped or {}).get('id') or '') if isinstance(popped, dict) else ''
                    if isinstance(popped_pm, dict) or popped_bid:
                        mi.restore_phone_bridge_on_pop(
                            self.root,
                            epoch,
                            restored_bridge=(popped_pm.get('bridge') if isinstance(popped_pm, dict) else None),
                            restored_sent_in_gap=(popped_pm.get('sent_in_gap') if isinstance(popped_pm, dict) else None),
                            restored_anchor_id=str((popped_pm.get('gap_anchor_id') if isinstance(popped_pm, dict) else '') or ''),
                            restored_meetup_anchor_id=str((popped_pm.get('meetup_gap_anchor_id') if isinstance(popped_pm, dict) else '') or ''),
                            purge_beat_id=popped_bid,
                        )
                    st_pop_cl, _, _ = save_store.load_bundle(self.root, self.store._files())
                    res_pop = {
                        'status': 'undone',
                        'mode': 'cluster_pop',
                        'save_epoch': epoch,
                        'replayed': False,
                        'restored_input': restored_in_pop,
                        'cluster': scluster.cluster_summary(new_cl, base_state=st_pop_cl),
                        'undo': self.undo_summary(),
                        'summary': cleaner.current_save_summary(self.root),
                    }
                    self.hub.publish('cluster_updated', {'cluster': res_pop['cluster'], 'reason': 'undo_beat'})
                    return res_pop
                # Keep live bridge telemetry intact across tasks.json reset so UI does not blink offline.
                keep_bridge = {
                    k: state[k]
                    for k in ('bridge_monitor', 'bridge_seen', 'bridge_model', 'bridge_control', 'bridge_runners')
                    if k in state
                }
                try:
                    res = cleaner.restore_latest_undo(self.root, request_id=req_id)
                except ValueError as exc:
                    raise rr.RoundError(str(exc)) from exc
                except RuntimeError as exc:
                    raise rr.ConflictError(str(exc)) from exc
                if keep_bridge:
                    fresh_state = self._read()
                    fresh_state.update(keep_bridge)
                    self._write(fresh_state)
                self._clear_preview()
                self._clear_tts_prewarm_state()
                ir.clear_persona_correction(self.root)
                sp.clear_shop_undo_record(self)
                scluster.clear_cluster(self.root)
                mi.clear_micro_state(self.root)
                sw.clear_tickets(self.root)
                result = {
                    **res,
                    'replayed': False,
                    'undo': self.undo_summary(),
                }
        self.hub.publish('save_reset', {'save_epoch': result['save_epoch'], 'reason': 'undo'})
        return result

    DEFAULT_LIVE_LIMIT = 10

    def _public_segment(self, value, current, progress):
        public = {k: v for k, v in value.items() if k not in ('audit', 'before_world', 'resolution')}
        in_progress = bool(current and value['id'] == current['id'] and not progress['completed'])
        if in_progress:
            all_messages = public.get('messages') or []
            revealed = max(0, min(len(all_messages), int(progress.get('revealed') or 0)))
            trailing_npc = 0
            while revealed + trailing_npc < len(all_messages):
                nxt = all_messages[revealed + trailing_npc]
                if isinstance(nxt, dict) and nxt.get('kind') == 'thought' and nxt.get('speaker') != '徐志北':
                    trailing_npc += 1
                else:
                    break
            public['messages'] = all_messages[:revealed]
            public['trailing_npc_thought_count'] = trailing_npc
            public['handoff'] = ''
            public.pop('decision', None)
            public.pop('settlement', None)
        else:
            audit = value.get('audit')
            droll = audit.get('director_roll') if isinstance(audit, dict) else None
            if isinstance(droll, dict) and droll.get('triggered'):
                cat = droll.get('category') or ''
                if cat == 'erotic_accident':
                    public['opportunity_cue'] = 'accident'
                elif cat == 'sensual_hook' or droll.get('sub_mode') == 'heroine_spark':
                    public['opportunity_cue'] = 'subtle'
        return public

    def interaction_snapshot(self, before=None, limit=None):
        self.start()
        page_limit = self.DEFAULT_LIVE_LIMIT
        if limit is not None:
            try:
                page_limit = max(1, min(60, int(limit)))
            except (TypeError, ValueError) as exc:
                raise rr.RoundError('历史分页数量无效') from exc
        boundary = None
        if before is not None:
            try:
                boundary = int(before)
            except (TypeError, ValueError) as exc:
                raise rr.RoundError('历史游标无效') from exc
        with self.store._locked():
            state = self._read()
            self._expire(state)
            files = self.store._files()
            cur_epoch = self._save_epoch()
            current = ir.segment(self.root, files)
            progress = ir.playback(self.root, current)
            selected, has_older = ir.recent_rows_page(self.store, files, before=boundary, limit=page_limit)
            history = [self._public_segment(value, current, progress) for _p, value in selected]
            cluster = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            cluster_beats = cluster.get('beats') or []
            if cluster_beats and boundary is None:
                c_last = cluster_beats[-1]
                for idx_b, b in enumerate(cluster_beats):
                    is_cur_b = (idx_b == len(cluster_beats) - 1)
                    history.append(scluster.public_beat_segment(b, is_current=is_cur_b))
                progress = {
                    'segment_id': c_last['id'],
                    'revealed': max(0, min(len(c_last.get('messages') or []), int(c_last.get('revealed') or 0))),
                    'total': len(c_last.get('messages') or []),
                    'completed': bool(c_last.get('completed')),
                    'cluster_buffered': True,
                }
            world = current['before_world'] if (not cluster_beats and current and not progress['completed'] and current.get('before_world')) else ir.view(self.store, files)
            settlement = current.get('settlement') if (not cluster_beats and current and progress['completed']) else None
            latest_job = state['jobs'].get(state['latest'])
            preview = None
            if latest_job and latest_job.get('status') in ('generating', 'validating'):
                with self._stream_lock:
                    raw_preview = self._stream_preview.get(latest_job['request_id'])
                    if raw_preview:
                        preview = dict(raw_preview)
            bundle_state_live, _, _ = save_store.load_bundle(self.root, files)
            rt_live = (bundle_state_live.get('runtime') or {}) if isinstance(bundle_state_live, dict) else {}
            base_clock_live = rt_live.get('clock')
            weekday_live = str(rt_live.get('weekday') or '')
            anchor_id_live = str((cluster_beats[-1]['id'] if cluster_beats else (current['id'] if current else '')) or '')
            cur_loc_live = str(((bundle_state_live.get('presence') or {}).get('徐志北') or {}).get('location') or '')
            micro_st = mi.load_micro_state(self.root, save_epoch=cur_epoch, anchor_id=anchor_id_live or None, location=cur_loc_live or None)
            fast_ok = self._fast_lane_available()
            return {'world': world, 'settlement':settlement, 'playback': progress, 'history': history,
                    'has_older': has_older, 'stream_preview': preview,
                    'cluster': scluster.cluster_summary(cluster, base_clock=base_clock_live, weekday=weekday_live, base_state=bundle_state_live),
                    'phone_badge': mi.phone_badge_summary(self.root, cur_epoch, bundle_state_live),
                    'micro_beats': {
                        'count': len(micro_st.get('items') or []),
                        'limit': mi.MAX_MICRO_BEATS_PER_GAP,
                        'items': list(micro_st.get('items') or []),
                        'fast_lane_available': fast_ok,
                    },
                    'undo': self.undo_summary(),
                    'preferences': ir.load_story_prefs(self.root),
                    'revision': rr._revision(files), 'state_version': self.store._ledger()['sequence'],
                    **self._status(state)}

    def update_preferences(self, body):
        self.start()
        runner_changed = isinstance(body, dict) and 'worker_runner' in body
        extra_status = {}
        with self.store._locked():
            prefs = ir.save_story_prefs(self.root, body)
            if runner_changed:
                state = self._read()
                runners = self._get_runners_map(state)
                active_runner = self._resolve_active_runner(state)
                active_bucket = runners.get(active_runner) or {}
                if isinstance(active_bucket.get('monitor'), dict):
                    state['bridge_monitor'] = active_bucket['monitor']
                if active_bucket.get('model') is not None:
                    state['bridge_model'] = active_bucket['model']
                if active_bucket.get('seen'):
                    state['bridge_seen'] = active_bucket['seen']
                self._write(state)
                st = self._status(state)
                extra_status = {
                    'bridge': st['bridge'],
                    'bridge_connected': st['bridge_connected'],
                    'bridge_model': st['bridge_model'],
                }
        self.hub.publish('preferences_updated', prefs)
        if runner_changed:
            self.hub.publish('bridge_state', {'worker_runner': prefs.get('worker_runner', 'auto')}, wake_worker=True)
        return {'preferences': prefs, **extra_status}

    def playback_progress(self, body):
        self.start()
        rr._keys(body, {'save_epoch', 'segment_id', 'revealed', 'completed', 'catchup', 'compact'}, 'playback',
                 {'save_epoch', 'segment_id', 'revealed', 'completed'})
        catchup = bool(body.get('catchup', False))
        compact = bool(body.get('compact', False))
        if 'catchup' in body and type(body['catchup']) is not bool:
            raise rr.RoundError('演播追平标记须为布尔值')
        if 'compact' in body and type(body['compact']) is not bool:
            raise rr.RoundError('演播精简标记须为布尔值')
        prewarm_args = None
        compact_result = None
        with self.store._locked():
            cur_epoch = self._save_epoch()
            if body['save_epoch'] != cur_epoch:
                raise rr.ConflictError('已切换新档，旧演播进度无效')
            files = self.store._files()
            cur_cluster = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            c_last = scluster.latest_beat(cur_cluster)
            if c_last and str(c_last.get('id') or '') == str(body['segment_id']):
                try:
                    new_cl, upd_beat, progress = scluster.update_beat_playback(
                        self.root,
                        cur_epoch,
                        body['segment_id'],
                        body['revealed'],
                        body['completed'],
                        allow_catchup=catchup,
                    )
                except ValueError as exc:
                    raise rr.ConflictError(str(exc)) from exc
                bundle_state_pb, _, _ = save_store.load_bundle(self.root, files)
                beat_msgs_all = list(upd_beat.get('messages') or [])
                beat_rev_pb = max(0, min(len(beat_msgs_all), int(progress.get('revealed') or 0)))
                if progress.get('completed'):
                    mi.sync_story_phone_events(self.root, cur_epoch, [{
                        'id': upd_beat['id'],
                        'messages': beat_msgs_all,
                        'audit': {'director_roll': upd_beat.get('director_roll') or {}},
                    }], bundle_state_pb)
                elif beat_rev_pb > 0:
                    mi.sync_story_phone_events(self.root, cur_epoch, [{
                        'id': upd_beat['id'],
                        'messages': beat_msgs_all[:beat_rev_pb],
                        'audit': {'director_roll': upd_beat.get('director_roll') or {}},
                        '_partial_sync': True,
                    }], bundle_state_pb)
                if not progress.get('completed'):
                    beat_msgs = beat_msgs_all
                    beat_rev = beat_rev_pb
                    if beat_rev < len(beat_msgs):
                        prewarm_args = (
                            beat_msgs,
                            str(upd_beat.get('request_id') or upd_beat.get('id') or ''),
                            beat_rev,
                        )
                if compact:
                    state = self._read()
                    self._expire(state)
                    public_seg = scluster.public_beat_segment(upd_beat, is_current=True)
                    compact_result = {
                        'compact': True,
                        'playback': progress,
                        'history': [public_seg],
                        'world': ir.view(self.store, files) if progress['completed'] else None,
                        'settlement': None,
                        'cluster': scluster.cluster_summary(new_cl, base_state=bundle_state_pb),
                        'phone_badge': mi.phone_badge_summary(self.root, cur_epoch, bundle_state_pb),
                        'revision': rr._revision(files),
                        'state_version': self.store._ledger()['sequence'],
                        **self._status(state),
                    }
            else:
                row = ir.segment(self.root, files)
                if not row or row['id'] != body['segment_id']:
                    raise rr.ConflictError('本段已更新，旧演播进度无效')
                progress = ir.update_playback(self.store, row, body['revealed'], body['completed'], allow_catchup=catchup)
                bundle_state_pb, _, _ = save_store.load_bundle(self.root, files)
                row_msgs_all = list(row.get('messages') or [])
                row_rev_pb = max(0, min(len(row_msgs_all), int(progress.get('revealed') or 0)))
                if progress.get('completed'):
                    mi.sync_story_phone_events(self.root, cur_epoch, [row], bundle_state_pb)
                elif row_rev_pb > 0:
                    mi.sync_story_phone_events(self.root, cur_epoch, [{
                        **row,
                        'messages': row_msgs_all[:row_rev_pb],
                        '_partial_sync': True,
                    }], bundle_state_pb)
                if not progress.get('completed'):
                    row_msgs = row_msgs_all
                    row_rev = row_rev_pb
                    if row_rev < len(row_msgs):
                        prewarm_args = (
                            row_msgs,
                            str(row.get('id') or ''),
                            row_rev,
                        )
                if compact:
                    state = self._read()
                    self._expire(state)
                    public_seg = self._public_segment(row, row, progress)
                    world = ir.view(self.store, files) if progress['completed'] else None
                    settlement = row.get('settlement') if progress['completed'] else None
                    compact_result = {
                        'compact': True,
                        'playback': progress,
                        'history': [public_seg],
                        'world': world,
                        'settlement': settlement,
                        'phone_badge': mi.phone_badge_summary(self.root, cur_epoch, bundle_state_pb),
                        'revision': rr._revision(files),
                        'state_version': self.store._ledger()['sequence'],
                        **self._status(state),
                    }
        if prewarm_args is not None:
            pw_msgs, pw_prefix, pw_start = prewarm_args
            if self._tts_controller is not None and pw_prefix:
                try:
                    self._tts_controller.update_cursor(pw_prefix, pw_start)
                except Exception:
                    pass
            self._trigger_tts_prewarm(
                pw_msgs,
                dedup_prefix=pw_prefix,
                turn_id=pw_prefix,
                stage='playback',
                start_index=pw_start,
            )
        if compact_result is not None:
            return compact_result
        return self.interaction_snapshot()

    def shop_view(self):
        self.start()
        with self.store._locked():
            files = self.store._files()
            memory = (files[rr.FILES[0]] or b'').decode('utf-8')
            engine = rr._engine(self.root, self.root)
            points = engine._read_attr_value(memory, '系统宿主', '积分')
            catalog = sp.load_shop_catalog(self.root, optional=True)
            st, _, _ = save_store.load_bundle(self.root, files)
            _shop_j = st.get('shop') if isinstance(st.get('shop'), dict) else {}
            shop_state = {
                'redeemed': copy.deepcopy(_shop_j.get('redeemed') or {}),
                'recent': list(_shop_j.get('recent') or []),
                'echoes': copy.deepcopy(_shop_j.get('echoes') or []),
            }
            dyn_items = list(_shop_j.get('dynamic_catalog') or [])
            um = sp.read_shop_unlock_metrics_full(engine, memory)
            host_biz = um['host_biz']
            heroine_affs = um['heroine_affs']
            max_affection = um['max_affection']
            max_depravity = um['max_depravity']
            row = ir.segment(self.root, files)
            prog = ir.playback(self.root, row)
            state = self._read()
            self._expire(state)
            busy = any(j['status'] in ACTIVE for j in state['jobs'].values())
            can_transact = (not busy) and (row is None or prog['completed'])
            cur_epoch = self._save_epoch()
            all_catalog_items = [
                *[{**it, 'source': 'static', 'shelf': it.get('shelf') or ('concierge' if it.get('category') == 'daily' else 'abyss')} for it in catalog['items']],
                *[{**it, 'source': it.get('source') or 'ai_restock', 'shelf': it.get('shelf') or ('concierge' if it.get('category') == 'daily' else 'abyss')} for it in dyn_items if isinstance(it, dict)],
            ]
            host_charm = int(((st.get('panels') or {}).get('系统宿主') or {}).get('魅力', um['host_charm']) or um['host_charm'])
            charm_tier = engine.charm_tier_info(host_charm)
            shop_disc = float(charm_tier.get('shop_discount', 1.0) or 1.0)
            concierge_biz_disc = sp.concierge_biz_discount(host_biz)
            unlocked_grade = sp.host_unlocked_shop_grade(host_biz, max_depravity, host_charm)
            cur_day_sv = sp._current_game_day(self, files, st)
            items = []
            for item in all_catalog_items:
                bought = shop_state['redeemed'].get(item['id'], 0)
                cap = item.get('max_per_save')
                remaining = None if cap is None else max(0, cap - bought)
                daily_lim = item.get('daily_limit')
                daily_bought = sp._shop_daily_bought(st, item['id'], cur_day_sv) if daily_lim is not None else 0
                daily_rem = None if daily_lim is None else max(0, int(daily_lim) - daily_bought)
                sold_out_today = bool(daily_lim is not None and daily_bought >= int(daily_lim))
                chk = sp.evaluate_unlock_req(
                    item.get('unlock_req'), host_biz, heroine_affs,
                    max_depravity=max_depravity, host_charm=host_charm,
                )
                base_price = int(item['price'])
                eff_price, _tot_disc, item_biz_disc = sp.effective_shop_price(
                    base_price, item.get('shelf', ''), charm_disc=shop_disc, host_biz=host_biz,
                )
                items.append({
                    **item,
                    'base_price': base_price,
                    'effective_price': eff_price,
                    'biz_discount': item_biz_disc,
                    'redeemed_count': bought,
                    'remaining': remaining,
                    'daily_limit': daily_lim,
                    'daily_bought': daily_bought,
                    'daily_remaining': daily_rem,
                    'sold_out_today': sold_out_today,
                    'sold_out': (cap is not None and bought >= cap) or sold_out_today,
                    'affordable': (points or 0) >= eff_price,
                    'unlocked': chk['unlocked'],
                    'unlock_reason': chk['reason'],
                    'unlock_hint': chk['hint'],
                })
            cs_sv = save_store.normalize_concierge_services((st.get('shop') or {}).get('concierge_services'))
            cs_used_sv = (cs_sv.get('used') or {}) if int(cs_sv.get('day', 0) or 0) == cur_day_sv else {}
            concierge_svcs_view = []
            for svc_k, svc_c in sp.CONCIERGE_SERVICES.items():
                ep_s, _, bd_s = sp.effective_shop_price(svc_c['base_price'], 'concierge', charm_disc=shop_disc, host_biz=host_biz)
                u_cnt = int(cs_used_sv.get(svc_k, 0) or 0)
                concierge_svcs_view.append({
                    **svc_c,
                    'effective_price': ep_s,
                    'biz_discount': bd_s,
                    'used_today': u_cnt,
                    'remaining_today': max(0, int(svc_c['daily_limit']) - u_cnt),
                    'affordable': (points or 0) >= ep_s,
                })
            temper_sv = save_store.normalize_abyss_temper((st.get('mechanics') or {}).get('abyss_temper'))
            host_exp_sv = int(((st.get('panels') or {}).get('系统宿主') or {}).get('经验值', 0) or 0)
            return {
                'version': catalog['version'],
                'tiers': catalog['tiers'],
                'categories': catalog.get('categories', {}),
                'charm_discount': shop_disc,
                'concierge_biz_discount': concierge_biz_disc,
                'charm_tier': charm_tier,
                'unlocked_grade': unlocked_grade,
                'unlocked_grade_label': sp.SHOP_GRADE_META[unlocked_grade]['label'],
                'grade_guide': sp.build_shop_grade_guide(um, host_charm=host_charm),
                'items': items,
                'points': points if points is not None else 0,
                'exp': host_exp_sv,
                'current_day': cur_day_sv,
                'host_biz': host_biz,
                'max_affection': max_affection,
                'max_depravity': max_depravity,
                'host_charm': host_charm,
                'dynamic_count': len(dyn_items),
                'dynamic_limit': sp.SHOP_DYNAMIC_LIMIT,
                'concierge_services': concierge_svcs_view,
                'concierge_state': cs_sv,
                'abyss_temper': temper_sv,
                'abyss_temper_costs': dict(sp.ABYSS_TEMPER_COSTS),
                'fusion_fees': {k: {'points': v[0], 'exp': v[1]} for k, v in sp.FUSION_FEES.items()},
                'recent': shop_state['recent'],
                'can_transact': can_transact,
                'busy': busy,
                'pending_proposals': (st.get('shop') or {}).get('pending_restock_proposals') or [],
                'next_eviction': [{'id': it['id'], 'name': it['name']} for it in dyn_items[:max(0,len(dyn_items)+1-sp.SHOP_DYNAMIC_LIMIT)]],
                'shop_undo': sp.get_shop_undo_status(self, files=files),
                'revision': rr._revision(files),
                'save_epoch': cur_epoch,
            }

    def redeem_shop(self, body):
        result = sp.redeem_shop_item(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'shop_redeem'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def undo_shop_purchase(self, body):
        result = sp.undo_last_shop_purchase(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'shop_purchase_undo'})
        self.hub.publish('shop_updated', {'shop_id': result['receipt'].get('shop_id', '')})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def preview_shop_custom(self, body):
        self.start()
        return sp.preview_custom_shop_draft(self, body)

    def commit_shop_custom(self, body):
        result = sp.commit_custom_shop_draft(self, body)
        kind = result['receipt'].get('kind') or 'shop_custom_buy'
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': kind})
        self.hub.publish('shop_updated', {'shop_id': result['receipt'].get('shop_id', '')})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def delete_dynamic_shop_item(self, item_id, body=None, *, require_epoch=False):
        self.start()
        save_epoch = (body or {}).get('save_epoch') if isinstance(body, dict) else None
        base_revision = (body or {}).get('base_revision') if isinstance(body, dict) else None
        request_id = (body or {}).get('request_id') if isinstance(body, dict) else None
        res = sp.delete_dynamic_shop_item(
            self,
            item_id,
            save_epoch=save_epoch,
            base_revision=base_revision,
            request_id=request_id,
            require_epoch=require_epoch,
        )
        self.hub.publish('shop_updated', {'removed_id': item_id})
        return {**res, 'snapshot': self.interaction_snapshot()}

    def claim_task_reward(self, body):
        result = sp.claim_task_reward(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'task_claim'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def combine_items(self, body):
        result = sp.combine_items(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'item_combine'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def rename_item(self, body):
        result = sp.rename_item(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'item_rename'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def wardrobe_equip(self, body):
        result = sp.wardrobe_equip_direct(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'wardrobe_equip'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def wardrobe_unequip(self, body):
        result = sp.wardrobe_unequip_direct(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'wardrobe_unequip'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def wardrobe_to_keepsake(self, body):
        result = sp.wardrobe_move_to_keepsake(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'wardrobe_to_keepsake'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def wardrobe_cycle_daily(self, body):
        result = sp.cycle_daily_outfit(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'wardrobe_cycle_daily'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def wardrobe_pin(self, body):
        result = sp.toggle_wardrobe_pin(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'wardrobe_pin'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def wardrobe_pending_wear(self, body):
        result = sp.wardrobe_set_pending_wear(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'wardrobe_pending_wear'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def discard_item(self, body):
        result = sp.discard_item(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'item_discard'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def manage_keepsake(self, body):
        result = sp.manage_keepsake(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'keepsake_manage'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def upgrade_passive(self, body):
        result = sp.upgrade_passive_skill(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'passive_upgrade'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def unlock_host_skill(self, body):
        result = sp.unlock_host_skill(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'host_skill_unlock'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def upgrade_item_budget(self, body):
        result = sp.upgrade_item_budget(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'item_budget_upgrade'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def abyss_temper(self, body):
        result = sp.abyss_temper(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'abyss_temper'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def dispatch_concierge_service(self, body):
        result = sp.dispatch_concierge_service(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'concierge_service'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def acquire_intel(self, body):
        result = sp.acquire_intel(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'intel_acquire'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def toggle_leverage(self, body):
        result = sp.toggle_business_leverage(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'business_leverage'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def pr_suppress_vigilance(self, body):
        result = sp.suppress_vigilance_pr(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'intel_pr_suppress'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def refill_leverage(self, body):
        result = sp.refill_business_leverage(self, body)
        self.hub.publish('committed', {'request_id': result['receipt']['request_id'], 'kind': 'intel_leverage_refill'})
        return {**result, 'snapshot': self.interaction_snapshot()}

    def _context(self, prepared, request_id, action, previous_error="", entry_mode=None, command=None, selected=None):
        if entry_mode != ir.MODE:
            raise rr.RoundError('仅支持正式连续互动入口 live_interaction')
        return ir.packet(self, prepared, request_id, action, command, previous_error, selected)

    def _verify_audit(self, key, proof):
        context = json.loads(self._blob(key, '.context.json').read_bytes())
        if context.get('entry_mode') != ir.MODE:
            raise rr.RoundError('仅支持正式连续互动入口 live_interaction')
        return ir.verify(self, key, proof)

    def _source_check(self, context):
        for relative, expected in context['audit'].items():
            source = self.store._path(relative)
            if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != expected:
                raise rr.ConflictError('生成期间规则或存档已改变，请显式重试: ' + relative)

    def _assemble_result(self, key, job):
        text = self._blob(key, '.result.txt').read_text(encoding='utf-8')
        result = rr.load_request(text)
        if not isinstance(result, dict):
            raise rr.RoundError('模型结果必须为JSON对象')
        context_path = self._blob(key, '.context.json')
        context = json.loads(context_path.read_bytes())
        if context.get('reading_policy', {}).get('version') != ir.READING_VERSION:
            raise rr.RoundError('任务使用旧读取契约，请显式重试以刷新正文提取目录')
        if context.get('entry_mode') != ir.MODE:
            raise rr.RoundError('仅支持正式连续互动入口 live_interaction')
        assembly = self._blob(key, '.assembled.json')
        digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
        context_digest = hashlib.sha256(context_path.read_bytes()).hexdigest()
        if assembly.is_file():
            saved = rr.load_request(assembly.read_text(encoding='utf-8'))
            if saved.get('result_sha256') != digest or saved.get('context_sha256') != context_digest:
                raise rr.ConflictError('保存的互动结果与本次任务不符')
            return saved['payload']
        audit = rr.load_request(self._blob(key, '.read-audit.json').read_text(encoding='utf-8'))
        payload = ir.assemble(self, key, job, result, context, audit)
        rr._atomic(assembly, rr._json({'result_sha256': digest, 'context_sha256': context_digest, 'payload': payload}))
        return payload

    @staticmethod
    def _model(value):
        if value is None:
            return None
        fields = ('key', 'function_type', 'provider_id', 'provider_name', 'model_id')
        if (not isinstance(value, dict) or any(not isinstance(value.get(k), str)
                or not value[k] or len(value[k]) > 512 for k in fields)
                or not isinstance(value.get('pricing_configured'), bool)):
            raise rr.RoundError('桥接模型信息无效')
        expected = json.dumps([value['function_type'], value['provider_id'], value['model_id']],
                              ensure_ascii=False, separators=(',', ':'))
        if value['key'] != expected:
            raise rr.RoundError('桥接模型标识不一致')
        return {k: value[k] for k in (*fields, 'pricing_configured')}

    @staticmethod
    def _model_key(body):
        value = body.get('model_key')
        if value is not None and (not isinstance(value, str) or not value or len(value) > 512):
            raise rr.RoundError('确认的模型标识无效')
        return value

    def create(self, body):
        if isinstance(body,dict) and body.get('entry_mode')==ir.MODE and sp.enabled(self.root):
            res = sp.create(self,body)
            task = (res or {}).get('task') or {}
            status = task.get('status')
            self.hub.publish('committed' if status == 'committed' else 'task_state',
                             {'request_id': task.get('request_id'), 'status': status},
                             wake_worker=(status == 'queued'))
            return res
        self.start()
        if (not isinstance(body, dict) or not {'request_id', 'base_revision', 'action'} <= set(body)
                or set(body) - {'request_id', 'base_revision', 'action', 'model_key', 'entry_mode', 'operation', 'save_epoch', 'selection'}):
            raise rr.RoundError('提交须包含request_id、base_revision和action，可附确认的model_key')
        model_key = self._model_key(body)
        mode, command = body.get('entry_mode'), body.get('operation')
        selected = body.get('selection')
        if mode not in (None, ir.MODE) or ((command is not None or selected is not None) and mode != ir.MODE):
            raise rr.RoundError('请求入口与操作不符')
        key, revision, action = body['request_id'], body['base_revision'], body['action']
        epoch = body.get('save_epoch')
        if mode == ir.MODE and (epoch != self._save_epoch() or not isinstance(action, str) or len(action) > 2000):
            raise rr.ConflictError('新档标识或输入长度无效，请恢复当前存档再提交')
        if not isinstance(key, str) or not rr.re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}', key):
            raise rr.RoundError('请求标识无效')
        if not isinstance(action, str) or not action.strip() or len(action) > 4000:
            raise rr.RoundError('行动须为1至4000字')
        with self.store._locked():
            state = self._read()
            if key in state['jobs']:
                job = state['jobs'][key]
                if job['action'] != action or job['base_revision'] != revision or job.get('model_key') != model_key or job.get('entry_mode') != mode or job.get('operation') != command or job.get('selection') != selected or (mode == ir.MODE and job.get('save_epoch') != epoch):
                    raise rr.ConflictError('同一请求标识不能提交不同行动')
                return {'task': self._public(job)}
        prepared = self.store.prepare()
        if prepared['base_revision'] != revision:
            raise rr.ConflictError('场景已更新，请重新载入后提交；原行动已保留')
        if mode == ir.MODE:
            ir.selection(self.root, self.store._files(), selected, action, command)
        context = self._context(prepared, key, action, entry_mode=mode, command=command, selected=selected)
        with self.store._locked():
            state = self._read()
            self._expire(state)
            if key in state['jobs']:
                job = state['jobs'][key]
                if job['action'] != action or job['base_revision'] != revision or job.get('model_key') != model_key or job.get('entry_mode') != mode or job.get('operation') != command or job.get('selection') != selected or (mode == ir.MODE and job.get('save_epoch') != epoch):
                    raise rr.ConflictError('请求标识已用于不同行动')
                return {'task': self._public(job)}
            latest = state['jobs'].get(state['latest'])
            if latest and latest['status'] in ACTIVE:
                raise rr.ConflictError('已有行动正在处理，请等待完成')
            if rr._revision(self.store._files()) != revision or (mode == ir.MODE and self._save_epoch() != epoch):
                raise rr.ConflictError('准备期间场景或新档标识已改变，请重新载入')
            if mode == ir.MODE:
                ir.selection(self.root, self.store._files(), selected, action, command)
            job = {'request_id': key, 'base_revision': revision, 'action': action,
                   'current_round': prepared['current_round'], 'status': 'queued',
                   'attempt': 0, 'created_at': time.time(), 'error': '', 'lease': None,
                   'timing': {}, 'model_key': model_key, 'entry_mode': mode, 'operation': command, 'save_epoch': epoch, 'selection': selected,
                    'cost_preview': context.get('cost_preview'),
                   'before_panel': '\n'.join(line for line in
                       (prepared['snapshot'][rr.FILES[0]] or '').split('▶ 上回合历史快照', 1)[0].splitlines()
                       if line.lstrip().startswith(('[系统宿主]', '[沈知韫]', '[徐念薇]', '[苏婉青]')))}
            rr._atomic(self._blob(key, '.context.json'), rr._json(context))
            state['jobs'][key] = job
            state['latest'] = key
            self._write(state)
            pub = {'task': self._public(job)}
        self.hub.publish('task_state', {'request_id': key, 'status': 'queued'}, wake_worker=True)
        return pub

    def retry(self, key, body=None):
        self.start()
        with self.store._locked():
            existing=self._read()['jobs'].get(key)
        if existing and existing.get('reservation'):
            res = sp.retry(self,key,body or {})
            task = (res or {}).get('task') or {}
            self.hub.publish('task_state', {'request_id': task.get('request_id'), 'status': task.get('status')},
                             wake_worker=(task.get('status') == 'queued'))
            return res
        model_key = self._model_key(body or {})
        with self.store._locked():
            state = self._read()
            self._expire(state)
            job = state['jobs'].get(key)
            if job is None:
                abort(404)
            latest = state['jobs'].get(state['latest'])
            if latest and latest['request_id'] != key and latest['status'] in ACTIVE:
                raise rr.ConflictError('另一行动正在处理')
            if job['status'] in ACTIVE or job['status'] == 'committed':
                return {'task': self._public(job)}
            original = dict(job)
        prepared = self.store.prepare()
        if prepared['base_revision'] != original['base_revision']:
            raise rr.ConflictError('该行动基于旧场景，请重新载入后重新提交')
        context = self._context(prepared, key, original['action'], original.get('error', ''),
                                entry_mode=original.get('entry_mode'), command=original.get('operation'), selected=original.get('selection'))
        with self.store._locked():
            state = self._read()
            self._expire(state)
            job = state['jobs'][key]
            if job['status'] in ACTIVE or job['status'] == 'committed':
                return {'task': self._public(job)}
            latest = state['jobs'].get(state['latest'])
            if latest and latest['request_id'] != key and latest['status'] in ACTIVE:
                raise rr.ConflictError('准备期间另一行动已开始')
            if (job != original or rr._revision(self.store._files()) != original['base_revision']):
                raise rr.ConflictError('准备期间任务或场景已更新，请检查最新状态')
            if job.get('before_panel') is None:
                memory = prepared['snapshot'][rr.FILES[0]] or ''
                job['before_panel'] = '\n'.join(line for line in
                    memory.split('▶ 上回合历史快照', 1)[0].splitlines()
                    if line.lstrip().startswith(('[系统宿主]', '[沈知韫]', '[徐念薇]', '[苏婉青]')))
            job['model_key'] = model_key
            # A retry keeps action and base identity, but reads current rules and feedback.
            rr._atomic(self._blob(key, '.context.json'), rr._json(context))
            self._blob(key, '.assembled.json').unlink(missing_ok=True)
            job.pop('generation_model', None)
            job.update(status='queued', error='', lease=None, cost_preview=context.get('cost_preview'))
            state['latest'] = key
            self._write(state)
            pub = {'task': self._public(job)}
        self.hub.publish('task_state', {'request_id': key, 'status': 'queued'}, wake_worker=True)
        return pub

    def bridge_info(self):
        with self.store._locked():
            path = self._path('bridge-key.json')
            if not path.exists():
                rr._atomic(path, rr._json({'token': secrets.token_urlsafe(32)}))
            return json.loads(path.read_bytes())

    def authorize(self, token):
        path = self._path('bridge-key.json')
        if not path.is_file() or not token:
            abort(403)
        if not hmac.compare_digest(str(token), str(json.loads(path.read_bytes())['token'])):
            abort(403)

    def _pending_flags(self, runner=''):
        has_task = False
        has_control = False
        r_filter = str(runner or '').strip().lower()
        if r_filter not in ('agy', 'operit'):
            r_filter = ''
        with self._aux_lock:
            has_aux = (
                any(j.get('status') == 'queued' for j in self._aux_jobs.values())
                if r_filter in ('', 'agy') else False
            )
        with self.store._locked():
            state = self._read()
            self._expire(state)
            active_runner = self._resolve_active_runner(state)
            job = state['jobs'].get(state['latest'])
            if job and job.get('status') == 'queued' and (not r_filter or active_runner == r_filter):
                has_task = True
            cmd = self._bridge_view(state).get('control')
            if cmd and cmd.get('status') == 'requested':
                cmd_target = cmd.get('target_runner')
                if not r_filter or cmd_target in (None, r_filter):
                    has_control = True
        if not has_task and r_filter in ('', 'operit'):
            experimental = getattr(self, 'experimental', None)
            if experimental is not None:
                with experimental.lock, experimental.db() as db:
                    experimental.expire(db)
                    if db.execute("SELECT 1 FROM jobs WHERE status='queued' LIMIT 1").fetchone():
                        has_task = True
        return has_task, has_control, has_aux

    def worker_wait(self, since_seq=0, timeout=25.0, runner=''):
        self.start()
        now = time.time()
        self._last_worker_wait_at = now
        r_key = str(runner or '').strip().lower()
        if r_key in ('agy', 'operit'):
            wait_map = getattr(self, '_runner_wait_at', None)
            if not isinstance(wait_map, dict):
                wait_map = {}
                self._runner_wait_at = wait_map
            wait_map[r_key] = now
        has_task, has_control, has_aux = self._pending_flags(runner=r_key)
        if has_task or has_control or has_aux:
            seq = self.hub.worker_seq
            reason = 'aux' if has_aux else ('task' if has_task else 'control')
            return {'wake': True, 'reason': reason, 'seq': seq, 'worker_seq': seq,
                    'has_task': has_task, 'has_control': has_control, 'has_aux': has_aux,
                    'service_epoch': self.service_epoch}
        seq = self.hub.wait_worker(since_seq, timeout=timeout)
        now2 = time.time()
        self._last_worker_wait_at = now2
        if r_key in ('agy', 'operit'):
            self._runner_wait_at[r_key] = now2
        has_task, has_control, has_aux = self._pending_flags(runner=r_key)
        wake = has_task or has_control or has_aux or seq > since_seq
        reason = 'aux' if has_aux else ('task' if has_task else ('control' if has_control else ('event' if seq > since_seq else 'timeout')))
        return {'wake': wake, 'reason': reason, 'seq': seq, 'worker_seq': seq,
                'has_task': has_task, 'has_control': has_control, 'has_aux': has_aux,
                'service_epoch': self.service_epoch}

    def claim(self, body=None):
        self.start()
        model = self._model((body or {}).get('model'))
        with self.store._locked():
            state = self._read()
            self._expire(state)
            now = time.time()
            caller = self._identify_runner(model=model)
            runners = self._get_runners_map(state)
            bucket = dict(runners.get(caller) or {})
            bucket['seen'] = now
            if model is not None:
                bucket['model'] = model
            runners[caller] = bucket
            state['bridge_runners'] = runners
            active_runner = self._resolve_active_runner(state, now=now)
            if caller != active_runner:
                self._write(state)
                return {'task': None}
            state['bridge_seen'] = now
            state['bridge_model'] = model
            job = state['jobs'].get(state['latest'])
            if not job or job['status'] != 'queued':
                self._write(state)
                return {'task': None}
            if (rr._revision(self.store._files()) != job.get('working_revision',job['base_revision'])
                    or (job.get('entry_mode') == ir.MODE and job.get('save_epoch') != self._save_epoch())):
                if job.get('reservation'):
                    sp.refund(self,state,job,'conflict','场景版本已改变，旧行动未生成。')
                else: job.update(status='conflict', error='场景版本已改变，未生成或写入旧行动')
                self._write(state)
                return {'task': None}
            # Submission model hints do not constrain a queued task.
            job['generation_model'] = model
            timing = dict(job.get('timing') or {})
            timing['queue_ms'] = max(0, round((time.time() - job.get('created_at', time.time())) * 1000))
            timing['model_id'] = model['model_id'] if model else ''
            job['timing'] = timing
            job['claimed_at'] = time.time()
            context = json.loads(self._blob(job['request_id'], '.context.json').read_text(encoding='utf-8'))
            if (context.get('protocol') != STORY_PROTOCOL or context.get('reading_policy', {}).get('version') != ir.READING_VERSION
                    or (context.get('entry_mode') == ir.MODE and context.get('interaction_protocol') != (3 if sp.enabled(self.root) else 2))):
                if job.get('reservation'):
                    sp.refund(self,state,job,'failed','任务来自旧入口，预扣已返还，请重试。')
                else: job.update(status='failed', lease=None, error='任务来自旧入口，请显式重试以刷新读取契约')
                self._write(state)
                return {'task': None}
            job.update(status='generating', lease=secrets.token_urlsafe(24),
                       lease_until=time.time() + LEASE_SECONDS, attempt=job['attempt'] + 1)
            self._write(state)
            self._clear_preview(job['request_id'])
            cur_epoch_claim = self._save_epoch()
            claimed = {'task': {'request_id': job['request_id'], 'lease': job['lease'],
                             'turns': context['turns'], 'model_key': model['key'] if model else None,
                              'previous_validation_error':context.get('previous_validation_error',''),
                              'service_epoch':self.service_epoch,'attempt':job['attempt'],'live_reading_revision':2,'action_contract_revision':1,
                              'material_delivery_revision': 1 if job.get('entry_mode') == ir.MODE else 0,
                              'material_delivery_v2': 1 if job.get('entry_mode') == ir.MODE else 0,
                              'dual_stage_protocol': 1 if job.get('entry_mode') == ir.MODE else 0,
                              'resume_stage2': bool(job.get('resume_stage2')),
                              'cluster_seal': bool(job.get('cluster_seal')),
                              'cluster_pending': bool(scluster.has_pending_beats(self.root, cur_epoch_claim)),
                              'session_nonce': str(state.get('primary_session_nonce') or ''),
                              'entry_mode': job.get('entry_mode'), 'save_epoch': cur_epoch_claim,
                              'prefs_epoch': self._prefs_epoch(),
                              'interaction_scope': context.get('interaction_scope'),
                              'room_actors': list(
                                  context['room_actors']
                                  if isinstance(context.get('room_actors'), list)
                                  else (context.get('cast') or ())
                              ),
                              'packet_bytes': self.store._path(context['packet']['path']).stat().st_size if context.get('packet') and self.store._path(context['packet']['path']).is_file() else 0,
                              'story_protocol': STORY_PROTOCOL, 'reading_preflight': 1,
                              'round_identity': {'schema_version': 1, **{field: job[field] for field in
                                  ('request_id', 'base_revision', 'current_round')}}}}
        self.hub.publish('task_state', {'request_id': job['request_id'], 'status': 'generating'})
        return claimed

    def _leased(self, state, key, lease):
        job = state['jobs'].get(key)
        if (not job or not isinstance(lease, str) or not job.get('lease') or
                not hmac.compare_digest(job['lease'], lease)):
            raise rr.ConflictError('结果属于已失效任务，未写入')
        if job['status'] == 'generating' and job['lease_until'] < time.time():
            if job.get('reservation'):
                sp.refund(self,state,job,'interrupted','生成租约已过期，预扣已返还。')
            else: job.update(status='interrupted', lease=None, error='生成连接已过期，可重试')
            self._write(state)
            self._clear_preview(key)
            raise rr.ConflictError('生成租约已过期，结果未写入')
        return job

    def material(self, key, body):
        self.start()
        # continuity_hook: 桥接在重建会话时携带的跨窗续接钩子，已正式透传至 material_delivery_v2 承接尾句。
        opt_keys = {'delivery_version', 'protocol_mode', 'synced_zone0_sha256',
                    'synced_zone1_sha256', 'last_committed_sequence', 'is_fresh_session',
                    'continuity_hook', 'synced_zone1_flags', 'injected_refs', 'injected_guides',
                    'injected_memory_fps', 'prev_state_hashes'}
        rr._keys(body, {'lease', 'chat_id', 'participant_id'} | opt_keys, '程序资料交付',
                 {'lease', 'chat_id', 'participant_id'})
        for field in ('chat_id', 'participant_id'):
            if not isinstance(body[field], str) or not 1 <= len(body[field]) <= 200:
                raise rr.RoundError('资料交付会话身份无效')
        with self.store._locked():
            state = self._read()
            job = self._leased(state, key, body['lease'])
            if job['status'] != 'generating' or job.get('entry_mode') != ir.MODE:
                raise rr.ConflictError('仅生成中的正式任务可领取资料')
            return ir.material_delivery_v2(self, key, job, body['chat_id'], body['participant_id'], options=body)

    def stream_chunk(self, key, body):
        """Accept transient in-memory streaming preview nodes; never persists to RoundStore."""
        self.start()
        rr._keys(
            body,
            {'lease', 'stage', 'messages', 'revision', 'stage1_checkpoint', 'voice_director_pending'},
            '流式预览',
            {'lease', 'stage'},
        )
        stage = body['stage']
        if stage not in ('thinking', 'streaming', 'settling', 'settling_retry'):
            raise rr.RoundError('流式阶段无效')
        voice_director_pending = bool(body.get('voice_director_pending', False))
        revision = body.get('revision', 0)
        if type(revision) is not int or revision < 0:
            raise rr.RoundError('流式版本号无效')
        raw_msgs = body.get('messages', [])
        if not isinstance(raw_msgs, list) or len(raw_msgs) > 1000:
            raise rr.RoundError('流式消息列表无效')
        with self.store._locked():
            state = self._read()
            job = self._leased(state, key, body['lease'])
            if job['status'] != 'generating' or job.get('entry_mode') != ir.MODE:
                raise rr.ConflictError('仅生成中的正式任务可推送流式预览')
            is_silent_seal = bool(job.get('cluster_seal') or job.get('interrupted_by_player'))
            context = json.loads(self._blob(key, '.context.json').read_bytes())
            allowed_cast = set(context.get('cast', []))
            protag_style = ir.load_story_prefs(self.root)['protagonist_style']
            allow_player_dlg = (protag_style != 'silent')
            max_player_dlg = ir.sc.max_player_dialogue_for_style(protag_style)
            # Early Stage-1 durability: persist stage1_checkpoint as soon as Stage 1 finishes
            # so network drop or bridge kill mid-Stage-2 never loses the already-revealed chapter.
            if stage in ('settling', 'settling_retry') and isinstance(body.get('stage1_checkpoint'), dict):
                try:
                    saved_cp = ir.save_stage1_checkpoint(self, key, job, context, body['stage1_checkpoint'])
                    if saved_cp and not job.get('has_stage1_checkpoint'):
                        job['has_stage1_checkpoint'] = True
                        self._write(state)
                except Exception:
                    pass
        if is_silent_seal:
            # Cluster-seal / interrupt-cut Stage-2 jobs cover already-played beats:
            # suppress foreground preview messages and TTS prewarm so UI stays anchored at the finished beat.
            preview = {
                'request_id': key,
                'stage': stage,
                'messages': [],
                'revision': revision,
                'updated_at': time.time(),
                'stage1_ready': False,
                'early_ready': False,
                'voice_director_pending': False,
                'cluster_seal': True,
            }
            with self._stream_lock:
                old = self._stream_preview.get(key)
                if old and revision < old.get('revision', 0):
                    return {'ok': True, 'ignored': True}
                self._stream_preview[key] = preview
            self.hub.publish('story_stream', preview)
            return {
                'ok': True,
                'count': 0,
                'stage1_ready': False,
                'stage1_guard_error': '',
                'early_ready': False,
                'early_guard_error': '',
                'cluster_seal': True,
                'interrupt_requested': False,
                'interrupt_cut_after': None,
            }
        clean_msgs = []
        player_dlg_seen = 0
        for m in raw_msgs:
            if not isinstance(m, dict):
                continue
            kind, speaker, text = m.get('kind'), m.get('speaker', ''), m.get('text', '')
            if kind not in ('dialogue', 'action', 'narration', 'thought') or not isinstance(speaker, str) or not isinstance(text, str):
                continue
            text = ir.sc.strip_preview_decision_leak(text.strip())
            if not text or len(text) > 4000:
                continue
            if kind == 'narration':
                speaker = ''
            elif kind == 'dialogue':
                if speaker == '徐志北':
                    if not allow_player_dlg or player_dlg_seen >= max_player_dlg:
                        continue
                    player_dlg_seen += 1
                elif speaker not in allowed_cast:
                    continue
            elif kind in ('action', 'thought') and speaker not in (allowed_cast | {'徐志北'}):
                continue
            item_clean = {'kind': kind, 'speaker': speaker, 'text': text}
            raw_vs = m.get('voice_script')
            if isinstance(raw_vs, str) and raw_vs.strip() and len(raw_vs.strip()) <= 5000:
                item_clean['voice_script'] = raw_vs.strip()
            raw_vmap = m.get('voice_scripts')
            if isinstance(raw_vmap, dict):
                safe_vmap = {
                    vk: vv.strip()
                    for vk, vv in raw_vmap.items()
                    if vk in vd.VALID_TIERS and isinstance(vv, str) and vv.strip() and len(vv.strip()) <= 5000
                }
                if safe_vmap:
                    item_clean['voice_scripts'] = safe_vmap
            if m.get('voice_director_polished') is True and ('voice_script' in item_clean or 'voice_scripts' in item_clean):
                item_clean['voice_director_polished'] = True
            clean_msgs.append(item_clean)
        stage1_ready = False
        stage1_guard_error = ''
        early_ready = False
        early_guard_error = ''
        if stage == 'streaming' and len(clean_msgs) >= 2:
            pfx = ir.sc.guardrail_check_prefix(
                self.root,
                context.get('location', ''),
                list(context.get('cast', [])),
                clean_msgs,
                secrets_unlocked=tuple(context.get('secrets_unlocked') or ()),
                allow_player_dialogue=allow_player_dlg,
                max_player_dialogue=max_player_dlg,
                player_input=str(job.get('action') or ''),
            )
            early_ready = bool(pfx.get('ok'))
            early_guard_error = str(pfx.get('error') or '')
        if stage in ('settling', 'settling_retry') and clean_msgs:
            try:
                ir.sc.guardrail_check(
                    self.root,
                    context.get('location', ''),
                    list(context.get('cast', [])),
                    clean_msgs,
                    '',
                    secrets_unlocked=tuple(context.get('secrets_unlocked') or ()),
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                    intimate_active=bool(context.get('intimate_active')),
                )
                stage1_ready = True
            except rr.RoundError as exc:
                stage1_ready = False
                stage1_guard_error = str(exc)
        interrupt_cut = job.get('interrupt_cut') if isinstance(job.get('interrupt_cut'), dict) else None
        preview = {'request_id': key, 'stage': stage, 'messages': clean_msgs,
                   'revision': revision, 'updated_at': time.time(),
                   'stage1_ready': stage1_ready,
                   'early_ready': early_ready,
                   'voice_director_pending': voice_director_pending}
        if stage1_guard_error:
            preview['stage1_guard_error'] = stage1_guard_error
        if early_guard_error:
            preview['early_guard_error'] = early_guard_error
        with self._stream_lock:
            old = self._stream_preview.get(key)
            if old and revision < old.get('revision', 0):
                return {'ok': True, 'ignored': True}
            self._stream_preview[key] = preview
        self.hub.publish('story_stream', preview)
        if clean_msgs and stage in ('streaming', 'settling'):
            if stage == 'streaming' and len(clean_msgs) >= 2:
                # 流式阶段每闭合 1 句即纳入免费轨整幕预热（跳过末句防续行改写；付费轨在内部自动受 streaming 锁隔离）
                self._trigger_tts_prewarm(
                    clean_msgs[:-1],
                    dedup_prefix=key,
                    turn_id=key,
                    stage=stage,
                    voice_director_pending=voice_director_pending,
                )
            elif stage == 'settling' and stage1_ready:
                self._trigger_tts_prewarm(
                    clean_msgs,
                    dedup_prefix=key,
                    turn_id=key,
                    stage=stage,
                    voice_director_pending=voice_director_pending,
                )
        return {
            'ok': True,
            'count': len(clean_msgs),
            'stage1_ready': stage1_ready,
            'stage1_guard_error': stage1_guard_error,
            'early_ready': early_ready,
            'early_guard_error': early_guard_error,
            'interrupt_requested': bool(interrupt_cut),
            'interrupt_cut_after': int(interrupt_cut['cut_after_index']) if interrupt_cut else None,
        }

    def heartbeat(self, key, lease):
        now = time.time()
        self._last_worker_wait_at = now
        with self.store._locked():
            state = self._read()
            job = self._leased(state, key, lease)
            if job['status'] == 'generating':
                job['lease_until'] = now + LEASE_SECONDS
            state['bridge_seen'] = now
            mon = state.get('bridge_monitor')
            if isinstance(mon, dict):
                mon['received_at'] = now
            runner_kind = self._identify_runner(
                runtime=mon if isinstance(mon, dict) else None,
                model=job.get('generation_model') or state.get('bridge_model'),
            )
            if not hasattr(self, '_runner_wait_at') or not isinstance(self._runner_wait_at, dict):
                self._runner_wait_at = {}
            self._runner_wait_at[runner_kind] = now
            runners = state.setdefault('bridge_runners', {})
            if isinstance(runners, dict):
                bucket = runners.get(runner_kind)
                if not isinstance(bucket, dict):
                    bucket = {}
                    runners[runner_kind] = bucket
                bucket['seen'] = now
                if isinstance(bucket.get('monitor'), dict):
                    bucket['monitor']['received_at'] = now
            self._write(state)
            ic = job.get('interrupt_cut') if isinstance(job.get('interrupt_cut'), dict) else None
            return {
                'status': job['status'],
                'interrupt_requested': bool(ic),
                'interrupt_cut_after': int(ic['cut_after_index']) if ic else None,
            }

    def result(self, key, body):
        self.start()
        timing_update = body.get('timing', {})
        int_timing = {
            'generation_ms', 'settlement_ms', 'preflight_ms',
            'generation_passes', 'settlement_passes', 'voice_director_ms',
        }
        str_timing = {'settlement_model_id', 'voice_director_tier', 'voice_director_status'}
        allowed_timing = int_timing | str_timing
        if (not isinstance(timing_update, dict) or set(timing_update) - allowed_timing
                or any(type(timing_update.get(k)) is not int or not 0 <= timing_update[k] <= 3600000
                       for k in int_timing if k in timing_update)
                or ('generation_passes' in timing_update and not 0 <= timing_update['generation_passes'] <= 2)
                or ('settlement_passes' in timing_update and not 1 <= timing_update['settlement_passes'] <= 4)
                or any(not isinstance(timing_update.get(k), str) or len(timing_update[k]) > 256
                       for k in str_timing if k in timing_update)):
            raise rr.RoundError('耗时统计字段无效')
        allow_settlement_retry = bool(body.get('allow_settlement_retry'))
        stage1_fallback = None
        with self.store._locked():
            state = self._read()
            job = self._leased(state, key, body.get('lease'))
            if job['status'] == 'committed':
                return {'task': self._public(job)}
            if job['status'] not in {'generating', 'validating'}:
                raise rr.ConflictError('任务已结束，结果未写入')
            if body.get('error') and job['status'] == 'validating':
                raise rr.ConflictError('已有待提交结果，不能替换为错误')
            if body.get('error'):
                saved_cp = False
                if job.get('entry_mode') == ir.MODE:
                    if isinstance(body.get('stage1_checkpoint'), dict):
                        try:
                            context = json.loads(self._blob(key, '.context.json').read_bytes())
                            saved_cp = ir.save_stage1_checkpoint(self, key, job, context, body['stage1_checkpoint'])
                        except Exception:
                            saved_cp = False
                    elif job.get('has_stage1_checkpoint') and ir.load_stage1_checkpoint(self, key, job):
                        saved_cp = True
                if not saved_cp:
                    ir.clear_stage1_checkpoint(self, key)
                job['has_stage1_checkpoint'] = bool(saved_cp)
                job['resume_stage2'] = False
                if job.get('reservation'):
                    sp.refund(self,state,job,'failed','模型生成失败，预扣已返还：'+str(body['error'])[:500])
                else: job.update(status='failed', error='模型生成失败：' + str(body['error'])[:500], lease=None)
                self._write(state)
                self.record_diagnostic(key, stage='bridge_error', status=job['status'], error=job.get('error', ''), job=job)
                self._clear_preview(key)
                pub = {'task': self._public(job)}
                self.hub.publish('task_state', {'request_id': key, 'status': job['status']})
                return pub
            if body.get('cluster_stage1_only') is True:
                return self._commit_cluster_stage1_beat(key, body, timing_update)
            ic_race = job.get('interrupt_cut') if isinstance(job.get('interrupt_cut'), dict) else None
            if body.get('interrupt_handled') is True or (isinstance(ic_race, dict) and job['status'] == 'generating'):
                return self._handle_result_interrupt_cut(key, state, job, body, timing_update, ic_race)
            text = body.get('text')
            if not isinstance(text, str) or len(text.encode('utf-8')) > 4 * 1024 * 1024:
                raise rr.RoundError('模型结果须为4MiB内的JSON文本')
            if timing_update:
                job['timing'].update(timing_update)
                job['returned_at'] = time.time()
                job['validation_started_at'] = job['returned_at']
            awaiting_review_pub = None
            auto_regen_hint = None
            soft_only_hint = None
            soft_only_epoch = None
            if job['status'] == 'validating':
                if self._blob(key, '.result.txt').read_text(encoding='utf-8') != text:
                    raise rr.ConflictError('同一任务已有待提交结果，不得更换')
            else:
                try:
                    audit = self._verify_audit(key, body.get('conversation_audit'))
                except rr.RoundError as exc:
                    ir.clear_stage1_checkpoint(self, key)
                    job['has_stage1_checkpoint'] = False
                    job['resume_stage2'] = False
                    if job.get('reservation'):
                        sp.refund(self,state,job,'conflict' if isinstance(exc,rr.ConflictError) else 'failed','读取校验未通过，预扣已返还：'+str(exc))
                    else: job.update(status='conflict' if isinstance(exc, rr.ConflictError) else 'failed',
                               error='读取校验未通过：' + str(exc), lease=None)
                    self._write(state)
                    self.record_diagnostic(key, stage='read_audit', status=job['status'], error=job.get('error', ''), job=job, raw_text=text)
                    self._clear_preview(key)
                    pub = {'task': self._public(job)}
                    self.hub.publish('task_state', {'request_id': key, 'status': job['status']})
                    return pub
                parsed_dual = None
                validated_payload = None
                if job.get('entry_mode') == ir.MODE:
                    context = json.loads(self._blob(key, '.context.json').read_bytes())
                    mem_cons_retries = int(job.get('memory_consistency_retries') or 0)
                    try:
                        maybe_parsed = rr.load_request(text)
                        if isinstance(maybe_parsed, dict) and maybe_parsed.get('dual_stage_version') == 1:
                            parsed_dual = maybe_parsed
                        if isinstance(maybe_parsed, dict):
                            cand_payload = ir.assemble(self, key, job, maybe_parsed, context, audit)
                            ir.validate(
                                self.root, cand_payload, self.store._files(),
                                check_memory_consistency=(allow_settlement_retry and parsed_dual is not None and mem_cons_retries < 1),
                            )
                            validated_payload = cand_payload
                    except rr.ConflictError:
                        if allow_settlement_retry and parsed_dual is not None:
                            raise
                        validated_payload = None
                    except rr.RoundError as exc:
                        if allow_settlement_retry and parsed_dual is not None:
                            msg = str(exc)
                            # Settlement-layer errors (or foreground missing ONLY the decision block after
                            # passing prose & redline guardrails) are safely retryable without re-running foreground.
                            if '[memory_state_conflict]' in msg:
                                if mem_cons_retries < 1:
                                    job['memory_consistency_retries'] = mem_cons_retries + 1
                                    self._write(state)
                                    self.record_diagnostic(
                                        key, stage='stage2_auto_retry', status='retryable_settlement',
                                        error=msg, job=job, context=context, raw_text=text,
                                    )
                                    return {'retryable_settlement': True, 'error': msg, 'task': self._public(job)}
                            elif ir.is_settlement_retryable_error(msg):
                                self.record_diagnostic(
                                    key, stage='stage2_auto_retry', status='retryable_settlement',
                                    error=msg, job=job, context=context, raw_text=text,
                                )
                                return {'retryable_settlement': True, 'error': msg, 'task': self._public(job)}
                        validated_payload = None
                if parsed_dual is not None and isinstance(body.get('conversation_audit'), dict):
                    stage1_fallback = {
                        'foreground_text': parsed_dual.get('foreground_text', ''),
                        'generation_ms': timing_update.get('generation_ms', 0) if isinstance(timing_update, dict) else 0,
                        'base_audit': body.get('conversation_audit'),
                    }

                awaiting_review_pub = None
                auto_regen_hint = None
                soft_only_hint = None
                soft_only_epoch = None
                is_action_turn = (not sp.enabled(self.root)) or ((job.get('cost_preview') or {}).get('kind') == 'action')
                review_signals = (
                    (validated_payload.get('audit') or {}).get('review_signals')
                    if isinstance(validated_payload, dict) else None
                )
                if is_action_turn and review_signals:
                    review_payload = sc.build_review_payload(
                        review_signals,
                        validated_payload.get('messages') or [],
                        regen_count=int(job.get('review_regen_count') or 0),
                    )
                    if review_payload:
                        drift_mode = ir.load_story_prefs(self.root).get('drift_review_mode', 'ask')
                        if drift_mode == 'soft_only':
                            soft_only_hint = review_payload['correction_hint']
                            soft_only_epoch = job.get('save_epoch') or self._save_epoch()
                        elif drift_mode == 'auto_regen' and int(job.get('review_regen_count') or 0) < 1:
                            auto_regen_hint = review_payload['correction_hint']
                        else:
                            rr._atomic(self._blob(key, '.read-audit.json'), rr._json(audit))
                            rr._atomic(self._blob(key, '.result.txt'), text.encode('utf-8'))
                            job.update(status='awaiting_review', error='', lease=None, review=review_payload)
                            self._write(state)
                            awaiting_review_pub = {'task': self._public(job)}
                if awaiting_review_pub is None and auto_regen_hint is None:
                    rr._atomic(self._blob(key, '.read-audit.json'), rr._json(audit))
                    rr._atomic(self._blob(key, '.result.txt'), text.encode('utf-8'))
                    job.update(status='validating', validating_since=time.time(), error='')
                    job.pop('review', None)
                    self._write(state)
        if awaiting_review_pub is not None:
            self._clear_preview(key)
            self.hub.publish('task_state', {'request_id': key, 'status': 'awaiting_review'})
            return awaiting_review_pub
        if auto_regen_hint is not None:
            return self._requeue_drift_job(key, auto_regen_hint)
        res = self._finish(key, stage1_fallback=stage1_fallback)
        if soft_only_hint and (res.get('task') or {}).get('status') == 'committed':
            ir.save_persona_correction(
                self.root, save_epoch=soft_only_epoch, hint=soft_only_hint, source_request_id=key,
            )
        return res

    def _requeue_drift_job(self, key, hint):
        """Clear failed/drifted blobs, store targeted retry guidance, and requeue cleanly with full refund/re-reserve."""
        clean_hint = re.sub(r'[\r\n]+', ' ', str(hint or '')).strip()[:200]
        with self.store._locked():
            state = self._read()
            job = state['jobs'].get(key)
            if job is None:
                abort(404)
            cur_status = job.get('status')
            if cur_status not in ('generating', 'awaiting_review'):
                raise rr.ConflictError(f'任务当前状态为 {cur_status}，无法重新入队重推，请刷新界面')
            ir.clear_stage1_checkpoint(self, key)
            job['has_stage1_checkpoint'] = False
            job['resume_stage2'] = False
            job['review_regen_count'] = int(job.get('review_regen_count') or 0) + 1
            job['drift_retry_guidance'] = clean_hint
            job.pop('review', None)
            self._blob(key, '.result.txt').unlink(missing_ok=True)
            self._blob(key, '.read-audit.json').unlink(missing_ok=True)
            self._blob(key, '.assembled.json').unlink(missing_ok=True)
            has_res = bool(job.get('reservation'))
            # Move out of 'generating' so sp.retry() refunds held reservation (or non-charged retry() proceeds).
            job.update(status='awaiting_review' if has_res else 'failed', lease=None, error='')
            self._write(state)
        self._clear_preview(key)
        if has_res:
            try:
                res = sp.retry(self, key, {'resume_stage2': False})
            except Exception as exc:
                # 防止 sp.retry 失败时任务停留在无 review 数据的 awaiting_review 死锁态
                with self.store._locked():
                    st_fb = self._read()
                    jb_fb = st_fb['jobs'].get(key)
                    if isinstance(jb_fb, dict) and jb_fb.get('status') == 'awaiting_review' and not jb_fb.get('review'):
                        sp.refund(self, st_fb, jb_fb, 'failed', '偏离重推失败：' + _redact_secret_text(exc))
                        self._write(st_fb)
                raise
            task = (res or {}).get('task') or {}
            self.hub.publish(
                'task_state',
                {'request_id': task.get('request_id', key), 'status': task.get('status')},
                wake_worker=(task.get('status') == 'queued'),
            )
            return res
        return self.retry(key, {})

    def review_decision(self, key, body):
        """Handle player decision on a Tier-2 awaiting_review task: regenerate, accept_with_correction, accept, or cancel."""
        self.start()
        rr._keys(body, {'decision'}, '偏离裁决', {'decision'})
        decision_val = str(body.get('decision') or '').strip()
        if decision_val not in ('regenerate', 'accept_with_correction', 'accept', 'cancel'):
            raise rr.RoundError('偏离裁决须为 regenerate、accept_with_correction、accept 或 cancel')
        hint = ''
        cur_epoch = ''
        with self.store._locked():
            state = self._read()
            self._expire(state)
            job = state['jobs'].get(key)
            if job is None:
                abort(404)
            status = job.get('status')
            if status != 'awaiting_review':
                if decision_val in ('accept', 'accept_with_correction') and status == 'committed':
                    return {'task': self._public(job)}
                if decision_val == 'cancel' and status == 'cancelled':
                    return {'task': self._public(job)}
                raise rr.ConflictError('当前任务不在待裁决状态，请刷新界面')
            hint = str((job.get('review') or {}).get('correction_hint') or '').strip()
            cur_epoch = str(job.get('save_epoch') or self._save_epoch())
            if decision_val in ('accept', 'accept_with_correction'):
                job.update(status='validating', validating_since=time.time(), error='')
                job.pop('review', None)
                job.pop('drift_retry_guidance', None)
                self._write(state)
        if decision_val == 'cancel':
            res = sp.cancel(self, key)
            self._clear_preview(key)
            self.hub.publish('task_state', {'request_id': key, 'status': 'cancelled'})
            return res
        if decision_val == 'regenerate':
            return self._requeue_drift_job(key, hint)
        res = self._finish(key)
        if decision_val == 'accept_with_correction' and (res.get('task') or {}).get('status') == 'committed' and hint:
            ir.save_persona_correction(self.root, save_epoch=cur_epoch, hint=hint, source_request_id=key)
        return res

    def _post_turn_privacy_guard(self, key, files, *, text='', op=None):
        """Compute post-commit B2 privacy taint metadata from committed save state & assembled resolution."""
        try:
            post_state = ir.view(self.store, files)
            res_obj = None
            op_eff = op
            txt_eff = str(text or '')
            ap = self._blob(key, '.assembled.json')
            if ap.is_file():
                asm = json.loads(ap.read_bytes())
                if isinstance(asm, dict):
                    if isinstance(asm.get('resolution'), dict):
                        res_obj = asm['resolution']
                    if op_eff is None and isinstance(asm.get('operation'), dict):
                        op_eff = asm['operation']
            cp = self._blob(key, '.context.json')
            if cp.is_file():
                ctx = json.loads(cp.read_bytes())
                if isinstance(ctx, dict):
                    if op_eff is None and isinstance(ctx.get('command'), dict):
                        op_eff = ctx['command']
                    if not txt_eff:
                        txt_eff = str(((ctx.get('v2_packet_meta') or {}).get('input')) or '')
            return ir.build_privacy_guard_meta(post_state, text=txt_eff, op=op_eff, resolution=res_obj)
        except Exception:
            return None

    def _finish(self, key, stage1_fallback=None):
        with self.store._locked():
            existing=self._read()['jobs'][key]
        if existing.get('reservation'):
            sp.finish(self,key)
            committed_msgs = []
            committed_seg_id = ''
            with self.store._locked():
                state = self._read()
                current = state['jobs'][key]
                after_privacy_guard = None
                if current['status'] == 'committed':
                    ir.clear_stage1_checkpoint(self, key)
                    current['has_stage1_checkpoint'] = False
                    current['resume_stage2'] = False
                    current.pop('review', None)
                    current.pop('drift_retry_guidance', None)
                    is_action_commit = (not current.get('cost_preview')) or (current.get('cost_preview') or {}).get('kind') == 'action'
                    if is_action_commit:
                        pending_corr = ir.load_persona_correction(self.root)
                        if pending_corr and pending_corr.get('source_request_id') != key:
                            ir.clear_persona_correction(self.root)
                    if current.get('returned_at'):
                        current.setdefault('timing', {})['acceptance_ms'] = max(0, round((time.time() - current['returned_at']) * 1000))
                        current['committed_at'] = time.time()
                    if current.get('cluster_seal'):
                        scluster.clear_cluster(self.root)
                    mi.clear_micro_state(self.root)
                    self._write(state)
                    self._promote_pending_undo(key)
                    cur_files_f = None
                    try:
                        cur_files_f = self.store._files()
                        after_privacy_guard = self._post_turn_privacy_guard(
                            key, cur_files_f, text=str(current.get('action') or ''), op=current.get('operation'),
                        )
                        seg = ir.segment(self.root, cur_files_f)
                        if seg and seg.get('messages'):
                            committed_msgs = list(seg['messages'])
                            committed_seg_id = str(seg.get('id') or '')
                    except Exception:
                        committed_msgs = []
                    self._gc_runtime_artifacts(state)
                elif current['status'] == 'failed':
                    saved_cp = False
                    if stage1_fallback and ir.is_settlement_retryable_error(current.get('error', '')):
                        try:
                            context = json.loads(self._blob(key, '.context.json').read_bytes())
                            saved_cp = ir.save_stage1_checkpoint(self, key, current, context, stage1_fallback)
                        except Exception:
                            saved_cp = False
                    if not saved_cp:
                        ir.clear_stage1_checkpoint(self, key)
                    current['has_stage1_checkpoint'] = bool(saved_cp)
                    current['resume_stage2'] = False
                    self._write(state)
                    self.record_diagnostic(
                        key, stage='stage2_settlement' if saved_cp else 'finish',
                        status='failed', error=current.get('error', ''), job=current,
                    )
                elif current['status'] == 'conflict':
                    ir.clear_stage1_checkpoint(self, key)
                    current['has_stage1_checkpoint'] = False
                    current['resume_stage2'] = False
                    self._write(state)
                    self.record_diagnostic(
                        key, stage='finish', status='conflict',
                        error=current.get('error', ''), job=current,
                    )
                pub = {
                    'task': self._public(current),
                    **({'after_privacy_guard': after_privacy_guard} if isinstance(after_privacy_guard, dict) else {}),
                }
            self._clear_preview(key)
            if committed_msgs and not current.get('cluster_seal'):
                self._on_turn_committed_tts(key, committed_seg_id if current['status'] == 'committed' else '', committed_msgs)
            elif current.get('cluster_seal') and committed_seg_id and self._tts_controller is not None:
                try:
                    self._tts_controller.evict_old_free_turns(str(committed_seg_id), keep_turns=2)
                except Exception:
                    pass
            self.hub.publish('committed' if current['status'] == 'committed' else 'task_state',
                             {'request_id': key, 'status': current['status']})
            if current['status'] == 'committed' and isinstance(current.get('chained_interrupt_action'), dict):
                chained = dict(current['chained_interrupt_action'])
                try:
                    self._dispatch_chained_interrupt(chained)
                except Exception as exc:
                    self.record_diagnostic(key, stage='chained_interrupt', status='failed', error=str(exc), job=current)
            return pub
        with self.store._locked():
            state = self._read()
            job = dict(state['jobs'][key])
        if job['status'] != 'validating':
            return {'task': self._public(job)}
        try:
            payload = self._assemble_result(key, job)
            context = json.loads(self._blob(key, '.context.json').read_bytes())
            read_audit = json.loads(self._blob(key, '.read-audit.json').read_bytes())
            baseline = dict(context['audit'])
            baseline.update({record['path']: record['source_sha256_at_result']
                             for record in read_audit['verified_tools'] if 'source_sha256_at_result' in record})
            receipt = self.store.submit(payload, _source_baseline=baseline)
            status, error = 'committed', ''
        except rr.ConflictError as exc:
            receipt, status, error = None, 'conflict', str(exc)
        except rr.RoundError as exc:
            receipt, status, error = None, 'failed', '回合校验未通过：' + str(exc)
        # Storage failures leave the saved result in validating for replay after recovery.
        committed_msgs = []
        committed_seg_id = ''
        with self.store._locked():
            state = self._read()
            current = state['jobs'][key]
            if current['status'] == 'validating':
                current.update(status=status, error=error, receipt=receipt)
                if status == 'committed':
                    current.pop('review', None)
                    current.pop('drift_retry_guidance', None)
                    pending_corr = ir.load_persona_correction(self.root)
                    if pending_corr and pending_corr.get('source_request_id') != key:
                        ir.clear_persona_correction(self.root)
                if current.get('returned_at'):
                    current.setdefault('timing', {})['acceptance_ms'] = max(0, round((time.time() - current['returned_at']) * 1000))
                    current['committed_at'] = time.time()
                self._write(state)
            if current['status'] in ('failed', 'conflict'):
                self.record_diagnostic(
                    key, stage='commit', status=current['status'],
                    error=current.get('error', ''), job=current,
                )
            after_privacy_guard_nc = None
            if current['status'] == 'committed':
                self._promote_pending_undo(key)
                try:
                    cur_files_nc = self.store._files()
                    seg = ir.segment(self.root, cur_files_nc)
                    if seg and seg.get('messages'):
                        committed_msgs = list(seg['messages'])
                        committed_seg_id = str(seg.get('id') or '')
                    after_privacy_guard_nc = self._post_turn_privacy_guard(
                        key, cur_files_nc, text=str(current.get('action') or ''), op=current.get('operation'),
                    )
                except Exception:
                    committed_msgs = []
            pub = {
                'task': self._public(current),
                **({'after_privacy_guard': after_privacy_guard_nc} if isinstance(after_privacy_guard_nc, dict) else {}),
            }
        self._clear_preview(key)
        if committed_msgs and not current.get('cluster_seal'):
            self._on_turn_committed_tts(key, committed_seg_id, committed_msgs)
        elif current.get('cluster_seal') and committed_seg_id and self._tts_controller is not None:
            try:
                self._tts_controller.evict_old_free_turns(str(committed_seg_id), keep_turns=2)
            except Exception:
                pass
        self.hub.publish('committed' if current['status'] == 'committed' else 'task_state',
                         {'request_id': key, 'status': current['status']})
        return pub

    def record_diagnostic(self, key, *, stage, status, error, job=None, context=None, raw_text=None, traceback_text=''):
        """Append a compact, secret-free failure diagnostic entry to 日志/story_diagnostics.{log,jsonl}."""
        try:
            stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
            ctx = context if isinstance(context, dict) else None
            if ctx is None and key:
                try:
                    cpath = self._blob(key, '.context.json')
                    if cpath.is_file():
                        ctx = json.loads(cpath.read_bytes())
                except Exception:
                    ctx = None
            raw = raw_text
            if raw is None and key:
                try:
                    rpath = self._blob(key, '.result.txt')
                    if rpath.is_file():
                        raw = rpath.read_text(encoding='utf-8')
                except Exception:
                    raw = None
            state_snap = (ctx or {}).get('state') if isinstance((ctx or {}).get('state'), dict) else {}
            v2_meta = (ctx or {}).get('v2_packet_meta') if isinstance((ctx or {}).get('v2_packet_meta'), dict) else {}
            v2_scen = v2_meta.get('scenario') if isinstance(v2_meta.get('scenario'), dict) else {}
            diag_loc = str(state_snap.get('location') or v2_scen.get('location') or v2_meta.get('location') or (ctx or {}).get('location') or '')
            diag_cast = list(state_snap.get('cast') or v2_scen.get('cast') or v2_meta.get('cast') or (ctx or {}).get('cast') or ())
            if not diag_loc or not diag_cast:
                try:
                    mem_raw = (self.store._files().get(rr.FILES[0]) or b'').decode('utf-8', errors='replace')
                    if mem_raw:
                        pres = rr._engine(self.root, self.root).parse_presence_from_memory(mem_raw)
                        diag_loc = diag_loc or str((pres.get('徐志北') or {}).get('location') or '')
                        if not diag_cast and diag_loc:
                            diag_cast = list(ir.scene_cast(pres, mem_raw, diag_loc) or ())
                except Exception:
                    pass
            player_input = str((job or {}).get('action') or (ctx or {}).get('input') or '')[:400]
            req_op = (job or {}).get('operation') or (ctx or {}).get('command')
            fg_excerpt = ''
            settle_summary = None
            if isinstance(raw, str) and raw.strip():
                try:
                    parsed_raw = rr.load_request(raw)
                except Exception:
                    parsed_raw = None
                if isinstance(parsed_raw, dict):
                    if isinstance(parsed_raw.get('foreground_text'), str):
                        fg_excerpt = parsed_raw['foreground_text'].strip()[:300]
                    st_raw = parsed_raw.get('settlement') if isinstance(parsed_raw.get('settlement'), dict) else parsed_raw
                    res_raw = st_raw.get('resolution') if isinstance(st_raw.get('resolution'), dict) else {}
                    settle_summary = {
                        'operation': st_raw.get('operation'),
                        'handoff': st_raw.get('handoff'),
                        'quality_flags': st_raw.get('quality_flags'),
                        'resolution_category': res_raw.get('category'),
                        'resolution_events': res_raw.get('events'),
                        'resolution_task': res_raw.get('task'),
                        'resolution_items': res_raw.get('items'),
                        'resolution_intel_used': res_raw.get('intel_used'),
                        'resolution_clock': res_raw.get('clock'),
                        'resolution_sleep': res_raw.get('sleep'),
                    }
                    settle_summary = {k: v for k, v in settle_summary.items() if v is not None}
                else:
                    fg_excerpt = raw.strip()[:400]
            entry = {
                'time': stamp,
                'request_id': str(key or ''),
                'stage': str(stage or ''),
                'status': str(status or ''),
                'error': _redact_secret_text(error)[:800],
                'location': diag_loc,
                'cast': diag_cast,
                'player_input': player_input,
                'requested_operation': req_op,
                'has_stage1_checkpoint': bool((job or {}).get('has_stage1_checkpoint')),
                'settlement_snapshot': settle_summary,
                'foreground_excerpt': fg_excerpt,
                'traceback': _redact_secret_text(traceback_text)[:1600],
            }
            settle_str = json.dumps(settle_summary, ensure_ascii=False)[:2400] if settle_summary is not None else '（无）'
            lines = [
                f'[{stamp}] [{entry["stage"]}/{entry["status"]}] req={entry["request_id"]}',
                f'错误：{entry["error"]}',
                f'场景：{entry["location"] or "未知"} | 在场：{",".join(entry["cast"]) or "未知"} | 主模型留存：{entry["has_stage1_checkpoint"]}',
                f'玩家输入：{player_input or "（空）"}',
            ]
            if req_op:
                lines.append('预挂载操作：' + json.dumps(req_op, ensure_ascii=False)[:400])
            lines.append('副模型结算关键字段：' + settle_str)
            if fg_excerpt:
                lines.append('正文片段：' + fg_excerpt.replace('\n', ' ')[:260])
            if entry['traceback']:
                lines.append('堆栈：\n' + entry['traceback'])
            block = '\n'.join(lines) + '\n' + ('-' * 60) + '\n'

            log_dir = self.root / '日志'
            log_path = log_dir / 'story_diagnostics.log'
            jsonl_path = log_dir / 'story_diagnostics.jsonl'
            with _ERROR_LOG_LOCK:
                log_dir.mkdir(parents=True, exist_ok=True)
                if log_path.is_file() and log_path.stat().st_size > 524288:
                    log_path.write_bytes(log_path.read_bytes()[-262144:])
                with log_path.open('a', encoding='utf-8') as out:
                    out.write(block)
                rows = []
                if jsonl_path.is_file():
                    for ln in jsonl_path.read_text(encoding='utf-8', errors='replace').splitlines():
                        ln = ln.strip()
                        if ln:
                            rows.append(ln)
                rows.append(json.dumps(entry, ensure_ascii=False))
                jsonl_path.write_text('\n'.join(rows[-40:]) + '\n', encoding='utf-8')
        except Exception:
            pass

    def diagnostics_view(self, request_id='', limit=5):
        """Return recent diagnostic entries plus a ready-to-paste summary for troubleshooting."""
        limit = max(1, min(20, int(limit or 5)))
        req_id = str(request_id or '').strip()
        jsonl_path = self.root / '日志' / 'story_diagnostics.jsonl'
        entries = []
        if jsonl_path.is_file():
            with _ERROR_LOG_LOCK:
                raw_lines = jsonl_path.read_text(encoding='utf-8', errors='replace').splitlines()
            for ln in raw_lines:
                try:
                    obj = json.loads(ln)
                    if isinstance(obj, dict):
                        entries.append(obj)
                except Exception:
                    continue
        if req_id:
            matched = [e for e in entries if e.get('request_id') == req_id]
            picked = matched[-limit:] if matched else entries[-limit:]
        else:
            picked = entries[-limit:]
        parts = []
        for idx, e in enumerate(picked, 1):
            settle_s = json.dumps(e.get('settlement_snapshot'), ensure_ascii=False)[:1800] if e.get('settlement_snapshot') else '（无）'
            seg = [
                f"### 异常记录 #{idx} [{e.get('time', '')}] ({e.get('stage', '')}/{e.get('status', '')})",
                f"- 请求ID：`{e.get('request_id', '')}`",
                f"- 错误：`{e.get('error', '')}`",
                f"- 场景：{e.get('location') or '未知'} | 在场：{','.join(e.get('cast') or ()) or '未知'}",
                f"- 玩家输入：{e.get('player_input') or '（空）'}",
                f"- 副模型结算关键字段：`{settle_s}`",
            ]
            if e.get('requested_operation'):
                seg.append('- 预挂载操作：`' + json.dumps(e.get('requested_operation'), ensure_ascii=False)[:400] + '`')
            if e.get('foreground_excerpt'):
                seg.append('- 正文摘录：' + str(e['foreground_excerpt']).replace('\n', ' ')[:240])
            if e.get('traceback'):
                seg.append('- 堆栈：\n```\n' + str(e['traceback'])[:1200] + '\n```')
            parts.append('\n'.join(seg))
        copy_text = '\n\n'.join(parts) if parts else '暂无异常诊断记录（日志文件：日志/story_diagnostics.log）。'
        return {
            'log_file': '日志/story_diagnostics.log',
            'count': len(picked),
            'entries': picked,
            'copy_text': copy_text,
        }

    # ---------------- M1–M4: Cluster Seal, Mid-Scene Interrupt, System 1 Micro-Beat, Diegetic Phone, Scale Wager ----------------

    def _fast_lane_channel(self):
        """Resolve effective fast-lane channel (Antigravity CLI or external HTTP API) without exposing secrets."""
        try:
            import agy_story_worker as agy_w
            cfg_path = self._agy_config_path()
            cfg = agy_w.load_config(cfg_path)
            return agy_w.resolve_micro_beat_channel(cfg)
        except Exception:
            return {'ready': False, 'kind': 'none', 'model_id': '', 'reason': '模型配置读取异常'}

    def _fast_lane_available(self):
        """Return True iff micro-beat & Diegetic Phone have a ready Antigravity or external HTTP API channel."""
        return bool(self._fast_lane_channel().get('ready'))

    def _handle_result_interrupt_cut(self, key, state, job, body, timing_update, ic):
        """Handle mid-scene interrupt that arrived post-Stage1 or raced late Stage-2 completion."""
        context = json.loads(self._blob(key, '.context.json').read_bytes())
        protag_style = ir.load_story_prefs(self.root)['protagonist_style']
        allow_player_dlg = (protag_style != 'silent')
        is_cluster_ctx = bool(job.get('cluster_seal') or context.get('cluster_seal'))
        beat_mult = max(1, int(job.get('cluster_beat_count') or context.get('cluster_beat_count') or 1)) if is_cluster_ctx else 1
        max_player_dlg = sc.max_player_dialogue_for_style(protag_style) * beat_mult
        try:
            self._verify_audit(key, body.get('conversation_audit'))
        except rr.RoundError as exc:
            ir.clear_stage1_checkpoint(self, key)
            job['has_stage1_checkpoint'] = False
            job['resume_stage2'] = False
            if job.get('reservation'):
                sp.refund(self, state, job, 'failed', '读取校验未通过，预扣已返还：' + str(exc))
            else:
                job.update(status='failed', error='读取校验未通过：' + str(exc), lease=None)
                self._write(state)
            self._clear_preview(key)
            self.hub.publish('task_state', {'request_id': key, 'status': job['status']})
            return {'task': self._public(job)}

        fg_msgs = []
        fg_text = str(body.get('foreground_text') or '').strip()
        if isinstance(body.get('foreground_messages'), list) and body['foreground_messages']:
            fg_msgs = list(body['foreground_messages'])
        elif isinstance(body.get('text'), str) and body['text'].strip():
            try:
                parsed_dual = rr.load_request(body['text'])
                if isinstance(parsed_dual, dict):
                    if isinstance(parsed_dual.get('foreground_text'), str) and parsed_dual['foreground_text'].strip():
                        fg_text = parsed_dual['foreground_text'].strip()
                    if isinstance(parsed_dual.get('messages'), list) and parsed_dual['messages']:
                        fg_msgs = list(parsed_dual['messages'])
            except Exception:
                pass
        if not fg_msgs and fg_text:
            try:
                fg_msgs = sc.parse_stream_story(
                    fg_text,
                    allowed_speakers=list(context.get('cast') or []),
                    partial=False,
                    allow_missing_decision=True,
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                )['messages']
            except Exception:
                fg_msgs = []
        if isinstance(ic, dict) and isinstance(ic.get('cut_after_index'), int) and fg_msgs:
            cut_idx = max(0, min(len(fg_msgs) - 1, int(ic['cut_after_index'])))
            fg_msgs = fg_msgs[:cut_idx + 1]

        if not fg_msgs:
            ir.clear_stage1_checkpoint(self, key)
            job['has_stage1_checkpoint'] = False
            job['resume_stage2'] = False
            if job.get('reservation'):
                sp.refund(self, state, job, 'interrupted', '句中打断生效，未产生可留存正文，预扣已全额返还。')
            else:
                job.update(status='interrupted', error='句中打断生效，预扣已返还。', lease=None)
                self._write(state)
            self._discard_pending_undo(key)
            self._clear_preview(key)
            self.hub.publish('task_state', {'request_id': key, 'status': job['status']})
            chained = ic.get('chained_request') if isinstance(ic, dict) else None
            if isinstance(chained, dict):
                try:
                    self._dispatch_chained_interrupt(dict(chained))
                except Exception as exc:
                    self.record_diagnostic(key, stage='chained_interrupt', status='failed', error=str(exc), job=job)
            return {'task': self._public(job)}

        # If this was a cluster beat, commit straight to cluster buffer with truncated messages
        if job.get('skip_stage2'):
            patched_body = dict(body)
            patched_body['foreground_messages'] = fg_msgs
            patched_body['foreground_text'] = scluster.rebuild_foreground_script(fg_msgs, body.get('decision'))
            patched_body['interrupted'] = True
            return self._commit_cluster_stage1_beat(key, patched_body, timing_update)

        # per_turn / non-cluster turn: refund original un-cut job & re-settle truncated Stage-2-only checkpoint
        orig_input = str(job.get('action') or '继续当前剧情')
        orig_sel = copy.deepcopy(job.get('selection'))
        orig_op = copy.deepcopy(job.get('operation'))
        orig_wager_verdict = copy.deepcopy(job.get('wager_verdict'))
        orig_wager_verdicts = copy.deepcopy(job.get('wager_verdicts'))
        orig_wager_stakes = copy.deepcopy(job.get('wager_stakes'))
        orig_int_ctx = copy.deepcopy(job.get('interrupt_context'))
        chained_req = copy.deepcopy(ic.get('chained_request')) if isinstance(ic, dict) and isinstance(ic.get('chained_request'), dict) else None

        ir.clear_stage1_checkpoint(self, key)
        job['has_stage1_checkpoint'] = False
        job['resume_stage2'] = False
        if job.get('reservation'):
            sp.refund(self, state, job, 'interrupted', '句中打断：已丢弃未读后文与未提交完整结算，正在重算已读段落。')
        else:
            job.update(status='interrupted', error='句中打断：已丢弃未读后文。', lease=None)
            self._write(state)
        self._discard_pending_undo(key)
        self._clear_preview(key)

        cur_epoch = self._save_epoch()
        cur_files = self.store._files()
        cur_rev = rr._revision(cur_files)
        trunc_req_id = 'cut-' + secrets.token_hex(8)
        fallback_dec = {
            'prompt': '你当场打断了对方，接下来怎么做？',
            'options': [
                {'id': 'A', 'text': '顺势稳住场面。'},
                {'id': 'B', 'text': '继续追问细节。'},
                {'id': 'C', 'text': '强势主导局势。'},
            ],
        }
        trunc_script = scluster.rebuild_foreground_script(fg_msgs, fallback_dec)
        ts_ms = int(time.time() * 1000)
        user_ts_ms = max(1, ts_ms - 10)
        outcome_cp = {
            'type': 'committed',
            'status': 'completed',
            'userMessageTimestamp': user_ts_ms,
            'assistant': {'messageTimestamp': ts_ms},
        }
        trunc_cp = {
            'foreground_text': trunc_script,
            'foreground_messages': fg_msgs,
            'generation_ms': int((timing_update or {}).get('generation_ms') or 0),
            'base_audit': {
                'api': 'agy_local_worker',
                'outcome': outcome_cp,
                'snapshot_message_timestamp': ts_ms,
                'tools': [],
                'read_passes': [{
                    'outcome': copy.deepcopy(outcome_cp),
                    'snapshot_message_timestamp': ts_ms,
                    'tool_start': 0,
                    'tool_count': 0,
                }],
            },
        }
        cp_job = {'request_id': trunc_req_id, 'save_epoch': cur_epoch, 'base_revision': cur_rev}
        cp_ctx = {
            'location': str(context.get('location') or ''),
            'cast': list(context.get('cast') or []),
            'command': orig_op,
            'secrets_unlocked': list(context.get('secrets_unlocked') or []),
            'intimate_active': bool(context.get('intimate_active')),
        }
        saved_cp = ir.save_stage1_checkpoint(self, trunc_req_id, cp_job, cp_ctx, trunc_cp)
        self.hub.publish('task_state', {'request_id': key, 'status': 'interrupted'})
        if not saved_cp:
            if chained_req:
                try:
                    self._dispatch_chained_interrupt(chained_req)
                except Exception as exc:
                    self.record_diagnostic(key, stage='chained_interrupt', status='failed', error=str(exc), job=job)
            return {'task': self._public(job), 'interrupted_cut': True}

        cur_seg = ir.segment(self.root, cur_files)
        seg_id = str(cur_seg['id']) if cur_seg else ''
        trunc_sel = orig_sel if isinstance(orig_sel, dict) else ({'segment_id': seg_id, 'option_id': 'CUSTOM'} if seg_id else {'segment_id': '', 'option_id': 'BEGIN'})
        trunc_body = {
            'request_id': trunc_req_id,
            'base_revision': cur_rev,
            'action': orig_input,
            'entry_mode': ir.MODE,
            'save_epoch': cur_epoch,
            'selection': trunc_sel,
        }
        if orig_op is not None:
            trunc_body['operation'] = orig_op
        res_trunc = sp.create(
            self,
            trunc_body,
            resume_stage2=True,
            bypass_cluster=True,
            cluster_seal_meta={
                'interrupted_by_player': True,
                'cluster_batch': {'interrupted_cut': len(fg_msgs)},
                **({'director_roll': copy.deepcopy(context['director_roll'])} if isinstance(context.get('director_roll'), dict) else {}),
                **({'delivered_echo_ids': list(context['delivered_echo_ids'])} if context.get('delivered_echo_ids') else {}),
                **({'wager_stakes': orig_wager_stakes} if isinstance(orig_wager_stakes, dict) and orig_wager_stakes else {}),
                **({'wager_verdict': orig_wager_verdict} if isinstance(orig_wager_verdict, dict) and orig_wager_verdict else {}),
                **({'wager_verdicts': orig_wager_verdicts} if isinstance(orig_wager_verdicts, list) and orig_wager_verdicts else {}),
            },
            interrupt_context=orig_int_ctx,
        )
        if chained_req:
            st2 = self._read()
            jb2 = st2['jobs'].get(trunc_req_id)
            if isinstance(jb2, dict):
                jb2['chained_interrupt_action'] = chained_req
                self._write(st2)
        trunc_task = (res_trunc or {}).get('task') or {}
        self.hub.publish('task_state', {'request_id': trunc_req_id, 'status': trunc_task.get('status')}, wake_worker=True)
        return {'task': self._public(job), 're_settling_task': trunc_task, 'interrupted_cut': True}

    def _commit_cluster_stage1_beat(self, key, body, timing_update):
        """Commit a Stage-1-only fast theater beat into durable pending-cluster.json (skipping Stage 2)."""
        fg_text = str(body.get('foreground_text') or '').strip()
        raw_msgs = body.get('foreground_messages')
        raw_dec = body.get('decision')
        voice_scripts = body.get('voice_scripts') if isinstance(body.get('voice_scripts'), dict) else None
        interrupted_flag = bool(body.get('interrupted'))
        chained_req = None
        with self.store._locked():
            state = self._read()
            job = self._leased(state, key, body.get('lease'))
            if job['status'] == 'committed':
                return {'task': self._public(job)}
            if job['status'] != 'generating' or job.get('entry_mode') != ir.MODE:
                raise rr.ConflictError('当前任务不支持场次缓冲直出')
            context = json.loads(self._blob(key, '.context.json').read_bytes())
            protag_style = ir.load_story_prefs(self.root)['protagonist_style']
            allow_player_dlg = (protag_style != 'silent')
            max_player_dlg = sc.max_player_dialogue_for_style(protag_style)
            try:
                audit = self._verify_audit(key, body.get('conversation_audit'))
            except rr.RoundError as exc:
                if job.get('reservation'):
                    sp.refund(self, state, job, 'failed', '读取校验未通过，预扣已返还：' + str(exc))
                else:
                    job.update(status='failed', error='读取校验未通过：' + str(exc), lease=None)
                    self._write(state)
                self._clear_preview(key)
                self.hub.publish('task_state', {'request_id': key, 'status': job['status']})
                return {'task': self._public(job)}

            ic = job.get('interrupt_cut') if isinstance(job.get('interrupt_cut'), dict) else None
            if ic:
                interrupted_flag = True
                chained_req = ic.get('chained_request')

            policy_cfg = ir.policy(self.root)
            loc_aliases = ir.location_aliases(self.root)
            cur_loc_ctx = str(context.get('location') or '')
            parsed = None
            if fg_text:
                parsed = sc.parse_stream_story(
                    fg_text,
                    allowed_speakers=list(context.get('cast') or []),
                    partial=False,
                    valid_destinations=policy_cfg['locations'],
                    location_aliases=loc_aliases,
                    current_location=cur_loc_ctx,
                    allow_missing_decision=True,
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                )
            messages = list(raw_msgs) if isinstance(raw_msgs, list) and raw_msgs else list((parsed or {}).get('messages') or [])
            if ic and isinstance(ic.get('cut_after_index'), int):
                cut_idx = max(0, min(len(messages) - 1, int(ic['cut_after_index'])))
                messages = messages[:cut_idx + 1]
                if isinstance(voice_scripts, dict) and isinstance(voice_scripts.get('scripts'), list):
                    voice_scripts = dict(
                        voice_scripts,
                        scripts=[
                            s for s in voice_scripts['scripts']
                            if isinstance(s, dict) and isinstance(s.get('idx'), int) and 0 <= s['idx'] < len(messages)
                        ],
                    )
            if voice_scripts and isinstance(voice_scripts.get('scripts'), list) and messages:
                if not any(isinstance(m, dict) and m.get('voice_director_polished') is True for m in messages):
                    try:
                        vd_apply_cl = vd.validate_and_apply_voice_scripts(
                            messages,
                            voice_scripts,
                            tier=str(voice_scripts.get('tier') or 'free'),
                            tts_model=str(voice_scripts.get('tts_model') or 's3-pro-free'),
                        )
                        if vd_apply_cl.get('accepted'):
                            messages = vd_apply_cl['patched_messages']
                    except Exception:
                        pass
            if not messages:
                if job.get('reservation'):
                    sp.refund(self, state, job, 'failed', '前台未产出有效演播内容，预扣已返还。')
                else:
                    job.update(status='failed', error='前台未产出有效演播内容', lease=None)
                    self._write(state)
                self._clear_preview(key)
                self.hub.publish('task_state', {'request_id': key, 'status': job['status']})
                return {'task': self._public(job)}

            parsed_dec = (parsed or {}).get('decision')
            decision = parsed_dec if isinstance(parsed_dec, dict) and parsed_dec.get('options') else raw_dec
            if not isinstance(decision, dict) or not decision.get('options'):
                decision = {
                    'prompt': '此刻你打算怎么应对？',
                    'options': [
                        {'id': 'A', 'text': '暂且稳住神色，顺着对方的话头往下接。'},
                        {'id': 'B', 'text': '不急着表态，借机细看对方的神态破绽。'},
                        {'id': 'C', 'text': '逼近半步，直接把试探挑明到台面上。'},
                    ],
                }

            files = self.store._files()
            mem_text_cl = (files.get(rr.FILES[0]) or b'').decode('utf-8')
            st_cl_guard = {}
            try:
                st_cl_guard, _, _ = save_store.load_bundle(self.root, files)
            except Exception:
                st_cl_guard = {}
            held_intel_cl = list(((st_cl_guard.get('intel') or {}).get('held')) or ())
            eff_secrets_cl = tuple(dict.fromkeys([
                *(context.get('secrets_unlocked') or ()),
                *((st_cl_guard.get('mechanics') or {}).get('secrets_unlocked') or ()),
            ]))
            try:
                guard_res = sc.guardrail_check(
                    self.root,
                    context.get('location', ''),
                    list(context.get('cast') or []),
                    messages,
                    mem_text_cl,
                    secrets_unlocked=eff_secrets_cl,
                    allow_player_dialogue=allow_player_dlg,
                    max_player_dialogue=max_player_dlg,
                    panels=st_cl_guard.get('panels'),
                    intimate_active=bool(context.get('intimate_active')),
                    decision=None if interrupted_flag else decision,
                    player_input=str(job.get('action') or ''),
                    held_intel=held_intel_cl,
                )
                hard_sigs_cl = [
                    s for s in ((guard_res or {}).get('review_signals') or ())
                    if isinstance(s, dict) and s.get('kind') in ('secret_leak', 'persona_ooc')
                ]
                if hard_sigs_cl:
                    first_sig = hard_sigs_cl[0]
                    raise rr.RoundError(str(first_sig.get('summary') or first_sig.get('title') or '暗线或人设称谓越界'))
            except rr.RoundError as exc:
                if job.get('reservation'):
                    sp.refund(self, state, job, 'failed', '前台红线守卫未通过，预扣已返还：' + str(exc))
                else:
                    job.update(status='failed', error=str(exc), lease=None)
                    self._write(state)
                self._clear_preview(key)
                self.hub.publish('task_state', {'request_id': key, 'status': job['status']})
                return {'task': self._public(job)}

            if timing_update:
                job['timing'].update(timing_update)
                job['committed_at'] = time.time()

            cur_epoch = self._save_epoch()
            cur_seg = ir.segment(self.root, files)
            last_seq = int((cur_seg or {}).get('sequence') or 0)
            cost_prev = job.get('cost_preview') or {}
            prov_cost = max(0, int(cost_prev.get('total') or 0))
            wager_vig = max(0, int(((job.get('wager_stakes') or {}).get('vigor_cost')) or 0))
            scene_vig = 0
            try:
                st_vig, _, _ = save_store.load_bundle(self.root, files)
                if bool((st_vig.get('intimate') or {}).get('scene_active')) or bool(context.get('intimate_active')):
                    res_cfg = sp.config(self.root).get('resource') or {}
                    vc_map = res_cfg.get('vigor_costs') if isinstance(res_cfg.get('vigor_costs'), dict) else {'A': 2, 'B': 4, 'C': 7}
                    cat_v = str((job.get('selection') or {}).get('option_id') or 'C').upper()
                    if cat_v not in ('A', 'B', 'C'):
                        cat_v = 'C'
                    eng_v = rr._engine(self.root, self.root)
                    in_room_v = set(context.get('cast') or ()) | {'徐志北'}
                    scene_vig = max(0, int(eng_v.vigor_loads(st_vig, vc_map, in_room_v).get(cat_v) or 0))
            except Exception:
                scene_vig = 0
            prov_vigor = wager_vig + scene_vig
            norm_fg = scluster.rebuild_foreground_script(messages, decision)

            pre_phone_rt = mi.load_phone_runtime(self.root, save_epoch=cur_epoch)
            consumed_phone_meta = {
                'bridge': list(pre_phone_rt.get('pending_bridge') or []),
                'sent_in_gap': int(pre_phone_rt.get('sent_in_gap') or 0),
                'gap_anchor_id': str(pre_phone_rt.get('gap_anchor_id') or ''),
                'meetup_gap_anchor_id': str(pre_phone_rt.get('meetup_gap_anchor_id') or ''),
            }
            new_cl, beat = scluster.append_beat(
                self.root,
                save_epoch=cur_epoch,
                base_revision=job.get('base_revision', ''),
                location=str(context.get('location') or ''),
                cast=list(context.get('cast') or []),
                last_committed_sequence=last_seq,
                request_id=key,
                player_input=str(job.get('action') or ''),
                selection=job.get('selection') or {},
                provisional_cost=prov_cost,
                provisional_vigor=prov_vigor,
                foreground_text=norm_fg,
                messages=messages,
                decision=decision,
                base_audit=body.get('conversation_audit'),
                voice_scripts=voice_scripts,
                interrupted=interrupted_flag,
                wager_verdict=job.get('wager_verdict'),
                wager_stakes=job.get('wager_stakes'),
                operation=job.get('operation'),
                director_roll=context.get('director_roll'),
                delivered_echo_ids=context.get('delivered_echo_ids'),
                consumed_phone_meta=consumed_phone_meta,
            )
            if interrupted_flag:
                new_cl, beat, _ = scluster.update_beat_playback(
                    self.root, cur_epoch, beat['id'], len(messages), True, allow_catchup=True,
                )
            sp.release_cluster_beat_reservation(self, state, job)
            self._discard_pending_undo(key)
            mi.clear_micro_state(self.root)
            mi.consume_phone_bridge(self.root, cur_epoch, new_anchor_id=beat['id'])
            try:
                st_b_ph, _, _ = save_store.load_bundle(self.root, files)
                b_rev_init = max(0, min(len(messages), int(beat.get('revealed') or 0)))
                if beat.get('completed'):
                    mi.sync_story_phone_events(self.root, cur_epoch, [{
                        'id': beat['id'],
                        'messages': messages,
                        'audit': {'director_roll': context.get('director_roll') or {}},
                    }], st_b_ph)
                elif b_rev_init > 0:
                    mi.sync_story_phone_events(self.root, cur_epoch, [{
                        'id': beat['id'],
                        'messages': messages[:b_rev_init],
                        'audit': {'director_roll': context.get('director_roll') or {}},
                        '_partial_sync': True,
                    }], st_b_ph)
            except Exception:
                pass
            st_sum_cl = None
            try:
                st_sum_cl, _, _ = save_store.load_bundle(self.root, files)
            except Exception:
                st_sum_cl = None
            summary = scluster.cluster_summary(new_cl, base_state=st_sum_cl)
            after_pg_cl = self._post_turn_privacy_guard(
                key, files, text=str(job.get('action') or ''), op=job.get('operation'),
            )
            pub = {
                'task': self._public(job),
                'cluster': summary,
                'beat': scluster.public_beat_segment(beat, is_current=True),
                **({'after_privacy_guard': after_pg_cl} if isinstance(after_pg_cl, dict) else {}),
            }
        self._clear_preview(key)
        if not interrupted_flag and messages:
            self._on_turn_committed_tts(key, str(beat['id']), list(messages))
        self.hub.publish('cluster_updated', {'cluster': summary, 'beat_id': beat['id'], 'request_id': key})
        self.hub.publish('committed', {'request_id': key, 'status': 'committed', 'cluster_buffered': True, 'beat_id': beat['id']})
        if isinstance(chained_req, dict):
            try:
                chained_req = dict(chained_req)
                chained_req['selection'] = {'segment_id': beat['id'], 'option_id': 'CUSTOM'}
                chained_act = str(chained_req.get('action') or '')
                st_cur_ch = None
                try:
                    st_cur_ch, _, _ = save_store.load_bundle(self.root, files)
                except Exception:
                    st_cur_ch = None
                need_seal = (
                    len(new_cl.get('beats') or []) >= int(new_cl.get('soft_limit') or scluster.DEFAULT_SOFT_LIMIT)
                    or scluster.is_hard_operation(chained_req.get('operation'))
                    or sp.detect_shop_custom_request(chained_act)
                    or (isinstance(st_cur_ch, dict) and sp._has_free_text_active_item_use(chained_act, st_cur_ch))
                )
                if need_seal:
                    self._start_cluster_seal(cur_epoch, reason='interrupt_seal', chained_interrupt_action=chained_req)
                else:
                    self._dispatch_chained_interrupt(chained_req)
            except Exception as exc:
                self.record_diagnostic(key, stage='chained_interrupt', status='failed', error=str(exc), job=job)
        return pub

    def _start_cluster_seal(self, cur_epoch, *, reason='manual', request_id='', chained_interrupt_action=None):
        """Internal helper to seal pending-cluster.json into Stage-2-only RoundStore 2PC WAL commit."""
        with self.store._locked():
            actual_epoch = self._save_epoch()
            if cur_epoch != actual_epoch:
                raise rr.ConflictError('存档已切换，无法落印旧场次')
            state = self._read()
            self._expire(state)
            active_jobs = [j for j in state['jobs'].values() if j['status'] in ACTIVE]
            if active_jobs:
                active_seal = next(
                    (j for j in active_jobs if j.get('cluster_seal') and j.get('save_epoch') == actual_epoch),
                    None,
                )
                if active_seal and not chained_interrupt_action:
                    return {
                        'status': 'sealing',
                        'request_id': active_seal['request_id'],
                        'beat_count': int(active_seal.get('cluster_beat_count') or 1),
                        'task': self._public(active_seal),
                        'reused': True,
                    }
                raise rr.ConflictError('已有行动正在处理中，请稍候落印')
            cl = scluster.load_cluster(self.root, save_epoch=actual_epoch)
            if not cl.get('beats'):
                return {'status': 'empty', 'cluster': scluster.cluster_summary(cl)}
            bundle = scluster.build_batch_stage2_bundle(cl)
            files = self.store._files()
            rev = rr._revision(files)
            cur_seg = ir.segment(self.root, files)
            seg_id = str(cur_seg['id']) if cur_seg else ''
            seal_req_id = str(request_id or '').strip() or ('seal-' + secrets.token_hex(8))
            last_b = cl['beats'][-1]
            last_b_msgs = last_b.get('messages') or []
            last_b_offset = max(0, len(bundle['merged_messages']) - len(last_b_msgs))
            last_b_rev = max(0, min(len(last_b_msgs), int(last_b.get('revealed') or 0)))
            last_beat_pb = {
                'offset': last_b_offset,
                'revealed': last_b_offset + last_b_rev,
                'completed': bool(last_b.get('completed')),
            }
            cp_job = {
                'request_id': seal_req_id,
                'save_epoch': actual_epoch,
                'base_revision': rev,
                'cluster_seal': True,
                'cluster_beat_count': bundle['beat_count'],
            }
            seal_bundle_st, _, _ = save_store.load_bundle(self.root, files)
            shadow_seal = scluster.compute_shadow_physiology(seal_bundle_st, cl)
            cp_ctx = {
                'location': cl.get('location') or '',
                'cast': cl.get('cast') or [],
                'cluster_seal': True,
                'cluster_beat_count': bundle['beat_count'],
                'secrets_unlocked': list((seal_bundle_st.get('mechanics') or {}).get('secrets_unlocked') or []),
                'intimate_active': bool(
                    (seal_bundle_st.get('intimate') or {}).get('scene_active')
                    or (shadow_seal and shadow_seal.get('scene_active'))
                ),
            }
            saved_cp = ir.save_stage1_checkpoint(self, seal_req_id, cp_job, cp_ctx, bundle['checkpoint'])
            if not saved_cp:
                raise rr.RoundError('场次落印断点校验未通过，无法发起结算')
            agg_lev = sum(int((ws or {}).get('biz_leverage_cost') or 0) for ws in bundle.get('wager_stakes_list') or [])
            agg_vig = sum(int((ws or {}).get('vigor_cost') or 0) for ws in bundle.get('wager_stakes_list') or [])
            agg_pts = sum(int((ws or {}).get('points_cost') or 0) for ws in bundle.get('wager_stakes_list') or [])
            agg_focus = any(bool((ws or {}).get('consume_focus_wager')) for ws in bundle.get('wager_stakes_list') or [])
            agg_trial_spec = any(bool((ws or {}).get('consume_trial_spec')) for ws in bundle.get('wager_stakes_list') or [])
            seal_stakes = {
                'biz_leverage_cost': agg_lev,
                'vigor_cost': agg_vig,
                'points_cost': agg_pts,
                'consume_focus_wager': agg_focus,
                'consume_trial_spec': agg_trial_spec,
            } if (agg_lev or agg_vig or agg_pts or agg_focus or agg_trial_spec) else None
            seal_meta = {
                'reason': reason,
                'cluster_seal': True,
                'cluster_beat_count': bundle['beat_count'],
                'shadow_intimate_active': bool(shadow_seal and shadow_seal.get('scene_active')),
                'provisional_stamina_used': bundle['total_provisional_cost'],
                'provisional_vigor_used': bundle['total_provisional_vigor'],
                'cluster_batch': bundle['checkpoint']['cluster_batch'],
                'cluster_seal_playback': last_beat_pb,
                'director_rolls': copy.deepcopy(bundle.get('director_rolls') or []),
                'delivered_echo_ids': list(bundle.get('delivered_echo_ids') or []),
                'wager_stakes': seal_stakes,
                **({'wager_verdicts': copy.deepcopy(bundle['wager_verdicts'])} if bundle.get('wager_verdicts') else {}),
            }
            req_body = {
                'request_id': seal_req_id,
                'base_revision': rev,
                'action': bundle['combined_input'],
                'entry_mode': ir.MODE,
                'save_epoch': actual_epoch,
                'selection': {'segment_id': seg_id, 'option_id': 'CUSTOM'},
            }
        try:
            res = sp.create(
                self,
                req_body,
                resume_stage2=True,
                bypass_cluster=True,
                cluster_seal_meta=seal_meta,
            )
        except rr.ConflictError:
            if not chained_interrupt_action:
                with self.store._locked():
                    st_race = self._read()
                    self._expire(st_race)
                    race_seal = next(
                        (j for j in st_race['jobs'].values()
                         if j['status'] in ACTIVE and j.get('cluster_seal') and j.get('save_epoch') == actual_epoch),
                        None,
                    )
                    if race_seal:
                        return {
                            'status': 'sealing',
                            'request_id': race_seal['request_id'],
                            'beat_count': int(race_seal.get('cluster_beat_count') or 1),
                            'task': self._public(race_seal),
                            'reused': True,
                        }
            raise
        if isinstance(chained_interrupt_action, dict):
            with self.store._locked():
                st_c = self._read()
                jb_c = st_c['jobs'].get(seal_req_id)
                if isinstance(jb_c, dict):
                    jb_c['chained_interrupt_action'] = copy.deepcopy(chained_interrupt_action)
                    self._write(st_c)
        task = (res or {}).get('task') or {}
        self.hub.publish('task_state', {'request_id': seal_req_id, 'status': task.get('status'), 'cluster_seal': True}, wake_worker=True)
        return {'status': 'sealing', 'request_id': seal_req_id, 'beat_count': bundle['beat_count'], 'task': task}

    def seal_cluster(self, body):
        """Seal all 1..N unsealed cluster beats into one atomic Stage 2 + RoundStore 2PC WAL commit."""
        self.start()
        body = body if isinstance(body, dict) else {}
        rr._keys(body, {'save_epoch', 'reason', 'request_id'}, '场次落印结算', {'save_epoch'})
        reason = str(body.get('reason') or 'manual').strip()
        req_id = str(body.get('request_id') or '').strip()
        return self._start_cluster_seal(body['save_epoch'], reason=reason, request_id=req_id)

    def _dispatch_chained_interrupt(self, chained):
        """Queue the player's follow-up interrupt action immediately after truncation completes."""
        with self.store._locked():
            files = self.store._files()
            cur_epoch = self._save_epoch()
            rev = rr._revision(files)
            cl = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            c_last = scluster.latest_beat(cl)
            if c_last:
                seg_id = c_last['id']
            else:
                seg = ir.segment(self.root, files)
                seg_id = str(seg['id']) if seg else ''
                if seg:
                    tot_seg = len(seg.get('messages') or [])
                    ir.update_playback(self.store, seg, tot_seg, False, allow_catchup=True)
                    ir.update_playback(self.store, seg, tot_seg, True)
            req = {
                'request_id': str(chained.get('request_id') or ('int-' + secrets.token_hex(8))),
                'base_revision': rev,
                'action': str(chained.get('action') or '').strip(),
                'entry_mode': ir.MODE,
                'save_epoch': cur_epoch,
                'selection': {'segment_id': seg_id, 'option_id': 'CUSTOM'},
            }
            if chained.get('operation'):
                req['operation'] = chained['operation']
        res = sp.create(self, req, interrupt_context=chained.get('interrupt_context'))
        task = (res or {}).get('task') or {}
        self.hub.publish('task_state', {'request_id': req['request_id'], 'status': task.get('status')}, wake_worker=(task.get('status') == 'queued'))
        return res

    def interrupt_turn(self, body):
        """M2: Mid-scene seamless interrupt across preview (streaming), cluster_beat, or committed segments."""
        self.start()
        rr._keys(
            body,
            {'request_id', 'save_epoch', 'base_revision', 'target_kind', 'target_id', 'cut_after_index', 'action', 'operation'},
            '句中打断',
            {'request_id', 'save_epoch', 'target_kind', 'target_id', 'cut_after_index', 'action'},
        )
        t_kind = str(body.get('target_kind') or '').strip()
        if t_kind not in ('preview', 'cluster_beat', 'committed'):
            raise rr.RoundError('打断目标类型无效')
        cut_idx = body.get('cut_after_index')
        if type(cut_idx) is not int or cut_idx < 0:
            raise rr.RoundError('打断句序号无效')
        action_text = str(body.get('action') or '').strip()
        rr._text(action_text, 'action', 2000)
        follow_req_id = str(body['request_id']).strip()

        # Path A1: Preview still generating/streaming -> tell worker to abort Stage 1 & cut at cut_idx
        if t_kind == 'preview':
            with self.store._locked():
                cur_epoch = self._save_epoch()
                if body['save_epoch'] != cur_epoch:
                    raise rr.ConflictError('存档已切换，无法打断旧推演')
                files = self.store._files()
                cur_rev = rr._revision(files)
                state = self._read()
                job = state['jobs'].get(str(body['target_id']))
                if not job or job.get('status') != 'generating':
                    raise rr.ConflictError('当前流式推演已结束，请刷新后重试')
                if body.get('base_revision') is not None and body.get('base_revision') not in (cur_rev, job.get('base_revision'), job.get('working_revision')):
                    raise rr.ConflictError('存档状态已更新，请刷新后重试')
                if job.get('interrupt_cut'):
                    raise rr.ConflictError('当前推演已登记句中打断，请等待截断完成')
                with self._stream_lock:
                    pv = self._stream_preview.get(job['request_id'])
                    pv_msgs = list((pv or {}).get('messages') or [])
                if cut_idx >= len(pv_msgs):
                    raise rr.RoundError('打断位置超出已显示句数')
                last_msg = pv_msgs[cut_idx]
                int_ctx = {
                    'cut_at_index': cut_idx,
                    'cut_speaker': str(last_msg.get('speaker') or '旁白'),
                    'cut_line': str(last_msg.get('text') or '')[:160],
                    'reason': '玩家在话音未落时当场打断，未读后文已完全作废',
                }
                job['interrupt_cut'] = {
                    'cut_after_index': cut_idx,
                    'chained_request': {
                        'request_id': follow_req_id,
                        'action': action_text,
                        'operation': body.get('operation'),
                        'interrupt_context': int_ctx,
                    },
                }
                self._write(state)
            self.hub.publish('task_interrupt', {'request_id': body['target_id'], 'cut_after_index': cut_idx}, wake_worker=True)
            return {'status': 'interrupting', 'mode': 'live_cut', 'kept_count': cut_idx + 1}

        # Path A2: Unsealed cluster beat -> validate follow-up BEFORE mutating pending-cluster.json!
        if t_kind == 'cluster_beat':
            follow_op = body.get('operation')
            raw_cl_backup = None
            need_auto_seal = False
            with self.store._locked():
                cur_epoch = self._save_epoch()
                if body['save_epoch'] != cur_epoch:
                    raise rr.ConflictError('存档已切换，无法打断旧拍')
                files = self.store._files()
                rev = rr._revision(files)
                if not body.get('base_revision') or body.get('base_revision') != rev:
                    raise rr.ConflictError('存档状态已更新，请刷新后重试')
                state = self._read()
                self._expire(state)
                if any(j['status'] in ACTIVE for j in state['jobs'].values()):
                    raise rr.ConflictError('已有行动正在处理中')
                cl_now = scluster.load_cluster(self.root, save_epoch=cur_epoch)
                target_beat = scluster.latest_beat(cl_now)
                if not target_beat or str(target_beat.get('id')) != str(body['target_id']):
                    raise rr.ConflictError('未找到可截断的缓冲段落')
                orig_msgs_cl = target_beat.get('messages') or []
                if not (0 <= cut_idx < len(orig_msgs_cl)):
                    raise rr.ConflictError('打断位置越界')
                if follow_op is not None:
                    ir.operation(self.root, files, follow_op, action_text, True)
                follow_sel_chk = {'segment_id': target_beat['id'], 'option_id': 'CUSTOM'}
                cost_chk = sp.quote(
                    self.root, files, follow_sel_chk, action_text, follow_op,
                    provisional_vigor_used=int(cl_now.get('provisional_vigor_used') or 0),
                )
                story_prefs_cl = ir.load_story_prefs(self.root)
                is_hard_follow = scluster.is_hard_operation(follow_op)
                at_soft_limit = len(cl_now.get('beats') or []) >= int(cl_now.get('soft_limit') or scluster.DEFAULT_SOFT_LIMIT)
                if is_hard_follow or at_soft_limit or story_prefs_cl.get('settlement_cadence', 'cluster') != 'cluster':
                    need_auto_seal = True
                else:
                    cur_st_cl, _, _ = save_store.load_bundle(self.root, files)
                    cur_loc_cl = str(((cur_st_cl.get('presence') or {}).get('徐志北') or {}).get('location') or '')
                    chk_cl = scluster.can_append_beat(
                        cl_now,
                        real_stamina=sp.stamina(self.root, files),
                        next_cost=int(cost_chk.get('total') or 0),
                        has_hard_op=False,
                        location=cur_loc_cl,
                    )
                    if not chk_cl['allow']:
                        if chk_cl['reason'] == 'insufficient_stamina':
                            raise rr.RoundError(chk_cl['detail'])
                        raise rr.ConflictError(chk_cl['detail'])
                raw_cl_backup = copy.deepcopy(cl_now)
                try:
                    new_cl, cut_beat = scluster.truncate_beat_messages(self.root, cur_epoch, str(body['target_id']), cut_idx)
                except ValueError as exc:
                    raise rr.ConflictError(str(exc)) from exc
                state['primary_session_nonce'] = secrets.token_hex(6)
                self._write(state)
                last_msg = (cut_beat.get('messages') or [{}])[-1]
                int_ctx = {
                    'cut_at_index': cut_idx,
                    'cut_speaker': str(last_msg.get('speaker') or '旁白'),
                    'cut_line': str(last_msg.get('text') or '')[:160],
                    'reason': '玩家在话音未落时当场打断，未读后文已完全作废',
                }
                st_int_cl = None
                try:
                    st_int_cl, _, _ = save_store.load_bundle(self.root, self.store._files())
                except Exception:
                    st_int_cl = None
                summary = scluster.cluster_summary(new_cl, base_state=st_int_cl)
                follow_body = {
                    'request_id': follow_req_id,
                    'base_revision': rev,
                    'action': action_text,
                    'entry_mode': ir.MODE,
                    'save_epoch': cur_epoch,
                    'selection': {'segment_id': cut_beat['id'], 'option_id': 'CUSTOM'},
                }
                if follow_op is not None:
                    follow_body['operation'] = follow_op
                seal_res = None
                res = None
                try:
                    if need_auto_seal:
                        chained_payload = {
                            'request_id': follow_req_id,
                            'action': action_text,
                            'operation': follow_op,
                            'interrupt_context': int_ctx,
                        }
                        seal_res = self._start_cluster_seal(cur_epoch, reason='interrupt_seal', chained_interrupt_action=chained_payload)
                    else:
                        res = sp.create(self, follow_body, interrupt_context=int_ctx)
                except Exception:
                    if raw_cl_backup is not None and self._save_epoch() == cur_epoch:
                        scluster.save_cluster(self.root, raw_cl_backup)
                    raise
            if need_auto_seal:
                self.hub.publish('cluster_updated', {'cluster': summary, 'beat_id': cut_beat['id'], 'reason': 'interrupt_cut'})
                return {
                    'status': 'interrupted',
                    'mode': 'cluster_cut_seal',
                    'kept_count': cut_idx + 1,
                    'task': (seal_res or {}).get('task'),
                    'cluster': summary,
                }
            self.hub.publish('cluster_updated', {'cluster': summary, 'beat_id': cut_beat['id'], 'reason': 'interrupt_cut'})
            task = (res or {}).get('task') or {}
            self.hub.publish('task_state', {'request_id': follow_req_id, 'status': task.get('status')}, wake_worker=(task.get('status') == 'queued'))
            return {'status': 'interrupted', 'mode': 'cluster_cut', 'kept_count': cut_idx + 1, 'task': task, 'cluster': summary}

        # Path B: Already committed segment (not yet completed) -> validate BEFORE rollback + Stage-2-Only truncated commit + chain
        experimental = getattr(self, 'experimental', None)
        from contextlib import nullcontext
        exp_ctx = experimental.lock if experimental is not None else nullcontext()
        with exp_ctx:
            with self.store._locked():
                cur_epoch = self._save_epoch()
                if body['save_epoch'] != cur_epoch:
                    raise rr.ConflictError('存档已切换，请刷新后重试')
                files = self.store._files()
                cur_rev = rr._revision(files)
                if not body.get('base_revision') or body.get('base_revision') != cur_rev:
                    raise rr.ConflictError('存档状态已更新，请刷新后重试')
                state = self._read()
                self._expire(state)
                self._assert_idle_for_save_mutation(state, experimental, '句中打断回滚')
                cur_seg = ir.segment(self.root, files)
                if not cur_seg or str(cur_seg.get('id')) != str(body['target_id']):
                    raise rr.ConflictError('目标段落已变更，无法打断')
                prog = ir.playback(self.root, cur_seg)
                if prog['completed']:
                    raise rr.ConflictError('本段已演播完毕，请直接落子回应')
                orig_msgs = list(cur_seg.get('messages') or [])
                if cut_idx >= len(orig_msgs) - 1:
                    raise rr.RoundError('已读到末句，无需截断')
                cleaner = self._load_cleaner_module()
                undo_snaps = cleaner.list_undo_snapshots(self.root)
                if not undo_snaps or str((cur_seg.get('selection') or {}).get('option_id') or '').upper() == 'BEGIN':
                    raise rr.ConflictError('当前段落无前序撤回快照（开局序章无法句中回滚打断）')
                if undo_snaps[0].get('key_hash') and undo_snaps[0].get('key_hash') != self._undo_key_hash(cur_seg.get('id') or ''):
                    raise rr.ConflictError('撤回快照与当前段落归属不匹配，已中止句中回滚以防错退多幕')
                if body.get('operation') is not None:
                    ir.operation(self.root, files, body.get('operation'), action_text, True)
                kept_msgs = orig_msgs[:cut_idx + 1]
                last_msg = kept_msgs[-1]
                orig_input = str(cur_seg.get('input') or '继续当前剧情')
                orig_op = copy.deepcopy(cur_seg.get('operation'))
                orig_sel_raw = copy.deepcopy(cur_seg.get('selection')) if isinstance(cur_seg.get('selection'), dict) else {}
                orig_opt_id = str(orig_sel_raw.get('option_id') or 'CUSTOM')
                orig_dec = cur_seg.get('decision') or {
                    'prompt': '你当场打断了对方，接下来怎么做？',
                    'options': [
                        {'id': 'A', 'text': '顺势稳住场面。'},
                        {'id': 'B', 'text': '继续追问细节。'},
                        {'id': 'C', 'text': '强势主导局势。'},
                    ],
                }
                orig_audit = cur_seg.get('audit') if isinstance(cur_seg.get('audit'), dict) else {}
                orig_cluster_seal = bool(orig_audit.get('cluster_seal') or isinstance(orig_audit.get('cluster_batch'), dict))
                orig_beat_cnt = max(1, int(orig_audit.get('cluster_beat_count') or ((orig_audit.get('cluster_batch') or {}).get('beat_count')) or 1)) if orig_cluster_seal else 1
                orig_job_b = state['jobs'].get(str(cur_seg.get('id') or '')) if isinstance(state.get('jobs'), dict) else None
                orig_cost = cur_seg.get('cost') if isinstance(cur_seg.get('cost'), dict) else {}
                orig_cb = orig_audit.get('cluster_batch') if isinstance(orig_audit.get('cluster_batch'), dict) else {}
                orig_prov_stamina = int(orig_cost.get('provisional_stamina_used') or orig_cb.get('total_provisional_cost') or orig_cost.get('total') or 0)
                orig_prov_vigor = int(orig_cost.get('provisional_vigor_used') or orig_cb.get('total_provisional_vigor') or 0)
                orig_wager_stakes = copy.deepcopy(
                    (orig_job_b.get('wager_stakes') if isinstance(orig_job_b, dict) else None)
                    or orig_audit.get('wager_stakes')
                    or cur_seg.get('wager_stakes')
                )
                orig_wager_verdict = copy.deepcopy(
                    (orig_job_b.get('wager_verdict') if isinstance(orig_job_b, dict) else None)
                    or orig_audit.get('wager_verdict')
                    or cur_seg.get('wager_verdict')
                )
                orig_wager_verdicts = copy.deepcopy(
                    (orig_job_b.get('wager_verdicts') if isinstance(orig_job_b, dict) else None)
                    or orig_audit.get('wager_verdicts')
                    or cur_seg.get('wager_verdicts')
                )
                keep_bridge = {
                    k: state[k]
                    for k in ('bridge_monitor', 'bridge_seen', 'bridge_model', 'bridge_control', 'bridge_runners')
                    if k in state
                }
                try:
                    undo_res = cleaner.restore_latest_undo(self.root)
                except (ValueError, RuntimeError) as exc:
                    raise rr.ConflictError('无法回滚已落盘原幕进行零污染截断：' + str(exc)) from exc
                if keep_bridge:
                    fresh_state = self._read()
                    fresh_state.update(keep_bridge)
                    self._write(fresh_state)
                self._clear_preview()
                self._clear_tts_prewarm_state()
                ir.clear_persona_correction(self.root)
                sp.clear_shop_undo_record(self)
                scluster.clear_cluster(self.root)
                new_epoch = self._save_epoch()
                new_files = self.store._files()
                new_rev = rr._revision(new_files)
                prev_seg = ir.segment(self.root, new_files)
                prev_seg_id = str(prev_seg['id']) if prev_seg else ''
                trunc_req_id = 'cut-' + secrets.token_hex(8)
                trunc_script = scluster.rebuild_foreground_script(kept_msgs, orig_dec)
                ts_ms = int(time.time() * 1000)
                user_ts_ms = max(1, ts_ms - 10)
                outcome_cp = {
                    'type': 'committed',
                    'status': 'completed',
                    'userMessageTimestamp': user_ts_ms,
                    'assistant': {'messageTimestamp': ts_ms},
                }
                trunc_cp = {
                    'foreground_text': trunc_script,
                    'foreground_messages': kept_msgs,
                    'generation_ms': 0,
                    'base_audit': {
                        'api': 'agy_local_worker',
                        'outcome': outcome_cp,
                        'snapshot_message_timestamp': ts_ms,
                        'tools': [],
                        'read_passes': [{
                            'outcome': copy.deepcopy(outcome_cp),
                            'snapshot_message_timestamp': ts_ms,
                            'tool_start': 0,
                            'tool_count': 0,
                        }],
                    },
                }
                _trunc_bmc = []
                if isinstance(orig_cb.get('beat_msg_counts'), list):
                    _rem_bmc = cut_idx + 1
                    for _bc_n in orig_cb['beat_msg_counts']:
                        if not isinstance(_bc_n, int) or _bc_n <= 0 or _rem_bmc <= 0:
                            break
                        _take_n = min(_bc_n, _rem_bmc)
                        _trunc_bmc.append(_take_n)
                        _rem_bmc -= _take_n
                if orig_cluster_seal:
                    trunc_cp['cluster_batch'] = {
                        'beat_count': orig_beat_cnt,
                        'interrupted_cut': cut_idx + 1,
                        **({'beat_msg_counts': _trunc_bmc} if _trunc_bmc else {}),
                    }
                cp_job = {
                    'request_id': trunc_req_id,
                    'save_epoch': new_epoch,
                    'base_revision': new_rev,
                    **({'cluster_seal': True, 'cluster_beat_count': orig_beat_cnt} if orig_cluster_seal else {}),
                }
                cp_ctx = {
                    'location': '',
                    'cast': [],
                    'command': orig_op,
                    **({'cluster_seal': True, 'cluster_beat_count': orig_beat_cnt} if orig_cluster_seal else {}),
                }
                saved_cp = ir.save_stage1_checkpoint(self, trunc_req_id, cp_job, cp_ctx, trunc_cp)
                if not saved_cp:
                    raise rr.RoundError('回滚截断断点保存失败，请重试')
                int_ctx = {
                    'cut_at_index': cut_idx,
                    'cut_speaker': str(last_msg.get('speaker') or '旁白'),
                    'cut_line': str(last_msg.get('text') or '')[:160],
                    'reason': '玩家在话音未落时当场打断，未读后文已彻底回滚作废',
                }
                if prev_seg_id:
                    rebuilt_sel = {**orig_sel_raw, 'segment_id': prev_seg_id, 'option_id': orig_opt_id}
                else:
                    rebuilt_sel = {'segment_id': '', 'option_id': 'BEGIN'}
                trunc_body = {
                    'request_id': trunc_req_id,
                    'base_revision': new_rev,
                    'action': orig_input,
                    'entry_mode': ir.MODE,
                    'save_epoch': new_epoch,
                    'selection': rebuilt_sel,
                }
                if orig_op is not None:
                    trunc_body['operation'] = orig_op
                trunc_seal_meta = {
                    'interrupted_by_player': True,
                    'cluster_batch': {
                        'interrupted_cut': cut_idx + 1,
                        **({'beat_count': orig_beat_cnt} if orig_cluster_seal else {}),
                        **({'beat_msg_counts': _trunc_bmc} if _trunc_bmc else {}),
                    },
                    **({
                        'cluster_seal': True,
                        'cluster_beat_count': orig_beat_cnt,
                        'provisional_stamina_used': orig_prov_stamina,
                        'provisional_vigor_used': orig_prov_vigor,
                    } if orig_cluster_seal else {}),
                    **({'director_roll': copy.deepcopy(orig_audit['director_roll'])} if isinstance(orig_audit.get('director_roll'), dict) else {}),
                    **({'director_rolls': copy.deepcopy(orig_audit['cluster_director_rolls'])} if isinstance(orig_audit.get('cluster_director_rolls'), list) else {}),
                    **({'delivered_echo_ids': list(orig_audit['delivered_echo_ids'])} if orig_audit.get('delivered_echo_ids') else {}),
                    **({'wager_stakes': orig_wager_stakes} if isinstance(orig_wager_stakes, dict) and orig_wager_stakes else {}),
                    **({'wager_verdict': orig_wager_verdict} if isinstance(orig_wager_verdict, dict) and orig_wager_verdict else {}),
                    **({'wager_verdicts': orig_wager_verdicts} if isinstance(orig_wager_verdicts, list) and orig_wager_verdicts else {}),
                }
                res = sp.create(
                    self,
                    trunc_body,
                    resume_stage2=True,
                    bypass_cluster=True,
                    cluster_seal_meta=trunc_seal_meta,
                )
                st2 = self._read()
                jb2 = st2['jobs'].get(trunc_req_id)
                if isinstance(jb2, dict):
                    jb2['chained_interrupt_action'] = {
                        'request_id': follow_req_id,
                        'action': action_text,
                        'operation': body.get('operation'),
                        'interrupt_context': int_ctx,
                    }
                    self._write(st2)
        self.hub.publish('save_reset', {'save_epoch': new_epoch, 'reason': 'interrupt_rollback'})
        self.hub.publish('task_state', {'request_id': trunc_req_id, 'status': (res.get('task') or {}).get('status')}, wake_worker=True)
        return {'status': 're_settling_cut', 'mode': 'committed_rollback_cut', 'save_epoch': new_epoch, 'kept_count': cut_idx + 1, 'task': res.get('task')}

    def micro_beat(self, body):
        """M3: System 1 zero-stamina 1-2s fast micro-probe (max 3 per turn gap, strictly read-only)."""
        self.start()
        rr._keys(body, {'save_epoch', 'text'}, '轻探快聊', {'save_epoch', 'text'})
        text = str(body.get('text') or '').strip()
        rr._text(text, 'text', 240)
        esc = mi.detect_escalation_intent(text)
        if esc.get('escalate'):
            return {'escalate': True, 'consumed': False, 'reason': esc['reason'], 'matched': esc.get('matched', '')}
        slot_reserved = False
        cur_epoch = ''
        anchor_id = ''
        loc = ''
        with self.store._locked():
            cur_epoch = self._save_epoch()
            if body['save_epoch'] != cur_epoch:
                raise rr.ConflictError('存档已切换，请刷新页面')
            state_jobs = self._read()
            self._expire(state_jobs)
            if any(j['status'] in ACTIVE for j in state_jobs['jobs'].values()):
                raise rr.ConflictError('当前有主线行动处理中，请稍候轻探')
            files = self.store._files()
            bundle_state, bundle_mem_mb, _ = save_store.load_bundle(self.root, files)
            cl = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            c_last = scluster.latest_beat(cl)
            cur_seg = ir.segment(self.root, files)
            anchor_id = str((c_last['id'] if c_last else (cur_seg['id'] if cur_seg else '')) or '')
            pres = bundle_state.get('presence') or {}
            loc = str((pres.get('徐志北') or {}).get('location') or '')
            cast_all = [h for h in save_store.HEROINES if str((pres.get(h) or {}).get('location') or '') == loc]
            if str((bundle_state.get('vigilance') or {}).get('位置') or '') == loc:
                cast_all.append('徐承邺')
            cast = save_store.room_actors(bundle_state.get('intimate') or {}, cast_all)
            try:
                micro_st = mi.reserve_micro_beat_slot(
                    self.root, cur_epoch, anchor_id=anchor_id, location=loc,
                )
                slot_reserved = True
            except ValueError as exc:
                return {
                    'escalate': True,
                    'consumed': False,
                    'reason': str(exc),
                }
            recent_src = (c_last or cur_seg or {}).get('messages') or []
            if c_last:
                revealed_n = len(recent_src) if c_last.get('completed') else max(0, int(c_last.get('revealed') or 0))
            elif cur_seg:
                prog_mb = ir.playback(self.root, cur_seg)
                revealed_n = len(recent_src) if prog_mb.get('completed') else max(0, int(prog_mb.get('revealed') or 0))
            else:
                revealed_n = 0
            visible_src = recent_src[:revealed_n]
            recent_lines = [
                f"{m.get('speaker') or '旁白'}：{ir.sc.strip_dialogue_subtext(str(m.get('text') or '')).strip()}"
                for m in visible_src[-3:]
                if isinstance(m, dict) and m.get('kind') != 'thought'
            ]
            intimate_active = bool((bundle_state.get('intimate') or {}).get('scene_active'))
            panels_mb = bundle_state.get('panels') if isinstance(bundle_state.get('panels'), dict) else {}
            stage_labels = {'stage1': '高墙（严守礼法边界）', 'stage2': '撕扯（理智与悸动拉锯）', 'stage3': '深渊共犯（人前克制、私下深陷）'}
            pflags_mb = ir.sc.compute_zone1_persona_flags(bundle_state)
            cstage_mb = pflags_mb.get('char_stage') or {}
            defense_hints = {}
            stage_hints = {}
            wardrobe_hints = {}
            attire_mb = ((bundle_state.get('intimate') or {}).get('attire') or {})
            import injection_core as ic
            for cname in cast:
                if cname in save_store.HEROINES:
                    def_st = ic.evaluate_heroine_defense_state(bundle_state, cname)
                    defense_hints[cname] = def_st['micro_hint']
                    stage_hints[cname] = stage_labels.get(cstage_mb.get(cname, 'stage1'), '高墙')
                    att_c = attire_mb.get(cname) if isinstance(attire_mb.get(cname), dict) else {}
                    st_tag = str(att_c.get('state') or 'neat')
                    eq_items = ic.get_heroine_equipped_wardrobe_items(bundle_state, cname)
                    if st_tag == 'nude':
                        kept = [str(x.get('name') or '')[:14] for x in eq_items if x.get('slot') not in ('outer', 'bra', 'panties') and x.get('slot_state') == 'intact']
                        wardrobe_hints[cname] = '赤裸' + (f"（仅留{'/'.join(kept[:2])}）" if kept else '')
                    else:
                        eq_names = [str(x.get('name') or '')[:14] for x in eq_items if x.get('slot_state') in ('intact', 'displaced')][:3]
                        outfit_txt = '、'.join(eq_names) if eq_names else str(att_c.get('outfit') or '日常常服')[:24]
                        st_cn = {'neat': '整洁', 'disheveled': '微乱', 'half_undressed': '半褪'}.get(st_tag, st_tag)
                        wardrobe_hints[cname] = f'{outfit_txt}（{st_cn}）'
                elif cname == '徐承邺':
                    defense_hints[cname] = '防线完好（豪门长兄审视分寸）'
            secrets_unlocked = tuple((bundle_state.get('mechanics') or {}).get('secrets_unlocked') or ())
            hidden_hints_mb = mi.build_hidden_state_hints(bundle_state, cast)
            sys_prompt, user_content = mi.build_micro_beat_prompt(
                self.root, bundle_state,
                location=loc, cast=cast, recent_lines=recent_lines,
                player_text=text, prior_micro_items=micro_st.get('items') or [],
                defense_hints=defense_hints,
                intimate_active=intimate_active,
                secrets_unlocked=secrets_unlocked,
                wardrobe_hints=wardrobe_hints,
                stage_hints=stage_hints,
                hidden_hints=hidden_hints_mb or None,
                mem_store=bundle_mem_mb,
            )
        try:
            fast_ch = self._fast_lane_channel()
            if self._agy_config_path().is_file() and not fast_ch.get('ready'):
                return {
                    'escalate': True,
                    'consumed': False,
                    'fast_lane_available': False,
                    'reason': '快探与手机尚未配置模型通道（支持反重力或外部 API），请在「设置 → 模型与连接」中配置；本次已自动切回正式主模型推进。',
                }
            aux_res = self._dispatch_aux_to_worker(
                'micro_beat',
                'secondary',
                sys_prompt,
                user_content,
                timeout=42.0 if fast_ch.get('kind') == 'antigravity' else 20.0,
                op_label='快拍轻探',
                no_loss_note='（未消耗体力）',
            )
            if not aux_res.get('claimed'):
                raise rr.ConflictError('快探通道 Worker 离线，请直接通过正式行动推进')
            if aux_res.get('error'):
                if 'fast_api_unconfigured' in str(aux_res['error']):
                    return {'escalate': True, 'consumed': False, 'fast_lane_available': False, 'reason': '快探与手机尚未配置模型通道，请在「设置 → 模型与连接」配置反重力或外部 API；已自动切回正式主模型推进。'}
                raise rr.RoundError(str(aux_res['error']))
            try:
                parsed = mi.parse_and_guard_micro_reply(
                    self.root, loc, cast, aux_res.get('text') or '', secrets_unlocked=secrets_unlocked,
                )
            except ValueError as exc:
                raise rr.RoundError('快拍轻探未通过校验：' + str(exc)) from exc
            with self.store._locked():
                if self._save_epoch() != cur_epoch:
                    raise rr.ConflictError('轻探期间存档已切换')
                cur_files_wb = self.store._files()
                cur_st_wb, _, _ = save_store.load_bundle(self.root, cur_files_wb)
                cur_cl_wb = scluster.load_cluster(self.root, save_epoch=cur_epoch)
                cur_c_last_wb = scluster.latest_beat(cur_cl_wb)
                cur_seg_wb = ir.segment(self.root, cur_files_wb)
                cur_anchor_wb = str((cur_c_last_wb['id'] if cur_c_last_wb else (cur_seg_wb['id'] if cur_seg_wb else '')) or '')
                cur_loc_wb = str(((cur_st_wb.get('presence') or {}).get('徐志北') or {}).get('location') or '')
                if (anchor_id and cur_anchor_wb and cur_anchor_wb != anchor_id) or (loc and cur_loc_wb and cur_loc_wb != loc):
                    raise rr.ConflictError('轻探期间主线已推进或场景已变化，请刷新后再试')
                micro_st = mi.load_micro_state(self.root, save_epoch=cur_epoch, anchor_id=anchor_id or None, location=loc or None)
                micro_st['save_epoch'] = cur_epoch
                micro_st['anchor_id'] = anchor_id
                micro_st['location'] = loc
                micro_st['pending_beats'] = max(0, int(micro_st.get('pending_beats') or 0) - 1)
                entry = {
                    'id': 'mb-' + secrets.token_hex(4),
                    'input': text,
                    'messages': parsed['messages'],
                    'hint_escalate': parsed['hint_escalate'],
                    'duration_ms': int(aux_res.get('duration_ms') or 0),
                    'ts': time.time(),
                }
                micro_st['items'].append(entry)
                micro_st = mi.save_micro_state(self.root, micro_st)
                slot_reserved = False
            return {
                'ok': True,
                'escalate': bool(parsed['hint_escalate']),
                'consumed': True,
                'entry': entry,
                'count': len(micro_st['items']),
                'limit': mi.MAX_MICRO_BEATS_PER_GAP,
                'items': micro_st['items'],
            }
        finally:
            if slot_reserved and cur_epoch:
                try:
                    with self.store._locked():
                        if self._save_epoch() == cur_epoch:
                            mi.release_micro_beat_slot(self.root, cur_epoch, anchor_id=anchor_id, location=loc)
                except Exception:
                    pass

    def phone_view(self):
        """M3: Read-only 3-in-1 Diegetic Phone view (Threads + Dark Mirror Cameras + Schedule Radar)."""
        self.start()
        with self.store._locked():
            files = self.store._files()
            cur_epoch = self._save_epoch()
            bundle_state, _, recent_pv = save_store.load_bundle(self.root, files)
            cur_seg = ir.segment(self.root, files)
            segs_to_sync = []
            raw_segs = [s for s in ((recent_pv or {}).get('segments') or []) if isinstance(s, dict)]
            cur_seg_id = str(cur_seg.get('id') or '') if isinstance(cur_seg, dict) else ''
            for s in raw_segs[-4:]:
                if cur_seg_id and str(s.get('id') or '') == cur_seg_id:
                    continue
                segs_to_sync.append(s)
            if cur_seg:
                pb_pv = ir.playback(self.root, cur_seg)
                if pb_pv.get('completed'):
                    segs_to_sync.append(cur_seg)
                elif int(pb_pv.get('revealed') or 0) > 0:
                    segs_to_sync.append({
                        **cur_seg,
                        'messages': list(cur_seg.get('messages') or [])[:int(pb_pv['revealed'])],
                        '_partial_sync': True,
                    })
            cl_pv = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            for cb in (cl_pv.get('beats') or []):
                if not isinstance(cb, dict) or not cb.get('id'):
                    continue
                cb_msgs = list(cb.get('messages') or [])
                cb_rev = len(cb_msgs) if cb.get('completed') else max(0, min(len(cb_msgs), int(cb.get('revealed') or 0)))
                if cb.get('completed'):
                    segs_to_sync.append({
                        'id': cb['id'],
                        'messages': cb_msgs,
                        'audit': {'director_roll': cb.get('director_roll') or {}},
                    })
                elif cb_rev > 0:
                    segs_to_sync.append({
                        'id': cb['id'],
                        'messages': cb_msgs[:cb_rev],
                        'audit': {'director_roll': cb.get('director_roll') or {}},
                        '_partial_sync': True,
                    })
            if segs_to_sync:
                mi.sync_story_phone_events(self.root, cur_epoch, segs_to_sync, bundle_state)
            pres = bundle_state.get('presence') or {}
            p_loc = str((pres.get('徐志北') or {}).get('location') or '')
            rt_clock = (bundle_state.get('runtime') or {}).get('clock') or {'day': 1, 'time': '12:00'}
            weekday = str((bundle_state.get('runtime') or {}).get('weekday') or '')
            # Keep schedule_radar strictly anchored to authoritative clock/weekday (no speculative flicker),
            # while displaying optimistic shadow clock/weekday in the phone header when beats are pending.
            radar = ir.build_schedule_radar(bundle_state, pres, rt_clock, weekday, p_loc)
            shadow_pv = scluster.compute_shadow_clock(rt_clock, len(cl_pv.get('beats') or []), weekday=weekday)
            if shadow_pv:
                bundle_state = dict(bundle_state)
                bundle_state['runtime'] = {
                    **(bundle_state.get('runtime') or {}),
                    'clock': shadow_pv,
                    'weekday': shadow_pv.get('weekday') or weekday,
                }
            c_last_pv = scluster.latest_beat(cl_pv)
            cur_anchor_pv = str((c_last_pv['id'] if c_last_pv else (cur_seg['id'] if cur_seg else '')) or '')
            fast_ch = self._fast_lane_channel()
            return mi.build_phone_view(
                self.root,
                cur_epoch,
                bundle_state,
                schedule_radar=radar,
                presence=pres,
                player_location=p_loc,
                fast_lane_available=bool(fast_ch.get('ready')),
                fast_lane_kind=str(fast_ch.get('kind') or 'none'),
                fast_lane_model=str(fast_ch.get('model_id') or ''),
                fast_lane_reason=str(fast_ch.get('reason') or ''),
                current_anchor_id=cur_anchor_pv,
                clock_is_shadow=bool(shadow_pv),
            )

    def phone_message(self, body):
        """M3: Send a WeChat message to an offstage heroine via fast model (max 2 per gap)."""
        self.start()
        rr._keys(body, {'save_epoch', 'contact', 'text'}, '手机发信', {'save_epoch', 'contact', 'text'})
        contact = str(body.get('contact') or '').strip()
        text = str(body.get('text') or '').strip()
        rr._text(text, 'text', 160)
        if contact not in save_store.HEROINES:
            raise rr.RoundError('当前仅支持给场外女主主动发微信')
        slot_reserved = False
        cur_epoch = ''
        anchor_id = ''
        lock_id = 'ph-' + secrets.token_hex(6)
        allow_meetup_intent = False
        intent_committed_sse = False
        with self.store._locked():
            cur_epoch = self._save_epoch()
            if body['save_epoch'] != cur_epoch:
                raise rr.ConflictError('存档已切换，请刷新手机界面')
            state_jobs = self._read()
            self._expire(state_jobs)
            if any(j['status'] in ACTIVE for j in state_jobs['jobs'].values()):
                raise rr.ConflictError('当前有主线行动处理中，请稍候发信')
            files = self.store._files()
            bundle_state, bundle_mem_ph, recent_ph = save_store.load_bundle(self.root, files)
            secrets_unlocked = tuple((bundle_state.get('mechanics') or {}).get('secrets_unlocked') or ())
            held_intel_ph = tuple(((bundle_state.get('intel') or {}).get('held')) or ())
            esc_phone = mi.detect_phone_escalation_intent(
                text, secrets_unlocked=secrets_unlocked, held_intel=held_intel_ph,
            )
            if esc_phone.get('escalate'):
                raise rr.RoundError(esc_phone['reason'])
            pres = bundle_state.get('presence') or {}
            p_loc = str((pres.get('徐志北') or {}).get('location') or '')
            c_loc = str((pres.get(contact) or {}).get('location') or '')
            if c_loc == p_loc:
                raise rr.RoundError(f'{contact}此刻就在你身边，请当面交流')
            cl = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            c_last = scluster.latest_beat(cl)
            cur_seg = ir.segment(self.root, files)
            anchor_id = str((c_last['id'] if c_last else (cur_seg['id'] if cur_seg else '')) or '')
            try:
                prt = mi.reserve_phone_send_slot(self.root, cur_epoch, anchor_id=anchor_id, lock_id=lock_id)
                slot_reserved = True
            except ValueError as exc:
                raise rr.RoundError(str(exc)) from exc
            clock = (bundle_state.get('runtime') or {}).get('clock') or {'day': 1, 'time': '12:00'}
            clock_label = f"第{clock.get('day', 1)}天 {clock.get('time', '12:00')}"
            recent_thread = list((prt.get('threads') or {}).get(contact) or [])
            tp_phone = ((bundle_state.get('panels') or {}).get(contact) or {}) if isinstance(bundle_state.get('panels'), dict) else {}
            _ph_aff = int(tp_phone.get('好感', 0) or 0)
            _ph_mind = ((bundle_state.get('npc_mind') or {}).get(contact) or {})
            _ph_res = int(_ph_mind.get('resentment') or 0)
            _ph_space_pend = '空间' in (((_ph_mind.get('relations') or {}).get('pending') or {}))
            import injection_core as ic_ph1
            defense_intact = bool(ic_ph1.evaluate_heroine_defense_state(bundle_state, contact)['defense_intact'])
            xcy_co_located = bool(c_loc and save_store.effective_npc_location(bundle_state, '徐承邺') == c_loc)
            in_glass_wall = ir.sc.is_in_early_glass_wall(contact, tp_phone) if isinstance(tp_phone, dict) and tp_phone else True
            meetup_already_used = bool(anchor_id and prt.get('meetup_gap_anchor_id') == anchor_id)
            allow_meetup_intent = bool(
                (not in_glass_wall or _ph_aff >= 55 or not defense_intact)
                and _ph_res < 30
                and not _ph_space_pend
                and not xcy_co_located
                and not meetup_already_used
                and p_loc in {'徐家主宅', '公司', '大学', '工作室', '市中心顶层公寓'}
            )
            recent_story_lines = []
            for rseg in reversed((recent_ph or {}).get('segments') or []):
                if not isinstance(rseg, dict):
                    continue
                kb_r = rseg.get('messages_known_by') or rseg.get('known_by') or []
                if contact not in kb_r:
                    continue
                vis_r = [
                    ir.sc.strip_dialogue_subtext(str(m.get('text') or '')).strip()
                    for m in (rseg.get('messages') or [])
                    if isinstance(m, dict) and m.get('kind') != 'thought' and str(m.get('text') or '').strip()
                ]
                if vis_r:
                    recent_story_lines = vis_r[-2:]
                    break
            pflags_ph = ir.sc.compute_zone1_persona_flags(bundle_state)
            stage_labels_ph = {'stage1': '高墙（严守礼法边界）', 'stage2': '撕扯（理智与悸动拉锯）', 'stage3': '深渊共犯（人前克制、私下深陷）'}
            stage_hint_ph = stage_labels_ph.get((pflags_ph.get('char_stage') or {}).get(contact, 'stage1'), '高墙')
            hidden_hint_ph = (mi.build_hidden_state_hints(bundle_state, [contact], offstage_phone=True) or {}).get(contact, '')
            sys_prompt, user_content = mi.build_phone_reply_prompt(
                contact, c_loc, clock, text, recent_thread,
                defense_intact=defense_intact,
                root=self.root,
                secrets_unlocked=secrets_unlocked,
                stage_hint=stage_hint_ph,
                state=bundle_state,
                hidden_hint=hidden_hint_ph,
                mem_store=bundle_mem_ph,
                recent_story_lines=recent_story_lines,
                xcy_co_located=xcy_co_located,
                allow_meetup_intent=allow_meetup_intent,
                player_location=p_loc,
            )
        fast_ch = self._fast_lane_channel()
        try:
            if self._agy_config_path().is_file() and not fast_ch.get('ready'):
                raise rr.RoundError(str(fast_ch.get('reason') or '请点击页面内「前往设定」配置反重力或外部 API 后即可实时收信'))
            aux_res = self._dispatch_aux_to_worker(
                'phone_reply',
                'secondary',
                sys_prompt,
                user_content,
                timeout=42.0 if fast_ch.get('kind') == 'antigravity' else 20.0,
                op_label='微信回信',
                no_loss_note='（未消耗体力）',
            )
            if not aux_res.get('claimed'):
                raise rr.ConflictError('快探通道 Worker 离线，暂无法实时收到微信回复')
            if aux_res.get('error'):
                if 'fast_api_unconfigured' in str(aux_res['error']):
                    raise rr.RoundError('请点击页面内「前往设定」配置反重力或外部 API 后即可实时收信')
                raise rr.RoundError(str(aux_res['error']))
            try:
                parsed = mi.parse_phone_reply(
                    self.root, contact, c_loc, aux_res.get('text') or '',
                    secrets_unlocked=secrets_unlocked,
                    allow_meetup_intent=allow_meetup_intent,
                )
            except ValueError as exc:
                raise rr.RoundError(str(exc)) from exc
            intent_note = ''
            intent_out = None
            with self.store._locked():
                if self._save_epoch() != cur_epoch:
                    raise rr.ConflictError('发信期间存档已切换')
                state_l2 = self._read()
                self._expire(state_l2)
                has_active_l2 = any(j['status'] in ACTIVE for j in state_l2['jobs'].values())
                cur_files_ph = self.store._files()
                cur_st_ph, cur_ms_ph, _ = save_store.load_bundle(self.root, cur_files_ph)
                cur_pres_ph = cur_st_ph.get('presence') or {}
                p_loc_now = str((cur_pres_ph.get('徐志北') or {}).get('location') or '')
                c_loc_now = str((cur_pres_ph.get(contact) or {}).get('location') or '')
                if c_loc_now and p_loc_now and c_loc_now == p_loc_now:
                    raise rr.ConflictError(f'发信期间{contact}已与你同处一地，请改为当面交流')
                cur_cl_ph = scluster.load_cluster(self.root, save_epoch=cur_epoch)
                cur_c_last_ph = scluster.latest_beat(cur_cl_ph)
                cur_seg_ph = ir.segment(self.root, cur_files_ph)
                cur_anchor_ph = str((cur_c_last_ph['id'] if cur_c_last_ph else (cur_seg_ph['id'] if cur_seg_ph else '')) or '')
                same_gap_l2 = (not anchor_id) or (cur_anchor_ph == anchor_id)
                cur_prt_l2 = mi.load_phone_runtime(self.root, save_epoch=cur_epoch)
                ck_now = (cur_st_ph.get('runtime') or {}).get('clock') or clock
                ck_label_now = f"第{ck_now.get('day', 1)}天 {ck_now.get('time', '12:00')}"
                intent_obj = parsed.get('intent')
                intent_applied = False
                mark_meetup_used = False
                if (not has_active_l2) and same_gap_l2 and isinstance(intent_obj, dict) and intent_obj.get('kind') in ('promise', 'meetup'):
                    ikind = intent_obj['kind']
                    isum = str(intent_obj.get('summary') or '').strip()[:48]
                    # Re-verify all meetup guardrails fresh inside Lock 2 (prevents concurrent double-meetup & stale state)
                    tp_l2 = (cur_st_ph.get('panels') or {}).get(contact) or {}
                    aff_l2 = int(tp_l2.get('好感', 0) or 0)
                    mind_l2 = (cur_st_ph.get('npc_mind') or {}).get(contact) or {}
                    res_l2 = int(mind_l2.get('resentment') or 0)
                    space_pend_l2 = '空间' in (((mind_l2.get('relations') or {}).get('pending') or {}))
                    import injection_core as ic_ph2
                    def_intact_l2 = bool(ic_ph2.evaluate_heroine_defense_state(cur_st_ph, contact)['defense_intact'])
                    xcy_co_l2 = bool(c_loc_now and save_store.effective_npc_location(cur_st_ph, '徐承邺') == c_loc_now)
                    glass_l2 = ir.sc.is_in_early_glass_wall(contact, tp_l2) if isinstance(tp_l2, dict) and tp_l2 else True
                    meetup_used_l2 = bool(cur_anchor_ph and cur_prt_l2.get('meetup_gap_anchor_id') == cur_anchor_ph)
                    allow_meetup_l2 = bool(
                        allow_meetup_intent
                        and (not glass_l2 or aff_l2 >= 55 or not def_intact_l2)
                        and res_l2 < 30
                        and not space_pend_l2
                        and not xcy_co_l2
                        and not meetup_used_l2
                        and p_loc_now == p_loc
                        and p_loc_now in {'徐家主宅', '公司', '大学', '工作室', '市中心顶层公寓'}
                    )
                    if ikind == 'meetup' and allow_meetup_l2:
                        eta_m = max(20, min(60, int(intent_obj.get('eta_min') or 30)))
                        eta_ck = sp._clock_after_minutes(ck_now, eta_m)
                        arr_ph = save_store.normalize_arrivals_state(cur_st_ph.get('arrivals'))
                        pend_ph = [p for p in (arr_ph.get('pending') or []) if p.get('who') != contact]
                        pend_ph.append({
                            'who': contact,
                            'dest': p_loc_now,
                            'eta': eta_ck,
                            'reason': isum[:40] or '微信约见赶来',
                            'source': 'phone_meetup',
                            'set_at': copy.deepcopy(ck_now),
                        })
                        arr_ph['pending'] = pend_ph[-3:]
                        cur_st_ph['arrivals'] = arr_ph
                        intent_note = f'已约定约{eta_m}分钟后赶来{p_loc_now}：{isum[:28]}'
                        mark_meetup_used = True
                        intent_applied = True
                        intent_out = {'kind': 'meetup', 'eta_min': eta_m, 'dest': p_loc_now, 'summary': isum}
                    elif ikind == 'promise' and isum:
                        intent_note = f'已记入约定：{isum[:32]}'
                        intent_applied = True
                        intent_out = {'kind': 'promise', 'summary': isum}
                    if intent_applied and isinstance(cur_ms_ph, dict) and isinstance(cur_ms_ph.get('anchors'), list):
                        cur_ms_ph = save_store.record_memory_turn(
                            cur_ms_ph,
                            fact='',
                            anchor_ops=[{
                                'op': 'add',
                                'kind': 'promise',
                                'importance': 3,
                                'topic_key': f'phone.{ikind}.{contact}',
                                'text': f"微信约定（{contact}）：{isum}"[:100],
                                'known_by': ['徐志北', contact],
                                'entities': ['徐志北', contact],
                                'keywords': [contact, '微信约定', ikind],
                                'trusted_known_by': True,
                            }],
                            day=max(1, int(ck_now.get('day') or 1)),
                            time_str=str(ck_now.get('time') or ''),
                            location=p_loc_now,
                            known_by=['徐志北', contact],
                            entities=['徐志北', contact],
                        )
                try:
                    updated_prt = mi.record_phone_exchange(
                        self.root, cur_epoch,
                        contact=contact, player_text=text, reply_text=parsed['reply'],
                        clock_label=ck_label_now, anchor_id=anchor_id,
                        current_anchor_id=cur_anchor_ph,
                        mood=parsed.get('mood') or '',
                        lock_id=lock_id,
                        intent_note=intent_note,
                        mark_meetup_used=mark_meetup_used,
                        persist=(not intent_applied),
                        rt_in=cur_prt_l2,
                    )
                except ValueError as exc:
                    raise rr.ConflictError(str(exc)) from exc
                if intent_applied:
                    data_ph = json.loads(cur_files_ph.get('data.json') or b'{}')
                    after_ph = {save_store.PHONE_STORE_PATH: rr._json(updated_prt)}
                    after_ph.update(save_store.render_bundle_bytes(cur_st_ph, cur_ms_ph, data_dict=data_ph))
                    self.store._commit_files(after_ph)
                    intent_committed_sse = True
                slot_reserved = False
            if intent_committed_sse:
                self.hub.publish('committed', {'kind': 'phone_intent', 'contact': contact})
            return {
                'ok': True,
                'reply': parsed['reply'],
                'mood': parsed['mood'],
                **({'intent': intent_out} if intent_out else {}),
                'phone': self.phone_view(),
            }
        finally:
            if slot_reserved and cur_epoch:
                try:
                    with self.store._locked():
                        if self._save_epoch() == cur_epoch:
                            mi.release_phone_send_slot(self.root, cur_epoch, anchor_id=anchor_id, lock_id=lock_id)
                except Exception:
                    pass

    def phone_disposition(self, body):
        """M3: Mark thread read, read-ignore, or mute-flip incoming call and bridge to Zone 2."""
        self.start()
        rr._keys(body, {'save_epoch', 'contact', 'disposition'}, '手机处置', {'save_epoch', 'contact', 'disposition'})
        with self.store._locked():
            cur_epoch = self._save_epoch()
            if body['save_epoch'] != cur_epoch:
                raise rr.ConflictError('存档已切换，请刷新')
            try:
                mi.record_phone_disposition(
                    self.root, cur_epoch,
                    contact=str(body['contact']),
                    disposition=str(body['disposition']),
                )
            except ValueError as exc:
                raise rr.RoundError(str(exc)) from exc
        return {'ok': True, 'phone': self.phone_view()}

    def wager_preview(self, body):
        """M4: Evaluate if action hits the 4 high-tension Scale Wager triggers and return odds + legal stakes."""
        self.start()
        rr._keys(
            body,
            {'save_epoch', 'action', 'selection', 'operation', 'daily_tactic', 'selected_stakes'},
            '天平称重预览',
            {'save_epoch', 'action'},
        )
        with self.store._locked():
            cur_epoch = self._save_epoch()
            if body['save_epoch'] != cur_epoch:
                raise rr.ConflictError('存档已切换，请刷新')
            prefs = ir.load_story_prefs(self.root)
            if not prefs.get('scale_wager_enabled', True):
                return {'triggered': False, 'disabled': True}
            files = self.store._files()
            bundle_state, _, _ = save_store.load_bundle(self.root, files)
            cl = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            return sw.build_wager_preview(
                bundle_state,
                action=str(body.get('action') or ''),
                selection=body.get('selection'),
                operation=body.get('operation'),
                daily_tactic=str(body.get('daily_tactic') or ''),
                selected_stakes=body.get('selected_stakes') if isinstance(body.get('selected_stakes'), list) else None,
                provisional_vigor_used=int(cl.get('provisional_vigor_used') or 0),
                provisional_leverage_used=int(cl.get('provisional_leverage_used') or 0),
                provisional_points_used=int(cl.get('provisional_points_used') or 0),
                provisional_focus_used=bool(cl.get('provisional_focus_used')),
                provisional_trial_spec_used=bool(cl.get('provisional_trial_spec_used')),
            )

    def wager_roll(self, body):
        """M4: Execute server-authoritative Roll-Before-Narrate and issue a single-use wager ticket."""
        self.start()
        rr._keys(
            body,
            {'save_epoch', 'base_revision', 'action', 'selection', 'operation', 'daily_tactic', 'selected_stakes'},
            '天平称重落锤',
            {'save_epoch', 'base_revision', 'action', 'selection'},
        )
        with self.store._locked():
            cur_epoch = self._save_epoch()
            if body['save_epoch'] != cur_epoch:
                raise rr.ConflictError('存档已切换，请刷新')
            prefs = ir.load_story_prefs(self.root)
            if not prefs.get('scale_wager_enabled', True):
                raise rr.RoundError('当前设置已关闭天平称重功能')
            files = self.store._files()
            rev = rr._revision(files)
            if body['base_revision'] != rev:
                raise rr.ConflictError('局面已变动，请重新评估天平')
            bundle_state, _, _ = save_store.load_bundle(self.root, files)
            cl = scluster.load_cluster(self.root, save_epoch=cur_epoch)
            act_sig = rr._digest(rr._json({
                'action': str(body.get('action') or ''),
                'selection': body.get('selection'),
                'operation': body.get('operation'),
            }))[:24]
            try:
                ticket = sw.roll_wager_ticket(
                    self.root,
                    bundle_state,
                    save_epoch=cur_epoch,
                    base_revision=rev,
                    action_sig=act_sig,
                    action=str(body.get('action') or ''),
                    selection=body.get('selection'),
                    operation=body.get('operation'),
                    daily_tactic=str(body.get('daily_tactic') or ''),
                    selected_stakes=body.get('selected_stakes') if isinstance(body.get('selected_stakes'), list) else None,
                    provisional_vigor_used=int(cl.get('provisional_vigor_used') or 0),
                    provisional_leverage_used=int(cl.get('provisional_leverage_used') or 0),
                    provisional_points_used=int(cl.get('provisional_points_used') or 0),
                    provisional_focus_used=bool(cl.get('provisional_focus_used')),
                    provisional_trial_spec_used=bool(cl.get('provisional_trial_spec_used')),
                )
            except ValueError as exc:
                raise rr.RoundError(str(exc)) from exc
            return {'ok': True, 'ticket': ticket}


_ERROR_LOG_LOCK = threading.Lock()


def register_story_routes(app, root, *, tts_prewarmer=None, tts_controller=None):
    service = StoryService(root, tts_prewarmer=tts_prewarmer, tts_controller=tts_controller)
    app.extensions['story_service'] = service
    _raw_jsonify = globals()['jsonify']

    def jsonify(*args, **kwargs):
        if len(args) == 1 and not kwargs and isinstance(args[0], dict):
            return _raw_jsonify(_sanitize_public_payload(args[0]))
        return _raw_jsonify(*args, **kwargs)

    @app.before_request
    def story_request_boundary():
        if not request.path.startswith('/api/story/'):
            return None
        service._reset_guard()
        if urlsplit('http://' + request.host).hostname not in {'127.0.0.1', 'localhost', '::1'}:
            abort(403)
        origin = request.headers.get('Origin')
        if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
            abort(403)
        if request.headers.get('Sec-Fetch-Site') == 'cross-site':
            abort(403)
        if '/worker/' in request.path:
            service.authorize(request.headers.get('X-Story-Bridge'))
        elif request.method != 'GET' and request.headers.get('X-Story-Client') != '1':
            abort(403)
        if request.method not in ('GET', 'DELETE') and not request.is_json:
            abort(415)

    @app.after_request
    def story_no_cache(response):
        if request.path.startswith('/api/story/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(HTTPException)
    def story_http_error(exc):
        if not request.path.startswith('/api/story/'):
            return exc
        response = exc.get_response()
        messages = {403: '故事服务拒绝请求，请检查本地连接后重试。',
                    404: '任务或接口不存在，原行动已保留。请检查最新场景后重试。',
                    405: '故事接口不支持此请求方式。',
                    415: '故事请求须使用JSON格式。'}
        payload = jsonify(error=messages.get(exc.code, '故事服务请求失败，请稍后重试。'),
                          status=exc.code)
        response.set_data(payload.get_data())
        response.content_type = 'application/json'
        return response

    @app.errorhandler(rr.RoundError)
    def story_error(exc):
        return jsonify(error=str(exc)), 409 if isinstance(exc, rr.ConflictError) else 400

    @app.errorhandler(save_store.IncompatibleSaveVersionError)
    def story_incompatible_save(exc):
        return jsonify(
            error=f'{exc} 请打开档案室，选择匹配的存档或留档后开启新档。',
            code='incompatible_save',
            action='new_game',
            status=409,
        ), 409

    def _append_story_error_log(exc):
        import traceback
        orig = getattr(exc, 'original_exception', None) or exc
        log_path = service.root / '日志' / 'story_error.log'
        stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
        tb = ''.join(traceback.format_exception(type(orig), orig, orig.__traceback__))
        entry = f'[{stamp}] {request.method} {request.path}\n{tb}\n'
        with _ERROR_LOG_LOCK:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                if log_path.is_file() and log_path.stat().st_size > 262144:
                    tail = log_path.read_bytes()[-131072:]
                    log_path.write_bytes(tail)
                with log_path.open('a', encoding='utf-8') as out:
                    out.write(entry)
            except OSError:
                pass
        service.record_diagnostic(
            '', stage='http_500', status='error',
            error=f'{request.method} {request.path} -> {type(orig).__name__}: {orig}',
            traceback_text=tb,
        )
        return orig

    @app.errorhandler(500)
    def story_internal_error(exc):
        if not request.path.startswith('/api/story/'):
            return exc
        orig = _append_story_error_log(exc)
        err_name = type(orig).__name__
        return jsonify(
            error=f'本地故事服务内部异常（{err_name}），详情已写入「日志/story_error.log」，请检查后重试。',
            status=500,
        ), 500

    def body():
        value = rr.load_request(request.get_data(as_text=True))
        if not isinstance(value, dict):
            raise rr.RoundError('请求必须是JSON对象')
        return value

    @app.post('/api/story/preferences')
    def story_preferences():
        return jsonify(service.update_preferences(body()))

    @app.post('/api/story/new-game')
    def new_game():
        return jsonify(service.new_game(body()))

    @app.get('/api/story/prologues')
    def story_prologues():
        return jsonify(service.list_prologues())

    @app.get('/api/story/saves')
    def story_saves():
        return jsonify(service.list_saves())

    @app.post('/api/story/saves/snapshot')
    def story_saves_snapshot():
        return jsonify(service.snapshot_save(body()))

    @app.post('/api/story/saves/restore')
    def story_saves_restore():
        return jsonify(service.restore_save(body()))

    @app.post('/api/story/undo')
    def story_undo():
        return jsonify(service.undo_last_turn(body()))

    @app.delete('/api/story/saves/<slot_id>')
    def story_saves_delete(slot_id):
        payload = request.get_json(silent=True) if request.is_json else None
        if not isinstance(payload, dict):
            payload = {}
        if 'save_epoch' not in payload and request.args.get('save_epoch'):
            payload['save_epoch'] = request.args.get('save_epoch')
        return jsonify(service.delete_save(slot_id, payload))

    @app.get('/api/story/live')
    def interaction_snapshot():
        return jsonify(service.interaction_snapshot(request.args.get('before'), request.args.get('limit')))

    @app.get('/api/story/stream')
    def story_sse_stream():
        req_epoch = (request.args.get('epoch') or '').strip()
        try:
            start_seq = int(request.args.get('since', service.hub.seq))
        except (TypeError, ValueError):
            start_seq = service.hub.seq
        cur_seq = service.hub.seq
        need_resync = False
        if (req_epoch and req_epoch != service.service_epoch) or start_seq > cur_seq:
            start_seq = cur_seq
            need_resync = True
        elif start_seq > 0 and service.hub._events and start_seq < service.hub._events[0][0] - 1:
            start_seq = cur_seq
            need_resync = True

        @stream_with_context
        def generate():
            seq = start_seq
            yield f'event: ready\ndata: {json.dumps({"seq": seq, "service_epoch": service.service_epoch}, ensure_ascii=False)}\n\n'
            if need_resync:
                yield f'event: resync\ndata: {json.dumps({"seq": seq, "service_epoch": service.service_epoch}, ensure_ascii=False)}\n\n'
            try:
                while True:
                    missed, seq = service.hub.wait_client(seq, timeout=15.0)
                    if not missed:
                        yield ': keepalive\n\n'
                        continue
                    for item_seq, event_type, payload in missed:
                        safe_ev = _sanitize_public_payload(payload) if isinstance(payload, dict) else payload
                        data = json.dumps(safe_ev, ensure_ascii=False, separators=(',', ':'))
                        yield f'id: {item_seq}\nevent: {event_type}\ndata: {data}\n\n'
            except GeneratorExit:
                return

        headers = {'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no', 'Connection': 'keep-alive'}
        return Response(generate(), mimetype='text/event-stream', headers=headers)

    @app.post('/api/story/live/progress')
    def playback_progress():
        return jsonify(service.playback_progress(body()))

    @app.get('/api/story/physiology')
    def player_physiology():
        with service.store._locked():
            files = service.store._files()
            row = ir.segment(service.root, files)
            if row and not ir.playback(service.root, row)['completed']:
                raise rr.RoundError('请在本段演播完毕后查看机制详情')
            state, _, _ = save_store.load_bundle(service.root, files)
            response = jsonify(ir.physiology_timelines(state))
            response.headers['Cache-Control'] = 'no-store'
            return response

    @app.get('/api/story/tasks')
    def tasks():
        return jsonify(service.status())

    @app.get('/api/story/tasks/<key>')
    def task(key):
        return jsonify(service.status(key))

    @app.post('/api/story/tasks')
    def submit():
        return jsonify(service.create(body()))

    @app.post('/api/story/tasks/<key>/cancel')
    def cancel_task(key):
        res = sp.cancel(service, key)
        service._clear_preview(key)
        service._clear_tts_prewarm_state()
        service.hub.publish('task_state', {'request_id': key, 'status': 'cancelled'})
        return jsonify(res)

    @app.post('/api/story/tasks/<key>/retry')
    def retry(key):
        return jsonify(service.retry(key, body()))

    @app.post('/api/story/tasks/<key>/review-decision')
    def review_decision(key):
        return jsonify(service.review_decision(key, body()))

    @app.get('/api/story/shop')
    def shop():
        return jsonify(service.shop_view())

    @app.post('/api/story/shop/redeem')
    def shop_redeem():
        return jsonify(service.redeem_shop(body()))

    @app.post('/api/story/shop/proposal')
    def shop_proposal():
        result = sp.decide_shop_proposal(service, body())
        service.hub.publish('committed', {'request_id':result['receipt']['request_id'], 'kind':'shop_proposal'})
        return jsonify({**result, 'snapshot':service.interaction_snapshot()})

    @app.post('/api/story/shop/receipt')
    def shop_receipt():
        payload = body()
        with service.store._locked():
            if payload.get('save_epoch') != service._save_epoch():
                raise rr.ConflictError('存档已切换')
            key = str(payload.get('request_id') or '')
            row = service.store._ledger()['receipts'].get(key)
            if not row:
                return jsonify({'status':'unknown'})
            if row['payload_hash'] != rr._digest(rr._json({k:v for k,v in payload.items() if k != 'request_id'})):
                raise rr.ConflictError('交易内容不一致')
            receipt = row['receipt']
            if not str(receipt.get('kind') or '').startswith('shop_'):
                raise rr.RoundError('非购物回执')
            return jsonify({'status':'committed', 'receipt':receipt, 'replayed':True})

    @app.post('/api/story/shop/undo-purchase')
    def shop_undo_purchase():
        return jsonify(service.undo_shop_purchase(body()))

    @app.post('/api/story/shop/custom-draft')
    def shop_custom_draft():
        return jsonify(service.preview_shop_custom(body()))

    @app.post('/api/story/shop/custom-commit')
    def shop_custom_commit():
        return jsonify(service.commit_shop_custom(body()))

    @app.delete('/api/story/shop/dynamic/<item_id>')
    def shop_dynamic_delete(item_id):
        payload = request.get_json(silent=True) if request.is_json else None
        if not isinstance(payload, dict):
            payload = {}
        for qk in ('save_epoch', 'base_revision', 'request_id'):
            if qk not in payload and request.args.get(qk):
                payload[qk] = request.args.get(qk)
        return jsonify(service.delete_dynamic_shop_item(item_id, payload, require_epoch=True))

    @app.post('/api/story/task/claim')
    def task_claim():
        return jsonify(service.claim_task_reward(body()))

    @app.post('/api/story/item/combine')
    def item_combine():
        return jsonify(service.combine_items(body()))

    @app.post('/api/story/item/rename')
    def item_rename():
        return jsonify(service.rename_item(body()))

    @app.post('/api/story/item/discard')
    def item_discard():
        return jsonify(service.discard_item(body()))

    @app.post('/api/story/keepsake/manage')
    def keepsake_manage():
        return jsonify(service.manage_keepsake(body()))

    @app.post('/api/story/wardrobe/equip')
    def wardrobe_equip():
        return jsonify(service.wardrobe_equip(body()))

    @app.post('/api/story/wardrobe/unequip')
    def wardrobe_unequip():
        return jsonify(service.wardrobe_unequip(body()))

    @app.post('/api/story/wardrobe/to-keepsake')
    def wardrobe_to_keepsake():
        return jsonify(service.wardrobe_to_keepsake(body()))

    @app.post('/api/story/wardrobe/cycle-daily')
    def wardrobe_cycle_daily():
        return jsonify(service.wardrobe_cycle_daily(body()))

    @app.post('/api/story/wardrobe/pin')
    def wardrobe_pin():
        return jsonify(service.wardrobe_pin(body()))

    @app.post('/api/story/wardrobe/pending-wear')
    def wardrobe_pending_wear():
        return jsonify(service.wardrobe_pending_wear(body()))

    @app.post('/api/story/passive/upgrade')
    def passive_upgrade():
        return jsonify(service.upgrade_passive(body()))

    @app.post('/api/story/skill/specialize')
    def specialize():
        result = sp.specialize(service, body())
        service.hub.publish('committed', {'request_id':result['receipt']['request_id'],'kind':'specialize'})
        return jsonify({**result, 'snapshot': service.interaction_snapshot()})

    @app.post('/api/story/skill/unlock')
    def host_skill_unlock():
        return jsonify(service.unlock_host_skill(body()))

    @app.post('/api/story/item-budget/upgrade')
    def item_budget_upgrade():
        return jsonify(service.upgrade_item_budget(body()))

    @app.post('/api/story/exp/temper')
    def exp_temper():
        return jsonify(service.abyss_temper(body()))

    @app.post('/api/story/concierge/service')
    def concierge_service():
        return jsonify(service.dispatch_concierge_service(body()))

    @app.post('/api/story/intel/acquire')
    def intel_acquire():
        return jsonify(service.acquire_intel(body()))

    @app.post('/api/story/intel/leverage')
    def intel_leverage():
        return jsonify(service.toggle_leverage(body()))

    @app.post('/api/story/intel/pr-suppress')
    def intel_pr_suppress():
        return jsonify(service.pr_suppress_vigilance(body()))

    @app.post('/api/story/intel/leverage-refill')
    def intel_leverage_refill():
        return jsonify(service.refill_leverage(body()))

    @app.get('/api/story/bridge-info')
    def bridge_info():
        return jsonify(service.bridge_info())

    @app.get('/api/story/diagnostics')
    def diagnostics():
        req_id = request.args.get('request_id', '')
        try:
            limit = int(request.args.get('limit', 5))
        except (TypeError, ValueError):
            limit = 5
        return jsonify(service.diagnostics_view(request_id=req_id, limit=limit))

    @app.post('/api/story/bridge/control')
    def bridge_control():
        return jsonify(service.bridge_control(body()))

    @app.get('/api/story/agy-config')
    def agy_config_get():
        return jsonify(service.agy_config_view())

    @app.post('/api/story/agy-config')
    def agy_config_post():
        return jsonify(service.update_agy_config(body()))

    @app.post('/api/story/agy-config/test-settlement')
    def agy_config_test():
        return jsonify(service.test_agy_settlement(body() if request.get_data() else {}))

    @app.post('/api/story/voice-director/retake')
    def voice_director_retake():
        return jsonify(service.retake_voice_director_line(body()))

    @app.post('/api/story/worker/control')
    def worker_control():
        return jsonify(service.worker_control(body()))

    @app.get('/api/story/worker/wait')
    def worker_wait():
        try:
            since = int(request.args.get('since', 0))
        except (TypeError, ValueError):
            since = 0
        try:
            timeout = float(request.args.get('timeout', 25.0))
        except (TypeError, ValueError):
            timeout = 25.0
        runner = str(request.args.get('runner', '') or '').strip().lower()
        return jsonify(service.worker_wait(since_seq=since, timeout=timeout, runner=runner))

    @app.post('/api/story/worker/claim')
    def claim():
        return jsonify(service.claim(body()))

    @app.post('/api/story/worker/aux/claim')
    def worker_claim_aux():
        payload = body() if request.get_data() else {}
        return jsonify(service.claim_aux_task(payload))

    @app.post('/api/story/worker/aux/<aux_id>/result')
    def worker_aux_result(aux_id):
        return jsonify(service.submit_aux_result(aux_id, body()))

    @app.post('/api/story/worker/<key>/material')
    def material(key):
        return jsonify(service.material(key, body()))

    @app.post('/api/story/worker/<key>/stream')
    def stream_chunk(key):
        return jsonify(service.stream_chunk(key, body()))

    @app.post('/api/story/worker/<key>/heartbeat')
    def heartbeat(key):
        return jsonify(service.heartbeat(key, body().get('lease')))

    @app.post('/api/story/cluster/seal')
    def story_cluster_seal():
        return jsonify(service.seal_cluster(body()))

    @app.post('/api/story/interrupt')
    def story_interrupt():
        return jsonify(service.interrupt_turn(body()))

    @app.post('/api/story/micro-beat')
    def story_micro_beat():
        return jsonify(service.micro_beat(body()))

    @app.get('/api/story/phone')
    def story_phone_get():
        return jsonify(service.phone_view())

    @app.post('/api/story/phone/message')
    def story_phone_message():
        return jsonify(service.phone_message(body()))

    @app.post('/api/story/phone/disposition')
    def story_phone_disposition():
        return jsonify(service.phone_disposition(body()))

    @app.post('/api/story/wager/preview')
    def story_wager_preview():
        return jsonify(service.wager_preview(body()))

    @app.post('/api/story/wager/roll')
    def story_wager_roll():
        return jsonify(service.wager_roll(body()))

    @app.post('/api/story/worker/<key>/result')
    def result(key):
        return jsonify(service.result(key, body()))

    return service